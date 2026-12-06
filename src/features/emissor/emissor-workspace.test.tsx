import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Application } from "../../application";
import { EmissorWorkspace } from "./emissor-workspace";

const mocks = vi.hoisted(() => ({ request: vi.fn(), open: vi.fn(), close: vi.fn(), listen: vi.fn(), openPath: vi.fn(), pickFolder: vi.fn(), pickCredentialsBundle: vi.fn(), openPortal: vi.fn() }));
vi.mock("./emissor-api", () => ({ EmissorApi: mocks }));
vi.mock("@tauri-apps/api/event", () => ({ listen: mocks.listen }));
const application: Application = { name: "Emissor TN", version: "0.2.173", iconPath: "/catalog/emissor-tn-icon.png" };
const snapshot = { version: "0.2.172", protocolVersion: 1, baseDir: "T:/Expedientes/2026", extensionConnected: true, credentialsConfigured: true, operation: null, gedPreparation: null };
const holder = { holderType: "PF", name: "Ana Silva", document: "52998224725", motherName: "Maria Silva", birthDate: "1980-06-12" };
const urban = { matricula: "123", propertyType: "urban", owners: [holder], street: "Rua Um", certificateHolder: holder };
const certificates = [{ kind: "FEDERAL", label: "1- CERTIDÃO FEDERAL", number: 1, available: true }];
let eventCallback: (event: { payload: unknown }) => void;

beforeEach(() => {
  vi.clearAllMocks();
  mocks.close.mockResolvedValue(undefined);
  mocks.openPath.mockResolvedValue(undefined);
  mocks.openPortal.mockResolvedValue(undefined);
  mocks.open.mockResolvedValue({ instanceId: "engine-a", version: "0.2.172", snapshot });
  mocks.listen.mockImplementation((_name, callback) => { eventCallback = callback; return Promise.resolve(vi.fn()); });
  mocks.request.mockImplementation(async (command: string) => {
    if (command === "snapshot") return snapshot;
    if (command === "catalog") return { certificates, states: [], defaultBaseDir: snapshot.baseDir };
    if (command === "emission.analyze") return { scope: "urban", properties: [urban], certificates, holderChoices: [], warnings: [] };
    if (command === "order.lookup") return { orderNumber: "20.039", outorgantes: [holder], matriculas: ["123"], properties: [], warnings: [] };
    if (command === "property.lookup") return { ...urban, urbanPreview: { street: "Rua Um" } };
    if (command === "connection.check") return { extensionConnected: true, tri7Connected: true, message: "API Tri7 conectada." };
    if (command === "emission.validate") return { valid: true, scope: "urban", items: [], orderFolder: "T:/Expedientes/2026/Pedido 20.039", certificateFolder: "T:/Expedientes/2026/Pedido 20.039/Certidões" };
    if (command === "emission.start") return { operationId: "em-1" };
    if (command === "emission.ownerReview") return { choices: [] };
    if (command === "operation.finish") return { finished: true };
    if (command === "operation.cancel") return { accepted: true, state: "cancelling" };
    if (command === "ged.reconcile") return { reconciled: true, documents: [] };
    return {};
  });
});

function renderWorkspace(active = true) { return render(<EmissorWorkspace application={application} active={active} onProtectedError={() => false} />); }

