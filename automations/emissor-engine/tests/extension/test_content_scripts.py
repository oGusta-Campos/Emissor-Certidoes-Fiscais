from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from playwright.async_api import Page, async_playwright


FIXTURES = Path("tests/fixtures/portals")
CONTENT = Path("extension/content")


def item(kind: str) -> dict:
    return {
        "item_id": "item-1",
        "kind": kind,
        "seller": {
            "full_name": "Maria de Souza",
            "cpf": "52998224725",
            "mother_name": "Ana de Souza",
            "birth_date": "02/05/1980",
        },
    }


def company_item(kind: str) -> dict:
    return {
        "item_id": "item-company-1",
        "kind": kind,
        "seller": {
            "type": "PJ",
            "full_name": "Empresa Exemplo Ltda",
            "document": "11222333000181",
            "cnpj": "11222333000181",
        },
    }


def test_morrinhos_route_detection_uses_ascii_labels_after_normalizing_accents() -> None:
    source = (CONTENT / "morrinhos.js").read_text(encoding="utf-8")

    assert '.normalize("NFD")' in source
    assert "consulta de debito do contribuinte" in source
    assert "consulta de debito do imovel" in source


async def prepare(page: Page, fixture: str, script: str, kind: str) -> dict:
    await page.set_content((FIXTURES / fixture).read_text(encoding="utf-8"))
    await page.add_script_tag(path=CONTENT / "common.js")
    await page.add_script_tag(path=CONTENT / script)
    return await page.evaluate("item => CertificateFillers.prepare(item)", item(kind))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "variant", "expected_clicks"),
    [
        ("FEDERAL", "normal", 1),
        ("FEDERAL", "company", 1),
        ("FEDERAL", "invisible_captcha", 1),
        ("FEDERAL", "captcha", 0),
        ("FEDERAL", "ambiguous", 0),
        ("FEDERAL", "extra_field", 0),
        ("FEDERAL", "stale", 0),
        ("FEDERAL", "changed_document", 0),
        ("STATE", "normal", 1),
        ("STATE", "company", 1),
    ],
)
async def test_known_portal_submits_the_verified_form_at_most_once(
    kind: str, variant: str, expected_clicks: int
) -> None:
    company = variant == "company"
    request_item = company_item(kind) if company else item(kind)
    if kind == "STATE":
        url = "https://www.sefaz.go.gov.br/Certidao/Emissao/"
        fixture = "state_go_company.html" if company else "state_go.html"
        form = (FIXTURES / fixture).read_text(encoding="utf-8")
        script = "state_go.js"
        fields = ("Certidao.NumeroDocumentoCPF",)
    else:
        document_type = "cnpj" if company else "cpf"
        url = f"https://servicos.receitafederal.gov.br/servico/certidoes/#/home/{document_type}"
        extra = {
            "captcha": '<div class="captcha"><input name="verification"></div>',
            "invisible_captcha": (
                '<script id="hcaptcha-script" type="application/json"></script>'
                '<div id="hcaptcha-container" hidden>Verificação de segurança</div>'
            ),
            "ambiguous": '<button type="submit">Emitir Certidão</button>',
            "extra_field": '<input name="confirmacao" type="checkbox">',
        }.get(variant, "")
        birth_date = "" if company else '<input name="dataNascimento" required>'
        form = (
            '<main><form><input name="niContribuinte" required>'
            f'{birth_date}'
            '<button type="button">Consultar Certidão</button>'
            f'<button type="submit">Emitir Certidão</button>{extra}</form></main>'
        )
        script = "federal.js"
        fields = ("niContribuinte", "dataNascimento")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.route(
            "**/*", lambda route: route.fulfill(body=form, content_type="text/html; charset=utf-8")
        )
        await page.goto(url)
        await page.evaluate(
            """variant => {
                window.submissions = [];
                window.submissionRequests = 0;
                window.statusMessages = [];
                window.chrome = {runtime: {
                    sendMessage: async message => {
                        if (message.type === 'content-status') window.statusMessages.push(message);
                        if (message.type !== 'authorize-automatic-submission') return {};
                        const firstRequest = window.submissionRequests++ === 0;
                        if (variant === 'changed_document') {
                            document.querySelector('[name="niContribuinte"]').value = '0';
                        }
                        return {accepted: firstRequest && variant !== 'stale'};
                    }
                }};
                document.addEventListener('submit', event => {
                    event.preventDefault();
                    window.submissions.push(Object.fromEntries(new FormData(event.target)));
                    if (variant === 'invisible_captcha') {
                        document.getElementById('hcaptcha-container').hidden = false;
                    }
                });
            }""",
            variant,
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / script)
        result = await page.evaluate("item => CertificateFillers.prepare(item)", request_item)
        if expected_clicks:
            await page.wait_for_function("window.submissions.length === 1", timeout=2000)
        if variant == "invisible_captcha":
            await page.wait_for_function(
                "window.statusMessages.some(message => message.state === 'waiting_user')",
                timeout=2000,
            )
        await page.evaluate("item => CertificateFillers.prepare(item)", request_item)
        submissions = await page.evaluate("window.submissions")

        assert len(submissions) == expected_clicks
        if expected_clicks:
            assert submissions[0][fields[0]] == ("11222333000181" if company else "52998224725")
            if kind == "FEDERAL" and not company:
                assert submissions[0][fields[1]] == "02/05/1980"
        else:
            assert result["state"] == "waiting_user"
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_opens_the_portal_confirmation_in_the_work_tab() -> None:
    url = "https://www.sefaz.go.gov.br/Certidao/Emissao/"
    confirmation_url = url + "certidao.asp"
    initial = (FIXTURES / "state_go.html").read_text(encoding="utf-8").replace(
        '<form method="post"', '<form id="form1" method="post" target="_blank"'
    )
    confirmation = (FIXTURES / "state_go_confirmation.html").read_text(encoding="utf-8")
    submitted = []

    async def serve(route) -> None:
        if route.request.url == confirmation_url:
            submitted.append((route.request.method, route.request.post_data))
            await route.fulfill(body=confirmation, content_type="text/html; charset=utf-8")
        else:
            await route.fulfill(body=initial, content_type="text/html; charset=utf-8")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        context = await browser.new_context()
        await context.route("**/*", serve)
        page = await context.new_page()
        await page.goto(url)
        await page.evaluate(
            "() => { window.chrome = {runtime: {sendMessage: async () => ({accepted: true})}}; }"
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))

        assert result["state"] == "navigating"
        await page.wait_for_url(confirmation_url, timeout=2000)
        assert context.pages == [page]
        assert len(submitted) == 1
        assert submitted[0][0] == "POST"
        assert "Certidao.NumeroDocumentoCPF=52998224725" in submitted[0][1]
        await browser.close()


