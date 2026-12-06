from __future__ import annotations

from pathlib import Path

from playwright.async_api import Page

from certidoes_app.domain import CertificateKind, Seller
from certidoes_app.portals.base import ManualAttentionRequired, PortalDownload


class TrfPortal:
    kind = CertificateKind.TRF
    url = "https://sistemas.trf1.jus.br/certidao/#/solicitacao"

    async def emit(
        self,
        page: Page,
        seller: Seller,
        download_dir: Path,
    ) -> PortalDownload:
        raise ManualAttentionRequired("Esta certidão utiliza a extensão do Chrome")
