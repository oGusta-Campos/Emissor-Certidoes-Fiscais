from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/municipal_property_download.js")


def valid_message(
    body: str = "",
    url: str = "https://morrinhos.prodataweb.inf.br/sig/jasperservlet",
) -> dict:
    return {
        "type": "municipal-property-download",
        "item_id": "item-1",
        "request": {
            "url": url,
            "method": "POST",
            "body": body,
        },
    }


async def options_for(
    message: dict,
    active_item: dict,
    sender_tab: int = 17,
    work_tab: int = 17,
):
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        source = SCRIPT.read_text(encoding="utf-8") if SCRIPT.exists() else ""
        if source:
            await page.add_script_tag(content=source)
        result = await page.evaluate(
            """args => globalThis.MunicipalPropertyDownload?.optionsFor(
                args.message, args.senderTab, args.activeItem, args.workTab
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
@pytest.mark.parametrize("body", ["", "report=ready"])
@pytest.mark.parametrize(
    "kind", ["MUNICIPAL_PROPERTY", "MUNICIPAL_CONTRIBUTOR"]
)
async def test_municipal_download_builds_exact_post_options(
    body: str,
    kind: str,
) -> None:
    result = await options_for(
        valid_message(body),
        {"item_id": "item-1", "kind": kind},
    )

    assert result == {
        "url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet",
        "method": "POST",
        "body": body,
        "headers": [
            {"name": "Content-Type", "value": "application/x-www-form-urlencoded"}
        ],
        "saveAs": False,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=$1786364731858",
        "https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=1786364731858",
    ],
)
async def test_municipal_download_accepts_the_official_timestamp(url: str) -> None:
    result = await options_for(
        valid_message("report=ready", url),
        {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"},
    )

    assert result is not None
    assert result["url"] == url
    assert result["method"] == "POST"
    assert result["body"] == "report=ready"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change", "active_item", "sender_tab", "work_tab"),
    [
        ({"url": "http://morrinhos.prodataweb.inf.br/sig/jasperservlet"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"url": "https://example.com/sig/jasperservlet"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"url": "https://morrinhos.prodataweb.inf.br:444/sig/jasperservlet"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"url": "https://user:pass@morrinhos.prodataweb.inf.br/sig/jasperservlet"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"url": "https://morrinhos.prodataweb.inf.br/sig/outro"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet?x=1"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=x"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=1&x=2"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=1&timestamp=2"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet#x"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"method": "GET"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"body": None}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({"item_id": "other"}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 17, 17),
        ({}, {"item_id": "item-1", "kind": "FEDERAL"}, 17, 17),
        ({}, {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"}, 18, 17),
    ],
)
async def test_municipal_download_rejects_untrusted_request(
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

    assert await options_for(message, active_item, sender_tab, work_tab) is None


@pytest.mark.asyncio
async def test_municipal_download_starts_and_reports_api_failure() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        source = SCRIPT.read_text(encoding="utf-8") if SCRIPT.exists() else ""
        if source:
            await page.add_script_tag(content=source)
        result = await page.evaluate(
            """async args => {
                if (typeof globalThis.MunicipalPropertyDownload?.start !== 'function') {
                    return null;
                }
                let receivedOptions = null;
                const success = await MunicipalPropertyDownload.start(
                    args.message, 17, args.activeItem, 17,
                    async options => { receivedOptions = options; return 63; }
                );
                const failure = await MunicipalPropertyDownload.start(
                    args.message, 17, args.activeItem, 17,
                    async () => { throw new Error('network failed'); }
                );
                return {success, failure, receivedOptions};
            }""",
            {
                "message": valid_message(),
                "activeItem": {"item_id": "item-1", "kind": "MUNICIPAL_PROPERTY"},
            },
        )
        await browser.close()

    assert result is not None
    assert result["success"] == {"accepted": True, "downloadId": 63}
    assert result["failure"] == {"accepted": False, "reason": "download-failed"}
    assert result["receivedOptions"]["body"] == ""
