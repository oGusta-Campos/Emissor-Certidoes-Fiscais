from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Protocol

from certidoes_app.domain import EmissionItem, sensitive_values


DEFAULT_DIAGNOSTIC_PATH = (
    Path.home() / ".emissor-certidoes" / "logs" / "emissor-certidoes.log"
)


class DiagnosticWriter(Protocol):
    def write(self, item: EmissionItem, message: str) -> None: ...


class NullDiagnosticLog:
    def write(self, item: EmissionItem, message: str) -> None:
        del item, message


class DiagnosticLog:
    _cpf_pattern = re.compile(
        r"(?<!\d)\d{3}[.\s-]?\d{3}[.\s-]?\d{3}[-.\s]?\d{2}(?!\d)"
    )
    _date_pattern = re.compile(r"(?<!\d)\d{2}/\d{2}/\d{4}(?!\d)")
    _cnpj_pattern = re.compile(
        r"(?<!\d)\d{2}[.\s-]?\d{3}[.\s-]?\d{3}[/\s-]?\d{4}[-.\s]?\d{2}(?!\d)"
    )

    def __init__(
        self,
        path: Path = DEFAULT_DIAGNOSTIC_PATH,
        *,
        max_bytes: int = 1_000_000,
        backup_count: int = 3,
    ) -> None:
        if max_bytes < 1:
            raise ValueError("O tamanho máximo do log deve ser positivo")
        if backup_count < 0:
            raise ValueError("A quantidade de cópias do log não pode ser negativa")
        self._path = Path(path)
        self._max_bytes = max_bytes
        self._backup_count = backup_count
        self._lock = threading.Lock()

    def write(self, item: EmissionItem, message: str) -> None:
        safe_message = self._redact(str(message), item)
        record = {
            "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
            "certificate": item.kind.name,
            "message": safe_message,
        }
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        encoded_size = len(line.encode("utf-8"))
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            if (
                self._path.exists()
                and self._path.stat().st_size > 0
                and self._path.stat().st_size + encoded_size > self._max_bytes
            ):
                self._rotate()
            with self._path.open("a", encoding="utf-8", newline="") as stream:
                stream.write(line)

    def _rotate(self) -> None:
        if self._backup_count == 0:
            self._path.unlink(missing_ok=True)
            return
        for index in range(self._backup_count, 0, -1):
            source = self._path if index == 1 else self._backup_path(index - 1)
            if source.exists():
                source.replace(self._backup_path(index))

    def _backup_path(self, index: int) -> Path:
        return self._path.with_suffix(f"{self._path.suffix}.{index}")

    def _redact(self, message: str, item: EmissionItem) -> str:
        redacted = message
        for value in sensitive_values(item.seller):
            if value:
                redacted = re.sub(
                    re.escape(value),
                    "[DADO PROTEGIDO]",
                    redacted,
                    flags=re.IGNORECASE,
                )
        redacted = self._cpf_pattern.sub("[DADO PROTEGIDO]", redacted)
        redacted = self._cnpj_pattern.sub("[DADO PROTEGIDO]", redacted)
        return self._date_pattern.sub("[DADO PROTEGIDO]", redacted)
