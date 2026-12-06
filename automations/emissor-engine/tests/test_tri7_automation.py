from __future__ import annotations

from types import SimpleNamespace
import sys

import pytest

from certidoes_app.tri7_automation import (
    GedAutomationError,
    PywinautoTri7Port,
    is_tri7_executable,
    normalize_order_number,
    verify_uploaded_row,
)
from certidoes_app.tri7_ocr import TextObservation


def test_only_accepts_the_exact_tri7_executable_name() -> None:
    assert is_tri7_executable(r"C:\Tri7\TabelionatoNotas.exe")
    assert is_tri7_executable(r"C:\TRI7\TABELIONATONOTAS.EXE")
    assert not is_tri7_executable(r"C:\Other\FakeTabelionatoNotas.exe")
    assert not is_tri7_executable(r"C:\Tri7\TabelionatoNotasTest.exe")


def test_connect_uses_the_authenticated_instance_when_another_is_at_login(monkeypatch) -> None:
    class Root:
        def __init__(self, pid: int, class_name: str, *, visible: bool = True) -> None:
            self.process_id = pid
            self.class_name = class_name
            self.visible = visible
            self.focused = False

        def set_focus(self) -> None:
            self.focused = True

    roots = [
        Root(11, "TfrmPrincipal"),
        Root(11, "TfrmLogin"),
        Root(22, "TfrmPrincipal", visible=False),
    ]
    process_paths = {
        11: r"C:\Tri7\TabelionatoNotas.exe",
        22: r"C:\Tri7\TabelionatoNotas.exe",
    }

    class Window:
        def __init__(self, root: Root) -> None:
            self.root = root

        def process_id(self) -> int:
            return self.root.process_id

    class FakeDesktop:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def windows(self) -> list[Window]:
            return [Window(root) for root in roots if root.visible]

    class FakeApplication:
        def __init__(self, **_kwargs: object) -> None:
            self.backend = SimpleNamespace(generic_wrapper_class=lambda info: info)

        def connect(self, *, process: int) -> "FakeApplication":
            self.connected_pid = process
            return self

    def find_elements(**kwargs: object) -> list[Root]:
        result = roots
        class_name = kwargs.get("class_name")
        if class_name:
            result = [root for root in result if root.class_name == class_name]
        if kwargs.get("visible_only"):
            result = [root for root in result if root.visible]
        process = kwargs.get("process")
        if process is not None:
            result = [root for root in result if root.process_id == process]
        return result

    monkeypatch.setitem(
        sys.modules,
        "win32api",
        SimpleNamespace(OpenProcess=lambda _access, _inherit, pid: pid, CloseHandle=lambda _handle: None),
    )
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(PROCESS_QUERY_INFORMATION=1, PROCESS_VM_READ=2))
    monkeypatch.setitem(
        sys.modules,
        "win32process",
        SimpleNamespace(GetModuleFileNameEx=lambda handle, _module: process_paths[handle]),
    )
    monkeypatch.setitem(
        sys.modules,
        "pywinauto",
        SimpleNamespace(Application=FakeApplication, Desktop=FakeDesktop),
    )
    monkeypatch.setitem(
        sys.modules,
        "pywinauto.findwindows",
        SimpleNamespace(find_elements=find_elements),
    )

    port = PywinautoTri7Port(recognizer=object())
    monkeypatch.setattr(port, "_assert_foreground", lambda: None)

    port.connect()

    assert port._pid == 22
    assert roots[2].focused


def test_normalizes_the_order_for_tri7_without_losing_leading_zeroes() -> None:
    assert normalize_order_number("20.266") == "20266"
    assert normalize_order_number("00.123") == "00123"


def test_uploaded_row_requires_new_attached_status_and_seller_description() -> None:
    status = TextObservation("Outorgante/Cess Documento Anexado", 0.99, (10, 100, 200, 130))
    description = TextObservation("CERTIDÕES FISCAIS - MARIA SILVA", 0.98, (220, 100, 420, 130))

    assert verify_uploaded_row((status, description), "CERTIDÕES FISCAIS - MARIA SILVA", before_count=0)
    assert not verify_uploaded_row((status, description), "CERTIDÕES FISCAIS - JOÃO SOUZA", before_count=0)
    assert not verify_uploaded_row((status, description), "CERTIDÕES FISCAIS - MARIA SILVA", before_count=1)


