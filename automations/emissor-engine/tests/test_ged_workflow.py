from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace
import pytest

from certidoes_app.ged_api import GedApiDocument
from certidoes_app.ged_workflow import GedApprovalWorkflow, GedAutomationError, GedWorkflow


class FakeGedApi:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def connect(self) -> int:
        self.calls.append(("connect",))
        return 262

    def documents_for_order(self, order_number: str) -> tuple[GedApiDocument, ...]:
        self.calls.append(("list", order_number))
        return ()

    def include_pdf(
        self,
        order_number: str,
        document_type_id: int,
        pdf_path: Path,
        description: str,
    ) -> GedApiDocument:
        self.calls.append(("include", order_number, document_type_id, pdf_path, description))
        return GedApiDocument(
            ged_vinculo_id=len([call for call in self.calls if call[0] == "include"]),
            ged_documento_id=35279,
            ged_tipo_documento_id=document_type_id,
            descricao=description,
            status_atual="DOCUMENTO_ANEXADO",
            data_status="2026-10-08T10:00:00",
            modo_status="MANUAL",
            hash_sha256="A" * 64,
        )


class FakeApprover:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def connect(self) -> None:
        self.calls.append(("connect",))

    def open_order_ged(self, order_number: str) -> None:
        self.calls.append(("open", order_number))

    def remember_approval_timestamp(self, description: str, value: str) -> None:
        self.calls.append(("timestamp", description, value))

    def approve_document(self, description: str) -> bool:
        self.calls.append(("approve", description))
        return True


def document(name: str, warning: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        seller_name=name,
        description=f"CERTIDÕES FISCAIS - {name}",
        pdf_path=Path(f"{name}.pdf"),
        warnings=(warning,) if warning else (),
    )


def test_ged_workflow_uploads_one_pdf_per_seller_without_approving() -> None:
    api = FakeGedApi()
    progress = []

    result = GedWorkflow(api).run(
        "20.266",
        (document("VENDEDOR A", "PDF com erro de emissão incluído no consolidado."), document("VENDEDOR B")),
        progress.append,
    )

    assert result.completed_sellers == ("VENDEDOR A", "VENDEDOR B")
    assert [call for call in api.calls if call[0] == "include"] == [
        ("include", "20266", 262, Path("VENDEDOR A.pdf"), "CERTIDÕES FISCAIS - VENDEDOR A"),
        ("include", "20266", 262, Path("VENDEDOR B.pdf"), "CERTIDÕES FISCAIS - VENDEDOR B"),
    ]
    assert result.approved_sellers == ()
    assert all(item.document.status_atual == "DOCUMENTO_ANEXADO" for item in result.documents)
    assert any("PDF com erro de emissão incluído" in item.message for item in progress)
    assert [item.status for item in progress if item.seller_name == "VENDEDOR B"][-1] == "Anexado"


def test_upload_cancellation_stops_before_the_next_seller() -> None:
    api = FakeGedApi()
    result = GedWorkflow(api).run(
        "20266",
        (document("VENDEDOR A"), document("VENDEDOR B")),
        should_cancel=lambda: len([call for call in api.calls if call[0] == "include"]) == 1,
    )

    assert result.cancelled
    assert result.completed_sellers == ("VENDEDOR A",)
    assert [call[3] for call in api.calls if call[0] == "include"] == [Path("VENDEDOR A.pdf")]


def test_documents_are_approved_only_after_the_separate_approval_workflow_runs() -> None:
    api = FakeGedApi()
    upload = GedWorkflow(api).run("20266", (document("VENDEDOR A"),))
    approver = FakeApprover()

    approved = GedApprovalWorkflow(approver).run("20266", upload.documents)

    assert approver.calls == [
        ("connect",),
        ("open", "20266"),
        ("timestamp", "CERTIDÕES FISCAIS - VENDEDOR A", "2026-10-08T10:00:00"),
        ("approve", "CERTIDÕES FISCAIS - VENDEDOR A"),
    ]
    assert approved == ("VENDEDOR A",)


def test_approval_rechecks_exact_link_and_skips_documents_already_approved_manually():
    api = FakeGedApi()
    upload = GedWorkflow(api).run("20266", (document("VENDEDOR A"),))
    actual = replace(upload.documents[0].document, status_atual="APROVADO")
    api.documents_for_order = lambda order: (actual,)
    approver = FakeApprover()
    progress = []

    approved = GedApprovalWorkflow(approver, api).run("20266", upload.documents, progress.append)

    assert approved == ("VENDEDOR A",)
    assert not approver.calls
    assert progress[-1].status == "Aprovado"


@pytest.mark.parametrize("changes", [{"hash_sha256":"B" * 64}, {"situacao":"I"}, {"descricao":"OUTRO PDF"}, {"ged_documento_id":123}])
def test_approval_stops_if_the_confirmed_api_link_has_changed(changes):
    api = FakeGedApi()
    upload = GedWorkflow(api).run("20266", (document("VENDEDOR A"),))
    actual = replace(upload.documents[0].document, **changes)
    api.documents_for_order = lambda order: (actual,)
    approver = FakeApprover()

    with pytest.raises(GedAutomationError, match="mudou no GED"):
        GedApprovalWorkflow(approver, api).run("20266", upload.documents)

    assert not approver.calls
