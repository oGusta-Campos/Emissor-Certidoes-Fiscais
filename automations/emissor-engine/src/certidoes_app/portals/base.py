from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from certidoes_app.domain import CertificateKind, Seller

if TYPE_CHECKING:
    from playwright.async_api import Page


class PortalError(RuntimeError):
    pass


class ManualAttentionRequired(PortalError):
    pass


class RecoverablePortalError(PortalError):
    pass


@dataclass(frozen=True, slots=True)
class PortalDownload:
    path: Path

    def __post_init__(self) -> None:
        path = Path(self.path)
        if not path.is_file():
            raise ValueError("Download inexistente")
        object.__setattr__(self, "path", path)


class CertificatePortal(Protocol):
    kind: CertificateKind

    async def emit(
        self,
        page: "Page",
        seller: Seller,
        download_dir: Path,
    ) -> PortalDownload:
        raise NotImplementedError
