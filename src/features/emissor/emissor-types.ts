export type Kind = "FEDERAL" | "LABOR" | "STATE" | "TJGO_FIRST" | "TJGO_SECOND" | "MUNICIPAL_PROPERTY" | "MUNICIPAL_CONTRIBUTOR" | "TRF" | "RURAL_ITR" | "RURAL_CCIR";
export type Holder = { holderType: "PF" | "PJ"; name: string; document: string; motherName?: string; birthDate?: string; complete?: boolean };
export type Owner = { name: string; document: string; holderType?: "PF" | "PJ" };
export type Property = { matricula: string; propertyType: "urban" | "rural"; street?: string; block?: string; lot?: string; neighborhood?: string; ruralCode?: string; cib?: string; uf?: string; municipality?: string; owners?: Owner[]; certificateHolder?: Holder | null; additionalCertificateHolders?: Owner[] };
export type Address = { street?: string; block?: string; lot?: string; neighborhood?: string; city?: string; number?: string; complement?: string; municipalInscriptions?: string[] };
export type PropertyLookup = { matricula: string; propertyType: "urban" | "rural"; owners: Owner[]; urbanPreview?: Address | null; ruralData?: { ruralCodes: string[]; cibs: string[]; addresses: { uf: string; municipality: string }[]; owners: Owner[] } | null };
export type PropertyOutcome = { matricula: string; result: PropertyLookup | null; error: string };
export type OrderLookup = { orderNumber: string; outorgantes: Holder[]; matriculas: string[]; properties: { matricula: string; address?: Address }[]; warnings: string[] };
export type Certificate = { kind: Kind; label: string; number: number; available?: boolean; unavailableReason?: string };
export type Analysis = { scope: "urban" | "rural" | "mixed"; properties: Property[]; certificates: Certificate[]; holderChoices: { matricula: string; candidates: Holder[]; selectionRequired: boolean }[]; warnings: string[] };
export type EmissionInput = { orderNumber: string; baseDir?: string; createOrderFolder?: boolean; sellers: Holder[]; properties: Property[]; certificates: Kind[]; failedMatriculas?: string[] };
export type Validation = { valid: true; scope: string; items: { id: string; holder: Holder; kind: Kind; matricula: string | null; propertySuffix: number }[]; orderFolder: string; certificateFolder: string };
export type EmissionResult = { id: string; holder: Holder; kind: Kind; status: string; message: string; pdfPath?: string | null; pdfCopies?: string[]; matricula?: string | null; propertySuffix?: number; portalUrl?: string };
export type OwnerReview = { matricula: string; label: string; selectedDocument?: string; choices: { holder: Holder; paths: string[] }[] };
export type GedProgress = { operationId: string; sellerName: string; status: string; message: string; completedCount: number; totalCount: number };
export type Operation = { operationId: string; revision?: number; kind: "emission" | "ged"; state: "running" | "cancelling" | "completed" | "cancelled" | "failed" | "uncertain"; results: EmissionResult[] | Record<string, unknown>[]; error?: { code: string; message: string }; orderNumber?: string; orderFolder?: string; ownerReview?: OwnerReview[]; progress?: Partial<GedProgress>; startedAt?: string; finishedAt?: string; reconciled?: boolean; detached?: boolean; result?: { completedSellers: string[]; approvedSellers: string[]; cancelled: boolean; documents: { sellerName: string; description: string }[] } };
export type PreparedDocument = { id: string; sellerName: string; description: string; pdfPath: string; pageCount: number; warnings: string[]; sellerFolder: string; pdfCount?: number; missingNumbers?: string[]; duplicateNumbers?: string[]; duplicateCounts?: Record<string, number>; errorPdfCount?: number };
export type Preparation = { preparationId: string; orderNumber: string; orderFolder: string; documents: PreparedDocument[]; warnings: string[] };
export type Snapshot = { revision?: number; version: string; protocolVersion: number; baseDir: string; extensionConnected: boolean; credentialsConfigured: boolean; operation: Operation | null; gedPreparation: Preparation | null };
export type EngineEvent = { protocolVersion: number; type: string; instanceId: string; event: string; data: unknown };

export function operationBusy(operation: Operation | null) { return operation?.state === "running" || operation?.state === "cancelling"; }
export function errorMessage(error: unknown) { return typeof error === "object" && error && "message" in error ? String(error.message) : String(error || "Não foi possível concluir a operação."); }
export function propertyFromLookup(result: PropertyLookup, address?: Address): Property {
  const preview = result.urbanPreview;
  const rural = result.ruralData;
  return { matricula: String(result.matricula), propertyType: result.propertyType, owners: result.owners,
    street: preview?.street || address?.street || "", block: preview?.block || address?.block || "", lot: preview?.lot || address?.lot || "", neighborhood: preview?.neighborhood || address?.neighborhood || "",
    ruralCode: rural?.ruralCodes[0] || "", cib: rural?.cibs[0] || "", uf: rural?.addresses[0]?.uf || "", municipality: rural?.addresses[0]?.municipality || "" };
}
