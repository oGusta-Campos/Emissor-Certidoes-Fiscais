import pytest

from certidoes_app import order_api
from certidoes_app.property_api import PropertyApiCredentials


def response_with_parties():
    return {
        "ato": {"id": 20272},
        "partes": {
            "lista": [
                {"pessoa_id": 7, "papel": "OUTORGANTE", "nome": "Pessoa A"},
                {"pessoa_id": 8, "papel": "OUTORGANTE / CESSIONÁRIO", "nome": "Empresa B"},
                {"pessoa_id": 9, "papel": "OUTORGADO", "nome": "Comprador"},
            ],
            "detalhes": [
                {
                    "pessoa_id": 8,
                    "identificacao": {
                        "tipo_pessoa": "J",
                        "nome": "Empresa B LTDA",
                        "cpf_cnpj": "11.222.333/0001-81",
                    },
                },
                {
                    "pessoa_id": 9,
                    "identificacao": {
                        "tipo_pessoa": "F",
                        "nome": "Comprador",
                        "cpf_cnpj": "529.982.247-25",
                    },
                },
                {
                    "pessoa_id": 7,
                    "identificacao": {
                        "tipo_pessoa": "F",
                        "nome": "Pessoa A",
                        "cpf_cnpj": "529.982.247-25",
                    },
                },
            ],
        },
    }


def test_parse_act_outorgantes_matches_detail_by_person_id_and_excludes_other_roles():
    outorgantes = order_api.parse_act_outorgantes(response_with_parties())

    assert [(item.name, item.document, item.holder_type.value) for item in outorgantes] == [
        ("Pessoa A", "52998224725", "PF"),
        ("Empresa B LTDA", "11222333000181", "PJ"),
    ]


def test_parse_act_outorgantes_uses_list_name_if_detail_name_is_missing():
    payload = response_with_parties()
    payload["partes"]["detalhes"][2]["identificacao"].pop("nome")

    outorgantes = order_api.parse_act_outorgantes(payload)

    assert outorgantes[0].name == "Pessoa A"


def test_parse_act_outorgantes_rejects_response_without_party_lists():
    with pytest.raises(ValueError, match="partes"):
        order_api.parse_act_outorgantes({"ato": {"id": 20272}})


def test_parse_act_outorgantes_inventario_partilha_includes_deceased_and_heirs():
    payload = {
        "ato": {
            "id": 20319,
            "tipo": {"id": 30, "descricao": "Inventário e Partilha"},
        },
        "partes": {
            "lista": [
                {"pessoa_id": 1, "papel": "FALECIDO_A_CESDI", "nome": "Falecida"},
                {"pessoa_id": 2, "papel": "HERDEIRO_A", "nome": "Herdeira"},
                {"pessoa_id": 3, "papel": "HERDEIRO_A", "nome": "Herdeiro"},
                {"pessoa_id": 4, "papel": "CONJUGE", "nome": "Cônjuge"},
                {"pessoa_id": 5, "papel": "ADVOGADO_CESDI", "nome": "Advogado"},
            ],
            "detalhes": [
                {
                    "pessoa_id": 1,
                    "identificacao": {
                        "nome": "Falecida",
                        "cpf_cnpj": "45720045104",
                    },
                },
                {
                    "pessoa_id": 2,
                    "identificacao": {
                        "nome": "Herdeira",
                        "cpf_cnpj": "04760295119",
                        "nome_mae": "Mãe da Herdeira",
                        "data_nascimento": "1997-07-21",
                    },
                },
                {
                    "pessoa_id": 3,
                    "identificacao": {
                        "nome": "Herdeiro",
                        "cpf_cnpj": "04769307152",
                        "nome_mae": "Mãe do Herdeiro",
                        "data_nascimento": "1993-11-13",
                    },
                },
                {
                    "pessoa_id": 4,
                    "identificacao": {
                        "nome": "Cônjuge",
                        "cpf_cnpj": "01796998060",
                        "nome_mae": "Mãe do Cônjuge",
                        "data_nascimento": "1992-03-26",
                    },
                },
                {
                    "pessoa_id": 5,
                    "identificacao": {
                        "nome": "Advogado",
                        "cpf_cnpj": "03300681138",
                    },
                },
            ],
        },
    }

    outorgantes = order_api.parse_act_outorgantes(payload)

    assert [(item.name, item.document) for item in outorgantes] == [
        ("Falecida", "45720045104"),
        ("Herdeira", "04760295119"),
        ("Herdeiro", "04769307152"),
    ]
    assert outorgantes[1].mother_name == "Mãe da Herdeira"
    assert outorgantes[1].birth_date.isoformat() == "1997-07-21"


def test_parse_act_outorgantes_does_not_treat_heir_role_as_outorgante_in_other_acts():
    payload = response_with_parties()
    payload["ato"]["tipo"] = {"id": 2, "descricao": "Compra e Venda"}
    payload["partes"]["lista"][0]["papel"] = "HERDEIRO_A"

    assert [item.name for item in order_api.parse_act_outorgantes(payload)] == [
        "Empresa B LTDA"
    ]


def test_lookup_act_outorgantes_uses_order_digits_in_api_path(monkeypatch):
    calls = []
    monkeypatch.setattr(order_api, "_login", lambda credentials: "token")

    def fake_request(path, *, token=None, **_kwargs):
        calls.append((path, token))
        return response_with_parties()

    monkeypatch.setattr(order_api, "_request_json", fake_request)

    result = order_api.lookup_act_outorgantes(
        PropertyApiCredentials("user", "password"), "20.272"
    )

    assert calls == [("/api/v1/notas/ato/20272", "token")]
    assert len(result) == 2


@pytest.mark.parametrize("order_number", ["", "abc", "20.27x"])
def test_lookup_act_outorgantes_rejects_non_numeric_order(order_number):
    with pytest.raises(ValueError, match="pedido"):
        order_api.lookup_act_outorgantes(
            PropertyApiCredentials("user", "password"), order_number
        )


@pytest.mark.parametrize("role", ["VIUVO(A)", "VIÚVO(A)", "VIUVO_A", "VIUVO", "VIUVA"])
def test_inventario_includes_widowed_roles(role):
    payload = response_with_parties()
    payload["ato"]["tipo"] = {"id": 30, "descricao": "Inventário e Partilha"}
    payload["partes"]["lista"][0]["papel"] = role
    expected_name = payload["partes"]["lista"][0]["nome"]
    assert expected_name in [item.name for item in order_api.parse_act_outorgantes(payload)]


@pytest.mark.parametrize("role", ["CÔNJUGE", "CONJUGE"])
def test_inventario_excludes_spouse_role(role):
    payload = response_with_parties()
    payload["ato"]["tipo"] = {"id": 30, "descricao": "Inventário e Partilha"}
    payload["partes"]["lista"][0]["papel"] = role

    assert order_api.parse_act_outorgantes(payload) == ()


@pytest.mark.parametrize("role", ["VIUVO(A)", "CÔNJUGE"])
def test_other_acts_do_not_include_widowed_or_spouse_roles(role):
    payload = response_with_parties()
    payload["ato"]["tipo"] = {"id": 2, "descricao": "Compra e Venda"}
    payload["partes"]["lista"][0]["papel"] = role
    assert [item.name for item in order_api.parse_act_outorgantes(payload)] == ["Empresa B LTDA"]
