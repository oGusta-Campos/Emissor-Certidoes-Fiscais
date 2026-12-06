(() => {
  const common = globalThis.CertificateCommon;
  const pageMessageSource = "emissor-certidoes-morrinhos";
  let activeItemId = null;

  function holderDocument(item) {
    return item?.seller?.document || item?.seller?.cnpj || item?.seller?.cpf || "";
  }

  async function clearOptionalSearchFields(documentField) {
    const textInputTypes = new Set(["text", "search", "number", "tel", "email"]);
    await common.waitForCondition(
      () => {
        const currentDocumentField = document.querySelector('input[required][ng-model]')
          || documentField;
        const optionalFields = [...document.querySelectorAll("input")].filter((field) => (
          field !== currentDocumentField
          && textInputTypes.has((field.type || "text").toLowerCase())
          && !field.disabled
          && !field.readOnly
        ));
        for (const field of optionalFields) {
          if (String(field.value || "").trim()) common.setNativeValue(field, "");
        }
        return optionalFields.every((field) => !String(field.value || "").trim());
      },
      Boolean,
      {
        timeoutMs: 6000,
        stableChecks: 2,
        error: "Os filtros opcionais da consulta do imóvel não foram limpos.",
      },
    );
  }

  function normalizedText(element) {
    return (element?.textContent || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .trim()
      .toLocaleLowerCase("pt-BR");
  }

  function findButton(text) {
    const expected = text.toLocaleLowerCase("pt-BR");
    return [...document.querySelectorAll("button")].find((button) => (
      normalizedText(button).includes(expected)
      || (button.title || "").toLocaleLowerCase("pt-BR").includes(expected)
    ));
  }

  function searchOutcome() {
    const text = document.body?.innerText || "";
    const count = text.match(/\d+\s*sel\.\s*\/\s*(\d+)\s*reg\./i);
    if (count && Number(count[1]) > 0) return "results";
    const notices = document.querySelectorAll('[role="dialog"], .modal, .alert, .toast');
    if ([...notices].some((notice) => /nenhum registro/i.test(notice.textContent || ""))) {
      return "empty";
    }
    return null;
  }

  function routeMatches(item) {
    if (location.hostname !== "morrinhos.prodataweb.inf.br") return true;
    const route = item.kind === "MUNICIPAL_CONTRIBUTOR"
      ? "#/servicosonline/debito-contribuinte"
      : "#/servicosonline/debito-imovel";
    const heading = item.kind === "MUNICIPAL_CONTRIBUTOR"
      ? "consulta de dÃ©bito do contribuinte"
      : "consulta de dÃ©bito do imÃ³vel";
    const expectedHeading = item.kind === "MUNICIPAL_CONTRIBUTOR"
      ? "consulta de debito do contribuinte"
      : "consulta de debito do imovel";
    return location.hash.includes(route) && normalizedText(document.body).includes(expectedHeading);
  }

  if (!globalThis.__morrinhosReportListenerInstalled) {
    window.addEventListener("message", (event) => {
      if (
        event.source !== window
        || event.origin !== location.origin
        || event.data?.source !== pageMessageSource
        || event.data?.type !== "report-post"
        || !activeItemId
      ) {
        return;
      }
      void chrome.runtime.sendMessage({
        type: "municipal-property-download",
        item_id: activeItemId,
        request: event.data.request,
      });
    });
    globalThis.__morrinhosReportListenerInstalled = true;
  }

  async function prepare(item) {
    activeItemId = item.item_id;
    const documentField = await common.waitForValue(() => (
      routeMatches(item) ? document.querySelector('input[required][ng-model]') : null
    ));
    const initialSearch = await common.waitForValue(() => (
      routeMatches(item) ? findButton("pesquisar") : null
    ));
    if (!documentField || !initialSearch) {
      return {
        state: "portal_error",
        message: "O formulário de débito do imóvel não foi encontrado.",
      };
    }

    if (item.kind === "MUNICIPAL_PROPERTY") {
      try {
        await clearOptionalSearchFields(documentField);
      } catch (_error) {
        return {
          state: "portal_error",
          message: "Não foi possível limpar os filtros antigos do imóvel. Confira o CCI, a inscrição e a conta de água antes de continuar.",
        };
      }
    }

    const search = await common.waitForValue(() => (
      routeMatches(item) ? findButton("pesquisar") : null
    ));
    if (!search) {
      return {
        state: "portal_error",
        message: "O botão Pesquisar do formulário de débito do imóvel não foi encontrado.",
      };
    }

    await common.fillAndVerify(
      () => (routeMatches(item) ? document.querySelector('input[required][ng-model]') : null),
      holderDocument(item),
      {
        field: item?.seller?.type === "PJ" ? "morrinhos-cnpj" : "morrinhos-cpf",
        normalize: "digits",
        item,
      },
    );
    const certificateRadios = [...document.querySelectorAll('input[type="radio"]')];
    const debts = certificateRadios.find((radio) => radio.value === "1")
      || certificateRadios[0];
    if (debts) {
      await common.checkAndVerify(
        () => document.querySelector(`input[type="radio"][value="${debts.value}"]`),
        true,
        {field: "morrinhos-debts", item},
      );
    }
    const digital = document.querySelector('input[type="checkbox"]');
    if (digital) {
      await common.checkAndVerify(
        () => document.querySelector('input[type="checkbox"]'),
        false,
        {field: "morrinhos-digital", item},
      );
    }

    search.click();
    const outcome = await common.waitForValue(searchOutcome);
    if (outcome !== "results") {
      return {
        state: "portal_error",
        message: item.kind === "MUNICIPAL_CONTRIBUTOR"
          ? "Nenhum contribuinte foi encontrado para o CPF/CNPJ informado."
          : "Nenhum imóvel foi encontrado para o CPF informado.",
      };
    }
    return {
      state: "waiting_user",
      message: "Selecione o imóvel desejado e clique em Imprimir Certidão.",
    };
  }

  common.register(prepare);
})();
