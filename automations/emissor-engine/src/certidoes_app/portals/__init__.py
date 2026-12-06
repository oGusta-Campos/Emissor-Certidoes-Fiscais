"""Adaptadores dos portais públicos de certidões."""

from certidoes_app.domain import CertificateKind
from certidoes_app.portals.base import CertificatePortal
from certidoes_app.portals.federal import FederalPortal
from certidoes_app.portals.labor import LaborPortal
from certidoes_app.portals.morrinhos import MorrinhosContributorPortal, MorrinhosPropertyPortal
from certidoes_app.portals.state_go import StateGoPortal
from certidoes_app.portals.tjgo import TjgoFirstPortal, TjgoSecondPortal
from certidoes_app.portals.trf import TrfPortal


def create_portals() -> dict[CertificateKind, CertificatePortal]:
    portals: tuple[CertificatePortal, ...] = (
        FederalPortal(),
        LaborPortal(),
        StateGoPortal(),
        TjgoFirstPortal(),
        TjgoSecondPortal(),
        MorrinhosPropertyPortal(),
        MorrinhosContributorPortal(),
        TrfPortal(),
    )
    return {portal.kind: portal for portal in portals}
