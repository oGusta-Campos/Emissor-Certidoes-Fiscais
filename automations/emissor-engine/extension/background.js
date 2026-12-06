importScripts(
  "ccir_document_fill.js",
  "download_matching.js",
  "portal_routing.js",
  "diagnostic_message.js",
  "preparation_state.js",
  "preparation_retry.js",
  "tab_readiness.js",
  "state_download.js",
  "tjgo_download.js",
  "municipal_property_download.js",
  "error_capture.js",
);

const BRIDGE = "http://127.0.0.1:43871/v1";
const CONTENT_SCRIPTS = {
  FEDERAL: "content/federal.js",
  LABOR: "content/labor.js",
  STATE: "content/state_go.js",
  TJGO_FIRST: "content/tjgo.js",
  TJGO_SECOND: "content/tjgo.js",
  MUNICIPAL_PROPERTY: "content/morrinhos.js",
  MUNICIPAL_CONTRIBUTOR: "content/morrinhos.js",
  TRF: "content/trf.js",
  RURAL_ITR: "content/rural_itr.js",
  RURAL_CCIR: "content/ccir.js",
};
const MAIN_SCRIPTS = {
  MUNICIPAL_PROPERTY: "content/morrinhos_main.js",
  MUNICIPAL_CONTRIBUTOR: "content/morrinhos_main.js",
};
const WORK_CONTEXT_KEY = "certificateWorkContextV1";
const WORK_PHASES = new Set(["opening", "navigating", "ready"]);
const CAPTURE_PHASES = new Set([
  "requested",
  "printing",
  "download_pending",
  "downloading",
  "failed",
  "completed",
  "cancelled",
]);

let sessionToken = null;
let connected = false;
let activeItem = null;
let workTabId = null;
let downloadId = null;
let polling = false;
let preparedItemId = null;
let preparedPageUrl = null;
let loopRunning = false;
let clientKey = null;
let workBinding = null;
let initialContextReady = null;
let openingWork = null;
let openingGeneration = 0;
let captureState = null;
let captureWork = null;
let manualBlockState = null;
let downloadCompletionReported = false;
const preparingKeys = new Set();
const preparationChains = new Map();

async function bridgeFetch(path, options = {}) {
  const headers = {...(options.headers || {})};
  if (sessionToken) headers.Authorization = `Bearer ${sessionToken}`;
  const response = await fetch(`${BRIDGE}${path}`, {...options, headers});
  if (!response.ok) throw new Error(`bridge-${response.status}`);
  return response.status === 204 ? null : response.json();
}

async function connect() {
  if (!clientKey) {
    const configResponse = await fetch(chrome.runtime.getURL("connection.json"));
    if (!configResponse.ok) throw new Error("connection-config");
    clientKey = (await configResponse.json()).client_key;
  }
  const response = await fetch(`${BRIDGE}/session?client_key=${encodeURIComponent(clientKey)}`);
  if (!response.ok) throw new Error(`session-${response.status}`);
  sessionToken = (await response.json()).token;
  connected = true;
}

function sessionStorage() {
  return chrome.storage?.session || null;
}

function validStoredContext(context) {
  const item = context?.item;
  const binding = context?.binding;
  const capture = context?.captureState;
  const manualBlock = context?.manualBlockState;
  return Boolean(
    item
    && typeof item.item_id === "string"
    && PortalRouting.urlFor(item)
    && binding?.itemId === item.item_id
    && (binding.tabId === null || Number.isInteger(binding.tabId))
    && WORK_PHASES.has(binding.phase)
    && (
      !capture
      || (
        capture.itemId === item.item_id
        && typeof capture.requestId === "string"
        && capture.requestId
        && CAPTURE_PHASES.has(capture.phase)
        && (capture.downloadId === null || Number.isInteger(capture.downloadId))
      )
    )
    && (
      !manualBlock
      || (
        manualBlock.itemId === item.item_id
        && Number.isInteger(manualBlock.downloadId)
      )
    )
  );
}

async function persistWorkContext() {
  const storage = sessionStorage();
  if (!storage) return;
  if (!activeItem || !workBinding || workBinding.itemId !== activeItem.item_id) {
    await storage.remove(WORK_CONTEXT_KEY);
    return;
  }
  await storage.set({
    [WORK_CONTEXT_KEY]: {
      item: activeItem,
      binding: workBinding,
      captureState,
      manualBlockState,
    },
  });
}

async function restoreWorkContext() {
  const storage = sessionStorage();
  if (!storage) return false;
  try {
    const stored = (await storage.get(WORK_CONTEXT_KEY))?.[WORK_CONTEXT_KEY];
    if (!validStoredContext(stored)) {
      if (stored) await storage.remove(WORK_CONTEXT_KEY);
      return false;
    }

    let tabId = stored.binding.tabId;
    let phase = stored.binding.phase;
    if (tabId !== null) {
      try {
        const tab = await chrome.tabs.get(tabId);
        if (!tab || tab.id !== tabId) throw new Error("tab-missing");
      } catch (_error) {
        tabId = null;
        phase = "opening";
      }
    }

    activeItem = {
      ...stored.item,
      started_at: stored.item.started_at || new Date().toISOString(),
    };
    workTabId = tabId;
    workBinding = {itemId: activeItem.item_id, tabId, phase};
    if (stored.binding.automaticSubmissionUsed === true) workBinding.automaticSubmissionUsed = true;
    captureState = stored.captureState || null;
    manualBlockState = stored.manualBlockState || null;
    if (manualBlockState) downloadId = manualBlockState.downloadId;
    if (tabId !== stored.binding.tabId || phase !== stored.binding.phase) {
      await persistWorkContext();
    }
    return true;
  } catch (_error) {
    return false;
  }
}

