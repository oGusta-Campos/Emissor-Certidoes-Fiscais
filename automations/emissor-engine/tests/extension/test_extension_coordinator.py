from __future__ import annotations

import asyncio
import time
from collections import deque
from datetime import date
from pathlib import Path

import pytest

from certidoes_app.domain import (
    CertificateKind,
    EmissionItem,
    EmissionRequest,
    EmissionResult,
    EmissionStatus,
    LegalEntity,
    Seller,
)
from certidoes_app.extension.coordinator import ExtensionEmissionCoordinator
from certidoes_app.extension.protocol import ExtensionEvent, ExtensionEventType
from certidoes_app.files import FileManager


class FakeBridge:
    def __init__(self, events: list[ExtensionEvent], connected: bool = True) -> None:
        self.events = deque(events)
        self.connected = connected
        self.activated = None
        self.cleared: list[str] = []
        self.cancelled = False

    def is_connected(self, max_age: float = 3.0) -> bool:
        return self.connected

    def activate(self, item) -> None:
        if self.cancelled:
            raise RuntimeError("A emissão foi cancelada")
        self.activated = item

    def next_event(self, item_id: str, timeout: float) -> ExtensionEvent:
        if not self.events:
            raise TimeoutError
        event = self.events.popleft()
        return ExtensionEvent(
            item_id,
            event.type,
            event.message,
            event.filename,
            request_id=event.request_id,
        )

    def clear(self, item_id: str) -> None:
        self.cleared.append(item_id)
        self.activated = None

    def run_cancelled(self) -> bool:
        return self.cancelled


class FakeDiagnostics:
    def __init__(self) -> None:
        self.entries: list[tuple[EmissionItem, str]] = []

    def write(self, item: EmissionItem, message: str) -> None:
        self.entries.append((item, message))


def seller() -> Seller:
    return Seller("Maria de Souza", "52998224725", "Ana de Souza", date(1980, 5, 2))


def request() -> EmissionRequest:
    return EmissionRequest("20.039", (seller(),), frozenset({CertificateKind.FEDERAL}))


def two_certificate_request() -> EmissionRequest:
    return EmissionRequest(
        "20.039",
        (seller(),),
        frozenset({CertificateKind.FEDERAL, CertificateKind.LABOR}),
    )


@pytest.mark.asyncio
async def test_assisted_cycle_moves_the_completed_pdf_and_clears_personal_data(
    tmp_path: Path,
) -> None:
    downloaded = tmp_path / "Downloads" / "certidao.pdf"
    downloaded.parent.mkdir()
    downloaded.write_bytes(b"%PDF-1.7\ncertidao federal")
    events = [
        ExtensionEvent("placeholder", ExtensionEventType.TAB_OPENED),
        ExtensionEvent("placeholder", ExtensionEventType.FILLED),
        ExtensionEvent(
            "placeholder",
            ExtensionEventType.WAITING_USER,
            "Confira os dados e clique em Emitir.",
        ),
        ExtensionEvent("placeholder", ExtensionEventType.DOWNLOAD_STARTED),
        ExtensionEvent(
            "placeholder",
            ExtensionEventType.DOWNLOAD_COMPLETE,
            filename=downloaded,
        ),
    ]
    bridge = FakeBridge(events)
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))
    updates: list[EmissionResult] = []

    results = await coordinator.run(request(), updates.append)

    assert [result.status for result in updates] == [
        EmissionStatus.OPENING_PORTAL,
        EmissionStatus.FILLING,
        EmissionStatus.WAITING_USER,
        EmissionStatus.WAITING_DOWNLOAD,
        EmissionStatus.ORGANIZING,
        EmissionStatus.COMPLETED,
    ]
    destination = results[0].pdf_path
    assert destination is not None
    assert destination.name == "1- CERTIDAO DE DEBITO FEDERAL.pdf"
    assert destination.read_bytes().startswith(b"%PDF-")
    assert bridge.activated is None
    assert len(bridge.cleared) == 1


@pytest.mark.asyncio
async def test_diagnostic_event_is_logged_without_changing_visible_progress(
    tmp_path: Path,
) -> None:
    downloaded = tmp_path / "certidao.pdf"
    downloaded.write_bytes(b"%PDF-1.7\ncertidao")
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.DIAGNOSTIC,
                '{"step":"field-verified","field":"federal-cpf"}',
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.DOWNLOAD_COMPLETE,
                filename=downloaded,
            ),
        ]
    )
    diagnostics = FakeDiagnostics()
    coordinator = ExtensionEmissionCoordinator(
        bridge,
        FileManager(tmp_path / "2026"),
        diagnostics=diagnostics,
    )
    updates: list[EmissionResult] = []

    results = await coordinator.run(request(), updates.append)

    assert results[0].status is EmissionStatus.COMPLETED
    assert diagnostics.entries == [
        (
            EmissionItem(seller(), CertificateKind.FEDERAL),
            '{"step":"field-verified","field":"federal-cpf"}',
        )
    ]
    assert all(update.message != diagnostics.entries[0][1] for update in updates)


