(() => {
  const common = globalThis.CertificateCommon;
  const TYPE = "Cível";
  const ORGANS = [
    "TRIBUNAL REGIONAL FEDERAL DA 1ª REGIÃO (2º Grau)",
    "SEÇÃO JUDICIÁRIA DO ESTADO DE GOIÁS",
  ];
  const PRINT_STATE_KEY = "__emissorCertidoesTrfPrintState";
  const printState = globalThis[PRINT_STATE_KEY] || {
    itemId: null,
    clicked: false,
    observer: null,
  };
  globalThis[PRINT_STATE_KEY] = printState;

  function normalized(value) {
    return (value || "").replace(/\s+/g, " ").trim().toLocaleLowerCase("pt-BR");
  }

  function visible(element) {
    return common.elementState(element).visible;
  }

  function labelControl(labelText, selector) {
    const label = [...document.querySelectorAll("label")].find((element) => (
      normalized(element.textContent) === normalized(labelText)
    ));
    if (label?.htmlFor) return document.getElementById(label.htmlFor);
    return label?.closest("mat-form-field, div")?.querySelector(selector) || null;
  }

  function optionWithText(text) {
    const wanted = normalized(text);
    return [...document.querySelectorAll('[role="option"], mat-option')].find((option) => {
      // TRF v3.1.5 puts a degree badge before the actual organ name.
      // Compare the name itself, keeping exact matching for other options.
      const label = option.querySelector('.orgao-option-label') || option;
      return visible(option) && normalized(label.textContent) === wanted;
    });
  }

  function setAutocompleteValue(element, value) {
    element.focus();
    const descriptor = Object.getOwnPropertyDescriptor(element.constructor.prototype, "value");
    if (descriptor?.set) descriptor.set.call(element, value);
    else element.value = value;
    element.dispatchEvent(new Event("input", {bubbles: true}));
    element.dispatchEvent(new Event("change", {bubbles: true}));
  }

  async function choose(findControl, value, isSelected, item) {
    const control = await common.waitForEditable(findControl);
    if (!control) throw new Error(`Controle não encontrado para: ${value}`);
    const option = await common.waitForValue(() => {
      const available = optionWithText(value);
      if (available) return available;

      const current = findControl();
      const state = common.elementState(current);
      if (!state.connected || !state.visible || state.disabled || state.readOnly) return null;
      if (current instanceof HTMLInputElement && normalized(current.value) !== normalized(value)) {
        setAutocompleteValue(current, value);
      } else if (current.getAttribute("aria-expanded") !== "true") {
        current.click();
      }
      return optionWithText(value);
    });
    if (!option) throw new Error(`Opção não encontrada: ${value}`);
    option.click();
    const selected = await common.waitForCondition(
      isSelected,
      Boolean,
      {description: `seleção ${value}`},
    );
    if (!selected) throw new Error(`A opção não permaneceu selecionada: ${value}`);
    common.trace(item, "option-verified", {
      field: value === TYPE ? "trf-type" : "trf-organ",
      status: "confirmed",
    });
  }

  function selectedType(value) {
    const candidates = document.querySelectorAll(
      '#selected-type, mat-select[formcontrolname="tipoCertidaoControl"], '
      + '.mat-mdc-select-value-text',
    );
    return [...candidates].some((element) => (
      normalized(element.textContent).includes(normalized(value))
    ));
  }

  function selectedOrgan(value) {
    const labels = document.querySelectorAll(
      "mat-chip-row .mdc-evolution-chip__text-label, "
      + ".mat-mdc-chip .mdc-evolution-chip__text-label, .selected-organ-label",
    );
    if ([...labels].some((element) => normalized(element.textContent) === normalized(value))) {
      return true;
    }
    return [...document.querySelectorAll(".selected-organ")]
      .some((element) => normalized(element.textContent) === normalized(value));
  }

  function printButton() {
    return [...document.querySelectorAll("button, a, [role=button]")].find((button) => (
      visible(button) && normalized(button.textContent) === "imprimir"
    ));
  }

  function resetPrintState(itemId) {
    if (printState.itemId === itemId) return;
    printState.observer?.disconnect();
    printState.itemId = itemId;
    printState.clicked = false;
    printState.observer = null;
  }

  function clickPrintOnce(itemId) {
    if (printState.itemId !== itemId || printState.clicked) return;
    const button = printButton();
    if (!button) return;
    printState.clicked = true;
    button.click();
  }

  function installPrintWatcher(itemId) {
    resetPrintState(itemId);
    if (printState.observer) return;
    printState.observer = new MutationObserver(() => clickPrintOnce(itemId));
    printState.observer.observe(document.documentElement, {childList: true, subtree: true});
    clickPrintOnce(itemId);
  }

  function isCompany(item) {
    return item?.seller?.type === "PJ";
  }

  function holderDocument(item) {
    return item?.seller?.document || item?.seller?.cnpj || item?.seller?.cpf || "";
  }

  function baseControls(item) {
    const company = isCompany(item);
    const type = document.querySelector('mat-select[formcontrolname="tipoCertidaoControl"]')
      || labelControl("Tipo de Certidão", '[role="combobox"], mat-select')
      || document.querySelector("mat-select");
    const organs = document.querySelector('input[formcontrolname="orgaoControl"]')
      || labelControl("Órgão(s)", 'input[role="combobox"], input')
      || document.querySelector('input[role="combobox"], input.mat-mdc-chip-input');
    const documentRadio = document.querySelector(
      `input[type="radio"][value="${company ? "2" : "1"}"]`,
    ) || labelControl(company ? "CNPJ" : "CPF", 'input[type="radio"]');
    return type && organs && documentRadio ? {type, organs, documentRadio} : null;
  }

  function documentNumberControl(item) {
    const company = isCompany(item);
    return company
      ? (
        document.querySelector('input[formcontrolname="cnpj"]')
        || labelControl("CNPJ", "input:not([type=radio])")
        || document.querySelector('input[placeholder*="00.000.000/0000-00"]')
      )
      : (
        document.querySelector('input[formcontrolname="cpf"]')
        || labelControl("CPF", "input:not([type=radio])")
        || document.querySelector('input[placeholder*="000.000.000-00"]')
      );
  }

  async function activateDocumentType(item) {
    const company = isCompany(item);
    const radio = await common.waitForEditable(
      () => baseControls(item)?.documentRadio,
      {error: "A opção CPF/CNPJ do TRF não foi encontrada."},
    );
    // Angular Material only updates its reactive model after an actual click.
    // Setting `checked` and dispatching change events leaves the old CPF field rendered.
    radio.click();
    const activated = await common.waitForCondition(
      () => {
        const currentRadio = baseControls(item)?.documentRadio;
        const documentField = documentNumberControl(item);
        const radioState = common.elementState(currentRadio);
        const fieldState = common.elementState(documentField);
        return {
          radio: currentRadio,
          field: documentField,
          verified: Boolean(
            radioState.connected
            && radioState.visible
            && !radioState.disabled
            && currentRadio.checked
            && fieldState.connected
            && fieldState.visible
            && !fieldState.disabled
            && !fieldState.readOnly
          ),
        };
      },
      (value) => value.verified,
      {
        stableChecks: 2,
        error: company
          ? "O TRF não ativou o campo CNPJ."
          : "O TRF não ativou o campo CPF.",
      },
    );
    common.trace(item, "option-verified", {
      field: company ? "trf-cnpj-radio" : "trf-cpf-radio",
      status: "confirmed",
    });
    return activated.field;
  }

  async function prepare(item) {
    installPrintWatcher(item.item_id);
    if (printButton()) {
      clickPrintOnce(item.item_id);
      return {state: "waiting_user", message: "Preparando a impressão da certidão TRF."};
    }

    const company = isCompany(item);
    const controls = await common.waitForValue(() => baseControls(item));
    if (!controls) {
      return {state: "portal_error", message: "O formulário da certidão TRF não foi encontrado."};
    }
    await activateDocumentType(item);
    if (!selectedType(TYPE)) {
      await choose(() => baseControls(item)?.type, TYPE, () => selectedType(TYPE), item);
    }
    for (const organ of ORGANS) {
      if (!selectedOrgan(organ)) {
        await choose(
          () => baseControls(item)?.organs,
          organ,
          () => selectedOrgan(organ),
          item,
        );
      }
    }
    await common.fillAndVerify(
      () => documentNumberControl(item),
      holderDocument(item),
      {field: company ? "trf-cnpj" : "trf-cpf", normalize: "digits", item},
    );
    return {
      state: "waiting_user",
      message: "Confira os dados, resolva o CAPTCHA se solicitado e clique em Emitir Certidão.",
    };
  }

  common.register(prepare);
})();
