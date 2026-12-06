from pathlib import Path

import pytest

from certidoes_app.portals.base import PortalDownload


def test_portal_download_requires_existing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Download inexistente"):
        PortalDownload(tmp_path / "missing.pdf")


def test_portal_download_keeps_existing_file(tmp_path: Path) -> None:
    download = tmp_path / "certificate.pdf"
    download.write_bytes(b"%PDF-1.7\ncontent")

    result = PortalDownload(download)

    assert result.path == download