@pytest.mark.asyncio
async def test_disconnected_extension_returns_safe_error(tmp_path: Path) -> None:
    bridge = FakeBridge([], connected=False)
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path))
    updates: list[EmissionResult] = []

    results = await coordinator.run(request(), updates.append)

    assert results[0].status is EmissionStatus.ERROR
    assert "extensão" in results[0].message.casefold()
    assert seller().cpf not in results[0].message


@pytest.mark.asyncio
async def test_invalid_download_becomes_error_and_does_not_create_destination(
    tmp_path: Path,
) -> None:
    downloaded = tmp_path / "arquivo.html"
    downloaded.write_text("erro do portal", encoding="utf-8")
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.DOWNLOAD_COMPLETE,
                filename=downloaded,
            )
        ]
    )
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))

    results = await coordinator.run(request(), lambda _result: None)

    assert results[0].status is EmissionStatus.ERROR
    assert not list((tmp_path / "2026").rglob("*.pdf"))


@pytest.mark.asyncio
async def test_manual_error_capture_is_saved_with_a_distinct_terminal_status(
    tmp_path: Path,
) -> None:
    captured = tmp_path / "captura.pdf"
    captured.write_bytes(b"%PDF-1.7\npagina de erro")
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.PORTAL_ERROR,
                "O portal não encontrou a certidão.",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_REQUESTED,
                request_id="capture-1",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_STARTED,
                request_id="capture-1",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_COMPLETE,
                filename=captured,
                request_id="capture-1",
            ),
        ]
    )
    coordinator = ExtensionEmissionCoordinator(
        bridge,
        FileManager(tmp_path / "2026"),
        portal_error_grace_seconds=90,
    )
    updates: list[EmissionResult] = []

    results = await coordinator.run(request(), updates.append)

    result = results[0]
    assert result.status is EmissionStatus.CAPTURED_ERROR
    assert result.pdf_path is not None
    assert result.pdf_path.name == (
        "1- CERTIDAO DE DEBITO FEDERAL (erro na emissao).pdf"
    )
    assert result.pdf_path.read_bytes().startswith(b"%PDF-")
    assert EmissionStatus.WAITING_USER in [update.status for update in updates]
    assert updates[-1] == result


@pytest.mark.asyncio
async def test_normal_download_is_never_misclassified_after_a_capture_request(
    tmp_path: Path,
) -> None:
    downloaded = tmp_path / "certidao.pdf"
    downloaded.write_bytes(b"%PDF-1.7\ncertidao normal")
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_REQUESTED,
                request_id="capture-1",
            ),
            ExtensionEvent("placeholder", ExtensionEventType.DOWNLOAD_STARTED),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.DOWNLOAD_COMPLETE,
                filename=downloaded,
            ),
        ]
    )
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))

    results = await coordinator.run(request(), lambda _result: None)

    assert results[0].status is EmissionStatus.COMPLETED
    assert results[0].pdf_path is not None
    assert "erro na emissão" not in results[0].pdf_path.name


@pytest.mark.asyncio
async def test_capture_completion_must_match_the_requested_correlation_id(
    tmp_path: Path,
) -> None:
    wrong_capture = tmp_path / "wrong.pdf"
    normal = tmp_path / "normal.pdf"
    wrong_capture.write_bytes(b"%PDF-1.7\ncaptura errada")
    normal.write_bytes(b"%PDF-1.7\ncertidao normal")
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_REQUESTED,
                request_id="capture-1",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_COMPLETE,
                filename=wrong_capture,
                request_id="capture-other",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.DOWNLOAD_COMPLETE,
                filename=normal,
            ),
        ]
    )
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))

    results = await coordinator.run(request(), lambda _result: None)

    assert results[0].status is EmissionStatus.COMPLETED
    assert wrong_capture.exists()


