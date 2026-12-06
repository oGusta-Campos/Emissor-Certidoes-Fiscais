from __future__ import annotations

from pathlib import Path

from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError

from certidoes_app.domain import CertificateKind, Seller
from certidoes_app.portals.base import ManualAttentionRequired, PortalDownload
from certidoes_app.portals.browser import capture_download, ensure_portal_available


class _TjgoPortal:
    async def fill_common(self, page: Page, seller: Seller) -> None:
        await page.locator("#Nome").fill(seller.full_name)
        await page.locator("#Cpf").fill(seller.cpf)
        await page.locator("#NomeMae").fill(seller.mother_name)
        await page.locator("#DataNascimento").fill(seller.birth_date.strftime("%d/%m/%Y"))

    async def _wait_for_turnstile(self, page: Page) -> None:
        token = page.locator('input[name="cf-turnstile-response"]')
        if not await token.count():
            return
        try:
            await page.wait_for_function(
                """() => {
                    const field = document.querySelector('input[name="cf-turnstile-response"]');
                    return field && field.value.length > 0;
                }""",
                timeout=15_000,
            )
        except PlaywrightTimeoutError as error:
            raise ManualAttentionRequired(
                "O TJGO solicitou uma verificação de segurança no navegador"
            ) from error

    async def _submit(self, page: Page, download_dir: Path) -> PortalDownload:
        await self._wait_for_turnstile(page)
        trigger = page.locator('input[name="imgSubmeter"][value="Gerar Certidão"]')
        return await capture_download(page, trigger, download_dir)


class TjgoFirstPortal(_TjgoPortal):
    kind = CertificateKind.TJGO_FIRST
    url = (
        "https://projudi.tjgo.jus.br/CertidaoNegativaPositivaPublica"
        "?PaginaAtual=1&TipoArea=1&InteressePessoal=&Territorio=&Finalidade="
    )

    async def fill_form(self, page: Page, seller: Seller) -> None:
        await self.fill_common(page, seller)
        comarca = page.locator("#Comarca")
        if await comarca.count() and await comarca.is_visible():
            await comarca.fill("")

    async def emit(
        self,
        page: Page,
        seller: Seller,
        download_dir: Path,
    ) -> PortalDownload:
        await page.goto(self.url, wait_until="domcontentloaded", timeout=60_000)
        await ensure_portal_available(page)
        await self.fill_form(page, seller)
        return await self._submit(page, download_dir)


class TjgoSecondPortal(_TjgoPortal):
    kind = CertificateKind.TJGO_SECOND
    url = (
        "https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublica"
        "?PaginaAtual=1"
    )

    async def fill_form(self, page: Page, seller: Seller) -> None:
        await self.fill_common(page, seller)
        await page.locator('[name="TipoArea"][value="1"]').check()

    async def emit(
        self,
        page: Page,
        seller: Seller,
        download_dir: Path,
    ) -> PortalDownload:
        await page.goto(self.url, wait_until="domcontentloaded", timeout=60_000)
        await ensure_portal_available(page)
        await self.fill_form(page, seller)
        return await self._submit(page, download_dir)
