import json
from datetime import date
from pathlib import Path

import pytest

from certidoes_app.domain import CertificateKind, LegalEntity, PropertyType, Seller
from certidoes_app.files import FileManager, InvalidPdfError, validate_pdf
from certidoes_app.ged_pdf import collect_seller_certificates


def seller_named(name: str) -> Seller:
    return Seller(
        full_name=name,
        cpf="52998224725",
        mother_name="Ana de Souza",
        birth_date=date(1980, 5, 2),
    )


def test_builds_expected_seller_directory(tmp_path: Path) -> None:
    manager = FileManager(tmp_path)

    path = manager.seller_dir("20.039", seller_named("Maria de Souza"))

    assert path == tmp_path / "Pedido 20.039" / "Certidões" / "MARIA DE SOUZA"
    assert path.is_dir()


def test_company_pdf_uses_legal_name_directory(tmp_path: Path) -> None:
    manager = FileManager(tmp_path)
    company = LegalEntity("Empresa Exemplo Ltda", "11222333000181")

    destination = manager.reserve_pdf("20.039", company, CertificateKind.FEDERAL)

    assert destination.parent.name == "EMPRESA EXEMPLO LTDA"


def test_certificate_selection_metadata_is_not_written_to_seller_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = tmp_path / "profile"
    monkeypatch.setattr(Path, "home", lambda: profile)
    manager = FileManager(tmp_path / "orders")

    manifest = manager.write_certificate_manifest(
        "20.039",
        seller_named("Maria de Souza"),
        {CertificateKind.FEDERAL},
        PropertyType.URBAN,
    )
    seller_folder = manager.seller_dir("20.039", seller_named("Maria de Souza"))

    assert manifest.is_file()
    assert manifest.is_relative_to(profile)
    assert not (seller_folder / ".emissor-certidoes.json").exists()
    assert json.loads(manifest.read_text(encoding="utf-8"))["expected_numbers"] == [1]


def test_collect_migrates_legacy_manifest_out_of_seller_folder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = tmp_path / "profile"
    monkeypatch.setattr(Path, "home", lambda: profile)
    seller_folder = tmp_path / "seller"
    seller_folder.mkdir()
    legacy_manifest = seller_folder / ".emissor-certidoes.json"
    legacy_manifest.write_text(
        json.dumps({
            "schema_version": 1,
            "property_type": "urban",
            "certificate_kinds": ["FEDERAL"],
            "expected_numbers": [1],
        }),
        encoding="utf-8",
    )
    (seller_folder / "1- CERTIDAO DE DEBITO FEDERAL.pdf").write_bytes(b"%PDF-1.7")
    (seller_folder / "2- OUTRO DOCUMENTO.pdf").write_bytes(b"%PDF-1.7")

    plan = collect_seller_certificates(seller_folder)

    assert [item.path.name for item in plan.files] == ["1- CERTIDAO DE DEBITO FEDERAL.pdf"]
    assert plan.missing_numbers == ()
    assert not legacy_manifest.exists()
    assert list((profile / ".emissor-certidoes" / "ged-manifests").glob("*.json"))


def test_sanitizes_windows_characters_without_leaving_base_directory(tmp_path: Path) -> None:
    manager = FileManager(tmp_path)

    path = manager.seller_dir("20.039", seller_named("Maria/..\\Souza:*?"))

    assert path == tmp_path / "Pedido 20.039" / "Certidões" / "MARIA_.._SOUZA___"
    assert path.resolve().is_relative_to(tmp_path.resolve())


def test_duplicate_pdf_gets_next_available_suffix(tmp_path: Path) -> None:
    manager = FileManager(tmp_path)
    first = manager.reserve_pdf("20.039", seller_named("Maria"), CertificateKind.FEDERAL)
    first.write_bytes(b"%PDF-1.7\nprimeiro")
    second = first.with_name(f"{first.stem} (1).pdf")
    second.write_bytes(b"%PDF-1.7\nsegundo")

    candidate = manager.reserve_pdf("20.039", seller_named("Maria"), CertificateKind.FEDERAL)

    assert candidate.name == "1- CERTIDAO DE DEBITO FEDERAL (2).pdf"


def test_error_capture_uses_a_distinct_name_and_duplicate_suffix(tmp_path: Path) -> None:
    manager = FileManager(tmp_path)
    seller = seller_named("Maria")
    first = manager.reserve_error_pdf("20.039", seller, CertificateKind.STATE)
    first.write_bytes(b"%PDF-1.7\nprimeiro")

    candidate = manager.reserve_error_pdf("20.039", seller, CertificateKind.STATE)

    assert first.name == "3- CERTIDAO DE DEBITO ESTADUAL (erro na emissao).pdf"
    assert candidate.name == "3- CERTIDAO DE DEBITO ESTADUAL (erro na emissao) (1).pdf"


@pytest.mark.parametrize("kind", list(CertificateKind))
def test_certificate_pdf_names_never_contain_accents(tmp_path: Path, kind: CertificateKind) -> None:
    manager = FileManager(tmp_path)

    destination = manager.reserve_pdf("20.039", seller_named("Maria"), kind)

    assert destination.name.isascii()


def test_validate_pdf_rejects_html_saved_with_pdf_extension(tmp_path: Path) -> None:
    download = tmp_path / "download.pdf"
    download.write_text("<html>página de erro</html>", encoding="utf-8")

    with pytest.raises(InvalidPdfError, match="PDF válido"):
        validate_pdf(download)


def test_validate_pdf_accepts_non_empty_pdf(tmp_path: Path) -> None:
    download = tmp_path / "download.pdf"
    download.write_bytes(b"%PDF-1.7\nconteudo")

    validate_pdf(download)
