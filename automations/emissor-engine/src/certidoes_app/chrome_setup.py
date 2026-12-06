from __future__ import annotations

import os
import json
import shutil
import subprocess
import time
import ctypes
from ctypes import wintypes
from collections.abc import Callable
from pathlib import Path

from certidoes_app.resources import extension_directory


CHROME_EXTENSIONS_URL = "chrome://extensions/"


def find_chrome_executable(
    *, which: Callable[[str], str | None] = shutil.which
) -> Path | None:
    candidates: list[Path] = []
    for variable in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"):
        root = os.environ.get(variable)
        if root:
            candidates.append(
                Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
            )
    discovered = which("chrome.exe") or which("chrome")
    if discovered:
        candidates.append(Path(discovered))
    return next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)


def _launch(command: list[str]) -> None:
    ctypes.windll.user32.GetForegroundWindow.restype = wintypes.HWND
    previous = _chrome_windows()
    subprocess.Popen(command, close_fds=True)  # noqa: S603 - executable is resolved locally
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        windows = _chrome_windows() - previous
        foreground = ctypes.windll.user32.GetForegroundWindow()
        if foreground in windows:
            _navigate_chrome(foreground)
            return
        time.sleep(0.1)
    raise OSError("Não foi possível focalizar a nova janela do Chrome. Abra chrome://extensions/ manualmente.")


def _chrome_windows() -> set[int]:
    user32 = ctypes.windll.user32
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    found: set[int] = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def inspect(hwnd, _param):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        process = kernel32.OpenProcess(0x1000, False, pid.value)
        if process:
            try:
                path = ctypes.create_unicode_buffer(32768)
                size = wintypes.DWORD(len(path))
                if kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                    if Path(path.value).name.casefold() == "chrome.exe":
                        found.add(hwnd)
            finally:
                kernel32.CloseHandle(process)
        return True

    user32.EnumWindows(inspect, 0)
    return found


def _navigate_chrome(hwnd: int) -> None:
    # Use Unicode key events so the extension folder stays on the clipboard.
    class Keyboard(ctypes.Structure):
        _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    class Payload(ctypes.Union):
        _fields_ = [("keyboard", Keyboard), ("padding", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]

    class Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("payload", Payload)]

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND

    def send(events):
        if user32.GetForegroundWindow() != hwnd:
            raise OSError("O foco mudou. Abra chrome://extensions/ no Chrome para continuar.")
        inputs = (Input * len(events))(*[
            Input(1, Payload(keyboard=Keyboard(vk, scan, flags, 0, 0)))
            for vk, scan, flags in events
        ])
        if user32.SendInput(len(inputs), inputs, ctypes.sizeof(Input)) != len(inputs):
            raise OSError("O Windows não permitiu abrir a página de extensões automaticamente.")

    send([(0x11, 0, 0), (0x4C, 0, 0), (0x4C, 0, 2), (0x11, 0, 2)])
    time.sleep(0.15)
    send([(0, ord(char), flag) for char in CHROME_EXTENSIONS_URL for flag in (4, 6)])
    send([(0x0D, 0, 0), (0x0D, 0, 2)])


def last_chrome_profile() -> str:
    root = os.environ.get("LOCALAPPDATA")
    if root:
        try:
            state = json.loads(
                (Path(root) / "Google/Chrome/User Data/Local State").read_text(encoding="utf-8")
            )
            profile = state.get("profile", {}).get("last_used", "Default")
            if isinstance(profile, str) and (
                profile == "Default"
                or (profile.startswith("Profile ") and profile[8:].isdigit())
            ):
                return profile
        except (OSError, ValueError, AttributeError):
            pass
    return "Default"


def prepare_extension_directory(source: Path | None = None) -> Path:
    source = extension_directory().resolve() if source is None else source.resolve()
    if not (source / "manifest.json").is_file() or not (source / "content" / "common.js").is_file():
        raise FileNotFoundError("Os arquivos da extensão do Emissor não foram encontrados.")

    local = os.environ.get("LOCALAPPDATA")
    data = Path(local) / "br.cartorio.emissortn" if local else Path.home() / ".emissor-certidoes"
    folder = data / "extension"
    # Chrome opens content scripts on demand, even after the engine that supplied them exits.
    shutil.copytree(source, folder, dirs_exist_ok=True)
    return folder.resolve()


def open_extension_setup(
    *, launcher: Callable[[list[str]], object] = _launch, folder: Path | None = None
) -> Path:
    folder = prepare_extension_directory() if folder is None else folder
    chrome = find_chrome_executable()
    if chrome is None:
        raise FileNotFoundError("O Google Chrome não foi encontrado neste computador.")
    launcher([
        str(chrome),
        f"--profile-directory={last_chrome_profile()}",
        "--new-window",
        "about:blank",
    ])
    return folder
