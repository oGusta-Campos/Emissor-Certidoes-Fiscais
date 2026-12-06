from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/error_capture.js")
BACKGROUND = Path("extension/background.js")
ROUTING = Path("extension/portal_routing.js")


def test_background_waits_for_the_bound_portal_before_starting_early_capture() -> None:
    source = BACKGROUND.read_text(encoding="utf-8")

    ensure_body = source.split("function ensureCaptureWork(item) {", 1)[1].split(
        "\n}", 1
    )[0]
    assert 'workBinding?.itemId !== item.item_id' in ensure_body
    assert 'workBinding.phase !== "ready"' in ensure_body
    assert '!Number.isInteger(workBinding.tabId)' in ensure_body


def test_background_ends_an_early_capture_when_the_portal_cannot_open() -> None:
    source = BACKGROUND.read_text(encoding="utf-8")

    assert "async function reportPortalOpeningFailure(itemId, message)" in source
    opening_body = source.split("async function openWorkTab(item, generation) {", 1)[1].split(
        "\n}\n\nfunction startOpeningWorkTab", 1
    )[0]
    assert 'await reportPortalOpeningFailure(itemId, message);' in opening_body


@pytest.mark.asyncio
async def test_error_capture_prints_the_bound_portal_tab_and_downloads_a_pdf() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        if SCRIPT.exists():
            await page.add_script_tag(path=SCRIPT)
        result = await page.evaluate(
            """async () => {
                const calls = [];
                const dependencies = {
                    tabs: {get: async tabId => ({id: tabId, url: 'https://portal.test/erro'})},
                    debuggerApi: {
                        attach: async (target, version) => calls.push(['attach', target, version]),
                        sendCommand: async (target, command, options) => {
                            calls.push(['command', target, command, options]);
                            return {data: 'JVBERi0xLjcK'};
                        },
                        detach: async target => calls.push(['detach', target]),
                    },
                    download: async options => { calls.push(['download', options]); return 73; },
                    scopeMatches: (item, url) => item.kind === 'STATE' && url.includes('portal.test'),
                };
                const outcome = await globalThis.ErrorCapture?.start(
                    {item_id: 'item-1', kind: 'STATE'},
                    17,
                    dependencies,
                ) ?? null;
                return {outcome, calls};
            }"""
        )
        await browser.close()

    assert result["outcome"] == {"accepted": True, "downloadId": 73}
    assert result["calls"][0] == ["attach", {"tabId": 17}, "1.3"]
    assert result["calls"][1][2] == "Page.printToPDF"
    assert result["calls"][1][3] == {
        "printBackground": True,
        "preferCSSPageSize": True,
    }
    assert result["calls"][2] == ["detach", {"tabId": 17}]
    assert result["calls"][3] == [
        "download",
        {
            "url": "data:application/pdf;base64,JVBERi0xLjcK",
            "filename": "emissor-erro-item-1.pdf",
            "saveAs": False,
        },
    ]


@pytest.mark.asyncio
async def test_error_capture_rejects_a_tab_outside_the_active_portal() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        if SCRIPT.exists():
            await page.add_script_tag(path=SCRIPT)
        result = await page.evaluate(
            """async () => globalThis.ErrorCapture?.start(
                {item_id: 'item-1', kind: 'STATE'},
                17,
                {
                    tabs: {get: async () => ({id: 17, url: 'https://example.com/'})},
                    debuggerApi: {attach: async () => { throw new Error('must-not-attach'); }},
                    download: async () => 1,
                    scopeMatches: () => false,
                },
            ) ?? null"""
        )
        await browser.close()

    assert result == {"accepted": False, "reason": "tab-outside-portal"}


@pytest.mark.asyncio
async def test_error_capture_always_detaches_after_print_failure() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        if SCRIPT.exists():
            await page.add_script_tag(path=SCRIPT)
        result = await page.evaluate(
            """async () => {
                let detached = false;
                const outcome = await globalThis.ErrorCapture?.start(
                    {item_id: 'item-1', kind: 'STATE'},
                    17,
                    {
                        tabs: {get: async () => ({id: 17, url: 'https://portal.test/'})},
                        debuggerApi: {
                            attach: async () => {},
                            sendCommand: async () => { throw new Error('print-failed'); },
                            detach: async () => { detached = true; },
                        },
                        download: async () => 1,
                        scopeMatches: () => true,
                    },
                ) ?? null;
                return {outcome, detached};
            }"""
        )
        await browser.close()

    assert result == {
        "outcome": {"accepted": False, "reason": "print-failed"},
        "detached": True,
    }


