(() => {
  const allowedHostname = "projudi.tjgo.jus.br";
  const personPaths = Object.freeze({
    TJGO_FIRST: "/CertidaoNegativaPositivaPublica",
    TJGO_SECOND: "/CertidaoSegundoGrauNegativaPositivaPublica",
  });
  const companySecondPath = "/CertidaoSegundoGrauNegativaPositivaPublicaPJ";
  const tjgoKinds = new Set(["TJGO_FIRST", "TJGO_SECOND"]);

  function expectedPathFor(activeItem) {
    if (
      activeItem?.kind === "TJGO_SECOND"
      && activeItem?.seller?.type === "PJ"
    ) return companySecondPath;
    return personPaths[activeItem?.kind];
  }

  function optionsFor(message, senderTabId, activeItem, workTabId) {
    const request = message?.request;
    const expectedPath = expectedPathFor(activeItem);
    if (
      message?.type !== "tjgo-download"
      || !expectedPath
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
      || url.hostname.toLowerCase() !== allowedHostname
      || url.pathname !== expectedPath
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

  function isHtmlResponse(download, activeItem) {
    if (!tjgoKinds.has(activeItem?.kind)) return false;
    const filename = String(download?.filename || "").toLocaleLowerCase("en-US");
    const mime = String(download?.mime || "").toLocaleLowerCase("en-US");
    return mime.includes("text/html") || /\.html?$/.test(filename);
  }

  globalThis.TjgoDownload = {optionsFor, start, isHtmlResponse};
})();
