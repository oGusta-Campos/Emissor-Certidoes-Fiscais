(() => {
  const common = globalThis.CertificateCommon;

  function cibInput() {
    return document.querySelector(
      'input[name="niContribuinte"], input[formcontrolname="niContribuinte"], '
      + 'input[placeholder*="CIB" i]',
    );
  }

  function normalizeCib(value) {
    return String(value || "").replace(/[^a-z\d]/gi, "").toUpperCase();
  }

  async function prepare(item) {
    const cib = item?.rural_property?.cib || "";
    if (!cib) {
      return {state: "portal_error", message: "O CIB do imóvel rural não foi informado."};
    }
    await common.fillAndVerify(
      cibInput,
      cib,
      {
        field: "rural-cib",
        normalize: normalizeCib,
        item,
        error: "O campo CIB não foi encontrado ou não aceitou o valor informado.",
      },
    );
    return {
      state: "waiting_user",
      message: "Confira o CIB, resolva o hCaptcha se solicitado e clique em Emitir Certidão.",
    };
  }

  common.register(prepare);
})();