@pytest.mark.asyncio
async def test_state_confirmation_does_not_download_for_a_different_document() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        fixture = (FIXTURES / "state_go_confirmation.html").read_text(encoding="utf-8")
        await page.set_content(fixture.replace("52998224725", "11111111111"))
        await page.evaluate(
            """() => {
                window.downloadRequested = false;
                window.chrome = {runtime: {sendMessage: async message => {
                    if (message.type === 'state-download') window.downloadRequested = true;
                    return {accepted: true};
                }}};
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))

        assert result["state"] == "waiting_user"
        assert not await page.evaluate("window.downloadRequested")
        await browser.close()


@pytest.mark.asyncio
async def test_common_waits_for_the_current_field_to_be_visible_and_editable() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content('<input id="cpf" disabled style="display:none">')
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.evaluate(
            """() => setTimeout(() => {
                const field = document.querySelector('#cpf');
                field.disabled = false;
                field.style.display = 'block';
            }, 30)"""
        )

        result = await page.evaluate(
            """async () => {
                if (typeof CertificateCommon.waitForEditable !== 'function') {
                    return {supported: false};
                }
                const field = await CertificateCommon.waitForEditable(
                    () => document.querySelector('#cpf'),
                    {timeoutMs: 500}
                );
                return {
                    supported: true,
                    id: field.id,
                    disabled: field.disabled,
                    visible: Boolean(field.offsetWidth || field.offsetHeight),
                };
            }"""
        )

        assert result == {
            "supported": True,
            "id": "cpf",
            "disabled": False,
            "visible": True,
        }
        await browser.close()


@pytest.mark.asyncio
async def test_common_relocates_and_fills_a_field_recreated_after_the_first_write() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content('<input id="cpf">')
        await page.evaluate(
            """() => {
                window.replacements = 0;
                const original = document.querySelector('#cpf');
                original.addEventListener('input', () => queueMicrotask(() => {
                    if (window.replacements > 0) return;
                    window.replacements += 1;
                    const replacement = document.createElement('input');
                    replacement.id = 'cpf';
                    original.replaceWith(replacement);
                }), {once: true});
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")

        result = await page.evaluate(
            """async () => {
                if (typeof CertificateCommon.fillAndVerify !== 'function') {
                    return {supported: false};
                }
                await CertificateCommon.fillAndVerify(
                    () => document.querySelector('#cpf'),
                    '529.982.247-25',
                    {normalize: 'digits', timeoutMs: 500}
                );
                return {
                    supported: true,
                    value: document.querySelector('#cpf').value,
                    replacements: window.replacements,
                };
            }"""
        )

        assert result == {
            "supported": True,
            "value": "529.982.247-25",
            "replacements": 1,
        }
        await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fixture", "script", "kind", "selector"),
    [
        ("federal.html", "federal.js", "FEDERAL", 'input[name="niContribuinte"]'),
        ("tjgo_first.html", "tjgo.js", "TJGO_FIRST", "#Cpf"),
        (
            "morrinhos_property.html",
            "morrinhos.js",
            "MUNICIPAL_PROPERTY",
            "#cpfCnpj",
        ),
        ("trf.html", "trf.js", "TRF", "#cpf"),
    ],
)
async def test_portal_refills_cpf_field_recreated_by_reactive_page(
    fixture: str,
    script: str,
    kind: str,
    selector: str,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / fixture).read_text(encoding="utf-8"))
        await page.wait_for_selector(selector)
        await page.evaluate(
            """selector => {
                window.cpfReplacements = 0;
                const original = document.querySelector(selector);
                original.addEventListener('input', () => queueMicrotask(() => {
                    if (window.cpfReplacements > 0) return;
                    window.cpfReplacements += 1;
                    const replacement = original.cloneNode();
                    replacement.value = '';
                    original.replaceWith(replacement);
                }), {once: true});
            }""",
            selector,
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / script)

        await page.evaluate("item => CertificateFillers.prepare(item)", item(kind))
        await page.wait_for_timeout(50)

        assert await page.locator(selector).input_value() == "52998224725"
        assert await page.evaluate("window.cpfReplacements") == 1
        await browser.close()


@pytest.mark.asyncio
async def test_federal_fills_inner_inputs_and_waits_for_human_submit() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()

        result = await prepare(page, "federal.html", "federal.js", "FEDERAL")

        assert await page.locator('input[name="niContribuinte"]').input_value() == "52998224725"
        assert await page.locator('input[name="dataNascimento"]').input_value() == "02/05/1980"
        assert result == {
            "state": "waiting_user",
            "message": "Confira os dados e clique em Emitir Certidão.",
        }
        await browser.close()


@pytest.mark.asyncio
async def test_federal_company_fills_cnpj_without_birth_date() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "federal_company.html").read_text(encoding="utf-8")
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "federal.js")

        result = await page.evaluate(
            "item => CertificateFillers.prepare(item)", company_item("FEDERAL")
        )

        assert await page.locator('input[name="niContribuinte"]').input_value() == (
            "11222333000181"
        )
        assert await page.locator('input[name="dataNascimento"]').count() == 0
        assert result["state"] == "waiting_user"
        await browser.close()


@pytest.mark.asyncio
async def test_federal_company_types_cnpj_one_digit_at_a_time() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "federal_company.html").read_text(encoding="utf-8")
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "federal.js")

        await page.evaluate(
            "item => CertificateFillers.prepare(item)", company_item("FEDERAL")
        )

        assert await page.evaluate("window.cnpjInputValues") == [
            "1",
            "11",
            "112",
            "1122",
            "11222",
            "112223",
            "1122233",
            "11222333",
            "112223330",
            "1122233300",
            "11222333000",
            "112223330001",
            "1122233300018",
            "11222333000181",
        ]
        assert await page.evaluate("window.cnpjKeyupDigits") == list("11222333000181")
        assert await page.locator('input[name="niContribuinte"]').get_attribute(
            "aria-invalid"
        ) == "false"
        await browser.close()


@pytest.mark.asyncio
async def test_federal_recognizes_valid_certificate_modal_without_clicking() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            '<h2>Certidão Válida Encontrada</h2><button id="new">Emitir Nova Certidão</button>'
        )
        await page.evaluate(
            """() => {
                window.clicked = 0;
                document.querySelector('#new').onclick = () => window.clicked += 1;
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "federal.js")

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("FEDERAL"))

        assert result == {
            "state": "waiting_user",
            "message": "Clique em Emitir Nova Certidão.",
        }
        assert await page.evaluate("window.clicked") == 0
        await browser.close()


@pytest.mark.asyncio
async def test_federal_waits_for_fields_rendered_after_page_load() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content("<main id='app'>Carregando…</main>")
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "federal.js")
        await page.evaluate(
            """() => setTimeout(() => {
                document.querySelector('#app').innerHTML = `
                    <input name="niContribuinte">
                    <input name="dataNascimento">
                `;
            }, 50)"""
        )

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("FEDERAL"))

        assert result["state"] == "waiting_user"
        assert await page.locator('input[name="niContribuinte"]').input_value() == "52998224725"
        assert await page.locator('input[name="dataNascimento"]').input_value() == "02/05/1980"
        await browser.close()


@pytest.mark.asyncio
async def test_federal_opens_person_page_before_waiting_for_fields() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content('<button id="pf">Pessoa Física</button><main id="app"></main>')
        await page.evaluate(
            """() => document.querySelector('#pf').onclick = () => {
                document.querySelector('#app').innerHTML = `
                    <input name="niContribuinte">
                    <input name="dataNascimento">
                `;
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "federal.js")

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("FEDERAL"))

        assert result["state"] == "waiting_user"
        assert await page.locator('input[name="niContribuinte"]').input_value() == "52998224725"
        await browser.close()


@pytest.mark.asyncio
async def test_labor_fills_cpf_and_leaves_captcha_empty() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()

        result = await prepare(page, "labor.html", "labor.js", "LABOR")

        assert await page.locator('#gerarCertidaoForm\\:cpfCnpj').input_value() == "52998224725"
        assert await page.locator("#idCampoResposta").input_value() == ""
        assert result["state"] == "waiting_user"
        assert "CAPTCHA" in result["message"]
        await browser.close()


@pytest.mark.asyncio
async def test_labor_fills_cnpj_in_the_shared_document_field() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "labor.html").read_text(encoding="utf-8"))
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "labor.js")

        result = await page.evaluate(
            "item => CertificateFillers.prepare(item)", company_item("LABOR")
        )

        assert await page.locator('#gerarCertidaoForm\\:cpfCnpj').input_value() == (
            "11222333000181"
        )
        assert result["state"] == "waiting_user"
        await browser.close()


