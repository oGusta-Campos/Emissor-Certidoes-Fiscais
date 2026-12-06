from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/preparation_state.js")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("prepared_item_id", "prepared_url", "item_id", "page_url", "expected"),
    [
        (None, None, "item-1", "https://www.sefaz.go.gov.br/Certidao/Emissao/", True),
        ("item-1", "https://www.sefaz.go.gov.br/Certidao/Emissao/", "item-1", "https://www.sefaz.go.gov.br/Certidao/Emissao/", False),
        ("item-1", "https://www.sefaz.go.gov.br/Certidao/Emissao/", "item-1", "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp", True),
        ("item-1", "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp", "item-1", "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp", False),
        ("item-1", "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp", "item-2", "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp", True),
    ],
)
async def test_preparation_state_prepares_each_item_page_once(
    prepared_item_id: str | None,
    prepared_url: str | None,
    item_id: str,
    page_url: str,
    expected: bool,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        source = SCRIPT.read_text(encoding="utf-8") if SCRIPT.exists() else ""
        if source:
            await page.add_script_tag(content=source)
        result = await page.evaluate(
            """args => globalThis.PreparationState?.shouldPrepare(
                args.preparedItemId, args.preparedUrl, args.itemId, args.pageUrl
            ) ?? null""",
            {
                "preparedItemId": prepared_item_id,
                "preparedUrl": prepared_url,
                "itemId": item_id,
                "pageUrl": page_url,
            },
        )
        await browser.close()

    assert result is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change_info", "expected"),
    [
        ({"status": "complete"}, True),
        ({"url": "https://morrinhos.prodataweb.inf.br/sig/app.html#/servicosonline/debito-contribuinte"}, False),
        ({}, False),
    ],
)
async def test_preparation_state_accepts_single_page_route_changes(
    change_info: dict[str, str],
    expected: bool,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        source = SCRIPT.read_text(encoding="utf-8") if SCRIPT.exists() else ""
        if source:
            await page.add_script_tag(content=source)
        result = await page.evaluate(
            "changeInfo => globalThis.PreparationState?.shouldHandleUpdate(changeInfo) ?? null",
            change_info,
        )
        await browser.close()

    assert result is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reusing_work_tab", "kind", "current_url", "expected"),
    [
        (True, "MUNICIPAL_CONTRIBUTOR", "https://morrinhos.prodataweb.inf.br/sig/app.html#/servicosonline/debito-imovel", True),
        (True, "MUNICIPAL_PROPERTY", "https://morrinhos.prodataweb.inf.br/sig/app.html#/servicosonline/debito-contribuinte", True),
        (True, "MUNICIPAL_CONTRIBUTOR", "https://projudi.tjgo.jus.br/Certidao", False),
        (False, "MUNICIPAL_CONTRIBUTOR", "", False),
        (True, "TRF", "https://morrinhos.prodataweb.inf.br/sig/app.html", False),
    ],
)
async def test_preparation_state_directly_prepares_municipal_route_in_reused_tab(
    reusing_work_tab: bool,
    kind: str,
    current_url: str,
    expected: bool,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        source = SCRIPT.read_text(encoding="utf-8") if SCRIPT.exists() else ""
        if source:
            await page.add_script_tag(content=source)
        result = await page.evaluate(
            "args => globalThis.PreparationState?.shouldPrepareReusedTab(args.reusingWorkTab, args.kind, args.currentUrl) ?? null",
            {"reusingWorkTab": reusing_work_tab, "kind": kind, "currentUrl": current_url},
        )
        await browser.close()

    assert result is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "url", "expected"),
    [
        ("STATE", "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp", True),
        ("STATE", "https://sefaz.go.gov.br/Certidao/Emissao/certidao.asp", True),
        ("STATE", "https://www.sefaz.go.gov.br/Certidao/Emissao/", False),
        ("STATE", "http://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp", False),
        ("LABOR", "https://cndt-certidao.tst.jus.br/gerarCertidao", True),
        ("LABOR", "https://cndt-certidao.tst.jus.br/", False),
        ("RURAL_CCIR", "https://sncr.serpro.gov.br/ccir/opcoesCcir?windowId=327", True),
        ("RURAL_CCIR", "https://sncr.serpro.gov.br/ccir/emissao?windowId=327", False),
        ("RURAL_CCIR", "https://example.test/ccir/opcoesCcir", False),
        ("LABOR", "https://example.com/gerarCertidao", False),
        ("LABOR", "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp", False),
        ("STATE", "https://example.com/Certidao/Emissao/certidao.asp", False),
    ],
)
async def test_preparation_state_accepts_only_known_portal_transition_documents(
    kind: str,
    url: str,
    expected: bool,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        result = await page.evaluate(
            "args => PreparationState.shouldPrepareStateTransition?.(args.kind, args.url) ?? null",
            {"kind": kind, "url": url},
        )
        await browser.close()

    assert result is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "url", "expected"),
    [
        ("STATE", "https://sefaz.go.gov.br/Certidao/Emissao/certidao.asp", True),
        ("STATE", "https://www.sefaz.go.gov.br/Certidao/Emissao/", True),
        ("TRF", "https://sistemas.trf1.jus.br/certidao/#/solicitacao", True),
        ("TRF", "https://sistemas.trf1.jus.br/certidao/#/outro", False),
        ("TRF", "https://example.com/certidao/#/solicitacao", False),
        ("LABOR", "https://sistemas.trf1.jus.br/certidao/#/solicitacao", False),
    ],
)
async def test_preparation_state_validates_documents_reported_by_content_script(
    kind: str,
    url: str,
    expected: bool,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        result = await page.evaluate(
            "args => PreparationState.shouldPrepareReportedDocument?.(args.kind, args.url) ?? null",
            {"kind": kind, "url": url},
        )
        await browser.close()

    assert result is expected