@pytest.mark.asyncio
async def test_error_capture_rejects_an_invalid_download_identifier() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)
        result = await page.evaluate(
            """async () => globalThis.ErrorCapture.start(
                {item_id: 'item-1', kind: 'STATE'},
                17,
                {
                    tabs: {get: async () => ({id: 17, url: 'https://portal.test/'})},
                    debuggerApi: {
                        attach: async () => {},
                        sendCommand: async () => ({data: 'JVBERi0xLjcK'}),
                        detach: async () => {},
                    },
                    download: async () => undefined,
                    scopeMatches: () => true,
                },
            )"""
        )
        await browser.close()

    assert result == {"accepted": False, "reason": "download-failed"}


@pytest.mark.asyncio
async def test_error_capture_reports_a_download_api_failure_precisely() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.add_script_tag(path=SCRIPT)
        result = await page.evaluate(
            """async () => globalThis.ErrorCapture.start(
                {item_id: 'item-1', kind: 'STATE'},
                17,
                {
                    tabs: {get: async () => ({id: 17, url: 'https://portal.test/'})},
                    debuggerApi: {
                        attach: async () => {},
                        sendCommand: async () => ({data: 'JVBERi0xLjcK'}),
                        detach: async () => {},
                    },
                    download: async () => { throw new Error('download-api'); },
                    scopeMatches: () => true,
                },
            )"""
        )
        await browser.close()

    assert result == {"accepted": False, "reason": "download-failed"}


@pytest.mark.asyncio
async def test_background_keeps_polling_while_printing_is_slow() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const item = {item_id: 'item-1', kind: 'STATE', seller: {cpf: '52998224725'}};
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    item,
                    itemFetches: 0,
                    stored: {
                        certificateWorkContextV1: {
                            item,
                            binding: {itemId: 'item-1', tabId: 17, phase: 'ready'},
                            captureState: null,
                        },
                    },
                    printStarts: 0,
                };
                globalThis.ErrorCapture = {
                    start: async () => {
                        testState.printStarts += 1;
                        return new Promise(() => {});
                    },
                };
                globalThis.DownloadMatching = {matchesActivePortal: () => false};
                globalThis.DiagnosticMessage = {sanitize: () => null};
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepare: () => false,
                    shouldPrepareReusedTab: () => false,
                    shouldPrepareStateTransition: () => false,
                };
                globalThis.TabReadiness = {navigate: async (_tabs, id, url) => ({id, url})};
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    debugger: {},
                    downloads: {
                        download: async () => 73,
                        search: async () => [],
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {session: {
                        get: async () => testState.stored,
                        set: async value => Object.assign(testState.stored, value),
                        remove: async key => { delete testState.stored[key]; },
                    }},
                    tabs: {
                        get: async () => ({id: 17, url: 'https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp'}),
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        sendMessage: async () => ({state: 'waiting_user'}),
                    },
                };
                globalThis.fetch = async url => {
                    const address = String(url);
                    if (address.endsWith('/connection.json')) {
                        return {ok: true, status: 200, json: async () => ({client_key: 'test'})};
                    }
                    if (address.includes('/session?')) {
                        return {ok: true, status: 200, json: async () => ({token: 'token'})};
                    }
                    if (address.includes('/item?')) {
                        testState.itemFetches += 1;
                        if (testState.itemFetches === 1) {
                            return {ok: true, status: 200, json: async () => ({
                                item: testState.item,
                                capture_request_id: 'capture-1',
                            })};
                        }
                        return new Promise(() => {});
                    }
                    if (address.endsWith('/events')) {
                        return {ok: true, status: 202, json: async () => ({accepted: true})};
                    }
                    throw new Error(`unexpected fetch: ${address}`);
                };
            }"""
        )
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        await page.wait_for_function("testState.printStarts === 1 && testState.itemFetches >= 2")
        result = await page.evaluate(
            "({printStarts: testState.printStarts, itemFetches: testState.itemFetches})"
        )
        await browser.close()

    assert result == {"printStarts": 1, "itemFetches": 2}


@pytest.mark.asyncio
async def test_background_recovers_a_completed_capture_download_after_restart() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const item = {item_id: 'item-1', kind: 'STATE', seller: {cpf: '52998224725'}};
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    item,
                    itemFetches: 0,
                    events: [],
                    printStarts: 0,
                    stored: {certificateWorkContextV1: {
                        item,
                        binding: {itemId: 'item-1', tabId: 17, phase: 'ready'},
                        captureState: {
                            itemId: 'item-1', requestId: 'capture-1', phase: 'downloading',
                            downloadId: 73, requestedAt: new Date().toISOString(),
                            startedPosted: true,
                        },
                    }},
                };
                globalThis.ErrorCapture = {start: async () => { testState.printStarts += 1; }};
                globalThis.DownloadMatching = {matchesActivePortal: () => false};
                globalThis.DiagnosticMessage = {sanitize: () => null};
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepare: () => false,
                    shouldPrepareReusedTab: () => false,
                    shouldPrepareStateTransition: () => false,
                };
                globalThis.TabReadiness = {navigate: async (_tabs, id, url) => ({id, url})};
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    debugger: {},
                    downloads: {
                        download: async () => 73,
                        search: async query => query.id === 73 ? [{
                            id: 73, state: 'complete', filename: 'C:/Downloads/emissor-erro-item-1.pdf',
                            startTime: new Date().toISOString(),
                        }] : [],
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {session: {
                        get: async () => testState.stored,
                        set: async value => Object.assign(testState.stored, value),
                        remove: async key => { delete testState.stored[key]; },
                    }},
                    tabs: {
                        get: async () => ({id: 17, url: 'https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp'}),
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        sendMessage: async () => ({state: 'waiting_user'}),
                    },
                };
                globalThis.fetch = async (url, options = {}) => {
                    const address = String(url);
                    if (address.endsWith('/connection.json')) {
                        return {ok: true, status: 200, json: async () => ({client_key: 'test'})};
                    }
                    if (address.includes('/session?')) {
                        return {ok: true, status: 200, json: async () => ({token: 'token'})};
                    }
                    if (address.includes('/item?')) {
                        testState.itemFetches += 1;
                        if (testState.itemFetches === 1) {
                            return {ok: true, status: 200, json: async () => ({
                                item: testState.item, capture_request_id: 'capture-1',
                            })};
                        }
                        return new Promise(() => {});
                    }
                    if (address.endsWith('/events')) {
                        testState.events.push(JSON.parse(options.body));
                        return {ok: true, status: 202, json: async () => ({accepted: true})};
                    }
                    throw new Error(`unexpected fetch: ${address}`);
                };
            }"""
        )
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        await page.wait_for_function(
            "testState.events.some(event => event.type === 'capture_complete')"
        )
        result = await page.evaluate(
            """({
                printStarts: testState.printStarts,
                event: testState.events.find(event => event.type === 'capture_complete'),
                phase: testState.stored.certificateWorkContextV1.captureState.phase,
            })"""
        )
        await browser.close()

    assert result == {
        "printStarts": 0,
        "event": {
            "item_id": "item-1",
            "type": "capture_complete",
            "message": "Captura da página concluída.",
            "filename": "C:/Downloads/emissor-erro-item-1.pdf",
            "request_id": "capture-1",
        },
        "phase": "completed",
    }


