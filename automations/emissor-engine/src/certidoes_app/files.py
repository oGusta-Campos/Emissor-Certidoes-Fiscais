from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path

from certidoes_app.domain import (
    CertificateKind,
    CertificateHolder,
    EmissionItem,
    Holder,
    PropertyScope,
    PropertyType,
    certificate_label,
    certificate_number,
    certificate_order,
    is_property_certificate,
)
from certidoes_app.ged_manifest import write_manifest


class InvalidPdfError(ValueError):
    pass


class UnsafePathError(ValueError):
    pass


_WINDOWS_INVALID = re.compile(r'[<>:"/\\|?*]')


def _filename_without_accents(value: str) -> str:
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")


def _sanitize_component(value: str) -> str:
    sanitized = _WINDOWS_INVALID.sub("_", value.strip().upper()).rstrip(". ")
    if not sanitized or sanitized in {".", ".."}:
        raise UnsafePathError("Nome inválido para criação da pasta")
    return sanitized


def validate_pdf(path: Path) -> None:
    if not path.is_file() or path.stat().st_size < 8:
        raise InvalidPdfError("O portal não forneceu um PDF válido")
    with path.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise InvalidPdfError("O portal não forneceu um PDF válido")


def _next_available(path: Path) -> Path:
    if not path.exists():
        return path
    index = 1
    while True:
        candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


class FileManager:
    def __init__(self, base_dir: Path, *, create_order_folder: bool = True) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.create_order_folder = create_order_folder

    def seller_dir(self, order_number: str, seller: CertificateHolder) -> Path:
        seller_component = _sanitize_component(seller.display_name)
        order_dir = self.base_dir
        if self.create_order_folder:
            order_component = _sanitize_component(order_number)
            order_dir = order_dir / f"Pedido {order_component}"
        target = order_dir / "Certidões" / seller_component
        resolved_target = target.resolve()
        if not resolved_target.is_relative_to(self.base_dir):
            raise UnsafePathError("A pasta calculada está fora da pasta-base")
        resolved_target.mkdir(parents=True, exist_ok=True)
        return resolved_target

    def reserve_pdf(
        self,
        order_number: str,
        seller: CertificateHolder,
        kind: CertificateKind,
        *,
        property_type: PropertyType = PropertyType.URBAN,
        property_scope: PropertyScope | None = None,
        property_suffix: int = 0,
        matricula: str | None = None,
        append_matricula: bool = False,
        filename_suffix: str = "",
    ) -> Path:
        scope = property_scope or (
            PropertyScope.RURAL
            if property_type is PropertyType.RURAL or is_property_certificate(kind)
            else PropertyScope.URBAN
        )
        safe_suffix = _WINDOWS_INVALID.sub(
            "_", str(filename_suffix).replace("\x00", "_").strip()
        )
        safe_suffix = safe_suffix.strip(" .")
        filename = _filename_without_accents(
            f"{certificate_label(kind, scope, property_suffix=property_suffix)}"
            f"{' - ' + safe_suffix if safe_suffix else ''}"
            f"{' - MATRICULA ' + matricula if append_matricula and matricula else ''}.pdf"
        )
        destination = self.seller_dir(order_number, seller) / filename
        return _next_available(destination)

    def reserve_error_pdf(
        self,
        order_number: str,
        seller: CertificateHolder,
        kind: CertificateKind,
        *,
        property_type: PropertyType = PropertyType.URBAN,
        property_scope: PropertyScope | None = None,
        property_suffix: int = 0,
        matricula: str | None = None,
        append_matricula: bool = False,
        filename_suffix: str = "",
    ) -> Path:
        scope = property_scope or (
            PropertyScope.RURAL
            if property_type is PropertyType.RURAL or is_property_certificate(kind)
            else PropertyScope.URBAN
        )
        safe_suffix = _WINDOWS_INVALID.sub(
            "_", str(filename_suffix).replace("\x00", "_").strip()
        )
        safe_suffix = safe_suffix.strip(" .")
        filename = _filename_without_accents(
            f"{certificate_label(kind, scope, property_suffix=property_suffix)}"
            f"{' - ' + safe_suffix if safe_suffix else ''}"
            f"{' - MATRICULA ' + matricula if append_matricula and matricula else ''}"
            " (erro na emissão).pdf"
        )
        destination = self.seller_dir(order_number, seller) / filename
        return _next_available(destination)

    def write_certificate_manifest(
        self,
        order_number: str,
        seller: Holder,
        expected_kinds: set[CertificateKind]
        | frozenset[CertificateKind]
        | Sequence[EmissionItem],
        property_type: PropertyType | PropertyScope,
        *,
        property_count: int = 1,
    ) -> Path:
        directory = self.seller_dir(order_number, seller)
        scope = (
            property_type
            if isinstance(property_type, PropertyScope)
            else PropertyScope.RURAL
            if property_type is PropertyType.RURAL
            else PropertyScope.URBAN
        )
        if isinstance(expected_kinds, (set, frozenset)):
            selected_kinds = [
                kind for kind in certificate_order(scope) if kind in expected_kinds
            ]
            entries = [
                {
                    "kind": kind.name,
                    "number": str(certificate_number(kind, scope)),
                    "label": certificate_label(kind, scope),
                }
                for kind in selected_kinds
            ]
        else:
            entries = [
                {
                    "kind": item.kind.name,
                    "number": _certificate_number_text(item, scope),
                    "label": certificate_label(
                        item.kind, scope, property_suffix=item.property_suffix
                    ),
                    **(
                        {"matricula": item.property.matricula}
                        if item.property is not None
                        and is_property_certificate(item.kind)
                        else {}
                    ),
                }
                for item in expected_kinds
            ]
        payload = {
            "schema_version": 2,
            "property_scope": scope.value,
            "property_type": (
                PropertyType.RURAL.value
                if scope is PropertyScope.RURAL
                else PropertyType.URBAN.value
            ),
            "property_count": max(1, int(property_count)),
            "certificate_kinds": [entry["kind"] for entry in entries],
            "expected_numbers": [entry["number"] for entry in entries],
            "certificate_labels": [entry["label"] for entry in entries],
        }
        return write_manifest(directory, payload)


def _certificate_number_text(
    item: EmissionItem, scope: PropertyScope
) -> str:
    base = str(certificate_number(item.kind, scope))
    if item.kind is CertificateKind.MUNICIPAL_PROPERTY and item.property_suffix > 0:
        return f"{base}.{item.property_suffix}"
    return base