describe("EmissorWorkspace", () => {
  it("identifies an extension owned by another session and retries only when requested", async () => {
    const message = "Outra sessão do Emissor está usando a extensão. Feche qualquer outra instância que esteja utilizando a extensão e clique em Tentar novamente.";
    mocks.open.mockRejectedValueOnce({ code: "EXTENSION_IN_USE", message });
    renderWorkspace();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("Extensão em uso por outra sessão")).toBeVisible();
    expect(within(alert).getByText(message)).toBeVisible();
    expect(screen.getByRole("button", { name: "Extensão em uso" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Emitir certidões" })).toBeDisabled();
    expect(mocks.open).toHaveBeenCalledTimes(1);
    await userEvent.click(within(alert).getByRole("button", { name: "Tentar novamente" }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    expect(await screen.findByRole("button", { name: "Extensão conectada" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Emitir certidões" })).toBeEnabled();
    expect(mocks.open).toHaveBeenCalledTimes(2);
  });

  it("keeps unrelated engine failures distinct from extension ownership conflicts", async () => {
    mocks.open.mockRejectedValueOnce({ code: "BRIDGE_CONFLICT", message: "A porta local está indisponível." });
    renderWorkspace();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("Motor local indisponível")).toBeVisible();
    expect(screen.getByRole("button", { name: "Extensão com erro" })).toBeVisible();
    expect(screen.queryByText("Extensão em uso por outra sessão")).not.toBeInTheDocument();
  });

  it("opens Emissor TN directly and returns to its own menu", async () => {
    renderWorkspace();
    expect(await screen.findByRole("heading", { name: "Emissor TN", level: 1 })).toBeVisible();
    await userEvent.click(await screen.findByRole("button", { name: "Emitir certidões" }));
    await userEvent.click(screen.getByRole("button", { name: "Voltar ao menu do Emissor" }));
    expect(await screen.findByRole("button", { name: "Incluir no GED" })).toBeVisible();
  });

  it.each([["Emitir certidões", "Número do pedido"], ["Incluir no GED", "Número do pedido para o GED"]])("blocks letters and pasted symbols in %s without losing the order separator", async (action, label) => {
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: action }));
    const input = screen.getByLabelText(label);
    await user.type(input, "abc20.039xyz");
    expect(input).toHaveValue("20.039");
    await user.clear(input);
    await user.paste("Pedido: 12.345-A / ");
    expect(input).toHaveValue("12.345");
    expect(input).toHaveFocus();
    expect(input).toHaveAttribute("inputmode", "numeric");
    await user.clear(input);
    expect(input).toHaveValue("");
  });

  it("shows the selected certificate folder and keeps it when the picker is cancelled", async () => {
    const user = userEvent.setup();
    const destination = "D:/Certidões";
    const originalRequest = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command, data) => {
      if (command === "settings.setOutputFolder" && data.baseDir === destination) return Promise.resolve({ baseDir: destination });
      return originalRequest(command, data);
    });
    mocks.pickFolder.mockResolvedValueOnce(destination).mockResolvedValueOnce(null);
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Emitir certidões" }));
    expect(screen.getByText(snapshot.baseDir)).toBeVisible();

    const changeFolder = screen.getByRole("button", { name: "Alterar pasta" });
    await user.click(changeFolder);
    expect(await screen.findByText(destination)).toBeVisible();
    expect(screen.queryByText("Ano", { exact: true })).not.toBeInTheDocument();
    await user.click(changeFolder);
    expect(screen.getByText(destination)).toBeVisible();
  });

  it("clears the previous order when returning to the Emissor start screen", async () => {
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Emitir certidões" }));
    await user.type(screen.getByLabelText("Número do pedido"), "20039");
    await user.click(screen.getByRole("button", { name: "Consultar pedido" }));
    await screen.findByText("Matrícula 123");
    await user.click(screen.getByRole("button", { name: "Voltar ao menu do Emissor" }));
    await user.click(screen.getByRole("button", { name: "Emitir certidões" }));
    expect(screen.getByLabelText("Número do pedido")).toHaveValue("");
    expect(screen.queryByText("Ana Silva")).not.toBeInTheDocument();
    expect(screen.queryByText("Matrícula 123")).not.toBeInTheDocument();
  });

  it("clears the GED order and folder before starting a different workflow", async () => {
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Incluir no GED" }));
    await user.type(screen.getByLabelText("Número do pedido para o GED"), "20039");
    expect(screen.getByLabelText("Pasta do pedido")).toHaveValue("T:/Expedientes/2026/Pedido 20.039");
    await user.click(screen.getByRole("button", { name: "Voltar ao menu do Emissor" }));
    await user.click(screen.getByRole("button", { name: "Incluir no GED" }));
    expect(screen.getByLabelText("Número do pedido para o GED")).toHaveValue("");
    expect(screen.getByLabelText("Pasta do pedido")).toHaveValue("");
  });

  it("updates live states without moving completed or skipped certificates to the bottom", async () => {
    const first = { id: "first", holder, kind: "FEDERAL", status: "Aguardando", message: "" };
    const second = { id: "second", holder: { ...holder, name: "Bruna Silva" }, kind: "LABOR", status: "Aguardando", message: "" };
    mocks.open.mockResolvedValue({ instanceId: "engine-a", snapshot: { ...snapshot, operation: { operationId: "op-1", kind: "emission", state: "running", results: [first, second] } } });
    renderWorkspace();
    await screen.findByText("Emissão em andamento");
    for (const result of [{ ...first, status: "Aguardando usuário/CAPTCHA", message: "Confira os dados" }, { ...first, status: "Concluída", message: "PDF salvo" }, { ...second, status: "Pulada", message: "Pulada pelo usuário" }]) {
      await act(async () => eventCallback({ payload: { protocolVersion: 1, type: "event", instanceId: "engine-a", event: "emission.progress", data: { operationId: "op-1", result } } }));
    }
    const rows = within(screen.getByRole("table", { name: "Certidões da emissão" })).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("Ana Silva");
    expect(rows[0]).toHaveClass("is-completed");
    expect(rows[1]).toHaveTextContent("Bruna Silva");
    expect(rows[1]).toHaveClass("is-warning");
    expect(within(rows[0]).getByText("PDF salvo")).toBeVisible();
  });

  it("does not revive a finalized order from a late operation event", async () => {
    const operation = { operationId: "finished", kind: "emission", state: "completed", orderNumber: "20.039", results: [] };
    mocks.open.mockResolvedValue({ instanceId: "engine-a", snapshot: { ...snapshot, operation } });
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Voltar ao menu do Emissor" }));
    await screen.findByText("Como deseja começar?");
    await act(async () => eventCallback({ payload: { protocolVersion: 1, type: "event", instanceId: "engine-a", event: "operation.completed", data: operation } }));
    expect(screen.getByText("Como deseja começar?")).toBeVisible();
    expect(screen.queryByText("Emissão concluída")).not.toBeInTheDocument();
  });
  it("checks connections automatically and removes the old toolbar actions", async () => {
    renderWorkspace();
    expect(await screen.findByRole("button", { name: "API Tri7 conectada" })).toHaveClass("is-connected");
    expect(screen.getByRole("button", { name: "Extensão conectada" })).toHaveClass("is-connected");
    expect(mocks.request.mock.calls.filter(([command]) => command === "connection.check")).toHaveLength(1);
    for (const name of ["Verificar conexões", "Credenciais Tri7", "Configurar extensão"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    expect(screen.queryByText("API Tri7 conectada.")).not.toBeInTheDocument();
  });

  it("marks disconnected services as errors instead of presenting successful authentication", async () => {
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => command === "connection.check" ? Promise.resolve({ extensionConnected: false, tri7Connected: false, message: "Falha na autenticação." }) : base(command, payload));
    renderWorkspace();
    expect(await screen.findByRole("button", { name: "API Tri7 com erro" })).toHaveClass("is-error");
    expect(screen.getByRole("button", { name: "Extensão com erro" })).toHaveClass("is-error");
    expect(screen.getByRole("button", { name: "API Tri7 com erro" })).toHaveAttribute("title", expect.stringContaining("Falha na autenticação."));
  });

  it("keeps the Emissor usable if its API connection check fails", async () => {
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => command === "connection.check" ? Promise.reject({ message: "Sem conexão" }) : base(command, payload));
    renderWorkspace();
    expect(await screen.findByRole("button", { name: "API Tri7 com erro" })).toHaveClass("is-error");
    expect(screen.getByRole("button", { name: "Emitir certidões" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Extensão conectada" })).toHaveClass("is-connected");
  });

  it("configures the extension without adding a folder or manual copy controls to the screen", async () => {
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => command === "extension.setup" ? Promise.resolve({ extensionDir: "C:/Emissor/extensao" }) : base(command, payload));
    renderWorkspace();
    await screen.findByRole("button", { name: "API Tri7 conectada" });
    fireEvent.contextMenu(screen.getByRole("button", { name: "Extensão conectada" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Configurar extensão" }));
    expect(mocks.request).toHaveBeenCalledWith("extension.setup", {});
    expect(screen.queryByText("C:/Emissor/extensao")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copiar caminho" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Abrir pasta da extensão" })).not.toBeInTheDocument();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("rechecks when reopening a preserved Emissor without restarting its engine", async () => {
    const view = renderWorkspace();
    await screen.findByRole("button", { name: "API Tri7 conectada" });
    view.rerender(<EmissorWorkspace application={application} active={false} onProtectedError={() => false} />);
    view.rerender(<EmissorWorkspace application={application} active onProtectedError={() => false} />);
    await waitFor(() => expect(mocks.request.mock.calls.filter(([command]) => command === "connection.check")).toHaveLength(2));
    expect(mocks.open).toHaveBeenCalledTimes(1);
  });

  it("does not overwrite a newer extension event with an older health response", async () => {
    let finish!: (value: unknown) => void;
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => command === "connection.check" ? new Promise(resolve => { finish = resolve; }) : base(command, payload));
    renderWorkspace();
    await waitFor(() => expect(finish).toBeDefined());
    await act(async () => eventCallback({ payload: { protocolVersion: 1, type: "event", instanceId: "engine-a", event: "connection.changed", data: { extensionConnected: false } } }));
    await act(async () => finish({ extensionConnected: true, tri7Connected: true, message: "Conectada" }));
    expect(screen.getByRole("button", { name: "Extensão com erro" })).toHaveClass("is-error");
    expect(screen.getByRole("button", { name: "API Tri7 conectada" })).toHaveClass("is-connected");
  });

  it("allows issuance without a linked property and excludes all property certificates from validation and execution", async () => {
    const user = userEvent.setup();
    const base = mocks.request.getMockImplementation()!;
    const propertyCertificates = [
      { kind: "MUNICIPAL_PROPERTY", label: "6- CERTIDÃO DE DÉBITO IMÓVEL", number: 6, available: true },
      { kind: "RURAL_ITR", label: "9- CERTIDÃO DE IMÓVEL RURAL (ITR)", number: 9, available: true },
      { kind: "RURAL_CCIR", label: "10- CERTIFICADO DE CADASTRO DO IMÓVEL RURAL (CCIR)", number: 10, available: true },
    ];
    const municipalContributor = { kind: "MUNICIPAL_CONTRIBUTOR", label: "7- CERTIDÃO DE DÉBITO CONTRIBUINTE", number: 7, available: true };
    mocks.request.mockImplementation(async (command: string, payload?: Record<string, unknown>) => {
      if (command === "catalog") return { certificates: [...certificates, municipalContributor, ...propertyCertificates] };
      if (command === "order.lookup") return { orderNumber: "20.039", outorgantes: [holder], matriculas: [], properties: [], warnings: [] };
      if (command === "emission.analyze") return { scope: "urban", properties: [], certificates: [...certificates, propertyCertificates[0], municipalContributor], holderChoices: [], warnings: [] };
      return base(command, payload);
    });
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Emitir certidões" }));
    await user.type(screen.getByLabelText("Número do pedido"), "20039");
    await user.click(screen.getByRole("button", { name: "Consultar pedido" }));
    expect(await screen.findByText(/Nenhum imóvel foi identificado no pedido/)).toBeVisible();
    expect(mocks.request.mock.calls.some(([command]) => command === "property.lookup")).toBe(false);
    await waitFor(() => expect(screen.getByRole("button", { name: "Próximo ›" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Próximo ›" }));
    for (const { label } of propertyCertificates) {
      const checkbox = screen.getByRole("checkbox", { name: new RegExp(label.split(" (")[0]) });
      expect(checkbox).toBeDisabled();
      expect(checkbox).not.toBeChecked();
    }
    expect(screen.getByRole("checkbox", { name: /DÉBITO CONTRIBUINTE/ })).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Revisar emissão" }));
    await user.click(await screen.findByRole("button", { name: "Iniciar emissão" }));
    for (const command of ["emission.validate", "emission.start"]) {
      expect(mocks.request).toHaveBeenCalledWith(command, expect.objectContaining({
        certificates: ["FEDERAL", "MUNICIPAL_CONTRIBUTOR"], properties: [], failedMatriculas: [],
      }));
    }
  });

  it.each([false, true])("allows personal certificates after property lookup failures (all failed: %s), preserving classified properties", async allFailed => {
    const user = userEvent.setup();
    const base = mocks.request.getMockImplementation()!;
    const municipal = { kind: "MUNICIPAL_PROPERTY", label: "6- CERTIDÃO DE DÉBITO IMÓVEL", number: 6 };
    mocks.request.mockImplementation(async (command: string, payload?: Record<string, unknown>) => {
      if (command === "order.lookup") return { orderNumber: "20.039", outorgantes: [holder], matriculas: ["123", "456"], properties: [], warnings: [] };
      if (command === "property.lookup") {
        if (allFailed || payload?.matricula === "456") throw { code: "NOT_FOUND", message: "Matrícula não localizada na API." };
        return { ...urban, urbanPreview: { street: "Rua Um" } };
      }
      if (command === "emission.analyze") {
        const classified: Record<string, unknown>[] = (payload?.properties as Record<string, unknown>[]).map(property => ({ ...property, certificateHolder: holder }));
        return { scope: "urban", properties: classified, certificates: [...certificates, { ...municipal, available: classified.length > 0 }], holderChoices: classified.map(property => ({ matricula: property.matricula, candidates: [holder], selectionRequired: false })), warnings: [] };
      }
      return base(command, payload);
    });
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Emitir certidões" }));
    await user.type(screen.getByLabelText("Número do pedido"), "20039");
    await user.click(screen.getByRole("button", { name: "Consultar pedido" }));
    await screen.findByText(/Matrícula 456: Matrícula não localizada/);
    await waitFor(() => expect(screen.getByRole("button", { name: "Próximo ›" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Próximo ›" }));
    expect(await screen.findByRole("button", { name: "Revisar emissão" })).toBeVisible();
    expect(screen.getByText(/Você pode avançar.*providencie.*manualmente/)).toBeVisible();
    const propertyCertificate = screen.getByRole("checkbox", { name: /6- CERTIDÃO DE DÉBITO IMÓVEL/ });
    if (allFailed) expect(propertyCertificate).toBeDisabled();
    else expect(propertyCertificate).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Revisar emissão" }));
    await screen.findByText("Revisão antes da emissão");
    expect(mocks.request).toHaveBeenCalledWith("emission.validate", expect.objectContaining({
      certificates: allFailed ? ["FEDERAL"] : ["FEDERAL", "MUNICIPAL_PROPERTY"],
      properties: allFailed ? [] : [expect.objectContaining({ matricula: "123", certificateHolder: holder })],
      failedMatriculas: allFailed ? ["123", "456"] : ["456"],
    }));
  });

  it("keeps continuous typing and the draft when Home hides and reopens the retained workspace", async () => {
    const user = userEvent.setup();
    const { rerender } = renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Emitir certidões" }));
    await user.type(screen.getByLabelText("Número do pedido"), "20039");
    expect(screen.getByLabelText("Número do pedido")).toHaveValue("20039");
    expect(screen.getByLabelText("Número do pedido")).toHaveFocus();
    rerender(<EmissorWorkspace application={application} active={false} onProtectedError={() => false} />);
    rerender(<EmissorWorkspace application={application} active onProtectedError={() => false} />);
    expect(screen.getByLabelText("Número do pedido")).toHaveValue("20039");
    expect(mocks.open).toHaveBeenCalledTimes(1);
    expect(mocks.close).not.toHaveBeenCalled();
  });

  it("discards an order response after the user changes its number", async () => {
    let resolveLookup!: (value: unknown) => void;
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => command === "order.lookup" ? new Promise(resolve => { resolveLookup = resolve; }) : base(command, payload));
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Emitir certidões" }));
    await user.type(screen.getByLabelText("Número do pedido"), "20039");
    await user.click(screen.getByRole("button", { name: "Consultar pedido" }));
    await user.clear(screen.getByLabelText("Número do pedido"));
    await user.type(screen.getByLabelText("Número do pedido"), "20040");
    await act(async () => resolveLookup({ orderNumber: "20.039", outorgantes: [holder], matriculas: [], properties: [], warnings: [] }));
    expect(screen.getByLabelText("Número do pedido")).toHaveValue("20040");
    expect(screen.queryByText("Ana Silva")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Consultar pedido" })).toBeEnabled();
  });

  it("receives progress only for this engine and prevents starting a conflicting workflow", async () => {
    mocks.open.mockResolvedValue({ instanceId: "engine-a", snapshot: { ...snapshot, operation: { operationId: "op-1", kind: "emission", state: "running", orderNumber: "20.039", results: [] } } });
    const user = userEvent.setup();
    renderWorkspace();
    await screen.findByText("Emissão em andamento");
    await act(async () => eventCallback({ payload: { protocolVersion: 1, type: "event", instanceId: "engine-b", event: "operation.completed", data: { operationId: "other", kind: "ged", state: "completed", results: [] } } }));
    expect(screen.getByText("Emissão em andamento")).toBeVisible();
    expect(screen.getByRole("button", { name: "Cancelar emissão" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Incluir no GED" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancelar emissão" }));
    expect(mocks.request).toHaveBeenCalledWith("operation.cancel", { operationId: "op-1" });
  });

  it("keeps a newer engine event when the older open snapshot returns afterward", async () => {
    let resolveOpen!: (value: unknown) => void;
    mocks.open.mockImplementation(() => new Promise(resolve => { resolveOpen = resolve; }));
    renderWorkspace();
    await waitFor(() => expect(mocks.open).toHaveBeenCalled());
    await act(async () => eventCallback({ payload: {
      protocolVersion: 1, type: "event", instanceId: "engine-a", event: "operation.completed",
      data: { operationId: "op-1", revision: 8, kind: "emission", state: "completed", orderNumber: "20.039", results: [] },
    } }));
    await act(async () => resolveOpen({ instanceId: "engine-a", version: "0.2.172", snapshot: {
      ...snapshot, revision: 7,
      operation: { operationId: "op-1", revision: 7, kind: "emission", state: "running", orderNumber: "20.039", results: [] },
    } }));
    expect(await screen.findByText("Emissão concluída")).toBeVisible();
    expect(screen.queryByText("Emissão em andamento")).not.toBeInTheDocument();
  });

  it("requires read-only reconciliation before uncertain GED can be prepared or submitted again", async () => {
    mocks.open.mockResolvedValue({ instanceId: "engine-a", snapshot: { ...snapshot, operation: { operationId: "ged-1", kind: "ged", state: "uncertain", orderNumber: "20.039", orderFolder: "T:/Pedido 20.039", results: [], error: { code: "INTERNAL_ERROR", message: "Conexão interrompida" } } } });
    const user = userEvent.setup();
    renderWorkspace();
    await screen.findByText(/resultado da inclusão precisa ser conferido/i);
    expect(screen.queryByRole("button", { name: "Incluir no GED" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Preparar PDFs para o GED" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Consultar GED para reconciliar" }));
    await waitFor(() => expect(mocks.request).toHaveBeenCalledWith("ged.reconcile", { operationId: "ged-1" }));
    expect(mocks.request).not.toHaveBeenCalledWith("ged.start", expect.anything());
  });

  it("shows the actual GED description, binding, document ID and approval status returned by reconciliation", async () => {
    mocks.open.mockResolvedValue({ instanceId: "engine-a", snapshot: { ...snapshot, operation: { operationId: "ged-1", kind: "ged", state: "uncertain", orderNumber: "20.039", results: [] } } });
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => command === "ged.reconcile" ? Promise.resolve({ reconciled: true, documents: [
      { descricao: "Certidões Ana Silva", gedVinculoId: 85, gedDocumentoId: 275, gedTipoDocumentoId: 11, statusAtual: "APROVADO", dataStatus: "2026-10-28T10:00:00" },
      { description: "Documento de referência", id: "legacy-1", status: "PENDENTE" },
    ] }) : base(command, payload));
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Consultar GED para reconciliar" }));
    expect(await screen.findByText("Certidões Ana Silva")).toBeVisible();
    const row = screen.getByRole("row", { name: /Certidões Ana Silva/ });
    expect(within(row).getByRole("cell", { name: "85" })).toBeVisible();
    expect(within(row).getByRole("cell", { name: "275" })).toBeVisible();
    expect(within(row).getByRole("cell", { name: "APROVADO" })).toBeVisible();
    expect(screen.getByText("Documento de referência")).toBeVisible();
    expect(screen.getByText("legacy-1")).toBeVisible();
    expect(screen.getByText("PENDENTE")).toBeVisible();
    expect(mocks.request).not.toHaveBeenCalledWith("ged.start", expect.anything());
  });

  it("validates the backend draft before emission and requires explicit confirmation to remove owner copies", async () => {
    const user = userEvent.setup();
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => {
      if (command === "emission.ownerReview") return Promise.resolve({ choices: [{ matricula: "123", label: "6- Certidão do imóvel", choices: [{ holder, paths: ["T:/Certidões/Ana/6.pdf"] }, { holder: { ...holder, name: "João", document: "11144477735" }, paths: ["T:/Certidões/João/6.pdf"] }] }] });
      if (command === "emission.chooseOwners") return Promise.resolve({ removed: 1, failures: 0 });
      return base(command, payload);
    });
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Emitir certidões" }));
    await user.type(screen.getByLabelText("Número do pedido"), "20039");
    await user.click(screen.getByRole("button", { name: "Consultar pedido" }));
    expect(await screen.findByText("Ana Silva")).toBeVisible();
    await waitFor(() => expect(screen.getByRole("button", { name: "Próximo ›" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Próximo ›" }));
    await user.click(screen.getByRole("button", { name: "Revisar emissão" }));
    expect(await screen.findByText("Revisão antes da emissão")).toBeVisible();
    expect(mocks.request).toHaveBeenCalledWith("emission.validate", expect.objectContaining({ orderNumber: "20.039", sellers: [holder], properties: [urban], certificates: ["FEDERAL"] }));
    expect(mocks.request).not.toHaveBeenCalledWith("emission.start", expect.anything());
    await user.click(screen.getByRole("button", { name: "Iniciar emissão" }));
    await screen.findByText("Emissão em andamento");
    await act(async () => eventCallback({ payload: { protocolVersion: 1, type: "event", instanceId: "engine-a", event: "operation.completed", data: { operationId: "em-1", kind: "emission", state: "completed", orderNumber: "20.039", results: [] } } }));
    await screen.findByRole("dialog", { name: "Revisão das versões por proprietário" });
    expect(screen.getByRole("combobox", { name: "Versão da matrícula 123" })).toHaveValue(holder.document);
    expect(screen.getByRole("button", { name: "Manter selecionadas e remover outras" })).toBeDisabled();
    expect(mocks.request).not.toHaveBeenCalledWith("emission.chooseOwners", expect.anything());
    await user.click(screen.getByRole("checkbox", { name: /confirmo a remoção/i }));
    await user.click(screen.getByRole("button", { name: "Manter selecionadas e remover outras" }));
    expect(mocks.request).toHaveBeenCalledWith("emission.chooseOwners", { operationId: "em-1", selections: [{ matricula: "123", document: holder.document }], confirmRemoval: true });
  });

  it("prepares GED PDFs for preview before the explicit upload action", async () => {
    const user = userEvent.setup();
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => {
      if (command === "ged.prepare") return Promise.resolve({ preparationId: "prep-1", orderNumber: "20.039", orderFolder: "T:/Pedido 20.039", documents: [{ id: "doc-1", sellerName: "Ana Silva", description: "Certidões consolidadas", pdfPath: "T:/Pedido 20.039/GED/Ana.pdf", pageCount: 4, warnings: ["PDF com erro de emissão incluído"], sellerFolder: "T:/Pedido 20.039/Certidões/Ana" }], warnings: [] });
      if (command === "ged.start") return Promise.resolve({ operationId: "ged-1" });
      return base(command, payload);
    });
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Incluir no GED" }));
    await user.type(screen.getByLabelText("Número do pedido para o GED"), "20039");
    await user.click(screen.getByRole("button", { name: "Preparar PDFs para o GED" }));
    expect(await screen.findByText("PDF com erro de emissão incluído")).toBeVisible();
    expect(mocks.request).not.toHaveBeenCalledWith("ged.start", expect.anything());
    await user.click(screen.getByRole("button", { name: "Abrir PDF consolidado" }));
    expect(mocks.openPath).toHaveBeenCalledWith("T:/Pedido 20.039/GED/Ana.pdf");
    await user.click(screen.getByRole("button", { name: "Incluir no GED" }));
    expect(mocks.request).toHaveBeenCalledWith("ged.start", { preparationId: "prep-1" });
    expect(await screen.findByText("Inclusão no GED em andamento")).toBeVisible();
  });

  it.each([["20039", "20.039"], ["1234567", "1.234.567"]])("formats the derived GED folder for raw order %s without changing typing or an explicitly selected folder", async (rawOrder, formattedOrder) => {
    const user = userEvent.setup();
    mocks.pickFolder.mockResolvedValue("T:/Arquivo/Pedido 99.001");
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Incluir no GED" }));
    await user.type(screen.getByLabelText("Número do pedido para o GED"), rawOrder);
    expect(screen.getByLabelText("Número do pedido para o GED")).toHaveValue(rawOrder);
    expect(screen.getByLabelText("Número do pedido para o GED")).toHaveFocus();
    expect(screen.getByLabelText("Pasta do pedido")).toHaveValue(`${snapshot.baseDir}/Pedido ${formattedOrder}`);
    await user.clear(screen.getByLabelText("Número do pedido para o GED"));
    expect(screen.getByLabelText("Pasta do pedido")).toHaveValue(snapshot.baseDir);
    await user.click(screen.getByRole("button", { name: "Escolher pasta" }));
    expect(screen.getByLabelText("Número do pedido para o GED")).toHaveValue("99.001");
    await user.clear(screen.getByLabelText("Número do pedido para o GED"));
    await user.type(screen.getByLabelText("Número do pedido para o GED"), rawOrder);
    expect(screen.getByLabelText("Pasta do pedido")).toHaveValue("T:/Arquivo/Pedido 99.001");
  });

  it("loads the order properties automatically without manual matrícula controls", async () => {
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Emitir certidões" }));
    await user.type(screen.getByLabelText("Número do pedido"), "20039");
    await user.click(screen.getByRole("button", { name: "Consultar pedido" }));
    expect(await screen.findByText("Matrícula 123")).toBeVisible();
    expect(mocks.request).toHaveBeenCalledWith("property.lookup", { matricula: "123" });
    expect(mocks.request.mock.calls.filter(([command]) => command === "property.lookup")).toHaveLength(1);
    expect(screen.queryByLabelText("Número da matrícula")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Buscar matrícula" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reconsultar matrículas" })).not.toBeInTheDocument();
  });

  it("opens Tri7 credentials directly and closes with Concluir", async () => {
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => {
      if (command === "credentials.status") return Promise.resolve({ configured: true, baseUrl: "https://previous.example.test", username: "prior" });
      return base(command, payload);
    });
    const user = userEvent.setup();
    renderWorkspace();
    fireEvent.contextMenu(await screen.findByRole("button", { name: "API Tri7 conectada" }));
    await user.click(screen.getByRole("menuitem", { name: "Credenciais Tri7" }));
    const dialog = await screen.findByRole("dialog", { name: "Credenciais Tri7" });
    expect(within(dialog).getByLabelText("Servidor da API Tri7")).toHaveValue("https://previous.example.test");
    expect(within(dialog).getByLabelText("Senha da API")).toHaveValue("");
    expect(within(dialog).queryByLabelText("Senha de acesso às configurações")).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Fechar e bloquear acesso" })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Concluir" }));
    expect(screen.queryByRole("dialog", { name: "Credenciais Tri7" })).not.toBeInTheDocument();
  });

  it("asks for the encrypted file password only after choosing a credentials file", async () => {
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => {
      if (command === "credentials.status") return Promise.resolve({ configured: false });
      if (command === "credentials.import") return Promise.resolve({ configured: true, baseUrl: "https://other.example.test", username: "from-file" });
      return base(command, payload);
    });
    mocks.pickCredentialsBundle.mockResolvedValueOnce("C:/test/example.tri7cred");
    const user = userEvent.setup();
    renderWorkspace();
    fireEvent.contextMenu(await screen.findByRole("button", { name: "API Tri7 conectada" }));
    await user.click(screen.getByRole("menuitem", { name: "Credenciais Tri7" }));
    const dialog = await screen.findByRole("dialog", { name: "Credenciais Tri7" });
    expect(within(dialog).queryByLabelText("Senha do arquivo de credenciais")).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Importar credenciais…" }));
    await user.type(await within(dialog).findByLabelText("Senha do arquivo de credenciais"), "fixture-password");
    await user.click(within(dialog).getByRole("button", { name: "Importar arquivo" }));
    expect(await within(dialog).findByDisplayValue("from-file")).toBeVisible();
    expect(within(dialog).queryByLabelText("Senha do arquivo de credenciais")).not.toBeInTheDocument();
  });

  it("lets the user change the Tri7 server with new credentials", async () => {
    const base = mocks.request.getMockImplementation()!;
    const current = { configured: true, baseUrl: "https://previous.example.test", username: "prior" };
    mocks.request.mockImplementation((command: string, payload?: unknown) => {
      if (command === "credentials.status") return Promise.resolve(current);
      if (command === "credentials.save") return Promise.resolve({ ...current, ...(payload as object) });
      return base(command, payload);
    });
    const user = userEvent.setup();
    renderWorkspace();
    fireEvent.contextMenu(await screen.findByRole("button", { name: "API Tri7 conectada" }));
    await user.click(screen.getByRole("menuitem", { name: "Credenciais Tri7" }));
    const dialog = await screen.findByRole("dialog", { name: "Credenciais Tri7" });
    const server = within(dialog).getByLabelText("Servidor da API Tri7");
    expect(server).toHaveValue(current.baseUrl);
    expect(within(dialog).getByLabelText("Senha da API")).toHaveValue("");
    await user.clear(server);
    await user.type(server, "https://other.example.test");
    await user.type(within(dialog).getByLabelText("Senha da API"), "fixture-password");
    await user.click(within(dialog).getByRole("button", { name: "Salvar credenciais da API" }));
    await waitFor(() => expect(mocks.request).toHaveBeenCalledWith("credentials.save", {
      baseUrl: "https://other.example.test", username: "prior", password: "fixture-password",
    }));
  });

  it("does not close the engine during StrictMode remount or component teardown", async () => {
    const view = render(<StrictMode><EmissorWorkspace application={application} active onProtectedError={() => false} /></StrictMode>);
    await screen.findByRole("button", { name: "Emitir certidões" });
    view.unmount();
    expect(mocks.close).not.toHaveBeenCalled();
  });

  it("keeps a completed emission terminal when cancel response arrives after completion", async () => {
    mocks.open.mockResolvedValue({ instanceId: "engine-a", snapshot: { ...snapshot, operation: { operationId: "op-1", kind: "emission", state: "running", results: [] } } });
    let resolveCancel!: (value: unknown) => void;
    const base = mocks.request.getMockImplementation()!;
    mocks.request.mockImplementation((command: string, payload?: unknown) => command === "operation.cancel" ? new Promise(resolve => { resolveCancel = resolve; }) : base(command, payload));
    const user = userEvent.setup();
    renderWorkspace();
    await user.click(await screen.findByRole("button", { name: "Cancelar emissão" }));
    await act(async () => eventCallback({ payload: { protocolVersion: 1, type: "event", instanceId: "engine-a", event: "operation.completed", data: { operationId: "op-1", kind: "emission", state: "completed", results: [] } } }));
    await act(async () => resolveCancel({ accepted: true, state: "cancelling" }));
    expect(screen.getByText("Emissão concluída")).toBeVisible();
    expect(screen.queryByText("Parando a emissão…")).not.toBeInTheDocument();
  });

  it("preserves output access after a crashed emission and can finish after restarting an empty engine", async () => {
    const operation = { operationId: "op-1", kind: "emission", state: "running", orderNumber: "20.039", orderFolder: "T:/Pedido 20.039", results: [{ id: "1", holder, kind: "FEDERAL", status: "Concluída", message: "", pdfPath: "T:/Pedido 20.039/Ana/1.pdf" }] };
    mocks.open.mockResolvedValueOnce({ instanceId: "engine-a", snapshot: { ...snapshot, operation } }).mockResolvedValue({ instanceId: "engine-new", snapshot });
    const user = userEvent.setup();
    renderWorkspace();
    await screen.findByText("Emissão em andamento");
    await act(async () => eventCallback({ payload: { protocolVersion: 1, type: "event", instanceId: "engine-a", event: "engine.failed", data: { code: "ENGINE_EXITED", message: "Motor interrompido" } } }));
    await user.click(screen.getByRole("button", { name: "Reiniciar motor local" }));
    expect(await screen.findByText(/O motor foi reiniciado/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Abrir PDF" }));
    expect(mocks.openPath).toHaveBeenCalledWith("T:/Pedido 20.039/Ana/1.pdf");
    await user.click(screen.getByRole("button", { name: "Finalizar emissão" }));
    expect(await screen.findByText("Como deseja começar?")).toBeVisible();
    expect(mocks.request).not.toHaveBeenCalledWith("operation.finish", { operationId: "op-1" });
    expect(mocks.request).not.toHaveBeenCalledWith("emission.start", expect.anything());
  });
});