async function setWorkBinding(itemId, tabId, phase) {
  if (activeItem?.item_id !== itemId) return false;
  workTabId = tabId;
  const automaticSubmissionUsed = workBinding?.itemId === itemId
    && workBinding.automaticSubmissionUsed === true;
  workBinding = {itemId, tabId, phase};
  if (automaticSubmissionUsed) workBinding.automaticSubmissionUsed = true;
  await persistWorkContext();
  return activeItem?.item_id === itemId
    && workBinding?.itemId === itemId
    && workBinding?.tabId === tabId
    && workBinding?.phase === phase;
}

async function clearPersistedWorkContext() {
  workBinding = null;
  const storage = sessionStorage();
  if (storage) await storage.remove(WORK_CONTEXT_KEY);
}

async function resetLocalWorkContext() {
  openingGeneration += 1;
  activeItem = null;
  downloadId = null;
  downloadCompletionReported = false;
  captureState = null;
  captureWork = null;
  manualBlockState = null;
  preparedItemId = null;
  preparedPageUrl = null;
  openingWork = null;
  preparingKeys.clear();
  preparationChains.clear();
  await clearPersistedWorkContext();
}

function portalScopeMatches(kind, pageUrl) {
  return PortalRouting.scopeMatches(kind, pageUrl);
}

async function findSingleExistingPortalTab(kind) {
  if (typeof chrome.tabs.query !== "function") return null;
  const tabs = await chrome.tabs.query({});
  const matches = tabs.filter((tab) => (
    Number.isInteger(tab?.id) && portalScopeMatches(kind, tab.url || "")
  ));
  return matches.length === 1 ? matches[0] : null;
}

async function liveReportedTab(tabId, reportedUrl) {
  if (!Number.isInteger(tabId) || !reportedUrl) return null;
  try {
    const tab = await chrome.tabs.get(tabId);
    if (!tab || String(tab.url || "") !== reportedUrl) return null;
    return tab;
  } catch (_error) {
    return null;
  }
}

function openingIsCurrent(itemId, generation) {
  return activeItem?.item_id === itemId && openingGeneration === generation;
}

function matchesRequestedNavigation(actualUrl, requestedUrl, item = null) {
  if (item?.kind === "RURAL_CCIR") {
    try {
      const actual = new URL(actualUrl);
      const requested = new URL(requestedUrl);
      const sessionlessPath = actual.pathname.replace(/;jsessionid=[^/;]*/i, "");
      return actual.protocol === "https:"
        && actual.hostname.toLowerCase() === "sncr.serpro.gov.br"
        && requested.origin === actual.origin
        && sessionlessPath === requested.pathname;
    } catch (_error) {
      return false;
    }
  }
  if (typeof TabReadiness.matchesRequestedUrl === "function") {
    return TabReadiness.matchesRequestedUrl(actualUrl, requestedUrl);
  }
  try {
    return new URL(actualUrl).href === new URL(requestedUrl).href;
  } catch (_error) {
    return String(actualUrl || "") === String(requestedUrl || "");
  }
}

async function discardStaleCreatedBlankTab(tab) {
  if (!Number.isInteger(tab?.id) || typeof chrome.tabs.remove !== "function") return;
  try {
    const liveTab = await chrome.tabs.get(tab.id);
    if (
      liveTab?.url !== "about:blank"
      || workTabId === tab.id
      || workBinding?.tabId === tab.id
    ) return;
    await chrome.tabs.remove(tab.id);
  } catch (_error) {
    // The tab was already closed or navigated, so it is no longer an orphan we own.
  }
}

async function recoverActiveContextForDocument(tabId, pageUrl) {
  try {
    await initialContextReady;
    if (!await liveReportedTab(tabId, pageUrl)) return null;
    if (!sessionToken) await connect();
    const response = await bridgeFetch("/item?wait=0");
    const item = response?.item;
    if (!item || !portalScopeMatches(item, pageUrl)) {
      return null;
    }
    if (!await liveReportedTab(tabId, pageUrl)) return null;

    if (activeItem && activeItem.item_id !== item.item_id) return null;
    if (workBinding) {
      if (
        workBinding.itemId !== item.item_id
        || workBinding.tabId !== tabId
        || workBinding.phase !== "ready"
      ) return null;
    } else if (workTabId !== null && workTabId !== tabId) {
      return null;
    }

    const adopting = !activeItem;
    if (adopting) {
      activeItem = {...item, started_at: new Date().toISOString()};
      downloadId = null;
      captureState = null;
      preparedItemId = null;
      preparedPageUrl = null;
    }
    if (!workBinding) {
      openingGeneration += 1;
      const bound = await setWorkBinding(item.item_id, tabId, "opening");
      if (bound) startOpeningWorkTab(activeItem);
      connected = true;
      return null;
    }
    if (
      activeItem?.item_id !== item.item_id
      || workBinding?.itemId !== item.item_id
      || workBinding?.tabId !== tabId
      || workBinding?.phase !== "ready"
    ) return null;
    connected = true;
    return activeItem;
  } catch (_error) {
    connected = false;
    sessionToken = null;
    return null;
  }
}

