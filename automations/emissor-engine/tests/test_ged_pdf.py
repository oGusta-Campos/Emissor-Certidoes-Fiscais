from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from certidoes_app.ged_pdf import (
    PdfMergeError,
    collect_seller_certificates,
    merge_certificate_pdfs,
)


def make_pdf(path: Path, *, page_heights: tuple[int, ...] = (100,), password: str | None = None) -> None:
    writer = PdfWriter()
    for height in page_heights:
        writer.add_blank_page(width=100, height=height)
    if password:
        writer.encrypt(password)
    with path.open("wb") as stream:
        writer.write(stream)


def test_collect_orders_certificates_numerically_and_lists_missing_and_errors(tmp_path: Path) -> None:
    make_pdf(tmp_path / "8- CERTIDAO TRF.pdf")
    make_pdf(tmp_path / "2- CERTIDAO DEBITO TRABALHISTA.pdf")
    make_pdf(tmp_path / "4- FEITOS ESTADUAL 1o GRAU (erro na emissao).pdf")
    plan = collect_seller_certificates(tmp_path)

    assert [item.number for item in plan.files] == [2, 4, 8]
    assert plan.missing_numbers == (1, 3, 5, 6, 7)
    assert [(item.number, item.path.name) for item in plan.error_files] == [
        (4, "4- FEITOS ESTADUAL 1o GRAU (erro na emissao).pdf")
    ]
    assert plan.warnings == ("PDF com erro de emissão incluído no consolidado.",)


def test_collect_keeps_duplicate_certificate_numbers_in_stable_filename_order(tmp_path: Path) -> None:
    for name in (
        "6- CERTIDAO DEBITO IMOVEL (2).pdf",
        "6- CERTIDAO DEBITO IMOVEL.pdf",
        "6- CERTIDAO DEBITO IMOVEL (1).pdf",
        "8- CERTIDAO TRF.pdf",
    ):
        make_pdf(tmp_path / name)

    plan = collect_seller_certificates(tmp_path)

    assert [(item.number, item.path.name) for item in plan.files] == [
        (6, "6- CERTIDAO DEBITO IMOVEL (1).pdf"),
        (6, "6- CERTIDAO DEBITO IMOVEL (2).pdf"),
        (6, "6- CERTIDAO DEBITO IMOVEL.pdf"),
        (8, "8- CERTIDAO TRF.pdf"),
    ]
    assert plan.duplicate_numbers == (6,)
    assert plan.missing_numbers == (1, 2, 3, 4, 5, 7)


def test_merge_preserves_all_duplicates_at_their_number_position(tmp_path: Path) -> None:
    one = tmp_path / "1- FEDERAL.pdf"
    six_a = tmp_path / "6- IMOVEL (1).pdf"
    six_b = tmp_path / "6- IMOVEL (2).pdf"
    eight = tmp_path / "8- TRF.pdf"
    make_pdf(one, page_heights=(101,))
    make_pdf(six_a, page_heights=(106,))
    make_pdf(six_b, page_heights=(107,))
    make_pdf(eight, page_heights=(108,))

    result = merge_certificate_pdfs((eight, six_b, one, six_a), tmp_path / "all.pdf")

    assert [int(float(p.mediabox.height)) for p in PdfReader(result.path).pages] == [
        101, 106, 107, 108
    ]


def test_merge_includes_pdfs_marked_as_emission_errors_in_numeric_order(tmp_path: Path) -> None:
    first = tmp_path / "1- FEDERAL.pdf"
    failed = tmp_path / "4- FEITOS ESTADUAL (erro na emissão).pdf"
    last = tmp_path / "8- TRF.pdf"
    make_pdf(first, page_heights=(101,))
    make_pdf(failed, page_heights=(104,))
    make_pdf(last, page_heights=(108,))

    result = merge_certificate_pdfs((last, failed, first), tmp_path / "all.pdf")

    assert [int(float(page.mediabox.height)) for page in PdfReader(result.path).pages] == [
        101, 104, 108
    ]


def test_merge_preserves_numeric_order_and_all_pages_without_touching_sources(tmp_path: Path) -> None:
    first = tmp_path / "1- FEDERAL.pdf"
    second = tmp_path / "8- TRF.pdf"
    make_pdf(first, page_heights=(101, 102))
    make_pdf(second, page_heights=(108,))
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (first, second)}
    output = tmp_path / "GED" / "CERTIDOES FISCAIS - MARIA.pdf"

    result = merge_certificate_pdfs((second, first), output)

    reader = PdfReader(result.path)
    assert [int(float(page.mediabox.height)) for page in reader.pages] == [101, 102, 108]
    assert result.page_count == 3
    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in before.items())
    assert result.path.name == "CERTIDOES FISCAIS - MARIA.pdf"


def test_merge_will_not_overwrite_existing_consolidated_pdf(tmp_path: Path) -> None:
    source = tmp_path / "1- FEDERAL.pdf"
    output = tmp_path / "CERTIDOES FISCAIS.pdf"
    make_pdf(source)
    output.write_bytes(b"existing artifact")

    with pytest.raises(PdfMergeError, match="já existe"):
        merge_certificate_pdfs((source,), output)

    assert output.read_bytes() == b"existing artifact"


def test_merge_rejects_encrypted_input_without_creating_output(tmp_path: Path) -> None:
    source = tmp_path / "1- FEDERAL.pdf"
    output = tmp_path / "out.pdf"
    make_pdf(source, password="secret")

    with pytest.raises(PdfMergeError, match="protegido por senha"):
        merge_certificate_pdfs((source,), output)

    assert not output.exists()