def test_lookup_combo_selection_targets_its_popup_not_the_parent_dialog(monkeypatch) -> None:
    class Rect:
        def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
            self.left, self.top, self.right, self.bottom = left, top, right, bottom

    class Window:
        def __init__(self, rect: Rect) -> None:
            self._rect = rect

        def rectangle(self) -> Rect:
            return self._rect

    class Combo:
        def click_input(self) -> None:
            pass

    dialog = Window(Rect(800, 400, 1100, 600))
    popup = Window(Rect(850, 510, 1075, 690))
    combo = Combo()
    port = PywinautoTri7Port(recognizer=object())
    clicked_regions: list[tuple[int, int, int, int]] = []
    monkeypatch.setattr(port, "_wait_for", lambda _predicate, *, timeout: popup)
    monkeypatch.setattr(port, "_click_text", lambda _value, *, region: clicked_regions.append(region))
    monkeypatch.setattr(port, "_control_value", lambda _control: "Certidões Fiscais")

    port._choose_combo(combo, "Certidões Fiscais", dialog)

    assert clicked_regions == [(850, 510, 1075, 690)]


def test_document_form_selects_no_validity_with_combo_keyboard(monkeypatch) -> None:
    class Control:
        def __init__(self, value: str) -> None:
            self.value = value
            self.keys: list[str] = []

        def click_input(self) -> None:
            pass

        def type_keys(self, keys: str, **_kwargs: object) -> None:
            self.keys.append(keys)
            if keys == "^a":
                self.value = ""
            elif keys == "{END}{ENTER}":
                self.value = "Não"
            else:
                self.value = keys

        def window_text(self) -> str:
            return self.value

        def descendants(self) -> list[object]:
            return []

    class Form:
        def rectangle(self):
            return SimpleNamespace(left=0, top=0, right=500, bottom=350)

    description = Control("")
    validity = Control("Sim")
    port = PywinautoTri7Port(recognizer=object())
    port._document_form = Form()
    monkeypatch.setattr(
        port,
        "_controls",
        lambda _form, class_name: {
            "TcxDBTextEdit": [description],
            "TcxDBImageComboBox": [validity],
        }[class_name],
    )
    monkeypatch.setattr(port, "_click_text", lambda *_args, **_kwargs: None)

    port.fill_document_form("CERTIDÕES FISCAIS - MARIA SILVA", has_validity=False)

    assert validity.value == "Não"
    assert validity.keys == ["{END}{ENTER}"]


def test_new_ged_row_waits_for_category_then_row_before_attach(monkeypatch) -> None:
    frame = object()
    include = SimpleNamespace(click_input=lambda: None)
    confirm = SimpleNamespace(click_input=lambda: None)
    dialog = SimpleNamespace(is_visible=lambda: False)
    combos = [
        SimpleNamespace(top=10, rectangle=lambda: SimpleNamespace(left=0, top=10, right=10, bottom=20)),
        SimpleNamespace(top=30, rectangle=lambda: SimpleNamespace(left=0, top=30, right=10, bottom=40)),
    ]
    port = PywinautoTri7Port(recognizer=object())
    port._act = object()
    monkeypatch.setattr(
        port,
        "_controls",
        lambda control, class_name: [frame] if class_name == "TfmeGed20" else combos,
    )
    monkeypatch.setattr(
        port,
        "_named_controls",
        lambda control, _class_name, title: [include if title == "Incluir" else confirm]
        if title in {"Incluir", "Confirmar"}
        else [],
    )
    monkeypatch.setattr(port, "_window", lambda *_args, **_kwargs: dialog)
    monkeypatch.setattr(port, "_choose_combo", lambda *_args, **_kwargs: None)
    timeouts: list[float] = []
    row = TextObservation("Outorgante/Cess", 0.99, (100, 100, 250, 130))
    results = iter((dialog, True, True, row))

    def wait_for(_predicate, *, timeout):
        timeouts.append(timeout)
        return next(results)

    monkeypatch.setattr(port, "_wait_for", wait_for)
    monkeypatch.setattr(port, "_expand_ged_grid", lambda: None, raising=False)
    port._add_ged_item_row()

    assert timeouts == [12, 12, 6, 2]
    assert port._cached_pending_item_row is row


