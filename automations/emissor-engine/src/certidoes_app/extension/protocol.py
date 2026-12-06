from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from certidoes_app.domain import (
    CertificateKind,
    EmissionItem,
    LegalEntity,
    RuralProperty,
    RuralPropertyOwner,
    Seller,
    is_property_certificate,
)


class ExtensionEventType(StrEnum):
    TAB_OPENED = "tab_opened"
    FILLED = "filled"
    WAITING_USER = "waiting_user"
    DOWNLOAD_STARTED = "download_started"
    DOWNLOAD_COMPLETE = "download_complete"
    PORTAL_ERROR = "portal_error"
    MANUAL_BLOCKED = "manual_blocked"
    SKIP_REQUESTED = "skip_requested"
    CAPTURE_REQUESTED = "capture_requested"
    CAPTURE_STARTED = "capture_started"
    CAPTURE_COMPLETE = "capture_complete"
    CAPTURE_FAILED = "capture_failed"
    DIAGNOSTIC = "diagnostic"
    RESTART_REQUESTED = "restart_requested"


@dataclass(frozen=True, slots=True)
class ActiveExtensionItem:
    item_id: str
    item: EmissionItem
    reload_current: bool = False
    rural_property: RuralProperty | None = None

    def __post_init__(self) -> None:
        if not self.item_id.strip():
            raise ValueError("Identificador do item vazio")

    @classmethod
    def from_emission_item(
        cls,
        item_id: str,
        item: EmissionItem,
        *,
        reload_current: bool = False,
        rural_property: RuralProperty | None = None,
    ) -> "ActiveExtensionItem":
        if (
            rural_property is None
            and item.property is not None
            and is_property_certificate(item.kind)
        ):
            seller = item.seller
            selected_owner = (
                seller
                if isinstance(seller, RuralPropertyOwner)
                else RuralPropertyOwner(seller.display_name, seller.document)
                if item.kind is CertificateKind.RURAL_CCIR
                else None
            )
            rural_property = RuralProperty(
                rural_code=item.property.rural_code,
                cib=item.property.cib,
                uf=item.property.uf,
                municipality=item.property.municipality,
                holder=selected_owner,
                matricula=item.property.matricula,
            )
        return cls(
            item_id=item_id,
            item=item,
            reload_current=reload_current,
            rural_property=rural_property,
        )

    def to_dict(self) -> dict[str, Any]:
        seller = self.item.seller
        seller_payload: dict[str, str] = {
            "type": seller.holder_type.value,
            "document": seller.document,
            "full_name": seller.display_name,
        }
        if isinstance(seller, LegalEntity):
            seller_payload["cnpj"] = seller.cnpj
        elif isinstance(seller, Seller):
            seller_payload.update(
                {
                    "cpf": seller.cpf,
                    "mother_name": seller.mother_name,
                    "birth_date": seller.birth_date.strftime("%d/%m/%Y"),
                }
            )
        else:
            seller_payload[
                "cnpj" if seller.holder_type.value == "PJ" else "cpf"
            ] = seller.document
        payload = {
            "item_id": self.item_id,
            "kind": self.item.kind.name,
            "seller": seller_payload,
        }
        if is_property_certificate(self.item.kind) and self.rural_property is not None:
            rural = self.rural_property
            rural_payload: dict[str, str] = {
                "rural_code": rural.rural_code,
                "cib": rural.cib,
                "uf": rural.uf,
                "municipality": rural.municipality,
            }
            if rural.holder is not None:
                rural_payload.update(
                    {
                        "declarant_type": rural.holder.holder_type.value,
                        "document": rural.holder.document,
                        "full_name": rural.holder.display_name,
                    }
                )
            payload["rural_property"] = rural_payload
        if self.reload_current:
            payload["reload_current"] = True
        return payload


@dataclass(frozen=True, slots=True)
class ExtensionEvent:
    item_id: str
    type: ExtensionEventType
    message: str = ""
    filename: Path | None = None
    request_id: str = ""

    def __post_init__(self) -> None:
        if not self.item_id.strip():
            raise ValueError("Identificador do item vazio")
        capture_types = {
            ExtensionEventType.CAPTURE_REQUESTED,
            ExtensionEventType.CAPTURE_STARTED,
            ExtensionEventType.CAPTURE_COMPLETE,
            ExtensionEventType.CAPTURE_FAILED,
        }
        if self.type in capture_types:
            if not self.request_id.strip():
                raise ValueError("O evento de captura exige um identificador")
        elif self.request_id:
            raise ValueError("O identificador é permitido somente em eventos de captura")
        if self.type in {
            ExtensionEventType.DOWNLOAD_COMPLETE,
            ExtensionEventType.CAPTURE_COMPLETE,
        }:
            if self.filename is None:
                raise ValueError("O evento de download concluído exige um arquivo")
            object.__setattr__(self, "filename", Path(self.filename))
        elif self.filename is not None:
            raise ValueError("O arquivo é permitido somente no download concluído")

    def to_dict(self) -> dict[str, str]:
        payload = {
            "item_id": self.item_id,
            "type": self.type.value,
            "message": self.message,
        }
        if self.filename is not None:
            payload["filename"] = str(self.filename)
        if self.request_id:
            payload["request_id"] = self.request_id
        return payload
