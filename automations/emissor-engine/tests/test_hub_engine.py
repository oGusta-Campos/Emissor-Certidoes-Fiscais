from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import sys
import threading
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from certidoes_app.domain import CertificateKind, EmissionItem, EmissionProperty, EmissionResult, PropertyType, Seller
from certidoes_app.hub_engine import Engine, EngineError, ProtocolServer
from certidoes_app.hub_rules import analyze_input, build_request
from certidoes_app.settings import AppSettings


def holder():
    return {"holderType": "PF", "name": "Pessoa de teste", "document": "52998224725", "motherName": "Mãe de teste", "birthDate": "1980-01-02"}


def payload(tmp_path):
    return {"orderNumber": "1234", "baseDir": str(tmp_path), "sellers": [holder()], "properties": [], "certificates": ["FEDERAL"]}


class Services:
    def __init__(self, tmp_path):
        self.settings = AppSettings(tmp_path)
        self.cancelled = threading.Event()
        self.started = threading.Event()
        self.closed = False

    def start(self): pass
    def close(self): self.closed = True
    def extension_connected(self): return True
    def begin_session(self): self.cancelled.clear()
    def reset_session(self): self.cancelled.set()
    def skip_current(self): return True
    def repeat_current(self): return True
    def capture_current_error(self): return True

    async def run(self, request, on_update):
        self.started.set()
        while not self.cancelled.is_set():
            await asyncio.sleep(.005)
        return ()


def test_output_folder_is_persisted_and_used_to_validate_the_order(tmp_path, monkeypatch):
    from certidoes_app import settings as settings_module

    monkeypatch.setattr(settings_module, "DEFAULT_SETTINGS_PATH", tmp_path / "settings.json")
    # Even a configured base named like an order must remain a base directory.
    destination = tmp_path / "Pedido 99.001"
    destination.mkdir()
    engine = Engine(Services(tmp_path))

    engine.handle("settings.setOutputFolder", {"baseDir": str(destination)})
    assert engine.handle("snapshot", {})["baseDir"] == str(destination)
    restarted_services = Services(tmp_path)
    restarted_services.settings = settings_module.load_settings()
    restarted = Engine(restarted_services)
    data = payload(tmp_path)
    del data["baseDir"]
    validation = restarted.handle("emission.validate", data)
    assert Path(validation["orderFolder"]) == destination / "Pedido 1.234"

    with pytest.raises(ValueError, match="pasta existente"):
        restarted.handle("settings.setOutputFolder", {"baseDir": str(tmp_path / "missing")})
    assert settings_module.load_settings().base_dir == destination


def test_domain_conversion_retains_mixed_properties_and_additional_owners(tmp_path):
    data = payload(tmp_path)
    data["certificates"] = ["MUNICIPAL_PROPERTY", "RURAL_CCIR"]
    data["properties"] = [
        {"matricula": "10", "propertyType": "urban", "certificateHolder": holder()},
        {"matricula": "11", "propertyType": "rural", "ruralCode": "1234567890123", "uf": "Goiás", "municipality": "Morrinhos", "certificateHolder": holder(), "owners": [{"name": "Outro proprietário", "document": "11144477735"}], "additionalCertificateHolders": [{"name": "Outro proprietário", "document": "11144477735"}]},
    ]
    request, settings = build_request(data, AppSettings(tmp_path))
    assert request.property_scope.value == "mixed"
    assert request.properties[1].additional_certificate_holders[0].document == "11144477735"
    assert settings.base_dir == tmp_path


def test_pf_required_api_data_and_duplicate_holders_rejected(tmp_path):
    data = payload(tmp_path)
    data["sellers"][0]["motherName"] = ""
    with pytest.raises(ValueError, match="mãe"):
        build_request(data, AppSettings(tmp_path))
    data["sellers"] = [holder(), holder()]
    with pytest.raises(ValueError, match="repetid"):
        build_request(data, AppSettings(tmp_path))