def test_cached_new_row_is_reused_without_another_grid_ocr(monkeypatch) -> None:
    row = TextObservation("Outorgante/Cess", 0.99, (100, 100, 250, 130))
    port = PywinautoTri7Port(recognizer=object())
    port._cached_pending_item_row = row
    monkeypatch.setattr(port, "_pending_item_row", lambda: pytest.fail("unexpected OCR scan"))

    assert port._consume_pending_item_row() is row
    assert port._cached_pending_item_row is None


def test_new_category_expands_grid_before_looking_for_its_row(monkeypatch) -> None:
    frame = object()
    state = {"expanded": False}
    include = SimpleNamespace(click_input=lambda: None)
    confirm = SimpleNamespace(click_input=lambda: None)
    expand = SimpleNamespace(click_input=lambda: state.__setitem__("expanded", True))
    dialog = SimpleNamespace(is_visible=lambda: False)
    combos = [
        SimpleNamespace(rectangle=lambda: SimpleNamespace(left=0, top=10, right=10, bottom=20)),
        SimpleNamespace(rectangle=lambda: SimpleNamespace(left=0, top=30, right=10, bottom=40)),
    ]
    row = TextObservation("Outorgante/Cess", 0.99, (100, 100, 250, 130))
    port = PywinautoTri7Port(recognizer=object())
    port._act = object()
    monkeypatch.setattr(
        port, "_controls",
        lambda _control, class_name: [frame] if class_name == "TfmeGed20" else combos,
    )
    monkeypatch.setattr(
        port, "_named_controls",
        lambda _control, _class_name, title: {
            "Incluir": [include], "Confirmar": [confirm], "Expandir Grid": [expand],
        }.get(title, []),
    )
    monkeypatch.setattr(port, "_window", lambda *_args, **_kwargs: dialog)
    monkeypatch.setattr(port, "_choose_combo", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(port, "_category_present", lambda: True)
    monkeypatch.setattr(port, "_wait_for", lambda predicate, *, timeout: predicate())
    monkeypatch.setattr(port, "_pending_item_row", lambda: row if state["expanded"] else None)

    port._add_ged_item_row()

    assert port._cached_pending_item_row is row


def test_uncached_row_expands_grid_before_scanning(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    row = TextObservation("Outorgante/Cess", 0.99, (100, 100, 250, 130))
    state = {"expanded": False}
    monkeypatch.setattr(port, "_expand_ged_grid", lambda: state.__setitem__("expanded", True), raising=False)
    monkeypatch.setattr(port, "_pending_item_row", lambda: row if state["expanded"] else None)

    assert port._consume_pending_item_row() is row


def test_uncached_row_waits_for_grid_to_redraw_after_expanding(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    row = TextObservation("Outorgante/Cess", 0.99, (100, 100, 250, 130))
    calls: list[str] = []
    monkeypatch.setattr(port, "_expand_ged_grid", lambda: calls.append("expand"))
    monkeypatch.setattr(port, "_pending_item_row", lambda: calls.append("scan") or (row if calls.count("scan") == 2 else None))

    assert port._consume_pending_item_row() is row
    assert calls == ["expand", "scan", "scan"]


def test_pending_row_ignores_another_expanded_category(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    observations = (
        TextObservation("Categoria: Certidões Fiscais", 0.99, (166, 330, 340, 348)),
        TextObservation("Categoria: Conversão", 0.99, (166, 350, 310, 368)),
        TextObservation("Outorgante/Cess", 0.99, (166, 370, 310, 388)),
    )
    monkeypatch.setattr(port, "_grid_rectangle", lambda: (149, 293, 800, 600))
    monkeypatch.setattr(port, "_observations", lambda **_kwargs: observations)

    assert port._pending_item_row() is None


def test_pending_row_is_selected_only_under_tax_certificate_category(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    own_row = TextObservation("Outorgante/Cess", 0.99, (166, 351, 310, 369))
    observations = (
        TextObservation("Categoria: Certidões Fiscais", 0.99, (166, 330, 340, 348)),
        own_row,
        TextObservation("Categoria: Conversão", 0.99, (166, 371, 310, 389)),
        TextObservation("Outorgante/Cess", 0.99, (166, 391, 310, 409)),
    )
    monkeypatch.setattr(port, "_grid_rectangle", lambda: (149, 293, 800, 600))
    monkeypatch.setattr(port, "_observations", lambda **_kwargs: observations)

    assert port._pending_item_row() is own_row


def test_begin_import_reuses_the_scan_that_found_its_row(monkeypatch, tmp_path) -> None:
    pdf = tmp_path / "consolidado.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    grid = (100, 100, 1000, 500)
    row = TextObservation("Outorgante/Cess", 0.99, (120, 190, 270, 210))
    observations = (
        TextObservation("Anexar", 0.99, (500, 140, 560, 160)),
        TextObservation("Categoria: Certidões Fiscais", 0.99, (120, 170, 350, 188)),
        row,
    )
    port = PywinautoTri7Port(recognizer=object())
    port._act = object()
    monkeypatch.setattr(port, "_is_ged_page", lambda _act: True)
    monkeypatch.setattr(port, "_grid_rectangle", lambda: grid)
    scans: list[str] = []

    def scan(*, region):
        scans.append("scan")
        if len(scans) > 1:
            pytest.fail("the same GED grid was scanned again before clicking Anexar")
        return observations

    monkeypatch.setattr(port, "_observations", scan)
    assert port._pending_item_row() is row
    port._cached_pending_item_row = row
    monkeypatch.setattr(port, "_click_in_grid", lambda x, y: clicks.append((x, y)))
    monkeypatch.setattr(port, "_choose_import_mode", lambda: None)
    filename = SimpleNamespace(set_edit_text=lambda _text: None, window_text=lambda: str(pdf))
    port._app = SimpleNamespace(window=lambda **_kwargs: SimpleNamespace(child_window=lambda **_kwargs: filename))
    open_button = SimpleNamespace(window_text=lambda: "Abrir", is_enabled=lambda: True, click_input=lambda: None)
    monkeypatch.setattr(port, "_controls", lambda _control, _class_name: [open_button])
    file_dialog = SimpleNamespace(handle=123)
    form = object()
    answers = iter((file_dialog, True, form))
    monkeypatch.setattr(port, "_wait_for", lambda _predicate, *, timeout: next(answers))
    clicks: list[tuple[int, int]] = []

    port.begin_import(pdf)

    assert scans == ["scan"]
    assert clicks == [(515, 200)]
    assert port._document_form is form


def test_attach_rescans_if_the_grid_moved(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    old = (100, 100, 1000, 500)
    current = (120, 100, 1020, 500)
    header = TextObservation("Anexar", 0.99, (500, 140, 560, 160))
    stale = (header,)
    fresh = (TextObservation("Anexar", 0.99, (520, 140, 580, 160)),)
    port._pending_grid_snapshot = (old, stale)
    monkeypatch.setattr(port, "_observations", lambda *, region: fresh)

    assert port._attachment_observations(current) is fresh
    assert port._pending_grid_snapshot is None


def test_attach_rescans_if_the_header_was_not_read(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    grid = (100, 100, 1000, 500)
    stale = (TextObservation("Categoria: Certidões Fiscais", 0.99, (120, 170, 350, 188)),)
    fresh = (TextObservation("Anexar", 0.99, (500, 140, 560, 160)),)
    port._pending_grid_snapshot = (grid, stale)
    monkeypatch.setattr(port, "_observations", lambda *, region: fresh)

    assert port._attachment_observations(grid) is fresh
    assert port._pending_grid_snapshot is None


def test_category_creation_does_not_repeat_ocr_after_new_row_is_confirmed(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    port._act = object()
    monkeypatch.setattr(port, "_is_ged_page", lambda _act: True)
    checks: list[str] = []
    monkeypatch.setattr(port, "_category_present", lambda: checks.append("check") or False)
    monkeypatch.setattr(port, "_add_ged_item_row", lambda: checks.append("add"))

    port.ensure_tax_certificate_category()

    assert checks == ["check", "add"]


def test_category_check_reads_only_the_left_side_of_the_ged_grid(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    port._act = object()
    grid = (100, 100, 1900, 800)
    captured: list[tuple[int, int, int, int]] = []
    monkeypatch.setattr(port, "_is_ged_page", lambda _act: True)
    monkeypatch.setattr(port, "_grid_rectangle", lambda: grid)
    monkeypatch.setattr(
        port, "_observations",
        lambda *, region: captured.append(region) or (
            TextObservation("Categoria: Certidões Fiscais", 0.99, (120, 180, 350, 200)),
        ),
    )

    assert port._category_present()
    assert len(captured) == 1
    assert captured[0][0] == grid[0]
    assert captured[0][1] == grid[1]
    assert captured[0][3] == grid[3]
    assert grid[0] + 450 <= captured[0][2] < grid[2]


def test_category_check_confirms_absence_in_the_full_grid(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    port._act = object()
    grid = (100, 100, 1900, 800)
    captured: list[tuple[int, int, int, int]] = []
    category = TextObservation("Categoria: Certidões Fiscais", 0.99, (650, 180, 900, 200))
    monkeypatch.setattr(port, "_is_ged_page", lambda _act: True)
    monkeypatch.setattr(port, "_grid_rectangle", lambda: grid)
    monkeypatch.setattr(
        port, "_observations",
        lambda *, region: captured.append(region) or ((category,) if region == grid else ()),
    )

    assert port._category_present()
    assert len(captured) == 2
    assert captured[0][2] < grid[2]
    assert captured[1] == grid


def test_attached_row_count_reuses_a_provided_grid_snapshot(monkeypatch) -> None:
    port = PywinautoTri7Port(recognizer=object())
    port._act = object()
    grid = (0, 0, 500, 500)
    observations = (
        TextObservation("Outorgante/Cess Documento Anexado", 0.99, (20, 20, 200, 50)),
        TextObservation("Outorgante/Cess Documento Anexado", 0.99, (600, 20, 800, 50)),
    )
    monkeypatch.setattr(port, "_grid_rectangle", lambda: pytest.fail("unexpected grid lookup"))
    monkeypatch.setattr(port, "_observations", lambda **_kwargs: pytest.fail("unexpected OCR scan"))

    assert port._attached_row_count(observations=observations, grid=grid) == 1


def test_control_search_waits_for_native_button_after_opening_menu(monkeypatch):
    port = PywinautoTri7Port(recognizer=object())
    actions = []
    button = SimpleNamespace(click_input=lambda: actions.append("Controle"))
    monkeypatch.setattr(port, "_control_search_button", lambda: None)
    monkeypatch.setattr(port, "_controls", lambda *_: [])
    monkeypatch.setattr(port, "_region", lambda *_: (0, 20, 600, 90))
    monkeypatch.setattr(port, "_click_text", lambda text, **_: actions.append(text))
    monkeypatch.setattr(port, "_wait_for", lambda predicate, **_: button)
    port._open_control_search()
    assert actions == ["Movimentação", "Controle"]


def test_collapsed_toolbar_child_is_not_clickable_despite_visible_flag():
    class Control:
        def __init__(self, handle, bounds, parent=None):
            self.handle, self.bounds, self._parent = handle, bounds, parent

        def rectangle(self):
            return SimpleNamespace(**dict(zip(("left", "top", "right", "bottom"), self.bounds)))

        def parent(self):
            return self._parent

        def is_visible(self):
            return True

    port = PywinautoTri7Port(recognizer=object())
    port._main = Control(1, (0, 0, 1920, 1080))
    toolbar = Control(2, (7, 79, 182, 79), port._main)
    button = Control(3, (9, 81, 66, 128), toolbar)
    assert not port._control_is_exposed(button)
    toolbar.bounds = (7, 79, 182, 150)
    assert port._control_is_exposed(button)


def test_already_expanded_menu_is_not_toggled_closed(monkeypatch):
    port = PywinautoTri7Port(recognizer=object())
    clicks = []
    button = SimpleNamespace(click_input=lambda: clicks.append("Controle"))
    monkeypatch.setattr(port, "_control_search_button", lambda: button)
    monkeypatch.setattr(port, "_click_text", lambda *_args, **_kwargs: clicks.append("unexpected menu toggle"))
    port._open_control_search()
    assert clicks == ["Controle"]


def test_order_field_waits_for_delayed_native_value_before_search(monkeypatch):
    port = PywinautoTri7Port(recognizer=object())
    values = iter(["", "", "20266"])
    editor = SimpleNamespace(window_text=lambda: next(values))
    field = SimpleNamespace(window_text=lambda: "")

    def poll(predicate, *, timeout):
        assert timeout == 2
        return next((True for _ in range(3) if predicate()), None)

    monkeypatch.setattr(port, "_wait_for", poll)
    monkeypatch.setattr(port, "_exact_text_observation", lambda *_args, **_kwargs: None)
    assert port._order_field_matches(field, editor, "20266")


def test_order_field_accepts_visible_exact_number_when_native_value_lags(monkeypatch):
    port = PywinautoTri7Port(recognizer=object())
    editor = SimpleNamespace(window_text=lambda: "")
    field = SimpleNamespace(
        window_text=lambda: "",
        rectangle=lambda: SimpleNamespace(left=150, top=333, right=207, bottom=356),
    )
    monkeypatch.setattr(port, "_wait_for", lambda *_args, **_kwargs: None)
    observed = []
    monkeypatch.setattr(port, "_exact_text_observation", lambda text, *, region: observed.append((text, region)) or object())
    assert port._order_field_matches(field, editor, "20266")
    assert observed == [("20266", (150, 333, 207, 356))]


def test_order_field_rejects_wrong_native_and_visible_numbers(monkeypatch):
    port = PywinautoTri7Port(recognizer=object())
    editor = SimpleNamespace(window_text=lambda: "20267")
    field = SimpleNamespace(
        window_text=lambda: "20267",
        rectangle=lambda: SimpleNamespace(left=150, top=333, right=207, bottom=356),
    )
    monkeypatch.setattr(port, "_wait_for", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(port, "_exact_text_observation", lambda *_args, **_kwargs: None)
    assert not port._order_field_matches(field, editor, "20266")


def test_grid_click_refuses_toolbar_under_target_point(monkeypatch):
    import win32gui

    port = PywinautoTri7Port(recognizer=object())
    clicks = []
    grid = SimpleNamespace(
        handle=77,
        rectangle=lambda: SimpleNamespace(left=149, top=397, right=1919, bottom=1012),
        double_click_input=lambda **kwargs: clicks.append(kwargs),
    )
    monkeypatch.setattr(port, "_grid_control", lambda: grid)
    monkeypatch.setattr(port, "_assert_foreground", lambda: None)
    monkeypatch.setattr(win32gui, "WindowFromPoint", lambda _point: 12)
    monkeypatch.setattr(win32gui, "IsChild", lambda _parent, _child: False)

    with pytest.raises(GedAutomationError, match="Outro controle cobre"):
        port._click_in_grid(573, 442, double=True)

    assert clicks == []


def test_ocr_crops_before_recognition_and_restores_screen_coordinates(monkeypatch):
    from PIL import Image, ImageGrab

    calls = []
    monkeypatch.setattr(ImageGrab, "grab", lambda **kwargs: calls.append(kwargs) or Image.new("RGB", (132, 82)))
    recognizer = SimpleNamespace(recognize=lambda image: (TextObservation("GED", .99, (16, 16, 56, 36)),))
    port = PywinautoTri7Port(recognizer=recognizer)
    port._main = object()
    result = port._observations(region=(100, 200, 200, 250))
    assert calls == [{"bbox": (84, 184, 216, 266), "all_screens": True}]
    assert result[0].bounds == (100, 200, 140, 220)


def test_click_text_waits_for_delayed_render_without_repeating_click(monkeypatch):
    port = PywinautoTri7Port(recognizer=object())
    frames = iter([(), (TextObservation("GED", .99, (10, 10, 50, 30)),)])
    clicks = []
    monkeypatch.setattr(port, "_observations", lambda **_: next(frames))
    monkeypatch.setattr(port, "_click_point", lambda x, y: clicks.append((x, y)))
    port._click_text("GED", region=(0, 0, 100, 60))
    assert clicks == [(30, 20)]


def test_missing_category_returns_false_instead_of_aborting_creation(monkeypatch):
    port = PywinautoTri7Port(recognizer=object())
    port._act = object()
    monkeypatch.setattr(port, "_is_ged_page", lambda _: True)
    monkeypatch.setattr(port, "_grid_rectangle", lambda: (0, 0, 500, 500))
    monkeypatch.setattr(port, "_observations", lambda **_: ())
    assert not port._category_present()
