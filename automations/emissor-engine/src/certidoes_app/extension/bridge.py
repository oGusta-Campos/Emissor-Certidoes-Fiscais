from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import threading
import time
import uuid
from collections import deque
from http import HTTPStatus
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

from certidoes_app.domain import CertificateKind
from certidoes_app.extension.protocol import (
    ActiveExtensionItem,
    ExtensionEvent,
    ExtensionEventType,
)
from certidoes_app.extension.tjgo_response import analyze_tjgo_html
from certidoes_app.resources import extension_directory


EXTENSION_ID = "igfkcmhmcglddokljeiipefgppjfnpih"
EXPECTED_EXTENSION_ORIGIN = f"chrome-extension://{EXTENSION_ID}"
EXTENSION_CLIENT_KEY = json.loads(
    (extension_directory() / "connection.json").read_text(encoding="utf-8")
)["client_key"]
MAX_EVENT_BYTES = 64 * 1024


class ExtensionInUseError(OSError):
    """Another Emissor owns the local extension bridge."""


class _ExclusiveBridgeServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR permits two Emissor instances to bind the same
    # address. Each then sees only part of the extension's polling traffic.
    allow_reuse_address = os.name != "nt"
    allow_reuse_port = False

    def server_bind(self) -> None:
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _another_emissor_owns_bridge(host: str, port: int) -> bool:
    if not port:
        return False
    # Both old and new Emissor bridges reject this unauthenticated request.
    # Do not open a session: that would mark the other instance as connected.
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(f"http://{host}:{port}/v1/session", timeout=0.5):
            return False
    except HTTPError as error:
        with error:
            if error.code != HTTPStatus.FORBIDDEN:
                return False
            try:
                return json.loads(error.read(1024)) == {"error": "Cliente não autorizado"}
            except (OSError, ValueError, HTTPException):
                return False
    except (OSError, HTTPException):
        return False


