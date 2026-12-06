from datetime import date

import pytest

from certidoes_app.domain import CertificateKind, EmissionItem, LegalEntity, Seller
from certidoes_app.portal_links import portal_url_for


PF = Seller("Maria de Souza", "52998224725", "Ana de Souza", date(1980, 5, 2))
PJ = LegalEntity("Empresa Exemplo Ltda", "11222333000181")


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (
            CertificateKind.FEDERAL,
            "https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cpf",
        ),
        (
            CertificateKind.LABOR,
            "https://cndt-certidao.tst.jus.br/inicio.faces",
        ),
        (
            CertificateKind.STATE,
            "https://www.sefaz.go.gov.br/Certidao/Emissao/",
        ),
        (
            CertificateKind.TJGO_FIRST,
            "https://projudi.tjgo.jus.br/CertidaoNegativaPositivaPublica?"
            "PaginaAtual=1&TipoArea=1&InteressePessoal=&Territorio=&Finalidade=",
        ),
        (
            CertificateKind.TJGO_SECOND,
            "https://projudi.tjgo.jus.br/"
            "CertidaoSegundoGrauNegativaPositivaPublica?PaginaAtual=1",
        ),
        (
            CertificateKind.MUNICIPAL_PROPERTY,
            "https://morrinhos.prodataweb.inf.br/sig/app.html#/servicosonline/debito-imovel",
        ),
        (
            CertificateKind.MUNICIPAL_CONTRIBUTOR,
            "https://morrinhos.prodataweb.inf.br/sig/app.html#/servicosonline/debito-contribuinte",
        ),
        (
            CertificateKind.TRF,
            "https://sistemas.trf1.jus.br/certidao/#/solicitacao",
        ),
    ],
)
def test_portal_url_for_person_matches_the_emission_page(
    kind: CertificateKind,
    expected: str,
) -> None:
    assert portal_url_for(EmissionItem(PF, kind)) == expected


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (
            CertificateKind.FEDERAL,
            "https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cnpj",
        ),
        (
            CertificateKind.TJGO_SECOND,
            "https://projudi.tjgo.jus.br/"
            "CertidaoSegundoGrauNegativaPositivaPublicaPJ?PaginaAtual=1",
        ),
    ],
)
def test_portal_url_for_company_uses_the_legal_entity_page(
    kind: CertificateKind,
    expected: str,
) -> None:
    assert portal_url_for(EmissionItem(PJ, kind)) == expected
