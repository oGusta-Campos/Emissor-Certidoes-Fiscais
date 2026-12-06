from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from certidoes_app.domain import CertificateKind, EmissionItem, LegalEntity, Seller
from certidoes_app.extension.protocol import (
    ActiveExtensionItem,
    ExtensionEvent,
    ExtensionEventType,
)


def emission_item() -> EmissionItem:
    return EmissionItem(
        Seller(
            full_name="Maria de Souza",
            cpf="52998224725",
            mother_name="Ana de Souza",
            birth_date=date(1980, 5, 2),
        ),
        CertificateKind.FEDERAL,
    )


def test_active_item_serializes_only_fields_required_by_extension() -> None:
    active = ActiveExtensionItem.from_emission_item("item-1", emission_item())

    assert active.to_dict() == {
        "item_id": "item-1",
        "kind": "FEDERAL",
        "seller": {
            "type": "PF",
            "document": "52998224725",
            "full_name": "Maria de Souza",
            "cpf": "52998224725",
            "mother_name": "Ana de Souza",
            "birth_date": "02/05/1980",
        },
    }


def test_active_item_serializes_company_without_personal_fields() -> None:
    item = EmissionItem(
        LegalEntity("Empresa Exemplo Ltda", "11222333000181"),
        CertificateKind.FEDERAL,
    )

    payload = ActiveExtensionItem.from_emission_item("item-pj", item).to_dict()

    assert payload == {
        "item_id": "item-pj",
        "kind": "FEDERAL",
        "seller": {
            "type": "PJ",
            "document": "11222333000181",
            "full_name": "Empresa Exemplo Ltda",
            "cnpj": "11222333000181",
        },
    }


def test_download_complete_requires_a_filename() -> None:
    with pytest.raises(ValueError, match="arquivo"):
        ExtensionEvent("item-1", ExtensionEventType.DOWNLOAD_COMPLETE)


def test_non_download_event_rejects_a_filename() -> None:
    with pytest.raises(ValueError, match="somente"):
        ExtensionEvent(
            "item-1",
            ExtensionEventType.FILLED,
            filename=Path(r"C:\Downloads\certidao.pdf"),
        )


def test_skip_requested_event_rejects_a_filename() -> None:
    with pytest.raises(ValueError, match="somente"):
        ExtensionEvent(
            "item-1",
            ExtensionEventType.SKIP_REQUESTED,
            filename=Path(r"C:\Downloads\certidao.pdf"),
        )


def test_capture_requested_event_rejects_a_filename() -> None:
    with pytest.raises(ValueError, match="somente"):
        ExtensionEvent(
            "item-1",
            ExtensionEventType.CAPTURE_REQUESTED,
            request_id="capture-1",
            filename=Path(r"C:\Downloads\certidao.pdf"),
        )


@pytest.mark.parametrize(
    "event_type",
    [
        ExtensionEventType.CAPTURE_REQUESTED,
        ExtensionEventType.CAPTURE_STARTED,
        ExtensionEventType.CAPTURE_COMPLETE,
        ExtensionEventType.CAPTURE_FAILED,
    ],
)
def test_capture_events_require_a_request_id(event_type: ExtensionEventType) -> None:
    kwargs = {"filename": Path("captura.pdf")} if event_type is ExtensionEventType.CAPTURE_COMPLETE else {}
    with pytest.raises(ValueError, match="identificador"):
        ExtensionEvent("item-1", event_type, **kwargs)


def test_capture_complete_serializes_its_correlation_id_and_filename() -> None:
    event = ExtensionEvent(
        "item-1",
        ExtensionEventType.CAPTURE_COMPLETE,
        "Captura concluída.",
        Path(r"C:\Downloads\captura.pdf"),
        request_id="capture-1",
    )

    assert event.to_dict() == {
        "item_id": "item-1",
        "type": "capture_complete",
        "message": "Captura concluída.",
        "filename": r"C:\Downloads\captura.pdf",
        "request_id": "capture-1",
    }


def test_event_payload_never_serializes_a_filename_for_regular_status() -> None:
    event = ExtensionEvent(
        "item-1",
        ExtensionEventType.WAITING_USER,
        "Confira os dados e clique em Emitir.",
    )

    assert event.to_dict() == {
        "item_id": "item-1",
        "type": "waiting_user",
        "message": "Confira os dados e clique em Emitir.",
    }


def test_diagnostic_event_carries_only_a_message() -> None:
    event = ExtensionEvent(
        "item-1",
        ExtensionEventType.DIAGNOSTIC,
        '{"step":"field-verified"}',
    )

    assert event.to_dict() == {
        "item_id": "item-1",
        "type": "diagnostic",
        "message": '{"step":"field-verified"}',
    }