async function authorizeAutomaticSubmission(itemId, sender) {
  if (sender.frameId !== 0) return false;
  const tabId = sender.tab?.id;
  const pageUrl = sender.url;
  const item = await recoverActiveContextForDocument(tabId, pageUrl);
  if (item?.item_id !== itemId || !["FEDERAL", "STATE"].includes(item.kind)) return false;

  const url = new URL(pageUrl);
  const expected = new URL(PortalRouting.urlFor(item));
  if (
    url.pathname !== expected.pathname
    || url.hash !== expected.hash
    || url.search
    || url.port
    || captureState
    || downloadId !== null
    || workBinding.automaticSubmissionUsed
  ) return false;

  const binding = workBinding;
  binding.automaticSubmissionUsed = true;
  await persistWorkContext();
  await postEventFor(itemId, "filled", "Dados conferidos no Chrome. Aguardando o portal.");
  return Boolean(await liveReportedTab(tabId, pageUrl))
    && workBinding === binding
    && activeItem?.item_id === itemId
    && downloadId === null
    && !captureState;
}

async function postEvent(type, message = "", filename = null, requestId = null) {
  if (!activeItem) return;
  return postEventFor(activeItem.item_id, type, message, filename, requestId);
}

async function postEventFor(
  itemId,
  type,
  message = "",
  filename = null,
  requestId = null,
) {
  if (activeItem?.item_id !== itemId) return false;
  const payload = {item_id: itemId, type, message};
  if (filename !== null) payload.filename = filename;
  if (requestId !== null) payload.request_id = requestId;
  await bridgeFetch("/events", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload),
  });
  return true;
}

function waitForContentScript() {
  return new Promise((resolve) => setTimeout(resolve, 250));
}

async function prepareTab(tabId, item) {
  return PreparationRetry.once(async () => {
    const mainScript = MAIN_SCRIPTS[item.kind];
    if (mainScript) {
      await chrome.scripting.executeScript({
        target: {tabId},
        files: [mainScript],
        world: "MAIN",
      });
    }
    if (item.kind !== "STATE") {
      await chrome.scripting.executeScript({
        target: {tabId},
        files: ["content/common.js", CONTENT_SCRIPTS[item.kind]],
      });
    }
    return chrome.tabs.sendMessage(tabId, {type: "prepare-item", item});
  }, waitForContentScript);
}

async function reportPortalOpeningFailure(itemId, message) {
  if (
    captureState?.itemId === itemId
    && captureState.phase === "requested"
    && captureState.requestId
  ) {
    await failCapture(itemId, captureState.requestId, "tab-unavailable");
    return;
  }
  await postEventFor(itemId, "portal_error", message);
}

async function openWorkTab(item, generation) {
  const itemId = item.item_id;
  if (!openingIsCurrent(itemId, generation)) return;
  const url = PortalRouting.urlFor(item);
  if (!url) {
    await reportPortalOpeningFailure(itemId, "Portal não configurado na extensão.");
    return;
  }
  let tab = null;
  let createdByThisOpening = false;
  try {
    if (workTabId !== null) tab = await chrome.tabs.get(workTabId);
  } catch (_error) {
    workTabId = null;
  }
  if (!openingIsCurrent(itemId, generation)) return;

  if (!tab) tab = await findSingleExistingPortalTab(item);
  if (!openingIsCurrent(itemId, generation)) return;
  if (!tab) {
    tab = await chrome.tabs.create({url: "about:blank", active: true});
    createdByThisOpening = true;
  }
  if (!openingIsCurrent(itemId, generation)) {
    if (createdByThisOpening) await discardStaleCreatedBlankTab(tab);
    return;
  }
  const reusingWorkTab = tab.url !== "about:blank";
  const currentUrl = tab.url || "";
  if (!await setWorkBinding(itemId, tab.id, "navigating")) return;
  if (!openingIsCurrent(itemId, generation)) return;

  if (PreparationState.shouldPrepareReusedTab(reusingWorkTab, item.kind, currentUrl)) {
    if (!openingIsCurrent(itemId, generation)) return;
    await chrome.tabs.update(tab.id, {url, active: true});
    if (!openingIsCurrent(itemId, generation) || workTabId !== tab.id) return;
    if (!await setWorkBinding(itemId, tab.id, "ready")) return;
    if (!openingIsCurrent(itemId, generation) || workTabId !== tab.id) return;
    await queueActivePagePreparation(tab.id, url, itemId);
    return;
  }

  try {
    if (!openingIsCurrent(itemId, generation)) return;
    const readyTab = await TabReadiness.navigate(
      chrome.tabs,
      tab.id,
      url,
      30000,
      (actualUrl, requestedUrl) => matchesRequestedNavigation(actualUrl, requestedUrl, item),
    );
    if (!openingIsCurrent(itemId, generation)) return;
    if (!matchesRequestedNavigation(readyTab?.url || "", url, item)) {
      throw new Error("unexpected-navigation-url");
    }
    if (workTabId !== readyTab.id) return;
    if (!await setWorkBinding(itemId, readyTab.id, "ready")) return;
    if (!openingIsCurrent(itemId, generation) || workTabId !== readyTab.id) return;
    await queueActivePagePreparation(readyTab.id, readyTab.url || url, itemId);
  } catch (error) {
    if (!openingIsCurrent(itemId, generation)) return;
    const message = error?.message === "tab-load-timeout"
      ? "O portal não terminou de carregar no Chrome."
      : "Não foi possível abrir o portal no Chrome.";
    await reportPortalOpeningFailure(itemId, message);
  }
}

