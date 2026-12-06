from __future__ import annotations

import asyncio
import shutil
import time
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from certidoes_app.domain import (
    CertificateKind,
    EmissionItem,
    EmissionRequest,
    EmissionResult,
    EmissionStatus,
    PropertyType,
    eligible_items,
    is_property_certificate,
    sensitive_values,
)
from certidoes_app.diagnostics import DiagnosticWriter, NullDiagnosticLog
from certidoes_app.extension.protocol import (
    ActiveExtensionItem,
    ExtensionEvent,
    ExtensionEventType,
)
from certidoes_app.extension.tjgo_response import (
    TjgoResponseKind,
    analyze_tjgo_html,
)
from certidoes_app.files import FileManager, validate_pdf


class ExtensionBridge(Protocol):
    def is_connected(self, max_age: float = 3.0) -> bool: ...

    def activate(self, item: ActiveExtensionItem) -> None: ...

    def next_event(self, item_id: str, timeout: float) -> ExtensionEvent: ...

    def skip_active(self) -> bool: ...

    def repeat_active(self) -> bool: ...

    def clear(self, item_id: str) -> None: ...

    def run_cancelled(self) -> bool: ...


UpdateCallback = Callable[[EmissionResult], None]


class _EmissionRunCancelled(RuntimeError):
    pass

