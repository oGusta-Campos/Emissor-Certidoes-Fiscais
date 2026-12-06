(() => {
  const common = globalThis.CertificateCommon;
  const visibleChallenge = {visibleOnly: true};

  function validCertificateModalVisible() {
    return common.textContains("Certidão Válida Encontrada")
      && common.textContains("Emitir Nova Certidão");
  }

  function manualStep() {
    if (validCertificateModalVisible()) return "Clique em Emitir Nova Certidão.";
    if (common.hasSecurityChallenge(visibleChallenge)) {
      return "Conclua a verificação de segurança da Receita Federal no Chrome.";
    }
    return "";
  }

  function watchManualStep(itemId) {
    globalThis.__federalModalObserver?.disconnect();
    let lastMessage = "";
    const observer = new MutationObserver(() => {
      const message = manualStep();
      if (message && message !== lastMessage) common.notify(itemId, "waiting_user", message);
      lastMessage = message;
    });
    observer.observe(document.documentElement, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["class", "hidden", "style", "aria-hidden", "src"],
    });
    globalThis.__federalModalObserver = observer;
  }

  function isCompany(item) {
    return item?.seller?.type === "PJ";
  }

  function holderDocument(item) {
    return item?.seller?.document || item?.seller?.cnpj || item?.seller?.cpf || "";
  }

  function findFields(company) {
    const documentNumber = document.querySelector('input[name="niContribuinte"]');
    const birthDate = document.querySelector('input[name="dataNascimento"]');
    if (!documentNumber || (!company && !birthDate)) return null;
    return {documentNumber, birthDate};
  }

  function companyDocumentAccepted() {
    const documentNumber = findFields(true)?.documentNumber;
    if (!documentNumber) return false;
    const wrapper = documentNumber.closest("br-input");
    return documentNumber.getAttribute("aria-invalid") !== "true"
      && !documentNumber.classList.contains("ng-invalid")
      && !wrapper?.classList.contains("ng-invalid");
  }

  function findHolderOption(company) {
    const expected = company ? "pessoa jurídica" : "pessoa física";
    return [...document.querySelectorAll("a, button, [role='button'], br-card, body *")]
      .find((element) => (
        (element.textContent || "").trim().toLocaleLowerCase("pt-BR") === expected
      ));
  }

  function findIssueButton(item, company) {
    const expectedRoute = company ? "#/home/cnpj" : "#/home/cpf";
    const {documentNumber, birthDate} = findFields(company) || {};
    const form = documentNumber?.form;
    const expectedDocument = String(holderDocument(item)).replace(/\D/g, "");
    const expectedBirthDate = String(item.seller.birth_date || "").replace(/\D/g, "");
    if (
      location.hash !== expectedRoute
      || !form
      || validCertificateModalVisible()
      || expectedDocument.length !== (company ? 14 : 11)
      || documentNumber.value.replace(/\D/g, "") !== expectedDocument
      || (company
        ? !companyDocumentAccepted()
        : birthDate?.form !== form
          || expectedBirthDate.length !== 8
          || birthDate.value.replace(/\D/g, "") !== expectedBirthDate)
    ) return null;
    const button = common.findKnownSubmit(
      form, "Emitir Certidão", ["niContribuinte", "dataNascimento"], visibleChallenge,
    );
    return button?.closest("main") && (!form.target || form.target === "_self") ? button : null;
  }

  async function prepare(item) {
    const company = isCompany(item);
    const pendingAction = manualStep();
    if (pendingAction) return {state: "waiting_user", message: pendingAction};
    let fields = findFields(company);
    if (!fields) {
      const firstScreen = await common.waitForValue(
        () => {
          const readyFields = findFields(company);
          if (readyFields) return {fields: readyFields};
          const option = findHolderOption(company);
          return option ? {option} : null;
        },
      );
      if (firstScreen?.option) {
        firstScreen.option.click();
        fields = await common.waitForValue(() => findFields(company));
      } else {
        fields = firstScreen?.fields || null;
      }
    }
    if (!fields) {
      return {state: "portal_error", message: "A tela da Receita Federal não foi encontrada."};
    }
    const fillDocument = company ? common.typeDigitsAndVerify : common.fillAndVerify;
    await fillDocument(
      () => findFields(company)?.documentNumber,
      holderDocument(item),
      {field: company ? "federal-cnpj" : "federal-cpf", normalize: "digits", item},
    );
    if (company) {
      await common.waitForCondition(
        companyDocumentAccepted,
        Boolean,
        {
          stableChecks: 3,
          error: "A Receita Federal não aceitou o CNPJ preenchido.",
        },
      );
    } else {
      await common.fillAndVerify(
        () => findFields(false)?.birthDate,
        item.seller.birth_date,
        {field: "federal-birth-date", normalize: "digits", item},
      );
    }
    const actionAfterFill = manualStep();
    if (actionAfterFill) return {state: "waiting_user", message: actionAfterFill};
    watchManualStep(item.item_id);
    const manualMessage = "Confira os dados e clique em Emitir Certidão.";
    if (await common.submitWhenAuthorized(item, () => findIssueButton(item, company), manualMessage)) {
      return {state: "handled"};
    }
    return {state: "waiting_user", message: manualMessage};
  }

  common.register(prepare);
})();
