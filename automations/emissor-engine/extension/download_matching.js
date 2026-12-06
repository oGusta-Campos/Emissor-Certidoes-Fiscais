(() => {
  const portalHosts = {
    FEDERAL: new Set(["servicos.receitafederal.gov.br"]),
    LABOR: new Set(["www.tst.jus.br", "cndt-certidao.tst.jus.br"]),
    STATE: new Set(["www.sefaz.go.gov.br"]),
    TJGO_FIRST: new Set(["projudi.tjgo.jus.br"]),
    TJGO_SECOND: new Set(["projudi.tjgo.jus.br"]),
    MUNICIPAL_PROPERTY: new Set(["morrinhos.prodataweb.inf.br"]),
    MUNICIPAL_CONTRIBUTOR: new Set(["morrinhos.prodataweb.inf.br"]),
    TRF: new Set(["sistemas.trf1.jus.br"]),
    RURAL_ITR: new Set(["servicos.receitafederal.gov.br"]),
    RURAL_CCIR: new Set(["sncr.serpro.gov.br"]),
  };
  const pdfViewerExtensionIds = new Set([
    "efaidnbmnnnibpcajpcglclefindmkaj", // Adobe Acrobat
    "mhjfbmdgcfjbbpaeojofohoefgiehjai", // Visualizador de PDF do Chrome
  ]);

  function parsedUrl(candidate) {
    const parsed = new URL(candidate);
    return parsed.protocol === "blob:"
      ? new URL(candidate.slice("blob:".length))
      : parsed;
  }

  function portalHostname(candidate) {
    return parsedUrl(candidate).hostname.toLowerCase();
  }

  function matchesPortalHost(candidate, item) {
    if (!candidate) return false;
    try {
      return portalHosts[item.kind].has(portalHostname(candidate));
    } catch (_error) {
      return false;
    }
  }

  function extensionIdFromUrl(candidate) {
    if (!candidate) return null;
    try {
      const parsed = parsedUrl(candidate);
      return parsed.protocol === "chrome-extension:"
        ? parsed.hostname.toLowerCase()
        : null;
    } catch (_error) {
      return null;
    }
  }

  function isPdf(download) {
    const mime = String(download.mime || "").split(";", 1)[0].trim().toLowerCase();
    const filename = String(download.filename || "").toLowerCase();
    return mime === "application/pdf" || filename.endsWith(".pdf");
  }

  function isTrustedViewerPdf(download) {
    if (!isPdf(download)) return false;
    const candidates = [
      download.byExtensionId,
      extensionIdFromUrl(download.finalUrl),
      extensionIdFromUrl(download.url),
    ];
    return candidates.some((candidate) => (
      typeof candidate === "string"
      && pdfViewerExtensionIds.has(candidate.toLowerCase())
    ));
  }

  function matchesActivePortal(download, item) {
    if (!download || !item || !portalHosts[item.kind]) return false;
    if (!download.startTime || !item.started_at) return false;
    const started = Date.parse(download.startTime);
    const activated = Date.parse(item.started_at);
    if (!Number.isFinite(started) || !Number.isFinite(activated) || started < activated) {
      return false;
    }
    const portalCandidates = [download.finalUrl, download.url, download.referrer];
    return portalCandidates.some((candidate) => matchesPortalHost(candidate, item))
      || isTrustedViewerPdf(download);
  }

  globalThis.DownloadMatching = {matchesActivePortal};
})();