@pytest.mark.asyncio
async def test_labor_fills_the_current_tst_form_without_submitting_it() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <label for="cpfCnpj">Informe o número do CNPJ / CPF:</label>
            <input id="cpfCnpj" name="cpfCnpj">
            <label for="captcha-resposta">Digite os caracteres exibidos</label>
            <input id="captcha-resposta" name="captchaResposta">
            <button id="botao-emitir" type="button">Emitir Certidão</button>
            """
        )
        await page.evaluate(
            """() => {
                window.finalEmitClicks = 0;
                document.querySelector('#botao-emitir').onclick = () => {
                    window.finalEmitClicks += 1;
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "labor.js")

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("LABOR"))

        assert result["state"] == "waiting_user"
        assert await page.locator("#cpfCnpj").input_value() == "52998224725"
        assert await page.evaluate("window.finalEmitClicks") == 0
        assert await page.evaluate("document.activeElement.id") == "captcha-resposta"
        await browser.close()


@pytest.mark.asyncio
async def test_labor_continues_after_ajax_opens_the_captcha_form() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content('<input id="first-emit" type="submit" value="Emitir Certidão">')
        await page.evaluate(
            """() => {
                window.firstEmitClicks = 0;
                document.querySelector('#first-emit').onclick = event => {
                    event.preventDefault();
                    window.firstEmitClicks += 1;
                    queueMicrotask(() => {
                        document.body.innerHTML = `
                            <input id="gerarCertidaoForm:cpfCnpj">
                            <input id="idCampoResposta">`;
                    });
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "labor.js")

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("LABOR"))

        assert result["state"] == "waiting_user"
        assert await page.evaluate("window.firstEmitClicks") == 1
        assert await page.locator('#gerarCertidaoForm\\:cpfCnpj').input_value() == "52998224725"
        assert await page.locator("#idCampoResposta").input_value() == ""
        await browser.close()


@pytest.mark.asyncio
async def test_labor_opens_the_captcha_route_from_the_initial_link() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            '<base href="https://cndt-certidao.tst.jus.br/">'
            '<a id="first-emit" href="/gerarCertidao">Emitir Certidão</a>'
        )
        await page.evaluate(
            """() => {
                window.firstEmitClicks = 0;
                document.querySelector('#first-emit').onclick = event => {
                    event.preventDefault();
                    window.firstEmitClicks += 1;
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.evaluate(
            """() => {
                CertificateCommon.waitForCondition = async read => read();
            }"""
        )
        await page.add_script_tag(path=CONTENT / "labor.js")

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("LABOR"))
        await page.wait_for_timeout(150)

        assert result["state"] == "navigating"
        assert await page.evaluate("window.firstEmitClicks") == 1
        await browser.close()


@pytest.mark.asyncio
async def test_labor_refills_the_current_cpf_field_after_replacement() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "labor.html").read_text(encoding="utf-8"))
        await page.evaluate(
            """() => {
                const original = document.getElementById('gerarCertidaoForm:cpfCnpj');
                original.addEventListener('input', () => queueMicrotask(() => {
                    const replacement = document.createElement('input');
                    replacement.id = 'gerarCertidaoForm:cpfCnpj';
                    original.replaceWith(replacement);
                }), {once: true});
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "labor.js")

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("LABOR"))

        assert result["state"] == "waiting_user"
        assert await page.locator('#gerarCertidaoForm\\:cpfCnpj').input_value() == "52998224725"
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_selects_pf_non_estate_and_waits_for_submit() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()

        result = await prepare(page, "state_go.html", "state_go.js", "STATE")

        assert await page.locator("#Certidao\\.TipoDocumentoCPF").is_checked()
        assert await page.locator("#Certidao\\.NumeroDocumentoCPF").input_value() == "52998224725"
        assert await page.locator("#Certidao\\.EspolioN").is_checked()
        assert result["state"] == "waiting_user"
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_selects_pj_and_fills_cnpj() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "state_go_company.html").read_text(encoding="utf-8")
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")

        result = await page.evaluate(
            "item => CertificateFillers.prepare(item)", company_item("STATE")
        )

        assert await page.locator("#Certidao\\.TipoDocumentoCNPJ").is_checked()
        assert await page.evaluate("window.cnpjOptionClicks") == 1
        assert await page.locator("#Certidao\\.NumeroDocumentoCPF").input_value() == (
            "11222333000181"
        )
        assert await page.locator("#Certidao\\.NumeroDocumentoCNPJ").input_value() == ""
        assert result["state"] == "waiting_user"
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_company_types_cnpj_one_digit_at_a_time() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "state_go_company.html").read_text(encoding="utf-8")
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")

        await page.evaluate(
            "item => CertificateFillers.prepare(item)", company_item("STATE")
        )

        assert await page.evaluate("window.cnpjInputValues") == [
            "1",
            "11",
            "112",
            "1122",
            "11222",
            "112223",
            "1122233",
            "11222333",
            "112223330",
            "1122233300",
            "11222333000",
            "112223330001",
            "1122233300018",
            "11222333000181",
        ]
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_waits_for_fields_that_render_after_preparation_starts() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content('<main id="app"></main>')
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")
        await page.evaluate(
            """() => setTimeout(() => {
                document.querySelector('#app').innerHTML = `
                    <input id="Certidao.TipoDocumentoCPF" type="radio">
                    <input id="Certidao.NumeroDocumentoCPF">
                    <input id="Certidao.EspolioN" type="radio">
                `;
            }, 50)"""
        )

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))

        assert result["state"] == "waiting_user"
        assert await page.locator("#Certidao\\.NumeroDocumentoCPF").input_value() == "52998224725"
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_submits_certificate_as_one_download_request() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "state_go.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {
                    runtime: {
                        sendMessage: async (message) => {
                            window.sentMessages.push(message);
                            return {accepted: true};
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")
        await page.evaluate(
            """() => {
                window.initialSubmitWasPrevented = null;
                document.addEventListener('submit', event => {
                    window.initialSubmitWasPrevented = event.defaultPrevented;
                    event.preventDefault();
                });
            }"""
        )

        await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))
        await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))
        await page.evaluate("() => document.querySelector('form').requestSubmit()")

        assert await page.evaluate("window.initialSubmitWasPrevented") is False
        assert await page.evaluate("window.sentMessages") == []
        assert page.url == "about:blank"
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_confirmation_submits_the_pdf_download_request() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "state_go_confirmation.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {
                    runtime: {
                        sendMessage: async message => {
                            window.sentMessages.push(message);
                            return {accepted: true};
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")
        await page.evaluate(
            """() => {
                window.confirmSubmitWasPrevented = null;
                document.addEventListener('submit', event => {
                    window.confirmSubmitWasPrevented = event.defaultPrevented;
                    window.confirmSubmitterId = event.submitter?.id || null;
                    event.preventDefault();
                });
            }"""
        )

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))

        assert result["state"] == "handled"
        assert await page.evaluate("window.confirmSubmitterId") == "Certidao.ConfirmaNomeContribuinteSim"
        assert await page.evaluate("window.confirmSubmitWasPrevented") is True
        assert await page.evaluate("window.sentMessages") == [
            {
                "type": "state-download",
                "item_id": "item-1",
                "request": {
                    "url": "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp",
                    "method": "POST",
                    "body": (
                        "Certidao.Tipo=01&Certidao.TipoDocumento=1&"
                        "Certidao.NumeroDocumento=&Certidao.NumeroDocumentoCPF=52998224725&"
                        "Certidao.Espolio=N&Certidao.ConfirmaNomeContribuinte=Sim"
                    ),
                },
            }
        ]
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_capture_survives_confirmation_rendered_after_prepare() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "state_go.html").read_text(encoding="utf-8"))
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {
                    runtime: {
                        onMessage: {addListener: () => {}},
                        sendMessage: async message => {
                            window.sentMessages.push(message);
                            return {accepted: true};
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")
        await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))
        await page.locator("body").evaluate(
            """body => body.innerHTML = `
                <form method="post" action="https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp">
                    <input name="Certidao.Tipo" value="01">
                    <input name="Certidao.NumeroDocumentoCPF" value="52998224725">
                    <button id="Certidao.ConfirmaNomeContribuinteSim"
                            name="Certidao.ConfirmaNomeContribuinte" value="Sim">Sim</button>
                </form>`"""
        )
        await page.evaluate(
            """() => document.addEventListener('submit', event => {
                window.confirmSubmitWasPrevented = event.defaultPrevented;
                event.preventDefault();
            })"""
        )

        result = await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))

        assert result["state"] == "handled"
        assert await page.evaluate("window.confirmSubmitWasPrevented") is True
        assert await page.evaluate("window.sentMessages") == [
            {
                "type": "state-download",
                "item_id": "item-1",
                "request": {
                    "url": "https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp",
                    "method": "POST",
                    "body": (
                        "Certidao.Tipo=01&Certidao.NumeroDocumentoCPF=52998224725&"
                        "Certidao.ConfirmaNomeContribuinte=Sim"
                    ),
                },
            }
        ]
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_confirmation_can_retry_after_download_rejection() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "state_go_confirmation.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.acceptDownload = false;
                window.chrome = {
                    runtime: {
                        sendMessage: async message => {
                            window.sentMessages.push(message);
                            return {accepted: window.acceptDownload};
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")

        first = await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))
        await page.evaluate("window.acceptDownload = true")
        second = await page.evaluate("item => CertificateFillers.prepare(item)", item("STATE"))

        assert first == {
            "state": "portal_error",
            "message": "A extensão não aceitou o download da certidão estadual.",
        }
        assert second["state"] == "handled"
        assert len(await page.evaluate("window.sentMessages")) == 2
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_does_not_block_manual_confirmation_before_item_arrives() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "state_go_confirmation.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.chrome = {
                    runtime: {
                        sendMessage: async () => ({accepted: false})
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")
        result = await page.evaluate(
            """() => new Promise(resolve => {
                const form = document.querySelector('form');
                form.addEventListener('submit', event => {
                    const blockedByExtension = event.defaultPrevented;
                    event.preventDefault();
                    resolve({blockedByExtension});
                });
                form.requestSubmit(
                    document.getElementById('Certidao.ConfirmaNomeContribuinteSim')
                );
            })"""
        )

        assert result == {"blockedByExtension": False}
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_releases_manual_confirmation_after_automatic_download_rejection() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "state_go_confirmation.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {
                    runtime: {
                        sendMessage: async message => {
                            window.sentMessages.push(message);
                            return {accepted: false};
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")

        automatic = await page.evaluate(
            "item => CertificateFillers.prepare(item)", item("STATE")
        )
        manual = await page.evaluate(
            """() => new Promise(resolve => {
                const form = document.querySelector('form');
                form.addEventListener('submit', event => {
                    const blockedByExtension = event.defaultPrevented;
                    event.preventDefault();
                    resolve({blockedByExtension});
                });
                form.requestSubmit(
                    document.getElementById('Certidao.ConfirmaNomeContribuinteSim')
                );
            })"""
        )

        assert automatic == {
            "state": "portal_error",
            "message": "A extensão não aceitou o download da certidão estadual.",
        }
        assert manual == {"blockedByExtension": False}
        assert len(await page.evaluate("window.sentMessages")) == 1
        await browser.close()


@pytest.mark.asyncio
async def test_state_go_allows_manual_confirmation_while_automatic_download_is_pending() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "state_go_confirmation.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.releaseDownload = null;
                window.chrome = {
                    runtime: {
                        sendMessage: message => {
                            window.sentMessages.push(message);
                            return new Promise(resolve => { window.releaseDownload = resolve; });
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "state_go.js")

        result = await page.evaluate(
            """async item => {
                const prevented = [];
                document.addEventListener('submit', event => {
                    prevented.push(event.defaultPrevented);
                    event.preventDefault();
                });
                const automatic = CertificateFillers.prepare(item);
                while (window.sentMessages.length === 0) await new Promise(resolve => setTimeout(resolve));
                document.getElementById('Certidao.ConfirmaNomeContribuinteSim').click();
                window.releaseDownload({accepted: false});
                await automatic;
                return {prevented, sentMessages: window.sentMessages.length};
            }""",
            item("STATE"),
        )

        assert result == {"prevented": [True, False], "sentMessages": 1}
        await browser.close()


@pytest.mark.asyncio
async def test_common_coalesces_concurrent_preparations_for_the_same_item() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content("<main>portal</main>")
        await page.evaluate(
            """() => {
                window.runtimeListeners = [];
                window.chrome = {
                    runtime: {
                        onMessage: {
                            addListener(listener) { window.runtimeListeners.push(listener); }
                        },
                        sendMessage: async () => ({accepted: true})
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        result = await page.evaluate(
            """async item => {
                let prepareCalls = 0;
                let release;
                const gate = new Promise(resolve => { release = resolve; });
                CertificateCommon.register(async () => {
                    prepareCalls += 1;
                    await gate;
                    return {state: 'waiting_user', message: 'ready'};
                });
                const listener = window.runtimeListeners[0];
                const responses = [];
                const first = new Promise(resolve => listener(
                    {type: 'prepare-item', item}, {}, response => {
                        responses.push(response);
                        resolve();
                    }
                ));
                const second = new Promise(resolve => listener(
                    {type: 'prepare-item', item}, {}, response => {
                        responses.push(response);
                        resolve();
                    }
                ));
                await Promise.resolve();
                const callsBeforeRelease = prepareCalls;
                release();
                await Promise.all([first, second]);
                return {callsBeforeRelease, prepareCalls, responses};
            }""",
            item("TRF"),
        )

        assert result == {
            "callsBeforeRelease": 1,
            "prepareCalls": 1,
            "responses": [
                {"state": "waiting_user", "message": "ready"},
                {"state": "waiting_user", "message": "ready"},
            ],
        }
        await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fixture", "kind"),
    [("tjgo_first.html", "TJGO_FIRST"), ("tjgo_second.html", "TJGO_SECOND")],
)
async def test_tjgo_fills_common_person_fields(fixture: str, kind: str) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()

        result = await prepare(page, fixture, "tjgo.js", kind)

        assert await page.locator("#Nome").input_value() == "Maria de Souza"
        assert await page.locator("#Cpf").input_value() == "52998224725"
        assert await page.locator("#NomeMae").input_value() == "Ana de Souza"
        assert await page.locator("#DataNascimento").input_value() == "02/05/1980"
        assert result["state"] == "waiting_user"
        if kind == "TJGO_FIRST":
            assert await page.locator("#Comarca").input_value() == ""
        else:
            assert await page.locator('[name="TipoArea"][value="1"]').is_checked()
        await browser.close()


@pytest.mark.asyncio
async def test_tjgo_first_prepares_when_optional_county_is_hidden() -> None:
    """Catches waiting forever for the hidden county used only by another mode."""
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "tjgo_first.html").read_text(encoding="utf-8")
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")

        try:
            result = await asyncio.wait_for(
                page.evaluate(
                    "item => CertificateFillers.prepare(item)", item("TJGO_FIRST")
                ),
                timeout=2,
            )
        except TimeoutError:
            pytest.fail("O preenchimento ficou preso no campo de comarca oculto.")

        assert result["state"] == "waiting_user"
        assert await page.locator("#Comarca").input_value() == ""
        await browser.close()


@pytest.mark.asyncio
async def test_tjgo_second_degree_company_fills_legal_name_and_cnpj() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "tjgo_second_company.html").read_text(encoding="utf-8")
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")

        result = await page.evaluate(
            "item => CertificateFillers.prepare(item)", company_item("TJGO_SECOND")
        )

        assert await page.locator("#RazaoSocial").input_value() == "Empresa Exemplo Ltda"
        assert await page.locator("#Cnpj").input_value() == "11222333000181"
        assert await page.locator('[name="TipoArea"][value="1"]').is_checked()
        assert result["state"] == "waiting_user"
        await browser.close()


@pytest.mark.asyncio
async def test_tjgo_second_degree_company_generate_starts_pdf_download() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "tjgo_second_company.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {
                    runtime: {
                        sendMessage: async message => {
                            window.sentMessages.push(message);
                            return {accepted: true};
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")

        await page.evaluate(
            "item => CertificateFillers.prepare(item)", company_item("TJGO_SECOND")
        )
        await page.evaluate(
            """() => document.querySelector('form').requestSubmit(
                document.querySelector('[name="imgSubmeter"]')
            )"""
        )

        messages = await page.evaluate("window.sentMessages")
        assert len(messages) == 1
        assert messages[0]["request"]["url"] == (
            "https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublicaPJ"
        )
        assert "RazaoSocial=Empresa+Exemplo+Ltda" in messages[0]["request"]["body"]
        assert "Cnpj=11222333000181" in messages[0]["request"]["body"]
        await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fixture", "kind", "action"),
    [
        (
            "tjgo_first.html",
            "TJGO_FIRST",
            "https://projudi.tjgo.jus.br/CertidaoNegativaPositivaPublica",
        ),
        (
            "tjgo_second.html",
            "TJGO_SECOND",
            "https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublica",
        ),
    ],
)
async def test_tjgo_generate_submits_one_pdf_download_request(
    fixture: str,
    kind: str,
    action: str,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / fixture).read_text(encoding="utf-8"))
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {
                    runtime: {
                        sendMessage: async message => {
                            window.sentMessages.push(message);
                            return {accepted: true};
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")
        await page.evaluate(
            """() => document.querySelector('form').addEventListener('submit', () => {
                document.querySelector('[name="TituloPagina"]').value = 'portal-ready';
            })"""
        )

        await page.evaluate("item => CertificateFillers.prepare(item)", item(kind))
        await page.evaluate("item => CertificateFillers.prepare(item)", item(kind))
        await page.evaluate(
            """() => document.querySelector('form').requestSubmit(
                document.querySelector('[name="imgSubmeter"]')
            )"""
        )

        messages = await page.evaluate("window.sentMessages")
        assert len(messages) == 1
        assert messages[0]["type"] == "tjgo-download"
        assert messages[0]["item_id"] == "item-1"
        assert messages[0]["request"]["url"] == action
        assert messages[0]["request"]["method"] == "POST"
        body = messages[0]["request"]["body"]
        assert "TituloPagina=portal-ready" in body
        assert "Cpf=52998224725" in body
        assert "TipoArea=1" in body
        assert "imgSubmeter=Gerar+Certid%C3%A3o" in body
        assert "imgLimpar=" not in body
        assert page.url == "about:blank"
        await browser.close()


@pytest.mark.asyncio
async def test_tjgo_first_degree_intercepts_the_generate_button_click_directly() -> None:
    """Catches a regression where the portal navigates before the PDF is downloaded."""
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "tjgo_first.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {
                    runtime: {
                        sendMessage: async message => {
                            window.sentMessages.push(message);
                            return {accepted: true};
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")
        await page.evaluate(
            """() => {
                window.nativeSubmits = 0;
                document.querySelector('form').addEventListener('submit', () => {
                    window.nativeSubmits += 1;
                });
            }"""
        )

        await page.evaluate(
            "item => CertificateFillers.prepare(item)", item("TJGO_FIRST")
        )
        await page.locator('[name="imgSubmeter"]').click()
        await page.evaluate("() => new Promise(resolve => queueMicrotask(resolve))")

        messages = await page.evaluate("window.sentMessages")
        assert await page.evaluate("window.nativeSubmits") == 0
        assert len(messages) == 1
        assert messages[0]["type"] == "tjgo-download"
        assert "PaginaAtual=3" in messages[0]["request"]["body"]
        assert "TipoArea=1" in messages[0]["request"]["body"]
        assert page.url == "about:blank"
        await browser.close()


@pytest.mark.asyncio
async def test_tjgo_first_degree_ignores_a_second_click_while_download_is_pending() -> None:
    """Catches duplicate PDF requests caused by a quick double click."""
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "tjgo_first.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.downloadResolvers = [];
                window.chrome = {
                    runtime: {
                        sendMessage: message => {
                            window.sentMessages.push(message);
                            return new Promise(resolve => window.downloadResolvers.push(resolve));
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")
        await page.evaluate(
            "item => CertificateFillers.prepare(item)", item("TJGO_FIRST")
        )

        generate = page.locator('[name="imgSubmeter"]')
        await generate.click()
        await page.evaluate("() => new Promise(resolve => queueMicrotask(resolve))")
        await generate.click()
        await page.evaluate("() => new Promise(resolve => queueMicrotask(resolve))")

        assert len(await page.evaluate("window.sentMessages")) == 1
        await page.evaluate(
            "() => window.downloadResolvers.forEach(resolve => resolve({accepted: true}))"
        )
        await browser.close()


@pytest.mark.asyncio
async def test_tjgo_first_degree_allows_retry_after_extension_rejects_download() -> None:
    """Catches a rejected request leaving the Generate button permanently locked."""
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "tjgo_first.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.acceptedResponses = [false, true];
                window.chrome = {
                    runtime: {
                        sendMessage: async message => {
                            window.sentMessages.push(message);
                            return {accepted: window.acceptedResponses.shift()};
                        }
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")
        await page.evaluate(
            "item => CertificateFillers.prepare(item)", item("TJGO_FIRST")
        )

        generate = page.locator('[name="imgSubmeter"]')
        await generate.click()
        await page.evaluate("() => new Promise(resolve => setTimeout(resolve, 0))")
        await generate.click()
        await page.evaluate("() => new Promise(resolve => setTimeout(resolve, 0))")

        assert len(await page.evaluate("window.sentMessages")) == 2
        await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fixture", "kind"),
    [("tjgo_first.html", "TJGO_FIRST"), ("tjgo_second.html", "TJGO_SECOND")],
)
async def test_tjgo_clear_does_not_start_download(fixture: str, kind: str) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / fixture).read_text(encoding="utf-8"))
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {
                    runtime: {
                        sendMessage: async message => window.sentMessages.push(message)
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")
        await page.evaluate("item => CertificateFillers.prepare(item)", item(kind))
        await page.evaluate(
            """() => {
                const form = document.querySelector('form');
                form.addEventListener('submit', event => event.preventDefault());
                form.requestSubmit(document.querySelector('[name="imgLimpar"]'));
            }"""
        )

        assert await page.evaluate("window.sentMessages") == []
        await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fixture", "kind"),
    [("tjgo_first.html", "TJGO_FIRST"), ("tjgo_second.html", "TJGO_SECOND")],
)
async def test_tjgo_removes_accents_from_names_before_submitting(
    fixture: str,
    kind: str,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / fixture).read_text(encoding="utf-8"))
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {runtime: {
                    sendMessage: async message => {
                        window.sentMessages.push(message);
                        return {accepted: true};
                    }
                }};
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")
        accented = item(kind)
        accented["seller"]["full_name"] = "DIVINA CÂNDIDO DA SILVA PENA"
        accented["seller"]["mother_name"] = "DIVINA CÂNDIDA DA SILVA"

        await page.evaluate("item => CertificateFillers.prepare(item)", accented)
        await page.evaluate(
            """() => document.querySelector('form').requestSubmit(
                document.querySelector('[name="imgSubmeter"]')
            )"""
        )

        assert await page.locator("#Nome").input_value() == "DIVINA CANDIDO DA SILVA PENA"
        assert await page.locator("#NomeMae").input_value() == "DIVINA CANDIDA DA SILVA"
        body = (await page.evaluate("window.sentMessages"))[0]["request"]["body"]
        assert "Nome=DIVINA+CANDIDO+DA+SILVA+PENA" in body
        assert "NomeMae=DIVINA+CANDIDA+DA+SILVA" in body
        assert "Nome=DIVINA%" not in body
        assert "NomeMae=DIVINA%" not in body
        await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fixture", "kind"),
    [("tjgo_first.html", "TJGO_FIRST"), ("tjgo_second.html", "TJGO_SECOND")],
)
async def test_tjgo_manual_block_is_displayed_in_the_visible_portal(
    fixture: str,
    kind: str,
) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / fixture).read_text(encoding="utf-8"))
        await page.evaluate(
            """() => {
                window.extensionMessageListeners = [];
                window.chrome = {runtime: {
                    sendMessage: async () => ({accepted: true}),
                    onMessage: {addListener: listener => {
                        window.extensionMessageListeners.push(listener);
                    }},
                }};
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")
        await page.evaluate(
            """() => {
                document.querySelector('form').dataset.certificateDownloadItemId = 'item-1';
            }"""
        )

        accepted = await page.evaluate(
            """itemId => {
                let response = null;
                for (const listener of window.extensionMessageListeners) {
                    listener(
                        {type: 'show-tjgo-manual-block', item_id: itemId},
                        {},
                        value => { response = value; },
                    );
                }
                return response?.accepted === true;
            }""",
            "item-1",
        )

        notice = page.locator("#emissor-tjgo-manual-block")
        assert accepted is True
        assert await notice.is_visible()
        assert "não pode ser emitida" in (await notice.inner_text()).casefold()
        assert "cartório distribuidor" in (await notice.inner_text()).casefold()
        await browser.close()


@pytest.mark.asyncio
async def test_tjgo_technical_error_displays_the_real_message_in_the_portal() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "tjgo_first.html").read_text(encoding="utf-8"))
        await page.evaluate(
            """() => {
                window.extensionMessageListeners = [];
                window.chrome = {runtime: {
                    sendMessage: async () => ({accepted: true}),
                    onMessage: {addListener: listener => {
                        window.extensionMessageListeners.push(listener);
                    }},
                }};
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "tjgo.js")
        await page.evaluate(
            """() => {
                document.querySelector('form').dataset.certificateDownloadItemId = 'item-1';
                for (const listener of window.extensionMessageListeners) {
                    listener({
                        type: 'show-tjgo-response',
                        item_id: 'item-1',
                        title: 'Falha temporária do TJGO',
                        message: "Erro ao acessar o sistema SPG. Use 'Repetir falhas'.",
                    }, {}, () => {});
                }
            }"""
        )

        notice = page.locator("#emissor-tjgo-response")
        assert await notice.is_visible()
        assert "falha temporária" in (await notice.inner_text()).casefold()
        assert "spg" in (await notice.inner_text()).casefold()
        await browser.close()


@pytest.mark.asyncio
async def test_morrinhos_searches_by_cpf_without_choosing_or_printing() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()

        await page.set_content(
            (FIXTURES / "morrinhos_property.html").read_text(encoding="utf-8")
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        script = CONTENT / "morrinhos.js"
        if script.exists():
            await page.add_script_tag(path=script)
        result = await page.evaluate(
            "item => globalThis.CertificateFillers?.prepare(item) ?? null",
            item("MUNICIPAL_PROPERTY"),
        )

        assert await page.locator("#cpfCnpj").input_value() == "52998224725"
        assert await page.locator("#cci").input_value() == ""
        assert await page.locator("#registration").input_value() == ""
        assert await page.locator("#water").input_value() == ""
        assert await page.locator("#debts").is_checked()
        assert not await page.locator("#digital").is_checked()
        assert await page.evaluate("window.searchClicks") == 1
        assert await page.evaluate("window.rowClicks") == 0
        assert await page.evaluate("window.printClicks") == 0
        assert result == {
            "state": "waiting_user",
            "message": "Selecione o imóvel desejado e clique em Imprimir Certidão.",
        }
        await browser.close()


@pytest.mark.asyncio
async def test_morrinhos_searches_by_cnpj_in_the_shared_document_field() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "morrinhos_property.html").read_text(encoding="utf-8")
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "morrinhos.js")

        result = await page.evaluate(
            "item => CertificateFillers.prepare(item)",
            company_item("MUNICIPAL_CONTRIBUTOR"),
        )

        assert await page.locator("#cpfCnpj").input_value() == "11222333000181"
        assert await page.evaluate("window.searchClicks") == 1
        assert result["state"] == "waiting_user"
        await browser.close()


@pytest.mark.asyncio
async def test_morrinhos_reports_when_search_finds_no_property() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "morrinhos_property.html").read_text(encoding="utf-8")
        )
        await page.evaluate("window.noMunicipalResults = true")
        await page.add_script_tag(path=CONTENT / "common.js")
        script = CONTENT / "morrinhos.js"
        if script.exists():
            await page.add_script_tag(path=script)

        result = await page.evaluate(
            "item => globalThis.CertificateFillers?.prepare(item) ?? null",
            item("MUNICIPAL_PROPERTY"),
        )

        assert result == {
            "state": "portal_error",
            "message": "Nenhum imóvel foi encontrado para o CPF informado.",
        }
        assert await page.evaluate("window.printClicks") == 0
        await browser.close()


@pytest.mark.asyncio
async def test_morrinhos_main_intercepts_only_the_exact_report_post() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content("<main></main>")
        await page.evaluate(
            """() => {
                window.originalSubmits = 0;
                window.reportMessages = [];
                HTMLFormElement.prototype.submit = function () {
                    window.originalSubmits += 1;
                };
                window.addEventListener('message', event => {
                    if (event.data?.source === 'emissor-certidoes-morrinhos') {
                        window.reportMessages.push(event.data);
                    }
                });
            }"""
        )
        script = CONTENT / "morrinhos_main.js"
        if script.exists():
            await page.add_script_tag(path=script)

        await page.evaluate(
            """() => {
                const submit = (action, method, target) => {
                    const form = document.createElement('form');
                    form.action = action;
                    form.method = method;
                    form.target = target;
                    const input = document.createElement('input');
                    input.name = 'report';
                    input.value = 'ready';
                    form.appendChild(input);
                    document.body.appendChild(form);
                    form.submit();
                };
                submit(
                    'https://morrinhos.prodataweb.inf.br/sig/jasperservlet',
                    'POST',
                    '_blank'
                );
                submit(
                    'https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=$1786364731858',
                    'POST',
                    '_blank'
                );
                submit(
                    'https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=1786364731858',
                    'POST',
                    '_blank'
                );
                submit(
                    'https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=x',
                    'POST',
                    '_blank'
                );
                submit(
                    'https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=1&x=2',
                    'POST',
                    '_blank'
                );
                submit(
                    'https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=1&timestamp=2',
                    'POST',
                    '_blank'
                );
                submit(
                    'https://morrinhos.prodataweb.inf.br/sig/outro',
                    'POST',
                    '_blank'
                );
                submit(
                    'https://example.com/sig/jasperservlet',
                    'POST',
                    '_blank'
                );
                submit(
                    'https://morrinhos.prodataweb.inf.br/sig/jasperservlet',
                    'GET',
                    '_blank'
                );
                submit(
                    'https://morrinhos.prodataweb.inf.br/sig/jasperservlet',
                    'POST',
                    '_self'
                );
            }"""
        )
        await page.wait_for_timeout(20)

        assert await page.evaluate("window.originalSubmits") == 7
        assert await page.evaluate("window.reportMessages") == [
            {
                "source": "emissor-certidoes-morrinhos",
                "type": "report-post",
                "request": {
                    "url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet",
                    "method": "POST",
                    "body": "report=ready",
                },
            },
            {
                "source": "emissor-certidoes-morrinhos",
                "type": "report-post",
                "request": {
                    "url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=$1786364731858",
                    "method": "POST",
                    "body": "report=ready",
                },
            },
            {
                "source": "emissor-certidoes-morrinhos",
                "type": "report-post",
                "request": {
                    "url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=1786364731858",
                    "method": "POST",
                    "body": "report=ready",
                },
            },
        ]
        await browser.close()


@pytest.mark.asyncio
async def test_morrinhos_main_intercepts_report_request_submit() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content("<main></main>")
        await page.evaluate(
            """() => {
                window.reportMessages = [];
                window.addEventListener('message', event => {
                    if (event.data?.source === 'emissor-certidoes-morrinhos') {
                        window.reportMessages.push(event.data);
                    }
                });
            }"""
        )
        await page.add_script_tag(path=CONTENT / "morrinhos_main.js")
        await page.evaluate(
            """() => {
                window.requestSubmitWasPrevented = null;
                document.addEventListener('submit', event => {
                    window.requestSubmitWasPrevented = event.defaultPrevented;
                    event.preventDefault();
                });
                const form = document.createElement('form');
                form.action = 'https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=$1786381202692';
                form.method = 'POST';
                form.target = '_blank';
                const input = document.createElement('input');
                input.name = 'report';
                input.value = 'ready';
                form.appendChild(input);
                document.body.appendChild(form);
                form.requestSubmit();
            }"""
        )
        await page.wait_for_timeout(20)

        assert await page.evaluate("window.requestSubmitWasPrevented") is True
        assert await page.evaluate("window.reportMessages") == [
            {
                "source": "emissor-certidoes-morrinhos",
                "type": "report-post",
                "request": {
                    "url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet?timestamp=$1786381202692",
                    "method": "POST",
                    "body": "report=ready",
                },
            }
        ]
        await browser.close()


@pytest.mark.asyncio
async def test_morrinhos_forwards_report_event_with_active_item_once() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            (FIXTURES / "morrinhos_property.html").read_text(encoding="utf-8")
        )
        await page.evaluate(
            """() => {
                window.sentMessages = [];
                window.chrome = {
                    runtime: {
                        sendMessage: async message => window.sentMessages.push(message)
                    }
                };
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        script = CONTENT / "morrinhos.js"
        if script.exists():
            await page.add_script_tag(path=script)
        await page.evaluate(
            "item => globalThis.CertificateFillers?.prepare(item)",
            item("MUNICIPAL_PROPERTY"),
        )
        await page.evaluate(
            """() => window.postMessage({
                source: 'emissor-certidoes-morrinhos',
                type: 'report-post',
                request: {
                    url: 'https://morrinhos.prodataweb.inf.br/sig/jasperservlet',
                    method: 'POST',
                    body: ''
                }
            }, '*')"""
        )
        await page.wait_for_timeout(20)

        assert await page.evaluate("window.sentMessages") == [
            {
                "type": "municipal-property-download",
                "item_id": "item-1",
                "request": {
                    "url": "https://morrinhos.prodataweb.inf.br/sig/jasperservlet",
                    "method": "POST",
                    "body": "",
                },
            }
        ]
        await browser.close()


@pytest.mark.asyncio
async def test_trf_fills_fixed_choices_and_prints_the_result_once() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()

        result = await prepare(page, "trf.html", "trf.js", "TRF")

        assert result == {
            "state": "waiting_user",
            "message": "Confira os dados, resolva o CAPTCHA se solicitado e clique em Emitir Certidão.",
        }
        assert await page.locator("#selected-type").inner_text() == "Cível"
        assert await page.locator("#selected-organs .selected-organ").all_inner_texts() == [
            "TRIBUNAL REGIONAL FEDERAL DA 1ª REGIÃO (2º Grau)",
            "SEÇÃO JUDICIÁRIA DO ESTADO DE GOIÁS",
        ]
        assert await page.locator("#cpf").input_value() == "52998224725"
        assert await page.locator("#cpf-radio").is_checked()
        assert await page.locator("#cpf-radio").get_attribute("value") == "1"
        assert await page.evaluate("window.emitClicks") == 0

        await page.locator("#emit").click()
        await page.wait_for_function("window.printClicks === 1")
        assert await page.evaluate("window.printClicks") == 1
        await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("company", [False, True], ids=["CPF", "CNPJ"])
async def test_trf_selects_both_organs_with_degree_badges(company: bool) -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content((FIXTURES / "trf.html").read_text(encoding="utf-8"))
            await page.evaluate("window.organOptionsHaveBadges = true")
            await page.add_script_tag(path=CONTENT / "common.js")
            await page.add_script_tag(path=CONTENT / "trf.js")
            payload = company_item("TRF") if company else item("TRF")
            try:
                result = await asyncio.wait_for(
                    page.evaluate("item => CertificateFillers.prepare(item)", payload),
                    timeout=5,
                )
            except TimeoutError:
                pytest.fail("O TRF não reconheceu os órgãos com os novos selos de grau.")

            assert result["state"] == "waiting_user"
            assert await page.locator(".selected-organ-label").all_text_contents() == [
                "TRIBUNAL REGIONAL FEDERAL DA 1ª REGIÃO (2º Grau)",
                "SEÇÃO JUDICIÁRIA DO ESTADO DE GOIÁS",
            ]
            assert await page.locator("#cnpj" if company else "#cpf").input_value() == (
                "11222333000181" if company else "52998224725"
            )
            # Preparing again must not add duplicate organs or submit the form.
            await page.evaluate("item => CertificateFillers.prepare(item)", payload)
            assert await page.locator(".selected-organ-label").count() == 2
            assert await page.evaluate("window.emitClicks") == 0
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_trf_company_selects_cnpj_and_fills_the_company_document() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "trf.html").read_text(encoding="utf-8"))
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "trf.js")

        result = await page.evaluate(
            "item => CertificateFillers.prepare(item)", company_item("TRF")
        )

        assert await page.locator("#cnpj-radio").is_checked()
        assert await page.locator("#cnpj-radio").get_attribute("value") == "2"
        assert await page.locator("#cnpj").input_value() == "11222333000181"
        assert result["state"] == "waiting_user"
        await browser.close()


@pytest.mark.asyncio
async def test_ccir_result_page_clicks_baixar_ccir_once() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.route(
            "https://sncr.serpro.gov.br/ccir/opcoesCcir**",
            lambda route: route.fulfill(
                body="""
                    <main>
                      <h1>CCIR Gerado</h1>
                      <button id="download" type="button" onclick="window.downloadClicks++">
                        Baixar CCIR
                      </button>
                    </main>
                """,
                content_type="text/html",
            ),
        )
        await page.goto("https://sncr.serpro.gov.br/ccir/opcoesCcir?windowId=327")
        await page.evaluate("window.downloadClicks = 0")
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "ccir.js")

        result = await page.evaluate(
            "item => CertificateFillers.prepare(item)",
            {
                "item_id": "ccir-item-1",
                "kind": "RURAL_CCIR",
                "rural_property": {},
            },
        )
        await page.add_script_tag(path=CONTENT / "ccir.js")
        await page.evaluate(
            "item => CertificateFillers.prepare(item)",
            {
                "item_id": "ccir-item-1",
                "kind": "RURAL_CCIR",
                "rural_property": {},
            },
        )

        assert result["state"] == "handled"
        assert await page.evaluate("window.downloadClicks") == 1
        await browser.close()


@pytest.mark.asyncio
async def test_ccir_result_page_requests_manual_download_when_button_is_missing() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.route(
            "https://sncr.serpro.gov.br/ccir/opcoesCcir**",
            lambda route: route.fulfill(body="<main><h1>CCIR Gerado</h1></main>", content_type="text/html"),
        )
        await page.goto("https://sncr.serpro.gov.br/ccir/opcoesCcir?windowId=327")
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "ccir.js")
        await page.evaluate(
            "() => { CertificateCommon.waitForCondition = async () => { throw new Error('not found') } }"
        )

        result = await page.evaluate(
            "item => CertificateFillers.prepare(item)",
            {
                "item_id": "ccir-item-2",
                "kind": "RURAL_CCIR",
                "rural_property": {},
            },
        )

        assert result["state"] == "waiting_user"
        assert "Baixar CCIR" in result["message"]
        await browser.close()


@pytest.mark.asyncio
async def test_trf_restores_cpf_when_reactive_form_clears_it_after_organ_selection() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "trf.html").read_text(encoding="utf-8"))
        await page.evaluate("window.resetCpfAfterLastOrganSelection = true")
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "trf.js")

        await page.evaluate(
            "item => CertificateFillers.prepare(item)",
            item("TRF"),
        )
        await page.wait_for_timeout(100)

        assert await page.locator("#cpf").input_value() == "52998224725"
        await browser.close()


@pytest.mark.asyncio
async def test_trf_selects_organs_when_autocomplete_discards_blurred_search() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "trf.html").read_text(encoding="utf-8"))
        await page.evaluate("window.resetOrganSearchOnBlur = true")
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "trf.js")

        try:
            result = await asyncio.wait_for(
                page.evaluate("item => CertificateFillers.prepare(item)", item("TRF")),
                timeout=3,
            )
        except TimeoutError:
            pytest.fail("O preenchimento do autocomplete do TRF ficou travado.")

        assert result["state"] == "waiting_user"
        assert await page.locator("#selected-organs .selected-organ").all_inner_texts() == [
            "TRIBUNAL REGIONAL FEDERAL DA 1ª REGIÃO (2º Grau)",
            "SEÇÃO JUDICIÁRIA DO ESTADO DE GOIÁS",
        ]
        assert await page.locator("#cpf").input_value() == "52998224725"
        await browser.close()


@pytest.mark.asyncio
async def test_trf_recognizes_selected_organ_with_a_trailing_remove_action() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "trf.html").read_text(encoding="utf-8"))
        await page.evaluate("window.organChipHasTrailingAction = true")
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "trf.js")

        try:
            result = await asyncio.wait_for(
                page.evaluate("item => CertificateFillers.prepare(item)", item("TRF")),
                timeout=3,
            )
        except TimeoutError:
            pytest.fail("A seleção do órgão do TRF não foi reconhecida.")

        assert result["state"] == "waiting_user"
        assert await page.locator(".selected-organ-label").all_inner_texts() == [
            "TRIBUNAL REGIONAL FEDERAL DA 1ª REGIÃO (2º Grau)",
            "SEÇÃO JUDICIÁRIA DO ESTADO DE GOIÁS",
        ]
        assert await page.locator("#cpf").input_value() == "52998224725"
        await browser.close()


@pytest.mark.asyncio
async def test_trf_waits_for_dropdown_hydration_before_selecting_options() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <label for="type">Tipo de Certidão</label>
            <button id="type" role="combobox" aria-label="Tipo de Certidão"
                    aria-expanded="false">Selecione</button>
            <output id="selected-type"></output>
            <label for="organs">Órgão(s)</label>
            <input id="organs" formcontrolname="orgaoControl" role="combobox"
                   aria-label="Órgão(s)" aria-expanded="false">
            <div id="selected-organs"></div>
            <input id="cpf-radio" type="radio" name="document" value="1">
            <label for="cpf-radio">CPF</label>
            <label for="cpf">CPF</label>
            <input id="cpf" formcontrolname="cpf" placeholder="Ex. 000.000.000-00">
            """
        )
        await page.evaluate(
            """() => {
                window.controlClicks = 0;
                setTimeout(() => {
                    const type = document.querySelector('#type');
                    const organs = document.querySelector('#organs');
                    const showOptions = values => {
                        document.querySelector('#options')?.remove();
                        const container = document.createElement('div');
                        container.id = 'options';
                        values.forEach(value => {
                            const option = document.createElement('button');
                            option.type = 'button';
                            option.setAttribute('role', 'option');
                            option.textContent = value;
                            option.onclick = () => {
                                if (value === 'Cível') {
                                    document.querySelector('#selected-type').textContent = value;
                                    type.textContent = value;
                                } else {
                                    const chip = document.createElement('span');
                                    chip.className = 'selected-organ';
                                    chip.textContent = value;
                                    document.querySelector('#selected-organs').append(chip);
                                    organs.value = '';
                                }
                                type.setAttribute('aria-expanded', 'false');
                                organs.setAttribute('aria-expanded', 'false');
                                container.remove();
                            };
                            container.append(option);
                        });
                        document.body.append(container);
                    };
                    type.onclick = () => {
                        window.controlClicks += 1;
                        type.setAttribute('aria-expanded', 'true');
                        showOptions(['Cível']);
                    };
                    organs.addEventListener('click', () => {
                        window.controlClicks += 1;
                        organs.setAttribute('aria-expanded', 'true');
                        showOptions([
                            'TRIBUNAL REGIONAL FEDERAL DA 1ª REGIÃO (2º Grau)',
                            'SEÇÃO JUDICIÁRIA DO ESTADO DE GOIÁS'
                        ]);
                    });
                }, 75);
            }"""
        )
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.evaluate(
            """() => {
                const waitForValue = CertificateCommon.waitForValue;
                CertificateCommon.waitForValue = (find, timeoutMs = 600) => (
                    waitForValue(find, Math.min(timeoutMs, 600))
                );
            }"""
        )
        await page.add_script_tag(path=CONTENT / "trf.js")

        result = await page.evaluate(
            "item => CertificateFillers.prepare(item)", item("TRF")
        )

        assert result["state"] == "waiting_user"
        assert await page.locator("#selected-type").inner_text() == "Cível"
        assert await page.locator("#selected-organs .selected-organ").all_inner_texts() == [
            "TRIBUNAL REGIONAL FEDERAL DA 1ª REGIÃO (2º Grau)",
            "SEÇÃO JUDICIÁRIA DO ESTADO DE GOIÁS",
        ]
        assert await page.locator("#cpf").input_value() == "52998224725"
        await browser.close()


@pytest.mark.asyncio
async def test_trf_reinjection_keeps_only_one_print_watcher() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content((FIXTURES / "trf.html").read_text(encoding="utf-8"))
        await page.add_script_tag(path=CONTENT / "common.js")
        await page.add_script_tag(path=CONTENT / "trf.js")

        first = await page.evaluate(
            "item => CertificateFillers.prepare(item)", item("TRF")
        )
        await page.add_script_tag(path=CONTENT / "trf.js")
        second = await page.evaluate(
            "item => CertificateFillers.prepare(item)", item("TRF")
        )
        await page.locator("#emit").click()
        await page.wait_for_timeout(100)

        assert first["state"] == "waiting_user"
        assert second["state"] == "waiting_user"
        assert await page.evaluate("window.printClicks") == 1
        await browser.close()
