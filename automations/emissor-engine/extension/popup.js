const statusElement = document.querySelector("#status");
const detailElement = document.querySelector("#detail");

chrome.runtime.sendMessage({type: "status"}, (status) => {
  if (chrome.runtime.lastError || !status?.connected) {
    statusElement.textContent = "Aplicativo não conectado";
    detailElement.textContent = "Abra o Emissor de Certidões para iniciar a integração.";
    return;
  }
  statusElement.textContent = "Aplicativo conectado";
  detailElement.textContent = status.activeKind
    ? `Processando: ${status.activeKind}`
    : "Nenhuma certidão ativa.";
});
