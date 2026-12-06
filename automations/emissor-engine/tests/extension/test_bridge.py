from __future__ import annotations

import json
import threading
import time
from datetime import date
from http.client import HTTPResponse
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from certidoes_app.domain import CertificateKind, EmissionItem, Seller
from certidoes_app.extension.bridge import EXPECTED_EXTENSION_ORIGIN, LocalExtensionBridge
from certidoes_app.extension.protocol import (
    ActiveExtensionItem,
    ExtensionEventType,
)


CLIENT_KEY = "831f97c8b2bac4b76f28080b60ca3590618e533553f543729aa37fedacd822bc"


def active_item(
    item_id: str = "item-1",
    kind: CertificateKind = CertificateKind.FEDERAL,
) -> ActiveExtensionItem:
    item = EmissionItem(
        Seller("Maria de Souza", "52998224725", "Ana de Souza", date(1980, 5, 2)),
        kind,
    )
    return ActiveExtensionItem.from_emission_item(item_id, item)


@pytest.fixture
def bridge():
    instance = LocalExtensionBridge(port=0)
    instance.start()
    try:
        yield instance
    finally:
        instance.close()


def send(
    bridge: LocalExtensionBridge,
    method: str,
    path: str,
    *,
    origin: str | None = EXPECTED_EXTENSION_ORIGIN,
    token: str | None = None,
    payload: dict | None = None,
) -> HTTPResponse:
    headers = {}
    if origin is not None:
        headers["Origin"] = origin
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    request = Request(bridge.url + path, data=data, headers=headers, method=method)
    return urlopen(request, timeout=2)


def open_session(bridge: LocalExtensionBridge) -> str:
    with send(bridge, "GET", f"/v1/session?client_key={CLIENT_KEY}") as response:
        return json.load(response)["token"]


def test_second_emissor_reports_extension_in_use_without_connecting_or_stopping_owner(bridge):
    contender = LocalExtensionBridge(port=bridge.port)
    try:
        with pytest.raises(OSError) as raised:
            contender.start()
        assert type(raised.value).__name__ == "ExtensionInUseError"
        assert not bridge.is_connected(), "The diagnostic must not impersonate the extension"
        assert open_session(bridge)
        assert bridge.is_connected()
    finally:
        contender.close()


def test_bridge_can_retry_after_the_other_session_closes():
    owner = LocalExtensionBridge(port=0)
    owner.start()
    contender = LocalExtensionBridge(port=owner.port)
    try:
        with pytest.raises(OSError):
            contender.start()
        owner.close()
        contender.start()
        assert open_session(contender)
    finally:
        owner.close()
        contender.close()


def test_unrelated_port_owner_is_not_reported_as_another_emissor():
    import socket

    with socket.socket() as owner:
        owner.bind(("127.0.0.1", 0))
        owner.listen()
        contender = LocalExtensionBridge(port=owner.getsockname()[1])
        try:
            with pytest.raises(OSError) as raised:
                contender.start()
            assert type(raised.value).__name__ != "ExtensionInUseError"
        finally:
            contender.close()


def test_recognizes_the_legacy_hub_bridge_even_when_it_allows_address_reuse():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    requests = []

    class LegacyHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            body = json.dumps({"error": "Cliente não autorizado"}).encode()
            self.send_response(403)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    owner = ThreadingHTTPServer(("127.0.0.1", 0), LegacyHandler)
    worker = threading.Thread(target=owner.serve_forever, daemon=True)
    worker.start()
    contender = LocalExtensionBridge(port=owner.server_address[1])
    try:
        with pytest.raises(OSError) as raised:
            contender.start()
        assert type(raised.value).__name__ == "ExtensionInUseError"
        assert requests == ["/v1/session"]
    finally:
        contender.close()
        owner.shutdown()
        owner.server_close()
        worker.join(timeout=2)


def test_invalid_response_from_unrelated_port_owner_preserves_the_bind_error():
    import socket

    with socket.socket() as owner:
        owner.bind(("127.0.0.1", 0))
        owner.listen()

        def respond():
            connection, _address = owner.accept()
            with connection:
                connection.recv(4096)
                connection.sendall(b"UNRELATED PROTOCOL\r\n\r\n")

        worker = threading.Thread(target=respond, daemon=True)
        worker.start()
        contender = LocalExtensionBridge(port=owner.getsockname()[1])
        try:
            with pytest.raises(OSError) as raised:
                contender.start()
            assert type(raised.value).__name__ != "ExtensionInUseError"
        finally:
            contender.close()
            worker.join(timeout=2)


def test_session_rejects_unknown_origin(bridge: LocalExtensionBridge) -> None:
    with pytest.raises(HTTPError) as raised:
        send(
            bridge,
            "GET",
            f"/v1/session?client_key={CLIENT_KEY}",
            origin="https://example.com",
        )

    assert raised.value.code == 403


