from __future__ import annotations

import base64
import binascii
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from certidoes_app.domain import PropertyType, RuralPropertyOwner
from certidoes_app.version import APP_VERSION
from certidoes_app.windows_protection import protect


API_BASE_URL = "https://morrinhos-010-api.tri7-gsti.com.br"
API_USER_AGENT = f"EmissorCertidoes/{APP_VERSION}"
CONFIG_PATH = Path.home() / ".emissor-certidoes" / "property-api-connection.json"


def normalize_api_base_url(value: str) -> str:
    error = "Informe o endereço HTTPS do servidor Tri7, sem usuário, senha ou parâmetros."
    if not isinstance(value, str):
        raise ValueError(error)
    value = value.strip()
    if not value or len(value) > 512 or re.search(r"[\x00-\x20\x7f\\?#]", value):
        raise ValueError(error)
    try:
        url = urllib.parse.urlsplit(value)
        host, port = url.hostname, url.port
    except ValueError:
        raise ValueError(error) from None
    if (url.scheme != "https" or not host or url.username is not None or url.netloc.endswith(":")
            or url.path.rstrip("/") not in {"", "/api/v1"} or port == 0):
        raise ValueError(error)
    if ":" in host:
        if "%" in host:
            raise ValueError(error)
        host = f"[{host}]"
    elif not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host):
        raise ValueError(error)
    return f"https://{host}" + (f":{port}" if port not in {None, 443} else "")


class _NoApiRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Keep authentication and documents on the configured server.
        return None


_API_OPENER = urllib.request.build_opener(_NoApiRedirect())
open_tri7_request = _API_OPENER.open


@dataclass(frozen=True, slots=True)
class PropertyApiCredentials:
    username: str
    password: str = field(default="", repr=False)
    base_url: str = API_BASE_URL

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_url", normalize_api_base_url(self.base_url))

    def validate(self) -> None:
        if not self.username.strip() or not self.password:
            raise ValueError("Preencha o usuário e a senha da API Tri7.")


@dataclass(frozen=True, slots=True)
class RuralAddress:
    uf: str
    municipality: str


@dataclass(frozen=True, slots=True)
class RuralPropertyLookup:
    matricula: int
    rural_codes: tuple[str, ...]
    cibs: tuple[str, ...]
    addresses: tuple[RuralAddress, ...]
    owners: tuple[RuralPropertyOwner, ...] = ()


@dataclass(frozen=True, slots=True)
class PropertyAddressPreview:
    street: str = ""
    block: str = ""
    lot: str = ""
    neighborhood: str = ""
    city: str = ""
    number: str = ""
    complement: str = ""
    municipal_inscriptions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PropertyLookupResult:
    matricula: int
    property_type: PropertyType
    rural_data: RuralPropertyLookup | None = None
    urban_preview: PropertyAddressPreview | None = None
    owners: tuple[RuralPropertyOwner, ...] = ()


@dataclass(frozen=True, slots=True)
class PropertyLookupOutcome:
    matricula: str
    result: PropertyLookupResult | None = None
    error: str = ""


def parse_urban_property_preview(payload: dict) -> PropertyAddressPreview:
    urban = payload.get("area_urbana")
    urban = urban if isinstance(urban, dict) else {}
    addresses = payload.get("enderecos")
    if not isinstance(addresses, list):
        addresses = []
    address = next(
        (item for item in addresses if isinstance(item, dict)),
        {},
    )

    street_parts = [
        str(address.get(key) or "").strip()
        for key in ("tipo_logradouro", "logradouro")
    ]
    street_parts = [part for part in street_parts if part]
    street = " ".join(street_parts)
    number = str(address.get("numero") or "").strip()
    complement = str(address.get("complemento") or "").strip()
    raw_inscriptions = urban.get("inscricoes_municipais")
    if isinstance(raw_inscriptions, (list, tuple)):
        inscriptions = tuple(
            dict.fromkeys(
                str(value).strip()
                for value in raw_inscriptions
                if value is not None and str(value).strip()
            )
        )
    elif raw_inscriptions is not None and str(raw_inscriptions).strip():
        inscriptions = (str(raw_inscriptions).strip(),)
    else:
        inscriptions = ()

    return PropertyAddressPreview(
        street=street,
        block=str(urban.get("quadra") or urban.get("super_quadra") or "").strip(),
        lot=str(urban.get("lote") or "").strip(),
        neighborhood=str(address.get("bairro") or "").strip(),
        city=str(address.get("municipio") or address.get("cidade") or "").strip(),
        number=number,
        complement=complement,
        municipal_inscriptions=inscriptions,
    )


