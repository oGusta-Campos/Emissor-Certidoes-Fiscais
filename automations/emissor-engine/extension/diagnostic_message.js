(() => {
  const kinds = new Set([
    "FEDERAL",
    "LABOR",
    "STATE",
    "TJGO_FIRST",
    "TJGO_SECOND",
    "MUNICIPAL_PROPERTY",
    "MUNICIPAL_CONTRIBUTOR",
    "TRF",
    "RURAL_ITR",
    "RURAL_CCIR",
  ]);
  const stringKeys = new Set(["field", "reason", "result", "status"]);
  const booleanKeys = new Set(["connected", "disabled", "readOnly", "visible"]);
  const numberKeys = new Set(["candidateCount", "expectedLength"]);
  const safeToken = /^[a-z0-9_-]{1,120}$/i;

  function portalAddress(value) {
    try {
      const url = new URL(value);
      if (url.protocol !== "https:") return null;
      return `${url.hostname}${url.pathname}${url.hash || ""}`.slice(0, 300);
    } catch (_error) {
      return null;
    }
  }

  function safeDetails(details) {
    const result = {};
    if (!details || typeof details !== "object") return result;
    for (const [key, value] of Object.entries(details)) {
      if (stringKeys.has(key) && typeof value === "string" && safeToken.test(value)) {
        result[key] = value;
      } else if (booleanKeys.has(key) && typeof value === "boolean") {
        result[key] = value;
      } else if (numberKeys.has(key) && Number.isSafeInteger(value) && value >= 0) {
        result[key] = value;
      }
    }
    return result;
  }

  function sanitize(diagnostic, activeKind) {
    if (
      !diagnostic
      || !kinds.has(activeKind)
      || diagnostic.kind !== activeKind
      || typeof diagnostic.step !== "string"
      || !safeToken.test(diagnostic.step)
    ) return null;
    const portal = portalAddress(diagnostic.url);
    if (!portal) return null;
    return JSON.stringify({
      kind: activeKind,
      step: diagnostic.step,
      portal,
      details: safeDetails(diagnostic.details),
    });
  }

  globalThis.DiagnosticMessage = {sanitize};
})();
