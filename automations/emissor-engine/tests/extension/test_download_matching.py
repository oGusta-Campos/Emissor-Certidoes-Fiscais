from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/download_matching.js")


@pytest.mark.asyncio
async def test_download_matches_active_portal_and_start_time() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        matches = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "https://servicos.receitafederal.gov.br/download/certidao.pdf",
                    finalUrl: "",
                    startTime: "2026-08-06T15:00:01.000Z"
                },
                {kind: "FEDERAL", started_at: "2026-08-06T15:00:00.000Z"}
            )"""
        )

        assert matches is True
        await browser.close()


@pytest.mark.asyncio
async def test_download_rejects_another_domain_or_an_old_start() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        wrong_domain = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {url: "https://example.com/certidao.pdf", startTime: "2026-08-06T15:00:01.000Z"},
                {kind: "FEDERAL", started_at: "2026-08-06T15:00:00.000Z"}
            )"""
        )
        old_download = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {url: "https://servicos.receitafederal.gov.br/a.pdf", startTime: "2026-08-06T14:59:59.000Z"},
                {kind: "FEDERAL", started_at: "2026-08-06T15:00:00.000Z"}
            )"""
        )

        assert wrong_domain is False
        assert old_download is False
        await browser.close()


@pytest.mark.asyncio
async def test_download_accepts_blob_from_active_federal_portal() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        matches = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "blob:https://servicos.receitafederal.gov.br/0f62c031-cb53-4bc5",
                    startTime: "2026-08-07T13:07:40.804Z"
                },
                {kind: "FEDERAL", started_at: "2026-08-07T13:07:39.000Z"}
            )"""
        )

        assert matches is True
        await browser.close()


@pytest.mark.asyncio
async def test_download_rejects_unauthorized_or_malformed_blob() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        unauthorized = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "blob:https://example.com/0f62c031-cb53-4bc5",
                    startTime: "2026-08-07T13:07:40.804Z"
                },
                {kind: "FEDERAL", started_at: "2026-08-07T13:07:39.000Z"}
            )"""
        )
        malformed = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "blob:invalid",
                    startTime: "2026-08-07T13:07:40.804Z"
                },
                {kind: "FEDERAL", started_at: "2026-08-07T13:07:39.000Z"}
            )"""
        )

        assert unauthorized is False
        assert malformed is False
        await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind", ["MUNICIPAL_PROPERTY", "MUNICIPAL_CONTRIBUTOR"]
)
async def test_download_matches_active_morrinhos_portal(kind: str) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        matches = await page.evaluate(
            """kind => DownloadMatching.matchesActivePortal(
                {
                    url: "https://morrinhos.prodataweb.inf.br/sig/jasperservlet",
                    startTime: "2026-08-10T14:00:01.000Z"
                },
                {
                    kind,
                    started_at: "2026-08-10T14:00:00.000Z"
                }
            )""",
            kind,
        )

        assert matches is True
        await browser.close()


@pytest.mark.asyncio
async def test_download_matches_only_the_active_trf_portal() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        accepted = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "https://sistemas.trf1.jus.br/certidao/imprimir.pdf",
                    startTime: "2026-08-10T14:00:01.000Z"
                },
                {kind: "TRF", started_at: "2026-08-10T14:00:00.000Z"}
            )"""
        )
        rejected = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "https://example.com/certidao/imprimir.pdf",
                    startTime: "2026-08-10T14:00:01.000Z"
                },
                {kind: "TRF", started_at: "2026-08-10T14:00:00.000Z"}
            )"""
        )

        assert accepted is True
        assert rejected is False
        await browser.close()


@pytest.mark.asyncio
async def test_download_accepts_portal_referrer_when_pdf_viewer_owns_final_url() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        matches = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "chrome-extension://pdf-viewer/certidao.pdf",
                    finalUrl: "chrome-extension://pdf-viewer/certidao.pdf",
                    referrer: "https://projudi.tjgo.jus.br/CertidaoNegativaPositivaPublica",
                    mime: "application/pdf",
                    filename: "C:\\\\Downloads\\\\certidao.pdf",
                    startTime: "2026-08-31T14:00:01.000Z"
                },
                {kind: "TJGO_FIRST", started_at: "2026-08-31T14:00:00.000Z"}
            )"""
        )

        assert matches is True
        await browser.close()


@pytest.mark.asyncio
async def test_download_accepts_extension_viewer_pdf_bound_to_active_portal() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        matches = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "blob:chrome-extension://efaidnbmnnnibpcajpcglclefindmkaj/certidao",
                    finalUrl: "blob:chrome-extension://efaidnbmnnnibpcajpcglclefindmkaj/certidao",
                    referrer: "",
                    byExtensionId: "efaidnbmnnnibpcajpcglclefindmkaj",
                    mime: "application/pdf",
                    filename: "C:\\\\Downloads\\\\certidao.pdf",
                    startTime: "2026-08-31T14:00:01.000Z"
                },
                {kind: "STATE", started_at: "2026-08-31T14:00:00.000Z"}
            )"""
        )

        assert matches is True
        await browser.close()


@pytest.mark.asyncio
async def test_download_rejects_viewer_pdf_without_active_portal_binding() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        matches = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "blob:chrome-extension://adobe-viewer/certidao",
                    byExtensionId: "adobe-viewer",
                    mime: "application/pdf",
                    filename: "C:\\\\Downloads\\\\outro-arquivo.pdf",
                    startTime: "2026-08-31T14:00:01.000Z"
                },
                {kind: "STATE", started_at: "2026-08-31T14:00:00.000Z"}
            )"""
        )

        assert matches is False
        await browser.close()


@pytest.mark.asyncio
async def test_download_rejects_non_pdf_started_by_acrobat_viewer() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        matches = await page.evaluate(
            """() => DownloadMatching.matchesActivePortal(
                {
                    url: "blob:chrome-extension://efaidnbmnnnibpcajpcglclefindmkaj/arquivo",
                    byExtensionId: "efaidnbmnnnibpcajpcglclefindmkaj",
                    mime: "text/plain",
                    filename: "C:\\\\Downloads\\\\anotacoes.txt",
                    startTime: "2026-08-31T14:00:01.000Z"
                },
                {kind: "STATE", started_at: "2026-08-31T14:00:00.000Z"}
            )"""
        )

        assert matches is False
        await browser.close()
