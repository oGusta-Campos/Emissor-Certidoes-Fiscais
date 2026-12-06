export type UpdateInfo = { version: string; notes: string };
export type UpdateController = {
  update: UpdateInfo | null; checking: boolean; installing: boolean;
  message: string; error: string;
  check(manual?: boolean): Promise<void>; install(busy: boolean): Promise<void>; dismiss(): void;
};

export function useUpdater(): UpdateController {
  const [update, setUpdate] = useState<UpdateInfo | null>(null);
  const [checking, setChecking] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const generation = useRef(0);
  const mounted = useRef(false);
  const installingRef = useRef(false);
  const check = useCallback(async (manual = false) => {
    if (installingRef.current) return;
    const current = ++generation.current;
    setChecking(true); setError(""); setMessage(manual ? "Verificando atualizações…" : "");
    try {
      const result = await invoke<{currentVersion:string;update:UpdateInfo|null}>("check_update");
      if (!mounted.current || generation.current !== current) return;
      setUpdate(result.update);
      setMessage(!result.update && manual ? "Você já está usando a versão mais recente." : "");
    } catch (failure) {
      if (mounted.current && generation.current === current) {
        setMessage("");
        if (manual) setError(errorMessage(failure));
      }
    } finally { if (mounted.current && generation.current === current) setChecking(false); }
  }, []);
  useEffect(() => {
    mounted.current = true;
    void check();
    return () => { mounted.current = false; generation.current++; };
  }, [check]);
  const install = useCallback(async (busy: boolean) => {
    if (busy || !update || installingRef.current || checking) return;
    installingRef.current = true;
    setInstalling(true); setError(""); setMessage("");
    try { await invoke("install_update"); }
    catch (failure) {
      installingRef.current = false;
      if (mounted.current) { setInstalling(false); setError(errorMessage(failure)); }
    }
  }, [checking, update]);
  const dismiss = useCallback(() => {
    if (installingRef.current) return;
    setUpdate(null); setMessage(""); setError("");
  }, []);
  return {update, checking, installing, message, error, check, install, dismiss};
}

export function UpdateNotice({ updater, busy }: { updater: UpdateController; busy: boolean }) {
  if (!updater.update && !updater.message && !updater.error) return null;
  return <section className="emissor-update-notice" aria-label="Atualizações do Emissor">
    <div className="emissor-update-copy" role="status">
      {updater.update ? <><b>Atualização disponível — versão {updater.update.version}</b><p className="emissor-update-notes">{updater.update.notes}</p></> : null}
      {updater.installing ? <p>Baixando e preparando atualização…</p> : updater.message ? <p>{updater.message}</p> : null}
      {busy && updater.update && !updater.installing ? <p>Conclua a tarefa em andamento antes de atualizar.</p> : null}
      {updater.error ? <p role="alert" className="emissor-update-error">{updater.error}</p> : null}
    </div>
    <div className="emissor-update-actions">
      {updater.update ? <button className="emissor-primary" disabled={busy || updater.installing || updater.checking} onClick={() => void updater.install(busy)}>Atualizar e reiniciar</button> : null}
      <button disabled={updater.installing} onClick={updater.dismiss}>{updater.update ? "Agora não" : "Fechar"}</button>
    </div>
  </section>;
}
import { useCallback, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { errorMessage } from "../emissor/emissor-types";
import "./updater.css";

