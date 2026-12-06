import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { EmissionClock, EmissionProgress } from "./emissor-views";
import type { Operation } from "./emissor-types";
afterEach(() => vi.useRealTimers());
const run: Operation = { operationId: "one", kind: "emission", state: "running", orderFolder: "T:/Pedido 1", startedAt: "2026-10-29T12:00:00Z", results: [] };
it("keeps absolute elapsed time while hidden and freezes after the last item", () => {
  vi.useFakeTimers(); vi.setSystemTime(new Date(run.startedAt!));
  const view = render(<EmissionClock operation={run} />);
  act(() => vi.advanceTimersByTime(5000));
  expect(screen.getByLabelText("Tempo de emissão")).toHaveTextContent("00:00:05");
  view.rerender(<EmissionClock operation={run} active={false} />);
  act(() => vi.advanceTimersByTime(10000));
  view.rerender(<EmissionClock operation={run} active />);
  expect(screen.getByLabelText("Tempo de emissão")).toHaveTextContent("00:00:15");
  view.rerender(<EmissionClock operation={{ ...run, state: "completed", finishedAt: "2026-10-29T12:00:15Z" }} />);
  act(() => vi.advanceTimersByTime(90000));
  expect(screen.getByLabelText("Tempo de emissão")).toHaveTextContent("00:00:15");
});
it("shows each certificate state and message on its own colored row and groups folder/time in the footer", () => {
  const onOpenPath = vi.fn();
  const results = [
    { id: "a", kind: "FEDERAL", holder: { name: "Ana", document: "1", holderType: "PF" }, status: "Concluída", message: "PDF salvo" },
    { id: "b", kind: "LABOR", holder: { name: "Bruna", document: "2", holderType: "PF" }, status: "Aguardando usuário/CAPTCHA", message: "Confira os dados no portal" },
  ];
  render(<EmissionProgress operation={{ ...run, results }} certificates={[]} properties={[]} busyCommand={false} onOpenPath={onOpenPath} onControl={vi.fn()} onOpenPortal={vi.fn()} onGed={vi.fn()} onFinish={vi.fn()} onOwnerReview={vi.fn()} />);
  const rows = within(screen.getByRole("table", { name: "Certidões da emissão" })).getAllByRole("row").slice(1);
  expect(rows[0]).toHaveClass("is-completed");
  expect(rows[1]).toHaveClass("is-warning");
  expect(within(rows[1]).getByText("Aguardando usuário/CAPTCHA")).toBeVisible();
  expect(within(rows[1]).getByText("Confira os dados no portal")).toBeVisible();
  const summary = screen.getByRole("group", { name: "Resumo da emissão" });
  expect(within(summary).getByLabelText("Tempo de emissão")).toBeVisible();
  fireEvent.click(within(summary).getByRole("button", { name: "Abrir pasta do pedido" }));
  expect(onOpenPath).toHaveBeenCalledWith("T:/Pedido 1");
});