def test_analysis_matches_first_original_owner_and_reports_unmatched(tmp_path):
    data = payload(tmp_path)
    data["properties"] = [
        {"matricula": "10", "propertyType": "urban", "owners": [{"name": "Pessoa", "document": "52998224725"}]},
        {"matricula": "11", "propertyType": "rural", "owners": []},
    ]
    analysis = analyze_input(data)
    assert analysis["scope"] == "mixed"
    assert analysis["properties"][0]["certificateHolder"]["document"] == "52998224725"
    assert analysis["holderChoices"][1]["selectionRequired"]
    assert len(analysis["certificates"]) == 10


def test_cancellation_and_snapshot_stay_responsive_during_worker(tmp_path):
    services = Services(tmp_path)
    engine = Engine(services)
    operation_id = engine.handle("emission.start", payload(tmp_path))["operationId"]
    assert services.started.wait(1)
    assert engine.handle("snapshot", {})["operation"]["state"] == "running"
    with pytest.raises(EngineError, match="andamento") as error:
        engine.handle("emission.start", payload(tmp_path))
    assert error.value.code == "BUSY"
    engine.handle("operation.cancel", {"operationId": operation_id})
    engine.wait_idle(2)
    assert engine.handle("snapshot", {})["operation"]["state"] == "cancelled"


def test_snapshot_and_operation_events_use_monotonic_revisions(tmp_path):
    services = Services(tmp_path)
    engine = Engine(services)
    events = []
    engine.emit = lambda name, data: events.append((name, data))
    engine.handle("emission.start", payload(tmp_path))
    assert services.started.wait(1)
    running = engine.handle("snapshot", {})
    assert running["operation"]["state"] == "running"
    engine.handle("operation.cancel", {"operationId": running["operation"]["operationId"]})
    engine.wait_idle(2)
    completed = engine.handle("snapshot", {})
    assert completed["operation"]["state"] == "cancelled"
    revisions = [data["revision"] for name, data in events if name.startswith("operation.")]
    assert revisions == sorted(set(revisions))
    assert running["revision"] > revisions[0]
    assert completed["revision"] > running["revision"]


def test_control_rejects_different_operation_id(tmp_path):
    engine = Engine(Services(tmp_path))
    with pytest.raises(EngineError) as error:
        engine.handle("emission.skip", {"operationId": "wrong"})
    assert error.value.code == "NOT_FOUND"


def test_shutdown_waits_for_cooperative_worker_before_bridge_close(tmp_path):
    services = Services(tmp_path)
    engine = Engine(services)
    engine.handle("emission.start", payload(tmp_path))
    assert services.started.wait(1)
    assert engine.handle("shutdown", {}) == {"closing": True}
    assert services.closed
    assert not engine.busy


def test_ged_fault_is_uncertain_and_cannot_be_replayed(tmp_path, monkeypatch):
    from certidoes_app import hub_engine
    engine = Engine(Services(tmp_path))
    engine._preparation = {"preparationId": "prep", "orderNumber": "1234", "orderFolder": str(tmp_path), "documents": []}
    engine._prepared_documents = (object(),)
    class Workflow:
        def __init__(self, api): pass
        def run(self, *args, **kwargs): raise RuntimeError("transferência interrompida")
    monkeypatch.setattr(hub_engine, "GedWorkflow", Workflow)
    monkeypatch.setattr(engine, "_ged_api", lambda: SimpleNamespace(base_url=hub_engine.API_BASE_URL))
    engine.handle("ged.start", {"preparationId": "prep"})
    engine.wait_idle(2)
    assert engine.handle("snapshot", {})["operation"]["state"] == "uncertain"
    with pytest.raises(EngineError) as error:
        engine.handle("ged.start", {"preparationId": "prep"})
    assert error.value.code == "RECONCILIATION_REQUIRED"


