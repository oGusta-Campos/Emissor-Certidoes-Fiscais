from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from certidoes_app.ged_api import GedApiDocument
from certidoes_app.ged_preparation import PreparedGedDocument


class GedAutomationError(RuntimeError):
    """The Tri7 GED could not safely continue the requested operation."""


class GedAutomationUncertainError(GedAutomationError):
    """The operation may have been submitted, so automatic retry is unsafe."""


class GedAutomationCancelled(GedAutomationError):
    """The user asked the GED operation to stop before its next action."""


@dataclass(frozen=True, slots=True)
class GedProgress:
    seller_name: str
    status: str
    message: str
    completed_count: int
    total_count: int


@dataclass(frozen=True, slots=True)
class GedWorkflowDocument:
    seller_name: str
    description: str
    document: GedApiDocument


@dataclass(frozen=True, slots=True)
class GedWorkflowResult:
    completed_sellers: tuple[str, ...]
    cancelled: bool = False
    documents: tuple[GedWorkflowDocument, ...] = ()
    approved_sellers: tuple[str, ...] = ()


class Tri7GedApiPort(Protocol):
    def connect(self) -> int: ...

    def documents_for_order(self, order_number: str) -> tuple[GedApiDocument, ...]: ...

    def include_pdf(
        self,
        order_number: str,
        document_type_id: int,
        pdf_path: Path,
        description: str,
    ) -> GedApiDocument: ...


class Tri7GedApprovalPort(Protocol):
    def connect(self) -> None: ...

    def open_order_ged(self, order_number: str) -> None: ...

    def remember_approval_timestamp(self, description: str, value: str) -> None: ...

    def approve_document(self, description: str) -> bool: ...


ProgressCallback = Callable[[GedProgress], None]
CancelCheck = Callable[[], bool]


class GedWorkflow:
    """Upload one consolidated PDF per seller through the Tri7 API."""

    def __init__(self, api: Tri7GedApiPort) -> None:
        self.api = api

    def run(
        self,
        order_number: str,
        documents: Sequence[PreparedGedDocument],
        on_progress: ProgressCallback | None = None,
        should_cancel: CancelCheck | None = None,
    ) -> GedWorkflowResult:
        items = tuple(documents)
        if not items:
            raise GedAutomationError("Não há documentos consolidados para incluir.")
        normalized_order = re.sub(r"\D", "", str(order_number))
        if not normalized_order:
            raise GedAutomationError("Informe um número de pedido válido.")

        def report(item: PreparedGedDocument, status: str, message: str, done: int) -> None:
            if on_progress is not None:
                on_progress(GedProgress(item.seller_name, status, message, done, len(items)))

        def check_cancel() -> None:
            if should_cancel is not None and should_cancel():
                raise GedAutomationCancelled("Inclusão no GED cancelada pelo usuário.")

        for item in items:
            for warning in item.warnings:
                report(item, "Aviso", warning, 0)

        completed: list[str] = []
        included: list[GedWorkflowDocument] = []
        active_item = items[0]
        try:
            check_cancel()
            report(active_item, "Conectando", "Autenticando na API Tri7…", 0)
            document_type_id = self.api.connect()
            check_cancel()
            report(active_item, "Conferindo pedido", f"Consultando o GED do pedido {normalized_order}…", 0)
            self.api.documents_for_order(normalized_order)

            for index, item in enumerate(items):
                active_item = item
                check_cancel()
                report(
                    item,
                    "Incluindo",
                    f"Enviando e aprovando o PDF de {item.seller_name} no pedido {normalized_order} pela API…",
                    len(completed),
                )
                document = self.api.include_pdf(
                    normalized_order,
                    document_type_id,
                    item.pdf_path,
                    item.description,
                )
                included_item = GedWorkflowDocument(item.seller_name, document.descricao or item.description, document)
                included.append(included_item)
                completed.append(item.seller_name)
                message = "PDF incluído e aprovado pela API Tri7."
                status = "Aprovado"
                if document.reenvio:
                    message = "Este PDF já estava no pedido e consta aprovado no GED."
                report(item, status, message, index + 1)
        except GedAutomationCancelled:
            if active_item.seller_name not in completed:
                report(
                    active_item,
                    "Cancelado",
                    f"Inclusão interrompida. {len(completed)} PDF(s) confirmados no GED; confira o pedido antes de repetir.",
                    len(completed),
                )
            return GedWorkflowResult(
                tuple(completed), cancelled=True, documents=tuple(included),
                approved_sellers=tuple(completed),
            )

        return GedWorkflowResult(
            tuple(completed), documents=tuple(included), approved_sellers=tuple(completed)
        )


