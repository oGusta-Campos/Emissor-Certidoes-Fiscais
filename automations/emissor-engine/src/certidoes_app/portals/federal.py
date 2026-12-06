from __future__ import annotations

import re
from pathlib import Path

from playwright.async_api import Page

from certidoes_app.domain import CertificateKind, Seller
from certidoes_app.portals.base import PortalDownload
from certidoes_app.portals.browser import capture_download, ensure_portal_available


class FederalPortal:
    kind = CertificateKind.FEDERAL
    url = "https://servicos.receitafederal.gov.br/servico/certidoes/#/home"

    async def fill_form(self, page: Page, seller: Seller) -> None:
        await page.locator('input[name="niContribuinte"]').fill(seller.cpf)
        await page.locator('input[name="dataNascimento"]').fill(
            seller.birth_date.strftime("%d/%m/%Y")
        )

    async def emit(
        self,
        page: Page,
        seller: Seller,
        download_dir: Path,
    ) -> PortalDownload:
        await page.goto(self.url, wait_until="domcontentloaded", timeout=60_000)
        await ensure_portal_available(page)
        accept = page.get_by_role("button", name="Aceitar")
        if await accept.count():
            await accept.first.click()
        if not await page.locator('input[name="niContribuinte"]').count():
            await page.get_by_text(re.compile(r"Pessoa F.sica", re.IGNORECASE), exact=True).click()
        await page.locator('input[name="niContribuinte"]').wait_for(timeout=30_000)
        await self.fill_form(page, seller)
        trigger = page.get_by_role(
            "button", name=re.compile(r"Emitir Certid.o", re.IGNORECASE)
        )
        return await capture_download(page, trigger, download_dir)