@pytest.mark.asyncio
async def test_background_retries_a_pending_capture_by_its_unique_request_marker() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const item = {item_id: 'item-1', kind: 'STATE', seller: {cpf: '52998224725'}};
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    item,
                    itemFetches: 0,
                    events: [],
                    printStarts: 0,
                    filenames: [],
                    stored: {certificateWorkContextV1: {
                        item,
                        binding: {itemId: 'item-1', tabId: 17, phase: 'ready'},
                        captureState: {
                            itemId: 'item-1', requestId: 'capture-unique',
                            phase: 'download_pending', downloadId: null,
                            requestedAt: new Date(Date.now() - 10000).toISOString(),
                            pendingAt: new Date(Date.now() - 10000).toISOString(),
                        },
                    }},
                };
                globalThis.ErrorCapture = {
                    start: async (_item, _tab, dependencies) => {
                        testState.printStarts += 1;
                        await dependencies.beforeDownload();
                        testState.filenames.push(dependencies.filename);
                        return {accepted: false, reason: 'download-failed'};
                    },
                };
                globalThis.DownloadMatching = {matchesActivePortal: () => false};
                globalThis.DiagnosticMessage = {sanitize: () => null};
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepare: () => false,
                    shouldPrepareReusedTab: () => false,
                    shouldPrepareStateTransition: () => false,
                };
                globalThis.TabReadiness = {navigate: async (_tabs, id, url) => ({id, url})};
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}}, debugger: {},
                    downloads: {
                        download: async () => 73,
                        search: async () => [],
                        onCreated: {addListener() {}}, onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {session: {
                        get: async () => testState.stored,
                        set: async value => Object.assign(testState.stored, value),
                        remove: async key => { delete testState.stored[key]; },
                    }},
                    tabs: {
                        get: async () => ({id: 17, url: 'https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp'}),
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        sendMessage: async () => ({state: 'waiting_user'}),
                    },
                };
                globalThis.fetch = async (url, options = {}) => {
                    const address = String(url);
                    if (address.endsWith('/connection.json')) {
                        return {ok: true, status: 200, json: async () => ({client_key: 'test'})};
                    }
                    if (address.includes('/session?')) {
                        return {ok: true, status: 200, json: async () => ({token: 'token'})};
                    }
                    if (address.includes('/item?')) {
                        testState.itemFetches += 1;
                        if (testState.itemFetches === 1) {
                            return {ok: true, status: 200, json: async () => ({
                                item: testState.item, capture_request_id: 'capture-unique',
                            })};
                        }
                        return new Promise(() => {});
                    }
                    if (address.endsWith('/events')) {
                        testState.events.push(JSON.parse(options.body));
                        return {ok: true, status: 202, json: async () => ({accepted: true})};
                    }
                    throw new Error(`unexpected fetch: ${address}`);
                };
            }"""
        )
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        await page.wait_for_function("testState.printStarts === 1")
        result = await page.evaluate(
            "({printStarts: testState.printStarts, filenames: testState.filenames})"
        )
        await browser.close()

    assert result == {
        "printStarts": 1,
        "filenames": ["emissor-erro-item-1-capture-unique.pdf"],
    }


@pytest.mark.asyncio
async def test_background_reports_an_interrupted_capture_download() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const item = {item_id: 'item-1', kind: 'STATE', seller: {cpf: '52998224725'}};
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    item, itemFetches: 0, events: [],
                    stored: {certificateWorkContextV1: {
                        item,
                        binding: {itemId: 'item-1', tabId: 17, phase: 'ready'},
                        captureState: {
                            itemId: 'item-1', requestId: 'capture-1', phase: 'downloading',
                            downloadId: 73, requestedAt: new Date().toISOString(),
                            startedPosted: true,
                        },
                    }},
                };
                globalThis.ErrorCapture = {start: async () => ({accepted: false})};
                globalThis.DownloadMatching = {matchesActivePortal: () => false};
                globalThis.DiagnosticMessage = {sanitize: () => null};
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepare: () => false,
                    shouldPrepareReusedTab: () => false,
                    shouldPrepareStateTransition: () => false,
                };
                globalThis.TabReadiness = {navigate: async (_tabs, id, url) => ({id, url})};
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}}, debugger: {},
                    downloads: {
                        download: async () => 73,
                        search: async () => [{
                            id: 73, state: 'interrupted', filename: 'C:/Downloads/error.pdf',
                            startTime: new Date().toISOString(),
                        }],
                        onCreated: {addListener() {}}, onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {session: {
                        get: async () => testState.stored,
                        set: async value => Object.assign(testState.stored, value),
                        remove: async key => { delete testState.stored[key]; },
                    }},
                    tabs: {
                        get: async () => ({id: 17, url: 'https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp'}),
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        sendMessage: async () => ({state: 'waiting_user'}),
                    },
                };
                globalThis.fetch = async (url, options = {}) => {
                    const address = String(url);
                    if (address.endsWith('/connection.json')) {
                        return {ok: true, status: 200, json: async () => ({client_key: 'test'})};
                    }
                    if (address.includes('/session?')) {
                        return {ok: true, status: 200, json: async () => ({token: 'token'})};
                    }
                    if (address.includes('/item?')) {
                        testState.itemFetches += 1;
                        if (testState.itemFetches === 1) {
                            return {ok: true, status: 200, json: async () => ({
                                item: testState.item, capture_request_id: 'capture-1',
                            })};
                        }
                        return new Promise(() => {});
                    }
                    if (address.endsWith('/events')) {
                        testState.events.push(JSON.parse(options.body));
                        return {ok: true, status: 202, json: async () => ({accepted: true})};
                    }
                    throw new Error(`unexpected fetch: ${address}`);
                };
            }"""
        )
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        await page.wait_for_function(
            "testState.events.some(event => event.type === 'capture_failed')"
        )
        event = await page.evaluate(
            "testState.events.find(event => event.type === 'capture_failed')"
        )
        await browser.close()

    assert event["request_id"] == "capture-1"
    assert "download" in event["message"].casefold()


def test_background_polls_and_handles_each_capture_request_once() -> None:
    source = BACKGROUND.read_text(encoding="utf-8")

    assert '"error_capture.js"' in source
    assert "known_capture=" in source
    assert "captureState" in source
    assert "void ensureCaptureWork(" in source
    assert "capture_complete" in source
    assert "capture_request_id" in source