class GedApprovalWorkflow:
    """Approve only after the user explicitly starts this separate operation."""

    def __init__(self, tri7: Tri7GedApprovalPort, api: Tri7GedApiPort | None = None) -> None:
        self.tri7 = tri7
        self.api = api

    def run(
        self,
        order_number: str,
        documents: Sequence[GedWorkflowDocument],
        on_progress: ProgressCallback | None = None,
        should_cancel: CancelCheck | None = None,
    ) -> tuple[str, ...]:
        pending = tuple(
            item for item in documents
            if item.document.status_atual == "DOCUMENTO_ANEXADO"
        )
        if not pending:
            return ()
        normalized_order = re.sub(r"\D", "", str(order_number))
        if not normalized_order:
            raise GedAutomationError("Informe um número de pedido válido.")

        def check_cancel() -> None:
            if should_cancel is not None and should_cancel():
                raise GedAutomationCancelled("Aprovação no GED cancelada pelo usuário.")

        check_cancel()
        approved: list[str] = []
        if self.api is not None:
            self.api.connect()
            check_cancel()
            current = {item.ged_vinculo_id: item for item in self.api.documents_for_order(normalized_order)}
            refreshed: list[GedWorkflowDocument] = []
            for item in pending:
                actual = current.get(item.document.ged_vinculo_id)
                if (
                    actual is None or actual.situacao != "A"
                    or actual.ged_documento_id != item.document.ged_documento_id
                    or actual.ged_tipo_documento_id != item.document.ged_tipo_documento_id
                    or actual.descricao != item.description
                    or actual.hash_sha256 != item.document.hash_sha256
                ):
                    raise GedAutomationError(
                        f"O vínculo de {item.seller_name} mudou no GED. Confira o pedido antes de aprovar."
                    )
                if actual.status_atual == "APROVADO":
                    approved.append(item.seller_name)
                    if on_progress is not None:
                        on_progress(GedProgress(item.seller_name, "Aprovado", "Documento já aprovado no Tri7.", len(approved), len(pending)))
                elif actual.status_atual == "DOCUMENTO_ANEXADO":
                    refreshed.append(GedWorkflowDocument(item.seller_name, item.description, actual))
                else:
                    raise GedAutomationError(f"O documento de {item.seller_name} não está disponível para aprovação.")
            pending = tuple(refreshed)
            if not pending:
                return tuple(approved)

        self.tri7.connect()
        check_cancel()
        self.tri7.open_order_ged(normalized_order)
        for index, item in enumerate(pending):
            check_cancel()
            if not item.document.data_status:
                raise GedAutomationError(
                    f"A API não retornou data e hora para identificar com segurança {item.description}."
                )
            if on_progress is not None:
                on_progress(
                    GedProgress(
                        item.seller_name,
                        "Aprovando",
                        f"Aprovando no Tri7 o documento de {item.seller_name}…",
                        index,
                        len(pending),
                    )
                )
            self.tri7.remember_approval_timestamp(
                item.description, item.document.data_status
            )
            if not self.tri7.approve_document(item.description):
                raise GedAutomationUncertainError(
                    f"O Tri7 não confirmou a aprovação de {item.description}. Confira o GED antes de tentar novamente."
                )
            approved.append(item.seller_name)
            if on_progress is not None:
                on_progress(
                    GedProgress(
                        item.seller_name,
                        "Aprovado",
                        "Documento aprovado manualmente no Tri7.",
                        index + 1,
                        len(pending),
                    )
                )
        return tuple(approved)
