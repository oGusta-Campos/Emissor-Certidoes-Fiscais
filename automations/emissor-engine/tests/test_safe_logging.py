import logging
from datetime import date
from pathlib import Path

from certidoes_app.diagnostics import DiagnosticLog
from certidoes_app.domain import CertificateKind, EmissionItem, LegalEntity, Seller
from certidoes_app.safe_logging import SafeLogger


def test_safe_logger_redacts_all_supplied_sensitive_values(caplog) -> None:
    caplog.set_level(logging.ERROR)
    logger = SafeLogger(logging.getLogger("certidoes-test"))

    logger.error(
        "falha cpf=52998224725 mãe=Ana de Souza data=02/05/1980",
        sensitive_values=("52998224725", "Ana de Souza", "02/05/1980"),
    )

    assert "52998224725" not in caplog.text
    assert "Ana de Souza" not in caplog.text
    assert "02/05/1980" not in caplog.text
    assert caplog.text.count("[DADO PROTEGIDO]") == 3


def test_safe_logger_does_not_change_operational_message(caplog) -> None:
    caplog.set_level(logging.INFO)
    logger = SafeLogger(logging.getLogger("certidoes-test"))

    logger.info("Certidão federal concluída")

    assert "Certidão federal concluída" in caplog.text


def diagnostic_item() -> EmissionItem:
    return EmissionItem(
        Seller("Maria de Souza", "52998224725", "Ana de Souza", date(1980, 5, 2)),
        CertificateKind.FEDERAL,
    )


def test_diagnostic_log_redacts_company_name_and_cnpj_without_writing() -> None:
    item = EmissionItem(
        LegalEntity("Empresa Exemplo Ltda", "11222333000181"),
        CertificateKind.FEDERAL,
    )
    diagnostics = DiagnosticLog(Path("unused.log"))

    redacted = diagnostics._redact(
        "cnpj=11.222.333/0001-81 nome=Empresa Exemplo Ltda",
        item,
    )

    assert "11.222.333/0001-81" not in redacted
    assert "Empresa Exemplo Ltda" not in redacted
    assert redacted.count("[DADO PROTEGIDO]") == 2


def test_diagnostic_log_redacts_personal_data_before_writing(tmp_path: Path) -> None:
    path = tmp_path / "logs" / "emissor-certidoes.log"
    diagnostics = DiagnosticLog(path)

    diagnostics.write(
        diagnostic_item(),
        "campo=cpf valor=529.982.247-25 nome=Maria de Souza data=02/05/1980",
    )

    contents = path.read_text(encoding="utf-8")
    assert "529" not in contents
    assert "Maria de Souza" not in contents
    assert "02/05/1980" not in contents
    assert "FEDERAL" in contents
    assert "[DADO PROTEGIDO]" in contents


def test_diagnostic_log_rotates_old_entries(tmp_path: Path) -> None:
    path = tmp_path / "emissor-certidoes.log"
    diagnostics = DiagnosticLog(path, max_bytes=180, backup_count=2)

    for index in range(20):
        diagnostics.write(diagnostic_item(), f"etapa=teste resultado={index} " + "x" * 60)

    assert path.is_file()
    assert path.with_suffix(".log.1").is_file()
    assert path.with_suffix(".log.2").is_file()
    assert not path.with_suffix(".log.3").exists()