def save_property_api_credentials(
    credentials: PropertyApiCredentials,
    path: Path = CONFIG_PATH,
) -> None:
    credentials.validate()
    if credentials.base_url == API_BASE_URL:
        payload = {
            "username": credentials.username.strip(),
            "protected_password": base64.b64encode(protect(credentials.password.encode("utf-8"))).decode("ascii"),
        }
    else:
        connection = json.dumps({
            "username": credentials.username.strip(),
            "password": credentials.password,
            "base_url": credentials.base_url,
        }).encode("utf-8")
        # Older builds must not read this password and send it to their fixed server.
        payload = {"protected_connection": base64.b64encode(protect(connection)).decode("ascii")}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)


def load_property_api_credentials(
    path: Path = CONFIG_PATH,
) -> PropertyApiCredentials | None:
    path = Path(path)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if "protected_connection" in payload:
            protected = base64.b64decode(payload["protected_connection"], validate=True)
            connection = json.loads(protect(protected, decrypt=True).decode("utf-8"))
            credentials = PropertyApiCredentials(connection["username"], connection["password"], connection["base_url"])
        else:
            protected = base64.b64decode(payload["protected_password"], validate=True)
            password = protect(protected, decrypt=True).decode("utf-8")
            credentials = PropertyApiCredentials(str(payload["username"]), password)
        credentials.validate()
        return credentials
    except (ValueError, KeyError, TypeError, OSError, UnicodeError, binascii.Error) as error:
        raise ValueError("Reconfigure o acesso à API Tri7 neste computador.") from error


def _request_json(
    path: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    token: str | None = None,
    base_url: str = API_BASE_URL,
    not_found_message: str = "A matrícula não foi encontrada na API Tri7.",
) -> dict:
    # The API gateway blocks urllib's default Python-urllib user agent.
    headers = {"Accept": "application/json", "User-Agent": API_USER_AGENT}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"{base_url}{path}", data=data, headers=headers, method=method
    )
    try:
        with open_tri7_request(request, timeout=25) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as error:
        if error.code in {401, 403}:
            raise ValueError("A API Tri7 recusou a autenticação. Reconfigure as credenciais.") from None
        if error.code == 404:
            raise ValueError(not_found_message) from None
        raise ValueError(f"A API Tri7 retornou erro HTTP {error.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ValueError("Não foi possível conectar à API Tri7. Confira a rede e tente novamente.") from None
    except (json.JSONDecodeError, UnicodeError):
        raise ValueError("A API Tri7 retornou uma resposta inválida.") from None
    if not isinstance(payload, dict):
        raise ValueError("A API Tri7 retornou uma resposta inválida.")
    return payload


def _login(credentials: PropertyApiCredentials) -> str:
    response = _request_json(
        "/api/v1/users/login",
        method="POST",
        body={"username": credentials.username.strip(), "password": credentials.password},
        base_url=credentials.base_url,
    )
    token = response.get("access_token")
    if not isinstance(token, str) or not token.strip():
        raise ValueError("A API Tri7 não forneceu um token de acesso válido.")
    return token.strip()


def check_property_api_connection(credentials: PropertyApiCredentials) -> None:
    """Validate credentials by authenticating with the Tri7 API."""
    credentials.validate()
    _login(credentials)


def _unique(values: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value for value in values if value))


def _parse_current_owners(payload: dict) -> tuple[RuralPropertyOwner, ...]:
    records = payload.get("proprietarios")
    if not isinstance(records, list):
        raise ValueError("A API Tri7 retornou uma lista de proprietários inválida.")

    owners: list[RuralPropertyOwner] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        name = str(record.get("nome") or "").strip()
        document = re.sub(r"\D", "", str(record.get("cpf_cnpj") or ""))
        if not name or len(document) not in {11, 14}:
            continue
        try:
            owner = RuralPropertyOwner(name, document)
        except ValueError:
            continue
        if all(existing.document != owner.document for existing in owners):
            owners.append(owner)
    return tuple(owners)


def parse_rural_property_response(
    payload: dict,
    matricula: int,
    owners_payload: dict | None = None,
) -> RuralPropertyLookup:
    rural = payload.get("area_rural")
    if not isinstance(rural, dict):
        raise ValueError("A matrícula consultada não retornou dados de imóvel rural.")

    raw_codes = rural.get("inscricoes_incra")
    rural_codes = _unique(
        [
            digits
            for value in raw_codes if isinstance(value, str)
            if len(digits := re.sub(r"\D", "", value)) == 13
        ]
        if isinstance(raw_codes, list)
        else []
    )

    raw_cibs = rural.get("inscricoes_cib")
    cibs = _unique(
        [str(value).strip() for value in raw_cibs if isinstance(value, str)]
        if isinstance(raw_cibs, list)
        else []
    )

    addresses: list[RuralAddress] = []
    raw_addresses = payload.get("enderecos")
    if isinstance(raw_addresses, list):
        for address in raw_addresses:
            if not isinstance(address, dict):
                continue
            uf = str(address.get("uf") or "").strip()
            municipality = str(address.get("municipio") or "").strip()
            if uf and municipality:
                candidate = RuralAddress(uf, municipality)
                if candidate not in addresses:
                    addresses.append(candidate)

    return RuralPropertyLookup(
        matricula=matricula,
        rural_codes=rural_codes,
        cibs=cibs,
        addresses=tuple(addresses),
        owners=(
            _parse_current_owners(owners_payload)
            if owners_payload is not None
            else ()
        ),
    )


