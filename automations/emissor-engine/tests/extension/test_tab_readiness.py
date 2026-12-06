from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import async_playwright


SCRIPT = Path("extension/tab_readiness.js")
ROUTING = Path("extension/portal_routing.js")
BACKGROUND = Path("extension/background.js")


@pytest.mark.asyncio
async def test_automatic_submission_is_reserved_for_the_active_tab_across_restore() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                globalThis.importScripts = () => {};
                const item = {item_id: 'item-a', kind: 'FEDERAL', seller: {type: 'PF'}};
                const url = 'https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cpf';
                const key = 'certificateWorkContextV1';
                const storage = {
                    [key]: {item, binding: {itemId: item.item_id, tabId: 17, phase: 'ready'}},
                };
                globalThis.testState = {url, item, events: [], bridgeItem: item};
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {onCreated: {addListener() {}}, onChanged: {addListener() {}}},
                    runtime: {
                        getURL: path => path,
                        onMessage: {addListener(listener) { testState.listener = listener; }},
                    },
                    storage: {session: {
                        async get(name) { return {[name]: structuredClone(storage[name])}; },
                        async set(values) { Object.assign(storage, structuredClone(values)); },
                    }},
                    tabs: {
                        get: async id => ({id, url}),
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}},
                    },
                };
                globalThis.fetch = async (address, options) => {
                    let body;
                    if (address === 'connection.json') body = {client_key: 'test'};
                    else if (address.includes('/session?')) body = {token: 'test'};
                    else if (address.endsWith('/item?wait=0')) body = {item: testState.bridgeItem};
                    else if (address.includes('/item?wait=2')) return new Promise(() => {});
                    else if (address.endsWith('/events')) {
                        testState.events.push(JSON.parse(options.body).type);
                        body = {};
                    } else throw new Error('Unexpected request');
                    return {ok: true, status: 200, json: async () => body};
                };
            }"""
        )
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        result = await page.evaluate(
            """async () => {
                const authorize = (tabId, frameId = 0) => new Promise(resolve => {
                    testState.listener(
                        {type: 'authorize-automatic-submission', item_id: testState.item.item_id},
                        {tab: {id: tabId}, url: testState.url, frameId},
                        response => resolve(response.accepted),
                    );
                });
                const invalid = await Promise.all([authorize(42), authorize(17, 1)]);
                const concurrent = await Promise.all([authorize(17), authorize(17)]);
                workBinding = null;
                activeItem = null;
                const restored = await restoreWorkContext();
                const duplicate = await authorize(17);
                return {invalid, concurrent, restored, duplicate, events: testState.events};
            }"""
        )
        await browser.close()

    assert result["invalid"] == [False, False]
    assert sorted(result["concurrent"]) == [False, True]
    assert result["restored"]
    assert not result["duplicate"]
    assert result["events"] == ["filled"]


@pytest.mark.asyncio
async def test_navigation_listener_is_registered_before_update_and_resolves_on_complete() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        if SCRIPT.exists():
            await page.add_script_tag(path=SCRIPT)

        result = await page.evaluate(
            """async () => {
                const listeners = [];
                const events = [];
                const tabs = {
                    onUpdated: {
                        addListener(listener) { listeners.push(listener); events.push('listen'); },
                        removeListener(listener) {
                            const index = listeners.indexOf(listener);
                            if (index >= 0) listeners.splice(index, 1);
                            events.push('remove');
                        }
                    },
                    async update(tabId, options) {
                        events.push(`update:${tabId}:${options.url}`);
                        for (const listener of [...listeners]) {
                            listener(tabId, {status: 'complete'}, {id: tabId, url: options.url});
                        }
                        return {id: tabId, url: options.url};
                    }
                };
                const tab = await globalThis.TabReadiness?.navigate(
                    tabs, 17, 'https://sistemas.trf1.jus.br/certidao/#/solicitacao', 100
                );
                return {events, tab, listeners: listeners.length};
            }"""
        )
        await browser.close()

    assert result == {
        "events": [
            "listen",
            "update:17:https://sistemas.trf1.jus.br/certidao/#/solicitacao",
            "remove",
        ],
        "tab": {"id": 17, "url": "https://sistemas.trf1.jus.br/certidao/#/solicitacao"},
        "listeners": 0,
    }


@pytest.mark.asyncio
async def test_navigation_ignores_an_old_completion_for_the_same_tab() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        if SCRIPT.exists():
            await page.add_script_tag(path=SCRIPT)

        result = await page.evaluate(
            """async () => {
                const listeners = [];
                const oldUrl = 'https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp';
                const requestedUrl = 'https://sistemas.trf1.jus.br/certidao/#/solicitacao';
                const tabs = {
                    onUpdated: {
                        addListener(listener) { listeners.push(listener); },
                        removeListener(listener) {
                            const index = listeners.indexOf(listener);
                            if (index >= 0) listeners.splice(index, 1);
                        }
                    },
                    async update(tabId, options) {
                        return {id: tabId, url: options.url};
                    }
                };

                let settled = false;
                const navigation = globalThis.TabReadiness.navigate(
                    tabs, 17, requestedUrl, 100
                );
                navigation.then(() => { settled = true; });
                await Promise.resolve();

                for (const listener of [...listeners]) {
                    listener(17, {status: 'complete'}, {id: 17, url: oldUrl});
                }
                await Promise.resolve();
                const settledAfterOldCompletion = settled;

                for (const listener of [...listeners]) {
                    listener(17, {status: 'complete'}, {id: 17, url: requestedUrl});
                }
                const tab = await navigation;
                return {settledAfterOldCompletion, tab, listeners: listeners.length};
            }"""
        )
        await browser.close()

    assert result == {
        "settledAfterOldCompletion": False,
        "tab": {"id": 17, "url": "https://sistemas.trf1.jus.br/certidao/#/solicitacao"},
        "listeners": 0,
    }


@pytest.mark.asyncio
async def test_navigation_ignores_other_tabs_and_times_out_cleanly() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        if SCRIPT.exists():
            await page.add_script_tag(path=SCRIPT)

        result = await page.evaluate(
            """async () => {
                const listeners = [];
                const tabs = {
                    onUpdated: {
                        addListener(listener) { listeners.push(listener); },
                        removeListener(listener) {
                            const index = listeners.indexOf(listener);
                            if (index >= 0) listeners.splice(index, 1);
                        }
                    },
                    async update(tabId, options) {
                        for (const listener of [...listeners]) {
                            listener(tabId + 1, {status: 'complete'}, {id: tabId + 1, url: options.url});
                        }
                        return {id: tabId, url: options.url};
                    }
                };
                try {
                    await globalThis.TabReadiness?.navigate(tabs, 17, 'https://example.test', 20);
                    return {error: null, listeners: listeners.length};
                } catch (error) {
                    return {error: error.message, listeners: listeners.length};
                }
            }"""
        )
        await browser.close()

    assert result == {"error": "tab-load-timeout", "listeners": 0}


def test_background_uses_deterministic_navigation_instead_of_global_update_preparation() -> None:
    source = BACKGROUND.read_text(encoding="utf-8")

    assert '"tab_readiness.js"' in source
    assert "await TabReadiness.navigate(" in source
    assert "chrome.tabs.onUpdated.addListener(async" not in source


@pytest.mark.asyncio
async def test_background_does_not_prepare_after_an_unexpected_navigation_url() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                globalThis.importScripts = () => {};
                globalThis.testState = {events: [], itemFetches: 0, prepares: []};
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: () => true,
                    shouldPrepareStateTransition: () => false,
                };
                globalThis.TabReadiness = {
                    matchesRequestedUrl: (actual, requested) => actual === requested,
                    navigate: async (_tabs, tabId) => ({
                        id: tabId,
                        url: 'https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp',
                    }),
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    tabs: {
                        create: async () => ({id: 17, url: 'about:blank'}),
                        get: async () => ({id: 17, url: 'about:blank'}),
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        sendMessage: async (_tabId, message) => {
                            testState.prepares.push(message.item.item_id);
                            return {state: 'waiting_user', message: 'ready'};
                        },
                        update: async (_tabId, options) => ({id: 17, url: options.url}),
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
                            return {ok: true, status: 200, json: async () => ({item: {
                                item_id: 'item-8', kind: 'TRF', seller: {cpf: '52998224725'},
                            }})};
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
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        await page.wait_for_function(
            "testState.prepares.length > 0 || testState.events.some(event => event.type === 'portal_error')"
        )
        result = await page.evaluate(
            """({
                prepares: testState.prepares,
                eventTypes: testState.events.map(event => event.type),
            })"""
        )
        await browser.close()

    assert result["prepares"] == []
    assert "portal_error" in result["eventTypes"]


@pytest.mark.asyncio
async def test_bridge_polling_continues_while_a_slow_portal_is_opening() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                globalThis.importScripts = () => {};
                globalThis.testState = {itemFetches: 0};
                globalThis.PreparationRetry = {once: async (operation) => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: () => true,
                };
                globalThis.TabReadiness = {
                    navigate: () => new Promise(() => {}),
                };
                globalThis.chrome = {
                    alarms: {
                        create() {},
                        onAlarm: {addListener() {}},
                    },
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: (path) => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    tabs: {
                        create: async () => ({id: 17, url: 'about:blank'}),
                        get: async () => ({id: 17, url: 'about:blank'}),
                        onUpdated: {addListener() {}, removeListener() {}},
                        onRemoved: {addListener() {}},
                        sendMessage: async () => ({state: 'waiting_user'}),
                        update: async (_tabId, options) => ({id: 17, url: options.url}),
                    },
                };
                globalThis.fetch = async (url) => {
                    const address = String(url);
                    if (address.endsWith('/connection.json')) {
                        return {ok: true, status: 200, json: async () => ({client_key: 'test'})};
                    }
                    if (address.includes('/session?')) {
                        return {ok: true, status: 200, json: async () => ({token: 'token'})};
                    }
                    if (address.includes('/item?')) {
                        globalThis.testState.itemFetches += 1;
                        if (globalThis.testState.itemFetches === 1) {
                            return {
                                ok: true,
                                status: 200,
                                json: async () => ({
                                    item: {item_id: 'item-8', kind: 'TRF', cpf: '12345678909'},
                                }),
                            };
                        }
                        return new Promise(() => {});
                    }
                    throw new Error(`unexpected fetch: ${address}`);
                };
            }"""
        )
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        await page.wait_for_timeout(100)
        item_fetches = await page.evaluate("globalThis.testState.itemFetches")
        await browser.close()

    assert item_fetches == 2


