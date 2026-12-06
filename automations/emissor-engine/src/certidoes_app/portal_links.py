from __future__ import annotations

from certidoes_app.domain import CertificateKind, EmissionItem, HolderType


_PORTAL_URLS = {
    CertificateKind.FEDERAL: (
        "https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cpf"
    ),
    CertificateKind.LABOR: "https://cndt-certidao.tst.jus.br/inicio.faces",
    CertificateKind.STATE: "https://www.sefaz.go.gov.br/Certidao/Emissao/",
    CertificateKind.TJGO_FIRST: (
        "https://projudi.tjgo.jus.br/CertidaoNegativaPositivaPublica?"
        "PaginaAtual=1&TipoArea=1&InteressePessoal=&Territorio=&Finalidade="
    ),
    CertificateKind.TJGO_SECOND: (
        "https://projudi.tjgo.jus.br/"
        "CertidaoSegundoGrauNegativaPositivaPublica?PaginaAtual=1"
    ),
    CertificateKind.MUNICIPAL_PROPERTY: (
        "https://morrinhos.prodataweb.inf.br/sig/app.html#/servicosonline/debito-imovel"
    ),
    CertificateKind.MUNICIPAL_CONTRIBUTOR: (
        "https://morrinhos.prodataweb.inf.br/sig/app.html#/servicosonline/debito-contribuinte"
    ),
    CertificateKind.TRF: "https://sistemas.trf1.jus.br/certidao/#/solicitacao",
    CertificateKind.RURAL_ITR: (
        "https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cib"
    ),
    CertificateKind.RURAL_CCIR: "https://sncr.serpro.gov.br/ccir/emissao",
}


def portal_url_for(item: EmissionItem) -> str:
    if item.seller.holder_type is HolderType.LEGAL_ENTITY:
        if item.kind is CertificateKind.FEDERAL:
            return "https://servicos.receitafederal.gov.br/servico/certidoes/#/home/cnpj"
        if item.kind is CertificateKind.TJGO_SECOND:
            return (
                "https://projudi.tjgo.jus.br/"
                "CertidaoSegundoGrauNegativaPositivaPublicaPJ?PaginaAtual=1"
            )
    return _PORTAL_URLS[item.kind]