def test_ged_journal_survives_completion_until_reconciliation_is_acknowledged(tmp_path, monkeypatch):
    from certidoes_app import hub_engine

    journal = tmp_path / "journal.json"
    engine = Engine(Services(tmp_path), journal_path=journal)
    engine._preparation = {"preparationId": "prep", "orderNumber": "1234", "orderFolder": str(tmp_path), "documents": []}
    engine._prepared_documents = (object(),)

    class Workflow:
        def __init__(self, api): pass
        def run(self, *args, **kwargs): return {"documents": [], "approvedSellers": []}

    class Api:
        base_url = hub_engine.API_BASE_URL

        def connect(self): pass
        def documents_for_order(self, order_number): return []

    monkeypatch.setattr(hub_engine, "GedWorkflow", Workflow)
    monkeypatch.setattr(engine, "_ged_api", lambda: Api())
    engine.handle("ged.start", {"preparationId": "prep"})
    engine.wait_idle(2)

    assert engine.handle("snapshot", {})["operation"]["state"] == "completed"
    assert journal.is_file()

    recovered = Engine(Services(tmp_path), journal_path=journal)
    operation = recovered.handle("snapshot", {})["operation"]
    assert operation["state"] == "uncertain"
    recovered._ged_api = lambda: SimpleNamespace(base_url="https://other.example.test")
    with pytest.raises(EngineError, match="conexão Tri7 usada"):
        recovered.handle("ged.reconcile", {"operationId": operation["operationId"]})
    assert recovered.handle("snapshot", {})["operation"]["state"] == "uncertain"
    recovered._ged_api = lambda: Api()
    result = recovered.handle("ged.reconcile", {"operationId": operation["operationId"]})
    assert result["reconciled"] is True
    assert journal.is_file()

    with pytest.raises(EngineError) as error:
        recovered.handle("ged.start", {"preparationId": "prep"})
    assert error.value.code == "BUSY"

    recovered.handle("operation.finish", {"operationId": operation["operationId"]})
    assert not journal.exists()


def test_owner_review_requires_confirmation_and_does_not_delete_outside_root(tmp_path):
    engine = Engine(Services(tmp_path))
    seller_a = Seller("Pessoa A", "52998224725", "Mãe", date(1980, 1, 2))
    seller_b = Seller("Pessoa B", "11144477735", "Mãe", date(1980, 1, 2))
    property_data = EmissionProperty("10", PropertyType.URBAN, certificate_holder=seller_a)
    safe = tmp_path / "Pedido 1234" / "Certidões" / "Pessoa B" / "6.pdf"
    safe.parent.mkdir(parents=True)
    safe.write_bytes(b"pdf")
    keep = safe.parent.parent / "Pessoa A" / "keep.pdf"
    keep.parent.mkdir(parents=True)
    keep.write_bytes(b"pdf-a")
    outside = tmp_path / "other.pdf"
    outside.write_bytes(b"pdf")
    request, _ = build_request(payload(tmp_path), AppSettings(tmp_path))
    engine._request = request
    engine._operation = {"operationId": "op", "kind": "emission", "state": "completed", "results": [], "orderFolder": str(tmp_path / "Pedido 1234")}
    engine._results = [
        EmissionResult.completed(EmissionItem(seller_a, CertificateKind.MUNICIPAL_PROPERTY, property_data), keep),
        EmissionResult.completed(EmissionItem(seller_b, CertificateKind.MUNICIPAL_PROPERTY, property_data), safe, (safe, outside)),
    ]
    choices = {"operationId": "op", "selections": [{"matricula": "10", "document": seller_a.document}]}
    with pytest.raises(EngineError): engine.handle("emission.chooseOwners", choices)
    result = engine.handle("emission.chooseOwners", {**choices, "confirmRemoval": True})
    assert result == {"removed": 1, "failures": 1}
    assert outside.exists() and not safe.exists()


