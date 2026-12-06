from __future__ import annotations

import base64
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from collections.abc import Callable
from pathlib import Path
from typing import Any

from certidoes_app.property_api import (
    API_BASE_URL,
    API_USER_AGENT,
    PropertyApiCredentials,
    load_property_api_credentials,
    open_tri7_request,
)


GED_SYSTEM_ID = 2
GED_LINK = "ato"
GED_CATEGORY_NAME = "Certidões Fiscais"
GED_DOCUMENT_TYPE_NAME = "Outorgante/Cessionário"
MAX_GED_FILE_SIZE = 25_000_000


class GedApiError(RuntimeError):
    """The Tri7 GED API could not safely complete the requested operation."""


@dataclass(frozen=True, slots=True)
class GedApiDocument:
    ged_vinculo_id: int
    ged_documento_id: int
    ged_tipo_documento_id: int
    descricao: str
    status_atual: str
    data_status: str = ""
    modo_status: str = ""
    hash_sha256: str = ""
    situacao: str = "A"
    reenvio: bool = False
    documento_reutilizado: bool = False

    @classmethod
    def from_response(cls, payload: dict[str, Any]) -> GedApiDocument:
        try:
            document = cls(
                ged_vinculo_id=int(payload["ged_vinculo_id"]),
                ged_documento_id=int(payload.get("ged_documento_id") or 0),
                ged_tipo_documento_id=int(payload.get("ged_tipo_documento_id") or 0),
                descricao=str(payload.get("descricao") or ""),
                status_atual=str(payload.get("status_atual") or "").upper(),
                data_status=str(payload.get("data_status") or ""),
                modo_status=str(payload.get("modo_status") or "").upper(),
                hash_sha256=str(payload.get("hash_sha256") or "").upper(),
                situacao=str(payload.get("situacao") or "A").upper(),
                reenvio=bool(payload.get("reenvio", False)),
                documento_reutilizado=bool(payload.get("documento_reutilizado", False)),
            )
            if document.ged_vinculo_id <= 0:
                raise ValueError("Vínculo GED inválido")
            return document
        except (KeyError, TypeError, ValueError) as error:
            raise GedApiError("A API GED retornou os dados do documento em um formato inválido.") from error


