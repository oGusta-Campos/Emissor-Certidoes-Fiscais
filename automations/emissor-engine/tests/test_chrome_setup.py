from __future__ import annotations

from pathlib import Path


def test_find_chrome_uses_the_current_users_local_install(monkeypatch, tmp_path) -> None:
    from certidoes_app.chrome_setup import find_chrome_executable

    local_app_data = tmp_path / "Local"
    chrome = local_app_data / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    monkeypatch.delenv("PROGRAMFILES", raising=False)
    monkeypatch.delenv("PROGRAMFILES(X86)", raising=False)

    assert find_chrome_executable(which=lambda _name: None) == chrome


def test_extension_setup_keeps_chromes_files_after_the_runtime_closes(monkeypatch, tmp_path) -> None:
    from certidoes_app import chrome_setup

    chrome = tmp_path / "chrome.exe"
    chrome.touch()
    extension = tmp_path / "runtime" / "extension"
    common = extension / "content" / "common.js"
    common.parent.mkdir(parents=True)
    common.write_text("// shared script", encoding="utf-8")
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    local = tmp_path / "Local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    calls = []
    monkeypatch.setattr(chrome_setup, "find_chrome_executable", lambda: chrome)
    monkeypatch.setattr(chrome_setup, "extension_directory", lambda: extension)
    monkeypatch.setattr(chrome_setup, "last_chrome_profile", lambda: "Profile 2")

    result = chrome_setup.open_extension_setup(
        launcher=lambda command: calls.append(command)
    )

    assert result == local / "br.cartorio.emissortn" / "extension"
    common.unlink()
    assert (result / "content" / "common.js").read_text(encoding="utf-8") == "// shared script"
    assert calls == [[str(chrome), "--profile-directory=Profile 2", "--new-window", "about:blank"]]


def test_last_profile_reads_chromes_selected_profile(monkeypatch, tmp_path) -> None:
    from certidoes_app.chrome_setup import last_chrome_profile

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    state = tmp_path / "Google/Chrome/User Data/Local State"
    state.parent.mkdir(parents=True)
    state.write_text('{"profile":{"last_used":"Profile 3"}}', encoding="utf-8")
    assert last_chrome_profile() == "Profile 3"
    state.write_text("invalid", encoding="utf-8")
    assert last_chrome_profile() == "Default"
