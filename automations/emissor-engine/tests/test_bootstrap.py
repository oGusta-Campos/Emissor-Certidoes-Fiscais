import json
from pathlib import Path

from datetime import date

from certidoes_app.bootstrap import ApplicationServices, build_services
from certidoes_app.domain import CertificateKind, EmissionItem, Seller
from certidoes_app.extension.bridge import LocalExtensionBridge
from certidoes_app.extension.protocol import ActiveExtensionItem, ExtensionEventType
from certidoes_app.settings import AppSettings, load_settings, save_settings


def test_missing_settings_use_the_windows_desktop(tmp_path: Path, monkeypatch) -> None:
    desktop = tmp_path / "Redirected Desktop"
    monkeypatch.setenv("EMISSOR_TN_DESKTOP_DIR", str(desktop))

    settings = load_settings(tmp_path / "missing.json")

    assert settings.base_dir == desktop
    assert settings.headless is False


def test_legacy_year_only_settings_use_desktop_and_preserve_headless(tmp_path: Path, monkeypatch) -> None:
    desktop = tmp_path / "Desktop"
    monkeypatch.setenv("EMISSOR_TN_DESKTOP_DIR", str(desktop))
    path = tmp_path / "settings.json"
    path.write_text('{"year": 2026, "headless": true}', encoding="utf-8")

    settings = load_settings(path)

    assert settings.base_dir == desktop
    assert settings.headless is True


def test_saved_settings_contain_no_seller_fields(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    settings = AppSettings(Path(r"C:\Tests\Folders"))

    save_settings(settings, path)
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert payload == {
        "certificate_base_dir": str(settings.base_dir),
        "headless": False,
    }
    serialized = path.read_text(encoding="utf-8").casefold()
    assert "cpf" not in serialized
    assert "mother" not in serialized


def test_build_services_keeps_supplied_settings() -> None:
    settings = AppSettings(Path(r"C:\Tests\Folders"))

    services = build_services(settings)

    assert services.settings is settings


def test_services_can_skip_the_active_bridge_item() -> None:
    settings = AppSettings(Path(r"C:\Tests\Folders"))
    bridge = LocalExtensionBridge(port=0)
    services = ApplicationServices(settings, bridge)
    item = EmissionItem(
        Seller("Maria de Souza", "52998224725", "Ana de Souza", date(1980, 5, 2)),
        CertificateKind.FEDERAL,
    )
    active = ActiveExtensionItem.from_emission_item("item-1", item)
    bridge.activate(active)

    assert services.skip_current() is True
    assert bridge.next_event("item-1", 0.1).type is ExtensionEventType.SKIP_REQUESTED


def test_services_can_request_an_error_capture_for_the_active_item() -> None:
    settings = AppSettings(Path(r"C:\Tests\Folders"))
    bridge = LocalExtensionBridge(port=0)
    services = ApplicationServices(settings, bridge)
    item = EmissionItem(
        Seller("Maria de Souza", "52998224725", "Ana de Souza", date(1980, 5, 2)),
        CertificateKind.FEDERAL,
    )
    bridge.activate(ActiveExtensionItem.from_emission_item("item-1", item))

    assert services.capture_current_error() is True
    event = bridge.next_event("item-1", 0.1)
    assert event.type is ExtensionEventType.CAPTURE_REQUESTED
    assert event.request_id
