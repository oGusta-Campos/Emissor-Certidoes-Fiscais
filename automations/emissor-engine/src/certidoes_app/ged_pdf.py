from __future__ import annotations

import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from pypdf import PdfReader, PdfWriter

from certidoes_app.domain import (
    CertificateKind,
    PropertyScope,
    PropertyType,
    certificate_label,
    certificate_number,
    certificate_order,
)
from certidoes_app.ged_manifest import read_manifest


class PdfMergeError(ValueError):
    """An input PDF is unsafe or the consolidated output cannot be created."""


@dataclass(frozen=True, slots=True)
class CertificatePdf:
    number: str
    path: Path


@dataclass(frozen=True, slots=True)
class SellerCertificatePlan:
    files: tuple[CertificatePdf, ...]
    missing_numbers: tuple[str, ...]
    error_files: tuple[CertificatePdf, ...]
    duplicate_numbers: tuple[str, ...]

    @property
    def warnings(self) -> tuple[str, ...]:
        if self.error_files:
            return ("PDF com erro de emissão incluído no consolidado.",)
        return ()


@dataclass(frozen=True, slots=True)
class PdfMergeResult:
    path: Path
    page_count: int


_NUMBER_PREFIX = re.compile(
    r"^\s*(?P<base>\d+)(?:\.(?P<suffix>\d+))?(?:\s*[-_ ]|\.\s+)"
)
_CERTIFICATE_NUMBERS = frozenset(str(number) for number in range(1, 11))
_LEGACY_CERTIFICATE_NUMBERS = tuple(str(number) for number in range(1, 9))


def _fold(value: str) -> str:
    return "".join(
        character
        for character in unicodedata.normalize("NFKD", value).casefold()
        if not unicodedata.combining(character)
    )


def _filename_key(value: str) -> str:
    return "".join(character for character in _fold(value) if character.isalnum())


def _certificate_number_text(match: re.Match[str]) -> str:
    base = str(int(match.group("base")))
    suffix = match.group("suffix")
    return f"{base}.{int(suffix)}" if suffix is not None else base


def _certificate_sort_key(number: str) -> tuple[int, int]:
    parts = number.split(".", 1)
    return int(parts[0]), int(parts[1]) if len(parts) == 2 else 0


def _manifest_selection(
    folder: Path,
) -> tuple[tuple[str, ...], dict[str, tuple[str, ...]] | None]:
    payload = read_manifest(folder)
    if payload is None:
        return _LEGACY_CERTIFICATE_NUMBERS, None
    try:
        schema_version = payload.get("schema_version")
        if schema_version not in {1, 2}:
            return _LEGACY_CERTIFICATE_NUMBERS, None
        if schema_version == 2:
            scope = PropertyScope(payload["property_scope"])
        else:
            property_type = PropertyType(payload["property_type"])
            scope = (
                PropertyScope.RURAL
                if property_type is PropertyType.RURAL
                else PropertyScope.URBAN
            )
        kind_names = payload.get("certificate_kinds")
        numbers = payload.get("expected_numbers")
        if not isinstance(kind_names, list) or not all(
            isinstance(name, str) for name in kind_names
        ):
            return _LEGACY_CERTIFICATE_NUMBERS, None
        if not isinstance(numbers, list):
            return _LEGACY_CERTIFICATE_NUMBERS, None
        kinds = tuple(CertificateKind[name] for name in kind_names)
        allowed_order = certificate_order(scope)
        if any(kind not in allowed_order for kind in kinds):
            return _LEGACY_CERTIFICATE_NUMBERS, None
        if schema_version == 1:
            if len(set(kinds)) != len(kinds) or any(
                not isinstance(number, int)
                or isinstance(number, bool)
                or str(number) not in _CERTIFICATE_NUMBERS
                for number in numbers
            ):
                return _LEGACY_CERTIFICATE_NUMBERS, None
            expected = tuple(certificate_number(kind, scope) for kind in kinds)
            if list(expected) != numbers:
                return _LEGACY_CERTIFICATE_NUMBERS, None
            labels = [certificate_label(kind, scope) for kind in kinds]
            number_texts = [str(number) for number in numbers]
        else:
            labels = payload.get("certificate_labels")
            if (
                len(numbers) != len(kinds)
                or not isinstance(labels, list)
                or len(labels) != len(kinds)
                or not all(isinstance(number, str) for number in numbers)
                or not all(isinstance(label, str) for label in labels)
            ):
                return _LEGACY_CERTIFICATE_NUMBERS, None
            number_texts = []
            for kind, number, label in zip(kinds, numbers, labels, strict=True):
                match = re.fullmatch(r"(\d+)(?:\.(\d+))?", number)
                if match is None or match.group(1) not in _CERTIFICATE_NUMBERS:
                    return _LEGACY_CERTIFICATE_NUMBERS, None
                base = certificate_number(kind, scope)
                suffix = int(match.group(2) or 0)
                expected_number = f"{base}.{suffix}" if suffix else str(base)
                expected_label = certificate_label(
                    kind,
                    scope,
                    property_suffix=suffix,
                )
                if number != expected_number or label != expected_label:
                    return _LEGACY_CERTIFICATE_NUMBERS, None
                number_texts.append(number)
        prefixes: dict[str, list[str]] = {}
        for number, label in zip(number_texts, labels, strict=True):
            prefixes.setdefault(number, []).append(_filename_key(label))
        return tuple(dict.fromkeys(number_texts)), {
            number: tuple(values) for number, values in prefixes.items()
        }
    except (OSError, AttributeError, TypeError, ValueError, KeyError):
        return _LEGACY_CERTIFICATE_NUMBERS, None