function startOpeningWorkTab(item) {
  const itemId = item.item_id;
  const generation = openingGeneration;
  if (
    openingWork?.itemId === itemId
    && openingWork?.generation === generation
  ) return openingWork.promise;
  const promise = openWorkTab(item, generation).catch(async (error) => {
    if (!openingIsCurrent(itemId, generation)) return;
    try {
      const detail = String(error?.message || "erro desconhecido").slice(0, 180);
      await reportPortalOpeningFailure(
        itemId,
        `Não foi possível abrir o portal no Chrome: ${detail}`,
      );
    } catch (_ignored) {
      connected = false;
    }
  });
  openingWork = {itemId, generation, promise};
  void promise.finally(() => {
    if (openingWork?.promise === promise) openingWork = null;
  });
  return promise;
}

async function resumeReadyWork(item) {
  if (
    workBinding?.itemId !== item.item_id
    || workBinding.phase !== "ready"
    || workBinding.tabId === null
  ) {
    startOpeningWorkTab(item);
    return;
  }
  let tab = null;
  try {
    tab = await chrome.tabs.get(workBinding.tabId);
  } catch (_error) {
    // The normal opening path below creates a replacement tab.
  }
  if (!tab || !portalScopeMatches(item, tab.url || "")) {
    const bound = await setWorkBinding(item.item_id, null, "opening");
    if (bound) startOpeningWorkTab(item);
    return;
  }
  if (activeItem?.item_id !== item.item_id || workBinding?.tabId !== tab.id) return;
  await queueActivePagePreparation(tab.id, tab.url, item.item_id);
}

async function poll() {
  if (polling) return;
  polling = true;
  try {
    await initialContextReady;
    if (!sessionToken) await connect();
    const known = encodeURIComponent(activeItem?.item_id || "");
    const knownCapture = encodeURIComponent(captureState?.requestId || "");
    const response = await bridgeFetch(
      `/item?wait=2&known=${known}&known_capture=${knownCapture}`,
    );
    const item = response.item;
    if (!item) {
      await resetLocalWorkContext();
      return;
    }
    if (!activeItem || item.item_id !== activeItem.item_id) {
      activeItem = {...item, started_at: new Date().toISOString()};
      openingGeneration += 1;
      const generation = openingGeneration;
      downloadId = null;
      downloadCompletionReported = false;
      captureState = null;
      captureWork = null;
      manualBlockState = null;
      preparedItemId = null;
      preparedPageUrl = null;
      preparingKeys.clear();
      preparationChains.clear();
      openingWork = null;

      let reloadedCurrentPage = false;
      if (item.reload_current === true && Number.isInteger(workTabId)) {
        try {
          const currentTab = await chrome.tabs.get(workTabId);
          if (
            portalScopeMatches(activeItem.kind, currentTab?.url || "")
            && typeof chrome.tabs.reload === "function"
          ) {
            const bound = await setWorkBinding(
              activeItem.item_id,
              currentTab.id,
              "ready",
            );
            if (bound && openingIsCurrent(item.item_id, generation)) {
              await chrome.tabs.reload(currentTab.id);
              reloadedCurrentPage = true;
            }
          }
        } catch (_error) {
          // If the current page can no longer be reloaded, reopen this portal below.
        }
      }

      if (!reloadedCurrentPage) {
        const bound = await setWorkBinding(
          activeItem.item_id,
          Number.isInteger(workTabId) ? workTabId : null,
          "opening",
        );
        // Keep the bridge heartbeat running while slower portals finish loading.
        if (bound && openingIsCurrent(item.item_id, generation)) {
          startOpeningWorkTab(activeItem);
        }
      }
    } else if (
      workBinding?.itemId !== item.item_id
      || workBinding.phase !== "ready"
      || workBinding.tabId === null
    ) {
      startOpeningWorkTab(activeItem);
    } else {
      void resumeReadyWork(activeItem);
    }
    if (manualBlockState?.itemId === item.item_id) {
      await deliverPendingManualBlock();
      connected = true;
      return;
    }
    const captureRequestId = typeof response.capture_request_id === "string"
      ? response.capture_request_id
      : null;
    if (
      captureRequestId
      && captureRequestId !== captureState?.requestId
      && activeItem?.item_id === item.item_id
    ) {
      captureState = {
        itemId: item.item_id,
        requestId: captureRequestId,
        phase: "requested",
        downloadId: null,
        requestedAt: new Date().toISOString(),
      };
      await persistWorkContext();
    }
    if (
      captureState?.itemId === item.item_id
      && !["completed", "cancelled"].includes(captureState.phase)
      && !(captureState.phase === "failed" && captureState.failurePosted)
    ) void ensureCaptureWork(activeItem);
    connected = true;
  } catch (_error) {
    connected = false;
    sessionToken = null;
    const recoverableCapture = captureState
      && !["completed", "cancelled"].includes(captureState.phase);
    if (!recoverableCapture && !manualBlockState) {
      try {
        await resetLocalWorkContext();
      } catch (_ignored) {
        // In-memory work is already cleared even if session storage is unavailable.
      }
    }
    console.warn("Ponte local indisponível:", _error.message);
  } finally {
    polling = false;
  }
}

