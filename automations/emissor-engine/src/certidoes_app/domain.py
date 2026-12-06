from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path


def is_valid_cpf(cpf: str) -> bool:
    if len(cpf) != 11 or len(set(cpf)) == 1:
        return False

    digits = [int(character) for character in cpf]
    for check_index in (9, 10):
        weight = check_index + 1
        total = sum(digit * (weight - index) for index, digit in enumerate(digits[:check_index]))
        expected = (total * 10 % 11) % 10
        if digits[check_index] != expected:
            return False
    return True


def is_valid_cnpj(cnpj: str) -> bool:
    if len(cnpj) != 14 or len(set(cnpj)) == 1:
        return False
    digits = [int(character) for character in cnpj]
    weights = (
        (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2),
        (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2),
    )
    for check_index, check_weights in zip((12, 13), weights, strict=True):
        remainder = sum(
            digit * weight
            for digit, weight in zip(digits[:check_index], check_weights, strict=True)
        ) % 11
        expected = 0 if remainder < 2 else 11 - remainder
        if digits[check_index] != expected:
            return False
    return True


class HolderType(StrEnum):
    NATURAL_PERSON = "PF"
    LEGAL_ENTITY = "PJ"


class CertificateKind(StrEnum):
    FEDERAL = "FEDERAL"
    LABOR = "LABOR"
    STATE = "STATE"
    TJGO_FIRST = "TJGO_FIRST"
    TJGO_SECOND = "TJGO_SECOND"
    MUNICIPAL_PROPERTY = "MUNICIPAL_PROPERTY"
    MUNICIPAL_CONTRIBUTOR = "MUNICIPAL_CONTRIBUTOR"
    TRF = "TRF"
    RURAL_ITR = "RURAL_ITR"
    RURAL_CCIR = "RURAL_CCIR"


class PropertyType(StrEnum):
    URBAN = "urban"
    RURAL = "rural"


class PropertyScope(StrEnum):
    URBAN = "urban"
    RURAL = "rural"
    MIXED = "mixed"


_CERTIFICATE_NAMES = {
    CertificateKind.FEDERAL: "CERTIDAO DE DÉBITO FEDERAL",
    CertificateKind.LABOR: "CERTIDAO DE DÉBITO TRABALHISTA",
    CertificateKind.STATE: "CERTIDAO DE DÉBITO ESTADUAL",
    CertificateKind.TJGO_FIRST: "FEITOS AJUIZADOS ESTADUAL 1º GRAU",
    CertificateKind.TJGO_SECOND: "FEITOS AJUIZADOS ESTADUAL 2º GRAU",
    CertificateKind.MUNICIPAL_PROPERTY: "CERTIDAO DE DÉBITO IMÓVEL",
    CertificateKind.MUNICIPAL_CONTRIBUTOR: "CERTIDAO DE DÉBITO CONTRIBUINTE",
    CertificateKind.TRF: "CERTIDÃO TRF",
    CertificateKind.RURAL_ITR: "CERTIDÃO DE IMÓVEL RURAL (ITR)",
    CertificateKind.RURAL_CCIR: "CERTIFICADO DE CADASTRO DO IMÓVEL RURAL (CCIR)",
}

