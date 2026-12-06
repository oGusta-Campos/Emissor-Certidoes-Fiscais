from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Callable

from certidoes_app.ged_workflow import (
    GedAutomationCancelled,
    GedAutomationError,
    GedAutomationUncertainError,
)
from certidoes_app.tri7_approval import (
    api_approval_timestamp, approval_candidates, approval_check_point, horizontal_scroll_arrow,
    row_timestamp, same_row,
)
from certidoes_app.tri7_ocr import (
    OcrTargetAmbiguous,
    OcrTargetNotFound,
    RapidTextRecognizer,
    TextObservation,
    find_click_target,
    find_unique_text,
    normalize_ocr_text,
)


def is_tri7_executable(path: str | Path) -> bool:
    return Path(path).name.casefold() == "tabelionatonotas.exe"


def normalize_order_number(value: str) -> str:
    digits = re.sub(r"\D", "", str(value))
    if not digits:
        raise ValueError("Informe um número de pedido válido.")
    return digits


def _same_visual_row(left: TextObservation, right: TextObservation) -> bool:
    left_center = (left.bounds[1] + left.bounds[3]) // 2
    right_center = (right.bounds[1] + right.bounds[3]) // 2
    text_height = max(
        1,
        left.bounds[3] - left.bounds[1],
        right.bounds[3] - right.bounds[1],
    )
    tolerance = max(8, min(22, round(text_height * 0.65)))
    return abs(left_center - right_center) <= tolerance


def _attached_row_observations(
    observations: tuple[TextObservation, ...],
) -> tuple[TextObservation, ...]:
    outorgante_labels = [
        item for item in observations
        if "OUTORGANTE" in normalize_ocr_text(item.text)
    ]
    return tuple(
        status for status in observations
        if "DOCUMENTO ANEXADO" in normalize_ocr_text(status.text)
        and any(_same_visual_row(status, label) for label in outorgante_labels)
    )


def verify_uploaded_row(
    observations: tuple[TextObservation, ...],
    description: str,
    *,
    before_count: int,
) -> bool:
    attached = _attached_row_observations(observations)
    if len(attached) <= before_count:
        return False

    prefix, _, seller = description.partition("-")
    seller_fragment = normalize_ocr_text(seller)[: min(10, len(normalize_ocr_text(seller)))]
    expected_prefix = normalize_ocr_text(prefix)
    if not seller_fragment:
        return False
    matching_descriptions = [
        item for item in observations
        if expected_prefix in normalize_ocr_text(item.text)
        and seller_fragment in normalize_ocr_text(item.text)
    ]
    if any(
        _same_visual_row(row, text)
        for row in attached
        for text in matching_descriptions
    ):
        return True

    # The description is the rightmost GED column and can be clipped on smaller
    # Tri7 windows. This verifier is called only after Tri7 confirms the save or
    # link; accept the new row only when exactly one attachment appeared.
    if len(attached) != before_count + 1:
        return False

    new_row = max(attached, key=lambda item: item.bounds[1] + item.bounds[3])
    row_text = normalize_ocr_text(" ".join(
        item.text for item in sorted(
            (item for item in observations if _same_visual_row(new_row, item)),
            key=lambda item: item.bounds[0],
        )
    ))
    if expected_prefix in row_text:
        visible_seller = row_text.partition(expected_prefix)[2].replace(" ", "")
        expected_seller_start = normalize_ocr_text(seller).replace(" ", "")[:4]
        if (
            expected_seller_start
            and len(visible_seller) >= len(expected_seller_start)
            and expected_seller_start not in visible_seller
        ):
            return False
    return True


