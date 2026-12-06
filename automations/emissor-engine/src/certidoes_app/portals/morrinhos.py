from __future__ import annotations

from pathlib import Path

from playwright.async_api import Page

from certidoes_app.domain import CertificateKind, Seller
from certidoes_app.portals.base import ManualAttentionRequired, PortalDownload


class MorrinhosPropertyPortal:
    kind = CertificateKind.MUNICIPAL_PROPERTY
    url = (
        "https://morrinhos.prodataweb.inf.br/sig/app.html"
        "#/servicosonline/debito-imovel"
    )

    async def emit(
        self,
        page: Page,
        seller: Seller,
        download_dir: Path,
    ) -> PortalDownload:
        raise ManualAttentionRequired("Esta certidão utiliza a extensão do Chrome")


class MorrinhosContributorPortal(MorrinhosPropertyPortal):
    kind = CertificateKind.MUNICIPAL_CONTRIBUTOR
    url = (
        "https://morrinhos.prodataweb.inf.br/sig/app.html"
        "#/servicosonline/debito-contribuinte"
    )