@pytest.mark.asyncio
async def test_capture_failure_returns_to_the_manual_window(tmp_path: Path) -> None:
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_REQUESTED,
                request_id="capture-1",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_FAILED,
                "Feche o DevTools e tente novamente.",
                request_id="capture-1",
            ),
            ExtensionEvent("placeholder", ExtensionEventType.SKIP_REQUESTED),
        ]
    )
    coordinator = ExtensionEmissionCoordinator(
        bridge,
        FileManager(tmp_path / "2026"),
        portal_error_grace_seconds=90,
    )
    updates: list[EmissionResult] = []

    results = await coordinator.run(request(), updates.append)

    assert results[0].status is EmissionStatus.SKIPPED
    assert any(
        update.status is EmissionStatus.WAITING_USER
        and "DevTools" in update.message
        for update in updates
    )


@pytest.mark.asyncio
async def test_stale_portal_error_does_not_cancel_an_active_capture(tmp_path: Path) -> None:
    captured = tmp_path / "captura.pdf"
    captured.write_bytes(b"%PDF-1.7\npagina de erro")
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_REQUESTED,
                request_id="capture-1",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.PORTAL_ERROR,
                "Evento atrasado do portal.",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_COMPLETE,
                filename=captured,
                request_id="capture-1",
            ),
        ]
    )
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))

    results = await coordinator.run(request(), lambda _result: None)

    assert results[0].status is EmissionStatus.CAPTURED_ERROR


@pytest.mark.asyncio
async def test_portal_error_waits_for_the_grace_period_before_failing(
    tmp_path: Path,
) -> None:
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.PORTAL_ERROR,
                "O portal não encontrou a certidão.",
            )
        ]
    )
    coordinator = ExtensionEmissionCoordinator(
        bridge,
        FileManager(tmp_path / "2026"),
        event_wait_seconds=0.002,
        max_item_seconds=1,
        portal_error_grace_seconds=0.01,
    )
    updates: list[EmissionResult] = []

    results = await coordinator.run(request(), updates.append)

    assert results[0].status is EmissionStatus.ERROR
    assert results[0].message == "O portal não encontrou a certidão."
    waiting = [update for update in updates if update.status is EmissionStatus.WAITING_USER]
    assert waiting
    assert "Salvar erro em PDF" in waiting[-1].message


@pytest.mark.asyncio
async def test_captured_error_is_not_retried_as_a_failure(tmp_path: Path) -> None:
    bridge = FakeBridge([])
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))
    item = EmissionItem(seller(), CertificateKind.FEDERAL)
    previous = (
        EmissionResult.captured_error(item, tmp_path / "erro.pdf"),
    )

    results = await coordinator.retry_failed(request(), previous, lambda _result: None)

    assert results == ()


@pytest.mark.asyncio
async def test_tjgo_first_degree_refusal_becomes_manual_attention(
    tmp_path: Path,
) -> None:
    downloaded = tmp_path / "CertidaoNegativaPositivaPublica.htm"
    downloaded.write_bytes(
        """<!doctype html>
        <meta content=\"text/html; charset=LATIN1\" http-equiv=\"CONTENT-TYPE\">
        <script>
        var mensagemErro = '<b>Atenção:</b> Esta certidão não pode ser emitida de forma automática.<br/>'
            + 'Isto ocorre porque pode haver algum processo vinculado ao requerente ou outro caso '
            + 'que exija análise para emissão, portanto dirija-se ao Cartório Distribuidor do Fórum local.';
        </script>
        """.encode("latin-1")
    )
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.DOWNLOAD_COMPLETE,
                filename=downloaded,
            )
        ]
    )
    tjgo_request = EmissionRequest(
        "20.039",
        (seller(),),
        frozenset({CertificateKind.TJGO_FIRST}),
    )
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))
    updates: list[EmissionResult] = []

    results = await coordinator.run(tjgo_request, updates.append)

    assert results[0].status is EmissionStatus.MANUAL_ATTENTION
    assert "não emite esta certidão pela internet" in results[0].message.casefold()
    assert "cartório distribuidor" in results[0].message.casefold()
    assert updates[-1] == results[0]
    assert downloaded.is_file()
    assert not list((tmp_path / "2026").rglob("*.pdf"))


