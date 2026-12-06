from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/tjgo_download.js")
BACKGROUND = Path("extension/background.js")
PATHS = {
    "TJGO_FIRST": "/CertidaoNegativaPositivaPublica",
    "TJGO_SECOND": "/CertidaoSegundoGrauNegativaPositivaPublica",
}


def valid_message(kind: str = "TJGO_FIRST") -> dict:
    return {
        "type": "tjgo-download",
        "item_id": "item-1",
        "request": {
            "url": f"https://projudi.tjgo.jus.br{PATHS[kind]}",
            "method": "POST",
            "body": "PaginaAtual=1&Cpf=52998224725&imgSubmeter=Gerar+Certid%C3%A3o",
        },
    }


async def options_for(message: dict, active_item: dict, sender_tab: int = 17, work_tab: int = 17):
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        source = SCRIPT.read_text(encoding="utf-8") if SCRIPT.exists() else ""
        if source:
            await page.add_script_tag(content=source)
        result = await page.evaluate(
            """args => globalThis.TjgoDownload?.optionsFor(
                args.message, args.senderTab, args.activeItem, args.workTab
            ) ?? null""",
            {"message": message, "senderTab": sender_tab, "activeItem": active_item, "workTab": work_tab},
        )
        await browser.close()
        return result


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["TJGO_FIRST", "TJGO_SECOND"])
async def test_tjgo_download_builds_exact_post_options(kind: str) -> None:
    message = valid_message(kind)
    result = await options_for(message, {"item_id": "item-1", "kind": kind})

    assert result == {
        "url": message["request"]["url"],
        "method": "POST",
        "body": message["request"]["body"],
        "headers": [{"name": "Content-Type", "value": "application/x-www-form-urlencoded"}],
        "saveAs": False,
    }


@pytest.mark.asyncio
async def test_tjgo_download_accepts_second_degree_company_endpoint() -> None:
    message = valid_message("TJGO_SECOND")
    message["request"]["url"] = (
        "https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublicaPJ"
    )
    result = await options_for(
        message,
        {
            "item_id": "item-1",
            "kind": "TJGO_SECOND",
            "seller": {"type": "PJ"},
        },
    )

    assert result is not None
    assert result["url"] == message["request"]["url"]


@pytest.mark.asyncio
async def test_tjgo_download_rejects_company_endpoint_for_person() -> None:
    message = valid_message("TJGO_SECOND")
    message["request"]["url"] = (
        "https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublicaPJ"
    )

    result = await options_for(
        message,
        {
            "item_id": "item-1",
            "kind": "TJGO_SECOND",
            "seller": {"type": "PF"},
        },
    )

    assert result is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "change", "active_kind", "sender_tab", "work_tab"),
    [
        ("TJGO_FIRST", {"url": "https://example.com/CertidaoNegativaPositivaPublica"}, "TJGO_FIRST", 17, 17),
        ("TJGO_FIRST", {"url": "http://projudi.tjgo.jus.br/CertidaoNegativaPositivaPublica"}, "TJGO_FIRST", 17, 17),
        ("TJGO_FIRST", {"url": "https://projudi.tjgo.jus.br:444/CertidaoNegativaPositivaPublica"}, "TJGO_FIRST", 17, 17),
        ("TJGO_FIRST", {"url": "https://projudi.tjgo.jus.br/CertidaoNegativaPositivaPublica?x=1"}, "TJGO_FIRST", 17, 17),
        ("TJGO_FIRST", {"url": "https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublica"}, "TJGO_FIRST", 17, 17),
        ("TJGO_SECOND", {"url": "https://projudi.tjgo.jus.br/CertidaoNegativaPositivaPublica"}, "TJGO_SECOND", 17, 17),
        ("TJGO_FIRST", {"method": "GET"}, "TJGO_FIRST", 17, 17),
        ("TJGO_FIRST", {"body": ""}, "TJGO_FIRST", 17, 17),
        ("TJGO_FIRST", {"item_id": "outro-item"}, "TJGO_FIRST", 17, 17),
        ("TJGO_FIRST", {}, "FEDERAL", 17, 17),
        ("TJGO_FIRST", {}, "TJGO_FIRST", 18, 17),
    ],
)
async def test_tjgo_download_rejects_untrusted_request(
    kind: str, change: dict, active_kind: str, sender_tab: int, work_tab: int
) -> None:
    message = valid_message(kind)
    if "item_id" in change:
        message["item_id"] = change["item_id"]
    else:
        message["request"].update(change)

    result = await options_for(
        message,
        {"item_id": "item-1", "kind": active_kind},
        sender_tab,
        work_tab,
    )
    assert result is None


@pytest.mark.asyncio
async def test_tjgo_download_starts_request_and_reports_api_failure() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        source = SCRIPT.read_text(encoding="utf-8") if SCRIPT.exists() else ""
        if source:
            await page.add_script_tag(content=source)
        result = await page.evaluate(
            """async args => {
                if (typeof globalThis.TjgoDownload?.start !== 'function') return null;
                let receivedOptions = null;
                const success = await TjgoDownload.start(
                    args.message, 17, args.activeItem, 17,
                    async options => { receivedOptions = options; return 52; }
                );
                const failure = await TjgoDownload.start(
                    args.message, 17, args.activeItem, 17,
                    async () => { throw new Error('network failed'); }
                );
                return {success, failure, receivedOptions};
            }""",
            {
                "message": valid_message(),
                "activeItem": {"item_id": "item-1", "kind": "TJGO_FIRST"},
            },
        )
        await browser.close()

    assert result is not None
    assert result["success"] == {"accepted": True, "downloadId": 52}
    assert result["failure"] == {"accepted": False, "reason": "download-failed"}
    assert result["receivedOptions"]["saveAs"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["TJGO_FIRST", "TJGO_SECOND"])
async def test_tjgo_download_identifies_html_only_as_a_classification_candidate(kind: str) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        result = await page.evaluate(
            """args => TjgoDownload.isHtmlResponse(
                {filename: 'C:/Downloads/CertidaoNegativaPositivaPublica.htm', mime: 'text/html'},
                {kind: args.kind},
            )""",
            {"kind": kind},
        )
        unrelated = await page.evaluate(
            """() => TjgoDownload.isHtmlResponse(
                {filename: 'C:/Downloads/pagina.htm', mime: 'text/html'},
                {kind: 'FEDERAL'},
            )"""
        )
        pdf = await page.evaluate(
            """() => TjgoDownload.isHtmlResponse(
                {filename: 'C:/Downloads/certidao.pdf', mime: 'application/pdf'},
                {kind: 'TJGO_FIRST'},
            )"""
        )
        await browser.close()

    assert result is True
    assert unrelated is False
    assert pdf is False


def test_background_sends_tjgo_html_to_the_app_for_content_classification() -> None:
    source = BACKGROUND.read_text(encoding="utf-8")

    assert 'bridgeFetch("/tjgo-response"' in source
    assert "if (await handleTjgoManualBlock(download)) return;" in source
    assert "await reportCompletedDownload(change.id, download.filename)" in source
