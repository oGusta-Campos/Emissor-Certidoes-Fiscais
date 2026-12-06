from __future__ import annotations

import re
from datetime import datetime

from certidoes_app.tri7_ocr import (
    OcrTargetAmbiguous, OcrTargetNotFound, TextObservation,
    find_click_target, find_unique_text, normalize_ocr_text,
)


def api_approval_timestamp(value: str) -> str:
    """Format an API status timestamp like the Tri7 approval grid does."""
    try:
        parsed = datetime.fromisoformat(value.strip())
    except (AttributeError, TypeError, ValueError) as error:
        raise ValueError("A API não retornou uma data e hora válidas para aprovar o documento.") from error
    if "T" not in value or not re.search(r"T\d{2}:\d{2}:\d{2}", value):
        raise ValueError("A API não retornou uma data e hora válidas para aprovar o documento.")
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone()
    return parsed.strftime("%Y%m%d%H%M%S")


def same_row(left: TextObservation, right: TextObservation) -> bool:
    height = max(left.bounds[3] - left.bounds[1], right.bounds[3] - right.bounds[1], 1)
    return abs((left.bounds[1] + left.bounds[3] - right.bounds[1] - right.bounds[3]) / 2) <= max(4, height * .55)


def row_timestamp(observations: tuple[TextObservation, ...], row: TextObservation) -> str:
    text = normalize_ocr_text(" ".join(
        item.text for item in sorted(observations, key=lambda item: item.bounds[0])
        if item.confidence >= .75 and same_row(item, row)
    ))
    dates = re.findall(r"\b(\d{2}) (\d{2}) (\d{4}) (\d{2}) (\d{2}) (\d{2})\b", text)
    if len(dates) != 1:
        return ""
    day, month, year, hour, minute, second = dates[0]
    return year + month + day + hour + minute + second


def approval_candidates(observations, description, region, *, continuation=False):
    header = find_click_target(observations, "Descrição", region=region)
    try:
        category = find_unique_text(observations, "Categoria Certidões Fiscais", region=region)
        top = category.bounds[3]
    except OcrTargetNotFound:
        if not continuation:
            return ()
        top = header.bounds[3]
    next_categories = [
        item.bounds[1] for item in observations
        if "CATEGORIA" in normalize_ocr_text(item.text) and item.bounds[1] > top
    ]
    bottom = min(next_categories, default=region[3])
    wanted = normalize_ocr_text(description).replace(" ", "")
    prefix = normalize_ocr_text("CERTIDÕES FISCAIS").replace(" ", "")
    candidates = []
    for item in observations:
        text = normalize_ocr_text(item.text).replace(" ", "")
        center_y = (item.bounds[1] + item.bounds[3]) / 2
        if (item.confidence >= .75 and item.bounds[0] >= header.bounds[0] - 6
            and top <= center_y < bottom
            and text.startswith(prefix) and len(text) >= len(prefix) + 4
            # The last glyph of a clipped name is often misread by OCR. These
            # are candidates only: timestamp and full native description must
            # both be checked before any approval can be sent.
            and wanted.startswith(text[:len(prefix) + 4])):
            candidates.append(item)
    return tuple(candidates)


def approval_check_point(observations, row_y):
    approve = find_click_target(observations, "Aprovar")
    attach = find_click_target(observations, "Anexar")
    reject = find_click_target(observations, "Reprovar")
    if not (same_row(attach, approve) and same_row(approve, reject)
            and attach.bounds[2] < approve.bounds[0] < approve.bounds[2] < reject.bounds[0]):
        raise OcrTargetAmbiguous("As colunas Anexar, Aprovar e Reprovar não estão alinhadas.")
    left = (attach.bounds[2] + approve.bounds[0]) / 2
    right = (approve.bounds[2] + reject.bounds[0]) / 2
    # Each action cell contains two buttons. Its left half is CHECK; the
    # neighboring arrow reverses that action and must never be clicked.
    return round(left + (right - left) / 4), row_y


def horizontal_scroll_arrow(image, direction):
    """Locate the custom grid scrollbar from its paired horizontal borders."""
    if direction not in {"left", "right"}:
        raise ValueError("Sentido de rolagem inválido.")
    source = image.convert("RGB")
    width, height = source.size
    pixels = source.load()
    borders = []
    for y in range(max(0, height - min(96, height // 4)), height):
        runs = []
        start = None
        for x in range(width):
            dark = max(pixels[x, y]) < 110
            if dark and start is None:
                start = x
            if start is not None and (not dark or x == width - 1):
                if x - start >= 8:
                    runs.append((start, x))
                start = None
        long_runs = [run for run in runs if run[0] > 10 and run[1] - run[0] >= max(40, width * .15)]
        if len(long_runs) == 1 and runs[-1][1] >= width - 8:
            borders.append((y, long_runs[0][0], runs[-1][1]))
    for bottom, left, right in reversed(borders):
        for top, other_left, other_right in reversed(borders):
            if 8 <= bottom - top <= 48 and (left, right) == (other_left, other_right):
                arrow_width = bottom - top
                x = left + arrow_width / 2 if direction == "left" else right - arrow_width / 2
                return round(x), round((top + bottom) / 2)
    raise OcrTargetNotFound("Não identifiquei com segurança a barra horizontal do GED.")