class Tri7GedApiClient:
    """HTTP client for attaching the prepared PDFs to a Tri7 order."""

    def __init__(
        self,
        credentials: PropertyApiCredentials | None = None,
        *,
        timeout: float = 25,
    ) -> None:
        self._credentials = credentials
        self._timeout = timeout
        self._token = ""
        self._document_type_id: int | None = None
        self._should_cancel: Callable[[], bool] = lambda: False

    @property
    def base_url(self) -> str:
        return self._credentials.base_url if self._credentials is not None else API_BASE_URL

    def set_cancel_check(self, should_cancel: Callable[[], bool]) -> None:
        self._should_cancel = should_cancel

    def connect(self) -> int:
        if self._credentials is None:
            try:
                self._credentials = load_property_api_credentials()
            except ValueError as error:
                raise GedApiError(str(error)) from error
        if self._credentials is None:
            raise GedApiError("Configure as credenciais da API Tri7 antes de incluir no GED.")
        try:
            self._credentials.validate()
        except ValueError as error:
            raise GedApiError(str(error)) from error

        self._authenticate()
        systems = self._request_json("GET", "/api/v1/ged/sistemas")
        if not isinstance(systems, list):
            raise GedApiError("A API Tri7 retornou uma lista de sistemas GED inválida.")
        system = next(
            (item for item in systems if isinstance(item, dict) and item.get("sistema_id") == GED_SYSTEM_ID),
            None,
        )
        links = system.get("vinculos", ()) if isinstance(system, dict) else ()
        if not any(isinstance(item, dict) and item.get("vinculo") == GED_LINK for item in links):
            raise GedApiError("A API Tri7 não disponibilizou o vínculo de pedidos para o GED.")

        query = urllib.parse.urlencode({"sistema_id": GED_SYSTEM_ID, "somente_ativos": "true"})
        catalog = self._request_json("GET", f"/api/v1/ged/tipos-documento?{query}")
        self._document_type_id = self._resolve_document_type(catalog)
        return self._document_type_id

    def documents_for_order(self, order_number: str) -> tuple[GedApiDocument, ...]:
        order_id = self._order_id(order_number)
        query = urllib.parse.urlencode(
            {"sistema_id": GED_SYSTEM_ID, "vinculo": GED_LINK, "registro_id": order_id}
        )
        payload = self._request_json("GET", f"/api/v1/ged/documentos?{query}")
        if not isinstance(payload, dict) or not isinstance(payload.get("documentos"), list):
            raise GedApiError("A API Tri7 retornou uma lista de documentos GED inválida.")
        self._validate_target(payload, order_id)
        documents: list[GedApiDocument] = []
        for item in payload["documentos"]:
            if not isinstance(item, dict):
                raise GedApiError("A API Tri7 retornou um documento GED inválido.")
            documents.append(GedApiDocument.from_response(item))
        return tuple(documents)

    def include_pdf(
        self,
        order_number: str,
        document_type_id: int,
        pdf_path: Path,
        description: str,
    ) -> GedApiDocument:
        order_id = self._order_id(order_number)
        path = Path(pdf_path)
        if not path.is_file() or path.suffix.casefold() != ".pdf":
            raise GedApiError(f"O PDF consolidado não foi encontrado: {path}")
        try:
            size = path.stat().st_size
            if size <= 0:
                raise GedApiError(f"O PDF consolidado está vazio: {path.name}")
            if size > MAX_GED_FILE_SIZE:
                raise GedApiError(
                    f"O arquivo {path.name} excede o limite de 25 MB da API GED."
                )
            content = path.read_bytes()
        except OSError as error:
            raise GedApiError(f"Não foi possível ler o PDF {path.name}.") from error
        if not content or len(content) > MAX_GED_FILE_SIZE:
            raise GedApiError(f"O PDF {path.name} está vazio ou excede o limite de 25 MB da API GED.")
        description = description.strip()
        if not description:
            raise GedApiError("Informe a descrição do PDF para o GED.")
        if len(description) > 120:
            raise GedApiError("A descrição do documento no GED deve ter no máximo 120 caracteres.")
        if document_type_id <= 0:
            raise GedApiError("O catálogo da API Tri7 não forneceu um tipo válido para o GED.")

        digest = hashlib.sha256(content).hexdigest().upper()
        payload = {
            "sistema_id": GED_SYSTEM_ID,
            "vinculo": GED_LINK,
            "registro_id": order_id,
            "ged_tipo_documento_id": document_type_id,
            "descricao": description,
            "aprovar": True,
            "arquivo": {
                "nome": path.name,
                "base64": base64.b64encode(content).decode("ascii"),
            },
            "hash_sha256": digest,
        }
        response = self._request_json("POST", "/api/v1/ged/documentos", payload)
        if not isinstance(response, dict):
            raise GedApiError("A API Tri7 retornou uma confirmação GED inválida.")
        self._validate_target(response, order_id)
        document = GedApiDocument.from_response(response)
        if document.ged_documento_id <= 0 or not document.status_atual:
            raise GedApiError("A API Tri7 não confirmou o arquivo anexado ao GED.")
        if document.ged_tipo_documento_id != document_type_id:
            raise GedApiError("A API Tri7 vinculou o PDF a um tipo GED diferente do solicitado.")
        if document.hash_sha256 != digest:
            raise GedApiError("A API Tri7 confirmou um hash diferente do PDF enviado.")
        if document.status_atual != "APROVADO":
            if document.reenvio:
                raise GedApiError(
                    "Este PDF já estava vinculado ao pedido, mas a API não confirmou a aprovação. "
                    "Confira o status no GED antes de tentar novamente."
                )
            raise GedApiError(
                "A API recebeu o PDF, mas não confirmou a aprovação. "
                "Confira o status no GED antes de tentar novamente."
            )
        return document

    def _authenticate(self) -> None:
        assert self._credentials is not None
        body = {
            "username": self._credentials.username.strip(),
            "password": self._credentials.password,
        }
        payload = self._request_json("POST", "/api/v1/users/login", body, authenticated=False)
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise GedApiError("A API Tri7 não forneceu um token de acesso válido.")
        self._token = token.strip()

    def _request_json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        authenticated: bool = True,
        refreshed: bool = False,
        retried_timeout: bool = False,
    ) -> Any:
        if self._should_cancel():
            raise GedApiError("Operação do GED cancelada pelo usuário.")
        headers = {"Accept": "application/json", "User-Agent": API_USER_AGENT}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if authenticated:
            if not self._token:
                raise GedApiError("A API Tri7 não está autenticada para acessar o GED.")
            headers["Authorization"] = f"Bearer {self._token}"
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=data, headers=headers, method=method
        )
        try:
            with open_tri7_request(request, timeout=self._timeout) as response:
                try:
                    return json.loads(response.read())
                except (json.JSONDecodeError, UnicodeError) as error:
                    raise GedApiError("A API Tri7 retornou uma resposta JSON inválida.") from error
        except urllib.error.HTTPError as error:
            try:
                error_payload = json.loads(error.read())
            except (json.JSONDecodeError, UnicodeError, OSError):
                error_payload = {}
            if error.code == 401 and authenticated and not refreshed:
                self._authenticate()
                return self._request_json(
                    method, path, body, authenticated=authenticated, refreshed=True,
                    retried_timeout=retried_timeout,
                )
            detail = error_payload.get("detail") if isinstance(error_payload, dict) else ""
            error_id = error_payload.get("error_id") if isinstance(error_payload, dict) else ""
            message = f"A API Tri7 respondeu HTTP {error.code}"
            if isinstance(detail, list):
                detail = "; ".join(str(item.get("msg", "Dados inválidos")) for item in detail if isinstance(item, dict))
            elif not isinstance(detail, str):
                detail = ""
            if detail:
                message += f": {detail}"
            if error_id:
                message += f" (código {error_id})"
            raise GedApiError(message + ".") from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            if method == "POST" and path == "/api/v1/ged/documentos" and body is not None and not retried_timeout:
                # The GED API documents the same POST as safe to repeat after a timeout.
                return self._request_json(
                    method, path, body, authenticated=authenticated,
                    refreshed=refreshed, retried_timeout=True,
                )
            raise GedApiError(
                "A API Tri7 não respondeu. Confira o GED antes de tentar novamente."
            ) from error

    @staticmethod
    def _validate_target(payload: dict[str, Any], order_id: int) -> None:
        if (
            payload.get("sistema_id") != GED_SYSTEM_ID
            or payload.get("vinculo") != GED_LINK
            or payload.get("registro_id") != order_id
        ):
            raise GedApiError("A API Tri7 não confirmou o vínculo GED com o pedido solicitado. Confira o pedido antes de repetir.")

    @staticmethod
    def _resolve_document_type(catalog: Any) -> int:
        if not isinstance(catalog, dict) or not isinstance(catalog.get("categorias"), list):
            raise GedApiError("A API Tri7 retornou um catálogo de tipos GED inválido.")
        category_name = _normalized(GED_CATEGORY_NAME)
        type_name = _normalized(GED_DOCUMENT_TYPE_NAME)
        matches: list[dict[str, Any]] = []
        for category in catalog["categorias"]:
            if not isinstance(category, dict) or not category.get("ativa"):
                continue
            if _normalized(str(category.get("descricao") or "")) != category_name:
                continue
            for item in category.get("tipos_documento", ()):
                if (
                    isinstance(item, dict)
                    and item.get("ativo")
                    and _normalized(str(item.get("descricao") or "")) == type_name
                ):
                    matches.append(item)
        if len(matches) != 1:
            raise GedApiError(
                "Não encontrei um único tipo ativo Outorgante/Cessionário na categoria Certidões Fiscais."
            )
        item = matches[0]
        if not item.get("permitir_multiplo"):
            raise GedApiError(
                "O tipo Outorgante/Cessionário não permite vários PDFs no mesmo pedido."
            )
        try:
            type_id = int(item["ged_tipo_documento_id"])
            if type_id <= 0:
                raise ValueError("ID inválido")
            return type_id
        except (KeyError, TypeError, ValueError) as error:
            raise GedApiError("O catálogo da API Tri7 não forneceu um ID válido para o tipo GED.") from error

    @staticmethod
    def _order_id(order_number: str) -> int:
        digits = re.sub(r"\D", "", str(order_number))
        if not digits or int(digits) <= 0:
            raise GedApiError("Informe um número de pedido válido para o GED.")
        return int(digits)


def _normalized(value: str) -> str:
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", value).casefold()
    return "".join(character for character in decomposed if not unicodedata.combining(character)).strip()
