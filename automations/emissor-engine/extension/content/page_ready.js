(() => {
  if (globalThis.__certificatePageReadyReported) return;
  globalThis.__certificatePageReadyReported = true;
  try {
    const sending = chrome.runtime.sendMessage({
      type: "portal-document-ready",
      url: location.href,
    });
    if (sending?.catch) void sending.catch(() => {});
  } catch (_error) {
    // The normal tab-navigation path remains available as a fallback.
  }
})();
