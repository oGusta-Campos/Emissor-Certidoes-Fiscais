from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/content/page_ready.js")


@pytest.mark.asyncio
async def test_page_ready_reports_the_current_document_without_page_data() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.route(
            "https://sistemas.trf1.jus.br/**",
            lambda route: route.fulfill(body="<main>formulário</main>", content_type="text/html"),
        )
        await page.add_init_script(
            """
                window.reportedMessages = [];
                window.chrome = {
                    runtime: {
                        sendMessage: async message => window.reportedMessages.push(message)
                    }
                };
            """
        )
        await page.goto("https://sistemas.trf1.jus.br/certidao/#/solicitacao")
        await page.add_script_tag(path=SCRIPT)

        messages = await page.evaluate("window.reportedMessages")
        await browser.close()

    assert messages == [
        {
            "type": "portal-document-ready",
            "url": "https://sistemas.trf1.jus.br/certidao/#/solicitacao",
        }
    ]
