(() => {
  const allowedHostnames = new Set([
    "www.sefaz.go.gov.br",
    "sefaz.go.gov.br",
  ]);
  const allowedPathname = "/Certidao/Emissao/certidao.asp";

  function optionsFor(message, senderTabId, activeItem, workTabId) {
    const request = message?.request;
    if (
      message?.type !== "state-download"
      || !activeItem
      || activeItem.kind !== "STATE"
      || message.item_id !== activeItem.item_id
      || senderTabId !== workTabId
      || request?.method !== "POST"
      || typeof request.body !== "string"
      || request.body.length === 0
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
      || !allowedHostnames.has(url.hostname.toLowerCase())
      || url.pathname !== allowedPathname
      || url.port !== ""
      || url.username !== ""
      || url.password !== ""
      || url.search !== ""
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

  globalThis.StateDownload = {optionsFor, start};
})();
