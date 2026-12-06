from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/ccir_document_fill.js")


@pytest.mark.asyncio
async def test_ccir_fills_masked_cpf_when_primefaces_widget_is_unavailable() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <div id="cpfCnpjPanel">
              <input type="radio" name="selectTipoPessoa" value="PESSOA_FISICA" checked>
              <label for="inputCpf">CPF do Titular Declarante:</label>
              <input id="inputCpf" name="inputCpf" type="text" class="ui-inputmask">
            </div>
            """
        )
        await page.add_script_tag(path=SCRIPT)

        result = await page.evaluate(
            "fillCcirDeclarantDocumentInPage('PF', '52998224725')"
        )

        assert result == {"accepted": True, "reason": "native-input"}
        assert await page.locator("#inputCpf").input_value() == "529.982.247-25"
        await browser.close()


@pytest.mark.asyncio
async def test_ccir_fills_cnpj_with_native_input_fallback() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <div id="cpfCnpjPanel">
              <input type="radio" name="selectTipoPessoa" value="PESSOA_JURIDICA" checked>
              <label for="inputCnpj">CNPJ do Titular Declarante:</label>
              <input id="inputCnpj" name="inputCnpj" type="text" class="ui-inputmask">
            </div>
            """
        )
        await page.add_script_tag(path=SCRIPT)

        result = await page.evaluate(
            "fillCcirDeclarantDocumentInPage('PJ', '11222333000181')"
        )

        assert result == {"accepted": True, "reason": "native-input"}
        assert await page.locator("#inputCnpj").input_value() == "11.222.333/0001-81"
        await browser.close()