_URBAN_CERTIFICATE_ORDER = (
    CertificateKind.FEDERAL,
    CertificateKind.LABOR,
    CertificateKind.STATE,
    CertificateKind.TJGO_FIRST,
    CertificateKind.TJGO_SECOND,
    CertificateKind.MUNICIPAL_PROPERTY,
    CertificateKind.MUNICIPAL_CONTRIBUTOR,
    CertificateKind.TRF,
)
_RURAL_CERTIFICATE_ORDER = (
    CertificateKind.FEDERAL,
    CertificateKind.LABOR,
    CertificateKind.STATE,
    CertificateKind.TJGO_FIRST,
    CertificateKind.TJGO_SECOND,
    CertificateKind.MUNICIPAL_CONTRIBUTOR,
    CertificateKind.TRF,
    CertificateKind.RURAL_ITR,
    CertificateKind.RURAL_CCIR,
)
_MIXED_CERTIFICATE_ORDER = (
    CertificateKind.FEDERAL,
    CertificateKind.LABOR,
    CertificateKind.STATE,
    CertificateKind.TJGO_FIRST,
    CertificateKind.TJGO_SECOND,
    CertificateKind.MUNICIPAL_PROPERTY,
    CertificateKind.MUNICIPAL_CONTRIBUTOR,
    CertificateKind.TRF,
    CertificateKind.RURAL_ITR,
    CertificateKind.RURAL_CCIR,
)
_PROPERTY_CERTIFICATES = frozenset(
    {CertificateKind.RURAL_ITR, CertificateKind.RURAL_CCIR}
)
_PROPERTY_SCOPED_CERTIFICATES = _PROPERTY_CERTIFICATES | frozenset(
    {CertificateKind.MUNICIPAL_PROPERTY}
)


def certificate_order(
    scope: PropertyScope | PropertyType,
) -> tuple[CertificateKind, ...]:
    if scope is PropertyScope.MIXED:
        return _MIXED_CERTIFICATE_ORDER
    return (
        _RURAL_CERTIFICATE_ORDER
        if scope is PropertyScope.RURAL or scope is PropertyType.RURAL
        else _URBAN_CERTIFICATE_ORDER
    )


def certificate_number(
    kind: CertificateKind,
    scope: PropertyScope | PropertyType,
) -> int:
    try:
        return certificate_order(scope).index(kind) + 1
    except ValueError as error:
        raise ValueError("A certidão não pertence ao tipo de imóvel selecionado") from error


def certificate_label(
    kind: CertificateKind,
    scope: PropertyScope | PropertyType,
    *,
    property_suffix: int = 0,
) -> str:
    number = str(certificate_number(kind, scope))
    if kind is CertificateKind.MUNICIPAL_PROPERTY and property_suffix > 0:
        number += f".{property_suffix}"
    return f"{number}- {_CERTIFICATE_NAMES[kind]}"


def is_property_certificate(kind: CertificateKind) -> bool:
    return kind in _PROPERTY_CERTIFICATES


def is_property_scoped_certificate(kind: CertificateKind) -> bool:
    return kind in _PROPERTY_SCOPED_CERTIFICATES


class EmissionStatus(StrEnum):
    WAITING = "Aguardando"
    EMITTING = "Emitindo"
    OPENING_PORTAL = "Abrindo portal"
    FILLING = "Preenchendo dados"
    WAITING_USER = "Aguardando usu\u00e1rio/CAPTCHA"
    WAITING_DOWNLOAD = "Aguardando download"
    ORGANIZING = "Organizando arquivo"
    COMPLETED = "Concluída"
    CAPTURED_ERROR = "Erro salvo"
    SKIPPED = "Pulada"
    ERROR = "Erro"
    MANUAL_ATTENTION = "Requer atenção manual"


@dataclass(frozen=True, slots=True)
class Seller:
    full_name: str
    cpf: str
    mother_name: str
    birth_date: date

    def __post_init__(self) -> None:
        normalized_cpf = re.sub(r"\D", "", self.cpf)
        if not is_valid_cpf(normalized_cpf):
            raise ValueError("CPF inválido")
        object.__setattr__(self, "cpf", normalized_cpf)

    @property
    def display_name(self) -> str:
        return self.full_name

    @property
    def document(self) -> str:
        return self.cpf

    @property
    def holder_type(self) -> HolderType:
        return HolderType.NATURAL_PERSON


