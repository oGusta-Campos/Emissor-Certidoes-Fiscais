import urllib.error

import pytest

from certidoes_app import property_api


def test_request_json_uses_endpoint_specific_not_found_message(monkeypatch):
    def not_found(*_args, **_kwargs):
        raise urllib.error.HTTPError("https://example.test", 404, "Not Found", {}, None)

    monkeypatch.setattr(property_api, "open_tri7_request", not_found)

    with pytest.raises(ValueError, match="pedido não encontrado"):
        property_api._request_json(
            "/api/v1/notas/ato/20272",
            not_found_message="O pedido não encontrado na API Tri7.",
        )


def test_credentials_keep_their_server_when_reopened(tmp_path):
    path = tmp_path / "api.json"
    credentials = property_api.PropertyApiCredentials("user", "password", "https://other.example.test/api/v1/")
    property_api.save_property_api_credentials(credentials, path)

    saved = property_api.load_property_api_credentials(path)
    assert saved.base_url == "https://other.example.test"
    assert saved.password == "password"
    assert "protected_password" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("address", ["http://other.example.test", "https://user@other.example.test", "https://other.example.test?x=1", "https://other.example.test/home", "https://other.example.test:"])
def test_rejects_urls_other_than_an_https_api_address(address):
    with pytest.raises(ValueError, match="HTTPS"):
        property_api.PropertyApiCredentials("user", "password", address)


def test_login_property_order_and_ged_share_the_configured_server(monkeypatch):
    from io import BytesIO
    from certidoes_app import order_api
    from certidoes_app.ged_api import GedApiError, Tri7GedApiClient

    seen = []

    def reply(request, **kwargs):
        from urllib.parse import urlsplit
        url = urlsplit(request.full_url)
        seen.append((url.hostname, url.path))
        responses = {
            "/api/v1/users/login": b'{"access_token":"token"}',
            "/api/v1/imoveis/matricula-real": b'{"area_urbana":{}}',
            "/api/v1/imoveis/matricula-proprietario-atual": b'{"proprietarios":[]}',
            "/api/v1/notas/ato/12": b'{"partes":{"lista":[],"detalhes":[]}}',
            "/api/v1/ged/sistemas": b'[{"sistema_id":2,"vinculos":[{"vinculo":"ato"}]}]',
            "/api/v1/ged/tipos-documento": b'{"categorias":[]}',
        }
        return BytesIO(responses[url.path])

    monkeypatch.setattr(property_api, "open_tri7_request", reply)
    monkeypatch.setattr("certidoes_app.ged_api.open_tri7_request", reply)
    credentials = property_api.PropertyApiCredentials("user", "password", "https://other.example.test")
    property_api.lookup_properties_by_matricula(credentials, ("12",))
    order_api.lookup_act_order_data(credentials, "12")
    with pytest.raises(GedApiError, match="Certidões Fiscais"):
        Tri7GedApiClient(credentials).connect()
    assert len(seen) == 8
    assert {host for host, _ in seen} == {"other.example.test"}