class ExtensionEmissionCoordinator:
    def __init__(
        self,
        bridge: ExtensionBridge,
        files: FileManager,
        *,
        diagnostics: DiagnosticWriter | None = None,
        event_wait_seconds: float = 5.0,
        max_item_seconds: float = 15 * 60,
        portal_error_grace_seconds: float = 90.0,
    ) -> None:
        self._bridge = bridge
        self._files = files
        self._diagnostics = diagnostics or NullDiagnosticLog()
        self._event_wait_seconds = event_wait_seconds
        self._max_item_seconds = max_item_seconds
        self._portal_error_grace_seconds = portal_error_grace_seconds

    async def run(
        self,
        request: EmissionRequest,
        on_update: UpdateCallback,
    ) -> tuple[EmissionResult, ...]:
        results: list[EmissionResult] = []
        items = eligible_items(request)
        for seller in request.sellers:
            expected_items = tuple(
                item
                for item in items
                if (
                    item.seller == seller
                    or is_property_certificate(item.kind)
                    or item.kind is CertificateKind.MUNICIPAL_PROPERTY
                )
            )
            self._files.write_certificate_manifest(
                request.order_number,
                seller,
                expected_items,
                request.property_scope,
                property_count=max(1, len(request.properties)),
            )
        for item in items:
            if self._bridge.run_cancelled():
                break
            try:
                result = await self._run_item(request, item, on_update)
            except _EmissionRunCancelled:
                break
            results.append(result)
        return tuple(results)

    async def retry_failed(
        self,
        request: EmissionRequest,
        previous_results: Sequence[EmissionResult],
        on_update: UpdateCallback,
    ) -> tuple[EmissionResult, ...]:
        results: list[EmissionResult] = []
        for previous in previous_results:
            if self._bridge.run_cancelled():
                break
            if previous.status is not EmissionStatus.ERROR:
                continue
            try:
                result = await self._run_item(
                    request,
                    previous.item,
                    on_update,
                )
            except _EmissionRunCancelled:
                break
            results.append(result)
        return tuple(results)

    async def _run_item(
        self,
        request: EmissionRequest,
        item: EmissionItem,
        on_update: UpdateCallback,
    ) -> EmissionResult:
        item_id = uuid.uuid4().hex
        active = ActiveExtensionItem.from_emission_item(
            item_id,
            item,
            rural_property=(
                request.rural_property
                if is_property_certificate(item.kind) and item.property is None
                else None
            ),
        )
        activated = False
        try:
            if self._bridge.run_cancelled():
                raise _EmissionRunCancelled
            if not self._bridge.is_connected():
                raise RuntimeError(
                    "A extensão do Chrome não está conectada. Abra o Chrome e confira a extensão."
                )
            self._bridge.activate(active)
            activated = True
            if self._bridge.run_cancelled():
                raise _EmissionRunCancelled
            on_update(self._progress(item, EmissionStatus.OPENING_PORTAL))
            result, item_id = await self._wait_for_completion(
                request,
                item,
                item_id,
                on_update,
                started_at=time.time(),
            )
        except _EmissionRunCancelled:
            raise
        except Exception as error:
            if self._bridge.run_cancelled():
                raise _EmissionRunCancelled from None
            result = EmissionResult.error(
                item,
                self._safe_message(error, item, active.rural_property),
            )
            on_update(result)
        finally:
            if activated:
                self._bridge.clear(item_id)
        return result

    async def _wait_for_completion(
        self,
        request: EmissionRequest,
        item: EmissionItem,
        item_id: str,
        on_update: UpdateCallback,
        *,
        started_at: float,
    ) -> tuple[EmissionResult, str]:
        deadline = time.monotonic() + self._max_item_seconds
        portal_error_deadline: float | None = None
        portal_error_message = ""
        capture_request_id: str | None = None
        manual_blocked = False
        while True:
            now = time.monotonic()
            if portal_error_deadline is not None and now >= portal_error_deadline:
                raise RuntimeError(portal_error_message) from None
            if now >= deadline:
                raise RuntimeError("Tempo esgotado aguardando a emissão no Chrome") from None
            wait_seconds = min(self._event_wait_seconds, deadline - now)
            if portal_error_deadline is not None:
                wait_seconds = min(wait_seconds, portal_error_deadline - now)
            try:
                event = await asyncio.to_thread(
                    self._bridge.next_event,
                    item_id,
                    max(wait_seconds, 0.001),
                )
            except TimeoutError:
                if not self._bridge.is_connected():
                    raise RuntimeError("A extensão do Chrome foi desconectada") from None
                continue

            if event.type is ExtensionEventType.TAB_OPENED:
                continue
            if event.type is ExtensionEventType.RESTART_REQUESTED:
                if not event.message:
                    raise RuntimeError("Não foi possível reiniciar a certidão ativa")
                item_id = event.message
                started_at = time.time()
                deadline = time.monotonic() + self._max_item_seconds
                portal_error_deadline = None
                portal_error_message = ""
                capture_request_id = None
                manual_blocked = False
                on_update(
                    self._progress(
                        item,
                        EmissionStatus.OPENING_PORTAL,
                        "Recarregando a página e repetindo o preenchimento...",
                    )
                )
                continue
            if event.type is ExtensionEventType.DIAGNOSTIC:
                self._diagnostics.write(item, event.message)
                continue
            if event.type is ExtensionEventType.FILLED:
                if capture_request_id is not None or manual_blocked:
                    continue
                portal_error_deadline = None
                on_update(self._progress(item, EmissionStatus.FILLING, event.message))
                continue
            if event.type is ExtensionEventType.WAITING_USER:
                if capture_request_id is not None or manual_blocked:
                    continue
                on_update(self._progress(item, EmissionStatus.WAITING_USER, event.message))
                continue
            if event.type is ExtensionEventType.DOWNLOAD_STARTED:
                if manual_blocked:
                    continue
                portal_error_deadline = None
                capture_request_id = None
                on_update(self._progress(item, EmissionStatus.WAITING_DOWNLOAD, event.message))
                continue
            if event.type is ExtensionEventType.PORTAL_ERROR:
                if capture_request_id is not None or manual_blocked:
                    continue
                portal_error_message = event.message or "O portal informou uma falha"
                portal_error_deadline = (
                    time.monotonic() + self._portal_error_grace_seconds
                )
                deadline = max(deadline, portal_error_deadline)
                capture_request_id = None
                on_update(
                    self._progress(
                        item,
                        EmissionStatus.WAITING_USER,
                        f"{portal_error_message} Use 'Salvar erro em PDF' ou avance para a próxima certidão.",
                    )
                )
                continue
            if event.type is ExtensionEventType.MANUAL_BLOCKED:
                if manual_blocked:
                    continue
                manual_blocked = True
                capture_request_id = None
                portal_error_deadline = None
                deadline = float("inf")
                on_update(
                    self._progress(
                        item,
                        EmissionStatus.WAITING_USER,
                        event.message
                        or "O portal não emitiu a certidão. Salve a página de erro ou avance manualmente.",
                    )
                )
                continue
            if event.type is ExtensionEventType.CAPTURE_REQUESTED:
                capture_request_id = event.request_id
                portal_error_deadline = None
                on_update(
                    self._progress(
                        item,
                        EmissionStatus.WAITING_DOWNLOAD,
                        "Salvando a página atual em PDF...",
                    )
                )
                continue
            if event.type is ExtensionEventType.CAPTURE_STARTED:
                if event.request_id != capture_request_id:
                    continue
                on_update(
                    self._progress(
                        item,
                        EmissionStatus.WAITING_DOWNLOAD,
                        event.message or "Captura da página iniciada pelo Chrome.",
                    )
                )
                continue
            if event.type is ExtensionEventType.CAPTURE_FAILED:
                if event.request_id != capture_request_id:
                    continue
                capture_request_id = None
                portal_error_message = event.message or "Não foi possível salvar a página atual em PDF."
                if manual_blocked:
                    portal_error_deadline = None
                    deadline = float("inf")
                    on_update(
                        self._progress(
                            item,
                            EmissionStatus.WAITING_USER,
                            f"{portal_error_message} Tente salvar novamente ou avance manualmente.",
                        )
                    )
                    continue
                portal_error_deadline = time.monotonic() + self._portal_error_grace_seconds
                deadline = max(deadline, portal_error_deadline)
                on_update(
                    self._progress(
                        item,
                        EmissionStatus.WAITING_USER,
                        f"{portal_error_message} Tente novamente ou avance para a próxima certidão.",
                    )
                )
                continue
            if event.type is ExtensionEventType.SKIP_REQUESTED:
                result = EmissionResult.skipped(
                    item,
                    event.message or "Pulada pelo usuário.",
                )
                on_update(result)
                return result, item_id
            if event.type is ExtensionEventType.CAPTURE_COMPLETE:
                if event.request_id != capture_request_id:
                    continue
                return self._organize_error_capture(
                        request,
                        item,
                        event,
                        on_update,
                        started_at,
                ), item_id
            if event.type is ExtensionEventType.DOWNLOAD_COMPLETE:
                if manual_blocked:
                    continue
                return self._organize_download(
                    request,
                    item,
                    event,
                    on_update,
                    started_at,
                ), item_id

    def _organize_download(
        self,
        request: EmissionRequest,
        item: EmissionItem,
        event: ExtensionEvent,
        on_update: UpdateCallback,
        started_at: float,
    ) -> EmissionResult:
        if event.filename is None:
            raise RuntimeError("O Chrome não informou o arquivo baixado")
        rural_property_count = sum(
            prop.property_type is PropertyType.RURAL
            for prop in request.properties
        )
        source = Path(event.filename)
        if not source.is_file() or source.stat().st_mtime < started_at - 5:
            raise RuntimeError("O download informado não pertence à emissão atual")
        if item.kind in {CertificateKind.TJGO_FIRST, CertificateKind.TJGO_SECOND}:
            if source.suffix.casefold() in {".htm", ".html"}:
                analysis = analyze_tjgo_html(source)
                if analysis.kind is TjgoResponseKind.MANUAL_BLOCK:
                    result = EmissionResult.manual_attention(item, analysis.message)
                    on_update(result)
                    return result
                raise RuntimeError(analysis.message)
        validate_pdf(source)
        on_update(self._progress(item, EmissionStatus.ORGANIZING))
        pdf_copies: tuple[Path, ...] = ()
        if is_property_certificate(item.kind):
            destinations = [
                self._files.reserve_pdf(
                    request.order_number,
                    seller,
                    item.kind,
                    property_type=request.property_type,
                    property_scope=request.property_scope,
                    matricula=(
                        item.property.matricula
                        if item.property is not None
                        else None
                    ),
                    append_matricula=(
                        item.property is not None and rural_property_count > 1
                    ),
                    filename_suffix=(
                        item.seller.display_name
                        if item.kind is CertificateKind.RURAL_CCIR
                        and item.property is not None
                        and item.property.additional_certificate_holders
                        else ""
                    ),
                )
                for seller in request.sellers
            ]
            self._copy_to_sellers(source, destinations)
            destination = destinations[0]
            pdf_copies = tuple(destinations)
        elif item.kind is CertificateKind.MUNICIPAL_PROPERTY and item.property is not None:
            destinations = [
                self._files.reserve_pdf(
                    request.order_number,
                    seller,
                    item.kind,
                    property_type=request.property_type,
                    property_scope=request.property_scope,
                    property_suffix=item.property_suffix,
                    matricula=item.property.matricula,
                    append_matricula=sum(
                        prop.property_type is PropertyType.URBAN
                        for prop in request.properties
                    ) > 1,
                    filename_suffix=(
                        item.seller.display_name
                        if item.property.additional_certificate_holders
                        else ""
                    ),
                )
                for seller in request.sellers
            ]
            self._copy_to_sellers(source, destinations)
            destination = destinations[0]
            pdf_copies = tuple(destinations)
        else:
            destination = self._files.reserve_pdf(
                request.order_number,
                item.seller,
                item.kind,
                property_type=request.property_type,
                property_scope=request.property_scope,
            )
            shutil.move(str(source), destination)
        result = EmissionResult.completed(item, destination, pdf_copies)
        on_update(result)
        return result

    def _organize_error_capture(
        self,
        request: EmissionRequest,
        item: EmissionItem,
        event: ExtensionEvent,
        on_update: UpdateCallback,
        started_at: float,
    ) -> EmissionResult:
        if event.filename is None:
            raise RuntimeError("O Chrome não informou a captura baixada")
        source = Path(event.filename)
        if not source.is_file() or source.stat().st_mtime < started_at - 5:
            raise RuntimeError("A captura informada não pertence à emissão atual")
        validate_pdf(source)
        on_update(self._progress(item, EmissionStatus.ORGANIZING))
        if is_property_certificate(item.kind):
            destinations = [
                self._files.reserve_error_pdf(
                    request.order_number,
                    seller,
                    item.kind,
                    property_type=request.property_type,
                    property_scope=request.property_scope,
                    matricula=(
                        item.property.matricula
                        if item.property is not None
                        else None
                    ),
                    append_matricula=(
                        item.property is not None
                        and sum(
                            prop.property_type is PropertyType.RURAL
                            for prop in request.properties
                        ) > 1
                    ),
                    filename_suffix=(
                        item.seller.display_name
                        if item.kind is CertificateKind.RURAL_CCIR
                        and item.property is not None
                        and item.property.additional_certificate_holders
                        else ""
                    ),
                )
                for seller in request.sellers
            ]
            self._copy_to_sellers(source, destinations)
            destination = destinations[0]
        elif item.kind is CertificateKind.MUNICIPAL_PROPERTY and item.property is not None:
            destination = self._files.reserve_error_pdf(
                request.order_number,
                item.seller,
                item.kind,
                property_type=request.property_type,
                property_scope=request.property_scope,
                property_suffix=item.property_suffix,
                matricula=item.property.matricula,
                append_matricula=sum(
                    prop.property_type is PropertyType.URBAN
                    for prop in request.properties
                ) > 1,
                filename_suffix=(
                    item.seller.display_name
                    if item.property.additional_certificate_holders
                    else ""
                ),
            )
            shutil.move(str(source), destination)
        else:
            destination = self._files.reserve_error_pdf(
                request.order_number,
                item.seller,
                item.kind,
                property_type=request.property_type,
                property_scope=request.property_scope,
            )
            shutil.move(str(source), destination)
        result = EmissionResult.captured_error(item, destination)
        on_update(result)
        return result

    @staticmethod
    def _copy_to_sellers(source: Path, destinations: Sequence[Path]) -> None:
        copied: list[Path] = []
        try:
            for destination in destinations:
                shutil.copy2(source, destination)
                copied.append(destination)
        except OSError:
            for destination in copied:
                destination.unlink(missing_ok=True)
            raise
        source.unlink(missing_ok=True)

    @staticmethod
    def _progress(
        item: EmissionItem,
        status: EmissionStatus,
        message: str = "",
    ) -> EmissionResult:
        return EmissionResult(item=item, status=status, message=message)

    @staticmethod
    def _safe_message(
        error: Exception,
        item: EmissionItem,
        rural_property=None,
    ) -> str:
        message = str(error).strip() or "Falha inesperada durante a emissão"
        protected = list(sensitive_values(item.seller))
        if rural_property is not None:
            protected.extend(rural_property.sensitive_values())
        for value in protected:
            if value:
                message = message.replace(value, "[DADO PROTEGIDO]")
        return message