@dataclass(frozen=True, slots=True)
class LegalEntity:
    legal_name: str
    cnpj: str

    def __post_init__(self) -> None:
        legal_name = self.legal_name.strip()
        if not legal_name:
            raise ValueError("Informe a razão social")
        normalized_cnpj = re.sub(r"\D", "", self.cnpj)
        if not is_valid_cnpj(normalized_cnpj):
            raise ValueError("CNPJ inválido")
        object.__setattr__(self, "legal_name", legal_name)
        object.__setattr__(self, "cnpj", normalized_cnpj)

    @property
    def display_name(self) -> str:
        return self.legal_name

    @property
    def document(self) -> str:
        return self.cnpj

    @property
    def holder_type(self) -> HolderType:
        return HolderType.LEGAL_ENTITY


Holder = Seller | LegalEntity


@dataclass(frozen=True, slots=True)
class RuralPropertyOwner:
    full_name: str
    document: str

    def __post_init__(self) -> None:
        full_name = self.full_name.strip()
        document = re.sub(r"\D", "", self.document)
        if not full_name:
            raise ValueError("Nome do titular do imóvel rural inválido")
        if len(document) not in {11, 14}:
            raise ValueError("CPF/CNPJ do titular do imóvel rural inválido")
        object.__setattr__(self, "full_name", full_name)
        object.__setattr__(self, "document", document)

    @property
    def display_name(self) -> str:
        return self.full_name

    @property
    def holder_type(self) -> HolderType:
        return (
            HolderType.LEGAL_ENTITY
            if len(self.document) == 14
            else HolderType.NATURAL_PERSON
        )


CertificateHolder = Holder | RuralPropertyOwner


@dataclass(frozen=True, slots=True)
class EmissionProperty:
    matricula: str
    property_type: PropertyType
    street: str = ""
    block: str = ""
    lot: str = ""
    neighborhood: str = ""
    rural_code: str = ""
    cib: str = ""
    uf: str = ""
    municipality: str = ""
    owners: tuple[RuralPropertyOwner, ...] = ()
    certificate_holder: Holder | None = None
    additional_certificate_holders: tuple[CertificateHolder, ...] = ()

    def __post_init__(self) -> None:
        matricula = re.sub(r"\D", "", self.matricula)
        if not matricula or int(matricula) <= 0:
            raise ValueError("Matrícula do imóvel inválida")
        if not isinstance(self.property_type, PropertyType):
            raise ValueError("Tipo do imóvel inválido")
        object.__setattr__(self, "matricula", matricula)
        for name in (
            "street",
            "block",
            "lot",
            "neighborhood",
            "rural_code",
            "cib",
            "uf",
            "municipality",
        ):
            object.__setattr__(self, name, str(getattr(self, name) or "").strip())
        object.__setattr__(self, "owners", tuple(self.owners))
        if self.certificate_holder is not None and not isinstance(
            self.certificate_holder, (Seller, LegalEntity)
        ):
            raise ValueError("Outorgante da certidão do imóvel inválido")
        additional_holders = tuple(self.additional_certificate_holders)
        if any(
            not isinstance(holder, (Seller, LegalEntity, RuralPropertyOwner))
            for holder in additional_holders
        ):
            raise ValueError("Proprietário adicional da certidão do imóvel inválido")
        if self.certificate_holder is not None:
            primary_key = holder_key(self.certificate_holder)
            additional_keys = [holder_key(holder) for holder in additional_holders]
            if (
                primary_key in additional_keys
                or len(set(additional_keys)) != len(additional_keys)
            ):
                raise ValueError("A lista de proprietários adicionais contém repetidos")
        object.__setattr__(self, "additional_certificate_holders", additional_holders)


def holder_key(holder: CertificateHolder) -> tuple[HolderType, str]:
    return holder.holder_type, holder.document


def sensitive_values(holder: CertificateHolder) -> tuple[str, ...]:
    values = [holder.document, holder.display_name]
    if isinstance(holder, Seller):
        values.extend(
            (holder.mother_name, holder.birth_date.strftime("%d/%m/%Y"))
        )
    return tuple(value for value in values if value)


