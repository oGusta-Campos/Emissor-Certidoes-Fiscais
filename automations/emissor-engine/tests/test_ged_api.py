from __future__ import annotations

import hashlib
import json
import urllib.request
import urllib.error
from io import BytesIO
from pathlib import Path

import pytest
from certidoes_app.ged_api import GedApiError, Tri7GedApiClient
from certidoes_app.property_api import PropertyApiCredentials


class JsonResponse:
    def __init__(self, value: object, status: int = 200) -> None:
        self.status = status
        self._body = json.dumps(value).encode("utf-8")

    def __enter__(self) -> JsonResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


def test_ged_api_uploads_pdf_to_order_with_manual_approval(monkeypatch, tmp_path: Path) -> None:
    pdf_path = tmp_path / "consolidado.pdf"
    pdf_bytes = b"abc"
    pdf_path.write_bytes(pdf_bytes)
    requests: list[urllib.request.Request] = []

    def open_request(request: urllib.request.Request, timeout: int) -> JsonResponse:
        requests.append(request)
        path = request.full_url.split("/api/v1", 1)[-1]
        if path == "/users/login":
            return JsonResponse({"access_token": "token-de-teste"})
        if path == "/ged/sistemas":
            return JsonResponse([
                {
                    "sistema_id": 2,
                    "sigla": "TN",
                    "nome": "Tabelionato de Notas",
                    "vinculos": [
                        {
                            "vinculo": "ato",
                            "tabela": "T_ATO",
                            "chave": "ato_id",
                            "descricao": "Ato de notas (pedido)",
                        }
                    ],
                }
            ])
        if path.startswith("/ged/tipos-documento?"):
            return JsonResponse({
                "sistema_id": 2,
                "categorias": [
                    {
                        "ged_categoria_id": 9,
                        "descricao": "Certidões Fiscais",
                        "ativa": True,
                        "tipo": "Ged",
                        "tipos_documento": [
                            {
                                "ged_tipo_documento_id": 262,
                                "descricao": "Outorgante/Cessionário",
                                "ativo": True,
                                "permitir_multiplo": True,
                                "aprovacao_automatica": False,
                                "permitir_assinar": False,
                                "especifico": None,
                            }
                        ],
                    }
                ],
            })
        if path.startswith("/ged/documentos?"):
            return JsonResponse({
                "sistema_id": 2,
                "vinculo": "ato",
                "registro_id": 20272,
                "documentos": [],
            })
        if path == "/ged/documentos" and request.method == "POST":
            return JsonResponse({
                "ged_vinculo_id": 39776,
                "ged_documento_id": 35279,
                "sistema_id": 2,
                "vinculo": "ato",
                "registro_id": 20272,
                "ged_tipo_documento_id": 262,
                "tipo_documento": "Outorgante/Cessionário",
                "categoria": "Certidões Fiscais",
                "descricao": "CERTIDÕES FISCAIS - JOÃO TESTE",
                "status_atual": "DOCUMENTO_ANEXADO",
                "modo_status": "MANUAL",
                "data_status": "2026-10-08T10:00:00",
                "usuario": "API Tri7 (integração)",
                "possui_validade": False,
                "data_validade": None,
                "hash_sha256": hashlib.sha256(pdf_bytes).hexdigest().upper(),
                "origem": "ged\\35279.pdf",
                "documento_reutilizado": False,
                "reenvio": False,
            }, status=201)
        raise AssertionError(f"Rota inesperada: {request.method} {request.full_url}; timeout={timeout}")

    monkeypatch.setattr("certidoes_app.ged_api.open_tri7_request", open_request)
    client = Tri7GedApiClient(PropertyApiCredentials("tri7api", "segredo"))

    type_id = client.connect()
    existing = client.documents_for_order("20.272")
    included = client.include_pdf(
        "20.272", type_id, pdf_path, "CERTIDÕES FISCAIS - JOÃO TESTE"
    )

    post_request = requests[-1]
    posted = json.loads(post_request.data)
    assert existing == ()
    assert type_id == 262
    assert included.ged_vinculo_id == 39776
    assert included.status_atual == "DOCUMENTO_ANEXADO"
    assert post_request.method == "POST"
    assert posted["registro_id"] == 20272
    assert posted["ged_tipo_documento_id"] == 262
    assert posted["aprovar"] is False
    assert posted["arquivo"] == {"nome": "consolidado.pdf", "base64": "YWJj"}
    assert posted["hash_sha256"] == "BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD"
    assert all(request.get_header("Authorization") == "Bearer token-de-teste" for request in requests[1:])