def test_session_rejects_missing_client_key(bridge: LocalExtensionBridge) -> None:
    with pytest.raises(HTTPError) as raised:
        send(bridge, "GET", "/v1/session")

    assert raised.value.code == 403


def test_chrome_request_without_origin_uses_private_client_key(
    bridge: LocalExtensionBridge,
) -> None:
    with send(
        bridge,
        "GET",
        f"/v1/session?client_key={CLIENT_KEY}",
        origin=None,
    ) as response:
        token = json.load(response)["token"]

    with send(bridge, "GET", "/v1/item", origin=None, token=token) as response:
        assert json.load(response) == {"item": None}

    assert bridge.is_connected()


def test_session_marks_the_extension_as_connected(bridge: LocalExtensionBridge) -> None:
    assert not bridge.is_connected()

    token = open_session(bridge)

    assert len(token) >= 32
    assert bridge.is_connected()


def test_authorized_extension_receives_and_then_forgets_active_item(
    bridge: LocalExtensionBridge,
) -> None:
    token = open_session(bridge)
    item = active_item()
    bridge.activate(item)

    with send(bridge, "GET", "/v1/item", token=token) as response:
        assert json.load(response)["item"] == item.to_dict()

    bridge.clear(item.item_id)
    with send(bridge, "GET", "/v1/item", token=token) as response:
        assert json.load(response) == {"item": None}


def test_item_endpoint_rejects_an_invalid_token(bridge: LocalExtensionBridge) -> None:
    open_session(bridge)

    with pytest.raises(HTTPError) as raised:
        send(bridge, "GET", "/v1/item", token="not-the-token")

    assert raised.value.code == 401


def test_valid_event_is_delivered_to_the_active_item(bridge: LocalExtensionBridge) -> None:
    token = open_session(bridge)
    item = active_item()
    bridge.activate(item)

    with send(
        bridge,
        "POST",
        "/v1/events",
        token=token,
        payload={
            "item_id": item.item_id,
            "type": "waiting_user",
            "message": "Confira os dados e clique em Emitir.",
        },
    ) as response:
        assert response.status == 202

    event = bridge.next_event(item.item_id, timeout=0.1)
    assert event.type is ExtensionEventType.WAITING_USER
    assert event.message == "Confira os dados e clique em Emitir."


@pytest.mark.parametrize(
    ("body", "expected_kind", "expected_message"),
    [
        (
            "var mensagemErro='Esta certidão não pode ser emitida de forma automática. "
            "Dirija-se ao Cartório Distribuidor do Fórum local.';",
            "manual_block",
            "Cartório Distribuidor",
        ),
        (
            "<title>Problema no pedido</title>Erro ao acessar o sistema SPG, favor tentar novamente mais tarde!",
            "technical_error",
            "SPG",
        ),
    ],
)
def test_tjgo_response_endpoint_classifies_the_actual_downloaded_html(
    bridge: LocalExtensionBridge,
    tmp_path,
    body: str,
    expected_kind: str,
    expected_message: str,
) -> None:
    token = open_session(bridge)
    item = active_item(kind=CertificateKind.TJGO_FIRST)
    bridge.activate(item)
    downloaded = tmp_path / "resposta.htm"
    downloaded.write_bytes(body.encode("latin-1"))

    with send(
        bridge,
        "POST",
        "/v1/tjgo-response",
        token=token,
        payload={"item_id": item.item_id, "filename": str(downloaded)},
    ) as response:
        result = json.load(response)

    assert result["kind"] == expected_kind
    assert expected_message.casefold() in result["message"].casefold()


def test_skip_active_wakes_the_event_waiter(bridge: LocalExtensionBridge) -> None:
    item = active_item()
    bridge.activate(item)

    assert bridge.skip_active() is True

    event = bridge.next_event(item.item_id, timeout=0.1)
    assert event.type is ExtensionEventType.SKIP_REQUESTED
    assert event.message == "Pulada pelo usuário."


def test_skip_active_returns_false_when_there_is_no_active_item(
    bridge: LocalExtensionBridge,
) -> None:
    assert bridge.skip_active() is False


def test_capture_request_is_delivered_to_the_app_and_the_extension(
    bridge: LocalExtensionBridge,
) -> None:
    token = open_session(bridge)
    item = active_item()
    bridge.activate(item)

    assert bridge.request_error_capture() is True

    event = bridge.next_event(item.item_id, timeout=0.1)
    assert event.type is ExtensionEventType.CAPTURE_REQUESTED
    assert event.request_id
    with send(
        bridge,
        "GET",
        f"/v1/item?known={item.item_id}&known_capture=",
        token=token,
    ) as response:
        payload = json.load(response)
    assert payload["item"] == item.to_dict()
    assert payload["capture_request_id"]
    assert payload["capture_request_id"] == event.request_id


