(() => {
  function normalizeUrl(value) {
    try {
      return new URL(value).href;
    } catch (_error) {
      return String(value || "");
    }
  }

  function matchesRequestedUrl(actualUrl, requestedUrl) {
    return normalizeUrl(actualUrl) === normalizeUrl(requestedUrl);
  }

  function navigate(tabsApi, tabId, url, timeoutMs = 30000, matchesUrl = matchesRequestedUrl) {
    return new Promise((resolve, reject) => {
      let settled = false;
      const cleanup = () => {
        clearTimeout(timer);
        tabsApi.onUpdated.removeListener(listener);
      };
      const finish = (callback, value) => {
        if (settled) return;
        settled = true;
        cleanup();
        callback(value);
      };
      const listener = (updatedTabId, changeInfo, tab) => {
        if (updatedTabId !== tabId || changeInfo.status !== "complete") return;
        const completedUrl = tab?.url || changeInfo.url || "";
        if (!matchesUrl(completedUrl, url)) return;
        finish(resolve, tab);
      };
      const timer = setTimeout(() => {
        finish(reject, new Error("tab-load-timeout"));
      }, timeoutMs);

      tabsApi.onUpdated.addListener(listener);
      Promise.resolve(tabsApi.update(tabId, {url, active: true}))
        .catch((error) => finish(reject, error));
    });
  }

  globalThis.TabReadiness = {matchesRequestedUrl, navigate};
})();