def is_eligible(holder: Holder, kind: CertificateKind) -> bool:
    return not (
        isinstance(holder, LegalEntity)
        and kind is CertificateKind.TJGO_FIRST
    )


@dataclass(frozen=True, slots=True)
class RuralProperty:
    rural_code: str = ""
    cib: str = ""
    uf: str = ""
    municipality: str = ""
    holder: RuralPropertyOwner | None = None
    matricula: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "rural_code", self.rural_code.strip())
        object.__setattr__(self, "cib", self.cib.strip())
        object.__setattr__(self, "uf", self.uf.strip())
        object.__setattr__(self, "municipality", self.municipality.strip())
        matricula = re.sub(r"\D", "", self.matricula)
        if matricula and int(matricula) <= 0:
            raise ValueError("Matrícula do imóvel rural inválida")
        object.__setattr__(self, "matricula", matricula)
        if self.holder is not None and not isinstance(self.holder, RuralPropertyOwner):
            raise ValueError("Titular do imóvel rural inválido")

    def sensitive_values(self) -> tuple[str, ...]:
        values = [self.rural_code, self.cib]
        if self.holder is not None:
            values.extend((self.holder.document, self.holder.display_name))
        return tuple(value for value in values if value)


@dataclass(frozen=True, slots=True)
class EmissionRequest:
    order_number: str
    sellers: tuple[Holder, ...]
    certificates: frozenset[CertificateKind]
    create_order_folder: bool = True
    property_type: PropertyType = PropertyType.URBAN
    rural_property: RuralProperty | None = None
    properties: tuple[EmissionProperty, ...] = ()

    def __post_init__(self) -> None:
        order_number = self.order_number.strip()
        if (
            (not order_number and self.create_order_folder)
            or ".." in order_number
            or any(character in order_number for character in '<>:"/\\|?*')
        ):
            raise ValueError("Número do pedido inválido")
        if not self.sellers:
            raise ValueError("Informe ao menos um vendedor")
        if not self.certificates:
            raise ValueError("Selecione ao menos uma certidão")
        if not isinstance(self.property_type, PropertyType):
            raise ValueError("Tipo do imóvel inválido")
        properties = tuple(self.properties)
        if any(not isinstance(item, EmissionProperty) for item in properties):
            raise ValueError("A lista de imóveis do pedido é inválida")
        seen_matriculas: set[str] = set()
        for item in properties:
            if item.matricula in seen_matriculas:
                raise ValueError("A lista de imóveis contém matrículas repetidas")
            seen_matriculas.add(item.matricula)
        object.__setattr__(self, "properties", properties)
        scope = self.property_scope
        urban_properties = tuple(
            item for item in properties if item.property_type is PropertyType.URBAN
        )
        rural_properties = tuple(
            item for item in properties if item.property_type is PropertyType.RURAL
        )
        if CertificateKind.MUNICIPAL_PROPERTY in self.certificates:
            if scope is PropertyScope.RURAL:
                raise ValueError("A certidão de imóvel urbano não se aplica a imóvel rural")
            if properties and not urban_properties:
                raise ValueError("O pedido não possui imóvel urbano para emitir a certidão 6")
            if any(item.certificate_holder is None for item in urban_properties):
                raise ValueError(
                    "Selecione o outorgante responsável por cada imóvel urbano da certidão 6"
                )
        if any(kind in self.certificates for kind in _PROPERTY_CERTIFICATES):
            if scope is PropertyScope.URBAN:
                raise ValueError("As certidões rurais não se aplicam a imóvel urbano")
            if properties and not rural_properties:
                raise ValueError("O pedido não possui imóvel rural para emitir ITR/CCIR")
        if scope in {PropertyScope.RURAL, PropertyScope.MIXED}:
            if CertificateKind.MUNICIPAL_PROPERTY in self.certificates:
                if scope is PropertyScope.RURAL:
                    raise ValueError("A certidão de imóvel urbano não se aplica a imóvel rural")
            rural = self.rural_property or RuralProperty()
            if rural_properties:
                for item in rural_properties:
                    if (
                        CertificateKind.RURAL_ITR in self.certificates
                        and not item.cib
                    ):
                        raise ValueError(
                            f"A matrícula {item.matricula} está sem CIB para emitir a certidão ITR"
                        )
                    if CertificateKind.RURAL_CCIR in self.certificates:
                        if not item.rural_code:
                            raise ValueError(
                                f"A matrícula {item.matricula} está sem Código do Imóvel Rural para emitir o CCIR"
                            )
                        if re.fullmatch(r"\d{13}", item.rural_code) is None:
                            raise ValueError(
                                f"O Código do Imóvel Rural da matrícula {item.matricula} "
                                "deve conter 13 números, conforme o portal CCIR"
                            )
                        if not item.uf or not item.municipality:
                            raise ValueError(
                                f"Informe a UF e o Município Sede da matrícula {item.matricula} "
                                "para emitir o CCIR"
                            )
                        if item.certificate_holder is None:
                            raise ValueError(
                                f"Selecione o outorgante titular do CCIR da matrícula {item.matricula}"
                            )
            else:
                if CertificateKind.RURAL_ITR in self.certificates and not rural.cib:
                    raise ValueError("Informe o CIB para emitir a certidão ITR")
                if CertificateKind.RURAL_CCIR in self.certificates:
                    if not rural.rural_code:
                        raise ValueError("Informe o Código do Imóvel Rural para emitir o CCIR")
                    if re.fullmatch(r"\d{13}", rural.rural_code) is None:
                        raise ValueError(
                            "O Código do Imóvel Rural deve conter 13 números, conforme o portal CCIR"
                        )
                    if not rural.uf or not rural.municipality:
                        raise ValueError("Informe a UF e o Município Sede para emitir o CCIR")
                    if rural.holder is None:
                        raise ValueError("Selecione o titular declarante para emitir o CCIR")
            object.__setattr__(self, "rural_property", rural)
        object.__setattr__(self, "order_number", order_number)

    @property
    def property_scope(self) -> PropertyScope:
        types = {item.property_type for item in self.properties}
        if types == {PropertyType.URBAN, PropertyType.RURAL}:
            return PropertyScope.MIXED
        if types == {PropertyType.RURAL}:
            return PropertyScope.RURAL
        if types == {PropertyType.URBAN}:
            return PropertyScope.URBAN
        return (
            PropertyScope.RURAL
            if self.property_type is PropertyType.RURAL
            else PropertyScope.URBAN
        )