def test_owner_selection_survives_retry_and_does_not_offer_deleted_files(tmp_path):
    engine = Engine(Services(tmp_path))
    seller_a = Seller("Pessoa A", "52998224725", "Mãe", date(1980, 1, 2))
    seller_b = Seller("Pessoa B", "11144477735", "Mãe", date(1980, 1, 2))
    prop = EmissionProperty("10", PropertyType.URBAN, certificate_holder=seller_a)
    request, _ = build_request(payload(tmp_path), AppSettings(tmp_path))
    root = tmp_path / "Pedido 1234" / "Certidões"
    keep = root / "Pessoa A" / "6.pdf"
    remove = root / "Pessoa B" / "6.pdf"
    keep.parent.mkdir(parents=True)
    remove.parent.mkdir(parents=True)
    keep.write_bytes(b"pdf-a")
    remove.write_bytes(b"pdf-b")
    engine._request = request
    engine._operation = {"operationId": "first", "ownerSelectionKey": "same-request", "kind": "emission", "state": "completed", "results": [], "orderFolder": str(root.parent)}
    engine._results = [
        EmissionResult.completed(EmissionItem(seller_a, CertificateKind.MUNICIPAL_PROPERTY, prop), keep),
        EmissionResult.completed(EmissionItem(seller_b, CertificateKind.MUNICIPAL_PROPERTY, prop), remove),
    ]

    engine.handle("emission.chooseOwners", {"operationId": "first", "selections": [{"matricula": "10", "document": seller_a.document}], "confirmRemoval": True})
    assert keep.exists() and not remove.exists()

    retry_output = root / "Pessoa B" / "6-retry.pdf"
    retry_output.write_bytes(b"pdf-b-retry")
    engine._operation = {"operationId": "retry", "ownerSelectionKey": "same-request", "kind": "emission", "state": "completed", "results": [], "orderFolder": str(root.parent)}
    engine._results.append(EmissionResult.completed(EmissionItem(seller_b, CertificateKind.MUNICIPAL_PROPERTY, prop), retry_output))
    review = engine._owner_review()
    assert review[0]["selectedDocument"] == seller_a.document
    assert [choice["holder"]["document"] for choice in review[0]["choices"]] == [seller_a.document, seller_b.document]
    assert all(str(remove) not in choice["paths"] for review_item in review for choice in review_item["choices"])


def test_owner_review_preflights_selected_pdf_before_removing_anything(tmp_path, monkeypatch):
    engine = Engine(Services(tmp_path))
    seller_a = Seller("Pessoa A", "52998224725", "Mãe", date(1980, 1, 2))
    seller_b = Seller("Pessoa B", "11144477735", "Mãe", date(1980, 1, 2))
    prop = EmissionProperty("10", PropertyType.URBAN, certificate_holder=seller_a)
    request, _ = build_request(payload(tmp_path), AppSettings(tmp_path))
    root = tmp_path / "Pedido 1234" / "Certidões"
    missing = root / "Pessoa A" / "6.pdf"
    alternate = root / "Pessoa B" / "6.pdf"
    missing.parent.mkdir(parents=True)
    alternate.parent.mkdir(parents=True)
    alternate.write_bytes(b"pdf-b")
    engine._request = request
    engine._operation = {"operationId": "op", "kind": "emission", "state": "completed", "results": [], "orderFolder": str(root.parent)}
    engine._results = [
        EmissionResult.completed(EmissionItem(seller_a, CertificateKind.MUNICIPAL_PROPERTY, prop), missing),
        EmissionResult.completed(EmissionItem(seller_b, CertificateKind.MUNICIPAL_PROPERTY, prop), alternate),
    ]
    missing.write_bytes(b"pdf-a")
    original = engine._existing_owner_pdfs
    selected_lookups = 0
    def selected_disappears(result, allowed_root):
        nonlocal selected_lookups
        if result.item.seller.document == seller_a.document:
            selected_lookups += 1
            if selected_lookups > 1:
                return ()
        return original(result, allowed_root)
    monkeypatch.setattr(engine, "_existing_owner_pdfs", selected_disappears)

    with pytest.raises(ValueError, match="Nenhum arquivo foi removido"):
        engine.handle("emission.chooseOwners", {"operationId": "op", "selections": [{"matricula": "10", "document": seller_a.document}], "confirmRemoval": True})
    assert alternate.exists()


def test_protocol_bad_version_and_unknown_command_are_correlated(tmp_path):
    output = io.StringIO()
    server = ProtocolServer(Engine(Services(tmp_path)), output)
    server.dispatch({"protocolVersion": 2, "requestId": "bad", "command": "snapshot", "payload": {}})
    server.dispatch({"protocolVersion": 1, "requestId": "unknown", "command": "exec", "payload": {}})
    messages = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [message["requestId"] for message in messages] == ["bad", "unknown"]
    assert all(not message["ok"] for message in messages)
    server.close()


