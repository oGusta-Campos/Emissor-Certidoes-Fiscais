"""Local signing tool. Private key remains DPAPI-protected outside the project."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "automations/emissor-engine/src"))
from certidoes_app.windows_protection import protect
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, PublicFormat, NoEncryption

REPOSITORY = "oGusta-Campos/Emissor-Certidoes-Fiscais"


def signing_key() -> Ed25519PrivateKey:
    folder = Path(os.environ["LOCALAPPDATA"]) / "EmissorTN-build-tools/signing"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "update-key.dpapi"
    if path.exists():
        return Ed25519PrivateKey.from_private_bytes(protect(path.read_bytes(), decrypt=True))
    key = Ed25519PrivateKey.generate()
    raw = key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    with path.open("xb") as stream:
        stream.write(protect(raw))
    return key


def public_key_hex() -> str:
    return signing_key().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()


def prepare(executable: Path, version: str, output: Path, notes: str) -> dict:
    if re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version) is None:
        raise ValueError("Use uma versão estável no formato X.Y.Z.")
    filename = f"Emissor-TN-{version}-Independente.exe"
    manifest = {
        "schema": 1,
        "version": version,
        "url": f"https://github.com/{REPOSITORY}/releases/download/v{version}/{filename}",
        "sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
        "size": executable.stat().st_size,
        "notes": notes,
    }
    data = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    output.mkdir(parents=True, exist_ok=True)
    (output / "latest.json").write_bytes(data)
    (output / "latest.json.sig").write_text(signing_key().sign(data).hex() + "\n", encoding="ascii")
    (output / "update-public-key.hex").write_text(public_key_hex() + "\n", encoding="ascii")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--version")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--notes-file", type=Path)
    args = parser.parse_args()
    if args.init:
        public = ROOT / "src-tauri/update-public-key.hex"
        value = public_key_hex() + "\n"
        if public.exists() and public.read_text(encoding="ascii") != value:
            raise ValueError("A chave pública existente não corresponde à chave protegida; não foi substituída.")
        public.write_text(value, encoding="ascii")
        print("Chave privada protegida pelo Windows; chave pública preparada.")
    else:
        if not all((args.exe, args.version, args.output, args.notes_file)):
            parser.error("Informe --exe, --version, --output e --notes-file.")
        print(json.dumps(prepare(args.exe, args.version, args.output, args.notes_file.read_text(encoding="utf-8")), ensure_ascii=False, indent=2))
