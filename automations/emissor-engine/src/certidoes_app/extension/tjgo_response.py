from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


_RESPONSE_LIMIT = 1024 * 1024
_MANUAL_RESPONSE = re.compile(
    r"var\s+mensagemerro\s*=\s*['\"][^'\"]*"
    r"(?:essa|esta) certidao nao pode ser emitida de forma automatica"
)
_MANUAL_MESSAGE = (
    "O TJGO não emite esta certidão pela internet porque o caso exige análise. "
    "Procure o Cartório Distribuidor do Fórum local."
)


class TjgoResponseKind(StrEnum):
    MANUAL_BLOCK = "manual_block"
    TECHNICAL_ERROR = "technical_error"


@dataclass(frozen=True, slots=True)
class TjgoResponseAnalysis:
    kind: TjgoResponseKind
    message: str


def normalized_portal_text(path: Path) -> str:
    try:
        with path.open("rb") as stream:
            raw = stream.read(_RESPONSE_LIMIT)
    except OSError:
        return ""
    decoded = html.unescape(raw.decode("latin-1", errors="ignore"))
    decomposed = unicodedata.normalize("NFKD", decoded.casefold())
    without_accents = "".join(
        character
        for character in decomposed
        if not unicodedata.combining(character)
    )
    return re.sub(r"\s+", " ", without_accents)


def analyze_tjgo_html(path: Path) -> TjgoResponseAnalysis:
    normalized = normalized_portal_text(path)
    if _MANUAL_RESPONSE.search(normalized) and "cartorio distribuidor" in normalized:
        return TjgoResponseAnalysis(TjgoResponseKind.MANUAL_BLOCK, _MANUAL_MESSAGE)
    if "erro ao acessar o sistema spg" in normalized:
        message = "O TJGO informou erro ao acessar o sistema SPG. Use 'Repetir falhas'."
    elif "ocorreu um erro" in normalized:
        message = "O TJGO informou um erro técnico durante a emissão. Use 'Repetir falhas'."
    elif "problema no pedido" in normalized:
        message = "O TJGO informou um problema técnico no pedido. Use 'Repetir falhas'."
    else:
        message = "O TJGO retornou uma página de erro em vez do PDF. Use 'Repetir falhas'."
    return TjgoResponseAnalysis(TjgoResponseKind.TECHNICAL_ERROR, message)
