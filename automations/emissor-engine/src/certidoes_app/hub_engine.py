"""Headless, session-scoped application host. stdout is JSON-lines only."""
from __future__ import annotations

import asyncio
import copy
import io
import json
import os
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from certidoes_app.bootstrap import build_services
from certidoes_app.domain import CertificateKind, EmissionStatus, PropertyScope, PropertyType, certificate_label, certificate_number, certificate_order, eligible_items, holder_key
from certidoes_app.extension.bridge import ExtensionInUseError
from certidoes_app.ged_api import Tri7GedApiClient
from certidoes_app.ged_preparation import prepare_ged_documents
from certidoes_app.ged_workflow import GedWorkflow
from certidoes_app.hub_rules import absolute_path, analyze_input, array, boolean, build_request, holder_json, item_json, numeric, object_value, order_folder, result_json, serialize, text
from certidoes_app.localities import load_state_localities
from certidoes_app.order_api import lookup_act_order_data
from certidoes_app.property_api import API_BASE_URL, PropertyApiCredentials, check_property_api_connection, load_property_api_credentials, lookup_properties_by_matricula, lookup_property_by_matricula, save_property_api_credentials
from certidoes_app.settings import AppSettings, load_settings, save_settings
from certidoes_app.tri7_credentials_bundle import import_credentials_bundle
from certidoes_app.version import APP_VERSION

PROTOCOL_VERSION = 1
MAX_LINE_BYTES = 2 * 1024 * 1024
MAX_PENDING = 32
RUNNING = {"running", "cancelling"}