def lookup_rural_property(
    credentials: PropertyApiCredentials,
    matricula: str,
) -> RuralPropertyLookup:
    credentials.validate()
    digits = re.sub(r"\D", "", matricula)
    if not digits:
        raise ValueError("Informe o número da matrícula usando apenas números.")
    number = int(digits)
    if number <= 0:
        raise ValueError("Informe um número de matrícula válido.")
    token = _login(credentials)
    query = urllib.parse.urlencode({"numero_matricula": number})
    response = _request_json(
        f"/api/v1/imoveis/matricula-real?{query}", token=token, base_url=credentials.base_url
    )
    owners_response = _request_json(
        f"/api/v1/imoveis/matricula-proprietario-atual?{query}", token=token, base_url=credentials.base_url
    )
    return parse_rural_property_response(response, number, owners_response)


def lookup_property_by_matricula(
    credentials: PropertyApiCredentials,
    matricula: str,
) -> PropertyLookupResult:
    credentials.validate()
    digits = re.sub(r"\D", "", matricula)
    if not digits:
        raise ValueError("Informe o número da matrícula usando apenas números.")
    number = int(digits)
    if number <= 0:
        raise ValueError("Informe um número de matrícula válido.")

    token = _login(credentials)
    return _lookup_property_by_matricula_with_token(token, number, credentials.base_url)


def _lookup_property_by_matricula_with_token(
    token: str,
    number: int,
    base_url: str,
) -> PropertyLookupResult:
    query = urllib.parse.urlencode({"numero_matricula": number})
    response = _request_json(
        f"/api/v1/imoveis/matricula-real?{query}", token=token, base_url=base_url
    )
    rural = response.get("area_rural")
    urban = response.get("area_urbana")
    is_rural = isinstance(rural, dict)
    is_urban = isinstance(urban, dict)
    if is_rural == is_urban:
        raise ValueError(
            "A API Tri7 não identificou uma classificação única para esta matrícula. "
            "Confira a matrícula ou tente consultar novamente."
        )
    try:
        owners_response = _request_json(
            f"/api/v1/imoveis/matricula-proprietario-atual?{query}", token=token, base_url=base_url
        )
        owners = _parse_current_owners(owners_response)
    except ValueError:
        owners = ()
    if is_urban:
        return PropertyLookupResult(
            number,
            PropertyType.URBAN,
            urban_preview=parse_urban_property_preview(response),
            owners=owners,
        )
    rural_data = parse_rural_property_response(response, number)
    rural_data = RuralPropertyLookup(
        matricula=rural_data.matricula,
        rural_codes=rural_data.rural_codes,
        cibs=rural_data.cibs,
        addresses=rural_data.addresses,
        owners=owners,
    )
    return PropertyLookupResult(
        number,
        PropertyType.RURAL,
        rural_data,
        owners=owners,
    )


def lookup_properties_by_matricula(
    credentials: PropertyApiCredentials,
    matriculas: tuple[str, ...],
    on_outcome=None,
) -> tuple[PropertyLookupOutcome, ...]:
    """Classify all order properties with one API login, preserving input order."""
    credentials.validate()
    token = _login(credentials)
    outcomes: list[PropertyLookupOutcome] = []
    for raw_matricula in matriculas:
        digits = re.sub(r"\D", "", str(raw_matricula))
        if not digits or int(digits) <= 0:
            outcomes.append(
                PropertyLookupOutcome(str(raw_matricula), error="Matrícula inválida.")
            )
            continue
        normalized = str(int(digits))
        try:
            result = _lookup_property_by_matricula_with_token(token, int(digits), credentials.base_url)
        except ValueError as error:
            outcomes.append(PropertyLookupOutcome(normalized, error=str(error)))
        except Exception:
            outcomes.append(
                PropertyLookupOutcome(
                    normalized,
                    error="A consulta da matrícula não foi concluída. Tente novamente.",
                )
            )
        else:
            outcomes.append(PropertyLookupOutcome(normalized, result=result))
        if on_outcome is not None:
            on_outcome(outcomes[-1])
    return tuple(outcomes)
