from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

from certidoes_app.domain import HolderType, is_valid_cnpj, is_valid_cpf
from certidoes_app.property_api import (
    PropertyApiCredentials,
    PropertyAddressPreview,
    _login,
    _request_json,
)


@dataclass(frozen=True, slots=True)
class ActOutorgante:
    name: str
    document: str
    holder_type: HolderType
    mother_name: str = ""
    birth_date: date | None = None


@dataclass(frozen=True, slots=True)
class ActOrderProperty:
    matricula: str
    address: PropertyAddressPreview


@dataclass(frozen=True, slots=True)
class ActOrderData:
    outorgantes: tuple[ActOutorgante, ...]
    matriculas: tuple[str, ...]
    properties: tuple[ActOrderProperty, ...] = ()


def _normalized_role(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(character for character in text if not unicodedata.combining(character))


def _has_party_role(value: object, expected_role: str) -> bool:
    role = _normalized_role(value).upper()
    return any(
        segment.strip() == expected_role
        for segment in re.split(r"[/,;|]", role)
    )


def _is_outorgante(value: object) -> bool:
    return _has_party_role(value, "OUTORGANTE")


def _is_permutante(value: object) -> bool:
    return _has_party_role(value, "PERMUTANTE")


def _is_permuta(payload: dict) -> bool:
    act = payload.get("ato")
    act = act if isinstance(act, dict) else {}
    act_type = act.get("tipo")
    act_type = act_type if isinstance(act_type, dict) else {}
    description = _normalized_role(act_type.get("descricao")).strip().upper()
    return description == "PERMUTA"


def _is_divisao_amigavel_com_excedente(payload: dict) -> bool:
    act = payload.get("ato")
    act = act if isinstance(act, dict) else {}
    act_type = act.get("tipo")
    act_type = act_type if isinstance(act_type, dict) else {}
    description = " ".join(
        _normalized_role(act_type.get("descricao")).strip().upper().split()
    )
    return description in {
        "DIVISAO AMIGAVEL COM EXCEDENTE",
        "DIVISAO AMIGAVEL COM EXEDENTE",
    }


def _is_inventario_partilha(payload: dict) -> bool:
    act = payload.get("ato")
    act = act if isinstance(act, dict) else {}
    act_type = act.get("tipo")
    act_type = act_type if isinstance(act_type, dict) else {}
    description = " ".join(
        _normalized_role(act_type.get("descricao")).strip().upper().split()
    )
    return description == "INVENTARIO E PARTILHA"


def _is_outorgante_outorgado(value: object) -> bool:
    role = _normalized_role(value).strip().upper()
    role = re.sub(r"[\s_-]+", "/", role)
    return any(
        segment.strip() == "OUTORGANTE/OUTORGADO"
        for segment in re.split(r"[,;|]", role)
    )


def _parse_birth_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if len(normalized) < 10:
        return None
    try:
        return date.fromisoformat(normalized[:10])
    except ValueError:
        return None


def parse_act_outorgantes(payload: dict) -> tuple[ActOutorgante, ...]:
    is_permuta = _is_permuta(payload)
    is_divisao_amigavel = _is_divisao_amigavel_com_excedente(payload)
    is_inventario = _is_inventario_partilha(payload)
    parties = payload.get("partes")
    if not isinstance(parties, dict):
        raise ValueError("A API Tri7 não retornou as partes do pedido.")
    listed = parties.get("lista")
    details = parties.get("detalhes")
    if not isinstance(listed, list) or not isinstance(details, list):
        raise ValueError("A API Tri7 retornou uma lista de partes inválida.")

    detail_by_person: dict[object, dict] = {}
    for detail in details:
        if isinstance(detail, dict):
            person_id = detail.get("pessoa_id")
            if person_id is not None:
                detail_by_person[person_id] = detail

    outorgantes: list[ActOutorgante] = []
    seen_documents: set[str] = set()
    for party in listed:
        if not isinstance(party, dict):
            continue
        party_role = party.get("papel")
        if is_permuta:
            is_relevant_party = _is_permutante(party_role)
        elif is_divisao_amigavel:
            is_relevant_party = _is_outorgante_outorgado(party_role)
        elif is_inventario:
            is_relevant_party = any(
                _has_party_role(party_role, role)
                for role in (
                    "FALECIDO_A_CESDI", "HERDEIRO_A",
                    "VIUVO(A)", "VIUVO_A", "VIUVO", "VIUVA",
                )
            )
        else:
            is_relevant_party = _is_outorgante(party_role)
        if not is_relevant_party:
            continue
        detail = detail_by_person.get(party.get("pessoa_id"))
        if detail is None:
            continue
        identification = detail.get("identificacao")
        if not isinstance(identification, dict):
            continue
        document = re.sub(r"\D", "", str(identification.get("cpf_cnpj") or ""))
        if len(document) == 11 and is_valid_cpf(document):
            holder_type = HolderType.NATURAL_PERSON
        elif len(document) == 14 and is_valid_cnpj(document):
            holder_type = HolderType.LEGAL_ENTITY
        else:
            continue
        name = str(identification.get("nome") or party.get("nome") or "").strip()
        if not name or document in seen_documents:
            continue
        seen_documents.add(document)
        mother_name = (
            str(identification.get("nome_mae") or "").strip()
            if holder_type is HolderType.NATURAL_PERSON
            else ""
        )
        birth_date = (
            _parse_birth_date(identification.get("data_nascimento"))
            if holder_type is HolderType.NATURAL_PERSON
            else None
        )
        outorgantes.append(
            ActOutorgante(name, document, holder_type, mother_name, birth_date)
        )
    return tuple(outorgantes)


def parse_act_order_data(payload: dict) -> ActOrderData:
    raw_properties = payload.get("imoveis")
    if isinstance(raw_properties, dict):
        properties = [raw_properties]
    elif isinstance(raw_properties, list):
        properties = raw_properties
    else:
        properties = []

    matriculas: list[str] = []
    properties_by_matricula: dict[str, PropertyAddressPreview] = {}
    for property_record in properties:
        if not isinstance(property_record, dict):
            continue
        registration = property_record.get("registro")
        if not isinstance(registration, dict):
            continue
        raw_number = registration.get("matricula")
        digits = re.sub(r"\D", "", str(raw_number or ""))
        normalized_matricula = str(int(digits)) if digits and int(digits) > 0 else ""
        if normalized_matricula and normalized_matricula not in matriculas:
            matriculas.append(normalized_matricula)
        if not digits or int(digits) <= 0:
            continue
        location = property_record.get("localizacao")
        location = location if isinstance(location, dict) else {}
        characteristics = property_record.get("caracteristicas")
        characteristics = characteristics if isinstance(characteristics, dict) else {}
        raw_inscriptions = (
            characteristics.get("inscricoes_municipais")
            or characteristics.get("inscricao_municipal")
            or characteristics.get("inscricao")
        )
        if isinstance(raw_inscriptions, (list, tuple)):
            inscriptions = tuple(
                dict.fromkeys(
                    str(value).strip()
                    for value in raw_inscriptions
                    if value is not None and str(value).strip()
                )
            )
        elif raw_inscriptions is not None and str(raw_inscriptions).strip():
            inscriptions = (str(raw_inscriptions).strip(),)
        else:
            inscriptions = ()
        current = PropertyAddressPreview(
            street=str(location.get("logradouro") or "").strip(),
            block=str(characteristics.get("quadra") or "").strip(),
            lot=str(characteristics.get("lote") or "").strip(),
            neighborhood=str(location.get("bairro") or "").strip(),
            city=str(location.get("cidade") or location.get("municipio") or "").strip(),
            number=str(location.get("numero") or "").strip(),
            complement=str(location.get("complemento") or "").strip(),
            municipal_inscriptions=inscriptions,
        )
        previous = properties_by_matricula.get(
            normalized_matricula, PropertyAddressPreview()
        )
        properties_by_matricula[normalized_matricula] = PropertyAddressPreview(
            street=current.street or previous.street,
            block=current.block or previous.block,
            lot=current.lot or previous.lot,
            neighborhood=current.neighborhood or previous.neighborhood,
            city=current.city or previous.city,
            number=current.number or previous.number,
            complement=current.complement or previous.complement,
            municipal_inscriptions=(
                current.municipal_inscriptions or previous.municipal_inscriptions
            ),
        )

    return ActOrderData(
        parse_act_outorgantes(payload),
        tuple(matriculas),
        tuple(
            ActOrderProperty(matricula, preview)
            for matricula, preview in properties_by_matricula.items()
        ),
    )


def lookup_act_order_data(
    credentials: PropertyApiCredentials,
    order_number: str,
) -> ActOrderData:
    credentials.validate()
    normalized_order = order_number.strip()
    if not re.fullmatch(r"[0-9.]+", normalized_order):
        raise ValueError("Informe um número de pedido válido para consultar na API Tri7.")
    digits = re.sub(r"\D", "", normalized_order)
    if not digits or int(digits) <= 0:
        raise ValueError("Informe um número de pedido válido para consultar na API Tri7.")
    token = _login(credentials)
    payload = _request_json(
        f"/api/v1/notas/ato/{int(digits)}",
        token=token,
        base_url=credentials.base_url,
        not_found_message="O pedido informado não foi encontrado na API Tri7.",
    )
    return parse_act_order_data(payload)


def lookup_act_outorgantes(
    credentials: PropertyApiCredentials,
    order_number: str,
) -> tuple[ActOutorgante, ...]:
    return lookup_act_order_data(credentials, order_number).outorgantes