@pytest.mark.asyncio
async def test_background_prepares_state_confirmation_when_content_script_reports_ready() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                globalThis.importScripts = () => {};
                    globalThis.testState = {
                        itemFetches: 0,
                        prepares: [],
                        updateListeners: [],
                        runtimeListeners: [],
                        currentUrl: 'about:blank',
                };
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: (preparedItemId, preparedUrl, itemId, pageUrl) => (
                        preparedItemId !== itemId || preparedUrl !== pageUrl
                    ),
                    shouldPrepareStateTransition: (kind, url) => (
                        kind === 'STATE' && url.endsWith('/Certidao/Emissao/certidao.asp')
                    ),
                    shouldPrepareReportedDocument: (kind, url) => (
                        kind === 'STATE' && url.endsWith('/Certidao/Emissao/certidao.asp')
                    ),
                };
                globalThis.TabReadiness = {
                    navigate: async (_tabs, tabId, url) => {
                        testState.currentUrl = url;
                        return {id: tabId, url};
                    },
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {
                            addListener(listener) { testState.runtimeListeners.push(listener); }
                        },
                    },
                    scripting: {executeScript: async () => []},
                    tabs: {
                        create: async () => ({id: 17, url: 'about:blank'}),
                        get: async () => ({id: 17, url: testState.currentUrl}),
                        onRemoved: {addListener() {}},
                        onUpdated: {
                            addListener(listener) { testState.updateListeners.push(listener); },
                            removeListener() {},
                        },
                        sendMessage: async (_tabId, message) => {
                            testState.prepares.push(message.item.item_id);
                            return {state: 'waiting_user', message: 'ready'};
                        },
                        update: async (_tabId, options) => ({id: 17, url: options.url}),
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
                    if (address.includes('/item?wait=0')) {
                        return {
                            ok: true,
                            status: 200,
                            json: async () => ({item: {
                                item_id: 'state-item',
                                kind: 'STATE',
                                seller: {cpf: '52998224725'},
                            }}),
                        };
                    }
                    if (address.includes('/item?')) {
                        testState.itemFetches += 1;
                        if (testState.itemFetches === 1) {
                            return {
                                ok: true,
                                status: 200,
                                json: async () => ({item: {
                                    item_id: 'state-item',
                                    kind: 'STATE',
                                    seller: {cpf: '52998224725'},
                                }}),
                            };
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
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        await page.wait_for_function("testState.prepares.length === 1")

        await page.evaluate(
            """async () => {
                const url = 'https://www.sefaz.go.gov.br/Certidao/Emissao/certidao.asp';
                testState.currentUrl = url;
                for (const listener of testState.runtimeListeners) {
                    await new Promise(resolve => {
                        const keepChannel = listener(
                            {type: 'portal-document-ready', url},
                            {tab: {id: 17}},
                            response => resolve({keepChannel, response})
                        );
                        if (!keepChannel) resolve({keepChannel, response: null});
                    });
                }
            }"""
        )
        await page.wait_for_timeout(100)
        result = await page.evaluate(
            "({prepares: testState.prepares, listeners: testState.runtimeListeners.length})"
        )
        await browser.close()

    assert result == {"prepares": ["state-item", "state-item"], "listeners": 1}


@pytest.mark.asyncio
async def test_background_recovers_active_item_when_a_cold_worker_receives_page_ready() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    createdTabs: 0,
                    itemFetches: 0,
                    prepares: [],
                    runtimeListeners: [],
                    stored: {
                        certificateWorkContextV1: {
                            item: {
                                item_id: 'trf-cold-item',
                                kind: 'TRF',
                                seller: {cpf: '52998224725'},
                            },
                            binding: {
                                itemId: 'trf-cold-item',
                                tabId: 17,
                                phase: 'ready',
                            },
                        },
                    },
                };
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: (preparedItemId, preparedUrl, itemId, pageUrl) => (
                        preparedItemId !== itemId || preparedUrl !== pageUrl
                    ),
                    shouldPrepareStateTransition: () => false,
                    shouldPrepareReportedDocument: (kind, url) => (
                        kind === 'TRF'
                        && url === 'https://sistemas.trf1.jus.br/certidao/#/solicitacao'
                    ),
                };
                globalThis.TabReadiness = {
                    navigate: async (_tabs, tabId, url) => ({id: tabId, url}),
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {
                            addListener(listener) { testState.runtimeListeners.push(listener); }
                        },
                    },
                    scripting: {executeScript: async () => []},
                    storage: {
                        session: {
                            async get() { return testState.stored; },
                            async set(value) { Object.assign(testState.stored, value); },
                            async remove(key) { delete testState.stored[key]; },
                        },
                    },
                    tabs: {
                        create: async () => {
                            testState.createdTabs += 1;
                            return {id: 99, url: 'about:blank'};
                        },
                        get: async tabId => ({
                            id: tabId,
                            active: true,
                            url: 'https://sistemas.trf1.jus.br/certidao/#/solicitacao',
                        }),
                        query: async () => [{
                            id: 17,
                            active: true,
                            url: 'https://sistemas.trf1.jus.br/certidao/#/solicitacao',
                        }],
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        sendMessage: async (_tabId, message) => {
                            testState.prepares.push(message.item.kind);
                            return {state: 'waiting_user', message: 'ready'};
                        },
                        update: async (tabId, options) => ({id: tabId, url: options.url}),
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
                    if (address.includes('/item?wait=2')) {
                        testState.itemFetches += 1;
                        if (testState.itemFetches > 1) return new Promise(() => {});
                        return {ok: true, status: 200, json: async () => ({item: {
                            item_id: 'trf-cold-item',
                            kind: 'TRF',
                            seller: {cpf: '52998224725'},
                        }})};
                    }
                    if (address.includes('/item?wait=0')) {
                        return {ok: true, status: 200, json: async () => ({item: {
                            item_id: 'trf-cold-item',
                            kind: 'TRF',
                            seller: {cpf: '52998224725'},
                        }})};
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

        result = await page.evaluate(
            """async () => {
                let response = null;
                const listener = testState.runtimeListeners[0];
                const keepChannel = listener(
                    {
                        type: 'portal-document-ready',
                        url: 'https://sistemas.trf1.jus.br/certidao/#/solicitacao',
                    },
                    {tab: {id: 17}},
                    value => { response = value; },
                );
                for (let attempt = 0; attempt < 100 && response === null; attempt += 1) {
                    await new Promise(resolve => setTimeout(resolve, 5));
                }
                return {
                    keepChannel,
                    response,
                    prepares: testState.prepares,
                    createdTabs: testState.createdTabs,
                };
            }"""
        )
        await browser.close()

    assert result == {
        "keepChannel": True,
        "response": {"accepted": True},
        "prepares": ["TRF"],
        "createdTabs": 0,
    }


@pytest.mark.asyncio
async def test_page_ready_without_a_persisted_binding_reloads_before_preparing() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const trfUrl = 'https://sistemas.trf1.jus.br/certidao/#/solicitacao';
                const trfResultUrl = 'https://sistemas.trf1.jus.br/certidao/#/resultado';
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    createdTabs: 0,
                    navigatedTabs: [],
                    prepares: [],
                    runtimeListeners: [],
                    stored: {},
                    tab: {id: 17, active: true, url: trfResultUrl},
                };
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: () => true,
                    shouldPrepareStateTransition: () => false,
                    shouldPrepareReportedDocument: (kind, url) => kind === 'TRF' && url === trfUrl,
                };
                globalThis.TabReadiness = {
                    navigate: async (_tabs, tabId, url) => {
                        testState.navigatedTabs.push(tabId);
                        testState.tab = {id: tabId, active: true, url};
                        return testState.tab;
                    },
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener(listener) { testState.runtimeListeners.push(listener); }},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {
                        session: {
                            async get() { return testState.stored; },
                            async set(value) { Object.assign(testState.stored, value); },
                            async remove(key) { delete testState.stored[key]; },
                        },
                    },
                    tabs: {
                        create: async () => {
                            testState.createdTabs += 1;
                            return {id: 99, url: 'about:blank'};
                        },
                        get: async tabId => tabId === testState.tab.id ? testState.tab : null,
                        query: async () => [testState.tab],
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        update: async (tabId, options) => ({id: tabId, url: options.url}),
                        sendMessage: async (tabId, message) => {
                            testState.prepares.push({tabId, itemId: message.item.item_id});
                            return {state: 'waiting_user', message: 'ready'};
                        },
                    },
                };
                const item = {
                    item_id: 'trf-unbound-item', kind: 'TRF', seller: {cpf: '52998224725'},
                };
                globalThis.fetch = async url => {
                    const address = String(url);
                    if (address.endsWith('/connection.json')) {
                        return {ok: true, status: 200, json: async () => ({client_key: 'test'})};
                    }
                    if (address.includes('/session?')) {
                        return {ok: true, status: 200, json: async () => ({token: 'token'})};
                    }
                    if (address.includes('/item?wait=2')) return new Promise(() => {});
                    if (address.includes('/item?wait=0')) {
                        return {ok: true, status: 200, json: async () => ({item})};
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
        result = await page.evaluate(
            """async () => {
                let answer = null;
                testState.runtimeListeners[0](
                    {type: 'portal-document-ready', url: testState.tab.url},
                    {tab: testState.tab, frameId: 0},
                    value => { answer = value; },
                );
                for (let attempt = 0; attempt < 100 && answer === null; attempt += 1) {
                    await new Promise(resolve => setTimeout(resolve, 5));
                }
                for (let attempt = 0; attempt < 100 && testState.prepares.length === 0; attempt += 1) {
                    await new Promise(resolve => setTimeout(resolve, 5));
                }
                return {
                    answer,
                    createdTabs: testState.createdTabs,
                    navigatedTabs: testState.navigatedTabs,
                    prepares: testState.prepares,
                };
            }"""
        )
        await browser.close()

    assert result == {
        "answer": {"accepted": False},
        "createdTabs": 0,
        "navigatedTabs": [17],
        "prepares": [{"tabId": 17, "itemId": "trf-unbound-item"}],
    }


@pytest.mark.asyncio
async def test_cold_poll_reloads_the_single_existing_trf_tab_instead_of_opening_another() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const trfUrl = 'https://sistemas.trf1.jus.br/certidao/#/solicitacao';
                const trfResultUrl = 'https://sistemas.trf1.jus.br/certidao/#/resultado';
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    createdTabs: 0,
                    itemFetches: 0,
                    navigatedTabs: [],
                    prepares: [],
                    stored: {},
                    tabs: new Map([[17, {id: 17, active: true, url: trfResultUrl}]]),
                };
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: (preparedItemId, preparedUrl, itemId, pageUrl) => (
                        preparedItemId !== itemId || preparedUrl !== pageUrl
                    ),
                    shouldPrepareStateTransition: () => false,
                    shouldPrepareReportedDocument: (kind, url) => kind === 'TRF' && url === trfUrl,
                };
                globalThis.TabReadiness = {
                    navigate: async (_tabs, tabId, url) => {
                        testState.navigatedTabs.push(tabId);
                        const tab = {id: tabId, active: true, url};
                        testState.tabs.set(tabId, tab);
                        return tab;
                    },
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {
                        session: {
                            async get() { return testState.stored; },
                            async set(value) { Object.assign(testState.stored, value); },
                            async remove(key) { delete testState.stored[key]; },
                        },
                    },
                    tabs: {
                        create: async () => {
                            testState.createdTabs += 1;
                            return {id: 99, url: 'about:blank'};
                        },
                        get: async tabId => testState.tabs.get(tabId),
                        query: async () => [...testState.tabs.values()],
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        update: async (tabId, options) => ({id: tabId, url: options.url}),
                        sendMessage: async (tabId, message) => {
                            testState.prepares.push({tabId, itemId: message.item.item_id});
                            return {state: 'waiting_user', message: 'ready'};
                        },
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
                            return {ok: true, status: 200, json: async () => ({item: {
                                item_id: 'trf-first-item',
                                kind: 'TRF',
                                seller: {cpf: '52998224725'},
                            }})};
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
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        await page.wait_for_function("testState.prepares.length === 1")
        result = await page.evaluate(
            "({createdTabs: testState.createdTabs, navigatedTabs: testState.navigatedTabs, "
            "prepares: testState.prepares})"
        )
        await browser.close()

    assert result == {
        "createdTabs": 0,
        "navigatedTabs": [17],
        "prepares": [{"tabId": 17, "itemId": "trf-first-item"}],
    }


@pytest.mark.asyncio
async def test_delayed_old_trf_tab_cannot_be_adopted_for_the_next_item() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const trfUrl = 'https://sistemas.trf1.jus.br/certidao/#/solicitacao';
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    itemFetches: 0,
                    prepares: [],
                    runtimeListeners: [],
                    stored: {
                        certificateWorkContextV1: {
                            item: {item_id: 'item-a', kind: 'TRF', seller: {cpf: '11111111111'}},
                            binding: {itemId: 'item-a', tabId: 17, phase: 'ready'},
                        },
                    },
                    tabs: new Map([
                        [17, {id: 17, active: true, url: trfUrl}],
                        [18, {id: 18, active: false, url: trfUrl}],
                    ]),
                };
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: (preparedItemId, preparedUrl, itemId, pageUrl) => (
                        preparedItemId !== itemId || preparedUrl !== pageUrl
                    ),
                    shouldPrepareStateTransition: () => false,
                    shouldPrepareReportedDocument: (kind, url) => kind === 'TRF' && url === trfUrl,
                };
                globalThis.TabReadiness = {
                    navigate: async (_tabs, tabId, url) => {
                        const tab = {id: tabId, active: true, url};
                        testState.tabs.set(tabId, tab);
                        return tab;
                    },
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener(listener) { testState.runtimeListeners.push(listener); }},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {
                        session: {
                            async get() { return testState.stored; },
                            async set(value) { Object.assign(testState.stored, value); },
                            async remove(key) { delete testState.stored[key]; },
                        },
                    },
                    tabs: {
                        create: async () => ({id: 99, url: 'about:blank'}),
                        get: async tabId => testState.tabs.get(tabId),
                        query: async () => [...testState.tabs.values()],
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        update: async (tabId, options) => ({id: tabId, url: options.url}),
                        sendMessage: async (tabId, message) => {
                            testState.prepares.push({tabId, itemId: message.item.item_id});
                            return {state: 'waiting_user', message: 'ready'};
                        },
                    },
                };
                const itemB = {
                    item_id: 'item-b', kind: 'TRF', seller: {cpf: '52998224725'},
                };
                globalThis.fetch = async url => {
                    const address = String(url);
                    if (address.endsWith('/connection.json')) {
                        return {ok: true, status: 200, json: async () => ({client_key: 'test'})};
                    }
                    if (address.includes('/session?')) {
                        return {ok: true, status: 200, json: async () => ({token: 'token'})};
                    }
                    if (address.includes('/item?wait=0')) {
                        return {ok: true, status: 200, json: async () => ({item: itemB})};
                    }
                    if (address.includes('/item?')) {
                        testState.itemFetches += 1;
                        if (testState.itemFetches === 1) {
                            return {ok: true, status: 200, json: async () => ({item: itemB})};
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
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=ROUTING)
        await page.add_script_tag(path=BACKGROUND)
        await page.wait_for_function(
            "testState.prepares.some(entry => entry.itemId === 'item-b')"
        )
        response = await page.evaluate(
            """async () => {
                let answer = null;
                const listener = testState.runtimeListeners[0];
                listener(
                    {type: 'portal-document-ready', url: testState.tabs.get(18).url},
                    {tab: testState.tabs.get(18), frameId: 0},
                    value => { answer = value; },
                );
                for (let attempt = 0; attempt < 100 && answer === null; attempt += 1) {
                    await new Promise(resolve => setTimeout(resolve, 5));
                }
                return {answer, prepares: testState.prepares};
            }"""
        )
        await browser.close()

    assert response == {
        "answer": {"accepted": False},
        "prepares": [{"tabId": 17, "itemId": "item-b"}],
    }


@pytest.mark.asyncio
async def test_stale_opening_cannot_override_the_next_item_binding() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const trfUrl = 'https://sistemas.trf1.jus.br/certidao/#/solicitacao';
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    createdTabs: 0,
                    itemFetches: 0,
                    navigatedTabs: [],
                    oldQueryStarted: false,
                    prepares: [],
                    queryCalls: 0,
                    releaseOldQuery: null,
                    stored: {},
                    tabs: new Map([[17, {id: 17, active: true, url: trfUrl}]]),
                };
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: (preparedItemId, preparedUrl, itemId, pageUrl) => (
                        preparedItemId !== itemId || preparedUrl !== pageUrl
                    ),
                    shouldPrepareStateTransition: () => false,
                    shouldPrepareReportedDocument: (kind, url) => kind === 'TRF' && url === trfUrl,
                };
                globalThis.TabReadiness = {
                    navigate: async (_tabs, tabId, url) => {
                        testState.navigatedTabs.push(tabId);
                        const tab = {id: tabId, active: true, url};
                        testState.tabs.set(tabId, tab);
                        return tab;
                    },
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {
                        session: {
                            async get() { return testState.stored; },
                            async set(value) { Object.assign(testState.stored, value); },
                            async remove(key) { delete testState.stored[key]; },
                        },
                    },
                    tabs: {
                        create: async () => {
                            testState.createdTabs += 1;
                            const tab = {id: 99, active: true, url: 'about:blank'};
                            testState.tabs.set(tab.id, tab);
                            return tab;
                        },
                        get: async tabId => testState.tabs.get(tabId),
                        query: async () => {
                            testState.queryCalls += 1;
                            if (testState.queryCalls === 1) {
                                testState.oldQueryStarted = true;
                                return new Promise(resolve => {
                                    testState.releaseOldQuery = () => resolve([]);
                                });
                            }
                            return [testState.tabs.get(17)];
                        },
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        update: async (tabId, options) => ({id: tabId, url: options.url}),
                        sendMessage: async (tabId, message) => {
                            testState.prepares.push({tabId, itemId: message.item.item_id});
                            return {state: 'waiting_user', message: 'ready'};
                        },
                    },
                };
                const items = [
                    {item_id: 'item-a', kind: 'TRF', seller: {cpf: '11111111111'}},
                    {item_id: 'item-b', kind: 'TRF', seller: {cpf: '52998224725'}},
                ];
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
                            return {ok: true, status: 200, json: async () => ({item: items[0]})};
                        }
                        if (testState.itemFetches === 2) {
                            while (!testState.oldQueryStarted) {
                                await new Promise(resolve => setTimeout(resolve));
                            }
                            return {ok: true, status: 200, json: async () => ({item: items[1]})};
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
        await page.wait_for_function(
            "testState.prepares.some(entry => entry.itemId === 'item-b')"
        )
        result = await page.evaluate(
            """async () => {
                testState.releaseOldQuery();
                await new Promise(resolve => setTimeout(resolve, 100));
                return {
                    createdTabs: testState.createdTabs,
                    navigatedTabs: testState.navigatedTabs,
                    prepares: testState.prepares,
                    storedBinding: testState.stored.certificateWorkContextV1?.binding || null,
                };
            }"""
        )
        await browser.close()

    assert result == {
        "createdTabs": 0,
        "navigatedTabs": [17],
        "prepares": [{"tabId": 17, "itemId": "item-b"}],
        "storedBinding": {"itemId": "item-b", "tabId": 17, "phase": "ready"},
    }


@pytest.mark.asyncio
async def test_stale_pending_tab_creation_is_closed_when_it_resolves() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const trfUrl = 'https://sistemas.trf1.jus.br/certidao/#/solicitacao';
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    createStarted: false,
                    itemFetches: 0,
                    prepares: [],
                    queryCalls: 0,
                    releaseCreate: null,
                    removedTabs: [],
                    stored: {},
                    tabs: new Map([[17, {id: 17, active: true, url: trfUrl}]]),
                };
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: () => true,
                    shouldPrepareStateTransition: () => false,
                    shouldPrepareReportedDocument: (kind, url) => kind === 'TRF' && url === trfUrl,
                };
                globalThis.TabReadiness = {
                    navigate: async (_tabs, tabId, url) => {
                        const tab = {id: tabId, active: true, url};
                        testState.tabs.set(tabId, tab);
                        return tab;
                    },
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {
                        session: {
                            async get() { return testState.stored; },
                            async set(value) { Object.assign(testState.stored, value); },
                            async remove(key) { delete testState.stored[key]; },
                        },
                    },
                    tabs: {
                        create: async () => {
                            testState.createStarted = true;
                            return new Promise(resolve => {
                                testState.releaseCreate = () => {
                                    const tab = {id: 99, active: true, url: 'about:blank'};
                                    testState.tabs.set(tab.id, tab);
                                    resolve(tab);
                                };
                            });
                        },
                        get: async tabId => {
                            const tab = testState.tabs.get(tabId);
                            if (!tab) throw new Error('tab-missing');
                            return tab;
                        },
                        query: async () => {
                            testState.queryCalls += 1;
                            return testState.queryCalls === 1 ? [] : [testState.tabs.get(17)];
                        },
                        remove: async tabId => {
                            testState.removedTabs.push(tabId);
                            testState.tabs.delete(tabId);
                        },
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        update: async (tabId, options) => ({id: tabId, url: options.url}),
                        sendMessage: async (tabId, message) => {
                            testState.prepares.push({tabId, itemId: message.item.item_id});
                            return {state: 'waiting_user', message: 'ready'};
                        },
                    },
                };
                const items = [
                    {item_id: 'item-a', kind: 'TRF', seller: {cpf: '11111111111'}},
                    {item_id: 'item-b', kind: 'TRF', seller: {cpf: '52998224725'}},
                ];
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
                            return {ok: true, status: 200, json: async () => ({item: items[0]})};
                        }
                        if (testState.itemFetches === 2) {
                            while (!testState.createStarted) {
                                await new Promise(resolve => setTimeout(resolve));
                            }
                            return {ok: true, status: 200, json: async () => ({item: items[1]})};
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
        await page.wait_for_function(
            "testState.prepares.some(entry => entry.itemId === 'item-b')"
        )
        result = await page.evaluate(
            """async () => {
                testState.releaseCreate();
                await new Promise(resolve => setTimeout(resolve, 100));
                return {
                    removedTabs: testState.removedTabs,
                    staleTabExists: testState.tabs.has(99),
                    prepares: testState.prepares,
                    storedBinding: testState.stored.certificateWorkContextV1?.binding || null,
                };
            }"""
        )
        await browser.close()

    assert result == {
        "removedTabs": [99],
        "staleTabExists": False,
        "prepares": [{"tabId": 17, "itemId": "item-b"}],
        "storedBinding": {"itemId": "item-b", "tabId": 17, "phase": "ready"},
    }


@pytest.mark.asyncio
async def test_invalid_restored_tab_is_released_before_finding_the_portal_tab() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                const trfUrl = 'https://sistemas.trf1.jus.br/certidao/#/solicitacao';
                globalThis.importScripts = () => {};
                const item = {
                    item_id: 'item-b', kind: 'TRF', seller: {cpf: '52998224725'},
                };
                globalThis.testState = {
                    itemFetches: 0,
                    navigatedTabs: [],
                    prepares: [],
                    stored: {
                        certificateWorkContextV1: {
                            item,
                            binding: {itemId: 'item-b', tabId: 17, phase: 'ready'},
                        },
                    },
                    tabs: new Map([
                        [17, {id: 17, active: true, url: 'https://example.test/unrelated'}],
                        [18, {id: 18, active: false, url: trfUrl}],
                    ]),
                };
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: () => true,
                    shouldPrepareStateTransition: () => false,
                    shouldPrepareReportedDocument: (kind, url) => kind === 'TRF' && url === trfUrl,
                };
                globalThis.TabReadiness = {
                    navigate: async (_tabs, tabId, url) => {
                        testState.navigatedTabs.push(tabId);
                        const tab = {id: tabId, active: true, url};
                        testState.tabs.set(tabId, tab);
                        return tab;
                    },
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    storage: {
                        session: {
                            async get() { return testState.stored; },
                            async set(value) { Object.assign(testState.stored, value); },
                            async remove(key) { delete testState.stored[key]; },
                        },
                    },
                    tabs: {
                        create: async () => ({id: 99, url: 'about:blank'}),
                        get: async tabId => testState.tabs.get(tabId),
                        query: async () => [...testState.tabs.values()],
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        update: async (tabId, options) => ({id: tabId, url: options.url}),
                        sendMessage: async (tabId, message) => {
                            testState.prepares.push({tabId, itemId: message.item.item_id});
                            return {state: 'waiting_user', message: 'ready'};
                        },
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
                            return {ok: true, status: 200, json: async () => ({item})};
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
        await page.wait_for_function("testState.prepares.length === 1")
        result = await page.evaluate(
            """({
                navigatedTabs: testState.navigatedTabs,
                prepares: testState.prepares,
                unrelatedUrl: testState.tabs.get(17).url,
            })"""
        )
        await browser.close()

    assert result == {
        "navigatedTabs": [18],
        "prepares": [{"tabId": 18, "itemId": "item-b"}],
        "unrelatedUrl": "https://example.test/unrelated",
    }


@pytest.mark.asyncio
async def test_background_does_not_let_a_skipped_portal_block_the_trf_item() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                globalThis.importScripts = () => {};
                globalThis.testState = {itemFetches: 0, prepares: []};
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: () => true,
                };
                globalThis.TabReadiness = {
                    navigate: async (_tabs, tabId, url) => ({id: tabId, url}),
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {addListener() {}},
                    },
                    scripting: {executeScript: async () => []},
                    tabs: {
                        create: async () => ({id: 17, url: 'about:blank'}),
                        get: async () => ({id: 17, url: 'about:blank'}),
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        update: async (_tabId, options) => ({id: 17, url: options.url}),
                        sendMessage: async (_tabId, message) => {
                            testState.prepares.push(message.item.kind);
                            if (message.item.kind === 'MUNICIPAL_CONTRIBUTOR') {
                                return new Promise(() => {});
                            }
                            return {state: 'waiting_user', message: 'ready'};
                        },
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
                            return {ok: true, status: 200, json: async () => ({item: {
                                item_id: 'old-item',
                                kind: 'MUNICIPAL_CONTRIBUTOR',
                                seller: {cpf: '52998224725'},
                            }})};
                        }
                        if (testState.itemFetches === 2) {
                            await new Promise(resolve => setTimeout(resolve, 30));
                            return {ok: true, status: 200, json: async () => ({item: {
                                item_id: 'trf-item',
                                kind: 'TRF',
                                seller: {cpf: '52998224725'},
                            }})};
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
        await page.wait_for_timeout(250)
        prepares = await page.evaluate("testState.prepares")
        await browser.close()

    assert prepares == ["MUNICIPAL_CONTRIBUTOR", "TRF"]


@pytest.mark.asyncio
async def test_background_forgets_active_work_when_the_local_app_disconnects() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.evaluate(
            """() => {
                globalThis.importScripts = () => {};
                globalThis.testState = {
                    itemFetches: 0,
                    runtimeListener: null,
                    storage: {},
                    removedKeys: [],
                };
                globalThis.PreparationRetry = {once: async operation => operation()};
                globalThis.PreparationState = {
                    shouldPrepareReusedTab: () => false,
                    shouldPrepare: () => true,
                    shouldPrepareStateTransition: () => false,
                };
                globalThis.TabReadiness = {
                    matchesRequestedUrl: (actual, requested) => actual === requested,
                    navigate: async (_tabs, tabId, url) => {
                        await new Promise(resolve => setTimeout(resolve, 80));
                        return {id: tabId, url};
                    },
                };
                globalThis.chrome = {
                    alarms: {create() {}, onAlarm: {addListener() {}}},
                    downloads: {
                        onCreated: {addListener() {}},
                        onChanged: {addListener() {}},
                    },
                    runtime: {
                        getURL: path => `chrome-extension://test/${path}`,
                        onMessage: {
                            addListener(listener) { testState.runtimeListener = listener; },
                        },
                    },
                    scripting: {executeScript: async () => []},
                    storage: {
                        session: {
                            async get(key) {
                                return {[key]: testState.storage[key]};
                            },
                            async set(values) { Object.assign(testState.storage, values); },
                            async remove(key) {
                                delete testState.storage[key];
                                testState.removedKeys.push(key);
                            },
                        },
                    },
                    tabs: {
                        create: async () => ({id: 17, url: 'about:blank'}),
                        get: async () => ({id: 17, url: 'about:blank'}),
                        query: async () => [],
                        onRemoved: {addListener() {}},
                        onUpdated: {addListener() {}, removeListener() {}},
                        update: async (_tabId, options) => ({id: 17, url: options.url}),
                        sendMessage: async () => ({state: 'waiting_user', message: 'ready'}),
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
                            return {ok: true, status: 200, json: async () => ({item: {
                                item_id: 'old-item',
                                kind: 'FEDERAL',
                                seller: {cpf: '52998224725'},
                            }})};
                        }
                        throw new Error('bridge-down');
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
        await page.wait_for_timeout(150)
        state = await page.evaluate(
            """() => new Promise(resolve => {
                testState.runtimeListener(
                    {type: 'status'},
                    {},
                    status => resolve({
                        status,
                        removedKeys: testState.removedKeys,
                    }),
                );
            })"""
        )
        await browser.close()

    assert state["status"]["activeKind"] is None
    assert "certificateWorkContextV1" in state["removedKeys"]
