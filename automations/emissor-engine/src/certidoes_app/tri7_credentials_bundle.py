from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from certidoes_app.property_api import (
    API_BASE_URL,
    PropertyApiCredentials,
    load_property_api_credentials,
    save_property_api_credentials,
)
from certidoes_app.resources import asset_path


_FORMAT = "emissor-certidoes-tri7-credentials"
_KDF = "PBKDF2-HMAC-SHA256"
_ITERATIONS = 600_000
_AAD = {1: b"EmissorCertidoes/Tri7Credentials/v1", 2: b"EmissorCertidoes/Tri7Credentials/v2"}
_MAX_FILE_BYTES = 32_768
DEFAULT_TRI7_CREDENTIALS_BUNDLE_NAME = "credenciais-tri7-padrao.tri7cred"


def _derive_key(password: str, salt: bytes, iterations: int) -> bytes:
    if not password:
        raise ValueError("A senha de acesso não foi informada.")
    return PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    ).derive(password.encode("utf-8"))


def _encode_bundle(
    api_credentials: PropertyApiCredentials,
    access_password: str,
) -> bytes:
    api_credentials.validate()
    payload = {
        "api": {
            "username": api_credentials.username.strip(),
            "password": api_credentials.password,
        },
    }
    version = 1
    if api_credentials.base_url != API_BASE_URL:
        version = 2
        payload["api"]["base_url"] = api_credentials.base_url
    plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    salt = os.urandom(16)
    nonce = os.urandom(12)
    ciphertext = AESGCM(_derive_key(access_password, salt, _ITERATIONS)).encrypt(
        nonce, plaintext, _AAD[version]
    )
    envelope = {
        "format": _FORMAT,
        "version": version,
        "kdf": _KDF,
        "iterations": _ITERATIONS,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }
    return json.dumps(envelope, separators=(",", ":")).encode("ascii")


def export_saved_credentials_bundle(path: Path, access_password: str) -> None:
    api_credentials = load_property_api_credentials()
    if api_credentials is None:
        raise ValueError("Salve primeiro as credenciais da API Tri7 neste computador.")
    contents = _encode_bundle(api_credentials, access_password)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_bytes(contents)
    temporary.replace(destination)


def _decode_bundle(
    contents: bytes, access_password: str
) -> PropertyApiCredentials:
    if len(contents) > _MAX_FILE_BYTES:
        raise ValueError("O arquivo de credenciais é inválido ou muito grande.")
    try:
        envelope = json.loads(contents.decode("ascii"))
        if (
            not isinstance(envelope, dict)
            or envelope.get("format") != _FORMAT
            or type(envelope.get("version")) is not int
            or envelope["version"] not in _AAD
            or envelope.get("kdf") != _KDF
            or envelope.get("iterations") != _ITERATIONS
        ):
            raise ValueError
        version = envelope["version"]
        salt = base64.b64decode(envelope["salt"], validate=True)
        nonce = base64.b64decode(envelope["nonce"], validate=True)
        ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
        if len(salt) != 16 or len(nonce) != 12 or not 16 <= len(ciphertext) <= 16_384:
            raise ValueError
        plaintext = AESGCM(_derive_key(access_password, salt, _ITERATIONS)).decrypt(
            nonce, ciphertext, _AAD[version]
        )
        payload = json.loads(plaintext.decode("utf-8"))
        api = payload["api"]
        if not isinstance(api, dict):
            raise ValueError
        if not all(isinstance(api.get(key), str) for key in ("username", "password")):
            raise ValueError
        api_credentials = PropertyApiCredentials(api["username"], api["password"], api["base_url"] if version == 2 else API_BASE_URL)
        api_credentials.validate()
        return api_credentials
    except InvalidTag:
        raise ValueError(
            "Arquivo inválido ou a senha de acesso não corresponde a este arquivo."
        ) from None
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        if isinstance(error, ValueError) and str(error) in {
            "Preencha o usuário e a senha da API Tri7.",
        }:
            raise
        raise ValueError("Arquivo de credenciais inválido ou incompatível.") from None


def import_credentials_bundle(
    path: Path, access_password: str
) -> PropertyApiCredentials:
    contents = Path(path).read_bytes()
    return _decode_bundle(contents, access_password)


def import_bundled_credentials_if_missing(
    access_password: str,
    *,
    bundle_path: Path | None = None,
) -> bool:
    """Initialize this Windows profile from the encrypted packaged credentials once."""
    if load_property_api_credentials() is not None:
        return False

    source = Path(bundle_path) if bundle_path is not None else asset_path(
        DEFAULT_TRI7_CREDENTIALS_BUNDLE_NAME
    )
    if not source.is_file():
        return False

    credentials = import_credentials_bundle(source, access_password)
    save_property_api_credentials(credentials)
    return True
