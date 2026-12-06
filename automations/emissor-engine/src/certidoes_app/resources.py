"""Qt-free resource locations for the HUB managed engine."""
from __future__ import annotations

import sys
from pathlib import Path


def _root() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))


def asset_path(name: str) -> Path:
    return _root() / "assets" / name


def extension_directory() -> Path:
    return _root() / "extension"
