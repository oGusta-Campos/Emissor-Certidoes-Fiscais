(() => {
  const common = globalThis.CertificateCommon;

  function cpfField() {
    return document.getElementById("cpfCnpj")
      || document.getElementById("gerarCertidaoForm:cpfCnpj")
      || document.querySelector('input[name="cpfCnpj"], input[name$=":cpfCnpj"]');
  }

  function captchaField() {
    return document.getElementById("captcha-resposta")
      || document.getElementById("idCampoResposta")
      || document.querySelector('input[name="captchaResposta"], input[name="resposta"]');
  }

  function isCaptchaRoute() {
    try {
      return window.location.hostname.toLowerCase() === "cndt-certidao.tst.jus.br"
        && window.location.pathname === "/gerarCertidao";
    } catch (_error) {
      return false;
    }
  }

  function initialEmitButton() {
    return [...document.querySelectorAll('a[href], input[type="submit"], input[type="button"], button')]
      .find((element) => {
        const label = (element.value || element.textContent || "").replace(/\s+/g, " ").trim();
        if (!/^emitir certidão$/i.test(label) || !common.elementState(element).visible) {
          return false;
        }
        return opensCaptchaRoute(element) || !isCaptchaRoute();
      }) || null;
  }

  function opensCaptchaRoute(element) {
    if (element?.tagName !== "A") return false;
    try {
      const target = new URL(element.href, window.location.href);
      return target.hostname.toLowerCase() === "cndt-certidao.tst.jus.br"
        && target.pathname === "/gerarCertidao";
    } catch (_error) {
      return false;
    }
  }

  function holderDocument(item) {
    return item?.seller?.document || item?.seller?.cnpj || item?.seller?.cpf || "";
  }

  async function prepare(item) {
    let cpf = cpfField();
    if (!cpf) {
      const firstEmit = await common.waitForCondition(
        initialEmitButton,
        Boolean,
        {error: "O comando inicial do TST não foi encontrado."},
      ).catch(() => null);
      if (!firstEmit) {
        return {state: "portal_error", message: "O formulário do TST não foi encontrado."};
      }
      common.trace(item, "labor-open-captcha-form", {candidateCount: 1, status: "click"});
      if (opensCaptchaRoute(firstEmit)) {
        window.setTimeout(() => firstEmit.click(), 100);
        return {state: "navigating", message: "Abrindo formulário do TST."};
      }
      firstEmit.click();
      cpf = await common.waitForEditable(cpfField, {
        error: "O campo CPF do TST não apareceu após abrir o formulário.",
      });
    }
    await common.fillAndVerify(cpfField, holderDocument(item), {
      item,
      field: item?.seller?.type === "PJ" ? "labor-cnpj" : "labor-cpf",
      normalize: "digits",
      error: "O CPF/CNPJ não permaneceu preenchido no TST.",
    });
    const challenge = captchaField();
    if (challenge) challenge.focus();
    return {
      state: "waiting_user",
      message: "Digite o CAPTCHA mostrado pelo TST e clique em Emitir Certidão.",
    };
  }

  common.register(prepare);
})();
