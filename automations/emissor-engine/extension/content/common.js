(() => {
  if (globalThis.CertificateCommon) return;

  const preparationsByItem = new Map();

  function setNativeValue(element, value) {
    if (!element) throw new Error("Campo obrigatório não encontrado");
    const descriptor = Object.getOwnPropertyDescriptor(element.constructor.prototype, "value");
    if (descriptor?.set) descriptor.set.call(element, value);
    else element.value = value;
    element.dispatchEvent(new Event("input", {bubbles: true}));
    element.dispatchEvent(new Event("change", {bubbles: true}));
    element.dispatchEvent(new Event("blur", {bubbles: true}));
  }

  function setChecked(element, checked) {
    if (!element) throw new Error("Opção obrigatória não encontrada");
    const descriptor = Object.getOwnPropertyDescriptor(element.constructor.prototype, "checked");
    if (descriptor?.set) descriptor.set.call(element, checked);
    else element.checked = checked;
    element.dispatchEvent(new Event("input", {bubbles: true}));
    element.dispatchEvent(new Event("change", {bubbles: true}));
  }

  function visible(element) {
    if (!element?.isConnected) return false;
    const style = globalThis.getComputedStyle?.(element);
    if (style?.display === "none" || style?.visibility === "hidden") return false;
    return Boolean(element.offsetWidth || element.offsetHeight || element.getClientRects().length);
  }

  function elementState(element) {
    return {
      connected: Boolean(element?.isConnected),
      visible: visible(element),
      disabled: Boolean(element?.disabled),
      readOnly: Boolean(element?.readOnly),
    };
  }

  function editable(element) {
    const state = elementState(element);
    return state.connected && state.visible && !state.disabled && !state.readOnly;
  }

  function hasSecurityChallenge({visibleOnly = false} = {}) {
    const markers = document.querySelectorAll(
      '[data-sitekey], [class*="captcha" i], [id*="captcha" i], '
      + '[name*="captcha" i], iframe[src*="captcha" i], iframe[src*="challenges.cloudflare.com" i]',
    );
    return visibleOnly ? [...markers].some(visible) : markers.length > 0;
  }

  function findKnownSubmit(form, label, fieldNames, challengeOptions) {
    if (
      !form
      || form.matches(":invalid")
      || form.querySelector('[contenteditable="true"]')
      || hasSecurityChallenge(challengeOptions)
    ) return null;

    const controls = [...form.elements];
    const unexpectedField = controls.some((element) => (
      element.matches('input:not([type="hidden"]), select, textarea')
      && !["button", "reset", "submit"].includes(element.type)
      && editable(element)
      && !fieldNames.includes(element.name)
    ));
    if (unexpectedField) return null;

    const candidates = controls.filter((element) => (
      element.matches("button, input")
      && element.type === "submit"
      && visible(element)
      && (element.getAttribute("aria-label")
        || (element.tagName === "INPUT" ? element.value : element.textContent) || "")
        .replace(/\s+/g, " ").trim() === label
    ));
    const [button] = candidates;
    return candidates.length === 1
      && !button.matches(':disabled, [aria-disabled="true"]')
      && !button.closest('[inert], [hidden], [aria-hidden="true"]')
      && !["formaction", "formmethod", "formtarget", "formnovalidate"]
        .some((attribute) => button.hasAttribute(attribute))
      ? button : null;
  }

  async function submitWhenAuthorized(item, findButton, manualMessage, activate = (button) => button.click()) {
    const button = findButton();
    const runtime = globalThis.chrome?.runtime;
    if (!button || !runtime?.sendMessage) {
      trace(item, "automatic-submit-unavailable", {reason: button ? "extension-runtime" : "portal-form"});
      return false;
    }
    const form = button.form;
    let submitted = false;
    const trackSubmit = () => { submitted = true; };
    form.addEventListener("submit", trackSubmit, {capture: true, once: true});
    try {
      const response = await runtime.sendMessage({
        type: "authorize-automatic-submission",
        item_id: item.item_id,
      });
      if (!response?.accepted || submitted || findButton() !== button) {
        form.removeEventListener("submit", trackSubmit, true);
        trace(item, "automatic-submit-cancelled", {reason: response?.accepted ? "form-changed" : "not-authorized"});
        return false;
      }
    } catch (_error) {
      form.removeEventListener("submit", trackSubmit, true);
      trace(item, "automatic-submit-cancelled", {reason: "extension-runtime"});
      return false;
    }

    // Let the preparation reply reach the extension before a native form navigation.
    setTimeout(() => {
      form.removeEventListener("submit", trackSubmit, true);
      if (submitted) return;
      if (findButton() === button) {
        trace(item, "automatic-submit-clicked");
        activate(button);
      } else {
        notify(item.item_id, "waiting_user", manualMessage);
      }
    }, 50);
    return true;
  }

  function waitForCondition(read, predicate = Boolean, options = {}) {
    const timeoutMs = options.timeoutMs ?? 20000;
    const stableChecks = Math.max(1, options.stableChecks ?? 1);
    return new Promise((resolve, reject) => {
      let finished = false;
      let observer = null;
      let animationFrame = null;
      let timer = null;
      let consecutiveMatches = 0;
      let lastError = null;

      const finish = (callback, value) => {
        if (finished) return;
        finished = true;
        observer?.disconnect();
        if (animationFrame !== null) cancelAnimationFrame(animationFrame);
        if (timer !== null) clearTimeout(timer);
        callback(value);
      };
      const inspect = () => {
        if (finished) return;
        try {
          const value = read();
          if (predicate(value)) {
            consecutiveMatches += 1;
            if (consecutiveMatches >= stableChecks) finish(resolve, value);
          } else {
            consecutiveMatches = 0;
          }
        } catch (error) {
          lastError = error;
          consecutiveMatches = 0;
        }
      };
      const inspectOnFrame = () => {
        inspect();
        if (!finished) animationFrame = requestAnimationFrame(inspectOnFrame);
      };

      observer = new MutationObserver(inspect);
      observer.observe(document.documentElement, {
        childList: true,
        subtree: true,
        attributes: true,
      });
      timer = setTimeout(() => {
        finish(reject, lastError || new Error(options.error || "Condição da página não atendida."));
      }, timeoutMs);
      inspect();
      if (!finished) animationFrame = requestAnimationFrame(inspectOnFrame);
    });
  }

  function waitForEditable(find, options = {}) {
    return waitForCondition(
      () => find(),
      (element) => editable(element),
      {
        ...options,
        error: options.error || "Campo editável não encontrado.",
      },
    );
  }

  function normalizer(option) {
    if (typeof option === "function") return option;
    if (option === "digits") return (value) => String(value || "").replace(/\D/g, "");
    if (option === "text") {
      return (value) => String(value || "").replace(/\s+/g, " ").trim();
    }
    return (value) => String(value ?? "");
  }

  async function fillAndVerify(find, expected, options = {}) {
    const normalize = normalizer(options.normalize);
    const wanted = normalize(expected);
    const result = await waitForCondition(
      () => {
        const candidate = find();
        if (editable(candidate) && normalize(candidate.value) !== wanted) {
          setNativeValue(candidate, expected);
        }
        const current = find();
        return {
          element: current,
          verified: editable(current) && normalize(current.value) === wanted,
        };
      },
      (value) => value.verified,
      {
        timeoutMs: options.timeoutMs,
        stableChecks: options.stableChecks ?? 3,
        error: options.error || `O campo ${options.field || "obrigatório"} não permaneceu preenchido.`,
      },
    );
    trace(options.item, "field-verified", {
      field: options.field || "obrigatório",
      expectedLength: wanted.length,
      status: "confirmed",
    });
    return result.element;
  }

  async function typeDigitsAndVerify(find, expected, options = {}) {
    const wanted = normalizer("digits")(expected);
    const element = await waitForEditable(find, {
      timeoutMs: options.timeoutMs,
      error: options.error || `O campo ${options.field || "obrigatório"} não foi encontrado.`,
    });
    const descriptor = Object.getOwnPropertyDescriptor(element.constructor.prototype, "value");
    const write = (target, value) => {
      if (descriptor?.set) descriptor.set.call(target, value);
      else target.value = value;
    };

    element.focus();
    write(element, "");
    for (let index = 0; index < wanted.length; index += 1) {
      const current = find();
      if (!editable(current)) {
        throw new Error(options.error || `O campo ${options.field || "obrigatório"} foi removido.`);
      }
      const digit = wanted[index];
      const keyOptions = {
        bubbles: true,
        cancelable: true,
        key: digit,
        code: `Digit${digit}`,
      };
      current.dispatchEvent(new KeyboardEvent("keydown", keyOptions));
      current.dispatchEvent(new KeyboardEvent("keypress", keyOptions));
      const beforeInput = typeof InputEvent === "function"
        ? new InputEvent("beforeinput", {
          bubbles: true,
          cancelable: true,
          data: digit,
          inputType: "insertText",
        })
        : new Event("beforeinput", {bubbles: true, cancelable: true});
      if (!current.dispatchEvent(beforeInput)) {
        throw new Error(options.error || `O campo ${options.field || "obrigatório"} recusou a digitação.`);
      }
      write(current, wanted.slice(0, index + 1));
      const event = typeof InputEvent === "function"
        ? new InputEvent("input", {
          bubbles: true,
          data: digit,
          inputType: "insertText",
        })
        : new Event("input", {bubbles: true});
      current.dispatchEvent(event);
      if (typeof current.setSelectionRange === "function") {
        current.setSelectionRange(current.value.length, current.value.length);
      }
      current.dispatchEvent(new KeyboardEvent("keyup", keyOptions));
    }

    const completed = find();
    completed.dispatchEvent(new Event("change", {bubbles: true}));
    completed.blur();
    const result = await waitForCondition(
      () => {
        const current = find();
        return {
          element: current,
          verified: editable(current)
            && normalizer("digits")(current.value) === wanted,
        };
      },
      (value) => value.verified,
      {
        timeoutMs: options.timeoutMs,
        stableChecks: options.stableChecks ?? 3,
        error: options.error
          || `O campo ${options.field || "obrigatório"} não permaneceu preenchido.`,
      },
    );
    trace(options.item, "field-verified", {
      field: options.field || "obrigatório",
      expectedLength: wanted.length,
      status: "confirmed",
    });
    return result.element;
  }

  async function checkAndVerify(find, expected = true, options = {}) {
    const result = await waitForCondition(
      () => {
        const candidate = find();
        if (editable(candidate) && candidate.checked !== expected) {
          setChecked(candidate, expected);
        }
        const current = find();
        return {
          element: current,
          verified: editable(current) && current.checked === expected,
        };
      },
      (value) => value.verified,
      {
        timeoutMs: options.timeoutMs,
        stableChecks: options.stableChecks ?? 2,
        error: options.error || `A opção ${options.field || "obrigatória"} não permaneceu selecionada.`,
      },
    );
    trace(options.item, "option-verified", {
      field: options.field || "obrigatória",
      status: "confirmed",
    });
    return result.element;
  }

  const allowedDiagnosticKeys = new Set([
    "candidateCount",
    "connected",
    "disabled",
    "expectedLength",
    "field",
    "readOnly",
    "reason",
    "result",
    "status",
    "visible",
  ]);

  function trace(item, step, details = {}) {
    if (
      location.protocol !== "https:"
      || !item?.item_id
      || typeof chrome === "undefined"
      || !chrome.runtime?.sendMessage
    ) return;
    const safeDetails = {};
    for (const [key, value] of Object.entries(details)) {
      if (!allowedDiagnosticKeys.has(key)) continue;
      if (!["string", "number", "boolean"].includes(typeof value)) continue;
      safeDetails[key] = typeof value === "string" ? value.slice(0, 120) : value;
    }
    const url = `${location.origin}${location.pathname}${location.hash || ""}`;
    try {
      const sending = chrome.runtime.sendMessage({
        type: "content-diagnostic",
        item_id: item.item_id,
        diagnostic: {
          kind: item.kind,
          step: String(step || "unknown").slice(0, 80),
          url,
          details: safeDetails,
        },
      });
      if (sending?.catch) void sending.catch(() => {});
    } catch (_error) {
      // Diagnostics must never interrupt portal preparation.
    }
  }

  function textContains(text) {
    return (document.body?.innerText || "").toLocaleLowerCase("pt-BR")
      .includes(text.toLocaleLowerCase("pt-BR"));
  }

  function waitForValue(find, timeoutMs = 20000) {
    return waitForCondition(find, Boolean, {timeoutMs}).catch(() => null);
  }

  function runPreparation(item) {
    const itemId = String(item?.item_id || "");
    const existing = itemId ? preparationsByItem.get(itemId) : null;
    if (existing) return existing;

    trace(item, "prepare-started");
    const current = Promise.resolve()
      .then(() => globalThis.CertificateFillers.prepare(item))
      .then((result) => {
        trace(item, "prepare-result", {result: result?.state || "invalid"});
        return result;
      })
      .catch((error) => {
        trace(item, "prepare-failed", {reason: error?.name || "error"});
        return {
          state: "portal_error",
          message: "Não foi possível preencher este portal.",
        };
      })
      .finally(() => {
        if (itemId && preparationsByItem.get(itemId) === current) {
          preparationsByItem.delete(itemId);
        }
      });
    if (itemId) preparationsByItem.set(itemId, current);
    return current;
  }

  function register(prepare) {
    globalThis.CertificateFillers = {prepare};
    if (globalThis.__certificateListenerInstalled) return;
    if (typeof chrome !== "undefined" && chrome.runtime?.onMessage) {
      chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
        if (message?.type !== "prepare-item") return false;
        runPreparation(message.item).then(sendResponse);
        return true;
      });
    }
    globalThis.__certificateListenerInstalled = true;
  }

  function notify(itemId, state, message) {
    if (typeof chrome === "undefined" || !chrome.runtime?.sendMessage) return;
    chrome.runtime.sendMessage({type: "content-status", item_id: itemId, state, message});
  }

  globalThis.CertificateCommon = {
    checkAndVerify,
    elementState,
    fillAndVerify,
    findKnownSubmit,
    hasSecurityChallenge,
    notify,
    register,
    setChecked,
    setNativeValue,
    submitWhenAuthorized,
    textContains,
    trace,
    typeDigitsAndVerify,
    waitForCondition,
    waitForEditable,
    waitForValue,
  };
})();