async function reportCompletedDownload(id, filename) {
  if (id !== downloadId || downloadCompletionReported || !filename) return;
  downloadCompletionReported = true;
  try {
    await postEvent("download_complete", "Download concluído.", filename);
  } catch (_error) {
    downloadCompletionReported = false;
    connected = false;
  }
}

async function discardTemporaryDownload(id) {
  try {
    if (typeof chrome.downloads.removeFile === "function") {
      await chrome.downloads.removeFile(id);
    }
  } catch (_error) {
    // The temporary response may already have been removed outside Chrome.
  }
  try {
    if (typeof chrome.downloads.erase === "function") {
      await chrome.downloads.erase({id});
    }
  } catch (_error) {
    // Keeping a history entry must not advance the certificate.
  }
}

async function handleTjgoManualBlock(download) {
  if (!TjgoDownload.isHtmlResponse(download, activeItem)) return false;
  let analysis;
  try {
    analysis = await bridgeFetch("/tjgo-response", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        item_id: activeItem.item_id,
        filename: download.filename,
      }),
    });
  } catch (_error) {
    // The application still validates the downloaded response as a fallback.
    return false;
  }
  if (analysis?.kind !== "manual_block") {
    try {
      await chrome.tabs.sendMessage(workTabId, {
        type: "show-tjgo-response",
        item_id: activeItem.item_id,
        title: "Falha temporária do TJGO",
        message: analysis?.message || "O TJGO informou uma falha durante a emissão.",
      });
    } catch (_error) {
      // The error remains visible in the application if the page was closed.
    }
    await postEvent(
      "portal_error",
      analysis?.message || "O TJGO informou uma falha durante a emissão.",
    );
    await discardTemporaryDownload(download.id);
    downloadId = null;
    downloadCompletionReported = false;
    return true;
  }
  manualBlockState = {
    itemId: activeItem.item_id,
    downloadId: download.id,
    message: analysis.message,
  };
  await persistWorkContext();
  try {
    await deliverPendingManualBlock();
  } catch (_error) {
    connected = false;
    sessionToken = null;
  }
  return true;
}

async function deliverPendingManualBlock() {
  const state = manualBlockState;
  if (!state || activeItem?.item_id !== state.itemId) return false;
  if (!Number.isInteger(workTabId)) return false;
  let displayed = null;
  try {
    displayed = await chrome.tabs.sendMessage(workTabId, {
      type: "show-tjgo-manual-block",
      item_id: state.itemId,
    });
  } catch (_error) {
    return false;
  }
  if (!displayed?.accepted) return false;
  await postEventFor(
    state.itemId,
    "manual_blocked",
    state.message
      || "O TJGO não emitiu esta certidão. Salve a página de erro em PDF ou avance manualmente.",
  );
  if (activeItem?.item_id !== state.itemId || manualBlockState !== state) return false;
  await discardTemporaryDownload(state.downloadId);
  downloadId = null;
  downloadCompletionReported = false;
  manualBlockState = null;
  await persistWorkContext();
  return true;
}

function captureIsCurrent(itemId, requestId) {
  return activeItem?.item_id === itemId
    && captureState?.itemId === itemId
    && captureState?.requestId === requestId;
}

function captureFailureMessage(reason) {
  const messages = {
    "tab-unavailable": "A aba da certidão não está mais disponível.",
    "tab-outside-portal": "A aba ativa não pertence ao portal desta certidão.",
    "empty-pdf": "O Chrome não conseguiu gerar o conteúdo do PDF.",
    "download-failed": "O Chrome não conseguiu iniciar o download da captura.",
    "capture-cancelled": "A captura foi cancelada porque o download normal da certidão já começou.",
    "print-failed": "Não foi possível imprimir a página. Feche o DevTools do Chrome e tente novamente.",
  };
  return messages[reason] || "Não foi possível salvar a página atual em PDF.";
}

async function failCapture(itemId, requestId, reason) {
  if (!captureIsCurrent(itemId, requestId)) return;
  captureState = {
    ...captureState,
    phase: "failed",
    failureMessage: captureFailureMessage(reason),
    failurePosted: false,
  };
  await persistWorkContext();
  await deliverCaptureFailure();
}

async function deliverCaptureFailure() {
  const state = captureState;
  if (!state || state.phase !== "failed" || state.failurePosted) return;
  try {
    await postEventFor(
      state.itemId,
      "capture_failed",
      state.failureMessage,
      null,
      state.requestId,
    );
    if (!captureIsCurrent(state.itemId, state.requestId)) return;
    captureState = {...captureState, failurePosted: true};
    await persistWorkContext();
  } catch (_error) {
    connected = false;
    sessionToken = null;
  }
}

