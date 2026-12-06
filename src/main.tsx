import { useLayoutEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { version } from "../package.json";
import { EmissorWorkspace } from "./features/emissor/emissor-workspace";
import { HubIcon } from "./features/shell/icons";
import { UpdateNotice, useUpdater } from "./features/updates/updater";
import "./index.css";

const application = { name: "Emissor TN", version, iconPath: "/catalog/emissor-tn-icon.png" };

function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem("theme") === "light" ? "light" : "dark");
  const [side, setSide] = useState(() => localStorage.getItem("sidebar") === "left" ? "left" : "right");
  const [busy, setBusy] = useState(true);
  const updater = useUpdater();

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.sidebarSide = side;
    localStorage.setItem("theme", theme);
    localStorage.setItem("sidebar", side);
  }, [theme, side]);

  const themeLabel = theme === "dark" ? "Ativar tema claro" : "Ativar tema escuro";
  const sideLabel = side === "right" ? "Mover barra lateral para a esquerda" : "Mover barra lateral para a direita";
  return (
    <EmissorWorkspace application={application} active onProtectedError={() => false} onBusyChange={setBusy} notice={<UpdateNotice updater={updater} busy={busy} />} sidebarControls={
      <>
        <button type="button" aria-label={themeLabel} title={themeLabel} onClick={() => setTheme(theme === "dark" ? "light" : "dark")}><HubIcon name="theme" /></button>
        <button type="button" aria-label={sideLabel} title={sideLabel} onClick={() => setSide(side === "right" ? "left" : "right")}><HubIcon name={side === "right" ? "arrow-left" : "arrow-right"} /></button>
        <button type="button" aria-label="Verificar atualizações" title="Verificar atualizações" disabled={updater.checking || updater.installing} onClick={() => void updater.check(true)}><HubIcon name="refresh" /></button>
      </>
    } />
  );
}

createRoot(document.getElementById("root")!).render(<App />);