def test_slow_lookups_cannot_block_controls_or_overwrite_newer_input(tmp_path, monkeypatch):
    engine = Engine(Services(tmp_path))
    release = threading.Event()
    original = engine.handle
    def handle(command, data):
        if command == "order.lookup":
            if data["orderNumber"] == "1": release.wait(2)
            return {"orderNumber": data["orderNumber"]}
        return original(command, data)
    monkeypatch.setattr(engine, "handle", handle)
    output = io.StringIO()
    server = ProtocolServer(engine, output)
    server.dispatch({"protocolVersion": 1, "requestId": "old", "command": "order.lookup", "payload": {"orderNumber": "1"}})
    server.dispatch({"protocolVersion": 1, "requestId": "new", "command": "order.lookup", "payload": {"orderNumber": "2"}})
    server.dispatch({"protocolVersion": 1, "requestId": "snap", "command": "snapshot", "payload": {}})
    assert '"snap"' in output.getvalue()
    release.set()
    server.close()
    messages = {message["requestId"]: message for message in map(json.loads, output.getvalue().splitlines())}
    assert messages["old"]["data"]["orderNumber"] == "1"
    assert messages["new"]["data"]["orderNumber"] == "2"


def test_import_graph_is_qt_free():
    script = "import sys; import certidoes_app.hub_engine; assert not any(k.startswith(('PySide', 'PyQt', 'certidoes_app.ui')) for k in sys.modules)"
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    assert result.returncode == 0, result.stderr


def test_analysis_tolerates_incomplete_api_holder_but_validation_blocks(tmp_path):
    data = payload(tmp_path)
    data["sellers"][0]["motherName"] = ""
    result = analyze_input(data)
    assert result["warnings"]
    with pytest.raises(ValueError): build_request(data, AppSettings(tmp_path))


def test_item_contract_includes_original_holder_specific_portal_url(tmp_path):
    from certidoes_app.hub_rules import item_json
    from certidoes_app.domain import eligible_items
    request, _ = build_request(payload(tmp_path), AppSettings(tmp_path))
    assert item_json(eligible_items(request)[0])["portalUrl"].endswith("/cpf")


def test_crashed_ged_journal_is_restored_uncertain_and_blocks_new_jobs(tmp_path):
    path = tmp_path / "journal.json"
    path.write_text(json.dumps({"operationId": "crashed", "kind": "ged", "state": "running", "orderNumber": "1234", "orderFolder": str(tmp_path)}), encoding="utf-8")
    engine = Engine(Services(tmp_path), journal_path=path)
    snapshot = engine.handle("snapshot", {})
    assert snapshot["operation"]["state"] == "uncertain"
    with pytest.raises(EngineError) as error:
        engine.handle("emission.start", payload(tmp_path))
    assert error.value.code == "RECONCILIATION_REQUIRED"


def test_ged_real_preparation_retains_original_pdf_and_warnings(tmp_path):
    from pypdf import PdfWriter
    folder = tmp_path / "Pedido 1.234"
    seller_folder = folder / "Certidões" / "PESSOA TESTE"
    seller_folder.mkdir(parents=True)
    path = seller_folder / "1- CERTIDAO DE DÉBITO FEDERAL.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with path.open("wb") as stream: writer.write(stream)
    engine = Engine(Services(tmp_path))
    preparation = engine.handle("ged.prepare", {"orderNumber": "1234", "orderFolder": str(folder)})
    assert path.exists()
    assert preparation["documents"][0]["pageCount"] == 1
    assert preparation["documents"][0]["pdfCount"] == 1
    assert preparation["documents"][0]["missingNumbers"] == ["2", "3", "4", "5", "6", "7", "8"]
    assert preparation["documents"][0]["duplicateNumbers"] == []
    assert preparation["documents"][0]["errorPdfCount"] == 0
    assert Path(preparation["documents"][0]["pdfPath"]).is_file()


def test_lease_cannot_be_acquired_by_second_process_until_released(tmp_path):
    from certidoes_app.hub_engine import ProcessLease
    path = tmp_path / "lease"
    lease = ProcessLease(path)
    lease.acquire()
    script = "from certidoes_app.hub_engine import ProcessLease; import sys; lease=ProcessLease(sys.argv[1]); lease.acquire(); lease.close()"
    environment = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    held = subprocess.run([sys.executable, "-c", script, str(path)], env=environment, capture_output=True)
    assert held.returncode != 0
    lease.close()
    free = subprocess.run([sys.executable, "-c", script, str(path)], env=environment, capture_output=True)
    assert free.returncode == 0, free.stderr


