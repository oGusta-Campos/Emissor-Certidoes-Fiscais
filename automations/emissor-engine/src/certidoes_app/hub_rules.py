"""Application rules extracted from the 0.2.169 Qt forms, without presentation."""
from __future__ import annotations

import re
from dataclasses import fields, is_dataclass
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Any

from certidoes_app.domain import (
    CertificateKind, EmissionProperty, EmissionRequest, HolderType, LegalEntity,
    PropertyScope, PropertyType, RuralProperty, RuralPropertyOwner, Seller,
    certificate_label, certificate_number, certificate_order, eligible_items,
    holder_key, is_eligible,
)
from certidoes_app.order_folders import format_order_number, order_number_from_folder
from certidoes_app.settings import AppSettings


def camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(word.title() for word in rest)


def serialize(value: Any) -> Any:
    if isinstance(value, (Seller, LegalEntity, RuralPropertyOwner)):
        return holder_json(value)
    if is_dataclass(value):
        return {camel(field.name): serialize(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Enum): return value.value
    if isinstance(value, Path): return str(value)
    if isinstance(value, date): return value.isoformat()
    if isinstance(value, dict): return {str(key): serialize(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)): return [serialize(item) for item in value]
    return value


def text(data: dict, name: str, default: str = "", *, limit: int = 2048) -> str:
    value = data.get(name, default)
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValueError(f"Campo {name} inválido")
    return value.strip()


def array(data: dict, name: str, *, limit: int = 500) -> list:
    value = data.get(name, [])
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"Lista {name} inválida")
    return value


def object_value(value: Any) -> dict:
    if not isinstance(value, dict): raise ValueError("Objeto de dados inválido")
    return value


def boolean(data: dict, name: str, default: bool = False) -> bool:
    value = data.get(name, default)
    if not isinstance(value, bool): raise ValueError(f"Campo {name} inválido")
    return value


def numeric(data: dict, name: str) -> str:
    value = text(data, name, limit=32).replace(".", "").replace(" ", "")
    if not value.isascii() or not value.isdigit() or int(value) <= 0:
        raise ValueError(f"{name}: informe um número válido")
    return value


def absolute_path(data: dict, name: str) -> Path:
    value = Path(text(data, name, limit=32760))
    if not value.is_absolute(): raise ValueError("Informe uma pasta ou arquivo absoluto")
    return value


def holder_json(holder) -> dict:
    result = {"holderType": holder.holder_type.value, "name": holder.display_name, "document": holder.document}
    if isinstance(holder, Seller):
        result.update(motherName=holder.mother_name, birthDate=holder.birth_date.isoformat())
    return result


def parse_holder(data: dict):
    data = object_value(data)
    name = text(data, "name")
    document = text(data, "document", limit=32)
    holder_type = HolderType(text(data, "holderType"))
    if not name: raise ValueError("Informe o nome do outorgante")
    if holder_type == HolderType.LEGAL_ENTITY: return LegalEntity(name, document)
    mother = text(data, "motherName")
    if not mother: raise ValueError("Informe o nome da mãe; corrija o cadastro na API Tri7 e reconsulte o pedido")
    try: birth = date.fromisoformat(text(data, "birthDate", limit=10))
    except ValueError as error: raise ValueError("Data de nascimento inválida; corrija o cadastro na API Tri7") from error
    if birth > date.today(): raise ValueError("A data de nascimento não pode estar no futuro")
    return Seller(name, document, mother, birth)


def parse_owner(data: dict):
    data = object_value(data)
    return RuralPropertyOwner(text(data, "name"), text(data, "document", limit=32))


def parse_sellers(data: dict):
    sellers = tuple(parse_holder(item) for item in array(data, "sellers", limit=200))
    if len({holder_key(item) for item in sellers}) != len(sellers):
        raise ValueError("A lista de outorgantes contém documentos repetidos")
    return sellers


def _properties(data: dict, sellers: tuple, *, auto_match: bool) -> tuple:
    properties = []
    by_document = {holder.document: holder for holder in sellers}
    for item in array(data, "properties", limit=200):
        item = object_value(item)
        owners = tuple(parse_owner(owner) for owner in array(item, "owners", limit=200))
        selected = item.get("certificateHolder")
        primary = parse_holder(selected) if selected else None
        if primary is not None:
            if holder_key(primary) not in {holder_key(holder) for holder in sellers}:
                raise ValueError("O outorgante selecionado para o imóvel não pertence à emissão")
            primary = by_document[primary.document]
        if primary is None and auto_match:
            primary = next((by_document[owner.document] for owner in owners if owner.document in by_document), None)
        extras = []
        for extra in array(item, "additionalCertificateHolders", limit=200):
            owner = parse_owner(extra)
            if owner.document not in {candidate.document for candidate in owners}:
                raise ValueError("O proprietário adicional não consta nos dados do imóvel")
            extras.append(by_document.get(owner.document, owner))
        if boolean(item, "emitAllOwners", False):
            extras = [by_document.get(owner.document, owner) for owner in owners if primary is None or owner.document != primary.document]
        properties.append(EmissionProperty(
            matricula=numeric(item, "matricula"), property_type=PropertyType(text(item, "propertyType")),
            **{name: text(item, camel(name)) for name in ("street", "block", "lot", "neighborhood", "rural_code", "cib", "uf", "municipality")},
            owners=owners, certificate_holder=primary, additional_certificate_holders=tuple(extras),
        ))
    return tuple(properties)


