from __future__ import annotations

import json
from dataclasses import dataclass

from certidoes_app.resources import asset_path


LOCALITIES_ASSET_NAME = "municipios_por_uf.json"


@dataclass(frozen=True, slots=True)
class StateLocalities:
    name: str
    municipalities: tuple[str, ...]


def load_state_localities() -> dict[str, StateLocalities]:
    """Load the bundled IBGE municipality list for offline use."""
    path = asset_path(LOCALITIES_ASSET_NAME)
    document = json.loads(path.read_text(encoding="utf-8"))
    states = document.get("estados")
    if not isinstance(states, dict) or len(states) != 27:
        raise ValueError(f"Lista de municípios inválida: {path}")

    localities: dict[str, StateLocalities] = {}
    for uf, value in states.items():
        if not isinstance(value, dict):
            raise ValueError(f"Dados de municípios inválidos para {uf}")
        name = value.get("nome")
        municipalities = value.get("municipios")
        if (
            not isinstance(name, str)
            or not isinstance(municipalities, list)
            or not municipalities
            or any(not isinstance(municipality, str) for municipality in municipalities)
        ):
            raise ValueError(f"Dados de municípios inválidos para {uf}")
        localities[str(uf)] = StateLocalities(name, tuple(municipalities))
    return localities