def test_protocol_oversize_line_closes_framing_without_executing_suffix(tmp_path):
    from certidoes_app.hub_engine import MAX_LINE_BYTES
    output = io.StringIO()
    server = ProtocolServer(Engine(Services(tmp_path)), output)
    raw = b"x" * (MAX_LINE_BYTES + 1) + b'\n{"protocolVersion":1,"requestId":"never","command":"snapshot","payload":{}}\n'
    server.serve(io.BytesIO(raw))
    server.close()
    packets = list(map(json.loads, output.getvalue().splitlines()))
    assert len(packets) == 1
    assert packets[0]["error"]["code"] == "INVALID_REQUEST"


def test_main_recognizes_another_emissor_without_connecting_to_or_stopping_it(tmp_path):
    from certidoes_app.extension.bridge import LocalExtensionBridge

    owner = LocalExtensionBridge(port=0)
    owner.start()
    environment = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
        "USERPROFILE": str(tmp_path),
        "SYNC_HUB_ENGINE_TEST_MODE": "1",
        "SYNC_HUB_ENGINE_TEST_BRIDGE_PORT": str(owner.port),
        "SYNC_HUB_ENGINE_LEASE_PATH": str(tmp_path / "lease"),
        "SYNC_HUB_ENGINE_JOURNAL_PATH": str(tmp_path / "journal"),
    }
    try:
        result = subprocess.run(
            [sys.executable, "-m", "certidoes_app.hub_engine", "--hub-engine"],
            input="", text=True, encoding="utf-8", env=environment,
            capture_output=True, timeout=20,
        )
        packets = list(map(json.loads, result.stdout.splitlines()))
        assert result.returncode == 3
        assert len(packets) == 1
        assert packets[0]["error"]["code"] == "EXTENSION_IN_USE"
        assert "Outra sessão do Emissor" in packets[0]["error"]["message"]
        assert not owner.is_connected()
        assert owner._server is not None
    finally:
        owner.close()


def test_main_port_conflict_emits_fatal_without_ready_or_killing_owner(tmp_path):
    import socket
    owner = socket.socket()
    try:
        owner.bind(("127.0.0.1", 43871))
        owner.listen()
    except OSError:
        owner.close()
        pytest.skip("Another existing process owns the extension port; no process is changed")
    environment = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"), "USERPROFILE": str(tmp_path), "SYNC_HUB_ENGINE_LEASE_PATH": str(tmp_path / "lease"), "SYNC_HUB_ENGINE_JOURNAL_PATH": str(tmp_path / "journal")}
    try:
        result = subprocess.run([sys.executable, "-m", "certidoes_app.hub_engine", "--hub-engine"], input="", text=True, encoding="utf-8", env=environment, capture_output=True, timeout=20)
        packets = list(map(json.loads, result.stdout.splitlines()))
        assert result.returncode == 3
        assert packets[0]["error"]["code"] == "BRIDGE_CONFLICT"
        assert not any(packet["type"] == "ready" for packet in packets)
        assert owner.getsockname()[1] == 43871
    finally: owner.close()


def test_shutdown_cancels_before_saturated_lookup_queue_is_drained(tmp_path, monkeypatch):
    services = Services(tmp_path)
    engine = Engine(services)
    engine.handle("emission.start", payload(tmp_path))
    assert services.started.wait(1)
    release = threading.Event()
    entered = threading.Barrier(7)
    original = engine.handle
    def handle(command, data):
        if command == "order.lookup":
            entered.wait(2)
            release.wait(2)
            return {}
        return original(command, data)
    monkeypatch.setattr(engine, "handle", handle)
    server = ProtocolServer(engine, io.StringIO())
    for index in range(6):
        server.dispatch({"protocolVersion": 1, "requestId": str(index), "command": "order.lookup", "payload": {}})
    entered.wait(2)
    closer = threading.Thread(target=lambda: server.dispatch({"protocolVersion": 1, "requestId": "shutdown", "command": "shutdown", "payload": {}}))
    closer.start()
    try:
        assert services.cancelled.wait(.5)
    finally:
        release.set()
        closer.join(3)
        server.close()