@pytest.mark.asyncio
async def test_tjgo_second_degree_refusal_becomes_manual_attention(
    tmp_path: Path,
) -> None:
    downloaded = tmp_path / "CertidaoSegundoGrauNegativaPositivaPublica.htm"
    downloaded.write_bytes(
        """<!doctype html>
        <meta content=\"text/html; charset=LATIN1\" http-equiv=\"CONTENT-TYPE\">
        <script>
        var mensagemErro = '<b>Atenção:</b> Essa certidão não pode ser emitida de forma automática.<br/>'
            + 'Isto ocorre porque pode haver algum processo vinculado ao requerente ou outro caso '
            + 'que exija análise para emissão, portanto dirija-se ao Cartório Distribuidor do Fórum local.';
        </script>
        """.encode("latin-1")
    )
    bridge = FakeBridge(
        [ExtensionEvent("placeholder", ExtensionEventType.DOWNLOAD_COMPLETE, filename=downloaded)]
    )
    tjgo_request = EmissionRequest(
        "20.039",
        (seller(),),
        frozenset({CertificateKind.TJGO_SECOND}),
    )
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))

    results = await coordinator.run(tjgo_request, lambda _result: None)

    assert results[0].status is EmissionStatus.MANUAL_ATTENTION
    assert "cartório distribuidor" in results[0].message.casefold()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "body", "expected"),
    [
        (
            CertificateKind.TJGO_FIRST,
            "<title>Problema no pedido</title>Erro ao acessar o sistema SPG, favor tentar novamente mais tarde!",
            "SPG",
        ),
        (
            CertificateKind.TJGO_SECOND,
            "<title>Ocorreu um erro</title>Erro n. 838881416 - Ocorreu um erro, entre em contato com o suporte.",
            "erro técnico",
        ),
    ],
)
async def test_tjgo_technical_html_is_a_retryable_error(
    tmp_path: Path,
    kind: CertificateKind,
    body: str,
    expected: str,
) -> None:
    downloaded = tmp_path / "resposta-tjgo.htm"
    downloaded.write_bytes(body.encode("latin-1"))
    bridge = FakeBridge(
        [ExtensionEvent("placeholder", ExtensionEventType.DOWNLOAD_COMPLETE, filename=downloaded)]
    )
    tjgo_request = EmissionRequest("20.039", (seller(),), frozenset({kind}))
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))

    results = await coordinator.run(tjgo_request, lambda _result: None)

    assert results[0].status is EmissionStatus.ERROR
    assert expected.casefold() in results[0].message.casefold()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind",
    [CertificateKind.TJGO_FIRST, CertificateKind.TJGO_SECOND],
)
async def test_tjgo_manual_block_waits_until_the_error_page_is_saved(
    tmp_path: Path,
    kind: CertificateKind,
) -> None:
    captured = tmp_path / "captura.pdf"
    captured.write_bytes(b"%PDF-1.7\npagina de erro")
    class DelayedAfterBlockBridge(FakeBridge):
        def __init__(self, events: list[ExtensionEvent]) -> None:
            super().__init__(events)
            self.calls = 0
            self.delayed_requests: set[str] = set()

        def next_event(self, item_id: str, timeout: float) -> ExtensionEvent:
            self.calls += 1
            next_event = self.events[0] if self.events else None
            if (
                next_event is not None
                and next_event.type is ExtensionEventType.CAPTURE_REQUESTED
                and next_event.request_id not in self.delayed_requests
            ):
                self.delayed_requests.add(next_event.request_id)
                time.sleep(0.02)
                raise TimeoutError
            return super().next_event(item_id, timeout)

    bridge = DelayedAfterBlockBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.MANUAL_BLOCKED,
                "O TJGO não emitiu a certidão. Salve a página de erro.",
            ),
            ExtensionEvent("placeholder", ExtensionEventType.DOWNLOAD_STARTED),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.PORTAL_ERROR,
                "Evento atrasado do portal.",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_REQUESTED,
                request_id="capture-1",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_FAILED,
                "Falha transitória na captura.",
                request_id="capture-1",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_REQUESTED,
                request_id="capture-2",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.MANUAL_BLOCKED,
                "Aviso repetido após reconexão.",
            ),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.CAPTURE_COMPLETE,
                filename=captured,
                request_id="capture-2",
            ),
        ]
    )
    tjgo_request = EmissionRequest("20.039", (seller(),), frozenset({kind}))
    coordinator = ExtensionEmissionCoordinator(
        bridge,
        FileManager(tmp_path / "2026"),
        max_item_seconds=0.01,
        event_wait_seconds=0.005,
        portal_error_grace_seconds=0.005,
    )
    updates: list[EmissionResult] = []

    results = await asyncio.wait_for(
        coordinator.run(tjgo_request, updates.append),
        timeout=0.5,
    )

    assert results[0].status is EmissionStatus.CAPTURED_ERROR
    assert EmissionStatus.WAITING_USER in [update.status for update in updates]
    assert EmissionStatus.MANUAL_ATTENTION not in [update.status for update in updates]
    assert EmissionStatus.ERROR not in [update.status for update in updates]
    assert results[0].pdf_path is not None
    assert results[0].pdf_path.name.endswith("(erro na emissao).pdf")


