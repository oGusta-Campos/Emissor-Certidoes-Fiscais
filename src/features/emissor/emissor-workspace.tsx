import type { ReactNode } from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import type { Application } from "../../application";
import { HubIcon } from "../shell/icons";
import { EmissorApi } from "./emissor-api";
import { ConnectionStatus } from "./emissor-connection-status";
import { trackEmissionOperation } from "./emission-progress-state";
import type { Analysis, Certificate, EmissionInput, EngineEvent, GedProgress, Holder, Kind, Operation, OrderLookup, OwnerReview, Preparation, Property, PropertyLookup, PropertyOutcome, Snapshot, Validation } from "./emissor-types";
import { errorMessage, operationBusy, propertyFromLookup } from "./emissor-types";
import { CertificateOptions, EmissionProgress, Field, GedExecution, GedPreparation, Modal, Notices, OwnerReviewDialog, PeopleProperties, Review } from "./emissor-views";
import "./emissor-workspace.css";

type CredentialsStatus = {
  configured: boolean;
  baseUrl?: string;
  username?: string;
};

type Workflow = "launcher" | "emission" | "ged";
const stages = ["Pedido", "Pessoas e imóveis", "Certidões", "Revisão", "Execução"];
const allKinds: Kind[] = ["FEDERAL", "LABOR", "STATE", "TJGO_FIRST", "TJGO_SECOND", "MUNICIPAL_PROPERTY", "MUNICIPAL_CONTRIBUTOR", "TRF", "RURAL_ITR", "RURAL_CCIR"];
const propertyCertificates = new Set<Kind>(["MUNICIPAL_PROPERTY", "RURAL_ITR", "RURAL_CCIR"]);
const missingPropertyReason = "Imóvel não identificado no pedido";

function formatOrderNumber(value: string): string {
  const trimmed = value.trim();
  if (!/^[0-9][0-9.]*$/.test(trimmed)) return trimmed;
  return trimmed.replace(/\./g, "").replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

async function lookupPropertyBatch(matriculas: string[], onProtectedError: (error: unknown) => boolean): Promise<PropertyOutcome[]> {
  const outcomes: PropertyOutcome[] = new Array(matriculas.length);
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(4, matriculas.length) }, async () => {
    while (next < matriculas.length) {
      const index = next++;
      const matricula = matriculas[index];
      try { outcomes[index] = { matricula, result: await EmissorApi.request<PropertyLookup>("property.lookup", { matricula }), error: "" }; }
      catch (error) { if (onProtectedError(error)) throw error; outcomes[index] = { matricula, result: null, error: errorMessage(error) }; }
    }
  }));
  return outcomes;
}

