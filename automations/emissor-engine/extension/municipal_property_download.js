(() => {
  const allowedHostname = "morrinhos.prodataweb.inf.br";
  const allowedPathname = "/sig/jasperservlet";
  const municipalKinds = new Set([
    "MUNICIPAL_PROPERTY",
    "MUNICIPAL_CONTRIBUTOR",
  ]);

  function hasAllowedReportQuery(url) {
    if (url.search === "") return true;
    const entries = [...url.searchParams.entries()];
    return entries.length === 1
      && entries[0][0] === "timestamp"
      && /^\$?\d+$/.test(entries[0][1]);
  }

  function optionsFor(message, senderTabId, activeItem, workTabId) {
    const request = message?.request;
    if (
      message?.type !== "municipal-property-download"
      || !activeItem
      || !municipalKinds.has(activeItem.kind)
      || message.item_id !== activeItem.item_id
      || senderTabId !== workTabId
      || request?.method !== "POST"
      || typeof request.body !== "string"
    ) {
      return null;
    }

    let url;
    try {
      url = new URL(request.url);
    } catch (_error) {
      return null;
    }
    if (
      url.protocol !== "https:"
      || url.hostname.toLowerCase() !== allowedHostname
      || url.pathname !== allowedPathname
      || url.port !== ""
      || url.username !== ""
      || url.password !== ""
      || !hasAllowedReportQuery(url)
      || url.hash !== ""
    ) {
      return null;
    }

    return {
      url: request.url,
      method: "POST",
      body: request.body,
      headers: [
        {name: "Content-Type", value: "application/x-www-form-urlencoded"},
      ],
      saveAs: false,
    };
  }

  async function start(message, senderTabId, activeItem, workTabId, download) {
    const options = optionsFor(message, senderTabId, activeItem, workTabId);
    if (!options) return {accepted: false, reason: "unauthorized"};
    try {
      const downloadId = await download(options);
      return {accepted: true, downloadId};
    } catch (_error) {
      return {accepted: false, reason: "download-failed"};
    }
  }

  globalThis.MunicipalPropertyDownload = {optionsFor, start};
})();
