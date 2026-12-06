from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

import pytest

from certidoes_app.coordinator import EmissionCoordinator
from certidoes_app.domain import (
    CertificateKind,
    EmissionRequest,
    EmissionResult,
    EmissionStatus,
    Seller,
)
from certidoes_app.files import FileManager
from certidoes_app.portals.base import PortalDownload, RecoverablePortalError


class FakePageFactory:
    @asynccontextmanager
    async def new_page(self) -> AsyncIterator[object]:
        yield object()


class FakePortal:
    def __init__(self, kind: CertificateKind, outcomes: list[str] | None = None) -> None:
        self.kind = kind
        self.outcomes = list(outcomes or ["pdf"])
        self.calls = 0

    async def emit(self, page: object, seller: Seller, download_dir: Path) -> PortalDownload:
        outcome = self.outcomes[min(self.calls, len(self.outcomes) - 1)]
        self.calls += 1
        if outcome == "error":
            raise RecoverablePortalError("Portal temporariamente indisponível")
        path = download_dir / f"{self.kind.name}.pdf"
        path.write_bytes(b"%PDF-1.7\ncertidao")
        return PortalDownload(path)


def valid_seller() -> Seller:
    return Seller(
        full_name="Maria de Souza",
        cpf="52998224725",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )


def request_for(*kinds: CertificateKind) -> EmissionRequest:
    return EmissionRequest(
        order_number="20.039",
        sellers=(valid_seller(),),
        certificates=frozenset(kinds),
    )


@pytest.mark.asyncio
async def test_failure_does_not_stop_remaining_items(tmp_path: Path) -> None:
    portals = {
        CertificateKind.FEDERAL: FakePortal(CertificateKind.FEDERAL),
        CertificateKind.LABOR: FakePortal(CertificateKind.LABOR, ["error"]),
        CertificateKind.STATE: FakePortal(CertificateKind.STATE),
    }
    coordinator = EmissionCoordinator(portals, FileManager(tmp_path), FakePageFactory())
    updates: list[EmissionResult] = []

    results = await coordinator.run(
        request_for(CertificateKind.FEDERAL, CertificateKind.LABOR, CertificateKind.STATE),
        updates.append,
    )

    assert [result.status for result in results] == [
        EmissionStatus.COMPLETED,
        EmissionStatus.ERROR,
        EmissionStatus.COMPLETED,
    ]
    assert results[0].pdf_path is not None and results[0].pdf_path.is_file()
    assert results[2].pdf_path is not None and results[2].pdf_path.is_file()
    assert len(updates) == 6


@pytest.mark.asyncio
async def test_retry_runs_only_failed_items(tmp_path: Path) -> None:
    federal = FakePortal(CertificateKind.FEDERAL)
    labor = FakePortal(CertificateKind.LABOR, ["error", "pdf"])
    portals = {CertificateKind.FEDERAL: federal, CertificateKind.LABOR: labor}
    coordinator = EmissionCoordinator(portals, FileManager(tmp_path), FakePageFactory())
    request = request_for(CertificateKind.FEDERAL, CertificateKind.LABOR)
    previous = await coordinator.run(request, lambda result: None)

    retried = await coordinator.retry_failed(request, previous, lambda result: None)

    assert len(retried) == 1
    assert retried[0].item.kind is CertificateKind.LABOR
    assert retried[0].status is EmissionStatus.COMPLETED
    assert federal.calls == 1
    assert labor.calls == 2