export function EmissorWorkspace({ application, active, onProtectedError , sidebarControls, onBusyChange, notice }: { notice?: ReactNode; sidebarControls?: ReactNode; onBusyChange?(busy:boolean):void; application: Application; active: boolean; onProtectedError(error: unknown): boolean }) {
  const [workflow, setWorkflow] = useState<Workflow>("launcher");
  const [stage, setStage] = useState(0);
  const [ready, setReady] = useState(false);
  const [opening, setOpening] = useState(true);
  const [engineError, setEngineError] = useState<{ message: string; code?: string } | null>(null);
  const extensionInUse = engineError?.code === "EXTENSION_IN_USE";
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState("");
  const [baseDir, setBaseDir] = useState("");
  const [version, setVersion] = useState(application.version);
  const [extensionConnected, setExtensionConnected] = useState<boolean | null>(null);
  const [tri7Connected, setTri7Connected] = useState<boolean | null>(null);
  const [connectionMessage, setConnectionMessage] = useState("");
  const [configured, setConfigured] = useState(false);
  const [catalog, setCatalog] = useState<Certificate[]>([]);
  const [orderNumber, setOrderNumber] = useState("");
  const [sellers, setSellers] = useState<Holder[]>([]);
  const [properties, setProperties] = useState<Property[]>([]);
  const [propertyOutcomes, setPropertyOutcomes] = useState<PropertyOutcome[]>([]);
  const [propertyLookups, setPropertyLookups] = useState<Record<string, PropertyLookup>>({});
  const [orderLookup, setOrderLookup] = useState<OrderLookup | null>(null);
  const [selected, setSelected] = useState<Kind[]>(allKinds);
  const [analysisState, setAnalysisState] = useState<{ key: string; result: Analysis } | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [validation, setValidation] = useState<Validation | null>(null);
  const [operation, setOperation] = useState<Operation | null>(null);
  const [ownerChoices, setOwnerChoices] = useState<OwnerReview[] | null>(null);
  const [gedOrder, setGedOrder] = useState("");
  const [gedFolder, setGedFolder] = useState("");
  const [gedFolderSelected, setGedFolderSelected] = useState(false);
  const [preparation, setPreparation] = useState<Preparation | null>(null);
  const [reconciled, setReconciled] = useState(false);
  const [gedDocuments, setGedDocuments] = useState<Record<string, unknown>[] | null>(null);
  const [credentialsOpen, setCredentialsOpen] = useState(false);
  const [credentialsBundlePath, setCredentialsBundlePath] = useState<string | null>(null);
  const [bundlePassword, setBundlePassword] = useState("");
  const [apiBaseUrl, setApiBaseUrl] = useState("");
  const [apiUsername, setApiUsername] = useState("");
  const [apiPassword, setApiPassword] = useState("");
  const contentRef = useRef<HTMLElement>(null);
  const mounted = useRef(false);
  const instanceId = useRef("");
  const revision = useRef(0);
  const earlyEvents = useRef<EngineEvent[]>([]);
  const operationRef = useRef(operation);
  const orderGeneration = useRef(0);
  const propertyGeneration = useRef(0);
  const analysisGeneration = useRef(0);
  const protectedError = useRef(onProtectedError);
  const previousActive = useRef(active);
  const finishOwnerReview = useRef(new Set<string>());
  const connectionGeneration = useRef(0);
  const extensionGeneration = useRef(0);
  const discardedPreparations = useRef(new Set<string>());
  const finishedOperations = useRef(new Set<string>());
  operationRef.current = operation;
  protectedError.current = onProtectedError;

  const reportError = useCallback((failure: unknown) => { if (mounted.current && !protectedError.current(failure)) setError(errorMessage(failure)); }, []);
  const checkConnections = useCallback(async () => {
    const generation = ++connectionGeneration.current;
    const extensionRevision = extensionGeneration.current;
    const engine = instanceId.current;
    setTri7Connected(null); setConnectionMessage("");
    try {
      const result = await EmissorApi.request<{ extensionConnected: boolean; tri7Connected: boolean; message: string }>("connection.check");
      if (!mounted.current || generation !== connectionGeneration.current || engine !== instanceId.current) return;
      if (extensionRevision === extensionGeneration.current) setExtensionConnected(result.extensionConnected);
      setTri7Connected(result.tri7Connected); setConnectionMessage(result.message);
    } catch (failure) {
      if (!mounted.current || generation !== connectionGeneration.current || engine !== instanceId.current) return;
      setTri7Connected(false); setConnectionMessage(errorMessage(failure));
      protectedError.current(failure);
    }
  }, []);
  const execute = useCallback(async <T,>(command: string, payload: Record<string, unknown> = {}): Promise<T | undefined> => {
    setError(""); setMessage(""); setPending(command);
    try { return await EmissorApi.request<T>(command, payload); }
    catch (failure) { reportError(failure); return undefined; }
    finally { if (mounted.current) setPending(""); }
  }, [reportError]);

  const receiveOperation = useCallback((next: Operation) => {
    setOperation(current => {
      if (next.kind === "emission") return trackEmissionOperation(current, next);
      if (next.kind !== "ged") return next;
      const documents = next.result?.documents;
      const results = documents?.length ? documents.map(document => ({ ...document, status: next.result?.approvedSellers.includes(document.sellerName) ? "Incluído e aprovado" : "Incluído", message: document.description })) : next.results.length ? next.results : current?.operationId === next.operationId ? current.results : [];
      return { ...next, results };
    });
    setWorkflow(next.kind);
    if (next.kind === "emission") setStage(4);
    if (next.kind === "ged") { setGedOrder(next.orderNumber || ""); setGedFolder(next.orderFolder || ""); setGedFolderSelected(true); }
    if (next.state === "uncertain") setReconciled(false);
  }, []);
  const applyOperation = useCallback((next: Operation) => {
    if (!next || finishedOperations.current.has(next.operationId)) return;
    if (typeof next.revision === "number") {
      if (next.revision < revision.current) return;
      revision.current = next.revision;
    }
    receiveOperation(next);
  }, [receiveOperation]);
  const applySnapshot = useCallback((snapshot: Snapshot) => {
    if (typeof snapshot.revision === "number") {
      if (snapshot.revision < revision.current) return;
      revision.current = snapshot.revision;
    }
    setVersion(snapshot.version); setBaseDir(snapshot.baseDir); setExtensionConnected(snapshot.extensionConnected); setConfigured(snapshot.credentialsConfigured);
    if (snapshot.operation) applyOperation(snapshot.operation);
    else setOperation(current => current?.kind === "emission" ? { ...current, detached: true, ownerReview: [], finishedAt: current.finishedAt ?? (current.startedAt ? new Date().toISOString() : undefined) } : current);
    if (snapshot.gedPreparation && !discardedPreparations.current.has(snapshot.gedPreparation.preparationId)) { setPreparation(snapshot.gedPreparation); setGedOrder(snapshot.gedPreparation.orderNumber); setGedFolder(snapshot.gedPreparation.orderFolder); setGedFolderSelected(true); }
  }, [applyOperation]);
  const handleEngineEvent = useCallback((payload: EngineEvent) => {
    if (payload.instanceId !== instanceId.current || payload.protocolVersion !== 1) return;
    const data = payload.data as { revision?: number };
    if (typeof data?.revision === "number") {
      if (data.revision < revision.current) return;
      revision.current = data.revision;
    }
    if (payload.event.startsWith("operation.")) { applyOperation(payload.data as Operation); return; }
    if (payload.event === "connection.changed") { extensionGeneration.current++; setExtensionConnected(Boolean((payload.data as { extensionConnected?: boolean }).extensionConnected)); return; }
    if (payload.event === "emission.progress") {
      const progress = payload.data as { operationId: string; result: import("./emissor-types").EmissionResult };
      setOperation(current => current?.kind === "emission" && current.operationId === progress.operationId ? trackEmissionOperation(current, { ...current, results: [progress.result] }) : current);
      return;
    }
    if (payload.event === "ged.progress") {
      const progress = payload.data as GedProgress;
      setOperation(current => {
        if (current?.operationId !== progress.operationId) return current;
        const rows = current.results as Record<string, unknown>[];
        return { ...current, progress, results: [...rows.filter(row => row.sellerName !== progress.sellerName), { sellerName: progress.sellerName, status: progress.status, message: progress.message }] };
      });
      return;
    }
    if (["engine.failed", "engine.closed", "engine.error"].includes(payload.event)) {
      const failure = payload.data as { code: string; message: string };
      setReady(false); setEngineError({ code: failure.code, message: failure.message || "O motor local foi encerrado." });
      connectionGeneration.current++; setTri7Connected(false); setExtensionConnected(false);
      setOwnerChoices(null);
      setOperation(current => current && operationBusy(current) ? { ...current, state: current.kind === "ged" ? "uncertain" : "failed", error: failure, finishedAt: current.startedAt ? new Date().toISOString() : undefined } : current);
    }
  }, [applyOperation]);

  const openEngine = useCallback(async () => {
    setOpening(true); setEngineError(null); setError("");
    connectionGeneration.current++; setTri7Connected(null); setExtensionConnected(null);
    earlyEvents.current = [];
    instanceId.current = "";
    revision.current = 0;
    try {
      const result = await EmissorApi.open() as { instanceId: string; version: string; snapshot: Snapshot };
      if (!mounted.current) return;
      instanceId.current = result.instanceId;
      for (const event of earlyEvents.current) handleEngineEvent(event);
      earlyEvents.current = [];
      setReady(true); applySnapshot(result.snapshot);
      const initialCatalog = await EmissorApi.request<{ certificates: Certificate[] }>("catalog", { scope: "mixed" });
      if (mounted.current) setCatalog(initialCatalog.certificates);
    } catch (failure) { if (mounted.current && !protectedError.current(failure)) { setEngineError({ message: errorMessage(failure), code: typeof failure === "object" && failure && "code" in failure ? String(failure.code) : undefined }); setReady(false); setTri7Connected(false); setExtensionConnected(false); } }
    finally { if (mounted.current) setOpening(false); }
  }, [applySnapshot, handleEngineEvent]);

  useEffect(() => {
    mounted.current = true;
    let disposed = false;
    let unlisten: (() => void) | undefined;
    const initialize = async () => {
      const stop = await listen<EngineEvent>("emissor-engine-event", ({ payload }) => {
        if (disposed) return;
        if (!instanceId.current) { earlyEvents.current.push(payload); return; }
        handleEngineEvent(payload);
      });
      if (disposed) { stop(); return; }
      unlisten = stop;
      await openEngine();
    };
    void initialize().catch(reportError);
    return () => { disposed = true; mounted.current = false; unlisten?.(); orderGeneration.current++; propertyGeneration.current++; analysisGeneration.current++; };
  }, [openEngine, handleEngineEvent, reportError]);

  useEffect(() => {
    const becameActive = active && !previousActive.current;
    previousActive.current = active;
    if (becameActive && ready) void EmissorApi.request<Snapshot>("snapshot").then(snapshot => { if (mounted.current) applySnapshot(snapshot); }).catch(reportError);
  }, [active, ready, applySnapshot, reportError]);

  useEffect(() => { if (active && ready) void checkConnections(); }, [active, ready, checkConnections]);

  const failedMatriculas = propertyOutcomes.filter(item => !item.result).map(item => item.matricula);
  const analysisKey = JSON.stringify({ orderNumber, sellers, properties, failedMatriculas });
  const analysis = analysisState?.key === analysisKey ? analysisState.result : null;
  const effectiveProperties = analysis?.properties ?? properties;
  const noIdentifiedProperty = orderLookup !== null && effectiveProperties.length === 0 && pending !== "order.lookup";
  const propertyFailureNotice = failedMatriculas.length
    ? `Aviso: imóvel não encontrado no registro ou consulta indisponível para a(s) matrícula(s) ${failedMatriculas.join(", ")}. Você pode avançar. As certidões específicas desses imóveis não serão emitidas; providencie-as manualmente.`
    : noIdentifiedProperty
      ? "Nenhum imóvel foi identificado no pedido. Você pode emitir as demais certidões. A certidão 6 de imóvel, o ITR e o CCIR ficam indisponíveis."
      : "";
  const analyzedCertificates = analysis?.certificates ?? catalog;
  const availableCertificates = noIdentifiedProperty
    ? [...analyzedCertificates, ...catalog.filter(item =>
      propertyCertificates.has(item.kind) && !analyzedCertificates.some(existing => existing.kind === item.kind)
    )].map(item => propertyCertificates.has(item.kind)
      ? { ...item, available: false, unavailableReason: missingPropertyReason }
      : item
    ).sort((left, right) => left.number - right.number)
    : analyzedCertificates;
  const selectedCertificates = availableCertificates.filter(item => selected.includes(item.kind) && item.available !== false);
  const busy = operationBusy(operation);
  const blocked = Boolean(pending) || !ready || busy;
  const showStepNavigation = workflow === "emission" && stage < 4 && (!opening || ready);

  useEffect(() => {
    if (contentRef.current) contentRef.current.scrollTop = 0;
  }, [workflow, stage]);
  const emissionInput = (): EmissionInput => ({ orderNumber, sellers, properties: effectiveProperties, failedMatriculas, certificates: selectedCertificates.map(item => item.kind) });

  useEffect(() => {
    if (!ready || workflow !== "emission" || stage < 1 || stage > 3 || !sellers.length) return;
    const generation = ++analysisGeneration.current;
    let cancelled = false;
    setAnalyzing(true);
    const timer = window.setTimeout(() => {
      void EmissorApi.request<Analysis>("emission.analyze", { orderNumber, sellers, properties, failedMatriculas }).then(result => {
        if (!cancelled && generation === analysisGeneration.current && mounted.current) setAnalysisState({ key: analysisKey, result });
      }).catch(failure => { if (!cancelled && generation === analysisGeneration.current) reportError(failure); }).finally(() => { if (!cancelled && generation === analysisGeneration.current) setAnalyzing(false); });
    }, 150);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [analysisKey, ready, workflow, stage, orderNumber, sellers, properties, reportError]);

  useEffect(() => {
    if (!operation || operation.kind !== "emission" || operation.detached || operationBusy(operation) || finishOwnerReview.current.has(operation.operationId) || !ready) return;
    finishOwnerReview.current.add(operation.operationId);
    void EmissorApi.request<{ choices: OwnerReview[] }>("emission.ownerReview", { operationId: operation.operationId }).then(result => {
      if (!mounted.current || operationRef.current?.operationId !== operation.operationId || !result.choices.length) return;
      setOperation(current => current ? { ...current, ownerReview: result.choices } : current); setOwnerChoices(result.choices);
    }).catch(reportError);
  }, [operation, ready, reportError]);

  const changeOrder = (value: string) => {
    orderGeneration.current++; propertyGeneration.current++; analysisGeneration.current++;
    setOrderNumber(value); setOrderLookup(null); setSellers([]); setProperties([]); setPropertyOutcomes([]); setPropertyLookups({}); setAnalysisState(null); setValidation(null); setError(""); setMessage(""); setPending("");
  };
  const changeOutputFolder = async () => {
    setPending("settings.setOutputFolder");
    setError("");
    try {
      const folder = await EmissorApi.pickFolder(baseDir);
      if (!folder || !mounted.current) return;
      const saved = await EmissorApi.request<{ baseDir: string }>("settings.setOutputFolder", { baseDir: folder });
      if (mounted.current) {
        setBaseDir(saved.baseDir);
        setValidation(null);
      }
    } catch (failure) { reportError(failure); }
    finally { if (mounted.current) setPending(""); }
  };
  const lookupOrder = async () => {
    if (!/^[0-9.]+$/.test(orderNumber) || !/\d/.test(orderNumber) || orderNumber.includes("..")) { setError("Digite somente números no número do pedido. O ponto pode separar os milhares."); return; }
    const generation = ++orderGeneration.current; const propertyId = ++propertyGeneration.current;
    setPending("order.lookup"); setError(""); setMessage("");
    try {
      const lookup = await EmissorApi.request<OrderLookup>("order.lookup", { orderNumber });
      if (!mounted.current || generation !== orderGeneration.current) return;
      setOrderNumber(lookup.orderNumber); setOrderLookup(lookup); setSellers(lookup.outorgantes); setProperties([]); setPropertyOutcomes([]); setPropertyLookups({}); setAnalysisState(null); setValidation(null); setStage(1);
      if (lookup.matriculas.length) {
        const outcomes = await lookupPropertyBatch(lookup.matriculas, failure => mounted.current && protectedError.current(failure));
        if (!mounted.current || generation !== orderGeneration.current || propertyId !== propertyGeneration.current) return;
        applyPropertyOutcomes(outcomes, lookup);
      }
    } catch (failure) { if (generation === orderGeneration.current) reportError(failure); }
    finally { if (mounted.current && generation === orderGeneration.current) setPending(""); }
  };
  const applyPropertyOutcomes = (outcomes: PropertyOutcome[], lookup: OrderLookup | null = orderLookup) => {
    setPropertyOutcomes(outcomes);
    setPropertyLookups(Object.fromEntries(outcomes.filter(item => item.result).map(item => [item.matricula, item.result!])));
    setProperties(outcomes.filter(item => item.result).map(item => propertyFromLookup(item.result!, lookup?.properties.find(property => property.matricula === item.matricula)?.address)));
    setValidation(null); setAnalysisState(null);
  };
  const advance = async () => {
    setError(""); setMessage("");
    if (stage === 0) { await lookupOrder(); return; }
    if (stage === 1) {
      if (!sellers.length || sellers.some(holder => holder.complete === false) || orderLookup?.outorgantes.some(holder => holder.complete === false)) { setError("Corrija os cadastros incompletos na Tri7 e reconsulte o pedido antes de avançar."); return; }
      if (!analysis) { setError("Aguarde a conferência dos dados do pedido antes de avançar."); return; }
      if (analysis.holderChoices.some(choice => choice.selectionRequired && effectiveProperties.some(property => property.matricula === choice.matricula && property.propertyType === "urban"))) { setError("Selecione um outorgante para cada imóvel urbano com associação pendente."); return; }
      setStage(2); return;
    }
    if (stage === 2) {
      const result = await execute<Validation>("emission.validate", emissionInput());
      if (result) { setValidation(result); setStage(3); }
    }
  };
  const startEmission = async () => {
    const input = emissionInput();
    setPending("emission.start"); setError("");
    try {
      const result = await EmissorApi.request<{ operationId: string }>("emission.start", input);
      if (!mounted.current) return;
      setWorkflow("emission"); setStage(4);
      setOperation(current => current?.operationId === result.operationId ? current : trackEmissionOperation(null, { operationId: result.operationId, kind: "emission", state: "running", orderNumber, orderFolder: validation?.orderFolder, results: validation?.items.map(item => ({ ...item, status: "Aguardando", message: "", pdfPath: null, pdfCopies: [] })) ?? [] }));
    } catch (failure) { reportError(failure); }
    finally { if (mounted.current) setPending(""); }
  };
  const control = async (command: string) => {
    if (!operation) return;
    const result = await execute<{ accepted?: boolean; operationId?: string; state?: Operation["state"] }>(command, { operationId: operation.operationId });
    if (result?.accepted === false) setMessage("Não há uma certidão ativa para esta ação.");
    if (command === "operation.cancel" && result) setOperation(current => current?.operationId === operation.operationId && operationBusy(current) ? { ...current, state: result.state ?? "cancelling" } : current);
    if (result?.operationId && !operationBusy(operationRef.current)) {
      const snapshot = await execute<Snapshot>("snapshot"); if (snapshot) applySnapshot(snapshot);
    }
  };
  const finishOperation = async () => {
    if (!operation) return false;
    if (!operation.detached) {
      const result = await execute<{ finished: boolean }>("operation.finish", { operationId: operation.operationId });
      if (!result?.finished) return false;
    }
    finishedOperations.current.add(operation.operationId);
    setOperation(null); setOwnerChoices(null); setReconciled(false); setGedDocuments(null); return true;
  };
  const prepareGed = async (number = gedOrder, folder = gedFolder) => {
    const result = await execute<Preparation>("ged.prepare", { orderNumber: number, orderFolder: folder });
    if (result) { setPreparation(result); setGedOrder(result.orderNumber); setGedFolder(result.orderFolder); }
  };
  useEffect(()=>{onBusyChange?.(opening||Boolean(pending)||operationBusy(operation));},[opening,pending,operation?.state,onBusyChange]);
  const resetToLauncher = async () => {
    if (operationBusy(operationRef.current)) { setError("Aguarde o término ou cancele a operação antes de iniciar outro pedido."); return; }
    if (operation && !await finishOperation()) return;
    if (preparation) discardedPreparations.current.add(preparation.preparationId);
    setWorkflow("launcher"); setStage(0); changeOrder(""); setSelected(allKinds);
    setOperation(null); setOwnerChoices(null); setPreparation(null); setGedOrder(""); setGedFolder(""); setGedFolderSelected(false);
    setReconciled(false); setGedDocuments(null); setAnalyzing(false);
  };
  const emissionToGed = async () => {
    if (!operation?.orderFolder) return;
    const number = operation.orderNumber || orderNumber; const folder = operation.orderFolder;
    if (!await finishOperation()) return;
    setWorkflow("ged"); setGedOrder(number); setGedFolder(folder); setGedFolderSelected(true); setPreparation(null);
    await prepareGed(number, folder);
  };
  const startGed = async () => {
    if (!preparation) return;
    const result = await execute<{ operationId: string }>("ged.start", { preparationId: preparation.preparationId });
    if (result) {
      setWorkflow("ged");
      setOperation(current => current?.operationId === result.operationId ? current : { operationId: result.operationId, kind: "ged", state: "running", orderNumber: preparation.orderNumber, orderFolder: preparation.orderFolder, results: preparation.documents.map(document => ({ sellerName: document.sellerName, status: "Aguardando", message: "" })) });
    }
  };
  const openPath = (path: string) => { void EmissorApi.openPath(path).catch(reportError); };
  const openPortal = (url: string) => { void EmissorApi.openPortal(url).catch(reportError); };
  const applyCredentialsStatus = (status: CredentialsStatus) => {
    setConfigured(status.configured);
    setApiBaseUrl(status.baseUrl ?? "");
    setApiUsername(status.username ?? "");
    setApiPassword("");
  };
  const openCredentials = async () => {
    const result = await execute<CredentialsStatus>("credentials.status");
    if (result) {
      applyCredentialsStatus(result);
      setCredentialsOpen(true);
    }
  };
  const cancelCredentialsImport = () => {
    setCredentialsBundlePath(null);
    setBundlePassword("");
    setError("");
  };
  const closeCredentials = () => {
    if (pending) return;
    setCredentialsOpen(false);
    setApiPassword("");
    cancelCredentialsImport();
  };
  const finishCredentialsChange = async (result: CredentialsStatus, message: string) => {
    applyCredentialsStatus(result);
    await resetToLauncher();
    setMessage(message);
    void checkConnections();
  };
  const saveApiCredentials = async () => {
    const password = apiPassword;
    setApiPassword("");
    const result = await execute<CredentialsStatus>("credentials.save", { baseUrl: apiBaseUrl, username: apiUsername, password });
    if (result) await finishCredentialsChange(result, "Conexão Tri7 salva neste computador.");
  };
  const chooseCredentialsBundle = async () => {
    setPending("credentials.selectBundle");
    setError("");
    try {
      const path = await EmissorApi.pickCredentialsBundle();
      if (path && mounted.current) {
        setCredentialsBundlePath(path);
        setBundlePassword("");
      }
    } catch (failure) { reportError(failure); }
    finally { if (mounted.current) setPending(""); }
  };
  const importApiCredentials = async () => {
    if (!credentialsBundlePath) return;
    const password = bundlePassword;
    setBundlePassword("");
    const result = await execute<CredentialsStatus>("credentials.import", { path: credentialsBundlePath, bundlePassword: password });
    if (result && mounted.current) {
      cancelCredentialsImport();
      await finishCredentialsChange(result, "Conexão Tri7 importada neste computador.");
    }
  };

  return <section className="emissor-workspace" style={{ display: active ? undefined : "none" }} aria-label={application.name}>
    <aside className="emissor-sidebar"><img src={application.iconPath} alt="" /><button aria-label="Voltar ao menu do Emissor" title="Voltar ao menu do Emissor" disabled={workflow === "launcher" || opening || Boolean(pending) || operationBusy(operation)} onClick={() => void resetToLauncher()}><HubIcon name="home" /></button>{sidebarControls}<span>{version}</span></aside>
    <div className="emissor-shell"><header className="emissor-header"><div><span className="emissor-eyebrow">CERTIDÕES E DOCUMENTOS</span><h1>{application.name}</h1></div><div className="emissor-connections">
      <ConnectionStatus label="Extensão" connected={extensionConnected} errorStatus={extensionInUse ? "em uso" : undefined} action="Configurar extensão" enabled={ready && !pending} active={active} detail={extensionInUse ? engineError.message : extensionConnected === false ? "A extensão está desconectada. Confira a instalação e o Chrome." : undefined} onAction={() => { void execute("extension.setup"); }} />
      <ConnectionStatus label="API Tri7" connected={tri7Connected} action="Credenciais Tri7" enabled={ready && !pending} active={active} detail={connectionMessage} onAction={() => void openCredentials()} />
      </div></header>
      {notice}
      {engineError ? <div className="emissor-engine-error" role="alert"><div><b>{extensionInUse ? "Extensão em uso por outra sessão" : "Motor local indisponível"}</b><p>{engineError.message}</p>{operation ? <p>Os resultados e arquivos produzidos foram preservados. Uma nova execução exige uma ação sua.</p> : null}</div><button disabled={opening} onClick={() => void openEngine()}>{opening ? "Preparando motor…" : extensionInUse ? "Tentar novamente" : "Reiniciar motor local"}</button></div> : null}
      {error && !credentialsOpen && !ownerChoices?.length ? <div role="alert" className="emissor-feedback is-error">{error}<button aria-label="Fechar mensagem de erro" onClick={() => setError("")}>×</button></div> : null}
      {message ? <div role="status" className="emissor-feedback">{message}</div> : null}
      <main ref={contentRef} className="emissor-content" aria-busy={opening || Boolean(pending)}>
        {opening && !ready ? <div className="emissor-empty" role="status"><h2>Preparando o Emissor…</h2><p>Iniciando o motor local e a ponte com a extensão.</p></div> : workflow === "launcher" ? <div className="emissor-launcher"><span className="emissor-eyebrow">CERTIDÕES E DOCUMENTOS</span><h2>Como deseja começar?</h2><p>Emita as certidões do pedido ou prepare os documentos para inclusão no GED.</p><div className="emissor-launcher-options"><button className="emissor-launch-emission" aria-label="Emitir certidões" disabled={!ready || busy} onClick={() => { setWorkflow("emission"); setError(""); }}><span className="emissor-launch-icon" aria-hidden="true"><HubIcon name="print" /></span><b>Emitir certidões</b><span>Consulte o pedido, confira os imóveis e acompanhe cada emissão.</span><span aria-hidden="true">→</span></button><button className="emissor-launch-ged" aria-label="Incluir no GED" disabled={!ready || busy} onClick={() => { setWorkflow("ged"); setError(""); }}><span className="emissor-launch-icon" aria-hidden="true"><HubIcon name="stack" /></span><b>Incluir no GED</b><span>Consolide os PDFs por vendedor e envie para a API Tri7.</span><span aria-hidden="true">→</span></button></div><small>Os arquivos são organizados na pasta do pedido.</small></div> : workflow === "emission" ? <>
          <ol className="emissor-steps" aria-label="Etapas da emissão">{stages.map((title, index) => <li key={title} aria-current={index === stage ? "step" : undefined} className={index < stage ? "is-complete" : index === stage ? "is-current" : ""}><span>{String(index + 1).padStart(2, "0")}</span>{title}</li>)}</ol>
          <div className="emissor-stage">
            {stage >= 1 && stage <= 3 && propertyFailureNotice ? <Notices items={[propertyFailureNotice]} /> : null}
            {stage === 0 ? <>
              <h2>Pedido</h2>
              <p className="emissor-muted">Informe o número do pedido para consultar os outorgantes, matrículas e dados do ato na API Tri7.</p>
              <div className="emissor-card">
                <Field label="Número do pedido" orderNumber value={orderNumber} onChange={changeOrder} placeholder="Ex.: 20.039" disabled={pending === "settings.setOutputFolder"} />
                <div className="emissor-output-folder">
                  <dl>
                    <dt>Pasta de saída das certidões</dt>
                    <dd className="emissor-path">{baseDir}</dd>
                  </dl>
                  <button type="button" disabled={blocked} onClick={() => void changeOutputFolder()}>Alterar pasta</button>
                </div>
              </div>
            </> : null}
            {stage === 1 ? <><Notices items={orderLookup?.warnings} /><PeopleProperties sellers={sellers} properties={effectiveProperties} outcomes={propertyOutcomes} lookups={propertyLookups} analysis={analysis} loading={Boolean(pending)} onRetryOrder={() => void lookupOrder()} onRemoveHolder={document => { setSellers(current => current.filter(holder => holder.document !== document)); setProperties(effectiveProperties.map(property => property.certificateHolder?.document === document ? { ...property, certificateHolder: null } : property)); setValidation(null); }} onProperty={property => { setProperties(effectiveProperties.map(item => item.matricula === property.matricula ? property : item)); setValidation(null); }} /></> : null}
            {stage === 2 ? <CertificateOptions certificates={availableCertificates} selected={selected} onToggle={kind => { setSelected(current => current.includes(kind) ? current.filter(item => item !== kind) : [...current, kind]); setValidation(null); }} /> : null}
            {stage === 3 ? <Review orderNumber={orderNumber} sellers={sellers} properties={effectiveProperties} certificates={selectedCertificates} validation={validation} extensionConnected={extensionConnected === true} /> : null}
            {stage === 4 && operation?.kind === "emission" ? <EmissionProgress operation={operation} active={active} properties={effectiveProperties} certificates={availableCertificates} busyCommand={Boolean(pending) || !ready} onControl={command => void control(command)} onOpenPath={openPath} onOpenPortal={openPortal} onGed={() => void emissionToGed()} onFinish={() => void resetToLauncher()} onOwnerReview={() => setOwnerChoices(operation.ownerReview || [])} /> : null}
          </div>
        </> : operation?.kind === "ged" ? <GedExecution operation={operation} pending={Boolean(pending) || !ready} reconciled={reconciled} documents={gedDocuments} onCancel={() => void control("operation.cancel")} onReconcile={() => { void execute<{ reconciled: boolean; documents: Record<string, unknown>[] }>("ged.reconcile", { operationId: operation.operationId }).then(result => { if (result) { setReconciled(result.reconciled); setGedDocuments(result.documents); } }); }} onFinish={() => void resetToLauncher()} onOpenPath={openPath} /> : <GedPreparation orderNumber={gedOrder} folder={gedFolder} preparation={preparation} pending={blocked} onOrder={value => { setGedOrder(value); setPreparation(null); if (!gedFolderSelected) setGedFolder(value.trim() ? `${baseDir.replace(/[\\/]$/, "")}/Pedido ${formatOrderNumber(value)}` : baseDir); }} onFolder={() => { void EmissorApi.pickFolder(gedFolder || baseDir).then(folder => { if (!folder) return; setGedFolder(folder); setGedFolderSelected(true); setPreparation(null); const detected = folder.match(/[\\/]Pedido\s+([\d.]+)[\\/]?$/i)?.[1]; if (detected) setGedOrder(detected); }).catch(reportError); }} onPrepare={() => void prepareGed()} onStart={() => void startGed()} onOpenPath={openPath} />}
      </main>
      {showStepNavigation ? <footer className="emissor-navigation" aria-label="Navegação das etapas">
        <button type="button" disabled={stage === 0 || blocked} onClick={() => { setError(""); setStage(value => value - 1); }}>‹ Voltar</button>
        <span>{pending ? "Consultando…" : analyzing ? "Conferindo dados…" : `Etapa ${stage + 1} de 5`}</span>
        {stage === 3 ?
          <button type="button" className="emissor-primary" disabled={blocked || !extensionConnected || !validation} onClick={() => void startEmission()}>Iniciar emissão</button> :
          <button type="button" className="emissor-primary" disabled={blocked || (stage === 0 && !orderNumber.trim()) || (stage === 1 && (!analysis || analyzing)) || (stage === 2 && !selectedCertificates.length)} onClick={() => void advance()}>
            {stage === 0 ? "Consultar pedido" : stage === 2 ? "Revisar emissão" : "Próximo ›"}
          </button>}
      </footer> : null}
    </div>
    {ownerChoices?.length ? <OwnerReviewDialog choices={ownerChoices} error={error} pending={Boolean(pending)} onKeepAll={() => setOwnerChoices(null)} onApply={selections => { if (!operation) return; void execute<{ removed: number; failures: number }>("emission.chooseOwners", { operationId: operation.operationId, selections, confirmRemoval: true }).then(result => { if (result) { setOwnerChoices(null); setMessage(`${result.removed} cópia(s) removida(s).${result.failures ? ` Não foi possível remover ${result.failures} arquivo(s); confira a pasta do pedido.` : " Versões selecionadas mantidas."}`); setOperation(current => current ? { ...current, ownerReview: [] } : current); } }); }} /> : null}
    {credentialsOpen ? <Modal title="Credenciais Tri7" onClose={closeCredentials}>
      {error ? <p role="alert" className="emissor-warning">{error}</p> : null}
      {credentialsBundlePath ? <form onSubmit={event => { event.preventDefault(); void importApiCredentials(); }}>
        <p>Digite a senha usada para proteger o arquivo de credenciais.</p>
        <Field label="Senha do arquivo de credenciais" type="password" value={bundlePassword} onChange={setBundlePassword} disabled={Boolean(pending)} />
        <div className="emissor-actions">
          <button type="button" disabled={Boolean(pending)} onClick={cancelCredentialsImport}>Cancelar importação</button>
          <button type="submit" disabled={Boolean(pending) || !bundlePassword}>Importar arquivo</button>
        </div>
      </form> : <>
        <p>Informe o endereço HTTPS da API fornecido pela Tri7 para este cartório e as credenciais correspondentes. A senha fica protegida pelo Windows.</p>
        {configured ? <p className="emissor-muted">Para trocar de cartório, salve o novo servidor com as credenciais dele.</p> : null}
        <form onSubmit={event => { event.preventDefault(); void saveApiCredentials(); }}>
          <div className="emissor-fields">
            <div className="emissor-wide"><Field label="Servidor da API Tri7" type="url" value={apiBaseUrl} onChange={setApiBaseUrl} placeholder="https://servidor-do-cartorio" /></div>
            <Field label="Usuário da API" value={apiUsername} onChange={setApiUsername} />
            <Field label="Senha da API" type="password" value={apiPassword} onChange={setApiPassword} />
          </div>
          <div className="emissor-actions">
            <button disabled={Boolean(pending) || !apiBaseUrl.trim() || !apiUsername.trim() || !apiPassword}>Salvar credenciais da API</button>
            <button type="button" disabled={Boolean(pending)} onClick={() => void chooseCredentialsBundle()}>Importar credenciais…</button>
          </div>
        </form>
      </>}
      <div className="emissor-actions">
        <button type="button" className="emissor-primary" disabled={Boolean(pending)} onClick={closeCredentials}>Concluir</button>
      </div>
    </Modal> : null}
  </section>;
}
