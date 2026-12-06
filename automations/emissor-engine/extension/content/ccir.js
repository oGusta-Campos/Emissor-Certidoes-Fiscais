(() => {
  const common = globalThis.CertificateCommon;

  function byId(id) {
    return document.getElementById(id);
  }

  function codeInput() {
    return byId("inputCodigoImovel")
      || document.querySelector('input[name="inputCodigoImovel"]');
  }

  function ufSelect() {
    return byId("selectUfSede")
      || document.querySelector('select[name="selectUfSede"]');
  }

  function municipalitySelect() {
    return byId("selectMunicipioSede")
      || document.querySelector('select[name="selectMunicipioSede"]');
  }

  function normalize(value) {
    return String(value || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/\s+/g, " ")
      .trim()
      .toLocaleLowerCase("pt-BR");
  }

  function selectOptionByText(control, desired) {
    if (!control || !desired) return false;
    const wanted = normalize(desired);
    const option = [...control.options].find((candidate) => normalize(candidate.textContent) === wanted);
    if (!option) return false;
    common.setNativeValue(control, option.value);
    return true;
  }

  function selectedOptionText(control) {
    return control?.selectedOptions?.[0]?.textContent?.trim() || "";
  }

  function selectedOptionMatches(control, desired) {
    return normalize(selectedOptionText(control)) === normalize(desired);
  }

  function personRadio(holderType) {
    const value = holderType === "PJ" ? "PESSOA_JURIDICA" : "PESSOA_FISICA";
    return document.querySelector(`input[name="selectTipoPessoa"][value="${value}"]`);
  }

  function documentLabel(holderType) {
    const prefix = holderType === "PJ" ? "cnpj do titular declarante" : "cpf do titular declarante";
    return [...(byId("cpfCnpjPanel") || document).querySelectorAll("label")]
      .find((candidate) => normalize(candidate.textContent).startsWith(prefix));
  }

  function documentInput(holderType) {
    const expectedId = holderType === "PJ" ? "inputCnpj" : "inputCpf";
    const label = documentLabel(holderType);
    const input = byId(label?.htmlFor || expectedId);
    return input?.id === expectedId ? input : null;
  }

  function isResultPage() {
    try {
      const url = new URL(location.href);
      return url.protocol === "https:"
        && url.hostname.toLowerCase() === "sncr.serpro.gov.br"
        && url.pathname.replace(/;jsessionid=[^/;]*/i, "") === "/ccir/opcoesCcir";
    } catch (_error) {
      return false;
    }
  }

  function downloadButton() {
    const candidates = document.querySelectorAll(
      'button, a[href], input[type="button"], input[type="submit"], [role="button"]',
    );
    return [...candidates].find((element) => {
      const state = common.elementState(element);
      const label = normalize([
        element.innerText,
        element.textContent,
        element.value,
        element.getAttribute("aria-label"),
        element.getAttribute("title"),
      ].filter(Boolean).join(" "));
      return state.connected
        && state.visible
        && !state.disabled
        && element.getAttribute("aria-disabled") !== "true"
        && label.startsWith("baixar ccir");
    }) || null;
  }

  async function captureResult(item) {
    const actions = globalThis.__ccirResultActions || (globalThis.__ccirResultActions = new Map());
    if (actions.has(item.item_id)) return {state: "handled"};

    let button = downloadButton();
    if (!button) {
      try {
        button = await common.waitForCondition(
          downloadButton,
          Boolean,
          {
            timeoutMs: 8000,
            error: "O botão Baixar CCIR não apareceu.",
          },
        );
      } catch (_error) {
        common.trace(item, "ccir-result-download-button-missing", {status: "manual-action-needed"});
        return {
          state: "waiting_user",
          message: "O CCIR foi gerado, mas o botão ‘Baixar CCIR’ não foi localizado. Clique nele manualmente para o emissor capturar o PDF.",
        };
      }
    }

    actions.set(item.item_id, "clicking");
    common.trace(item, "ccir-result-download-clicked", {status: "requested"});
    try {
      button.click();
    } catch (_error) {
      actions.delete(item.item_id);
      common.trace(item, "ccir-result-download-click-failed", {status: "manual-action-needed"});
      return {
        state: "waiting_user",
        message: "O CCIR foi gerado, mas não foi possível acionar o download. Clique em ‘Baixar CCIR’ manualmente para o emissor capturar o PDF.",
      };
    }
    actions.set(item.item_id, "clicked");
    common.trace(item, "ccir-result-download-clicked", {status: "dispatched"});
    return {state: "handled"};
  }

  async function fillDeclarantDocument(holderType, documentNumber, item) {
    const expectedDigits = String(documentNumber).replace(/\D/g, "");
    await common.waitForCondition(
      () => {
        const radio = personRadio(holderType);
        const label = documentLabel(holderType);
        const input = documentInput(holderType);
        const state = common.elementState(input);
        return {radio, label, input, state};
      },
      ({radio, label, input, state}) => Boolean(
        radio?.checked
        && label?.htmlFor === input?.id
        && state.connected
        && state.visible
        && !state.disabled
        && !state.readOnly
      ),
      {
        timeoutMs: 20000,
        stableChecks: 3,
        error: holderType === "PJ"
          ? "O campo CNPJ do titular não apareceu no portal CCIR."
          : "O campo CPF do titular não apareceu no portal CCIR.",
      },
    );

    const field = holderType === "PJ" ? "ccir-cnpj" : "ccir-cpf";
    common.trace(item, "ccir-document-fill-requested", {
      field,
      expectedLength: expectedDigits.length,
    });
    let response;
    try {
      response = await chrome.runtime.sendMessage({
        type: "ccir-fill-declarant-document",
        item_id: item.item_id,
      });
    } catch (_error) {
      common.trace(item, "ccir-document-fill-result", {
        field,
        reason: "extension-message-failed",
        status: "rejected",
      });
      throw new Error("A extensão não respondeu ao pedido de preenchimento do documento.");
    }
    common.trace(item, "ccir-document-fill-result", {
      field,
      reason: response?.reason || (response?.accepted ? "filled" : "page-fill-rejected"),
      status: response?.accepted ? "accepted" : "rejected",
    });
    if (!response?.accepted) {
      throw new Error(response?.message || (
        holderType === "PJ"
          ? "O portal CCIR não aceitou o preenchimento do CNPJ do titular."
          : "O portal CCIR não aceitou o preenchimento do CPF do titular."
      ));
    }
    try {
      await common.waitForCondition(
        () => {
          const radio = personRadio(holderType);
          const label = documentLabel(holderType);
          const input = documentInput(holderType);
          const state = common.elementState(input);
          return Boolean(
            radio?.checked
            && label?.htmlFor === input?.id
            && state.connected
            && state.visible
            && !state.disabled
            && !state.readOnly
            && String(input.value || "").replace(/\D/g, "") === expectedDigits
          );
        },
        Boolean,
        {
          timeoutMs: 15000,
          stableChecks: 5,
          error: holderType === "PJ"
            ? "O CNPJ do titular não permaneceu preenchido no portal CCIR."
            : "O CPF do titular não permaneceu preenchido no portal CCIR.",
        },
      );
    } catch (_error) {
      common.trace(item, "ccir-document-fill-result", {
        field,
        reason: "value-not-stable",
        status: "unconfirmed",
      });
      throw _error;
    }
    common.trace(item, "ccir-document-filled", {
      field,
      expectedLength: expectedDigits.length,
      status: "confirmed",
    });
  }

  async function fillSelect(controlFinder, desired, options = {}) {
    common.trace(options.item, "ccir-select-started", {field: options.field || "unknown"});
    const control = await common.waitForEditable(controlFinder, {
      error: options.error || "O campo de seleção não foi encontrado no portal CCIR.",
    });
    if (!selectOptionByText(control, desired)) {
      throw new Error(options.error || "A opção informada não está disponível no portal CCIR.");
    }
    await common.waitForCondition(
      () => selectedOptionMatches(controlFinder(), desired),
      Boolean,
      {stableChecks: 2, error: options.error || "A seleção não foi confirmada no portal CCIR."},
    );
    common.trace(options.item, "ccir-select-verified", {
      field: options.field || "unknown",
      status: "confirmed",
    });
    return control;
  }

  async function prepare(item) {
    if (isResultPage()) return captureResult(item);

    const rural = item?.rural_property;
    if (!rural?.rural_code || !rural.uf || !rural.municipality) {
      return {state: "portal_error", message: "Os dados obrigatórios do imóvel rural estão incompletos."};
    }
    const holderType = rural.declarant_type;
    const documentNumber = rural.document || "";
    if (!(["PF", "PJ"].includes(holderType)) || !documentNumber) {
      return {state: "portal_error", message: "Selecione um titular declarante válido para o CCIR."};
    }

    await common.typeDigitsAndVerify(
      codeInput,
      rural.rural_code,
      {field: "ccir-rural-code", item, error: "O campo Código do Imóvel Rural não aceitou o valor informado."},
    );

    const ufControl = await fillSelect(
      ufSelect,
      rural.uf,
      {
        item,
        field: "ccir-uf",
        error: "A UF Sede não foi encontrada entre as opções do portal CCIR.",
      },
    );
    common.trace(item, "ccir-municipalities-loading", {status: "waiting"});
    const municipalityControl = await common.waitForCondition(
      () => {
        const current = municipalitySelect();
        if (!current || current.options.length <= 1) return null;
        return current;
      },
      Boolean,
      {error: "O portal CCIR não carregou os municípios para a UF selecionada."},
    );
    if (!selectedOptionMatches(ufControl, rural.uf)) {
      throw new Error("A UF Sede selecionada não corresponde ao imóvel rural.");
    }
    common.trace(item, "ccir-municipalities-loaded", {status: "confirmed"});
    common.trace(item, "ccir-select-started", {field: "ccir-municipality"});
    if (!selectOptionByText(municipalityControl, rural.municipality)) {
      common.trace(item, "ccir-select-option-not-found", {field: "ccir-municipality"});
      throw new Error("O Município Sede informado não está disponível para a UF selecionada.");
    }
    await common.waitForCondition(
      () => selectedOptionMatches(municipalitySelect(), rural.municipality),
      Boolean,
      {stableChecks: 2, error: "O Município Sede não permaneceu selecionado."},
    );
    common.trace(item, "ccir-select-verified", {
      field: "ccir-municipality",
      status: "confirmed",
    });

    common.trace(item, "ccir-person-type-selection-started", {
      field: holderType === "PJ" ? "ccir-person-juridica" : "ccir-person-fisica",
    });
    const radio = await common.waitForEditable(
      () => personRadio(holderType),
      {error: "A opção de pessoa física/jurídica não foi encontrada no portal CCIR."},
    );
    if (!radio.checked) radio.click();
    await common.waitForCondition(
      () => personRadio(holderType)?.checked === true,
      Boolean,
      {stableChecks: 2, error: "O tipo de pessoa declarante não foi selecionado."},
    );
    common.trace(item, "ccir-person-type-verified", {status: "confirmed"});
    await fillDeclarantDocument(holderType, documentNumber, item);
    common.trace(item, "ccir-form-ready", {status: "confirmed"});
    return {
      state: "waiting_user",
      message: "Confira os dados, resolva o hCaptcha se solicitado e clique em Avançar.",
    };
  }

  common.register(prepare);
})();
