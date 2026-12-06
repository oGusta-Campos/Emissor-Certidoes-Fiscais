(() => {
  const URLS = {
    FEDERAL: "https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cpf",
    LABOR: "https://cndt-certidao.tst.jus.br/inicio.faces",
    STATE: "https://www.sefaz.go.gov.br/Certidao/Emissao/",
    TJGO_FIRST: "https://projudi.tjgo.jus.br/CertidaoNegativaPositivaPublica?PaginaAtual=1&TipoArea=1&InteressePessoal=&Territorio=&Finalidade=",
    TJGO_SECOND: "https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublica?PaginaAtual=1",
    MUNICIPAL_PROPERTY: "https://morrinhos.prodataweb.inf.br/sig/app.html#/servicosonline/debito-imovel",
    MUNICIPAL_CONTRIBUTOR: "https://morrinhos.prodataweb.inf.br/sig/app.html#/servicosonline/debito-contribuinte",
    TRF: "https://sistemas.trf1.jus.br/certidao/#/solicitacao",
    RURAL_ITR: "https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cib",
    RURAL_CCIR: "https://sncr.serpro.gov.br/ccir/emissao",
  };

  function kindOf(itemOrKind) {
    return typeof itemOrKind === "string" ? itemOrKind : itemOrKind?.kind;
  }

  function isCompany(item) {
    return item?.seller?.type === "PJ";
  }

  function urlFor(item) {
    if (item?.kind === "FEDERAL" && isCompany(item)) {
      return "https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cnpj";
    }
    if (item?.kind === "TJGO_SECOND" && isCompany(item)) {
      return "https://projudi.tjgo.jus.br/CertidaoSegundoGrauNegativaPositivaPublicaPJ?PaginaAtual=1";
    }
    return URLS[item?.kind] || null;
  }

  function scopeMatches(itemOrKind, pageUrl) {
    const kind = kindOf(itemOrKind);
    try {
      const current = new URL(pageUrl);
      if (current.protocol !== "https:") return false;
      const hostname = current.hostname.toLowerCase();
      const pathname = current.pathname;
      if (kind === "FEDERAL") {
        return hostname === "servicos.receitafederal.gov.br"
          && pathname.startsWith("/servico/certidoes/");
      }
      if (kind === "LABOR") return hostname === "cndt-certidao.tst.jus.br";
      if (kind === "STATE") {
        return ["www.sefaz.go.gov.br", "sefaz.go.gov.br"].includes(hostname)
          && pathname.startsWith("/Certidao/Emissao/");
      }
      if (kind === "TJGO_FIRST") {
        return hostname === "projudi.tjgo.jus.br"
          && pathname.startsWith("/CertidaoNegativaPositivaPublica");
      }
      if (kind === "TJGO_SECOND") {
        return hostname === "projudi.tjgo.jus.br"
          && pathname.startsWith("/CertidaoSegundoGrauNegativaPositivaPublica");
      }
      if (["MUNICIPAL_PROPERTY", "MUNICIPAL_CONTRIBUTOR"].includes(kind)) {
        return hostname === "morrinhos.prodataweb.inf.br" && pathname.startsWith("/sig/");
      }
      if (kind === "TRF") {
        return hostname === "sistemas.trf1.jus.br" && pathname.startsWith("/certidao/");
      }
      if (kind === "RURAL_ITR") {
        return hostname === "servicos.receitafederal.gov.br"
          && pathname.startsWith("/servico/certidoes/")
          && current.hash.toLowerCase().startsWith("#/home/cib");
      }
      if (kind === "RURAL_CCIR") {
        return hostname === "sncr.serpro.gov.br"
          && (
            pathname.startsWith("/ccir/emissao")
            || pathname.replace(/;jsessionid=[^/;]*/i, "") === "/ccir/opcoesCcir"
          );
      }
      return false;
    } catch (_error) {
      return false;
    }
  }

  globalThis.PortalRouting = {isCompany, scopeMatches, urlFor};
})();