class LocalExtensionBridge:
    def __init__(self, host: str = "127.0.0.1", port: int = 43871) -> None:
        if host != "127.0.0.1":
            raise ValueError("A ponte deve escutar somente em 127.0.0.1")
        self.host = host
        self._requested_port = port
        self._condition = threading.Condition()
        self._active: ActiveExtensionItem | None = None
        self._events: deque[ExtensionEvent] = deque()
        self._token = secrets.token_urlsafe(32)
        self._last_seen = 0.0
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._run_cancelled = False
        self._capture_request_id: str | None = None

    @property
    def port(self) -> int:
        if self._server is None:
            return self._requested_port
        return int(self._server.server_address[1])

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> None:
        if self._server is not None:
            return
        bridge = self

        class RequestHandler(BaseHTTPRequestHandler):
            def log_message(self, _format: str, *_args: object) -> None:
                return

            def do_OPTIONS(self) -> None:  # noqa: N802 - HTTP API
                if not self._origin_allowed():
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Origem não autorizada"})
                    return
                self.send_response(HTTPStatus.NO_CONTENT)
                self._send_cors_headers()
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802 - HTTP API
                parsed = urlparse(self.path)
                if parsed.path == "/v1/session":
                    if not self._origin_allowed():
                        self._send_json(HTTPStatus.FORBIDDEN, {"error": "Origem não autorizada"})
                        return
                    supplied_key = parse_qs(parsed.query).get("client_key", [""])[0]
                    if not hmac.compare_digest(supplied_key, EXTENSION_CLIENT_KEY):
                        self._send_json(HTTPStatus.FORBIDDEN, {"error": "Cliente não autorizado"})
                        return
                    with bridge._condition:
                        bridge._last_seen = time.monotonic()
                    self._send_json(HTTPStatus.OK, {"token": bridge._token})
                    return
                if parsed.path == "/v1/item":
                    if not self._authorized():
                        return
                    query = parse_qs(parsed.query)
                    try:
                        wait_seconds = min(max(float(query.get("wait", ["0"])[0]), 0), 2)
                    except ValueError:
                        wait_seconds = 0
                    known_item_id = query.get("known", [""])[0]
                    known_capture_id = query.get("known_capture", [""])[0]
                    with bridge._condition:
                        if wait_seconds:
                            bridge._condition.wait_for(
                                lambda: (
                                    (
                                        bridge._active is not None
                                        and bridge._active.item_id != known_item_id
                                    )
                                    or (bridge._active is None and bool(known_item_id))
                                    or (
                                        bridge._capture_request_id is not None
                                        and bridge._capture_request_id != known_capture_id
                                    )
                                ),
                                timeout=wait_seconds,
                            )
                        bridge._last_seen = time.monotonic()
                        payload = None if bridge._active is None else bridge._active.to_dict()
                        capture_request_id = bridge._capture_request_id
                    response_payload: dict[str, Any] = {"item": payload}
                    if payload is not None and capture_request_id is not None:
                        response_payload["capture_request_id"] = capture_request_id
                    self._send_json(HTTPStatus.OK, response_payload)
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Rota inexistente"})

            def do_POST(self) -> None:  # noqa: N802 - HTTP API
                if self.path == "/v1/tjgo-response":
                    self._classify_tjgo_response()
                    return
                if self.path != "/v1/events":
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Rota inexistente"})
                    return
                if not self._authorized():
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if length <= 0 or length > MAX_EVENT_BYTES:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Evento inválido"})
                    return
                try:
                    payload = json.loads(self.rfile.read(length))
                    event_type = ExtensionEventType(payload["type"])
                    if event_type in {
                        ExtensionEventType.SKIP_REQUESTED,
                        ExtensionEventType.CAPTURE_REQUESTED,
                        ExtensionEventType.RESTART_REQUESTED,
                    }:
                        raise ValueError("Evento reservado para a aplicação local")
                    filename = payload.get("filename")
                    event = ExtensionEvent(
                        item_id=str(payload["item_id"]),
                        type=event_type,
                        message=str(payload.get("message", "")),
                        filename=Path(filename) if filename is not None else None,
                        request_id=str(payload.get("request_id", "")),
                    )
                except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Evento inválido"})
                    return
                with bridge._condition:
                    if bridge._active is None or event.item_id != bridge._active.item_id:
                        self._send_json(HTTPStatus.CONFLICT, {"error": "Item não está ativo"})
                        return
                    capture_responses = {
                        ExtensionEventType.CAPTURE_STARTED,
                        ExtensionEventType.CAPTURE_COMPLETE,
                        ExtensionEventType.CAPTURE_FAILED,
                    }
                    if (
                        event.type in capture_responses
                        and event.request_id != bridge._capture_request_id
                    ):
                        self._send_json(
                            HTTPStatus.CONFLICT,
                            {"error": "Captura não está ativa"},
                        )
                        return
                    bridge._last_seen = time.monotonic()
                    bridge._events.append(event)
                    if event.type is ExtensionEventType.CAPTURE_FAILED:
                        bridge._capture_request_id = None
                    bridge._condition.notify_all()
                self._send_json(HTTPStatus.ACCEPTED, {"accepted": True})

            def _classify_tjgo_response(self) -> None:
                if not self._authorized():
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if length <= 0 or length > 4096:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Resposta inválida"})
                    return
                try:
                    payload = json.loads(self.rfile.read(length))
                    item_id = str(payload["item_id"])
                    filename = Path(str(payload["filename"]))
                except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Resposta inválida"})
                    return
                with bridge._condition:
                    active = bridge._active
                    if (
                        active is None
                        or active.item_id != item_id
                        or active.item.kind not in {
                            CertificateKind.TJGO_FIRST,
                            CertificateKind.TJGO_SECOND,
                        }
                    ):
                        self._send_json(HTTPStatus.CONFLICT, {"error": "Item não está ativo"})
                        return
                    bridge._last_seen = time.monotonic()
                if filename.suffix.casefold() not in {".htm", ".html"}:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Arquivo inválido"})
                    return
                analysis = analyze_tjgo_html(filename)
                self._send_json(
                    HTTPStatus.OK,
                    {"kind": analysis.kind.value, "message": analysis.message},
                )

            def _origin_allowed(self) -> bool:
                return self.headers.get("Origin") in {None, EXPECTED_EXTENSION_ORIGIN}

            def _authorized(self) -> bool:
                if not self._origin_allowed():
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Origem não autorizada"})
                    return False
                supplied = self.headers.get("Authorization", "")
                expected = f"Bearer {bridge._token}"
                if not hmac.compare_digest(supplied, expected):
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Sessão inválida"})
                    return False
                return True

            def _send_cors_headers(self) -> None:
                if self.headers.get("Origin") == EXPECTED_EXTENSION_ORIGIN:
                    self.send_header("Access-Control-Allow-Origin", EXPECTED_EXTENSION_ORIGIN)
                    self.send_header("Vary", "Origin")

            def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self._send_cors_headers()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        try:
            server = _ExclusiveBridgeServer((self.host, self._requested_port), RequestHandler)
        except OSError as error:
            if _another_emissor_owns_bridge(self.host, self._requested_port):
                raise ExtensionInUseError(
                    "Outra sessão do Emissor está usando a extensão. "
                    "Feche qualquer outra instância que esteja utilizando a extensão "
                    "e clique em Tentar novamente."
                ) from error
            raise
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, name="extension-bridge", daemon=True)
        self._server = server
        self._thread = thread
        thread.start()

    def close(self) -> None:
        self.cancel_run()
        server = self._server
        thread = self._thread
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join(timeout=5)
        with self._condition:
            self._last_seen = 0.0
        self._server = None
        self._thread = None

    def is_connected(self, max_age: float = 3.0) -> bool:
        with self._condition:
            return self._last_seen > 0 and time.monotonic() - self._last_seen <= max_age

    def activate(self, item: ActiveExtensionItem) -> None:
        with self._condition:
            if self._run_cancelled:
                raise RuntimeError("A emissão foi cancelada")
            if self._active is not None:
                raise RuntimeError("Já existe uma certidão ativa")
            self._events.clear()
            self._active = item
            self._capture_request_id = None
            self._condition.notify_all()

    def begin_run(self) -> None:
        with self._condition:
            self._active = None
            self._events.clear()
            self._capture_request_id = None
            self._run_cancelled = False
            self._condition.notify_all()

    def cancel_run(self) -> None:
        with self._condition:
            self._run_cancelled = True
            self._active = None
            self._events.clear()
            self._capture_request_id = None
            self._condition.notify_all()

    def run_cancelled(self) -> bool:
        with self._condition:
            return self._run_cancelled

    def next_event(self, item_id: str, timeout: float) -> ExtensionEvent:
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                if self._events:
                    event = self._events.popleft()
                    if event.item_id == item_id:
                        return event
                    continue
                if self._active is None or self._active.item_id != item_id:
                    raise RuntimeError("A certidão não está ativa")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Nenhum evento recebido da extensão")
                self._condition.wait(remaining)

    def repeat_active(self) -> bool:
        with self._condition:
            if self._active is None or self._run_cancelled:
                return False
            previous_item_id = self._active.item_id
            next_item = ActiveExtensionItem.from_emission_item(
                uuid.uuid4().hex,
                self._active.item,
                reload_current=True,
                rural_property=self._active.rural_property,
            )
            self._events.clear()
            self._capture_request_id = None
            self._events.append(
                ExtensionEvent(
                    item_id=previous_item_id,
                    type=ExtensionEventType.RESTART_REQUESTED,
                    message=next_item.item_id,
                )
            )
            self._active = next_item
            self._condition.notify_all()
            return True

    def skip_active(self) -> bool:
        with self._condition:
            if self._active is None:
                return False
            self._events.append(
                ExtensionEvent(
                    item_id=self._active.item_id,
                    type=ExtensionEventType.SKIP_REQUESTED,
                    message="Pulada pelo usuário.",
                )
            )
            self._condition.notify_all()
            return True

    def request_error_capture(self) -> bool:
        with self._condition:
            if self._active is None or self._capture_request_id is not None:
                return False
            self._capture_request_id = secrets.token_urlsafe(16)
            self._events.append(
                ExtensionEvent(
                    item_id=self._active.item_id,
                    type=ExtensionEventType.CAPTURE_REQUESTED,
                    message="Captura da página solicitada.",
                    request_id=self._capture_request_id,
                )
            )
            self._condition.notify_all()
            return True

    def clear(self, item_id: str) -> None:
        with self._condition:
            if self._active is not None and self._active.item_id == item_id:
                self._active = None
                self._events.clear()
                self._capture_request_id = None
                self._condition.notify_all()
