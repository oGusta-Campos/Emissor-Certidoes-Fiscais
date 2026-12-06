from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, AsyncContextManager, Protocol

from certidoes_app.domain import (
    CertificateKind,
    CertificateHolder,
    EmissionItem,
    EmissionRequest,
    EmissionResult,
    EmissionStatus,
    PropertyScope,
    eligible_items,
    is_property_certificate,
    sensitive_values,
)
from certidoes_app.files import FileManager, validate_pdf
from certidoes_app.portals.base import (
    CertificatePortal,
    ManualAttentionRequired,
)


class PageFactory(Protocol):
    def new_page(self) -> AsyncContextManager[Any]:
        raise NotImplementedError


UpdateCallback = Callable[[EmissionResult], None]


class EmissionCoordinator:
    def __init__(
        self,
        portals: Mapping[CertificateKind, CertificatePortal],
        files: FileManager,
        pages: PageFactory,
    ) -> None:
        self._portals = dict(portals)
        self._files = files
        self._pages = pages

    async def run(
        self,
        request: EmissionRequest,
        on_update: UpdateCallback,
    ) -> tuple[EmissionResult, ...]:
        results: list[EmissionResult] = []
        for item in eligible_items(request):
            result = await self._run_item(
                request.order_number,
                item,
                request.property_scope,
                len(request.properties),
                request.sellers,
                on_update,
            )
            results.append(result)
        return tuple(results)

    async def retry_failed(
        self,
        request: EmissionRequest,
        previous_results: Sequence[EmissionResult],
        on_update: UpdateCallback,
    ) -> tuple[EmissionResult, ...]:
        retried: list[EmissionResult] = []
        for previous in previous_results:
            if previous.status is not EmissionStatus.ERROR:
                continue
            result = await self._run_item(
                request.order_number,
                previous.item,
                request.property_scope,
                len(request.properties),
                request.sellers,
                on_update,
            )
            retried.append(result)
        return tuple(retried)

    async def _run_item(
        self,
        order_number: str,
        item: EmissionItem,
        property_scope: PropertyScope,
        property_count: int,
        all_sellers: Sequence[CertificateHolder],
        on_update: UpdateCallback,
    ) -> EmissionResult:
        on_update(EmissionResult.emitting(item))
        try:
            result = await self._emit_one(
                order_number, item, property_scope, property_count, all_sellers
            )
        except ManualAttentionRequired as error:
            result = EmissionResult.manual_attention(item, self._safe_message(error, item))
        except Exception as error:
            result = EmissionResult.error(item, self._safe_message(error, item))
        on_update(result)
        return result

    async def _emit_one(
        self,
        order_number: str,
        item: EmissionItem,
        property_scope: PropertyScope,
        property_count: int,
        all_sellers: Sequence[CertificateHolder],
    ) -> EmissionResult:
        portal = self._portals.get(item.kind)
        if portal is None:
            raise RuntimeError("Automação não configurada para esta certidão")

        with tempfile.TemporaryDirectory(prefix="emissor-certidoes-") as temporary:
            download_dir = Path(temporary)
            async with self._pages.new_page() as page:
                download = await portal.emit(page, item.seller, download_dir)
            validate_pdf(download.path)
            if is_property_certificate(item.kind):
                filename_suffix = (
                    item.seller.display_name
                    if item.kind is CertificateKind.RURAL_CCIR
                    and item.property is not None
                    and item.property.additional_certificate_holders
                    else ""
                )
                destinations = [
                    self._files.reserve_pdf(
                        order_number,
                        seller,
                        item.kind,
                        property_scope=property_scope,
                        matricula=(
                            item.property.matricula
                            if item.property is not None
                            else None
                        ),
                        append_matricula=(
                            item.property is not None
                            and property_count > 1
                        ),
                        filename_suffix=filename_suffix,
                    )
                    for seller in all_sellers
                ]
                copied: list[Path] = []
                try:
                    for destination in destinations:
                        shutil.copy2(download.path, destination)
                        copied.append(destination)
                except OSError:
                    for destination in copied:
                        destination.unlink(missing_ok=True)
                    raise
                if destinations:
                    return EmissionResult.completed(
                        item, destinations[0], tuple(destinations)
                    )
            destination = self._files.reserve_pdf(
                order_number,
                item.seller,
                item.kind,
                property_scope=property_scope,
                property_suffix=item.property_suffix,
                matricula=item.property.matricula if item.property else None,
                append_matricula=property_count > 1,
                filename_suffix=(
                    item.seller.display_name
                    if item.kind is CertificateKind.MUNICIPAL_PROPERTY
                    and item.property is not None
                    and item.property.additional_certificate_holders
                    else ""
                ),
            )
            shutil.move(str(download.path), destination)
            return EmissionResult.completed(item, destination)

    @staticmethod
    def _safe_message(error: Exception, item: EmissionItem) -> str:
        message = str(error).strip() or "Falha inesperada durante a emissão"
        for value in sensitive_values(item.seller):
            if value:
                message = message.replace(value, "[DADO PROTEGIDO]")
        return message