class PywinautoTri7Port:
    """Windows UI automation for the observed Tri7 GED workflow.

    Controls are selected by process, class, and observed text. OCR is limited
    to the Tri7 window for the custom Delphi grid surfaces.
    """

    def __init__(self, *, recognizer: Any | None = None) -> None:
        self._recognizer = recognizer
        self._pid: int | None = None
        self._app: Any | None = None
        self._main: Any | None = None
        self._act: Any | None = None
        self._document_form: Any | None = None
        self._before_attached_count = 0
        self._cached_pending_item_row: TextObservation | None = None
        self._pending_grid_snapshot: tuple[
            tuple[int, int, int, int], tuple[TextObservation, ...]
        ] | None = None
        self._linked_grid_observations: tuple[TextObservation, ...] | None = None
        self._ged_grid_expanded = False
        self._last_document_verified = False
        self._approval_timestamps: dict[str, str] = {}
        self._cancel_check: Callable[[], bool] | None = None

    def set_cancel_check(self, check: Callable[[], bool]) -> None:
        self._cancel_check = check

    def _check_cancel(self) -> None:
        if self._cancel_check is not None and self._cancel_check():
            raise GedAutomationCancelled("Automação do GED cancelada pelo usuário.")

    def _click_control(self, control: Any) -> None:
        self._assert_foreground()
        control.click_input()

    def connect(self) -> None:
        self._check_cancel()
        if self._main is not None:
            self._assert_foreground()
            return
        try:
            import win32api
            import win32con
            import win32process
            from pywinauto import Application
            from pywinauto.findwindows import find_elements
        except ImportError as error:
            raise GedAutomationError(
                "A automação local do Tri7 não está disponível neste pacote."
            ) from error

        principal_roots = find_elements(
            backend="win32",
            class_name="TfrmPrincipal",
            top_level_only=True,
            visible_only=False,
        )
        login_roots = find_elements(
            backend="win32",
            class_name="TfrmLogin",
            top_level_only=True,
            visible_only=False,
        )
        executable_by_pid: dict[int, str] = {}
        for pid in {root.process_id for root in (*principal_roots, *login_roots)}:
            self._check_cancel()
            try:
                handle = win32api.OpenProcess(
                    win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
                    False,
                    pid,
                )
                try:
                    executable = win32process.GetModuleFileNameEx(handle, 0)
                finally:
                    win32api.CloseHandle(handle)
            except Exception:
                continue
            executable_by_pid[pid] = executable

        tri7_pids = {
            pid for pid, executable in executable_by_pid.items()
            if is_tri7_executable(executable)
        }
        ready_pids = {
            root.process_id for root in principal_roots
            if root.process_id in tri7_pids
        }
        login_pids = {
            root.process_id for root in login_roots
            if root.process_id in tri7_pids
        }
        ready_sessions = ready_pids - login_pids

        if not tri7_pids:
            raise GedAutomationError(
                "O Tri7 Tabelionato de Notas não está aberto. Abra o programa e entre na sua sessão."
            )
        if not ready_sessions:
            raise GedAutomationError(
                "O Tri7 está aberto na tela de login. Entre na sua sessão e tente novamente."
            )
        if len(ready_sessions) != 1:
            raise GedAutomationError(
                "Encontrei mais de uma sessão do Tri7 já autenticada. Deixe aberto apenas o pedido desejado."
            )

        self._pid = next(iter(ready_sessions))
        self._app = Application(backend="win32").connect(process=self._pid)
        roots = find_elements(
            process=self._pid,
            backend="win32",
            class_name="TfrmPrincipal",
            top_level_only=True,
            visible_only=False,
        )
        if len(roots) != 1:
            raise GedAutomationError(
                "O Tri7 está aberto, mas não consegui identificar uma janela principal única."
            )
        self._main = self._app.backend.generic_wrapper_class(roots[0])
        try:
            self._main.set_focus()
        except Exception as error:
            raise GedAutomationError(
                "Não consegui ativar a janela do Tri7. Desbloqueie o Windows e deixe o Tri7 visível."
            ) from error
        self._assert_foreground()

    def open_order_ged(self, order_number: str) -> None:
        self.connect()
        target = normalize_order_number(order_number)
        self._ged_grid_expanded = False
        self._last_document_verified = False
        self._approval_timestamps.clear()
        acts = self._windows("TfrmAto")
        if len(acts) > 1:
            raise GedAutomationError(
                "Há mais de um ato aberto no Tri7. Deixe somente o pedido desejado aberto."
            )
        if acts:
            self._act = acts[0]
            if self._is_search_page(self._act):
                self._search_and_open(target)
            else:
                self._require_order_header(target)
                if self._is_ged_page(self._act):
                    return
                self._select_ged_tab()
                return
        else:
            self._open_control_search()
            acts = self._wait_for(lambda: self._windows("TfrmAto"), timeout=18)
            if len(acts) != 1:
                raise GedAutomationError("Não consegui abrir a tela Controle de Atos do Tri7.")
            self._act = acts[0]
            if not self._is_search_page(self._act):
                raise GedAutomationError(
                    "O Tri7 abriu uma tela diferente de Controle de Atos. Nenhum dado foi enviado."
                )
            self._search_and_open(target)
        self._require_order_header(target)
        self._select_ged_tab()

    def ensure_tax_certificate_category(self) -> None:
        if self._act is None or not self._is_ged_page(self._act):
            raise GedAutomationError("A aba GED do pedido não está confirmada.")
        if self._category_present():
            return
        self._add_ged_item_row()

    def begin_import(self, pdf_path: Path) -> bool:
        self._check_cancel()
        self._document_form = None
        self._linked_grid_observations = None
        path = Path(pdf_path)
        if not path.is_file() or path.suffix.casefold() != ".pdf":
            raise GedAutomationError(f"O consolidado não foi encontrado: {path}")
        if self._act is None or not self._is_ged_page(self._act):
            raise GedAutomationError("A tela do GED mudou; nenhum arquivo foi anexado.")

        # After a verified attachment this workflow knows there cannot be an
        # unused row from its previous seller. Skip the two-second pending-row
        # scan and create the next GED row directly.
        skip_pending_scan = (
            self._last_document_verified
            and self._cached_pending_item_row is None
        )
        self._last_document_verified = False
        row = None if skip_pending_scan else self._consume_pending_item_row()
        if row is None:
            self._add_ged_item_row()
            row = self._consume_pending_item_row()
        if row is None:
            raise GedAutomationError("Não encontrei uma linha nova para anexar o PDF.")

        grid = self._grid_rectangle()
        observations = self._attachment_observations(grid)
        self._before_attached_count = self._attached_row_count(
            observations=observations,
            grid=grid,
        )
        header = self._unique_text(observations, "Anexar", region=grid)
        # The Anexar cell has two image buttons side by side: the left one is
        # the plus button that starts an import. Clicking the column center can
        # land on the neighboring action or the gap between them. The OCR box
        # spans the header cell, so use its left quarter to target the plus.
        header_left, _header_top, header_right, _header_bottom = header.bounds
        plus_button_x = header_left + max(1, (header_right - header_left) // 4)
        row_center_y = (row.bounds[1] + row.bounds[3]) // 2
        self._click_in_grid(plus_button_x, row_center_y)
        self._choose_import_mode()
        dialog = self._wait_for(lambda: self._window("#32770", title="Abrir"), timeout=20)
        if dialog is None:
            raise GedAutomationError("O seletor Abrir do Tri7 não apareceu.")
        dialog_spec = self._app.window(handle=dialog.handle)
        filename = dialog_spec.child_window(class_name="Edit", control_id=1148)
        self._check_cancel()
        filename.set_edit_text(str(path))
        typed_path = filename.window_text().strip()
        if typed_path and Path(typed_path) != path:
            raise GedAutomationError("Não consegui conferir o caminho do PDF no seletor de arquivos.")
        open_buttons = [
            button for button in self._controls(dialog, "Button")
            if normalize_ocr_text(button.window_text().replace("&", "")) == "ABRIR"
            and button.is_enabled()
        ]
        if len(open_buttons) != 1:
            raise GedAutomationError(
                "Não consegui identificar um único botão Abrir no seletor de arquivos."
            )
        self._click_control(open_buttons[0])
        if not self._wait_for(
            lambda: self._window("#32770", title="Abrir") is None,
            timeout=20,
        ):
            raise GedAutomationError("O seletor Abrir do Tri7 não foi fechado após selecionar o PDF.")
        outcome = self._wait_for(self._import_prompt_or_form, timeout=20)
        if outcome is None:
            raise GedAutomationError(
                "O cadastro do documento GED ou o aviso de arquivo existente não apareceu após selecionar o PDF."
            )
        if not isinstance(outcome, tuple):
            self._document_form = outcome
            return False

        _kind, window = outcome
        self._confirm_existing_document_link(window)
        outcome = self._wait_for(self._linked_document_or_form, timeout=20)
        if outcome is None:
            raise GedAutomationUncertainError(
                "O Tri7 aceitou a vinculação, mas o documento não apareceu na grade GED. "
                "Confira o pedido antes de tentar novamente."
            )
        kind, window = outcome
        if kind == "form":
            self._document_form = window
            return False
        return True

    def _import_prompt_or_form(self) -> Any | tuple[str, Any] | None:
        question = self._question_dialog()
        if question is not None:
            return "question", question
        return self._window("TfrmCadGed20Documento")

    def _question_dialog(self) -> Any | None:
        if self._app is None:
            return None
        dialogs = [
            window for window in self._app.windows()
            if window.is_visible() and normalize_ocr_text(window.window_text()) == "PERGUNTA"
        ]
        if len(dialogs) > 1:
            raise GedAutomationError("Encontrei mais de uma pergunta aberta no Tri7.")
        return dialogs[0] if dialogs else None

    def _confirm_existing_document_link(self, dialog: Any) -> None:
        text = normalize_ocr_text(
            " ".join(control.window_text() for control in dialog.descendants())
        )
        if (
            "ESSE ARQUIVO JA FOI IMPORTADO NO SISTEMA DE GED" not in text
            or "DESEJA VINCULAR ESSE DOCUMENTO" not in text
        ):
            text = normalize_ocr_text(
                " ".join(item.text for item in self._observations(region=self._rectangle(dialog)))
            )
        if (
            "ESSE ARQUIVO JA FOI IMPORTADO NO SISTEMA DE GED" not in text
            or "DESEJA VINCULAR ESSE DOCUMENTO" not in text
        ):
            raise GedAutomationError(
                "O Tri7 exibiu uma pergunta diferente ao importar o PDF. Confira a janela antes de continuar."
            )
        yes_buttons = [
            control for control in dialog.descendants()
            if control.is_visible() and control.is_enabled()
            and normalize_ocr_text(control.window_text().replace("&", "")) == "SIM"
        ]
        if len(yes_buttons) != 1:
            raise GedAutomationError("O botão Sim do aviso de arquivo existente não é único.")
        self._click_control(yes_buttons[0])
        if not self._wait_for(lambda: not dialog.is_visible(), timeout=8):
            raise GedAutomationUncertainError(
                "O aviso de arquivo existente não fechou após confirmar a vinculação."
            )

    def _linked_document_or_form(self) -> tuple[str, Any] | None:
        form = self._window("TfrmCadGed20Documento")
        if form is not None:
            return "form", form
        success = self._success_dialog()
        if success is not None:
            ok_buttons = self._named_controls(success, "Button", "OK")
            if len(ok_buttons) != 1:
                raise GedAutomationError("Não consegui confirmar o aviso de sucesso do Tri7.")
            self._click_control(ok_buttons[0])
            return None
        if self._linked_row_visible():
            return "linked", None
        return None

    def fill_document_form(self, description: str, *, has_validity: bool) -> None:
        if has_validity:
            raise GedAutomationError("O fluxo de certidões fiscais deve usar validade Não.")
        form = self._document_form
        if form is None:
            raise GedAutomationError("O formulário do documento GED não está aberto.")
        description_controls = self._controls(form, "TcxDBTextEdit")
        validity_controls = self._controls(form, "TcxDBImageComboBox")
        if len(description_controls) != 1 or len(validity_controls) != 1:
            raise GedAutomationError("Os campos Descrição e Possui Validade não são únicos no formulário.")

        description_control = description_controls[0]
        self._click_control(description_control)
        self._check_cancel()
        description_control.type_keys("^a", set_foreground=False)
        self._check_cancel()
        description_control.type_keys(description, with_spaces=True, set_foreground=False)
        if normalize_ocr_text(description) not in normalize_ocr_text(self._control_value(description_control)):
            raise GedAutomationError("Não consegui reler a descrição preenchida no formulário GED.")

        validity = validity_controls[0]
        has_no_validity = lambda: "NAO" in normalize_ocr_text(self._control_value(validity))
        if not has_no_validity():
            self._click_control(validity)
            # TcxDBImageComboBox is a graphic Delphi control. Clicking the OCR
            # box for the drawn "Não" item can leave its popup open without
            # committing the selection. The observed list is Sim, Não, so End
            # selects the required final option and Enter commits it.
            self._check_cancel()
            validity.type_keys("{END}{ENTER}", set_foreground=False)
        if self._wait_for(has_no_validity, timeout=3) is None:
            raise GedAutomationError("Não consegui confirmar Possui Validade = Não.")

    def confirm_document(self) -> bool:
        form = self._document_form
        if form is None:
            return False
        buttons = self._named_controls(form, "TcxButton", "Confirmar")
        if len(buttons) != 1:
            return False
        try:
            self._click_control(buttons[0])
        except GedAutomationCancelled:
            raise
        except Exception:
            return False
        outcome = self._wait_for(self._confirmation_prompt_or_success, timeout=25)
        if outcome is None:
            return False
        kind, dialog = outcome
        if kind == "question":
            self._confirm_existing_document_link(dialog)
            outcome = self._wait_for(self._linked_confirmation_result, timeout=20)
            if outcome is None:
                raise GedAutomationUncertainError(
                    "O Tri7 aceitou a vinculação, mas não confirmou o documento na grade GED. "
                    "Confira o pedido antes de tentar novamente."
                )
            kind, dialog = outcome
            if kind == "linked":
                self._document_form = None
                return True
        ok_buttons = self._named_controls(dialog, "Button", "OK")
        if len(ok_buttons) != 1:
            return False
        self._click_control(ok_buttons[0])
        self._document_form = None
        return True

    def _confirmation_prompt_or_success(self) -> tuple[str, Any] | None:
        question = self._question_dialog()
        if question is not None:
            return "question", question
        success = self._success_dialog()
        return ("success", success) if success is not None else None

    def _linked_confirmation_result(self) -> tuple[str, Any] | None:
        success = self._success_dialog()
        if success is not None:
            return "success", success
        if self._linked_row_visible():
            return "linked", None
        return None

    def _linked_row_visible(self) -> bool:
        grid = self._grid_rectangle()
        observations = self._observations(region=grid)
        if (
            self._attached_row_count(observations=observations, grid=grid)
            <= self._before_attached_count
        ):
            return False
        self._linked_grid_observations = observations
        return True

    def verify_document(self, description: str) -> bool:
        if self._act is None or not self._is_ged_page(self._act):
            return False
        self._check_cancel()
        observations = self._linked_grid_observations
        self._linked_grid_observations = None
        if observations is not None and verify_uploaded_row(
            observations,
            description,
            before_count=self._before_attached_count,
        ):
            self._last_document_verified = True
            self._remember_approval_document(description, observations)
            return True

        uploaded_snapshot = None
        def uploaded_row_visible() -> bool:
            nonlocal uploaded_snapshot
            try:
                observations = self._observations(region=self._grid_rectangle())
                verified = verify_uploaded_row(
                    observations,
                    description,
                    before_count=self._before_attached_count,
                )
                if verified:
                    uploaded_snapshot = observations
                return verified
            except GedAutomationCancelled:
                raise
            except (OcrTargetNotFound, OcrTargetAmbiguous, GedAutomationError):
                return False

        verified = bool(self._wait_for(uploaded_row_visible, timeout=8))
        self._last_document_verified = verified
        if verified and uploaded_snapshot is not None:
            self._remember_approval_document(description, uploaded_snapshot)
        return verified

    def _remember_approval_document(self, description, observations) -> None:
        attached = _attached_row_observations(observations)
        if len(attached) == self._before_attached_count + 1:
            newest = max(attached, key=lambda row: row.bounds[1] + row.bounds[3])
            timestamp = row_timestamp(observations, newest)
            if timestamp:
                self._approval_timestamps[normalize_ocr_text(description)] = timestamp

    def remember_approval_timestamp(self, description: str, value: str) -> None:
        timestamp = api_approval_timestamp(value)
        self._approval_timestamps[normalize_ocr_text(description)] = timestamp

    def approve_document(self, description: str) -> bool:
        self._check_cancel()
        if self._act is None or not self._is_ged_page(self._act):
            raise GedAutomationError("A aba GED mudou antes da aprovação.")
        timestamp = self._approval_timestamps.get(normalize_ocr_text(description))
        if not timestamp:
            raise GedAutomationError(
                f"Não consegui confirmar a data e hora da inclusão de {description}. "
                "Nenhuma aprovação foi enviada para esse documento."
            )
        x, y = self._approval_button_for_document(description, timestamp)
        self._click_in_grid(x, y)
        question = self._wait_for(self._question_dialog, timeout=8)
        if question is None:
            raise GedAutomationUncertainError("A pergunta de aprovação não apareceu. Confira o GED.")
        self._require_dialog_message(
            question, "Tem certeza que deseja aprovar o vínculo de documento?"
        )
        self._click_dialog_button(question, "Sim")
        if not self._wait_for(lambda: not question.is_visible(), timeout=5):
            raise GedAutomationUncertainError("A confirmação da aprovação não fechou após clicar em Sim.")
        success = self._wait_for(self._approval_success_dialog, timeout=12)
        if success is None:
            raise GedAutomationUncertainError(
                f"O Tri7 não confirmou 'Aprovado com sucesso' para {description}. "
                "Confira o documento antes de tentar novamente."
            )
        self._click_dialog_button(success, "OK")
        if not self._wait_for(lambda: not success.is_visible(), timeout=5):
            raise GedAutomationUncertainError("O aviso de aprovação não fechou após clicar em OK.")
        return True

    def _dialog_text(self, dialog: Any) -> str:
        return normalize_ocr_text(" ".join(control.window_text() for control in dialog.descendants()))

    def _require_dialog_message(self, dialog: Any, expected: str) -> None:
        wanted = normalize_ocr_text(expected)
        text = self._dialog_text(dialog)
        if wanted not in text:
            text = normalize_ocr_text(" ".join(
                item.text for item in self._observations(region=self._rectangle(dialog))
            ))
        if wanted not in text:
            raise GedAutomationError("O Tri7 exibiu uma pergunta diferente da aprovação. Nenhum Sim foi enviado.")

    def _click_dialog_button(self, dialog: Any, name: str) -> None:
        buttons = [control for control in dialog.descendants()
                   if control.is_visible() and control.is_enabled()
                   and normalize_ocr_text(control.window_text().replace("&", "")) == normalize_ocr_text(name)]
        if len(buttons) != 1:
            raise GedAutomationError(f"O botão {name} da janela do Tri7 não é único.")
        self._click_control(buttons[0])

    def _approval_success_dialog(self) -> Any | None:
        dialogs = [dialog for dialog in self._windows("#32770")
                   if normalize_ocr_text(dialog.window_text()) == "INFORMACAO"
                   and self._dialog_text(dialog) in {
                       "APROVADO COM SUCESSO", "APROVADO COM SUCESSO OK",
                   }]
        if len(dialogs) > 1:
            raise GedAutomationError("Há mais de um aviso de aprovação aberto no Tri7.")
        return dialogs[0] if dialogs else None

    def _scroll_approval_horizontal(self, direction: str) -> None:
        self._assert_foreground()
        from PIL import ImageGrab
        grid = self._grid_rectangle()
        try:
            x, y = horizontal_scroll_arrow(ImageGrab.grab(bbox=grid, all_screens=True), direction)
        except OcrTargetNotFound as error:
            raise GedAutomationError(str(error)) from error
        for _ in range(4):
            self._click_in_grid(grid[0] + x, grid[1] + y)

    def _approval_snapshot(self, required: tuple[str, ...]):
        for _ in range(32):
            self._check_cancel()
            grid = self._grid_rectangle()
            observations = self._observations(region=grid)
            try:
                headers = tuple(find_click_target(observations, name, region=grid) for name in required)
                if not all(same_row(headers[0], header) for header in headers[1:]):
                    raise OcrTargetAmbiguous("Os cabeçalhos do GED não estão na mesma linha.")
                return grid, observations, headers
            except OcrTargetAmbiguous as error:
                raise GedAutomationError(str(error)) from error
            except OcrTargetNotFound:
                visible = " ".join(normalize_ocr_text(item.text) for item in observations
                                   if item.bounds[1] < grid[1] + (grid[3] - grid[1]) * .15)
                if "Data Status" in required:
                    direction = "left"
                elif "Alterar" in required:
                    direction = "left" if "REVISAR" in visible and "ALTERAR" not in visible else "right"
                else:
                    direction = "left" if any(word in visible for word in ("DESCRICAO", "SITUACAO", "ALTERAR", "VERSAO")) else "right"
                self._scroll_approval_horizontal(direction)
        raise GedAutomationError("As colunas necessárias à aprovação não ficaram visíveis. Amplie a janela do Tri7.")

    def _approval_identity_matches(self, row, description, timestamp, original_grid) -> bool:
        grid, observations, _headers = self._approval_snapshot(("Data Status", "Status Atual"))
        if grid != original_grid:
            raise GedAutomationError("A janela mudou durante a identificação do documento. Nenhuma aprovação foi enviada.")
        if row_timestamp(observations, row) != timestamp:
            return False
        grid, _observations, headers = self._approval_snapshot(("Alterar", "Revisar"))
        if grid != original_grid:
            raise GedAutomationError("A posição da grade mudou antes de conferir o documento.")
        self._click_in_grid((headers[0].bounds[0] + headers[0].bounds[2]) // 2,
                            (row.bounds[1] + row.bounds[3]) // 2)
        form = self._wait_for(lambda: self._window("TfrmCadGed20Documento"), timeout=8)
        if form is None:
            raise GedAutomationError("O formulário para conferir o nome completo do documento não abriu.")
        fields = self._controls(form, "TcxDBTextEdit")
        matches = len(fields) == 1 and normalize_ocr_text(self._control_value(fields[0])) == normalize_ocr_text(description)
        cancel = self._named_controls(form, "TcxButton", "Cancelar")
        if len(cancel) != 1:
            raise GedAutomationError("Não consegui fechar a conferência do documento sem salvar alterações.")
        self._click_control(cancel[0])
        if not self._wait_for(lambda: not form.is_visible(), timeout=5):
            raise GedAutomationError("A janela de conferência do documento não fechou.")
        return matches

    def _scroll_approval_rows(self, distance: int) -> None:
        self._assert_foreground()
        from pywinauto import mouse
        left, top, right, bottom = self._grid_rectangle()
        mouse.scroll(coords=((left + right) // 2, (top + bottom) // 2), wheel_dist=distance)
        self._check_cancel()

    def _approval_button_for_document(self, description: str, timestamp: str):
        self._scroll_approval_rows(100)
        continuation = False
        previous_page = None
        for _ in range(max(24, len(self._approval_timestamps) * 2)):
            grid, observations, headers = self._approval_snapshot(("Descrição",))
            if grid[2] - headers[0].bounds[0] < (headers[0].bounds[3] - headers[0].bounds[1]) * 16:
                self._scroll_approval_horizontal("right")
                grid, observations, _headers = self._approval_snapshot(("Descrição",))
            if any("CATEGORIA CERTIDOES FISCAIS" in normalize_ocr_text(item.text) for item in observations):
                continuation = True
            try:
                candidates = approval_candidates(observations, description, grid, continuation=continuation)
            except (OcrTargetNotFound, OcrTargetAmbiguous) as error:
                raise GedAutomationError(str(error)) from error
            matches = [row for row in candidates if self._approval_identity_matches(row, description, timestamp, grid)]
            if len(matches) > 1:
                raise GedAutomationError("Mais de uma linha tem o mesmo documento e data de inclusão. Nenhuma aprovação foi enviada.")
            if matches:
                row = matches[0]
                current_grid, current, action_headers = self._approval_snapshot(("Anexar", "Aprovar", "Reprovar", "Descrição"))
                if current_grid != grid or not any(same_row(row, candidate) for candidate in
                        approval_candidates(current, description, current_grid, continuation=continuation)):
                    raise GedAutomationError("A linha do documento mudou antes da aprovação. Nenhum clique foi enviado.")
                try:
                    return approval_check_point(action_headers, (row.bounds[1] + row.bounds[3]) // 2)
                except (OcrTargetNotFound, OcrTargetAmbiguous) as error:
                    raise GedAutomationError(str(error)) from error
            page = tuple(normalize_ocr_text(item.text) for item in observations if item.bounds[1] > headers[0].bounds[3])
            if page == previous_page:
                break
            previous_page = page
            # Return to the description column after checking a candidate's form.
            self._approval_snapshot(("Descrição",))
            self._scroll_approval_rows(-5)
        raise GedAutomationError(f"Não localizei uma linha segura para aprovar {description}. Os PDFs já estão incluídos.")

    def _open_control_search(self) -> None:
        # The ribbon button exposes a native control even though the tab is drawn.
        # Wait for the expanded toolbar: its children can report visible while
        # their parent has zero height during the ribbon animation.
        button = self._control_search_button()
        if button is None:
            pagers = self._controls(self._main, "TAdvToolBarPager")
            region = self._rectangle(pagers[0]) if len(pagers) == 1 else self._region(0.025, 0.12)
            self._click_text("Movimentação", region=region)
            button = self._wait_for(self._control_search_button, timeout=6)
        if button is None:
            raise GedAutomationError(
                "O menu Movimentação abriu, mas o botão Controle não ficou disponível."
            )
        self._click_control(button)

    def _control_search_button(self) -> Any | None:
        # A minimized ribbon reparents its controls into a separate top-level
        # TMinimizedRibbonWindow owned by this Tri7 process.
        roots = [self._main, *self._windows("TMinimizedRibbonWindow")]
        buttons = list({
            item.handle: item
            for root in roots
            for item in self._named_controls(root, "TAdvGlowButton", "Controle")
            if item.is_enabled() and self._control_is_exposed(item, root=root)
        }.values())
        if len(buttons) > 1:
            raise GedAutomationError("Encontrei mais de um botão Controle no menu do Tri7.")
        return buttons[0] if buttons else None

    def _control_is_exposed(self, control: Any, *, root: Any | None = None) -> bool:
        root = root or self._main
        left, top, right, bottom = self._rectangle(control)
        if right <= left or bottom <= top:
            return False
        x, y = (left + right) // 2, (top + bottom) // 2
        current = control
        for _ in range(20):
            if current is None or not current.is_visible():
                return False
            left, top, right, bottom = self._rectangle(current)
            if not (left <= x < right and top <= y < bottom):
                return False
            if current.handle == root.handle:
                return True
            current = current.parent()
        return False

    def _search_and_open(self, order_number: str) -> None:
        labels = [
            item for item in self._controls(self._act, "TcxLabel")
            if normalize_ocr_text(item.window_text()) == "PEDIDO"
        ]
        if len(labels) != 1:
            raise GedAutomationError("Não encontrei um único campo Pedido na pesquisa do Tri7.")
        candidates = [
            item for item in self._controls(labels[0].parent(), "TcxTextEdit")
            if item.is_visible()
        ]
        if len(candidates) != 1:
            raise GedAutomationError("O campo de pesquisa do pedido está ambíguo.")
        field = candidates[0]
        editors = self._controls(field, "TcxCustomInnerTextEdit")
        if len(editors) != 1:
            raise GedAutomationError("Não encontrei o editor interno do campo Pedido.")
        editor = editors[0]
        self._assert_foreground()
        editor.set_keyboard_focus()
        self._check_cancel()
        editor.type_keys("^a", set_foreground=False, vk_packet=False)
        self._check_cancel()
        editor.type_keys(order_number, set_foreground=False, vk_packet=False)
        if not self._order_field_matches(field, editor, order_number):
            raise GedAutomationError("O número digitado no Tri7 não confere com o pedido informado.")
        search_buttons = self._named_controls(self._act, "TcxButton", "Pesquisar")
        if len(search_buttons) != 1:
            raise GedAutomationError("Não encontrei um único botão Pesquisar na tela de controle.")
        self._click_control(search_buttons[0])
        grid = self._grid_rectangle()
        observation = self._wait_for(
            lambda: self._exact_text_observation(order_number, region=grid),
            timeout=25,
        )
        if observation is None:
            raise GedAutomationError(
                "Não encontrei uma linha única para o pedido informado. Confira a pesquisa no Tri7."
            )
        self._click_in_grid(
            (observation.bounds[0] + observation.bounds[2]) // 2,
            (observation.bounds[1] + observation.bounds[3]) // 2,
            double=True,
        )
        opened = self._wait_for(
            lambda: self._detail_act(order_number),
            timeout=3,
        )
        if opened is None and self._is_search_page(self._act):
            self._click_text("Dados do Ato", region=self._act_tab_region())
            opened = self._wait_for(lambda: self._detail_act(order_number), timeout=12)
        if opened is None:
            raise GedAutomationError("O ato não abriu ou o pedido não pôde ser conferido.")
        self._act = opened

    def _order_field_matches(self, field: Any, editor: Any, order_number: str) -> bool:
        """Allow the Delphi editor to publish its value before checking it.

        Some Tri7 controls paint the typed digits before their native text value
        becomes readable. The visible field is an independent final check, not
        permission to proceed with an unverified or different order number.
        """
        expected = normalize_order_number(order_number)

        def native_match() -> bool:
            return any(
                re.sub(r"\D", "", control.window_text()) == expected
                for control in (editor, field)
            )

        if self._wait_for(native_match, timeout=2):
            return True
        return self._exact_text_observation(expected, region=self._rectangle(field)) is not None

    def _detail_act(self, order_number: str) -> Any | None:
        acts = self._windows("TfrmAto")
        if len(acts) != 1 or self._is_search_page(acts[0]):
            return None
        try:
            self._require_order_header(order_number, act=acts[0])
        except GedAutomationCancelled:
            raise
        except GedAutomationError:
            return None
        return acts[0]

    def _select_ged_tab(self) -> None:
        if self._act is None:
            raise GedAutomationError("O ato do pedido não está aberto.")
        if self._is_ged_page(self._act):
            return
        self._click_text("GED", region=self._act_tab_region())
        if not self._wait_for(lambda: self._is_ged_page(self._act), timeout=15):
            raise GedAutomationError("A aba GED não abriu no ato selecionado.")

    def _act_tab_region(self) -> tuple[int, int, int, int]:
        if self._act is None:
            raise GedAutomationError("O ato do pedido não está aberto.")
        tab_candidates = []
        for tab_control in self._controls(self._act, "TcxTabControl"):
            page_controls = [
                control for control in self._controls(tab_control, "TcxPageControl")
                if control.parent().handle == tab_control.handle
            ]
            if len(page_controls) != 1 or tab_control.parent().class_name() == "TcxTabSheet":
                continue
            page_control = page_controls[0]
            active_sheets = [
                sheet for sheet in page_control.children()
                if sheet.class_name() == "TcxTabSheet"
                and sheet.parent().handle == page_control.handle
                and sheet.is_visible()
            ]
            if len(active_sheets) != 1:
                continue
            # The outer TcxTabControl owns a second, nested TcxPageControl.
            # GED is painted in that inner control's tab strip, between its top
            # edge and the active sheet; cropping the outer strip misses it.
            tab_candidates.append((page_control, active_sheets[0]))
        if len(tab_candidates) != 1:
            raise GedAutomationError("Não consegui delimitar a faixa de abas do ato no Tri7.")
        page_control, active_sheet = tab_candidates[0]

        page_left, page_top, page_right, _page_bottom = self._rectangle(page_control)
        sheet_left, sheet_top, sheet_right, _sheet_bottom = self._rectangle(active_sheet)
        tab_left, tab_right = max(page_left, sheet_left), min(page_right, sheet_right)
        if tab_right <= tab_left or sheet_top <= page_top:
            raise GedAutomationError("A faixa de abas do ato tem dimensões inválidas.")
        return (tab_left, page_top, tab_right, sheet_top)

    def _add_ged_item_row(self) -> None:
        frame_controls = self._controls(self._act, "TfmeGed20")
        if len(frame_controls) != 1:
            raise GedAutomationError("Não consegui delimitar a área GED para incluir uma linha.")
        includes = self._named_controls(frame_controls[0], "TcxButton", "Incluir")
        if len(includes) != 1:
            raise GedAutomationError("O botão Incluir da área GED não é único.")
        self._click_control(includes[0])
        dialog = self._wait_for(lambda: self._window("TfrmCadGed20"), timeout=12)
        if dialog is None:
            raise GedAutomationError("O cadastro da categoria e tipo GED não apareceu.")
        combos = sorted(
            self._controls(dialog, "TcxLookupComboBox"),
            key=lambda control: self._rectangle(control)[1],
        )
        if len(combos) != 2:
            raise GedAutomationError("Os campos Categoria e Tipo Documento não são únicos.")
        self._choose_combo(combos[0], "Certidões Fiscais", dialog)
        self._choose_combo(combos[1], "Outorgante/Cessionário", dialog)
        confirm = self._named_controls(dialog, "TcxButton", "Confirmar")
        if len(confirm) != 1:
            raise GedAutomationError("O botão Confirmar do cadastro GED não é único.")
        self._click_control(confirm[0])
        if not self._wait_for(lambda: not dialog.is_visible(), timeout=12):
            raise GedAutomationError("O cadastro de linha GED não foi concluído.")
        if not self._wait_for(self._category_present, timeout=6):
            raise GedAutomationError("A categoria Certidões Fiscais não apareceu na grade GED.")
        self._expand_ged_grid()
        # Tri7 closes the category dialog before its custom GED grid finishes
        # painting the newly-created row. Poll the grid instead of treating
        # that normal render delay as a failed insertion.
        row = self._wait_for(self._pending_item_row, timeout=2)
        if row is None:
            raise GedAutomationError("A nova linha de documento não apareceu na grade GED.")
        self._cached_pending_item_row = row

    def _expand_ged_grid(self) -> None:
        if self._ged_grid_expanded:
            return
        frames = self._controls(self._act, "TfmeGed20")
        if len(frames) != 1:
            raise GedAutomationError("Não consegui delimitar a área GED para expandir a grade.")
        expand = self._named_controls(frames[0], "TcxLabel", "Expandir Grid")
        if len(expand) != 1:
            raise GedAutomationError("O comando Expandir Grid da área GED não é único.")
        self._click_control(expand[0])
        self._ged_grid_expanded = True

    def _choose_combo(self, combo: Any, value: str, dialog: Any) -> None:
        self._click_control(combo)
        popup = self._wait_for(
            lambda: self._window("TcxComboBoxPopupWindow"),
            timeout=4,
        )
        if popup is None:
            raise GedAutomationError(
                "A lista suspensa do cadastro GED não apareceu; nenhum valor foi selecionado."
            )
        self._click_text(value, region=self._rectangle(popup))
        if normalize_ocr_text(value) not in normalize_ocr_text(self._control_value(combo)):
            raise GedAutomationError(f"Não consegui confirmar a seleção '{value}' no cadastro GED.")

    def _choose_import_mode(self) -> None:
        dialog = self._wait_for(lambda: self._window("TFrmInputRadiogroup"), timeout=15)
        if dialog is None:
            raise GedAutomationError("A janela de forma de anexo não apareceu.")
        options = self._named_controls(dialog, "TcxCustomRadioGroupButton", "Importação")
        if len(options) != 1:
            raise GedAutomationError("A opção Importação não é única na janela GED.")
        self._click_control(options[0])
        confirm = self._named_controls(dialog, "TcxButton", "Confirmar")
        if len(confirm) != 1:
            raise GedAutomationError("O botão Confirmar da forma de anexo não é único.")
        self._click_control(confirm[0])

    def _pending_item_row(self) -> TextObservation | None:
        self._pending_grid_snapshot = None
        grid = self._grid_rectangle()
        observations = self._observations(region=grid)
        try:
            category = find_unique_text(observations, "Categoria Certidões Fiscais", region=grid)
        except OcrTargetNotFound:
            return None
        except OcrTargetAmbiguous as error:
            raise GedAutomationError(str(error)) from error
        category_y = (category.bounds[1] + category.bounds[3]) // 2
        next_category_y = min(
            (
                (item.bounds[1] + item.bounds[3]) // 2
                for item in observations
                if item.confidence >= 0.75
                and normalize_ocr_text(item.text).startswith("CATEGORIA ")
                and (item.bounds[1] + item.bounds[3]) // 2 > category_y
            ),
            default=grid[3],
        )
        rows = [
            item for item in observations
            if "OUTORGANTE CESS" in normalize_ocr_text(item.text)
            and not self._ged_row_has_document_status(item, observations)
            and category_y < (item.bounds[1] + item.bounds[3]) // 2 < next_category_y
        ]
        if len(rows) > 1:
            raise GedAutomationError("Há mais de uma linha GED sem anexo; não vou escolher arbitrariamente.")
        if not rows:
            return None
        # _observations(region=grid) already limits the OCR capture to this
        # grid. Do not re-check the returned screenshot coordinates against the
        # Win32 control rectangle: Windows DPI virtualization can make those
        # coordinate spaces differ and discard the visible row we just read.
        self._pending_grid_snapshot = (grid, observations)
        return rows[0]

    @staticmethod
    def _ged_row_has_document_status(
        row: TextObservation,
        observations: tuple[TextObservation, ...],
    ) -> bool:
        row_text = normalize_ocr_text(" ".join(
            item.text for item in observations if _same_visual_row(row, item)
        ))
        return any(
            status in row_text
            for status in (
                "DOCUMENTO ANEXADO",
                "APROVADO",
                "REPROVADO",
            )
        )

    def _attachment_observations(
        self, grid: tuple[int, int, int, int]
    ) -> tuple[TextObservation, ...]:
        snapshot = self._pending_grid_snapshot
        self._pending_grid_snapshot = None
        if snapshot is not None and snapshot[0] == grid:
            observations = snapshot[1]
            try:
                find_unique_text(observations, "Anexar", region=grid)
            except OcrTargetNotFound:
                pass
            else:
                return observations
        return self._observations(region=grid)

    def _consume_pending_item_row(self) -> TextObservation | None:
        row = self._cached_pending_item_row
        self._cached_pending_item_row = None
        if row is not None:
            return row
        self._expand_ged_grid()
        return self._wait_for(self._pending_item_row, timeout=2)

    def _category_present(self) -> bool:
        if self._act is None or not self._is_ged_page(self._act):
            return False
        grid = self._grid_rectangle()
        left, top, right, bottom = grid
        category_region = (
            left,
            top,
            min(right, left + max(450, round((right - left) * 0.25))),
            bottom,
        )
        for region in (category_region, grid) if category_region != grid else (grid,):
            try:
                find_unique_text(
                    self._observations(region=region),
                    "Categoria Certidões Fiscais",
                    region=region,
                )
            except OcrTargetNotFound:
                continue
            except OcrTargetAmbiguous as error:
                raise GedAutomationError(str(error)) from error
            return True
        return False

    def _is_ged_page(self, act: Any) -> bool:
        frames = self._controls(act, "TfmeGed20")
        if len(frames) != 1:
            return False
        grids = self._controls(frames[0], "TcxGridSite")
        if len(grids) != 1:
            return False
        left, top, right, bottom = self._rectangle(grids[0])
        if right <= left or bottom <= top:
            return False
        try:
            import win32gui

            hit = win32gui.WindowFromPoint(((left + right) // 2, (top + bottom) // 2))
            return hit == grids[0].handle or win32gui.IsChild(grids[0].handle, hit)
        except Exception:
            return False

    def _is_search_page(self, act: Any) -> bool:
        return (
            bool(self._named_controls(act, "TcxButton", "Pesquisar"))
            and bool(self._named_controls(act, "TcxLabel", "Pedido"))
        )

    def _require_order_header(self, order_number: str, *, act: Any | None = None) -> None:
        target = normalize_ocr_text(order_number).replace(" ", "")
        rect = self._rectangle(act or self._act)
        header = (rect[0], rect[1], rect[2], rect[1] + max(80, round((rect[3] - rect[1]) * 0.22)))
        labels = [
            label for label in self._controls(act or self._act, "TcxLabel")
            if normalize_ocr_text(label.window_text()).replace(" ", "") == target
            and header[1] <= (self._rectangle(label)[1] + self._rectangle(label)[3]) // 2 <= header[3]
        ]
        if len(labels) == 1:
            return
        if len(labels) > 1:
            raise GedAutomationError("O cabeçalho do pedido está ambíguo no Tri7.")
        observations = self._observations(region=header)
        matches = [
            item for item in observations
            if normalize_ocr_text(item.text).replace(" ", "") == target
            and header[0] <= (item.bounds[0] + item.bounds[2]) // 2 <= header[2]
            and header[1] <= (item.bounds[1] + item.bounds[3]) // 2 <= header[3]
        ]
        if len(matches) != 1:
            raise GedAutomationError(
                "O número do pedido aberto não pôde ser confirmado visualmente. Confira o Tri7 antes de continuar."
            )

    def _success_dialog(self) -> Any | None:
        for dialog in self._windows("#32770"):
            title = normalize_ocr_text(dialog.window_text())
            texts = " ".join(
                normalize_ocr_text(control.window_text())
                for control in dialog.descendants()
                if control.window_text().strip()
            )
            if title == "INFORMACAO" and "CADASTRO REALIZADO COM SUCESSO" in texts:
                return dialog
        return None

    def _attached_row_count(
        self,
        *,
        observations: tuple[TextObservation, ...] | None = None,
        grid: tuple[int, int, int, int] | None = None,
    ) -> int:
        if self._act is None:
            return 0
        if grid is None:
            grid = self._grid_rectangle()
        if observations is None:
            observations = self._observations(region=grid)
        return sum(
            1 for item in _attached_row_observations(observations)
            if grid[0] <= (item.bounds[0] + item.bounds[2]) // 2 <= grid[2]
            and grid[1] <= (item.bounds[1] + item.bounds[3]) // 2 <= grid[3]
        )

    def _exact_text_observation(
        self,
        text: str,
        *,
        region: tuple[int, int, int, int],
    ) -> TextObservation | None:
        target = normalize_ocr_text(text).replace(" ", "")
        matches = [
            item for item in self._observations(region=region)
            if normalize_ocr_text(item.text).replace(" ", "") == target
            and region[0] <= (item.bounds[0] + item.bounds[2]) // 2 <= region[2]
            and region[1] <= (item.bounds[1] + item.bounds[3]) // 2 <= region[3]
        ]
        if len(matches) > 1:
            raise GedAutomationError(f"Encontrei mais de uma linha correspondente ao pedido {text}.")
        return matches[0] if matches else None

    def _click_text(
        self,
        text: str,
        *,
        region: tuple[int, int, int, int],
    ) -> TextObservation:
        self._assert_foreground()
        def locate() -> TextObservation | None:
            try:
                return find_click_target(self._observations(region=region), text, region=region)
            except OcrTargetNotFound:
                return None
            except OcrTargetAmbiguous as error:
                raise GedAutomationError(str(error)) from error

        observation = self._wait_for(locate, timeout=6)
        if observation is None:
            raise GedAutomationError(f"Não localizei '{text}' na área esperada do Tri7.")
        self._click_point(
            (observation.bounds[0] + observation.bounds[2]) // 2,
            (observation.bounds[1] + observation.bounds[3]) // 2,
        )
        return observation

    def _unique_text(
        self,
        observations: tuple[TextObservation, ...],
        text: str,
        *,
        region: tuple[int, int, int, int],
    ) -> TextObservation:
        try:
            return find_unique_text(observations, text, region=region)
        except (OcrTargetNotFound, OcrTargetAmbiguous) as error:
            raise GedAutomationError(str(error)) from error

    def _click_point(self, x: int, y: int) -> None:
        self._assert_foreground()
        from pywinauto import mouse

        mouse.click(coords=(x, y))

    def _observations(
        self, *, region: tuple[int, int, int, int] | None = None,
    ) -> tuple[TextObservation, ...]:
        self._assert_foreground()
        if self._main is None:
            raise GedAutomationError("A janela do Tri7 não está conectada.")
        try:
            from PIL import ImageGrab

            if self._recognizer is None:
                self._recognizer = RapidTextRecognizer()
            left, top, right, bottom = region or self._rectangle(self._main)
            if region is not None:
                left, top, right, bottom = left - 16, top - 16, right + 16, bottom + 16
            image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
            self._check_cancel()
            observations = self._recognizer.recognize(image)
            self._check_cancel()
        except GedAutomationError:
            raise
        except Exception as error:
            raise GedAutomationError(
                "Não consegui ler a janela do Tri7. Verifique se o Windows está desbloqueado."
            ) from error
        def translated(item):
            return TextObservation(
                item.text,
                item.confidence,
                (item.bounds[0] + left, item.bounds[1] + top,
                 item.bounds[2] + left, item.bounds[3] + top),
                tuple(translated(word) for word in item.words),
            )
        return tuple(translated(item) for item in observations)

    def _region(self, top_ratio: float, bottom_ratio: float) -> tuple[int, int, int, int]:
        if self._main is None:
            raise GedAutomationError("A janela do Tri7 não está conectada.")
        left, top, right, bottom = self._rectangle(self._main)
        height = bottom - top
        return (left, top + round(height * top_ratio), right, top + round(height * bottom_ratio))

    @staticmethod
    def _rectangle(control: Any) -> tuple[int, int, int, int]:
        rect = control.rectangle()
        return rect.left, rect.top, rect.right, rect.bottom

    @staticmethod
    def _control_value(control: Any) -> str:
        values = [control.window_text()]
        try:
            values.extend(item.window_text() for item in control.descendants())
        except Exception:
            pass
        # Delphi exposes the same value on the outer field and its inner editor.
        # Joining both used to turn order 20266 into 2026620266 on verification.
        return " ".join(dict.fromkeys(value.strip() for value in values if value and value.strip()))

    @staticmethod
    def _controls(control: Any, class_name: str) -> list[Any]:
        found = []
        if control.class_name() == class_name:
            found.append(control)
        try:
            found.extend(
                item for item in control.descendants(class_name=class_name)
                if item.is_visible()
            )
        except Exception:
            pass
        unique: dict[int, Any] = {}
        for item in found:
            try:
                unique[item.handle] = item
            except Exception:
                continue
        return list(unique.values())

    @classmethod
    def _named_controls(cls, control: Any, class_name: str, title: str) -> list[Any]:
        wanted = normalize_ocr_text(title)
        return [
            item for item in cls._controls(control, class_name)
            if normalize_ocr_text(item.window_text()) == wanted
        ]

    def _windows(self, class_name: str, *, title: str | None = None) -> list[Any]:
        if self._pid is None or self._app is None:
            return []
        try:
            from pywinauto.findwindows import find_elements

            elements = find_elements(
                process=self._pid,
                backend="win32",
                class_name=class_name,
                top_level_only=False,
                visible_only=True,
            )
            found = [self._app.backend.generic_wrapper_class(item) for item in elements]
        except Exception:
            return []
        if title is not None:
            wanted = normalize_ocr_text(title)
            found = [item for item in found if wanted in normalize_ocr_text(item.window_text())]
        unique: dict[int, Any] = {}
        for item in found:
            try:
                unique[item.handle] = item
            except Exception:
                continue
        return list(unique.values())

    def _window(self, class_name: str, *, title: str | None = None) -> Any | None:
        matches = self._windows(class_name, title=title)
        return matches[0] if len(matches) == 1 else None

    def _grid_rectangle(self, act: Any | None = None) -> tuple[int, int, int, int]:
        return self._rectangle(self._grid_control(act))

    def _grid_control(self, act: Any | None = None) -> Any:
        target = act or self._act
        grids = self._controls(target, "TcxGridSite") if target is not None else []
        if len(grids) != 1:
            raise GedAutomationError("A grade ativa do Tri7 não pôde ser identificada de forma única.")
        return grids[0]

    def _click_in_grid(self, x: int, y: int, *, double: bool = False) -> None:
        """Click a screenshot-derived point through the owning grid control.

        Using the grid's own client coordinates prevents a stale or virtualized
        desktop origin from redirecting row clicks to unrelated toolbar buttons.
        """
        self._assert_foreground()
        grid = self._grid_control()
        left, top, right, bottom = self._rectangle(grid)
        if not (left <= x < right and top <= y < bottom):
            raise GedAutomationError(
                "O ponto de clique identificado ficou fora da grade ativa; nenhum clique foi enviado."
            )
        import win32gui

        hit = win32gui.WindowFromPoint((x, y))
        if hit != grid.handle and not win32gui.IsChild(grid.handle, hit):
            raise GedAutomationError(
                "Outro controle cobre a linha esperada do Tri7; nenhum clique foi enviado."
            )
        point = (x - left, y - top)
        if double:
            self._check_cancel()
            grid.double_click_input(coords=point)
        else:
            self._check_cancel()
            grid.click_input(coords=point)

    def _wait_for(self, predicate: Any, *, timeout: float) -> Any | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._assert_foreground()
            result = predicate()
            self._check_cancel()
            if result:
                return result
            time.sleep(0.1)
        self._check_cancel()
        return None

    def _assert_foreground(self) -> None:
        self._check_cancel()
        if self._pid is None:
            return
        try:
            import win32gui
            import win32process

            foreground = win32gui.GetForegroundWindow()
            _thread_id, foreground_pid = win32process.GetWindowThreadProcessId(foreground)
        except Exception as error:
            raise GedAutomationError("Não consegui verificar a janela ativa do Windows.") from error
        if foreground_pid != self._pid:
            raise GedAutomationError(
                "O Tri7 deixou de estar em primeiro plano. O fluxo foi pausado sem clicar em outra janela."
            )
