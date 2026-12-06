from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Iterable, Protocol


class OcrTargetNotFound(RuntimeError):
    pass


class OcrTargetAmbiguous(RuntimeError):
    pass


class OcrDependencyError(RuntimeError):
    pass


class Box(Protocol):
    def __getitem__(self, index: int) -> int: ...


@dataclass(frozen=True, slots=True)
class TextObservation:
    text: str
    confidence: float
    bounds: tuple[int, int, int, int]
    words: tuple[TextObservation, ...] = ()


def find_click_target(observations, target, *, region=None):
    """Locate the actual word/phrase, never the center of a longer menu line."""
    wanted = normalize_ocr_text(target)
    candidates = []
    for line in observations:
        if normalize_ocr_text(line.text) == wanted:
            candidates.append(line)
            continue
        meaningful_words = tuple(word for word in line.words if normalize_ocr_text(word.text))
        for start in range(len(meaningful_words)):
            for end in range(start + 1, len(meaningful_words) + 1):
                words = meaningful_words[start:end]
                phrase = normalize_ocr_text(" ".join(word.text for word in words))
                if phrase == wanted:
                    candidates.append(TextObservation(
                        target, min(line.confidence, *(word.confidence for word in words)),
                        (min(word.bounds[0] for word in words), min(word.bounds[1] for word in words),
                         max(word.bounds[2] for word in words), max(word.bounds[3] for word in words)),
                    ))
                if len(phrase) >= len(wanted):
                    break
    return find_unique_text(candidates, target, region=region)


def normalize_ocr_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value).casefold()
    folded = "".join(character for character in decomposed if not unicodedata.combining(character))
    normalized = "".join(character if character.isalnum() else " " for character in folded)
    return " ".join(normalized.upper().split())


def find_unique_text(
    observations: Iterable[TextObservation],
    target: str,
    *,
    region: tuple[int, int, int, int] | None = None,
    minimum_confidence: float = 0.75,
) -> TextObservation:
    needle = normalize_ocr_text(target)
    if not needle:
        raise ValueError("O texto procurado não pode estar vazio.")
    matches = []
    for observation in observations:
        if observation.confidence < minimum_confidence:
            continue
        if needle not in normalize_ocr_text(observation.text):
            continue
        if region is not None:
            left, top, right, bottom = region
            x1, y1, x2, y2 = observation.bounds
            center_x, center_y = (x1 + x2) // 2, (y1 + y2) // 2
            if not (left <= center_x <= right and top <= center_y <= bottom):
                continue
        matches.append(observation)
    if not matches:
        raise OcrTargetNotFound(f"Não localizei '{target}' com confiança suficiente.")
    if len(matches) > 1:
        raise OcrTargetAmbiguous(f"Encontrei mais de um possível '{target}'.")
    return matches[0]


class RapidTextRecognizer:
    """Offline OCR with coordinates mapped back to the original screenshot."""

    def __init__(self) -> None:
        try:
            import logging
            import numpy
            from rapidocr import RapidOCR
        except ImportError as error:
            raise OcrDependencyError(
                "O reconhecimento local de texto do Tri7 não está disponível neste pacote."
            ) from error
        logging.getLogger("RapidOCR").setLevel(logging.WARNING)
        self._numpy = numpy
        self._engine = RapidOCR(params={
            "Global.log_level": "warning",
            # Thin toolbar crops must not be enlarged to 736px in height:
            # that default turns a small strip into an enormous image.
            "Det.limit_type": "max",
            "Det.limit_side_len": 2000,
        })

    def recognize(self, image: object) -> tuple[TextObservation, ...]:
        try:
            from PIL import Image
        except ImportError as error:
            raise OcrDependencyError("A leitura de tela exige o componente local de imagens.") from error
        if not isinstance(image, Image.Image):
            raise TypeError("A captura de tela deve ser uma imagem Pillow.")
        scale = 2.0 if image.width < 2400 else 1.0
        source = image.convert("RGB")
        if scale != 1:
            source = source.resize((round(source.width * scale), round(source.height * scale)))
        result = self._engine(
            self._numpy.asarray(source)[:, :, ::-1].copy(),
            use_cls=False,
            return_word_box=True,
        )
        observations = []
        if result.txts is None:
            return ()
        def observation(text, score, polygon, words=()):
            points = self._numpy.asarray(polygon, dtype=float)
            bounds = (
                round(float(points[:, 0].min()) / scale),
                round(float(points[:, 1].min()) / scale),
                round(float(points[:, 0].max()) / scale),
                round(float(points[:, 1].max()) / scale),
            )
            return TextObservation(str(text), float(score), bounds, words)

        for index, (text, score, polygon) in enumerate(zip(result.txts, result.scores, result.boxes)):
            word_results = result.word_results[index] if result.word_results else ()
            words = tuple(observation(word, confidence, box) for word, confidence, box in (word_results or ()) if box is not None)
            observations.append(observation(text, score, polygon, words))
        return tuple(observations)
