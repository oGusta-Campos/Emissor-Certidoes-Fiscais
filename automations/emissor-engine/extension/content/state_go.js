(() => {
  if (globalThis.__certificateStateGoInstalled) return;
  globalThis.__certificateStateGoInstalled = true;

  const common = globalThis.CertificateCommon;
  let activeItem = null;
  let submissionPromise = null;
  let requestAccepted = false;
  let automaticSubmission = false;

  function isCompany(item) {
    return item?.seller?.type === "PJ";
  }

  function holderDocument(item) {
    return item?.seller?.document || item?.seller?.cnpj || item?.seller?.cpf || "";
  }

  function documentTypeControl(company) {
    const expectedId = company
      ? "Certidao.TipoDocumentoCNPJ"
      : "Certidao.TipoDocumentoCPF";
    const expectedValue = company ? "2" : "1";
    return document.getElementById(expectedId)
      || document.querySelector(`[name="Certidao.TipoDocumento"][value="${expectedValue}"]`);
  }

  function documentNumberControl(company) {
    const expectedId = company
      ? "Certidao.NumeroDocumentoCNPJ"
      : "Certidao.NumeroDocumentoCPF";
    const expectedName = company
      ? "Certidao.NumeroDocumentoCNPJ"
      : "Certidao.NumeroDocumentoCPF";
    const candidates = [
      document.getElementById(expectedId),
      document.querySelector(`input[name="${expectedName}"]`),
      ...document.querySelectorAll(
        'input[id*="NumeroDocumento"], input[name*="NumeroDocumento"]',
      ),
    ].filter((field, index, fields) => field && fields.indexOf(field) === index);
    return candidates.find((field) => {
      const state = common.elementState(field);
      return state.connected && state.visible && !state.disabled && !state.readOnly;
    }) || null;
  }

  function confirmationButtons() {
    return [...document.querySelectorAll('[name="Certidao.ConfirmaNomeContribuinte"]')]
      .filter((element) => (
        element.id === "Certidao.ConfirmaNomeContribuinteSim"
        && element.value === "Sim"
        && element.form
      ));
  }

  function downloadRequest(form, submitter) {
    return {
      url: form.action,
      method: form.method.toUpperCase(),
      body: new URLSearchParams(new FormData(form, submitter)).toString(),
    };
  }

  function findIssueButton(item, company) {
    if (location.pathname !== "/Certidao/Emissao/") return null;
    const type = documentTypeControl(company);
    const number = documentNumberControl(company);
    const form = number?.form;
    if (!form || type?.form !== form || !type.checked) return null;

    const action = new URL(form.action);
    const data = new FormData(form);
    const expectedDocument = String(holderDocument(item)).replace(/\D/g, "");
    if (
      action.href !== new URL("/Certidao/Emissao/certidao.asp", location.origin).href
      || form.method !== "post"
      || (!["", "_self"].includes(form.target) && !(form.target === "_blank" && form.id === "form1"))
      || data.get("Certidao.Tipo") !== "01"
      || data.get("Certidao.TipoDocumento") !== (company ? "2" : "1")
      || (!company && data.get("Certidao.Espolio") !== "N")
      || expectedDocument.length !== (company ? 14 : 11)
      || String(data.get(number.name) || "").replace(/\D/g, "") !== expectedDocument
    ) return null;
    return common.findKnownSubmit(form, "Emitir", [
      "Certidao.Tipo", "Certidao.TipoDocumento", "Certidao.Espolio",
      "Certidao.NumeroDocumento", "Certidao.NumeroDocumentoCPF", "Certidao.NumeroDocumentoCNPJ",
    ]);
  }

  function submitInWorkTab(button) {
    const form = button.form;
    if (form.target !== "_blank") {
      button.click();
      return;
    }
    // The existing download handler follows the confirmation in the Emissor's tab.
    form.target = "_self";
    try {
      button.click();
    } finally {
      form.target = "_blank";
    }
  }

  function confirmationMatchesDocument(form, item) {
    const data = new FormData(form);
    const company = isCompany(item);
    const expected = String(holderDocument(item)).replace(/\D/g, "");
    const documentType = data.get("Certidao.TipoDocumento");
    const typedField = company ? "Certidao.NumeroDocumentoCNPJ" : "Certidao.NumeroDocumentoCPF";
    const expectedType = company ? "2" : "1";
    const matchesType = documentType === expectedType
      || (documentType === null && String(data.get(typedField) || "").replace(/\D/g, "") === expected);
    const documents = [
      ...data.getAll("Certidao.NumeroDocumento"),
      ...data.getAll("Certidao.NumeroDocumentoCPF"),
      ...data.getAll("Certidao.NumeroDocumentoCNPJ"),
    ].map((value) => String(value).replace(/\D/g, "")).filter(Boolean);
    return expected.length === (company ? 14 : 11)
      && matchesType
      && documents.length > 0
      && documents.every((documentNumber) => documentNumber === expected);
  }

  function sendDownload(item, request) {
    if (requestAccepted) return Promise.resolve(true);
    if (submissionPromise) return submissionPromise;
    submissionPromise = Promise.resolve(chrome.runtime.sendMessage({
      type: "state-download",
      item_id: item.item_id,
      request,
    })).then((response) => {
      if (!response?.accepted) {
        throw new Error("A extensão não aceitou o download da certidão estadual.");
      }
      requestAccepted = true;
      return true;
    }).finally(() => {
      if (!requestAccepted) submissionPromise = null;
    });
    return submissionPromise;
  }

  document.addEventListener("submit", (event) => {
    const submitter = event.submitter;
    if (
      submitter?.id !== "Certidao.ConfirmaNomeContribuinteSim"
      || submitter?.name !== "Certidao.ConfirmaNomeContribuinte"
      || submitter?.value !== "Sim"
    ) return;
    if (!activeItem || !automaticSubmission) return;
    event.preventDefault();
    const request = downloadRequest(event.target, submitter);
    submissionPromise = sendDownload(activeItem, request);
  }, true);

  async function confirmPositiveName(item) {
    const candidates = confirmationButtons();
    if (candidates.length !== 1) {
      return {
        state: "portal_error",
        message: `A confirmação positiva da SEFAZ não é única (${candidates.length} encontrada(s)).`,
      };
    }
    const confirmButton = candidates[0];
    const state = common.elementState(confirmButton);
    if (!state.connected || !state.visible || state.disabled) {
      return {
        state: "portal_error",
        message: "O botão Sim da SEFAZ não está disponível para confirmação.",
      };
    }
    if (common.hasSecurityChallenge() || !confirmationMatchesDocument(confirmButton.form, item)) {
      return {state: "waiting_user", message: "Confira o contribuinte no portal da SEFAZ."};
    }
    try {
      automaticSubmission = true;
      try {
        confirmButton.form.requestSubmit(confirmButton);
      } finally {
        automaticSubmission = false;
      }
      if (!submissionPromise) {
        throw new Error("A confirmação positiva da SEFAZ não iniciou o download.");
      }
      await submissionPromise;
      return {state: "handled", message: "Nome confirmado e download estadual aceito."};
    } catch (error) {
      return {
        state: "portal_error",
        message: String(error?.message || "Não foi possível confirmar o nome na SEFAZ."),
      };
    }
  }

  async function prepare(item) {
    activeItem = item;
    if (confirmationButtons().length > 0) return confirmPositiveName(item);

    const company = isCompany(item);
    const documentType = await common.waitForValue(() => documentTypeControl(company));
    if (!documentType) {
      return {state: "portal_error", message: "O formulário da SEFAZ não foi encontrado."};
    }
    if (company) {
      documentType.click();
      await common.waitForCondition(
        () => documentTypeControl(true),
        (control) => Boolean(control?.checked),
        {error: "A opção CNPJ da SEFAZ não permaneceu selecionada."},
      );
      common.trace(item, "option-verified", {
        field: "state-document-cnpj",
        status: "confirmed",
      });
    } else {
      await common.checkAndVerify(
        () => documentTypeControl(false),
        true,
        {field: "state-document-cpf", item},
      );
    }
    const fillDocument = company ? common.typeDigitsAndVerify : common.fillAndVerify;
    await fillDocument(
      () => documentNumberControl(company),
      holderDocument(item),
      {field: company ? "state-cnpj" : "state-cpf", normalize: "digits", item},
    );
    if (!company) {
      await common.checkAndVerify(
        () => document.getElementById("Certidao.EspolioN"),
        true,
        {field: "state-not-estate", item},
      );
    }
    const manualMessage = "Confira os dados e clique em Emitir.";
    if (await common.submitWhenAuthorized(
      item, () => findIssueButton(item, company), manualMessage, submitInWorkTab,
    )) {
      return {state: "navigating"};
    }
    return {state: "waiting_user", message: manualMessage};
  }

  common.register(prepare);
})();