@dataclass(frozen=True, slots=True)
class EmissionItem:
    seller: CertificateHolder
    kind: CertificateKind
    property: EmissionProperty | None = None
    property_suffix: int = 0


def eligible_items(request: EmissionRequest) -> tuple[EmissionItem, ...]:
    scope = request.property_scope
    ordered_kinds = certificate_order(scope)
    personal_items = tuple(
        EmissionItem(holder, kind)
        for holder in request.sellers
        for kind in ordered_kinds
        if kind in request.certificates
        and not is_property_scoped_certificate(kind)
        and is_eligible(holder, kind)
    )
    urban_items: tuple[EmissionItem, ...] = ()
    if CertificateKind.MUNICIPAL_PROPERTY in request.certificates:
        urban_properties = tuple(
            item for item in request.properties
            if item.property_type is PropertyType.URBAN
        )
        if urban_properties:
            urban_item_list: list[EmissionItem] = []
            for index, item in enumerate(urban_properties):
                primary_holder = item.certificate_holder
                if primary_holder is None:
                    continue  # validated by EmissionRequest
                for holder in (
                    primary_holder,
                    *item.additional_certificate_holders,
                ):
                    urban_item_list.append(
                        EmissionItem(
                            holder,
                            CertificateKind.MUNICIPAL_PROPERTY,
                            property=item,
                            property_suffix=index,
                        )
                    )
            urban_items = tuple(urban_item_list)
        elif not request.properties:
            # Preserve compatibility for manually built requests without API data.
            urban_items = tuple(
                EmissionItem(holder, CertificateKind.MUNICIPAL_PROPERTY)
                for holder in request.sellers
            )
    rural_kinds = tuple(
        kind for kind in ordered_kinds
        if kind in request.certificates and is_property_certificate(kind)
    )
    rural_items: tuple[EmissionItem, ...] = ()
    if rural_kinds:
        rural_properties = tuple(
            item for item in request.properties
            if item.property_type is PropertyType.RURAL
        )
        if request.properties and not rural_properties:
            raise ValueError("O pedido não possui imóvel rural para as certidões selecionadas")
        if not request.properties and request.property_type is not PropertyType.RURAL:
            raise ValueError("Não há matrícula rural selecionada para emitir ITR/CCIR")
        rural_item_list: list[EmissionItem] = []
        if rural_properties:
            representative = request.sellers[0]
            for rural_property in rural_properties:
                if CertificateKind.RURAL_ITR in rural_kinds:
                    rural_item_list.append(
                        EmissionItem(
                            representative,
                            CertificateKind.RURAL_ITR,
                            property=rural_property,
                        )
                    )
                if CertificateKind.RURAL_CCIR in rural_kinds:
                    primary_holder = rural_property.certificate_holder
                    if primary_holder is not None:
                        rural_item_list.extend(
                            EmissionItem(holder, CertificateKind.RURAL_CCIR, property=rural_property)
                            for holder in (
                                primary_holder,
                                *rural_property.additional_certificate_holders,
                            )
                        )
        else:
            selected_owner = (
                request.rural_property.holder
                if request.rural_property is not None
                else None
            )
            representative = next(
                (
                    seller for seller in request.sellers
                    if selected_owner is not None and seller.document == selected_owner.document
                ),
                request.sellers[0],
            )
            for kind in rural_kinds:
                rural_item_list.append(EmissionItem(representative, kind))
        rural_items = tuple(rural_item_list)
    return personal_items + urban_items + rural_items


