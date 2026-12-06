import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { UpdateNotice, useUpdater } from "./updater";

const mocks = vi.hoisted(() => ({ invoke:vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke:mocks.invoke }));
const offer = { version:"0.2.174", notes:"Novo aviso e melhorias de aparência." };

beforeEach(() => {
  vi.clearAllMocks();
  mocks.invoke.mockImplementation(async (name:string) => name === "check_update" ? { currentVersion:"0.2.173", update:offer } : undefined);
});

function Harness({ busy=false }: { busy?:boolean }) {
  const updater = useUpdater();
  return <><button onClick={() => void updater.check(true)}>Verificar atualizações</button><UpdateNotice updater={updater} busy={busy} /></>;
}

it("checks on opening, shows a newer version and lets the user postpone it", async () => {
  render(<Harness />);
  expect(await screen.findByText("Atualização disponível — versão 0.2.174")).toBeVisible();
  expect(screen.getByText(offer.notes)).toBeVisible();
  expect(mocks.invoke).toHaveBeenCalledWith("check_update");
  fireEvent.click(screen.getByRole("button", {name:"Agora não"}));
  expect(screen.queryByText("Atualização disponível — versão 0.2.174")).not.toBeInTheDocument();
  expect(mocks.invoke).not.toHaveBeenCalledWith("install_update");
});

it("does not interrupt work or install while the workspace is busy", async () => {
  const view=render(<Harness busy />);
  const button=await screen.findByRole("button", {name:"Atualizar e reiniciar"});
  expect(button).toBeDisabled();
  fireEvent.click(button);
  expect(mocks.invoke).not.toHaveBeenCalledWith("install_update");
  view.rerender(<Harness busy={false} />);
  fireEvent.click(button);
  await waitFor(() => expect(mocks.invoke).toHaveBeenCalledWith("install_update"));
  expect(screen.getByText("Baixando e preparando atualização…")).toBeVisible();
});

it("keeps automatic network errors quiet and explains a manual check failure", async () => {
  mocks.invoke.mockRejectedValue({message:"Não foi possível consultar as atualizações."});
  render(<Harness />);
  await waitFor(() => expect(mocks.invoke).toHaveBeenCalledTimes(1));
  await act(async()=>{});
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", {name:"Verificar atualizações"}));
  expect(await screen.findByRole("alert")).toHaveTextContent("Não foi possível consultar as atualizações.");
});

it("reports an up-to-date version only after a manual check", async () => {
  mocks.invoke.mockResolvedValue({currentVersion:"0.2.173", update:null});
  render(<Harness />);
  await act(async()=>{});
  expect(screen.queryByText("Você já está usando a versão mais recente.")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", {name:"Verificar atualizações"}));
  expect(await screen.findByText("Você já está usando a versão mais recente.")).toBeVisible();
});

it("preserves the offer if installation is rejected, allowing a later retry", async () => {
  mocks.invoke.mockImplementation(async(name:string)=>{
    if(name==="install_update") throw {message:"Conclua a tarefa em andamento antes de atualizar."};
    return {currentVersion:"0.2.173",update:offer};
  });
  render(<Harness />);
  fireEvent.click(await screen.findByRole("button", {name:"Atualizar e reiniciar"}));
  expect(await screen.findByRole("alert")).toHaveTextContent("Conclua a tarefa em andamento");
  expect(screen.getByRole("button", {name:"Atualizar e reiniciar"})).toBeEnabled();
});
