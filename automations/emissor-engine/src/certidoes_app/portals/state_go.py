from __future__ import annotations

from pathlib import Path

from playwright.async_api import Page

from certidoes_app.domain import CertificateKind, Seller
from certidoes_app.portals.base import PortalDownload
from certidoes_app.portals.browser import capture_download, ensure_portal_available


class StateGoPortal:
    kind = CertificateKind.STATE
    url = "https://www.sefaz.go.gov.br/Certidao/Emissao/"

    async def fill_form(self, page: Page, seller: Seller) -> None:
        await page.locator('[id="Certidao.TipoDocumentoCPF"]').check()
        await page.locator('[id="Certidao.NumeroDocumentoCPF"]').fill(seller.cpf)
        await page.locator('[id="Certidao.EspolioN"]').check()

    async def emit(
        self,
        page: Page,
        seller: Seller,
        download_dir: Path,
    ) -> PortalDownload:
        await page.goto(self.url, wait_until="domcontentloaded", timeout=60_000)
        await ensure_portal_available(page)
        await self.fill_form(page, seller)
        trigger = page.locator('input[type="submit"][value="Emitir"]')
        return await capture_download(page, trigger, download_dir)
