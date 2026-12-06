from __future__ import annotations

import hashlib
import os
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from certidoes_app.ged_preparation import prepare_ged_documents


def make_pdf(path: Path, height: int) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=height)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        writer.write(stream)


def test_prepares_every_pdf_in_numeric_order_and_warns_about_error_names(tmp_path: Path) -> None:
    seller = tmp_path / "Pedido 20.266" / "Certidões" / "JOÃO EXEMPLO"
    sources = (
        (seller / "8- CERTIDAO TRF.pdf", 108),
        (seller / "6- IMOVEL (2).pdf", 107),
        (seller / "1- FEDERAL.pdf", 101),
        (seller / "6- IMOVEL (erro na emissão).pdf", 106),
        (seller / "6- IMOVEL.pdf", 105),
    )
    for path, height in sources:
        make_pdf(path, height)
    hashes = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path, _ in sources}

    (document,) = prepare_ged_documents(tmp_path / "Pedido 20.266")

    assert document.seller_name == "JOÃO EXEMPLO"
    assert document.description == "CERTIDÕES FISCAIS - JOÃO EXEMPLO"
    assert "JOAO EXEMPLO" in document.pdf_path.name
    assert all(ord(character) < 128 for character in document.pdf_path.name)
    assert document.plan.duplicate_numbers == (6,)
    assert len(document.plan.error_files) == 1
    assert document.warnings == ("PDF com erro de emissão incluído no consolidado.",)
    assert [int(float(page.mediabox.height)) for page in PdfReader(document.pdf_path).pages] == [
        101, 107, 106, 105, 108
    ]
    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in hashes.items())


