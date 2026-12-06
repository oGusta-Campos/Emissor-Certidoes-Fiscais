import { expect, it } from "vitest";
import type { EmissionResult, Operation } from "./emissor-types";
import { emissionElapsed, emissionRowClass, mergeEmissionResults, trackEmissionOperation } from "./emission-progress-state";
const row = (id: string, status = "Aguardando"): EmissionResult => ({ id, status, message: "", kind: "FEDERAL", holder: { name: id, document: id, holderType: "PF" } });
const run: Operation = { operationId: "one", kind: "emission", state: "running", results: [row("first"), row("second")] };
it("updates certificates in their original positions when completed or skipped", () => {
  const result = mergeEmissionResults(run.results as EmissionResult[], [row("first", "Concluída"), row("second", "Pulada")]);
  expect(result.map(row => row.id)).toEqual(["first", "second"]);
  expect(result.map(row => row.status)).toEqual(["Concluída", "Pulada"]);
});
it("retains row order even when a final snapshot arrives in a different order", () => {
  const initial = trackEmissionOperation(null, run, 1000);
  const result = trackEmissionOperation(initial, { ...run, state: "completed", results: [row("second", "Pulada"), row("first", "Concluída")] }, 2000);
  expect(result.results.map(row => row.id)).toEqual(["first", "second"]);
});
it("stops at the last certificate, without adding the later final review time", () => {
  const initial = trackEmissionOperation(null, run, 1000);
  const first = trackEmissionOperation(initial, { ...run, results: [row("first", "Concluída")] }, 3000);
  expect(first.finishedAt).toBeUndefined();
  const last = trackEmissionOperation(first, { ...run, results: [row("second", "Pulada")] }, 6000);
  expect(emissionElapsed(last, 999999)).toBe("00:00:05");
  const reviewed = trackEmissionOperation(last, { ...run, state: "completed", results: [] }, 20000);
  expect(reviewed.finishedAt).toBe(last.finishedAt);
  expect(emissionElapsed(reviewed, 30000)).toBe("00:00:05");
});
it("starts a fresh clock for a new emission attempt", () => {
  const old = trackEmissionOperation(null, run, 1000);
  const next = trackEmissionOperation(old, { ...run, operationId: "two" }, 10000);
  expect(next.startedAt).toBe(new Date(10000).toISOString());
  expect(emissionElapsed(next, 12000)).toBe("00:00:02");
});
it("marks completed rows green and error/manual/skipped rows as warnings", () => {
  expect(emissionRowClass("Concluída")).toBe("is-completed");
  for (const status of ["Erro", "Erro salvo", "Pulada", "Requer atenção manual", "Aguardando usuário/CAPTCHA"]) expect(emissionRowClass(status)).toBe("is-warning");
  expect(emissionRowClass("Aguardando")).toBe("");
});
it("does not invent an elapsed time for a restored result without timestamps", () => {
  const restored = trackEmissionOperation(null, { ...run, state: "completed" }, 10000);
  expect(emissionElapsed(restored, 20000)).toBe("—");
});
