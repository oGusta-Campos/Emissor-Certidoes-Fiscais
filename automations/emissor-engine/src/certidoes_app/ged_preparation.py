from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

from pypdf import PdfReader

from certidoes_app.ged_pdf import (
    PdfMergeError,
    PdfMergeResult,
    SellerCertificatePlan,
    collect_seller_certificates,
    merge_certificate_pdfs,
)


class GedPreparationError(ValueError):
    """The order folder does not contain a usable seller document set."""


@dataclass(frozen=True, slots=True)
class PreparedGedDocument:
    seller_name: str
    description: str
    seller_folder: Path
    plan: SellerCertificatePlan
    merge_result: PdfMergeResult

    @property
    def pdf_path(self) -> Path:
        return self.merge_result.path

    @property
    def page_count(self) -> int:
        return self.merge_result.page_count

    @property
    def warnings(self) -> tuple[str, ...]:
        return self.plan.warnings


def _ascii_seller_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.upper())
    ascii_name = "".join(
        character for character in normalized if not unicodedata.combining(character)
    ).encode("ascii", "ignore").decode("ascii")
    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", ascii_name).strip(" ._")
    return safe_name or "VENDEDOR"


def _unused_output_path(directory: Path, seller_name: str) -> Path:
    stem = f"CERTIDOES FISCAIS - {_ascii_seller_name(seller_name)}"
    candidate = directory / f"{stem}.pdf"
    suffix = 2
    while candidate.exists():
        candidate = directory / f"{stem} ({suffix}).pdf"
        suffix += 1
    return candidate


def _existing_prepared_pdf(
    directory: Path,
    seller_name: str,
    plan: SellerCertificatePlan,
) -> PdfMergeResult | None:
    if not directory.is_dir():
        return None

    stem = f"CERTIDOES FISCAIS - {_ascii_seller_name(seller_name)}"
    pattern = re.compile(
        rf"^{re.escape(stem)}(?: \((\d+)\))?\.pdf$",
        re.IGNORECASE,
    )
    candidates: list[tuple[bool, int, int, str, Path]] = []
    newest_source_mtime = max(
        (item.path.stat().st_mtime_ns for item in plan.files if item.path.is_file()),
        default=0,
    )
    for path in directory.iterdir():
        if (
            path.suffix.casefold() != ".pdf"
            or path.name.casefold().startswith(".ged-")
            or not path.is_file()
        ):
            continue
        try:
            modified = path.stat().st_mtime_ns
        except FileNotFoundError:
            continue
        if modified < newest_source_mtime:
            continue
        match = pattern.fullmatch(path.name)
        suffix = int(match.group(1) or "1") if match else 0
        candidates.append((match is not None, modified, suffix, path.name.casefold(), path))

    # Keep the standard export as the first choice. Older orders may contain
    # only a consolidated PDF named by another program or by the operator.
    for *_, path in sorted(
        candidates,
        key=lambda candidate: (*candidate[:-1], candidate[-1].name),
        reverse=True,
    ):
        try:
            reader = PdfReader(path, strict=True)
            if reader.is_encrypted:
                continue
            page_count = len(reader.pages)
            if page_count > 0:
                return PdfMergeResult(path=path, page_count=page_count)
        except Exception:
            continue
    return None


def prepare_ged_documents(order_folder: Path) -> tuple[PreparedGedDocument, ...]:
    """Reuse an existing consolidated PDF or create one per seller.

    Source files are read only. GED output is stored below each seller's folder,
    outside the one-level source scan. Existing valid consolidations are reused;
    incomplete or invalid candidates are never replaced. If the GED folder
    holds a consolidation with another name, use it with its original path.
    """
    order_folder = Path(order_folder)
    certificate_root = order_folder / "Certidões"
    if not certificate_root.is_dir():
        raise GedPreparationError(f"A pasta não foi encontrada: {certificate_root}")

    prepared: list[PreparedGedDocument] = []
    for seller_folder in sorted(
        (path for path in certificate_root.iterdir() if path.is_dir()),
        key=lambda path: (path.name.casefold(), path.name),
    ):
        try:
            plan = collect_seller_certificates(seller_folder)
        except PdfMergeError as error:
            raise GedPreparationError(f"{seller_folder.name}: {error}") from error
        output_directory = seller_folder / "GED"
        merged = _existing_prepared_pdf(output_directory, seller_folder.name, plan)
        if merged is None:
            if not plan.files:
                continue
            output = _unused_output_path(output_directory, seller_folder.name)
            try:
                merged = merge_certificate_pdfs(
                    (item.path for item in plan.files),
                    output,
                )
            except PdfMergeError as error:
                raise GedPreparationError(f"{seller_folder.name}: {error}") from error
        elif not plan.files:
            # A ready-made PDF has no numbered inputs to compare with a manifest.
            plan = replace(plan, missing_numbers=())
        prepared.append(
            PreparedGedDocument(
                seller_name=seller_folder.name,
                description=f"CERTIDÕES FISCAIS - {seller_folder.name.upper()}",
                seller_folder=seller_folder,
                plan=plan,
                merge_result=merged,
            )
        )

    if not prepared:
        raise GedPreparationError(
            "Não encontrei PDFs consolidados válidos nas pastas GED nem "
            f"certidões numeradas nas pastas dos vendedores em {certificate_root}."
        )
    return tuple(prepared)