class EngineError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class Engine:
    def __init__(self, services=None, emit=None, journal_path=None):
        self._test_mode = os.environ.get("SYNC_HUB_ENGINE_TEST_MODE") == "1"
        if services is None and self._test_mode:
            from certidoes_app.bootstrap import ApplicationServices
            from certidoes_app.extension.bridge import LocalExtensionBridge
            fixture_port = int(os.environ.get("SYNC_HUB_ENGINE_TEST_BRIDGE_PORT", "0"))
            if fixture_port != 0 and not 1024 <= fixture_port <= 65535:
                raise ValueError("Porta da fixture local inválida")
            services = ApplicationServices(load_settings(), LocalExtensionBridge(port=fixture_port))
        self.services = services or build_services(load_settings())
        self._default_settings = self.services.settings
        self.emit = emit or (lambda event, data: None)
        self._lock = threading.RLock()
        self._revision = 0
        self._operation: dict | None = None
        self._owner_selections: dict[str, dict[str, str]] = {}
        self._request = None
        self._results = []
        self._worker: threading.Thread | None = None
        self._cancel = threading.Event()
        self._preparing = False
        self._closing = False
        self._preparation: dict | None = None
        self._prepared_documents = ()
        path = journal_path or os.environ.get("SYNC_HUB_ENGINE_JOURNAL_PATH")
        self._journal_path = Path(path) if path else None
        if self._journal_path is not None and self._journal_path.exists():
            if self._journal_path.stat().st_size > 65536:
                raise EngineError("JOURNAL_INVALID", "O registro de recuperação do GED precisa ser conferido")
            pending = object_value(json.loads(self._journal_path.read_text(encoding="utf-8")))
            if pending.get("kind") != "ged": raise EngineError("JOURNAL_INVALID", "Registro de recuperação do GED inválido")
            self._operation = {"operationId": text(pending, "operationId", limit=128), "kind": "ged", "state": "uncertain", "orderNumber": numeric(pending, "orderNumber"), "orderFolder": str(absolute_path(pending, "orderFolder")), "apiBaseUrl": text(pending, "apiBaseUrl", API_BASE_URL, limit=512), "results": [], "error": {"code": "RECONCILIATION_REQUIRED", "message": "A sessão anterior foi interrompida durante uma inclusão. Confira e reconcilie o pedido antes de repetir."}}

    def _journal_write(self, operation):
        if self._journal_path is None: return
        self._journal_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._journal_path.with_suffix(".tmp")
        minimal = {key: operation[key] for key in ("operationId", "kind", "state", "orderNumber", "orderFolder", "apiBaseUrl")}
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(minimal, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(self._journal_path)

    def _journal_clear(self):
        if self._journal_path is not None: self._journal_path.unlink(missing_ok=True)

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._preparing or (self._operation is not None and self._operation["state"] in RUNNING)

    def wait_idle(self, timeout=None):
        worker = self._worker
        if worker and worker is not threading.current_thread(): worker.join(timeout)

    def _advance_revision_locked(self):
        self._revision += 1
        if self._operation is not None:
            self._operation["revision"] = self._revision
        return self._revision

    def _snapshot_state(self):
        with self._lock:
            revision = self._advance_revision_locked()
            return revision, self._default_settings.base_dir, copy.deepcopy(self._operation), copy.deepcopy(self._preparation)

    def _event(self, event):
        with self._lock:
            self._advance_revision_locked()
            operation = copy.deepcopy(self._operation)
        self.emit(event, operation)

    def _require_idle(self, *, allow_ged_result=False):
        if self._closing: raise EngineError("BUSY", "O motor está encerrando")
        if self.busy: raise EngineError("BUSY", "Há uma operação em andamento; aguarde ou solicite cancelamento")
        if self._operation and self._operation["state"] == "uncertain":
            raise EngineError("RECONCILIATION_REQUIRED", "Confira o pedido no GED e execute a reconciliação antes de uma nova operação")
        if self._operation and self._operation["kind"] == "ged" and self._operation["state"] in {"completed", "cancelled"} and not allow_ged_result:
            raise EngineError("BUSY", "Confira e finalize o resultado da inclusão no GED antes de iniciar outra operação")

    def _matching_operation(self, payload, kind=None):
        operation_id = text(payload, "operationId", limit=128)
        if not self._operation or self._operation["operationId"] != operation_id or (kind and self._operation["kind"] != kind):
            raise EngineError("NOT_FOUND", "A operação solicitada não pertence a esta sessão")
        return self._operation

    def _credentials(self):
        credentials = load_property_api_credentials()
        if credentials is None:
            raise EngineError("NOT_CONNECTED", "Configure as credenciais da API Tri7")
        return credentials

    def _ged_api(self):
        credentials = self._credentials()
        api = Tri7GedApiClient(credentials)
        api.set_cancel_check(self._cancel.is_set)
        return api

    def _start(self, kind: str, operation, *, order_number: str, folder: str, initial_results=None, owner_selection_key=None, api_base_url=None):
        # Caller holds lock through reservation and thread start.
        self._require_idle()
        self._cancel.clear()
        operation_id = uuid.uuid4().hex
        pending = {"operationId": operation_id, "kind": kind, "state": "running", "orderNumber": order_number, "orderFolder": folder, "results": list(initial_results or [])}
        if kind == "emission":
            pending["ownerSelectionKey"] = owner_selection_key or uuid.uuid4().hex
            self._owner_selections.setdefault(pending["ownerSelectionKey"], {})
        if kind == "ged":
            pending["apiBaseUrl"] = api_base_url
            self._journal_write(pending)
        self._operation = pending

        def run():
            try:
                result = operation(operation_id)
                with self._lock:
                    if kind == "emission":
                        # Retry replaces each item's latest state, preserving successful items.
                        by_id = {item["id"]: item for item in self._operation["results"]}
                        by_id.update((result_json(item)["id"], result_json(item)) for item in result)
                        self._operation["results"] = list(by_id.values())
                    else:
                        self._operation["result"] = serialize(result)
                    self._operation["state"] = "cancelled" if self._cancel.is_set() or getattr(result, "cancelled", False) else "completed"
                    if kind == "emission": self._operation["ownerReview"] = self._owner_review()
                self._event("operation.completed")
            except Exception as error:
                # No automatic replay: any GED worker failure may follow a submitted write.
                with self._lock:
                    self._operation["state"] = "uncertain" if kind == "ged" else "failed"
                    self._operation["error"] = {"code": "RECONCILIATION_REQUIRED" if kind == "ged" else "OPERATION_FAILED", "message": str(error) if isinstance(error, ValueError) else ("A inclusão no GED foi interrompida. Confira o pedido e reconcilie antes de repetir." if kind == "ged" else "A emissão foi interrompida; os arquivos já produzidos foram mantidos.")}
                self._event("operation.failed")

        self._worker = threading.Thread(target=run, name=f"emissor-{kind}-{operation_id[:8]}", daemon=False)
        self._event("operation.started")
        self._worker.start()
        return {"operationId": operation_id}

    def _emission_update(self, operation_id, result):
        serialized = result_json(result)
        with self._lock:
            by_id = {item["id"]: item for item in self._operation["results"]}
            by_id[serialized["id"]] = serialized
            self._operation["results"] = list(by_id.values())
            revision = self._advance_revision_locked()
        self.emit("emission.progress", {"operationId": operation_id, "result": serialized, "revision": revision})

    def _run_emission(self, operation_id, *, retry=False):
        update = lambda result: self._emission_update(operation_id, result)
        if retry:
            result = asyncio.run(self.services.retry(self._request, tuple(self._results), update))
            by_id = {result_json(item)["id"]: item for item in self._results}
            by_id.update((result_json(item)["id"], item) for item in result)
            self._results = list(by_id.values())
        else:
            self._results = list(asyncio.run(self.services.run(self._request, update)))
        return tuple(self._results)

    @staticmethod
    def _existing_owner_pdfs(result, root):
        paths = result.pdf_copies or ((result.pdf_path,) if result.pdf_path is not None else ())
        existing = []
        for path in paths:
            if path is None:
                continue
            try:
                resolved = path.resolve()
                if resolved.suffix.casefold() == ".pdf" and resolved.parent.parent == root and resolved.is_file():
                    existing.append(resolved)
            except OSError:
                continue
        return tuple(dict.fromkeys(existing))

    def _owner_groups(self):
        groups = {}
        if self._operation is None:
            return groups
        for result in self._results:
            item = result.item
            prop = item.property
            if result.status is not EmissionStatus.COMPLETED or result.pdf_path is None or prop is None: continue
            if not ((item.kind is CertificateKind.MUNICIPAL_PROPERTY and prop.property_type is PropertyType.URBAN) or (item.kind is CertificateKind.RURAL_CCIR and prop.property_type is PropertyType.RURAL)): continue
            groups.setdefault(prop.matricula, {})[holder_key(item.seller)] = result
        return {key: values for key, values in groups.items() if len(values) > 1}

    def _owner_review(self):
        if self._request is None: return []
        selection_key = self._operation.get("ownerSelectionKey", "") if self._operation else ""
        saved = self._owner_selections.get(selection_key, {})
        choices = []
        for matricula, values in self._owner_groups().items():
            root = (Path(self._operation["orderFolder"]) / "Certidões").resolve()
            available = [(result, self._existing_owner_pdfs(result, root)) for result in values.values()]
            available = [(result, paths) for result, paths in available if paths]
            if len(available) < 2:
                continue
            first = available[0][0].item
            label = certificate_label(first.kind, self._request.property_scope, property_suffix=first.property_suffix)
            choices.append({"matricula": matricula, "label": label, "selectedDocument": saved.get(matricula), "choices": [{"holder": holder_json(result.item.seller), "paths": [str(path) for path in paths]} for result, paths in available]})
        return choices

    def handle(self, command: str, payload: dict) -> Any:
        object_value(payload)
        if self._test_mode and command not in {"snapshot", "catalog", "localities", "credentials.status", "shutdown"}:
            raise EngineError("TEST_MODE", "A fixture de transporte não permite consultas externas, emissão ou alteração de documentos")
        if command == "snapshot":
            try: configured = load_property_api_credentials() is not None
            except ValueError: configured = False
            revision, base_dir, operation, preparation = self._snapshot_state()
            return {"version": APP_VERSION, "protocolVersion": 1, "revision": revision, "baseDir": str(base_dir), "extensionConnected": self.services.extension_connected(), "credentialsConfigured": configured, "operation": operation, "gedPreparation": preparation}
        if command == "settings.setOutputFolder":
            folder = absolute_path(payload, "baseDir")
            if not folder.is_dir():
                raise ValueError("Selecione uma pasta existente para salvar as certidões.")
            with self._lock:
                self._require_idle()
                settings = AppSettings(folder, headless=self._default_settings.headless)
                save_settings(settings)
                self._default_settings = settings
            return {"baseDir": str(settings.base_dir)}
        if command in {"catalog", "localities"}:
            states = load_state_localities()
            if command == "localities":
                uf = text(payload, "uf", limit=64)
                state = states.get(uf.upper()) or next((state for state in states.values() if state.name.casefold() == uf.casefold()), None)
                if state is None: raise ValueError("UF inválida")
                return {"municipalities": list(state.municipalities)}
            scope = PropertyScope(text(payload, "scope", "urban"))
            return {"certificates": [{"kind": kind.value, "label": certificate_label(kind, scope), "number": certificate_number(kind, scope)} for kind in certificate_order(scope)], "states": [{"abbreviation": uf, "name": state.name} for uf, state in states.items()], "defaultBaseDir": str(self._default_settings.base_dir)}
        if command == "connection.check":
            try:
                check_property_api_connection(self._credentials())
                connected, message = True, "Autenticação validada com a API Tri7."
            except (ValueError, EngineError) as error:
                connected, message = False, str(error)
            return {"extensionConnected": self.services.extension_connected(), "tri7Connected": connected, "message": message}
        if command == "extension.setup":
            from certidoes_app.chrome_setup import open_extension_setup, prepare_extension_directory
            try:
                folder = prepare_extension_directory()
            except OSError:
                raise EngineError("EXTENSION_SETUP_FAILED", "Não foi possível preparar a pasta da extensão. Confira as permissões e tente novamente.") from None
            try:
                open_extension_setup(folder=folder)
                chrome_opened = True
            except OSError:
                chrome_opened = False
            return {"extensionDir": str(folder), "chromeOpened": chrome_opened}
        if command.startswith("credentials."):
            return self._credentials_command(command, payload)
        if command == "order.lookup":
            number = numeric(payload, "orderNumber")
            result = lookup_act_order_data(self._credentials(), number)
            if not result.outorgantes: raise ValueError("O pedido foi localizado, mas a API não retornou outorgantes com CPF/CNPJ válido")
            parties, warnings = [], []
            seen = set()
            for party in result.outorgantes:
                if party.document in seen: continue
                seen.add(party.document)
                data = {"holderType": party.holder_type.value, "name": party.name, "document": party.document, "motherName": party.mother_name, "birthDate": party.birth_date.isoformat() if party.birth_date else ""}
                from certidoes_app.hub_rules import parse_holder
                try: parse_holder(data); data["complete"] = True
                except ValueError as error:
                    data["complete"] = False
                    warnings.append(f"{party.name}: {error}. Corrija o cadastro na Tri7 e reconsulte o pedido.")
                parties.append(data)
            return {"orderNumber": number, "outorgantes": parties, "matriculas": list(result.matriculas), "properties": serialize(result.properties), "warnings": warnings}
        if command == "property.lookup":
            return serialize(lookup_property_by_matricula(self._credentials(), numeric(payload, "matricula")))
        if command == "properties.lookup":
            matriculas = [numeric({"matricula": value}, "matricula") for value in array(payload, "matriculas", limit=200)]
            return {"outcomes": serialize(lookup_properties_by_matricula(self._credentials(), matriculas))}
        if command == "emission.analyze": return analyze_input(payload)
        if command == "emission.validate":
            request, settings = build_request(payload, self._default_settings)
            folder = order_folder(request, settings)
            return {"valid": True, "scope": request.property_scope.value, "items": [item_json(item) for item in eligible_items(request)], "orderFolder": str(folder), "certificateFolder": str(folder / "Certidões")}
        if command == "emission.start":
            with self._lock:
                self._require_idle()
                request, settings = build_request(payload, self._default_settings)
                if not self.services.extension_connected(): raise EngineError("NOT_CONNECTED", "Conecte a extensão do Emissor no Chrome antes de emitir")
                self.services.settings = settings
                self._request, self._results = request, []
                self.services.begin_session()
                waiting = [{**item_json(item), "status": EmissionStatus.WAITING.value, "message": "", "pdfPath": None, "pdfCopies": []} for item in eligible_items(request)]
                return self._start("emission", self._run_emission, order_number=request.order_number, folder=str(order_folder(request, settings)), initial_results=waiting)
        if command in {"emission.retry", "emission.repeat", "emission.skip", "emission.capture"}:
            with self._lock:
                operation = self._matching_operation(payload, "emission")
                if command == "emission.retry" or (command == "emission.repeat" and operation["state"] not in RUNNING):
                    self._require_idle()
                    if not any(item.status is EmissionStatus.ERROR for item in self._results): raise ValueError("Não há certidões com erro para repetir")
                    self.services.begin_session()
                    return self._start("emission", lambda operation_id: self._run_emission(operation_id, retry=True), order_number=operation["orderNumber"], folder=operation["orderFolder"], initial_results=operation["results"], owner_selection_key=operation.get("ownerSelectionKey"))
                if operation["state"] not in RUNNING: raise EngineError("BUSY", "Não há item em emissão")
                method = {"emission.repeat": self.services.repeat_current, "emission.skip": self.services.skip_current, "emission.capture": self.services.capture_current_error}[command]
                return {"accepted": method()}
        if command == "operation.cancel":
            with self._lock:
                operation = self._matching_operation(payload)
                if operation["state"] not in RUNNING: return {"accepted": True, "state": operation["state"]}
                self._cancel.set()
                self.services.reset_session()
                operation["state"] = "cancelling"
            self._event("operation.updated")
            return {"accepted": True, "state": "cancelling"}
        if command == "emission.ownerReview":
            with self._lock:
                self._matching_operation(payload, "emission")
                if self.busy: raise EngineError("BUSY", "Aguarde o término da emissão")
                return {"choices": self._owner_review()}
        if command == "emission.chooseOwners": return self._choose_owners(payload)
        if command == "operation.finish":
            with self._lock:
                self._matching_operation(payload)
                self._require_idle(allow_ged_result=True)
                if self._operation["kind"] == "ged": self._journal_clear()
                if self._operation.get("ownerSelectionKey"):
                    self._owner_selections.pop(self._operation["ownerSelectionKey"], None)
                self._operation = None
                self._request, self._results = None, []
                self.services.reset_session()
            return {"finished": True}
        if command == "ged.prepare": return self._prepare_ged(payload)
        if command == "ged.start":
            with self._lock:
                self._require_idle()
                if self._preparation is None or text(payload, "preparationId", limit=128) != self._preparation["preparationId"]:
                    raise EngineError("NOT_FOUND", "Prepare os PDFs nesta sessão antes de incluir no GED")
                preparation = copy.deepcopy(self._preparation)
                documents = tuple(self._prepared_documents)
                api = self._ged_api()
                def run(operation_id):
                    def progress(update):
                        data = {"operationId": operation_id, **serialize(update)}
                        with self._lock:
                            self._operation["progress"] = data
                            data["revision"] = self._advance_revision_locked()
                        self.emit("ged.progress", data)
                    return GedWorkflow(api).run(preparation["orderNumber"], documents, on_progress=progress, should_cancel=self._cancel.is_set)
                return self._start("ged", run, order_number=preparation["orderNumber"], folder=preparation["orderFolder"], api_base_url=api.base_url)
        if command == "ged.reconcile":
            with self._lock:
                operation = self._matching_operation(payload, "ged")
                if self.busy: raise EngineError("BUSY", "Aguarde o término da inclusão no GED")
                operation_id, order_number = operation["operationId"], operation["orderNumber"]
                self._preparing = True
            try:
                self._cancel.clear()
                api = self._ged_api()
                if api.base_url != operation["apiBaseUrl"]:
                    raise EngineError("RECONCILIATION_REQUIRED", "Abra a conexão Tri7 usada para iniciar esta inclusão antes de reconciliar o pedido.")
                api.connect()
                documents = api.documents_for_order(order_number)
                with self._lock:
                    self._operation["reconciliation"] = serialize(documents)
                    self._operation["state"] = "completed"
                    self._operation.pop("error", None)
                self._event("operation.updated")
                return {"documents": serialize(documents), "reconciled": True}
            finally:
                with self._lock: self._preparing = False
        if command == "shutdown":
            with self._lock:
                self._closing = True
                self._cancel.set()
                self.services.reset_session()
            self.wait_idle()
            self.services.close()
            return {"closing": True}
        raise EngineError("INVALID_REQUEST", "Comando de motor desconhecido")

    def _credentials_status(self):
        try:
            credentials = load_property_api_credentials()
        except ValueError:
            credentials = None
        return {
            "configured": credentials is not None,
            "baseUrl": credentials.base_url if credentials else API_BASE_URL,
            "username": credentials.username if credentials else "",
        }

    def _credentials_command(self, command, payload):
        if command == "credentials.status":
            return self._credentials_status()
        with self._lock:
            self._require_idle()
            if self._operation is not None:
                raise EngineError("BUSY", "Finalize a operação atual antes de alterar o servidor Tri7.")
            if command == "credentials.save":
                password = payload.get("password")
                if not isinstance(password, str) or not password or len(password) > 4096:
                    raise ValueError("Senha da API inválida")
                username = text(payload, "username", limit=256)
                base_url = payload.get("baseUrl")
                if "baseUrl" not in payload:
                    base_url = self._credentials_status()["baseUrl"]
                try:
                    credentials = PropertyApiCredentials(username, password, base_url)
                except ValueError as error:
                    raise EngineError("INVALID_API_SERVER", str(error)) from None
            elif command == "credentials.import":
                path = absolute_path(payload, "path")
                if path.suffix.casefold() != ".tri7cred" or path.stat().st_size > MAX_LINE_BYTES:
                    raise ValueError("Arquivo de credenciais Tri7 inválido ou muito grande")
                bundle_password = payload.get("bundlePassword")
                if not isinstance(bundle_password, str) or not bundle_password or len(bundle_password) > 4096:
                    raise EngineError("INVALID_CREDENTIALS_FILE", "Informe a senha do arquivo de credenciais.")
                try:
                    credentials = import_credentials_bundle(path, bundle_password)
                except (ValueError, OSError):
                    raise EngineError("INVALID_CREDENTIALS_FILE", "Confira a senha do arquivo de credenciais e tente importar novamente.") from None
            else:
                raise EngineError("INVALID_REQUEST", "Comando de credenciais desconhecido")
            save_property_api_credentials(credentials)
            self._preparation = None
            self._prepared_documents = ()
            return {"configured": True, "baseUrl": credentials.base_url, "username": credentials.username}

    def _prepare_ged(self, payload):
        number = numeric(payload, "orderNumber")
        folder = absolute_path(payload, "orderFolder")
        from certidoes_app.order_folders import order_number_from_folder
        existing = order_number_from_folder(folder)
        if existing and "".join(character for character in existing if character.isdigit()) != number:
            raise ValueError("A pasta selecionada pertence a outro pedido")
        with self._lock:
            self._require_idle()
            self._preparing = True
        try:
            documents = prepare_ged_documents(folder)
            preparation = {"preparationId": uuid.uuid4().hex, "orderNumber": number, "orderFolder": str(folder), "documents": [self._prepared_json(index, item) for index, item in enumerate(documents)], "warnings": [warning for item in documents for warning in item.warnings]}
            with self._lock:
                self._prepared_documents, self._preparation = tuple(documents), preparation
            return copy.deepcopy(preparation)
        finally:
            with self._lock: self._preparing = False

    @staticmethod
    def _prepared_json(index, item):
        return {
            "id": str(index), "sellerName": item.seller_name,
            "description": item.description, "sellerFolder": str(item.seller_folder),
            "pdfPath": str(item.pdf_path), "pageCount": item.page_count,
            "pdfCount": len(item.plan.files) or 1, "missingNumbers": list(item.plan.missing_numbers),
            "duplicateNumbers": list(item.plan.duplicate_numbers),
            "duplicateCounts": {number: sum(pdf.number == number for pdf in item.plan.files) for number in item.plan.duplicate_numbers},
            "errorPdfCount": len(item.plan.error_files), "warnings": list(item.warnings),
        }

    def _choose_owners(self, payload):
        with self._lock:
            operation = self._matching_operation(payload, "emission")
            self._require_idle()
            if not boolean(payload, "confirmRemoval"):
                raise EngineError("VALIDATION_ERROR", "Confirme explicitamente a remoção das outras versões em PDF")
            groups = self._owner_groups()
            selections = {numeric(object_value(item), "matricula"): text(item, "document", limit=32) for item in array(payload, "selections", limit=200)}
            root = (Path(operation["orderFolder"]) / "Certidões").resolve()
            review_groups = {
                matricula: results
                for matricula, results in groups.items()
                if sum(bool(self._existing_owner_pdfs(result, root)) for result in results.values()) > 1
            }
            if set(selections) != set(review_groups):
                raise ValueError("A lista de PDFs mudou desde a revisão. Atualize a revisão antes de remover arquivos. Nenhum arquivo foi removido.")
            for matricula, results in review_groups.items():
                if selections.get(matricula) not in {item.item.seller.document for item in results.values()}:
                    raise ValueError("Selecione uma versão válida para cada matrícula")
            removals = []
            protected_paths = set()
            for matricula, results in review_groups.items():
                selected_results = [result for result in results.values() if result.item.seller.document == selections[matricula]]
                selected_files = [path for result in selected_results for path in self._existing_owner_pdfs(result, root)]
                if not selected_files:
                    raise ValueError(f"O PDF selecionado para a matrícula {matricula} não está mais disponível. Nenhum arquivo foi removido; atualize a revisão.")
                protected_paths.update(selected_files)
                for result in results.values():
                    if result.item.seller.document == selections[matricula]: continue
                    removals.extend(path for path in self._existing_owner_pdfs(result, root) if path not in protected_paths)
            removed, failures = 0, 0
            for path in dict.fromkeys(removals):
                if path in protected_paths:
                    continue
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    failures += 1
            for matricula, results in review_groups.items():
                for result in results.values():
                    if result.item.seller.document == selections[matricula]:
                        continue
                    source_paths = result.pdf_copies or ((result.pdf_path,) if result.pdf_path is not None else ())
                    for path in source_paths:
                        if path is None:
                            continue
                        try:
                            if path.resolve().parent.parent != root or path.resolve().suffix.casefold() != ".pdf":
                                failures += 1
                        except OSError:
                            failures += 1
            selection_key = operation.get("ownerSelectionKey", "")
            if selection_key:
                self._owner_selections.setdefault(selection_key, {}).update(selections)
            operation["ownerReview"] = []
            operation["ownerReviewResolved"] = True
            return {"removed": removed, "failures": failures}


class ProtocolServer:
    SLOW = {"connection.check", "extension.setup", "order.lookup", "property.lookup", "properties.lookup", "ged.prepare", "ged.reconcile", "credentials.import", "credentials.save"}

    def __init__(self, engine: Engine, output):
        self.engine, self.output = engine, output
        self._write_lock = threading.Lock()
        self._pending = threading.BoundedSemaphore(MAX_PENDING)
        self._executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="emissor-lookup")
        self._requests = set()
        self._request_lock = threading.Lock()
        self.engine.emit = lambda event, data: self.write({"protocolVersion": 1, "type": "event", "event": event, "data": data})

    def write(self, message):
        line = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
        with self._write_lock:
            self.output.write(line)
            self.output.flush()

    def _error(self, request_id, code, message):
        self.write({"protocolVersion": 1, "type": "response", "requestId": request_id, "ok": False, "error": {"code": code, "message": message}})

    def dispatch(self, request):
        request_id = request.get("requestId", "") if isinstance(request, dict) else ""
        try:
            object_value(request)
            if type(request.get("protocolVersion")) is not int or request.get("protocolVersion") != 1: raise EngineError("INVALID_REQUEST", "Versão de protocolo incompatível")
            if not isinstance(request_id, str) or not request_id or len(request_id) > 128: raise ValueError("requestId inválido")
            command = text(request, "command", limit=80)
            payload = object_value(request.get("payload"))
            with self._request_lock:
                if request_id in self._requests: raise ValueError("requestId já está em uso")
                self._requests.add(request_id)
            def run():
                try:
                    data = self.engine.handle(command, payload)
                    self.write({"protocolVersion": 1, "type": "response", "requestId": request_id, "ok": True, "data": data})
                except EngineError as error: self._error(request_id, error.code, str(error))
                except (ValueError, TypeError, KeyError) as error:
                    self._error(request_id, "VALIDATION_ERROR", str(error) if not command.startswith("credentials.") else "Confira os dados de acesso ou o arquivo de credenciais")
                except Exception:
                    self._error(request_id, "INTERNAL_ERROR", "A operação não pôde ser concluída. Confira a conexão, a pasta e as permissões de acesso.")
                finally:
                    with self._request_lock: self._requests.discard(request_id)
            if command in self.SLOW:
                if not self._pending.acquire(blocking=False):
                    with self._request_lock: self._requests.discard(request_id)
                    raise EngineError("BUSY", "Limite de consultas simultâneas atingido")
                def slow():
                    try: run()
                    finally: self._pending.release()
                self._executor.submit(slow)
            else: run()
        except EngineError as error: self._error(request_id, error.code, str(error))
        except (ValueError, TypeError): self._error(request_id if isinstance(request_id, str) else "", "INVALID_REQUEST", "Mensagem de protocolo inválida")

    def serve(self, input_stream):
        while True:
            raw = input_stream.readline(MAX_LINE_BYTES + 1)
            if not raw: break
            if len(raw) > MAX_LINE_BYTES:
                self._error("", "INVALID_REQUEST", "Mensagem excede o limite de 2 MiB")
                # Fail framing closed: never interpret a remainder as another command.
                break
            try:
                request = json.loads(raw, parse_constant=lambda value: (_ for _ in ()).throw(ValueError("non-finite")))
            except (ValueError, UnicodeError):
                self._error("", "INVALID_REQUEST", "JSON inválido")
                continue
            self.dispatch(request)
            if self.engine._closing: break

    def close(self): self._executor.shutdown(wait=True, cancel_futures=False)


