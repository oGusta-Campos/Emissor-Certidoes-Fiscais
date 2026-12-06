from __future__ import annotations

from pathlib import Path

from playwright.async_api import Page

from certidoes_app.domain import CertificateKind, Seller
from certidoes_app.portals.base import ManualAttentionRequired, PortalDownload
from certidoes_app.portals.browser import capture_download, ensure_portal_available


class LaborPortal:
    kind = CertificateKind.LABOR
    url = "https://cndt-certidao.tst.jus.br/inicio.faces"

    async def fill_form(self, page: Page, seller: Seller) -> None:
        await page.locator('[id="gerarCertidaoForm:cpfCnpj"]').fill(seller.cpf)

    async def emit(
        self,
        page: Page,
        seller: Seller,
        download_dir: Path,
    ) -> PortalDownload:
        await page.goto(self.url, wait_until="domcontentloaded", timeout=60_000)
        await ensure_portal_available(page)
        cpf = page.locator('[id="gerarCertidaoForm:cpfCnpj"]')
        if not await cpf.count():
            await page.locator('input[type="submit"][value*="Emitir"]').first.click()
            await cpf.wait_for(timeout=30_000)
        await self.fill_form(page, seller)
        challenge = page.locator("#idCampoResposta")
        if await challenge.count() and await challenge.is_visible():
            raise ManualAttentionRequired(
                "O TST exige a digitação dos caracteres exibidos na imagem"
            )
        trigger = page.locator('[id="gerarCertidaoForm:btnEmitirCertidao"]')
        return await capture_download(page, trigger, download_dir)
