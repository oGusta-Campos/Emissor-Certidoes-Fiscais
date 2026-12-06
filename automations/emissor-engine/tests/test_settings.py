from pathlib import Path

import pytest

from certidoes_app.settings import AppSettings


def test_settings_reject_relative_base_directory() -> None:
    with pytest.raises(ValueError, match="pasta-base absoluta"):
        AppSettings(base_dir=Path("Certidoes"), headless=False)


def test_settings_keep_browser_visible_for_initial_tests() -> None:
    settings = AppSettings(
        base_dir=Path(r"C:\Users\usuario\Desktop\2026"),
    )

    assert settings.headless is False
