from __future__ import annotations

import pytest

from certidoes_app.tri7_ocr import (
    OcrTargetAmbiguous,
    OcrTargetNotFound,
    TextObservation,
    find_unique_text,
    normalize_ocr_text,
)


def test_normalizes_portuguese_accents_and_spacing() -> None:
    assert normalize_ocr_text("  Certidões   Fiscais ") == "CERTIDOES FISCAIS"


def test_find_unique_text_matches_accents_and_respects_region() -> None:
    items = (
        TextObservation("Movimentação", 0.98, (10, 20, 90, 40)),
        TextObservation("Movimentação", 0.98, (10, 120, 90, 140)),
    )

    match = find_unique_text(items, "Movimentacao", region=(0, 0, 200, 80))

    assert match == items[0]


def test_find_unique_text_rejects_missing_or_ambiguous_targets() -> None:
    items = (
        TextObservation("Controle", 0.99, (10, 20, 80, 40)),
        TextObservation("Controle", 0.99, (10, 120, 80, 140)),
    )

    with pytest.raises(OcrTargetNotFound):
        find_unique_text(items, "GED", region=(0, 0, 100, 90))
    with pytest.raises(OcrTargetAmbiguous):
        find_unique_text(items, "Controle")


def test_find_unique_text_ignores_low_confidence_boxes() -> None:
    items = (TextObservation("Pesquisar", 0.45, (1, 1, 60, 20)),)

    with pytest.raises(OcrTargetNotFound):
        find_unique_text(items, "Pesquisar")
