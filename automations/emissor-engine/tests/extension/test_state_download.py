from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/state_download.js")


def valid_message() -> dict:
    return {
        "type": "state-download",
        "item_id": "item-1",
        "request": {
            "url": "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp",
            "method": "POST",
            "body": "Certidao.NumeroDocumentoCPF=52998224725",
        },
    }


async def options_for(message: dict, active_item: dict, sender_tab: int, work_tab: int):
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        source = SCRIPT.read_text(encoding="utf-8") if SCRIPT.exists() else ""
        if source:
            await page.add_script_tag(content=source)
        result = await page.evaluate(
            """args => globalThis.StateDownload?.optionsFor(
                args.message,
                args.senderTab,
                args.activeItem,
                args.workTab
            ) ?? null""",
            {
                "message": message,
                "senderTab": sender_tab,
                "activeItem": active_item,
                "workTab": work_tab,
            },
        )
        await browser.close()
        return result


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "certificate_url",
    [
        "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp",
        "https://sefaz.go.gov.br/Certidao/Emissao/certidao.asp",
    ],
)
async def test_state_download_builds_exact_post_options_for_active_tab(
    certificate_url: str,
) -> None:
    message = valid_message()
    message["request"]["url"] = certificate_url
    result = await options_for(
        message,
        {"item_id": "item-1", "kind": "STATE"},
        17,
        17,
    )

    assert result == {
        "url": certificate_url,
        "method": "POST",
        "body": "Certidao.NumeroDocumentoCPF=52998224725",
        "headers": [
            {
                "name": "Content-Type",
                "value": "application/x-www-form-urlencoded",
            }
        ],
        "saveAs": False,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change", "active_item", "sender_tab", "work_tab"),
    [
        ({"url": "https://example.com/Certidao/Emissao/certidao.asp"}, {"item_id": "item-1", "kind": "STATE"}, 17, 17),
        ({"url": "http://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp"}, {"item_id": "item-1", "kind": "STATE"}, 17, 17),
        ({"url": "https://www.sefaz.go.gov.br/outro.asp"}, {"item_id": "item-1", "kind": "STATE"}, 17, 17),
        ({"method": "GET"}, {"item_id": "item-1", "kind": "STATE"}, 17, 17),
        ({"body": ""}, {"item_id": "item-1", "kind": "STATE"}, 17, 17),
        ({"item_id": "outro-item"}, {"item_id": "item-1", "kind": "STATE"}, 17, 17),
        ({}, {"item_id": "item-1", "kind": "FEDERAL"}, 17, 17),
        ({}, {"item_id": "item-1", "kind": "STATE"}, 18, 17),
    ],
)
async def test_state_download_rejects_untrusted_request(
    change: dict,
    active_item: dict,
    sender_tab: int,
    work_tab: int,
) -> None:
    message = valid_message()
    if "item_id" in change:
        message["item_id"] = change["item_id"]
    else:
        message["request"].update(change)

    result = await options_for(message, active_item, sender_tab, work_tab)

    assert result is None


@pytest.mark.asyncio
async def test_state_download_starts_valid_request_and_returns_download_id() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)
        result = await page.evaluate(
            """async args => {
                if (typeof StateDownload.start !== "function") {
                    return {outcome: null, receivedOptions: null};
                }
                window.receivedOptions = null;
                const download = async options => {
                    window.receivedOptions = options;
                    return 41;
                };
                const outcome = await StateDownload.start(
                    args.message,
                    17,
                    args.activeItem,
                    17,
                    download
                );
                return {outcome, receivedOptions: window.receivedOptions};
            }""",
            {
                "message": valid_message(),
                "activeItem": {"item_id": "item-1", "kind": "STATE"},
            },
        )

        assert result == {
            "outcome": {"accepted": True, "downloadId": 41},
            "receivedOptions": {
                "url": "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp",
                "method": "POST",
                "body": "Certidao.NumeroDocumentoCPF=52998224725",
                "headers": [
                    {
                        "name": "Content-Type",
                        "value": "application/x-www-form-urlencoded",
                    }
                ],
                "saveAs": False,
            },
        }
        await browser.close()


@pytest.mark.asyncio
async def test_state_download_reports_api_failure() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)
        result = await page.evaluate(
            """async args => typeof StateDownload.start === "function"
                ? StateDownload.start(
                    args.message,
                    17,
                    args.activeItem,
                    17,
                    async () => { throw new Error('network failed'); }
                )
                : null""",
            {
                "message": valid_message(),
                "activeItem": {"item_id": "item-1", "kind": "STATE"},
            },
        )

        assert result == {"accepted": False, "reason": "download-failed"}
        await browser.close()