@dataclass(frozen=True, slots=True)
class EmissionResult:
    item: EmissionItem
    status: EmissionStatus
    message: str = ""
    pdf_path: Path | None = None
    pdf_copies: tuple[Path, ...] = ()

    @classmethod
    def waiting(cls, item: EmissionItem) -> "EmissionResult":
        return cls(item=item, status=EmissionStatus.WAITING)

    @classmethod
    def emitting(cls, item: EmissionItem) -> "EmissionResult":
        return cls(item=item, status=EmissionStatus.EMITTING)

    @classmethod
    def completed(
        cls,
        item: EmissionItem,
        pdf_path: Path,
        pdf_copies: tuple[Path, ...] = (),
    ) -> "EmissionResult":
        return cls(
            item=item,
            status=EmissionStatus.COMPLETED,
            pdf_path=pdf_path,
            pdf_copies=tuple(pdf_copies),
        )

    @classmethod
    def captured_error(cls, item: EmissionItem, pdf_path: Path) -> "EmissionResult":
        return cls(
            item=item,
            status=EmissionStatus.CAPTURED_ERROR,
            message="Página de erro salva em PDF.",
            pdf_path=pdf_path,
        )

    @classmethod
    def skipped(
        cls,
        item: EmissionItem,
        message: str = "Pulada pelo usuário.",
    ) -> "EmissionResult":
        return cls(item=item, status=EmissionStatus.SKIPPED, message=message)

    @classmethod
    def error(cls, item: EmissionItem, message: str) -> "EmissionResult":
        return cls(item=item, status=EmissionStatus.ERROR, message=message)

    @classmethod
    def manual_attention(cls, item: EmissionItem, message: str) -> "EmissionResult":
        return cls(item=item, status=EmissionStatus.MANUAL_ATTENTION, message=message)