def test_repeated_preparation_reuses_existing_consolidated_pdf(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 1"
    seller = order / "Certidões" / "MARIA"
    make_pdf(seller / "1- CERTIDAO.pdf", 101)

    first = prepare_ged_documents(order)[0]
    original_bytes = first.pdf_path.read_bytes()
    second = prepare_ged_documents(order)[0]

    assert second.pdf_path == first.pdf_path
    assert second.page_count == 1
    assert second.pdf_path.read_bytes() == original_bytes


def test_existing_prepared_pdf_is_reused_even_without_numbered_sources(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 1"
    seller = order / "Certidões" / "MARIA"
    existing = seller / "GED" / "CERTIDOES FISCAIS - MARIA.pdf"
    make_pdf(existing, 101)

    (document,) = prepare_ged_documents(order)

    assert document.pdf_path == existing
    assert document.page_count == 1
    assert document.plan.files == ()


def test_reuses_most_recent_prepared_pdf_when_old_runs_left_multiple_files(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 1"
    seller = order / "Certidões" / "MARIA"
    make_pdf(seller / "1- CERTIDAO.pdf", 101)
    older = seller / "GED" / "CERTIDOES FISCAIS - MARIA.pdf"
    newer = seller / "GED" / "CERTIDOES FISCAIS - MARIA (2).pdf"
    make_pdf(older, 101)
    make_pdf(newer, 102)
    os.utime(older, (1_600_000_000, 1_600_000_000))
    os.utime(newer, (1_700_000_000, 1_700_000_000))

    (document,) = prepare_ged_documents(order)

    assert document.pdf_path == newer
    assert document.page_count == 1
    assert int(float(PdfReader(document.pdf_path).pages[0].mediabox.height)) == 102


def test_existing_consolidated_pdf_is_not_overwritten(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 1"
    seller = order / "Certidões" / "JOÃO"
    make_pdf(seller / "1- CERTIDAO.pdf", 101)
    existing = seller / "GED" / "CERTIDOES FISCAIS - JOAO.pdf"
    existing.parent.mkdir()
    existing.write_bytes(b"do not replace")

    document = prepare_ged_documents(order)[0]

    assert document.pdf_path != existing
    assert existing.read_bytes() == b"do not replace"
    assert " (2).pdf" in document.pdf_path.name


def test_uses_existing_ged_pdfs_by_seller_with_their_original_names(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 123"
    folder = order / "Certidões"
    first = folder / "Álvaro Teste" / "GED" / "Certidões mescladas.pdf"
    second = folder / "Bruna Teste" / "GED" / "Certidões mescladas.PDF"
    numbered = folder / "Carlos Teste" / "1- CERTIDAO.pdf"
    for path, height in ((first, 101), (second, 102), (numbered, 103)):
        make_pdf(path, height)
    make_pdf(folder / "Sem documentos" / "Outro arquivo.pdf", 104)
    originals = {path: path.read_bytes() for path in (first, second, numbered)}

    documents = prepare_ged_documents(order)

    assert [item.seller_name for item in documents] == ["Bruna Teste", "Carlos Teste", "Álvaro Teste"]
    by_seller = {item.seller_name: item for item in documents}
    for name, original in (("Álvaro Teste", first), ("Bruna Teste", second)):
        document = by_seller[name]
        assert document.seller_folder == original.parent.parent
        assert document.pdf_path == original
        assert document.page_count == 1
        assert document.plan.files == ()
        assert document.plan.missing_numbers == ()
        assert list(original.parent.iterdir()) == [original]
    assert by_seller["Carlos Teste"].pdf_path.parent == numbered.parent / "GED"
    assert all(path.read_bytes() == original for path, original in originals.items())


def test_other_ged_names_use_most_recent_valid_pdf_and_ignore_incomplete_files(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 123"
    ged = order / "Certidões" / "ANA" / "GED"
    older = ged / "Certidões antiga.pdf"
    current = ged / "PDF mesclado.pdf"
    temporary = ged / ".ged-teste.pdf"
    for path, height, modified in (
        (older, 101, 1_700_000_000),
        (current, 102, 1_700_000_010),
        (temporary, 103, 1_700_000_030),
    ):
        make_pdf(path, height)
        os.utime(path, (modified, modified))
    invalid = ged / "CERTIDOES FISCAIS - ANA.pdf"
    invalid.write_bytes(b"not a PDF")
    os.utime(invalid, (1_700_000_020, 1_700_000_020))

    (document,) = prepare_ged_documents(order)

    assert document.pdf_path == current
    assert int(PdfReader(document.pdf_path).pages[0].mediabox.height) == 102
    assert invalid.read_bytes() == b"not a PDF"


def test_fresh_ged_pdf_with_other_name_is_reused_even_if_numbered_sources_exist(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 123"
    seller = order / "Certidões" / "ANA"
    original = seller / "1- CERTIDAO.pdf"
    merged = seller / "GED" / "PDF mesclado em outro programa.pdf"
    make_pdf(original, 101)
    make_pdf(merged, 102)
    os.utime(original, (1_700_000_000, 1_700_000_000))
    os.utime(merged, (1_700_000_010, 1_700_000_010))

    (document,) = prepare_ged_documents(order)

    assert document.pdf_path == merged
    assert len(document.plan.files) == 1
    assert list(merged.parent.iterdir()) == [merged]


def test_old_consolidated_pdf_is_rebuilt_if_numbered_certificates_are_newer(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 123"
    seller = order / "Certidões" / "ANA"
    older = seller / "GED" / "PDF antigo.pdf"
    original = seller / "1- CERTIDAO.pdf"
    make_pdf(older, 101)
    make_pdf(original, 102)
    os.utime(older, (1_700_000_000, 1_700_000_000))
    os.utime(original, (1_700_000_010, 1_700_000_010))
    original_consolidated = older.read_bytes()

    (document,) = prepare_ged_documents(order)

    assert document.pdf_path == seller / "GED" / "CERTIDOES FISCAIS - ANA.pdf"
    assert int(PdfReader(document.pdf_path).pages[0].mediabox.height) == 102
    assert older.read_bytes() == original_consolidated


def test_preserves_priority_for_an_existing_valid_standard_consolidation(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 123"
    ged = order / "Certidões" / "ANA" / "GED"
    standard = ged / "CERTIDOES FISCAIS - ANA.pdf"
    other = ged / "Outras certidões.pdf"
    make_pdf(standard, 101)
    make_pdf(other, 102)
    os.utime(standard, (1_700_000_000, 1_700_000_000))
    os.utime(other, (1_700_000_010, 1_700_000_010))

    (document,) = prepare_ged_documents(order)

    assert document.pdf_path == standard


def test_prepares_manually_numbered_pdfs_using_dot_as_separator(tmp_path: Path) -> None:
    order = tmp_path / "Pedido 16.364"
    seller = order / "Certidões" / "VENDEDOR TESTE"
    for name, height in (
        ("07. CERTIDAO TRF.pdf", 107),
        ("02. CERTIDAO TRABALHISTA.pdf", 102),
        ("01. CERTIDAO FEDERAL.pdf", 101),
        ("06.1. CERTIDAO IMOVEL.pdf", 106),
        ("07.pdf", 150),
    ):
        make_pdf(seller / name, height)

    (document,) = prepare_ged_documents(order)

    assert document.seller_name == "VENDEDOR TESTE"
    assert document.pdf_path.parent == seller / "GED"
    assert [item.number for item in document.plan.files] == ["1", "2", "6.1", "7"]
    assert [int(page.mediabox.height) for page in PdfReader(document.pdf_path).pages] == [101, 102, 106, 107]
