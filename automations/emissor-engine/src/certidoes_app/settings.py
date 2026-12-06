from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile


DEFAULT_SETTINGS_PATH = Path.home() / ".emissor-certidoes" / "settings.json"


def default_base_dir() -> Path:
    # The Windows launcher supplies the actual Desktop, including redirected folders.
    desktop = os.environ.get("EMISSOR_TN_DESKTOP_DIR")
    if desktop and (path := Path(desktop)).is_absolute():
        return path
    return Path.home() / "Desktop"


@dataclass(slots=True)
class AppSettings:
    base_dir: Path
    headless: bool = False

    def __post_init__(self) -> None:
        self.set_base_dir(self.base_dir)

    def set_base_dir(self, base_dir: Path) -> None:
        base_dir = Path(base_dir)
        if not base_dir.is_absolute():
            raise ValueError("Informe uma pasta-base absoluta")
        self.base_dir = base_dir


def load_settings(path: Path | None = None) -> AppSettings:
    path = Path(path) if path is not None else DEFAULT_SETTINGS_PATH
    if not path.exists():
        return AppSettings(default_base_dir())
    payload = json.loads(path.read_text(encoding="utf-8"))
    saved_path = payload.get("certificate_base_dir")
    base_dir = Path(saved_path) if isinstance(saved_path, str) else None
    return AppSettings(
        base_dir=base_dir if base_dir and base_dir.is_absolute() else default_base_dir(),
        headless=bool(payload.get("headless", False)),
    )


def save_settings(settings: AppSettings, path: Path | None = None) -> None:
    path = Path(path) if path is not None else DEFAULT_SETTINGS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"certificate_base_dir": str(settings.base_dir), "headless": settings.headless}
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.close()
            temporary.replace(path)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)
