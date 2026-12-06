from __future__ import annotations

import base64
from datetime import date
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from certidoes_app.domain import CertificateKind, Seller
from certidoes_app.portals import create_portals
from certidoes_app.portals.browser import BrowserSession, capture_download
from certidoes_app.portals.federal import FederalPortal
from certidoes_app.portals.labor import LaborPortal
from certidoes_app.portals.state_go import StateGoPortal
from certidoes_app.portals.tjgo import TjgoFirstPortal, TjgoSecondPortal


FIXTURES = Path(__file__).parent / "fixtures" / "portals"


def valid_seller() -> Seller:
    return Seller(
        full_name="Maria de Souza",
        cpf="52998224725",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )


@pytest.mark.asyncio
async def test_federal_portal_fills_cpf_and_birth_date() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "federal.html").read_text(encoding="utf-8"))

        await FederalPortal().fill_form(page, valid_seller())

        assert await page.locator('input[name="niContribuinte"]').input_value() == "52998224725"
        assert await page.locator('input[name="dataNascimento"]').input_value() == "02/05/1980"
        await browser.close()


@pytest.mark.asyncio
async def test_labor_portal_fills_only_cpf_and_leaves_challenge_for_user() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "labor.html").read_text(encoding="utf-8"))

        await LaborPortal().fill_form(page, valid_seller())

        assert await page.locator('#gerarCertidaoForm\\:cpfCnpj').input_value() == "52998224725"
        assert await page.locator("#idCampoResposta").input_value() == ""
        await browser.close()


@pytest.mark.asyncio
async def test_state_portal_selects_cpf_and_non_estate() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "state_go.html").read_text(encoding="utf-8"))

        await StateGoPortal().fill_form(page, valid_seller())

        assert await page.locator("#Certidao\\.TipoDocumentoCPF").is_checked()
        assert await page.locator("#Certidao\\.NumeroDocumentoCPF").input_value() == "52998224725"
        assert await page.locator("#Certidao\\.EspolioN").is_checked()
        await browser.close()


@pytest.mark.asyncio
async def test_tjgo_first_leaves_comarca_blank_for_all_comarcas() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "tjgo_first.html").read_text(encoding="utf-8"))

        await TjgoFirstPortal().fill_form(page, valid_seller())

        assert await page.locator("#Nome").input_value() == "Maria de Souza"
        assert await page.locator("#Cpf").input_value() == "52998224725"
        assert await page.locator("#NomeMae").input_value() == "Ana de Souza"
        assert await page.locator("#DataNascimento").input_value() == "02/05/1980"
        assert await page.locator("#Comarca").input_value() == ""
        await browser.close()


@pytest.mark.asyncio
async def test_tjgo_second_selects_civil_area() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "tjgo_second.html").read_text(encoding="utf-8"))

        await TjgoSecondPortal().fill_form(page, valid_seller())

        assert await page.locator('[name="TipoArea"][value="1"]').is_checked()
        assert not await page.locator('[name="TipoArea"][value="2"]').is_checked()
        await browser.close()


@pytest.mark.asyncio
async def test_capture_download_saves_file_in_requested_directory(tmp_path: Path) -> None:
    pdf = base64.b64encode(b"%PDF-1.7\nfixture").decode("ascii")
    html = f'<a id="download" download="certidao.pdf" href="data:application/pdf;base64,{pdf}">Baixar</a>'
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page(accept_downloads=True)
        await page.set_content(html)

        result = await capture_download(page, page.locator("#download"), tmp_path)

        assert result.path.read_bytes() == b"%PDF-1.7\nfixture"
        await browser.close()


def test_portal_registry_contains_all_eight_certificates() -> None:
    portals = create_portals()

    assert set(portals) == set(CertificateKind)
    assert portals[CertificateKind.MUNICIPAL_PROPERTY].url == (
        "https://morrinhos.prodataweb.inf.br/sig/app.html"
        "#/servicosonline/debito-imovel"
    )
    assert portals[CertificateKind.MUNICIPAL_CONTRIBUTOR].url == (
        "https://morrinhos.prodataweb.inf.br/sig/app.html"
        "#/servicosonline/debito-contribuinte"
    )
    assert portals[CertificateKind.TRF].url == "https://sistemas.trf1.jus.br/certidao/#/solicitacao"


@pytest.mark.asyncio
async def test_browser_session_provides_and_closes_page() -> None:
    async with BrowserSession(headless=True) as session:
        async with session.new_page() as page:
            await page.set_content("<title>Teste local</title>")
            assert await page.title() == "Teste local"
