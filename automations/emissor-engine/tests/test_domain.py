from datetime import date
from pathlib import Path

import pytest

from certidoes_app.domain import (
    CertificateKind,
    EmissionItem,
    EmissionRequest,
    EmissionResult,
    EmissionStatus,
    HolderType,
    LegalEntity,
    Seller,
    eligible_items,
    holder_key,
)


def test_assisted_browser_statuses_have_clear_panel_labels() -> None:
    assert EmissionStatus.OPENING_PORTAL.value == "Abrindo portal"
    assert EmissionStatus.FILLING.value == "Preenchendo dados"
    assert EmissionStatus.WAITING_USER.value == "Aguardando usu\u00e1rio/CAPTCHA"
    assert EmissionStatus.WAITING_DOWNLOAD.value == "Aguardando download"
    assert EmissionStatus.ORGANIZING.value == "Organizando arquivo"


def test_seller_normalizes_cpf() -> None:
    seller = Seller(
        full_name="Maria de Souza",
        cpf="529.982.247-25",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )

    assert seller.cpf == "52998224725"


def test_seller_rejects_invalid_cpf() -> None:
    with pytest.raises(ValueError, match="CPF inválido"):
        Seller(
            full_name="Maria de Souza",
            cpf="111.111.111-11",
            mother_name="Ana de Souza",
            birth_date=date(1980, 5, 2),
        )


def test_legal_entity_normalizes_and_validates_cnpj() -> None:
    company = LegalEntity(
        legal_name="Empresa Exemplo Ltda",
        cnpj="11.222.333/0001-81",
    )

    assert company.cnpj == "11222333000181"
    assert company.display_name == "Empresa Exemplo Ltda"
    assert company.document == "11222333000181"
    assert company.holder_type is HolderType.LEGAL_ENTITY
    assert holder_key(company) == (HolderType.LEGAL_ENTITY, "11222333000181")


@pytest.mark.parametrize("cnpj", ["11.111.111/1111-11", "11.222.333/0001-82"])
def test_legal_entity_rejects_invalid_cnpj(cnpj: str) -> None:
    with pytest.raises(ValueError, match="CNPJ inválido"):
        LegalEntity("Empresa Exemplo Ltda", cnpj)


def test_seller_exposes_the_common_holder_contract() -> None:
    seller = Seller(
        full_name="Maria de Souza",
        cpf="52998224725",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )

    assert seller.display_name == "Maria de Souza"
    assert seller.document == "52998224725"
    assert seller.holder_type is HolderType.NATURAL_PERSON
    assert holder_key(seller) == (HolderType.NATURAL_PERSON, "52998224725")


def test_eligible_items_omits_first_degree_only_for_company() -> None:
    seller = Seller(
        full_name="Maria de Souza",
        cpf="52998224725",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )
    company = LegalEntity("Empresa Exemplo Ltda", "11222333000181")
    request = EmissionRequest(
        order_number="20.039",
        sellers=(seller, company),
        certificates=frozenset(CertificateKind),
    )

    items = eligible_items(request)

    assert EmissionItem(company, CertificateKind.TJGO_FIRST) not in items
    assert EmissionItem(seller, CertificateKind.TJGO_FIRST) in items
    assert len(items) == 15


def test_emission_request_rejects_path_segments_in_order_number() -> None:
    seller = Seller(
        full_name="Maria de Souza",
        cpf="52998224725",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )

    with pytest.raises(ValueError, match="Número do pedido inválido"):
        EmissionRequest(
            order_number="../20.039",
            sellers=(seller,),
            certificates=frozenset({CertificateKind.FEDERAL}),
        )


def test_emission_request_requires_sellers_and_certificates() -> None:
    with pytest.raises(ValueError, match="ao menos um vendedor"):
        EmissionRequest(
            order_number="20.039",
            sellers=(),
            certificates=frozenset({CertificateKind.FEDERAL}),
        )


def test_emission_result_marks_item_as_emitting() -> None:
    seller = Seller(
        full_name="Maria de Souza",
        cpf="52998224725",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )
    item = EmissionItem(seller=seller, kind=CertificateKind.TJGO_SECOND)

    result = EmissionResult.emitting(item)

    assert result.status is EmissionStatus.EMITTING
    assert result.item is item


def test_emission_result_marks_item_as_skipped_by_the_user() -> None:
    seller = Seller(
        full_name="Maria de Souza",
        cpf="52998224725",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )
    item = EmissionItem(seller=seller, kind=CertificateKind.FEDERAL)

    result = EmissionResult.skipped(item)

    assert result.status is EmissionStatus.SKIPPED
    assert result.message == "Pulada pelo usuário."
    assert result.pdf_path is None


def test_emission_result_marks_a_manually_captured_error_page() -> None:
    seller = Seller(
        full_name="Maria de Souza",
        cpf="52998224725",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )
    item = EmissionItem(seller=seller, kind=CertificateKind.STATE)
    pdf_path = Path("erro.pdf")

    result = EmissionResult.captured_error(item, pdf_path)

    assert result.status is EmissionStatus.CAPTURED_ERROR
    assert result.pdf_path == pdf_path
    assert result.message == "Página de erro salva em PDF."


def test_certificate_names_match_the_operational_file_names() -> None:
    assert [kind.value for kind in CertificateKind] == [
        "1- CERTIDAO DE DÉBITO FEDERAL",
        "2- CERTIDAO DE DÉBITO TRABALHISTA",
        "3- CERTIDAO DE DÉBITO ESTADUAL",
        "4- FEITOS AJUIZADOS ESTADUAL 1º GRAU",
        "5- FEITOS AJUIZADOS ESTADUAL 2º GRAU",
        "6- CERTIDAO DE DÉBITO IMÓVEL",
        "7- CERTIDAO DE DÉBITO CONTRIBUINTE",
        "8- CERTIDÃO TRF",
    ]