class ProcessLease:
    """A held advisory byte lock prevents activation of an in-use package."""
    def __init__(self, path):
        self.path, self.file = path, None

    def acquire(self):
        if not self.path: return
        path = Path(self.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("a+b")
        if path.stat().st_size == 0: self.file.write(b"0"); self.file.flush()
        self.file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def close(self):
        if self.file: self.file.close(); self.file = None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["--check-runtime"]:
        if sys.stdout is None: return 2
        if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        json.dump({"protocolVersion": 1, "type": "runtime", "version": APP_VERSION, "qtLoaded": any(name.startswith(("PySide", "PyQt", "certidoes_app.ui")) for name in sys.modules)}, sys.stdout)
        sys.stdout.write("\n")
        sys.stdout.flush()
        return 0
    if argv != ["--hub-engine"]:
        sys.stderr.write("Use --hub-engine para iniciar pelo HUB.\n")
        return 2
    if sys.stdout is None or sys.stdin is None: return 2
    # Explicit UTF-8 avoids Windows codepage corruption of Portuguese payloads.
    if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    output = sys.stdout
    sys.stdout = sys.stderr
    engine = Engine()
    server = ProtocolServer(engine, output)
    lease = ProcessLease(os.environ.get("SYNC_HUB_ENGINE_LEASE_PATH"))
    monitor_stop = threading.Event()
    try:
        try: lease.acquire()
        except OSError:
            server.write({"protocolVersion": 1, "type": "error", "error": {"code": "PACKAGE_BUSY", "message": "O pacote está em uso ou sendo atualizado; tente novamente após a conclusão."}})
            return 3
        try: engine.services.start()
        except ExtensionInUseError as error:
            server.write({"protocolVersion": 1, "type": "error", "error": {"code": "EXTENSION_IN_USE", "message": str(error)}})
            return 3
        except OSError:
            server.write({"protocolVersion": 1, "type": "error", "error": {"code": "BRIDGE_CONFLICT", "message": "A porta da extensão do Emissor está em uso. Feche a outra instância do Emissor TN e tente novamente."}})
            return 3
        server.write({"protocolVersion": 1, "type": "ready", "version": APP_VERSION})
        def monitor():
            last = engine.services.extension_connected()
            while not monitor_stop.wait(1):
                current = engine.services.extension_connected()
                if current != last:
                    server.engine.emit("connection.changed", {"extensionConnected": current})
                    last = current
        threading.Thread(target=monitor, name="extension-status", daemon=True).start()
        server.serve(getattr(sys.stdin, "buffer", sys.stdin))
        # EOF/logout cancels immediately, before waiting for outstanding lookups.
        engine.handle("shutdown", {})
        server.close()
        return 0
    finally:
        monitor_stop.set()
        engine.handle("shutdown", {})
        lease.close()


if __name__ == "__main__":
    raise SystemExit(main())
