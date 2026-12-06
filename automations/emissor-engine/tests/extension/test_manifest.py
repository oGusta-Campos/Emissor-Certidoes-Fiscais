from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path


MANIFEST = Path("extension/manifest.json")
CONNECTION = Path("extension/connection.json")


def chrome_id_from_key(encoded_key: str) -> str:
    digest = hashlib.sha256(base64.b64decode(encoded_key)).digest()[:16]
    return "".join(chr(ord("a") + nibble) for byte in digest for nibble in (byte >> 4, byte & 15))


def test_manifest_has_fixed_identity_and_restricted_permissions() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    assert manifest["manifest_version"] == 3
    assert manifest["version"] == "0.1.69"
    assert manifest["permissions"] == [
        "alarms",
        "debugger",
        "downloads",
        "tabs",
        "scripting",
        "storage",
    ]
    assert chrome_id_from_key(manifest["key"]) == "igfkcmhmcglddokljeiipefgppjfnpih"
    assert "<all_urls>" not in manifest["host_permissions"]
    assert set(manifest["host_permissions"]) == {
        "http://127.0.0.1:43871/*",
        "https://servicos.receitafederal.gov.br/*",
        "https://www.tst.jus.br/*",
        "https://cndt-certidao.tst.jus.br/*",
        "https://www.sefaz.go.gov.br/*",
        "https://sefaz.go.gov.br/*",
        "https://projudi.tjgo.jus.br/*",
        "https://morrinhos.prodataweb.inf.br/*",
        "https://sistemas.trf1.jus.br/*",
        "https://sncr.serpro.gov.br/*",
    }


def test_manifest_uses_a_background_worker_and_popup() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    assert manifest["background"] == {"service_worker": "background.js"}
    assert manifest["action"] == {"default_popup": "popup.html"}


def test_manifest_loads_state_capture_before_the_page_can_submit() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    assert manifest["content_scripts"] == [
        {
            "matches": [
                "https://www.sefaz.go.gov.br/Certidao/Emissao/*",
                "https://sefaz.go.gov.br/Certidao/Emissao/*",
            ],
            "js": ["content/common.js", "content/state_go.js"],
            "run_at": "document_start",
        },
        {
            "matches": [
                "https://www.sefaz.go.gov.br/Certidao/Emissao/*",
                "https://sefaz.go.gov.br/Certidao/Emissao/*",
                "https://sistemas.trf1.jus.br/certidao/*",
            ],
            "js": ["content/page_ready.js"],
            "run_at": "document_idle",
        },
    ]


def test_extension_client_key_is_a_private_strength_value() -> None:
    connection = json.loads(CONNECTION.read_text(encoding="utf-8"))

    assert connection == {
        "client_key": "831f97c8b2bac4b76f28080b60ca3590618e533553f543729aa37fedacd822bc"
    }
    assert len(bytes.fromhex(connection["client_key"])) == 32
