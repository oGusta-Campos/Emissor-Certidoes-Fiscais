import { invoke } from "@tauri-apps/api/core";
import type { Snapshot } from "./emissor-types";

export const EmissorApi = {
  open: () => invoke<{ instanceId: string; version: string; snapshot: Snapshot }>("open_engine"),
  request: <T = unknown>(command: string, payload: Record<string, unknown> = {}) =>
    invoke<T>("request_engine", { command, payload }),
  pickFolder: (defaultPath?: string) => invoke<string | null>("pick_directory", { defaultPath }),
  pickCredentialsBundle: () => invoke<string | null>("pick_credentials_bundle"),
  openPath: (path: string) => invoke<void>("open_path", { path }),
  openPortal: (url: string) => invoke<void>("open_portal", { url }),
};
