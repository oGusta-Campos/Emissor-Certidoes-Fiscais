import { useEffect, useRef, useState } from "react";

export function ConnectionStatus({ label, connected, detail, errorStatus, action, enabled, active, onAction }: {
  label: string; connected: boolean | null; detail?: string; errorStatus?: string; action: string; enabled: boolean; active: boolean; onAction(): void;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const item = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (!active) setOpen(false); }, [active]);
  useEffect(() => {
    if (!open) return;
    item.current?.focus();
    const outside = (event: Event) => { if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen(false); };
    const keyboard = (event: KeyboardEvent) => { if (event.key === "Escape") { setOpen(false); trigger.current?.focus(); } };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    document.addEventListener("keydown", keyboard);
    return () => { document.removeEventListener("pointerdown", outside); document.removeEventListener("focusin", outside); document.removeEventListener("keydown", keyboard); };
  }, [open]);
  const status = connected === null ? "verificando…" : connected ? "conectada" : errorStatus || "com erro";
  return <div className="emissor-connection-control" ref={root}>
    <button ref={trigger} type="button" className={`emissor-connection ${connected === true ? "is-connected" : connected === false ? "is-error" : "is-checking"}`}
      aria-label={`${label} ${status}`} aria-haspopup="menu" aria-expanded={open} disabled={!enabled}
      title={[detail, `Clique com o botão direito para acessar ${action.toLocaleLowerCase("pt-BR")}.`].filter(Boolean).join(" ")}
      onClick={() => setOpen(value => !value)} onContextMenu={event => { event.preventDefault(); if (enabled) setOpen(true); }}
      onKeyDown={event => { if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) { event.preventDefault(); setOpen(true); } }}>
      {label} {status}
    </button>
    {open && <div className="emissor-status-menu" role="menu" aria-label={`Opções de ${label}`}>
      <button ref={item} role="menuitem" type="button" disabled={!enabled} onClick={() => { setOpen(false); trigger.current?.focus(); onAction(); }}>{action}</button>
    </div>}
  </div>;
}