def test_emission_start_initializes_all_expected_waiting_items(tmp_path):
    services = Services(tmp_path)
    engine = Engine(services)
    data = payload(tmp_path)
    data["certificates"] = ["FEDERAL", "LABOR"]
    engine.handle("emission.start", data)
    try:
        snapshot = engine.handle("snapshot", {})
        assert len(snapshot["operation"]["results"]) == 2
        assert all(item["status"] == "Aguardando" for item in snapshot["operation"]["results"])
    finally:
        engine.handle("shutdown", {})


def test_runtime_check_requires_no_bridge_user_settings_or_api(tmp_path):
    environment = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"), "USERPROFILE": str(tmp_path)}
    result = subprocess.run([sys.executable, "-m", "certidoes_app.hub_engine", "--check-runtime"], env=environment, capture_output=True, encoding="utf-8", timeout=20)
    assert result.returncode == 0, result.stderr
    packet = json.loads(result.stdout)
    assert packet == {"protocolVersion": 1, "type": "runtime", "version": "0.2.179", "qtLoaded": False}
    assert not list(tmp_path.iterdir())


def test_startup_bridge_failure_is_reported_deterministically(tmp_path):
    script = """
from types import SimpleNamespace
from certidoes_app import hub_engine
def fail(): raise OSError('busy')
hub_engine.build_services = lambda settings: SimpleNamespace(settings=settings, start=fail, close=lambda:None, reset_session=lambda:None)
raise SystemExit(hub_engine.main(['--hub-engine']))
"""
    environment = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"), "USERPROFILE": str(tmp_path)}
    result = subprocess.run([sys.executable, "-c", script], env=environment, capture_output=True, encoding="utf-8", timeout=20)
    assert result.returncode == 3, result.stderr
    packets = list(map(json.loads, result.stdout.splitlines()))
    assert packets == [{"protocolVersion": 1, "type": "error", "error": {"code": "BRIDGE_CONFLICT", "message": "A porta da extensão do Emissor está em uso. Feche a outra instância do Emissor TN e tente novamente."}}]


def test_explicit_offline_fixture_runs_real_transport_without_live_api(tmp_path):
    environment = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"), "USERPROFILE": str(tmp_path), "SYNC_HUB_ENGINE_TEST_MODE": "1", "SYNC_HUB_ENGINE_TEST_BRIDGE_PORT": "0", "SYNC_HUB_ENGINE_LEASE_PATH": str(tmp_path / "lease")}
    requests = [
        {"protocolVersion": 1, "requestId": "snapshot", "command": "snapshot", "payload": {}},
        {"protocolVersion": 1, "requestId": "blocked", "command": "order.lookup", "payload": {"orderNumber": "1234"}},
        {"protocolVersion": 1, "requestId": "shutdown", "command": "shutdown", "payload": {}},
    ]
    result = subprocess.run([sys.executable, "-m", "certidoes_app.hub_engine", "--hub-engine"], input="".join(json.dumps(request) + "\n" for request in requests), env=environment, capture_output=True, encoding="utf-8", timeout=20)
    assert result.returncode == 0, result.stderr
    packets = list(map(json.loads, result.stdout.splitlines()))
    assert packets[0] == {"protocolVersion": 1, "type": "ready", "version": "0.2.179"}
    replies = {packet["requestId"]: packet for packet in packets if packet["type"] == "response"}
    assert not replies["snapshot"]["data"]["extensionConnected"]
    assert replies["blocked"]["error"]["code"] == "TEST_MODE"
    assert replies["shutdown"]["data"] == {"closing": True}
    from certidoes_app.hub_engine import ProcessLease
    lease = ProcessLease(tmp_path / "lease")
    lease.acquire()
    lease.close()