def test_capture_request_returns_false_without_an_active_item(
    bridge: LocalExtensionBridge,
) -> None:
    assert bridge.request_error_capture() is False


def test_bridge_rejects_a_second_capture_while_one_is_outstanding(
    bridge: LocalExtensionBridge,
) -> None:
    bridge.activate(active_item())

    assert bridge.request_error_capture() is True
    assert bridge.request_error_capture() is False


def test_capture_failure_releases_the_bridge_for_a_manual_retry(
    bridge: LocalExtensionBridge,
) -> None:
    token = open_session(bridge)
    item = active_item()
    bridge.activate(item)
    assert bridge.request_error_capture() is True
    requested = bridge.next_event(item.item_id, timeout=0.1)

    with send(
        bridge,
        "POST",
        "/v1/events",
        token=token,
        payload={
            "item_id": item.item_id,
            "type": "capture_failed",
            "message": "Falha ao imprimir.",
            "request_id": requested.request_id,
        },
    ) as response:
        assert response.status == 202

    assert bridge.request_error_capture() is True


def test_capture_request_wakes_an_extension_long_poll(
    bridge: LocalExtensionBridge,
) -> None:
    token = open_session(bridge)
    item = active_item()
    bridge.activate(item)
    received: list[dict] = []

    def fetch_item() -> None:
        with send(
            bridge,
            "GET",
            f"/v1/item?wait=2&known={item.item_id}&known_capture=",
            token=token,
        ) as response:
            received.append(json.load(response))

    worker = threading.Thread(target=fetch_item)
    worker.start()
    time.sleep(0.05)
    bridge.request_error_capture()
    worker.join(timeout=1)

    assert not worker.is_alive()
    assert received[0]["capture_request_id"]


def test_cancel_run_wakes_the_extension_with_an_empty_item(
    bridge: LocalExtensionBridge,
) -> None:
    token = open_session(bridge)
    item = active_item()
    bridge.begin_run()
    bridge.activate(item)
    received: list[dict] = []

    def fetch_item() -> None:
        with send(
            bridge,
            "GET",
            f"/v1/item?wait=2&known={item.item_id}",
            token=token,
        ) as response:
            received.append(json.load(response))

    worker = threading.Thread(target=fetch_item)
    worker.start()
    time.sleep(0.05)
    bridge.cancel_run()
    worker.join(timeout=1)

    assert not worker.is_alive()
    assert received == [{"item": None}]
    assert bridge.run_cancelled()


def test_cancelled_run_rejects_late_activation_until_a_new_run_begins(
    bridge: LocalExtensionBridge,
) -> None:
    bridge.cancel_run()

    with pytest.raises(RuntimeError, match="cancelada"):
        bridge.activate(active_item())

    bridge.begin_run()
    bridge.activate(active_item())
    assert not bridge.run_cancelled()


def test_http_extension_cannot_request_a_skip(bridge: LocalExtensionBridge) -> None:
    token = open_session(bridge)
    item = active_item()
    bridge.activate(item)

    with pytest.raises(HTTPError) as raised:
        send(
            bridge,
            "POST",
            "/v1/events",
            token=token,
            payload={"item_id": item.item_id, "type": "skip_requested"},
        )

    assert raised.value.code == 400


def test_http_extension_cannot_forge_a_capture_request(
    bridge: LocalExtensionBridge,
) -> None:
    token = open_session(bridge)
    item = active_item()
    bridge.activate(item)

    with pytest.raises(HTTPError) as raised:
        send(
            bridge,
            "POST",
            "/v1/events",
            token=token,
            payload={"item_id": item.item_id, "type": "capture_requested"},
        )

    assert raised.value.code == 400


def test_long_poll_wakes_as_soon_as_an_item_is_activated(
    bridge: LocalExtensionBridge,
) -> None:
    token = open_session(bridge)
    received: list[dict] = []

    def fetch_item() -> None:
        with send(bridge, "GET", "/v1/item?wait=2", token=token) as response:
            received.append(json.load(response))

    worker = threading.Thread(target=fetch_item)
    started = time.monotonic()
    worker.start()
    time.sleep(0.05)
    bridge.activate(active_item())
    worker.join(timeout=1)

    assert not worker.is_alive()
    assert time.monotonic() - started < 1
    assert received[0]["item"]["item_id"] == "item-1"


def test_event_for_another_item_is_rejected(bridge: LocalExtensionBridge) -> None:
    token = open_session(bridge)
    bridge.activate(active_item())

    with pytest.raises(HTTPError) as raised:
        send(
            bridge,
            "POST",
            "/v1/events",
            token=token,
            payload={"item_id": "item-2", "type": "filled", "message": ""},
        )

    assert raised.value.code == 409


def test_close_releases_the_selected_port() -> None:
    first = LocalExtensionBridge(port=0)
    first.start()
    port = first.port
    first.close()

    second = LocalExtensionBridge(port=port)
    second.start()
    second.close()
