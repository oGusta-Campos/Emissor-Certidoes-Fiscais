from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/diagnostic_message.js")


@pytest.mark.asyncio
async def test_diagnostic_message_drops_personal_and_unapproved_fields() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        message = await page.evaluate(
            """() => DiagnosticMessage.sanitize({
                kind: 'FEDERAL',
                step: 'field-verified',
                url: 'https://portal.example/form?cpf=52998224725',
                details: {
                    field: 'federal-cpf',
                    status: 'confirmed',
                    cpf: '52998224725',
                    name: 'Maria de Souza',
                    birthDate: '02/05/1980',
                    captcha: 'abc123'
                }
            }, 'FEDERAL')"""
        )
        await browser.close()

    assert json.loads(message) == {
        "kind": "FEDERAL",
        "step": "field-verified",
        "portal": "portal.example/form",
        "details": {"field": "federal-cpf", "status": "confirmed"},
    }
    assert "52998224725" not in message
    assert "Maria de Souza" not in message
    assert "02/05/1980" not in message
    assert "captcha" not in message.casefold()


@pytest.mark.asyncio
async def test_diagnostic_message_rejects_a_different_certificate_kind() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)

        message = await page.evaluate(
            "() => DiagnosticMessage.sanitize({kind: 'TRF', step: 'ready'}, 'FEDERAL')"
        )
        await browser.close()

    assert message is None
