(() => {
  function shouldPrepare(preparedItemId, preparedUrl, itemId, pageUrl) {
    return preparedItemId !== itemId || preparedUrl !== pageUrl;
  }

  function shouldHandleUpdate(changeInfo) {
    return changeInfo?.status === "complete";
  }

  function shouldPrepareReusedTab(reusingWorkTab, kind, currentUrl) {
    if (!reusingWorkTab || !["MUNICIPAL_PROPERTY", "MUNICIPAL_CONTRIBUTOR"].includes(kind)) {
      return false;
    }
    try {
      return new URL(currentUrl).hostname === "morrinhos.prodataweb.inf.br";
    } catch (_error) {
      return false;
    }
  }

  function shouldPrepareStateTransition(kind, pageUrl) {
    try {
      const url = new URL(pageUrl);
      if (kind === "LABOR") {
        return url.protocol === "https:"
          && url.hostname.toLowerCase() === "cndt-certidao.tst.jus.br"
          && url.pathname === "/gerarCertidao";
      }
      if (kind === "RURAL_CCIR") {
        return url.protocol === "https:"
          && url.hostname.toLowerCase() === "sncr.serpro.gov.br"
          && url.pathname.replace(/;jsessionid=[^/;]*/i, "") === "/ccir/opcoesCcir";
      }
      if (kind !== "STATE") return false;
      return url.protocol === "https:"
        && ["www.sefaz.go.gov.br", "sefaz.go.gov.br"].includes(url.hostname.toLowerCase())
        && url.pathname === "/Certidao/Emissao/certidao.asp";
    } catch (_error) {
      return false;
    }
  }

  function shouldPrepareReportedDocument(kind, pageUrl) {
    try {
      const url = new URL(pageUrl);
      if (url.protocol !== "https:") return false;
      if (kind === "STATE") {
        return ["www.sefaz.go.gov.br", "sefaz.go.gov.br"].includes(url.hostname.toLowerCase())
          && url.pathname.startsWith("/Certidao/Emissao/");
      }
      if (kind === "TRF") {
        return url.hostname.toLowerCase() === "sistemas.trf1.jus.br"
          && url.pathname === "/certidao/"
          && url.hash === "#/solicitacao";
      }
      return false;
    } catch (_error) {
      return false;
    }
  }

  globalThis.PreparationState = {
    shouldHandleUpdate,
    shouldPrepare,
    shouldPrepareReusedTab,
    shouldPrepareReportedDocument,
    shouldPrepareStateTransition,
  };
})();
