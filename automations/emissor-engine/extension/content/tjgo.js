(() => {
  const common = globalThis.CertificateCommon;
  const legacyLetterReplacements = Object.freeze({
    "Æ": "AE", "æ": "ae", "Œ": "OE", "œ": "oe",
    "Ø": "O", "ø": "o", "Ł": "L", "ł": "l",
    "Ð": "D", "ð": "d", "Đ": "D", "đ": "d",
    "Þ": "TH", "þ": "th", "ß": "ss",
  });
  const MANUAL_BLOCK_MESSAGE = (
    "Atenção: Esta certidão não pode ser emitida de forma automática. "
    + "Isto ocorre porque pode haver algum processo vinculado ao requerente "
    + "ou outro caso que exija análise para emissão. Dirija-se ao Cartório "
    + "Distribuidor do Fórum local."
  );

  function showManualBlock() {
    let overlay = document.querySelector("#emissor-tjgo-manual-block");
    if (overlay) return overlay;
    overlay = document.createElement("div");
    overlay.id = "emissor-tjgo-manual-block";
    overlay.setAttribute("role", "alertdialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.style.cssText = [
      "position:fixed", "inset:0", "z-index:2147483647",
      "display:flex", "align-items:flex-start", "justify-content:center",
      "padding-top:96px", "background:rgba(0,0,0,.72)",
      "font-family:Arial,sans-serif", "color:#1f2937",
    ].join(";");
    const dialog = document.createElement("div");
    dialog.style.cssText = [
      "width:min(520px,calc(100vw - 40px))", "background:#fff",
      "border:1px solid #9ca3af", "box-shadow:0 14px 35px rgba(0,0,0,.45)",
    ].join(";");
    const title = document.createElement("div");
    title.textContent = "Processo Judicial";
    title.style.cssText = "padding:9px 14px;background:#9ca3af;color:#fff;font-weight:700";
    const body = document.createElement("div");
    body.textContent = MANUAL_BLOCK_MESSAGE;
    body.style.cssText = "padding:18px 20px 22px;line-height:1.4;white-space:normal";
    dialog.append(title, body);
    overlay.append(dialog);
    document.documentElement.append(overlay);
    return overlay;
  }

  function showPortalResponse(titleText, messageText) {
    let overlay = document.querySelector("#emissor-tjgo-response");
    if (overlay) return overlay;
    overlay = document.createElement("div");
    overlay.id = "emissor-tjgo-response";
    overlay.setAttribute("role", "alertdialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.style.cssText = [
      "position:fixed", "inset:0", "z-index:2147483647",
      "display:flex", "align-items:flex-start", "justify-content:center",
      "padding-top:96px", "background:rgba(0,0,0,.72)",
      "font-family:Arial,sans-serif", "color:#1f2937",
    ].join(";");
    const dialog = document.createElement("div");
    dialog.style.cssText = [
      "width:min(520px,calc(100vw - 40px))", "background:#fff",
      "border:1px solid #9ca3af", "box-shadow:0 14px 35px rgba(0,0,0,.45)",
    ].join(";");
    const title = document.createElement("div");
    title.textContent = titleText;
    title.style.cssText = "padding:9px 14px;background:#9ca3af;color:#fff;font-weight:700";
    const body = document.createElement("div");
    body.textContent = messageText;
    body.style.cssText = "padding:18px 20px 22px;line-height:1.4;white-space:normal";
    dialog.append(title, body);
    overlay.append(dialog);
    document.documentElement.append(overlay);
    return overlay;
  }

  if (
    !globalThis.__emissorTjgoManualBlockListenerInstalled
    && typeof chrome !== "undefined"
    && chrome.runtime.onMessage?.addListener
  ) {
    globalThis.__emissorTjgoManualBlockListenerInstalled = true;
    chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
      if (!["show-tjgo-manual-block", "show-tjgo-response"].includes(message?.type)) {
        return false;
      }
      const form = document.querySelector("form[data-certificate-download-item-id]");
      const accepted = Boolean(
        form && form.dataset.certificateDownloadItemId === message.item_id
      );
      if (accepted) {
        if (message.type === "show-tjgo-response") {
          showPortalResponse(
            String(message.title || "Resposta do TJGO"),
            String(message.message || "O TJGO informou uma falha durante a emissão."),
          );
        } else {
          showManualBlock();
        }
      }
      sendResponse({accepted});
      return false;
    });
  }

  function queueDownload(form, submitter) {
    if (form.dataset.certificateDownloadPending === "true") return;
    form.dataset.certificateDownloadPending = "true";
    queueMicrotask(async () => {
      try {
        const body = new URLSearchParams(new FormData(form, submitter)).toString();
        const response = await chrome.runtime.sendMessage({
          type: "tjgo-download",
          item_id: form.dataset.certificateDownloadItemId,
          request: {
            url: form.action,
            method: "POST",
            body,
          },
        });
        if (!response?.accepted) delete form.dataset.certificateDownloadPending;
      } catch (_error) {
        delete form.dataset.certificateDownloadPending;
      }
    });
  }

  function installDownloadInterceptor(form, item) {
    form.dataset.certificateDownloadItemId = item.item_id;
    if (form.dataset.certificateDownloadInstalled !== "true") {
      form.dataset.certificateDownloadInstalled = "true";
      form.addEventListener("submit", (event) => {
        if (event.submitter?.name !== "imgSubmeter") return;
        event.preventDefault();
        queueDownload(form, event.submitter);
      });
    }
    if (item.kind !== "TJGO_FIRST") return;
    const generate = form.querySelector('[name="imgSubmeter"]');
    if (!generate || generate.dataset.certificateDownloadInstalled === "true") return;
    generate.dataset.certificateDownloadInstalled = "true";
    generate.addEventListener("click", (event) => {
      event.preventDefault();
      const currentPage = form.querySelector('[name="PaginaAtual"]');
      if (currentPage) common.setNativeValue(currentPage, "3");
      queueDownload(form, generate);
    }, {capture: true});
  }

  function isCompany(item) {
    return item?.seller?.type === "PJ";
  }

  function holderDocument(item) {
    return item?.seller?.document || item?.seller?.cnpj || item?.seller?.cpf || "";
  }

  function portalName(value) {
    return String(value || "")
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .split("")
      .map((character) => {
        if (legacyLetterReplacements[character]) return legacyLetterReplacements[character];
        return character.charCodeAt(0) <= 0x7f ? character : " ";
      })
      .join("")
      .replace(/\s+/g, " ")
      .trim();
  }

  async function prepare(item) {
    const company = isCompany(item);
    if (company && item.kind === "TJGO_FIRST") {
      return {
        state: "portal_error",
        message: "A certidão de 1º grau do TJGO não é emitida para pessoa jurídica.",
      };
    }
    const selectors = company ? {
      full_name: "#RazaoSocial",
      document: "#Cnpj",
    } : {
      full_name: "#Nome",
      document: "#Cpf",
      mother_name: "#NomeMae",
      birth_date: "#DataNascimento",
    };
    const fields = Object.fromEntries(
      Object.entries(selectors).map(([name, selector]) => [name, document.querySelector(selector)]),
    );
    if (Object.values(fields).some((field) => !field)) {
      return {state: "portal_error", message: "O formulário do TJGO não foi encontrado."};
    }
    const form = fields.document.form;
    if (!form) {
      return {state: "portal_error", message: "O formulário do TJGO não foi encontrado."};
    }
    for (const [name, selector] of Object.entries(selectors)) {
      const rawValue = name === "document" ? holderDocument(item) : item.seller[name];
      const value = ["full_name", "mother_name"].includes(name)
        ? portalName(rawValue)
        : rawValue;
      await common.fillAndVerify(
        () => document.querySelector(selector),
        value,
        {
          field: `tjgo-${name}`,
          normalize: ["document", "birth_date"].includes(name) ? "digits" : "text",
          item,
        },
      );
    }
    if (item.kind === "TJGO_FIRST") {
      const typeArea = document.querySelector("#TipoArea");
      if (!typeArea) {
        return {state: "portal_error", message: "O tipo da certidão do TJGO não foi encontrado."};
      }
      common.setNativeValue(typeArea, "1");
      if (typeArea.value !== "1") {
        return {state: "portal_error", message: "Não foi possível selecionar a certidão cível do TJGO."};
      }
      common.trace(item, "option-verified", {field: "tjgo-civil", status: "confirmed"});
      const county = document.querySelector("#Comarca");
      if (county && common.elementState(county).visible) {
        await common.fillAndVerify(
          () => document.querySelector("#Comarca"),
          "",
          {field: "tjgo-county", normalize: "text", item},
        );
      }
    } else {
      await common.checkAndVerify(
        () => document.querySelector('[name="TipoArea"][value="1"]'),
        true,
        {field: "tjgo-civil", item},
      );
    }
    installDownloadInterceptor(fields.document.form || form, item);
    return {
      state: "waiting_user",
      message: "Conclua a verificação de segurança e clique em Gerar Certidão.",
    };
  }

  common.register(prepare);
})();
