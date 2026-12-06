from __future__ import annotations

import logging
from collections.abc import Iterable


class SafeLogger:
    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger

    @staticmethod
    def _redact(message: str, sensitive_values: Iterable[str]) -> str:
        redacted = message
        for value in sensitive_values:
            if value:
                redacted = redacted.replace(value, "[DADO PROTEGIDO]")
        return redacted

    def debug(self, message: str, *, sensitive_values: Iterable[str] = ()) -> None:
        self._logger.debug(self._redact(message, sensitive_values))

    def info(self, message: str, *, sensitive_values: Iterable[str] = ()) -> None:
        self._logger.info(self._redact(message, sensitive_values))

    def warning(self, message: str, *, sensitive_values: Iterable[str] = ()) -> None:
        self._logger.warning(self._redact(message, sensitive_values))

    def error(self, message: str, *, sensitive_values: Iterable[str] = ()) -> None:
        self._logger.error(self._redact(message, sensitive_values))