def collect_seller_certificates(folder: Path) -> SellerCertificatePlan:
    """Find first-level numbered certificates; never recurse into prior GED output."""
    folder = Path(folder)
    if not folder.is_dir():
        raise PdfMergeError(f"A pasta de certidões não existe: {folder}")

    expected_numbers, expected_prefixes = _manifest_selection(folder)
    normal: dict[str, list[Path]] = {}
    errors: dict[str, list[Path]] = {}
    for path in folder.iterdir():
        if not path.is_file() or path.suffix.casefold() != ".pdf":
            continue
        match = _NUMBER_PREFIX.match(path.name)
        if match is None:
            continue
        number = _certificate_number_text(match)
        if _certificate_sort_key(number)[0] not in range(1, 11):
            continue
        if expected_prefixes is not None and not any(
            _filename_key(path.stem).startswith(prefix)
            for prefix in expected_prefixes.get(number, ())
        ):
            continue
        destination = errors if "erro na emissao" in _fold(path.stem) else normal
        destination.setdefault(number, []).append(path)

    all_paths: dict[str, list[Path]] = {}
    for grouped_paths in (normal, errors):
        for number, paths in grouped_paths.items():
            all_paths.setdefault(number, []).extend(paths)
    files = tuple(
        CertificatePdf(number, path)
        for number, paths in sorted(all_paths.items(), key=lambda pair: _certificate_sort_key(pair[0]))
        for path in sorted(paths, key=lambda item: (item.name.casefold(), item.name))
    )
    error_files = tuple(
        CertificatePdf(number, path)
        for number, paths in sorted(errors.items(), key=lambda pair: _certificate_sort_key(pair[0]))
        for path in sorted(paths, key=lambda item: (item.name.casefold(), item.name))
    )
    included_numbers = set(all_paths)
    return SellerCertificatePlan(
        files=files,
        missing_numbers=tuple(
            number
            for number in expected_numbers
            if number not in included_numbers
        ),
        error_files=error_files,
        duplicate_numbers=tuple(
            number
            for number, paths in sorted(
                all_paths.items(), key=lambda pair: _certificate_sort_key(pair[0])
            )
            if len(paths) > 1
        ),
    )


def _certificate_number(path: Path) -> str:
    match = _NUMBER_PREFIX.match(path.name)
    if match is None:
        raise PdfMergeError(f"O arquivo não começa com o número da certidão: {path.name}")
    number = _certificate_number_text(match)
    if _certificate_sort_key(number)[0] not in range(1, 11):
        raise PdfMergeError(f"Número de certidão não reconhecido em {path.name}")
    return number


def merge_certificate_pdfs(paths: Iterable[Path], output: Path) -> PdfMergeResult:
    """Merge PDFs in certificate-number order and atomically create a new output."""
    ordered = sorted(
        (Path(path) for path in paths),
        key=lambda path: (
            _certificate_sort_key(_certificate_number(path)),
            path.name.casefold(),
            path.name,
        ),
    )
    if not ordered:
        raise PdfMergeError("Nenhum PDF de certidão foi selecionado.")
    writer = PdfWriter()
    expected_page_count = 0
    for path in ordered:
        if not path.is_file():
            raise PdfMergeError(f"O arquivo não foi encontrado: {path.name}")
        try:
            reader = PdfReader(path, strict=True)
            if reader.is_encrypted:
                raise PdfMergeError(f"O PDF está protegido por senha: {path.name}")
            page_count = len(reader.pages)
            if page_count == 0:
                raise PdfMergeError(f"O PDF não tem páginas: {path.name}")
            for page in reader.pages:
                writer.add_page(page)
            expected_page_count += page_count
        except PdfMergeError:
            raise
        except Exception as error:
            raise PdfMergeError(f"Não foi possível ler {path.name}: {error}") from error

    output = Path(output)
    if output.exists():
        raise PdfMergeError(f"O consolidado já existe e não será substituído: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".ged-", suffix=".pdf", dir=output.parent, delete=False
        ) as stream:
            temporary_path = Path(stream.name)
            writer.write(stream)
        check = PdfReader(temporary_path, strict=True)
        if check.is_encrypted or len(check.pages) != expected_page_count:
            raise PdfMergeError("A conferência do PDF consolidado falhou.")
        # Hard-link creation is atomic and fails if another run created output meanwhile.
        os.link(temporary_path, output)
        return PdfMergeResult(path=output, page_count=expected_page_count)
    except FileExistsError as error:
        raise PdfMergeError(f"O consolidado já existe e não será substituído: {output}") from error
    except PdfMergeError:
        raise
    except Exception as error:
        raise PdfMergeError(f"Não foi possível criar o consolidado: {error}") from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
