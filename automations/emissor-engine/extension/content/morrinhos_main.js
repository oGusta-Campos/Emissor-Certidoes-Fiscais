(() => {
  if (globalThis.__morrinhosReportSubmitInstalled) return;
  globalThis.__morrinhosReportSubmitInstalled = true;

  const originalSubmit = HTMLFormElement.prototype.submit;

  function hasAllowedReportQuery(url) {
    if (url.search === "") return true;
    const entries = [...url.searchParams.entries()];
    return entries.length === 1
      && entries[0][0] === "timestamp"
      && /^\$?\d+$/.test(entries[0][1]);
  }

  function reportRequest(form) {
    let url;
    try {
      url = new URL(form.action, location.href);
    } catch (_error) {
      return null;
    }
    const isReport = (
      url.protocol === "https:"
      && url.hostname.toLowerCase() === "morrinhos.prodataweb.inf.br"
      && url.pathname === "/sig/jasperservlet"
      && url.port === ""
      && url.username === ""
      && url.password === ""
      && hasAllowedReportQuery(url)
      && url.hash === ""
      && form.method.toUpperCase() === "POST"
      && form.target.toLowerCase() === "_blank"
    );
    if (!isReport) return null;
    return {
      url: url.href,
      method: "POST",
      body: new URLSearchParams(new FormData(form)).toString(),
    };
  }

  function postReport(request) {
    window.postMessage({
      source: "emissor-certidoes-morrinhos",
      type: "report-post",
      request,
    }, "*");
  }

  document.addEventListener("submit", (event) => {
    const request = reportRequest(event.target);
    if (!request) return;
    event.preventDefault();
    postReport(request);
  }, true);

  HTMLFormElement.prototype.submit = function certificateReportSubmit() {
    const request = reportRequest(this);
    if (!request) return originalSubmit.apply(this, arguments);
    postReport(request);
  };
})();