function matchingPendingCapture(downloads, state) {
  const marker = `emissor-erro-${state.itemId}-${state.requestId}`
    .toLocaleLowerCase("en-US");
  const pendingAt = Date.parse(state.pendingAt || state.requestedAt || "") || 0;
  return downloads
    .filter((download) => {
      const filename = String(download.filename || "").toLocaleLowerCase("en-US");
      const startedAt = Date.parse(download.startTime || "") || 0;
      return filename.includes(marker) && startedAt >= pendingAt - 5000;
    })
    .sort((left, right) => Date.parse(right.startTime || "") - Date.parse(left.startTime || ""))[0]
    || null;
}

async function reconcileCaptureDownload(itemId, requestId) {
  if (!captureIsCurrent(itemId, requestId)) return "stale";
  const state = captureState;
  let match = null;
  try {
    if (Number.isInteger(state.downloadId)) {
      const matches = await chrome.downloads.search({id: state.downloadId});
      match = matches.length === 1 ? matches[0] : null;
    } else if (state.phase === "download_pending") {
      const matches = await chrome.downloads.search({
        query: [`emissor-erro-${state.itemId}-${state.requestId}`],
      });
      match = matchingPendingCapture(matches, state);
    }
  } catch (_error) {
    return "waiting";
  }
  if (!captureIsCurrent(itemId, requestId)) return "stale";
  if (!match) {
    const pendingAt = Date.parse(state.pendingAt || "") || Date.now();
    if (state.phase === "download_pending" && Date.now() - pendingAt > 5000) {
      captureState = {
        ...captureState,
        phase: "requested",
        downloadId: null,
        pendingAt: null,
      };
      await persistWorkContext();
      return "retry";
    }
    return "waiting";
  }
  if (captureState.downloadId !== match.id || captureState.phase !== "downloading") {
    captureState = {...captureState, phase: "downloading", downloadId: match.id};
    await persistWorkContext();
  }
  if (match.state === "interrupted") {
    await failCapture(itemId, requestId, "download-failed");
    return "failed";
  }
  if (!captureState.startedPosted) {
    try {
      await postEventFor(
        itemId,
        "capture_started",
        "Captura da página iniciada pelo Chrome.",
        null,
        requestId,
      );
      if (captureIsCurrent(itemId, requestId)) {
        captureState = {...captureState, startedPosted: true};
        await persistWorkContext();
      }
    } catch (_error) {
      connected = false;
      sessionToken = null;
      return;
    }
  }
  if (match.state === "complete" && match.filename) {
    try {
      await postEventFor(
        itemId,
        "capture_complete",
        "Captura da página concluída.",
        match.filename,
        requestId,
      );
      if (captureIsCurrent(itemId, requestId)) {
        captureState = {...captureState, phase: "completed"};
        await persistWorkContext();
      }
    } catch (_error) {
      connected = false;
      sessionToken = null;
    }
  }
  return "found";
}

async function runCaptureWork(item, requestId) {
  if (!captureIsCurrent(item.item_id, requestId)) return;
  if (captureState.phase === "failed") {
    await deliverCaptureFailure();
    return;
  }
  if (["download_pending", "downloading"].includes(captureState.phase)) {
    const recovery = await reconcileCaptureDownload(item.item_id, requestId);
    if (recovery !== "retry") return;
  }
  if (captureState.phase !== "requested" && captureState.phase !== "printing") return;
  captureState = {...captureState, phase: "printing"};
  await persistWorkContext();
  const result = await ErrorCapture.start(item, workTabId, {
    tabs: chrome.tabs,
    debuggerApi: chrome.debugger,
    download: (options) => chrome.downloads.download(options),
    filename: `emissor-erro-${item.item_id}-${requestId}.pdf`,
    scopeMatches: (candidate, pageUrl) => portalScopeMatches(candidate, pageUrl),
    beforeDownload: async () => {
      if (!captureIsCurrent(item.item_id, requestId) || downloadId !== null) return false;
      captureState = {
        ...captureState,
        phase: "download_pending",
        pendingAt: new Date().toISOString(),
      };
      await persistWorkContext();
      return captureIsCurrent(item.item_id, requestId) && downloadId === null;
    },
  });
  if (!captureIsCurrent(item.item_id, requestId)) return;
  if (!result.accepted) {
    if (result.reason === "capture-cancelled" && downloadId !== null) {
      await failCapture(item.item_id, requestId, "capture-cancelled");
      return;
    }
    await failCapture(item.item_id, requestId, result.reason);
    return;
  }
  captureState = {
    ...captureState,
    phase: "downloading",
    downloadId: result.downloadId,
  };
  await persistWorkContext();
  await reconcileCaptureDownload(item.item_id, requestId);
}

function ensureCaptureWork(item) {
  const requestId = captureState?.requestId;
  if (
    !requestId
    || captureWork?.requestId === requestId
    || workBinding?.itemId !== item.item_id
    || workBinding.phase !== "ready"
    || !Number.isInteger(workBinding.tabId)
  ) return;
  const promise = runCaptureWork(item, requestId).catch(() => {
    if (captureIsCurrent(item.item_id, requestId)) {
      void failCapture(item.item_id, requestId, "print-failed");
    }
  });
  captureWork = {requestId, promise};
  void promise.finally(() => {
    if (captureWork?.promise === promise) captureWork = null;
  });
}

