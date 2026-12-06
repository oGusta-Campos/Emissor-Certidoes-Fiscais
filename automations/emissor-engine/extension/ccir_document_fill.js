function fillCcirDeclarantDocumentInPage(type, digits) {
  const normalizedDigits = String(digits || "").replace(/\D/g, "");
  const isCompany = type === "PJ";
  const inputId = isCompany ? "inputCnpj" : "inputCpf";
  const expectedLength = isCompany ? 14 : 11;
  const radioValue = isCompany ? "PESSOA_JURIDICA" : "PESSOA_FISICA";
  if (!(type === "PF" || isCompany) || normalizedDigits.length !== expectedLength) {
    return {accepted: false, reason: "invalid-document"};
  }

  const panel = document.getElementById("cpfCnpjPanel");
  const radio = document.querySelector(
    `input[name="selectTipoPessoa"][value="${radioValue}"]`,
  );
  const label = [...(panel || document).querySelectorAll("label")]
    .find((candidate) => candidate.htmlFor === inputId);
  const input = document.getElementById(inputId);
  if (
    !panel?.contains(input)
    || !label
    || !radio?.checked
    || !input?.isConnected
    || input.disabled
    || input.readOnly
  ) {
    return {accepted: false, reason: "ccir-field-not-ready"};
  }

  const formatted = isCompany
    ? normalizedDigits.replace(/^(\d{2})(\d)/, "$1.$2")
      .replace(/^(\d{2})\.(\d{3})(\d)/, "$1.$2.$3")
      .replace(/\.(\d{3})(\d)/, ".$1/$2")
      .replace(/(\d{4})(\d)/, "$1-$2")
    : normalizedDigits.replace(/^(\d{3})(\d)/, "$1.$2")
      .replace(/^(\d{3})\.(\d{3})(\d)/, "$1.$2.$3")
      .replace(/\.(\d{3})(\d)/, ".$1-$2");

  const currentInput = () => document.getElementById(inputId);
  const valueMatches = () => String(currentInput()?.value || "").replace(/\D/g, "")
    === normalizedDigits;
  const widget = globalThis.PrimeFaces?.widgets?.[`widget_${inputId}`];
  if (typeof widget?.setValue === "function") {
    try {
      widget.setValue(normalizedDigits);
      const widgetInput = currentInput();
      widgetInput?.dispatchEvent(new Event("input", {bubbles: true}));
      widgetInput?.dispatchEvent(new Event("change", {bubbles: true}));
      widgetInput?.blur();
      if (valueMatches()) return {accepted: true, reason: "primefaces-widget"};
    } catch (_error) {
      // Continue with the standard input setter if the portal widget is stale.
    }
  }

  const fallbackInput = currentInput();
  if (
    !panel.contains(fallbackInput)
    || !fallbackInput?.isConnected
    || fallbackInput.disabled
    || fallbackInput.readOnly
  ) {
    return {accepted: false, reason: "ccir-field-replaced"};
  }

  try {
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )?.set;
    if (setter) setter.call(fallbackInput, formatted);
    else fallbackInput.value = formatted;
    fallbackInput.dispatchEvent(new Event("input", {bubbles: true}));
    fallbackInput.dispatchEvent(new Event("change", {bubbles: true}));
    fallbackInput.blur();
  } catch (_error) {
    return {accepted: false, reason: "native-input-failed"};
  }

  return valueMatches()
    ? {accepted: true, reason: "native-input"}
    : {accepted: false, reason: "ccir-value-not-applied"};
}
