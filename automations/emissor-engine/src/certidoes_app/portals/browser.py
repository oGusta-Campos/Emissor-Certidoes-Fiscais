from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from playwright.async_api import (
    Browser,
    Locator,
    Page,
    Playwright,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from certidoes_app.portals.base import (
    ManualAttentionRequired,
    PortalDownload,
    RecoverablePortalError,
)


class BrowserSession:
    def __init__(self, *, headless: bool) -> None:
        self.headless = headless
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    async def __aenter__(self) -> "BrowserSession":
        await self.start()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def start(self) -> None:
        if self._browser is not None:
            return
        self._playwright = await async_playwright().start()
        launch_options: dict[str, object] = {"headless": self.headless}
        if not self.headless:
            launch_options["channel"] = "chrome"
        self._browser = await self._playwright.chromium.launch(**launch_options)

    async def close(self) -> None:
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    @asynccontextmanager
    async def new_page(self) -> AsyncIterator[Page]:
        await self.start()
        if self._browser is None:
            raise RuntimeError("Navegador não iniciado")
        context = await self._browser.new_context(accept_downloads=True)
        page = await context.new_page()
        try:
            yield page
        finally:
            await context.close()


async def ensure_portal_available(page: Page) -> None:
    body_text = (await page.locator("body").inner_text()).casefold()
    if "acesso negado" in body_text or "access denied" in body_text:
        raise ManualAttentionRequired(
            "O portal bloqueou o navegador automatizado; tente novamente com o navegador visível"
        )


async def capture_download(
    page: Page,
    trigger: Locator,
    download_dir: Path,
    *,
    timeout_ms: int = 60_000,
) -> PortalDownload:
    download_dir.mkdir(parents=True, exist_ok=True)
    try:
        async with page.expect_download(timeout=timeout_ms) as download_info:
            await trigger.click()
        download = await download_info.value
    except PlaywrightTimeoutError as error:
        body_text = (await page.locator("body").inner_text()).casefold()
        if any(term in body_text for term in ("positiva", "dirigir-se", "presencial")):
            raise ManualAttentionRequired(
                "O portal informou que esta certidão exige atendimento manual"
            ) from error
        raise RecoverablePortalError(
            "O portal não iniciou o download da certidão no tempo esperado"
        ) from error

    filename = Path(download.suggested_filename or "certidao.pdf").name
    target = download_dir / filename
    await download.save_as(target)
    return PortalDownload(target)