def _upload_response(**changes):
    value = {
        "ged_vinculo_id": 39776, "ged_documento_id": 35279,
        "sistema_id": 2, "vinculo": "ato", "registro_id": 20272,
        "ged_tipo_documento_id": 262, "descricao": "CERTIDÕES FISCAIS - JOÃO TESTE",
        "status_atual": "DOCUMENTO_ANEXADO", "modo_status": "MANUAL",
        "hash_sha256": "BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD",
        "reenvio": False,
    }
    return value | changes


@pytest.mark.parametrize("changes", [
    {"registro_id": 20273}, {"sistema_id": 3}, {"vinculo": "protocolo"},
    {"ged_tipo_documento_id": 263}, {"hash_sha256": ""},
    {"hash_sha256": "F" * 64}, {"ged_vinculo_id": 0},
    {"ged_documento_id": 0}, {"status_atual": ""}, {"status_atual": "APROVADO"},
])
def test_upload_requires_confirmation_of_the_requested_order_file_and_pending_status(monkeypatch, tmp_path, changes):
    path = tmp_path / "consolidado.pdf"
    path.write_bytes(b"abc")
    monkeypatch.setattr("certidoes_app.ged_api.open_tri7_request", lambda *_args, **_kwargs: JsonResponse(_upload_response(**changes)))
    client = Tri7GedApiClient()
    client._token = "teste"
    with pytest.raises(GedApiError):
        client.include_pdf("20.272", 262, path, "CERTIDÕES FISCAIS - JOÃO TESTE")


def test_timeout_repeats_identical_upload_once_and_accepts_existing_link(monkeypatch, tmp_path):
    path = tmp_path / "consolidado.pdf"
    path.write_bytes(b"abc")
    sent = []
    def open_request(request, **_kwargs):
        sent.append(request.data)
        if len(sent) == 1:
            raise TimeoutError("conexão caiu após o envio")
        return JsonResponse(_upload_response(reenvio=True))
    monkeypatch.setattr("certidoes_app.ged_api.open_tri7_request", open_request)
    client = Tri7GedApiClient()
    client._token = "teste"
    result = client.include_pdf("20272", 262, path, "CERTIDÕES FISCAIS - JOÃO TESTE")
    assert result.reenvio
    assert len(sent) == 2 and sent[0] == sent[1]
    assert json.loads(sent[1])["aprovar"] is False


def test_http_error_preserves_diagnostic_and_does_not_repeat_post(monkeypatch, tmp_path):
    path = tmp_path / "consolidado.pdf"
    path.write_bytes(b"abc")
    calls = []
    def open_request(request, **_kwargs):
        calls.append(request)
        raise urllib.error.HTTPError(request.full_url, 500, "erro", {}, BytesIO(b'{"detail":"Falha no GED","error_id":"ged-123"}'))
    monkeypatch.setattr("certidoes_app.ged_api.open_tri7_request", open_request)
    client = Tri7GedApiClient()
    client._token = "teste"
    with pytest.raises(GedApiError, match="HTTP 500.*ged-123"):
        client.include_pdf("20272", 262, path, "CERTIDÕES FISCAIS - JOÃO TESTE")
    assert len(calls) == 1


def test_oversized_pdf_is_rejected_before_any_upload(monkeypatch, tmp_path):
    path = tmp_path / "consolidado.pdf"
    path.write_bytes(b"abc")
    monkeypatch.setattr("certidoes_app.ged_api.MAX_GED_FILE_SIZE", 2)
    monkeypatch.setattr("certidoes_app.ged_api.open_tri7_request", lambda *_args, **_kwargs: pytest.fail("PDF acima do limite não pode ser enviado"))
    with pytest.raises(GedApiError, match="25 MB"):
        Tri7GedApiClient().include_pdf("20272", 262, path, "certidões")


def test_existing_ged_row_without_attachment_does_not_block_api_insertion(monkeypatch):
    # GET permits nullable document/status fields, unlike the POST confirmation.
    monkeypatch.setattr("certidoes_app.ged_api.open_tri7_request", lambda *_args, **_kwargs: JsonResponse({
        "sistema_id":2, "vinculo":"ato", "registro_id":20272,
        "documentos":[{"ged_vinculo_id":39770, "ged_documento_id":None, "status_atual":None}],
    }))
    client = Tri7GedApiClient()
    client._token = "teste"
    assert client.documents_for_order("20272")[0].ged_vinculo_id == 39770