def scope_for(properties: tuple, fallback: PropertyType) -> PropertyScope:
    types = {item.property_type for item in properties}
    if len(types) > 1: return PropertyScope.MIXED
    return PropertyScope(next(iter(types)).value if types else fallback.value)


def analyze_input(data: dict) -> dict:
    sellers = []
    warnings = []
    for raw_holder in array(data, "sellers", limit=200):
        try: sellers.append(parse_holder(raw_holder))
        except ValueError as error:
            warnings.append(f"{text(object_value(raw_holder), 'name')}: {error}")
    sellers = tuple(sellers)
    properties = _properties(data, sellers, auto_match=True)
    scope = scope_for(properties, PropertyType(text(data, "propertyType", "urban")))
    choices = []
    for item in properties:
        matches = [holder for holder in sellers if holder.document in {owner.document for owner in item.owners}]
        choices.append({"matricula": item.matricula, "candidates": serialize(sellers), "selectionRequired": item.certificate_holder is None})
        if not matches:
            warnings.append(f"Matrícula {item.matricula}: selecione um outorgante; proprietário não associado automaticamente.")
        if item.certificate_holder and item.owners and item.certificate_holder.document not in {owner.document for owner in item.owners}:
            warnings.append(f"Matrícula {item.matricula}: o outorgante selecionado não consta como proprietário; a seleção manual será usada.")
    return {
        "scope": scope.value, "properties": serialize(properties), "holderChoices": choices, "warnings": warnings,
        "certificates": [{"kind": kind.value, "label": certificate_label(kind, scope), "number": certificate_number(kind, scope), "available": any(is_eligible(holder, kind) for holder in sellers)} for kind in certificate_order(scope)],
    }


def build_request(data: dict, settings: AppSettings):
    object_value(data)
    sellers = parse_sellers(data)
    properties = _properties(data, sellers, auto_match=False)
    explicit_base = "baseDir" in data
    base = absolute_path(data, "baseDir") if explicit_base else settings.base_dir
    if not explicit_base and not base.is_dir():
        raise ValueError("A pasta de saída não está disponível. Volte à etapa Pedido e selecione uma pasta existente.")
    order_number = numeric(data, "orderNumber") if text(data, "orderNumber") else ""
    if not order_number: raise ValueError("Informe um número de pedido válido")
    formatted = format_order_number(order_number)
    existing_order = order_number_from_folder(base) if explicit_base else ""
    if existing_order and re.sub(r"\D", "", existing_order) != order_number:
        raise ValueError("A pasta selecionada pertence a outro pedido")
    create = boolean(data, "createOrderFolder", not bool(existing_order))
    # A caller may choose a destination directly, as in the original folder picker.
    if existing_order: create = False
    rural_data = data.get("ruralProperty")
    rural = None
    if rural_data is not None:
        rural_data = object_value(rural_data)
        rural = RuralProperty(**{name: text(rural_data, camel(name)) for name in ("rural_code", "cib", "uf", "municipality", "matricula")}, holder=parse_owner(rural_data["holder"]) if rural_data.get("holder") else None)
    request = EmissionRequest(
        order_number=formatted, sellers=sellers,
        certificates=frozenset(CertificateKind(value) for value in array(data, "certificates", limit=10)),
        create_order_folder=create, property_type=PropertyType(text(data, "propertyType", "urban")),
        properties=properties, rural_property=rural,
    )
    # Original SellerPage blocks unresolved urban owner selection before certificate stage.
    if any(item.property_type is PropertyType.URBAN and item.certificate_holder is None for item in properties):
        raise ValueError("Selecione um outorgante para cada imóvel urbano antes de avançar")
    return request, AppSettings(base, headless=settings.headless)


def order_folder(request: EmissionRequest, settings: AppSettings) -> Path:
    return settings.base_dir / f"Pedido {request.order_number.upper()}" if request.create_order_folder else settings.base_dir


def item_id(item) -> str:
    return ":".join((item.seller.holder_type.value, item.seller.document, item.kind.value, item.property.matricula if item.property else "", str(item.property_suffix)))


def item_json(item) -> dict:
    from certidoes_app.portal_links import portal_url_for
    return {"id": item_id(item), "holder": holder_json(item.seller), "kind": item.kind.value, "matricula": item.property.matricula if item.property else None, "propertySuffix": item.property_suffix, "portalUrl": portal_url_for(item)}


def result_json(result) -> dict:
    return {**item_json(result.item), "status": result.status.value, "message": result.message, "pdfPath": str(result.pdf_path) if result.pdf_path else None, "pdfCopies": [str(path) for path in result.pdf_copies]}
