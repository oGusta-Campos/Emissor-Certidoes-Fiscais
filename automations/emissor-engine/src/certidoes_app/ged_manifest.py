from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any


_LEGACY_MANIFEST_NAME = ".emissor-certidoes.json"
_LOGGER = logging.getLogger(__name__)


def _manifest_path(folder: Path) -> Path:
    canonical_folder = os.path.normcase(str(Path(folder).resolve()))
    key = hashlib.sha256(canonical_folder.encode("utf-8")).hexdigest()
    return Path.home() / ".emissor-certidoes" / "ged-manifests" / f"{key}.json"


def _remove_legacy_manifest(folder: Path) -> None:
    legacy = Path(folder) / _LEGACY_MANIFEST_NAME
    try:
        legacy.unlink(missing_ok=True)
    except OSError as error:
        _LOGGER.warning("Não foi possível remover o manifesto antigo do GED: %s", error)


def write_manifest(folder: Path, payload: dict[str, Any]) -> Path:
    manifest = _manifest_path(folder)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="ged-manifest-",
            suffix=".tmp",
            dir=manifest.parent,
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, manifest)
        _remove_legacy_manifest(folder)
        return manifest
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def read_manifest(folder: Path) -> dict[str, Any] | None:
    folder = Path(folder)
    internal = _manifest_path(folder)
    legacy = folder / _LEGACY_MANIFEST_NAME
    for candidate in (internal, legacy):
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        if candidate == legacy:
            try:
                write_manifest(folder, payload)
            except OSError as error:
                _LOGGER.warning("Não foi possível migrar o manifesto antigo do GED: %s", error)
        elif legacy.exists():
            _remove_legacy_manifest(folder)
        return payload
    return None
