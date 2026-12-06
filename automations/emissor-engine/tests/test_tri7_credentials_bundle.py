from pathlib import Path

from certidoes_app import tri7_credentials_bundle as bundle
from certidoes_app.property_api import PropertyApiCredentials


def test_imports_bundled_credentials_when_this_computer_has_none(
    monkeypatch, tmp_path: Path
) -> None:
    credentials = PropertyApiCredentials("tri7-user", "tri7-secret")
    bundle_path = tmp_path / "default.tri7cred"
    bundle_path.write_bytes(bundle._encode_bundle(credentials, "NPS_ADMIN"))
    saved: list[PropertyApiCredentials] = []
    monkeypatch.setattr(bundle, "load_property_api_credentials", lambda: None)
    monkeypatch.setattr(bundle, "save_property_api_credentials", saved.append)

    imported = bundle.import_bundled_credentials_if_missing(
        "NPS_ADMIN", bundle_path=bundle_path
    )

    assert imported is True
    assert saved == [credentials]


def test_does_not_replace_credentials_already_saved_on_this_computer(
    monkeypatch, tmp_path: Path
) -> None:
    current = PropertyApiCredentials("local-user", "local-secret")
    bundle_path = tmp_path / "default.tri7cred"
    bundle_path.write_bytes(b"not used")
    monkeypatch.setattr(bundle, "load_property_api_credentials", lambda: current)
    monkeypatch.setattr(
        bundle,
        "save_property_api_credentials",
        lambda *_args: (_ for _ in ()).throw(AssertionError("credentials were overwritten")),
    )

    imported = bundle.import_bundled_credentials_if_missing(
        "NPS_ADMIN", bundle_path=bundle_path
    )

    assert imported is False


def test_returns_false_when_bundled_credentials_file_is_missing(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(bundle, "load_property_api_credentials", lambda: None)

    imported = bundle.import_bundled_credentials_if_missing(
        "NPS_ADMIN", bundle_path=tmp_path / "missing.tri7cred"
    )

    assert imported is False


def test_custom_server_stays_with_exported_credentials():
    credentials = PropertyApiCredentials("user", "password", "https://other.example.test")
    data = bundle._encode_bundle(credentials, "access-password")

    restored = bundle._decode_bundle(data, "access-password")

    assert restored == credentials
    assert b'"version":2' in data
