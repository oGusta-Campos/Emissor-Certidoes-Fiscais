from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/preparation_retry.js")


@pytest.mark.asyncio
async def test_preparation_retry_repeats_a_transient_tab_message_failure_once() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        if SCRIPT.exists():
            await page.add_script_tag(path=SCRIPT)

        result = await page.evaluate(
            """async () => {
                let calls = 0;
                const value = await globalThis.PreparationRetry?.once(async () => {
                    calls += 1;
                    if (calls === 1) throw new Error("Receiving end does not exist");
                    return "prepared";
                }, () => Promise.resolve());
                return {calls, value};
            }"""
        )

        assert result == {"calls": 2, "value": "prepared"}
        await browser.close()