async function prepareActivePage(tabId, pageUrl) {
  if (!activeItem || tabId !== workTabId) return;
  const item = activeItem;
  const itemId = item.item_id;
  const preparationKey = `${itemId}\n${pageUrl}`;
  if (
    preparingKeys.has(preparationKey)
    || !PreparationState.shouldPrepare(
      preparedItemId,
      preparedPageUrl,
      itemId,
      pageUrl,
    )
  ) return;
  preparingKeys.add(preparationKey);
  try {
    await postEventFor(itemId, "tab_opened", "Portal aberto no Chrome.");
    if (activeItem?.item_id !== itemId || workTabId !== tabId) return;
    const result = await prepareTab(tabId, item);
    if (activeItem?.item_id !== itemId || workTabId !== tabId) return;
    if (result?.state === "navigating") return;
    if (result?.state === "handled") {
      preparedItemId = itemId;
      preparedPageUrl = pageUrl;
      return;
    }
    if (!result || !["waiting_user", "portal_error"].includes(result.state)) {
      await postEventFor(itemId, "portal_error", "Resposta inválida ao preparar o portal.");
      return;
    }
    await postEventFor(itemId, "filled", "Dados preenchidos no Chrome.");
    await postEventFor(itemId, result.state, result.message || "");
    if (activeItem?.item_id !== itemId) return;
    preparedItemId = itemId;
    preparedPageUrl = pageUrl;
  } catch (error) {
    if (activeItem?.item_id !== itemId) return;
    try {
      const detail = String(error?.message || "erro desconhecido").slice(0, 180);
      await postEventFor(
        itemId,
        "portal_error",
        `Não foi possível preparar a página no Chrome: ${detail}`,
      );
    } catch (_ignored) {
      connected = false;
    }
  } finally {
    preparingKeys.delete(preparationKey);
  }
}

function queueActivePagePreparation(tabId, pageUrl, itemId) {
  const previous = preparationChains.get(itemId) || Promise.resolve();
  const next = previous
    .catch(() => {})
    .then(async () => {
      if (activeItem?.item_id !== itemId || workTabId !== tabId) return;
      await prepareActivePage(tabId, pageUrl);
    });
  preparationChains.set(itemId, next);
  void next.finally(() => {
    if (preparationChains.get(itemId) === next) preparationChains.delete(itemId);
  });
  return next;
}

initialContextReady = restoreWorkContext();

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  const updateReady = typeof PreparationState.shouldHandleUpdate === "function"
    ? PreparationState.shouldHandleUpdate(changeInfo)
    : changeInfo?.status === "complete";
  if (
    !updateReady
    || !activeItem
    || tabId !== workTabId
  ) return;
  const pageUrl = tab?.url || changeInfo?.url || "";
  if (!PreparationState.shouldPrepareStateTransition(activeItem.kind, pageUrl)) return;
  void queueActivePagePreparation(tabId, pageUrl, activeItem.item_id);
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (tabId !== workTabId) return;
  workTabId = null;
  if (activeItem) {
    void setWorkBinding(activeItem.item_id, null, "opening").catch(() => {});
  } else {
    workBinding = null;
  }
});

chrome.downloads.onCreated.addListener(async (download) => {
  if (downloadId !== null || !DownloadMatching.matchesActivePortal(download, activeItem)) return;
  downloadId = download.id;
  downloadCompletionReported = false;
  try {
    await postEvent("download_started", "Download iniciado pelo Chrome.");
  } catch (_error) {
    connected = false;
  }
});