@pytest.mark.asyncio
async def test_tjgo_first_degree_unrelated_html_remains_an_error(
    tmp_path: Path,
) -> None:
    downloaded = tmp_path / "CertidaoNegativaPositivaPublica.htm"
    downloaded.write_text(
        "<html><body>O sistema não emitirá certidões positivas.</body></html>",
        encoding="latin-1",
    )
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.DOWNLOAD_COMPLETE,
                filename=downloaded,
            )
        ]
    )
    tjgo_request = EmissionRequest(
        "20.039",
        (seller(),),
        frozenset({CertificateKind.TJGO_FIRST}),
    )
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))

    results = await coordinator.run(tjgo_request, lambda _result: None)

    assert results[0].status is EmissionStatus.ERROR


@pytest.mark.asyncio
async def test_retry_processes_only_previous_errors(tmp_path: Path) -> None:
    downloaded = tmp_path / "certidao.pdf"
    downloaded.write_bytes(b"%PDF-1.7\ncertidao")
    bridge = FakeBridge(
        [
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.DOWNLOAD_COMPLETE,
                filename=downloaded,
            )
        ]
    )
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))
    item = EmissionItem(seller(), CertificateKind.FEDERAL)
    previous = (EmissionResult.error(item, "Falha anterior"),)

    results = await coordinator.retry_failed(request(), previous, lambda _result: None)

    assert len(results) == 1
    assert results[0].status is EmissionStatus.COMPLETED


@pytest.mark.asyncio
async def test_skipping_an_item_continues_with_the_next_certificate(
    tmp_path: Path,
) -> None:
    downloaded = tmp_path / "certidao.pdf"
    downloaded.write_bytes(b"%PDF-1.7\ncertidao trabalhista")
    bridge = FakeBridge(
        [
            ExtensionEvent("placeholder", ExtensionEventType.SKIP_REQUESTED),
            ExtensionEvent(
                "placeholder",
                ExtensionEventType.DOWNLOAD_COMPLETE,
                filename=downloaded,
            ),
        ]
    )
    coordinator = ExtensionEmissionCoordinator(
        bridge,
        FileManager(tmp_path / "2026"),
        event_wait_seconds=0.01,
        max_item_seconds=0.02,
    )
    updates: list[EmissionResult] = []

    results = await coordinator.run(two_certificate_request(), updates.append)

    assert [result.status for result in results] == [
        EmissionStatus.SKIPPED,
        EmissionStatus.COMPLETED,
    ]
    assert results[0].message == "Pulada pelo usuário."
    assert results[1].pdf_path is not None
    assert results[1].pdf_path.name == "2- CERTIDAO DE DEBITO TRABALHISTA.pdf"
    assert len(bridge.cleared) == 2


@pytest.mark.asyncio
async def test_company_queue_omits_first_degree_certificate(tmp_path: Path) -> None:
    company = LegalEntity("Empresa Exemplo Ltda", "11222333000181")
    company_request = EmissionRequest(
        "20.039",
        (company,),
        frozenset({CertificateKind.TJGO_FIRST, CertificateKind.FEDERAL}),
    )
    bridge = FakeBridge([ExtensionEvent("placeholder", ExtensionEventType.SKIP_REQUESTED)])
    coordinator = ExtensionEmissionCoordinator(bridge, FileManager(tmp_path / "2026"))

    results = await coordinator.run(company_request, lambda _result: None)

    assert [result.item.kind for result in results] == [CertificateKind.FEDERAL]


@pytest.mark.asyncio
async def test_cancelled_run_stops_without_starting_remaining_certificates(
    tmp_path: Path,
) -> None:
    class CancellingBridge(FakeBridge):
        def next_event(self, item_id: str, timeout: float) -> ExtensionEvent:
            self.cancelled = True
            self.activated = None
            raise RuntimeError("A certidão não está ativa")

    bridge = CancellingBridge([])
    coordinator = ExtensionEmissionCoordinator(
        bridge,
        FileManager(tmp_path / "2026"),
    )
    updates: list[EmissionResult] = []

    results = await coordinator.run(two_certificate_request(), updates.append)

    assert results == ()
    assert [update.status for update in updates] == [EmissionStatus.OPENING_PORTAL]
    assert len(bridge.cleared) == 1