def test_new_tri7_configuration_invalidates_the_previous_ged_preparation(tmp_path, monkeypatch):
    from certidoes_app import hub_engine
    from certidoes_app.property_api import PropertyApiCredentials

    saved = PropertyApiCredentials("old-user", "old-password")

    def persist(credentials):
        nonlocal saved
        saved = credentials

    monkeypatch.setattr(hub_engine, "save_property_api_credentials", persist)
    monkeypatch.setattr(hub_engine, "load_property_api_credentials", lambda: saved)
    engine = Engine(Services(tmp_path))
    engine._preparation = {"preparationId": "previous"}

    status = engine.handle("credentials.status", {})
    assert status == {"configured": True, "baseUrl": saved.base_url, "username": "old-user"}
    result = engine.handle("credentials.save", {
        "baseUrl": "https://other.example.test", "username": "new-user", "password": "new-password",
    })

    assert result["baseUrl"] == "https://other.example.test"
    assert saved.base_url == result["baseUrl"]
    assert engine.handle("snapshot", {})["gedPreparation"] is None
    with pytest.raises(EngineError) as error:
        engine.handle("ged.start", {"preparationId": "previous"})
    assert error.value.code == "NOT_FOUND"


def test_import_uses_the_file_password_without_requiring_a_settings_unlock(tmp_path, monkeypatch):
    from certidoes_app import hub_engine, tri7_credentials_bundle
    from certidoes_app.property_api import PropertyApiCredentials

    credentials = PropertyApiCredentials("from-file", "api-password", "https://other.example.test")
    path = tmp_path / "example.tri7cred"
    path.write_bytes(tri7_credentials_bundle._encode_bundle(credentials, "file-password"))
    saved = []
    monkeypatch.setattr(hub_engine, "save_property_api_credentials", saved.append)
    engine = Engine(Services(tmp_path))

    with pytest.raises(EngineError, match="senha do arquivo"):
        engine.handle("credentials.import", {"path": str(path), "bundlePassword": "wrong"})
    assert not saved
    result = engine.handle("credentials.import", {"path": str(path), "bundlePassword": "file-password"})
    assert result == {"configured": True, "baseUrl": credentials.base_url, "username": "from-file"}
    assert saved == [credentials]


def test_invalid_shutdown_does_not_close_stream_or_cancel_live_operation(tmp_path):
    services = Services(tmp_path)
    engine = Engine(services)
    engine.handle("emission.start", payload(tmp_path))
    assert services.started.wait(1)
    output = io.StringIO()
    server = ProtocolServer(engine, output)
    requests = [
        {"protocolVersion": 2, "requestId": "invalid", "command": "shutdown", "payload": {}},
        {"protocolVersion": 1, "requestId": "still-running", "command": "snapshot", "payload": {}},
    ]
    try:
        server.serve(io.BytesIO("".join(json.dumps(request) + "\n" for request in requests).encode()))
        replies = {packet["requestId"]: packet for packet in map(json.loads, output.getvalue().splitlines()) if packet["type"] == "response"}
        assert replies["still-running"]["data"]["operation"]["state"] == "running"
        assert not services.cancelled.is_set()
    finally:
        engine.handle("shutdown", {})
        server.close()


def test_ged_prepare_from_order_finds_merged_files_without_numbered_sources(tmp_path):
    from pypdf import PdfWriter

    folder = tmp_path / "Pedido 1.234"
    pdfs = {
        seller: folder / "Certidões" / seller / "GED" / file_name
        for seller, file_name in (
            ("LUIZA TESTE", "Certidões mescladas.pdf"),
            ("MÁRIO TESTE", "Documentação pronta.PDF"),
        )
    }
    for path in pdfs.values():
        path.parent.mkdir(parents=True)
        writer = PdfWriter()
        writer.add_blank_page(width=612, height=792)
        writer.write(path)

    engine = Engine(Services(tmp_path))
    preparation = engine.handle("ged.prepare", {"orderNumber": "1234", "orderFolder": str(folder)})

    assert preparation["orderNumber"] == "1234"
    assert {
        document["sellerName"]: Path(document["pdfPath"]) for document in preparation["documents"]
    } == pdfs
    assert all(document["pdfCount"] == 1 and document["pageCount"] == 1 for document in preparation["documents"])
    assert all(document["missingNumbers"] == [] for document in preparation["documents"])