chrome.downloads.onChanged.addListener(async (change) => {
  if (
    captureState?.phase === "downloading"
    && change.id === captureState.downloadId
    && (
      change.state?.current === "complete"
      || change.state?.current === "interrupted"
      || Boolean(change.error)
    )
  ) {
    await reconcileCaptureDownload(captureState.itemId, captureState.requestId);
    return;
  }
  if (change.id !== downloadId || change.state?.current !== "complete") return;
  const matches = await chrome.downloads.search({id: change.id});
  if (matches.length !== 1) return;
  const download = matches[0];
  if (await handleTjgoManualBlock(download)) return;
  await reportCompletedDownload(change.id, download.filename);
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type === "status") {
    sendResponse({connected, activeKind: activeItem?.kind || null});
    return false;
  }
  if (message?.type === "authorize-automatic-submission") {
    authorizeAutomaticSubmission(message.item_id, _sender)
      .then((accepted) => sendResponse({accepted}))
      .catch(() => sendResponse({accepted: false}));
    return true;
  }
  if (message?.type === "ccir-fill-declarant-document") {
    const tabId = _sender.tab?.id;
    const rural = activeItem?.rural_property;
    const holderType = rural?.declarant_type;
    const documentNumber = String(rural?.document || "").replace(/\D/g, "");
    const validSender = Number.isInteger(tabId)
      && tabId === workTabId
      && (_sender.frameId === undefined || _sender.frameId === 0)
      && activeItem?.kind === "RURAL_CCIR"
      && activeItem?.item_id === message.item_id
      && workBinding?.itemId === message.item_id
      && workBinding?.tabId === tabId
      && workBinding?.phase === "ready"
      && PortalRouting.scopeMatches(activeItem, _sender.url || _sender.tab?.url || "");
    const expectedLength = holderType === "PJ" ? 14 : 11;
    if (
      !validSender
      || !["PF", "PJ"].includes(holderType)
      || documentNumber.length !== expectedLength
    ) {
      sendResponse({
        accepted: false,
        reason: !validSender ? "invalid-context" : "invalid-document",
        message: "Não foi possível validar o titular ou a página do CCIR para preencher o documento.",
      });
      return false;
    }

    chrome.scripting.executeScript({
      target: {tabId},
      world: "MAIN",
      func: fillCcirDeclarantDocumentInPage,
      args: [holderType, documentNumber],
    }).then((results) => {
      const result = results?.[0]?.result;
      sendResponse(result?.accepted
        ? {accepted: true, reason: result.reason || "filled"}
        : {
          reason: result?.reason || "page-fill-rejected",
          accepted: false,
          message: "O campo CPF/CNPJ do titular não aceitou o preenchimento no portal CCIR.",
        });
    }).catch(() => {
      sendResponse({
        accepted: false,
        reason: "page-script-failed",
        message: "Não foi possível preencher o CPF/CNPJ no portal CCIR.",
      });
    });
    return true;
  }
  if (message?.type === "portal-document-ready") {
    const tabId = _sender.tab?.id;
    const pageUrl = String(message.url || "");
    if (
      !Number.isInteger(tabId)
      || (_sender.frameId !== undefined && _sender.frameId !== 0)
      || !pageUrl
    ) {
      sendResponse({accepted: false});
      return false;
    }
    recoverActiveContextForDocument(tabId, pageUrl)
      .then(async (item) => {
        if (!item) return false;
        const itemId = item.item_id;
        await queueActivePagePreparation(tabId, pageUrl, itemId);
        return activeItem?.item_id === itemId;
      })
      .then((accepted) => sendResponse({accepted}))
      .catch(() => sendResponse({accepted: false}));
    return true;
  }
  if (message?.type === "state-download") {
    if (downloadId !== null) {
      sendResponse({accepted: false});
      return false;
    }
    StateDownload.start(
      message,
      _sender.tab?.id,
      activeItem,
      workTabId,
      (options) => chrome.downloads.download(options),
    ).then(async (result) => {
      if (!result.accepted) {
        if (result.reason === "download-failed") {
          await postEvent(
            "portal_error",
            "Não foi possível baixar o PDF da certidão estadual.",
          );
        }
        sendResponse({accepted: false});
        return;
      }
      if (downloadId === null) {
        downloadId = result.downloadId;
        await postEvent("download_started", "Download iniciado pelo Chrome.");
      }
      sendResponse({accepted: true});
    }).catch(() => {
      connected = false;
      sendResponse({accepted: false});
    });
    return true;
  }
  if (message?.type === "tjgo-download") {
    if (downloadId !== null) {
      sendResponse({accepted: false});
      return false;
    }
    TjgoDownload.start(
      message,
      _sender.tab?.id,
      activeItem,
      workTabId,
      (options) => chrome.downloads.download(options),
    ).then(async (result) => {
      if (!result.accepted) {
        if (result.reason === "download-failed") {
          await postEvent(
            "portal_error",
            "Não foi possível baixar o PDF da certidão do TJGO.",
          );
        }
        sendResponse({accepted: false});
        return;
      }
      if (downloadId === null) {
        downloadId = result.downloadId;
        await postEvent("download_started", "Download iniciado pelo Chrome.");
      }
      sendResponse({accepted: true});
    }).catch(() => {
      connected = false;
      sendResponse({accepted: false});
    });
    return true;
  }
  if (message?.type === "municipal-property-download") {
    if (downloadId !== null) {
      sendResponse({accepted: false});
      return false;
    }
    MunicipalPropertyDownload.start(
      message,
      _sender.tab?.id,
      activeItem,
      workTabId,
      (options) => chrome.downloads.download(options),
    ).then(async (result) => {
      if (!result.accepted) {
        if (result.reason === "download-failed") {
          await postEvent(
            "portal_error",
            "Não foi possível baixar o PDF da certidão de débito do imóvel.",
          );
        }
        sendResponse({accepted: false});
        return;
      }
      if (downloadId === null) {
        downloadId = result.downloadId;
        await postEvent("download_started", "Download iniciado pelo Chrome.");
      }
      sendResponse({accepted: true});
    }).catch(() => {
      connected = false;
      sendResponse({accepted: false});
    });
    return true;
  }
  if (message?.type === "content-diagnostic" && message.item_id === activeItem?.item_id) {
    const safeMessage = DiagnosticMessage.sanitize(message.diagnostic, activeItem.kind);
    if (!safeMessage) {
      sendResponse({accepted: false});
      return false;
    }
    postEvent("diagnostic", safeMessage)
      .then(() => sendResponse({accepted: true}))
      .catch(() => sendResponse({accepted: false}));
    return true;
  }
  if (message?.type === "content-status" && message.item_id === activeItem?.item_id) {
    postEvent(message.state, message.message || "")
      .then(() => sendResponse({accepted: true}))
      .catch(() => sendResponse({accepted: false}));
    return true;
  }
  return false;
});

async function pollLoop() {
  if (loopRunning) return;
  loopRunning = true;
  try {
    while (true) {
      await poll();
      if (!connected) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
      }
    }
  } finally {
    loopRunning = false;
  }
}

chrome.alarms.create("bridge-reconnect", {periodInMinutes: 0.5});
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "bridge-reconnect") pollLoop();
});
pollLoop();
