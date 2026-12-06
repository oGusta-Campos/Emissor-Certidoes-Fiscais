(function initializeErrorCapture(global) {
  function withTimeout(operation, timeoutMs) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("operation-timeout")), timeoutMs);
      Promise.resolve(operation).then(
        (value) => {
          clearTimeout(timer);
          resolve(value);
        },
        (error) => {
          clearTimeout(timer);
          reject(error);
        },
      );
    });
  }

  async function start(activeItem, workTabId, dependencies) {
    if (
      !activeItem?.item_id
      || !Number.isInteger(workTabId)
      || !dependencies?.tabs
      || !dependencies?.debuggerApi
      || typeof dependencies.download !== "function"
      || typeof dependencies.scopeMatches !== "function"
    ) {
      return {accepted: false, reason: "invalid-context"};
    }

    let tab;
    try {
      tab = await dependencies.tabs.get(workTabId);
    } catch (_error) {
      return {accepted: false, reason: "tab-unavailable"};
    }
    if (
      !tab
      || tab.id !== workTabId
      || !dependencies.scopeMatches(activeItem, String(tab.url || ""))
    ) {
      return {accepted: false, reason: "tab-outside-portal"};
    }

    const target = {tabId: workTabId};
    let attached = false;
    let printed = null;
    try {
      await dependencies.debuggerApi.attach(target, "1.3");
      attached = true;
      printed = await withTimeout(
        dependencies.debuggerApi.sendCommand(
          target,
          "Page.printToPDF",
          {printBackground: true, preferCSSPageSize: true},
        ),
        30000,
      );
    } catch (_error) {
      return {accepted: false, reason: "print-failed"};
    } finally {
      if (attached) {
        try {
          await dependencies.debuggerApi.detach(target);
        } catch (_error) {
          // The capture is already complete; failure to detach must not lose it.
        }
      }
    }
    if (!printed?.data || typeof printed.data !== "string") {
      return {accepted: false, reason: "empty-pdf"};
    }
    if (
      typeof dependencies.beforeDownload === "function"
      && !(await dependencies.beforeDownload())
    ) {
      return {accepted: false, reason: "capture-cancelled"};
    }
    try {
      const filename = typeof dependencies.filename === "string"
        && dependencies.filename.endsWith(".pdf")
        ? dependencies.filename
        : `emissor-erro-${activeItem.item_id}.pdf`;
      const downloadId = await dependencies.download({
          url: `data:application/pdf;base64,${printed.data}`,
          filename,
          saveAs: false,
      });
      if (!Number.isInteger(downloadId)) {
        return {accepted: false, reason: "download-failed"};
      }
      return {accepted: true, downloadId};
    } catch (_error) {
      return {accepted: false, reason: "download-failed"};
    }
  }

  global.ErrorCapture = Object.freeze({start});
})(globalThis);
