import type { EmissionResult, Operation } from "./emissor-types";
import { operationBusy } from "./emissor-types";

export function mergeEmissionResults(current: EmissionResult[], incoming: EmissionResult[]): EmissionResult[] {
  const updates = new Map(incoming.map(row => [row.id, row]));
  const rows = current.map(row => {
    const update = updates.get(row.id);
    updates.delete(row.id);
    return update ? { ...row, ...update } : row;
  });
  return [...rows, ...updates.values()];
}

export function trackEmissionOperation(current: Operation | null, next: Operation, now = Date.now()): Operation {
  const previous = current?.kind === "emission" && current.operationId === next.operationId ? current : null;
  const startedAt = next.startedAt ?? previous?.startedAt ?? (operationBusy(next) ? new Date(now).toISOString() : undefined);
  const results = mergeEmissionResults((previous?.results as EmissionResult[] | undefined) ?? [], next.results as EmissionResult[]);
  const allFinished = results.length > 0 && results.every(row => ["Concluída", "Erro salvo", "Pulada", "Erro", "Requer atenção manual"].includes(row.status));
  const finishedAt = operationBusy(next) && !next.detached && !allFinished ? undefined : next.finishedAt ?? previous?.finishedAt ?? (startedAt ? new Date(now).toISOString() : undefined);
  return { ...next, startedAt, finishedAt, results };
}

export function emissionRowClass(status: string) {
  if (status === "Concluída") return "is-completed";
  if (["Erro", "Erro salvo", "Pulada", "Requer atenção manual", "Aguardando usuário/CAPTCHA"].includes(status)) return "is-warning";
  if (["Emitindo", "Abrindo portal", "Preenchendo dados", "Aguardando download", "Organizando arquivo"].includes(status)) return "is-active";
  return "";
}

export function emissionElapsed(operation: Operation, now: number): string {
  const start = operation.startedAt ? Date.parse(operation.startedAt) : NaN;
  const end = operation.finishedAt ? Date.parse(operation.finishedAt) : now;
  if (!Number.isFinite(start) || !Number.isFinite(end)) return "—";
  const seconds = Math.max(0, Math.floor((end - start) / 1000));
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60].map(value => String(value).padStart(2, "0")).join(":");
}
