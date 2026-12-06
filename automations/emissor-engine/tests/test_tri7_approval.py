from __future__ import annotations

import pytest

from certidoes_app.tri7_approval import (
    approval_candidates,
    approval_check_point,
    api_approval_timestamp,
    row_timestamp,
    horizontal_scroll_arrow,
)
from certidoes_app.tri7_ocr import OcrTargetNotFound, TextObservation


def observation(text, bounds):
    return TextObservation(text, .99, bounds)


@pytest.mark.parametrize("scale,offset", [(1, (0, 0)), (1.5, (180, 80)), (.8, (-900, 210))])
def test_check_is_left_button_in_exact_approve_column_at_any_origin(scale, offset):
    def box(bounds):
        return tuple(round(value * scale + offset[index % 2]) for index, value in enumerate(bounds))
    headers = tuple(observation(text, box(bounds)) for text, bounds in (
        ("Anexar", (185, 82, 231, 98)), ("Aprovar", (238, 82, 290, 98)),
        ("Reprovar", (300, 82, 358, 98)),
    ))
    x, y = approval_check_point(headers, round(128 * scale + offset[1]))
    assert round(240 * scale + offset[0]) <= x <= round(253 * scale + offset[0])
    assert y == round(128 * scale + offset[1])


def test_reprovar_is_never_accepted_as_aprovar():
    with pytest.raises(OcrTargetNotFound):
        approval_check_point((observation("Reprovar", (300, 82, 358, 98)),), 128)


def test_candidate_requires_seller_prefix_inside_tax_category_description_column():
    observations = (
        observation("Descrição", (488, 82, 552, 98)),
        observation("Categoria: Certidões Fiscais", (10, 102, 230, 116)),
        observation("CERTIDÕES FISCAIS - CARLOS AUGUSTO", (490, 119, 730, 135)),
        observation("CERTIDÕES FISCAIS - JOÃO FLORENCIO", (490, 141, 730, 157)),
        observation("Categoria: Conversão", (10, 165, 230, 180)),
        observation("CERTIDÕES FISCAIS - CARLOS AUGUSTO", (490, 183, 730, 199)),
    )
    rows = approval_candidates(observations, "CERTIDÕES FISCAIS - CARLOS AUGUSTO DE OLIVEIRA", (0, 60, 800, 400))
    assert rows == (observations[2],)


def test_timestamp_is_read_only_from_the_same_document_row():
    row = observation("Documento Anexado", (120, 119, 240, 135))
    texts = (
        row, observation("06/10/2026 10:37:16", (245, 119, 375, 135)),
        observation("06/10/2026 10:35:10", (245, 141, 375, 157)),
    )
    assert row_timestamp(texts, row) == "20261006103716"


def test_api_timestamp_matches_the_tri7_grid_identity_format():
    assert api_approval_timestamp("2026-10-08T10:00:00") == "20261008100000"


def test_api_timestamp_rejects_values_that_cannot_identify_an_approval_row():
    with pytest.raises(ValueError, match="data e hora"):
        api_approval_timestamp("não informado")


@pytest.mark.parametrize("scale", [1, 1.5])
def test_scroll_arrow_is_found_from_scrollbar_borders_not_screen_coordinates(scale):
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (round(900 * scale), round(416 * scale) + 1), "#eeeeee")
    draw = ImageDraw.Draw(image)
    def rect(box):
        return tuple(round(value * scale) for value in box)
    draw.rectangle(rect((180, 398, 780, 416)), outline="black")
    draw.rectangle(rect((180, 398, 198, 416)), outline="black")
    draw.rectangle(rect((878, 398, 896, 416)), outline="black")
    for direction, expected_x in (("left", 189), ("right", 887)):
        x, y = horizontal_scroll_arrow(image, direction)
        assert abs(x - round(expected_x * scale)) <= 2
        assert abs(y - round(407 * scale)) <= 2


def test_approval_accepts_only_specific_question_then_success_then_ok(monkeypatch):
    from types import SimpleNamespace
    from certidoes_app.tri7_automation import PywinautoTri7Port
    actions = []
    visible = {"question": True, "success": True}
    def control(text):
        return SimpleNamespace(window_text=lambda: text, is_visible=lambda: True, is_enabled=lambda: True)
    yes, ok = control("&Sim"), control("OK")
    question = SimpleNamespace(descendants=lambda: [control("Tem certeza que deseja aprovar o vínculo de documento?"), yes],
                               is_visible=lambda: visible["question"])
    success = SimpleNamespace(window_text=lambda: "Informação", descendants=lambda: [control("Aprovado com sucesso."), ok],
                              is_visible=lambda: visible["success"])
    port = PywinautoTri7Port(recognizer=object())
    port._act = object()
    port._approval_timestamps["CERTIDOES FISCAIS MARIA SILVA"] = "20261006103716"
    monkeypatch.setattr(port, "_is_ged_page", lambda _: True)
    monkeypatch.setattr(port, "_approval_button_for_document", lambda *_: (248, 128))
    monkeypatch.setattr(port, "_click_in_grid", lambda x, y: actions.append(("check", x, y)))
    monkeypatch.setattr(port, "_question_dialog", lambda: question)
    monkeypatch.setattr(port, "_windows", lambda _: [success])
    def click(button):
        if button is yes:
            actions.append("Sim"); visible["question"] = False
        elif button is ok:
            actions.append("OK"); visible["success"] = False
    monkeypatch.setattr(port, "_click_control", click)
    assert port.approve_document("CERTIDÕES FISCAIS - MARIA SILVA")
    assert actions == [("check", 248, 128), "Sim", "OK"]


def test_rejection_or_deletion_question_never_receives_yes(monkeypatch):
    from types import SimpleNamespace
    from certidoes_app.tri7_automation import PywinautoTri7Port, GedAutomationError
    port = PywinautoTri7Port(recognizer=object())
    dialog = SimpleNamespace(descendants=lambda: [SimpleNamespace(window_text=lambda: "Deseja reprovar o vínculo de documento?")])
    monkeypatch.setattr(port, "_rectangle", lambda _: (0, 0, 500, 200))
    monkeypatch.setattr(port, "_observations", lambda **_: (observation("Deseja excluir o documento?", (10, 10, 200, 40)),))
    monkeypatch.setattr(port, "_click_control", lambda _: pytest.fail("unexpected confirmation"))
    with pytest.raises(GedAutomationError, match="pergunta diferente"):
        port._require_dialog_message(dialog, "Tem certeza que deseja aprovar o vínculo de documento?")


def test_old_document_timestamp_cannot_open_or_approve_its_row(monkeypatch):
    from certidoes_app.tri7_automation import PywinautoTri7Port
    port = PywinautoTri7Port(recognizer=object())
    row = observation("CERTIDÕES FISCAIS - MARIA SILVA", (490, 119, 730, 135))
    grid = (0, 0, 900, 400)
    monkeypatch.setattr(port, "_approval_snapshot", lambda _: (grid, (observation("01/10/2026 10:37:16", (245, 119, 375, 135)),), ()))
    monkeypatch.setattr(port, "_click_in_grid", lambda *_: pytest.fail("old document clicked"))
    assert not port._approval_identity_matches(row, "CERTIDÕES FISCAIS - MARIA SILVA", "20261006103716", grid)


def test_full_native_description_must_match_and_reading_always_cancels_form(monkeypatch):
    from types import SimpleNamespace
    from certidoes_app.tri7_automation import PywinautoTri7Port
    port = PywinautoTri7Port(recognizer=object())
    row = observation("CERTIDÕES FISCAIS - MARIA", (490, 119, 730, 135))
    grid = (0, 0, 900, 400)
    snapshots = iter((
        (grid, (observation("06/10/2026 10:37:16", (245, 119, 375, 135)),), ()),
        (grid, (), (observation("Alterar", (780, 82, 830, 98)), observation("Revisar", (840, 82, 890, 98)))),
    ))
    monkeypatch.setattr(port, "_approval_snapshot", lambda _: next(snapshots))
    actions = []
    monkeypatch.setattr(port, "_click_in_grid", lambda *_: actions.append("open details"))
    form = SimpleNamespace(is_visible=lambda: False)
    monkeypatch.setattr(port, "_window", lambda _: form)
    monkeypatch.setattr(port, "_controls", lambda *_: [object()])
    monkeypatch.setattr(port, "_control_value", lambda _: "CERTIDÕES FISCAIS - MARIA COSTA")
    monkeypatch.setattr(port, "_named_controls", lambda *_: [object()])
    monkeypatch.setattr(port, "_click_control", lambda _: actions.append("cancel details"))
    assert not port._approval_identity_matches(row, "CERTIDÕES FISCAIS - MARIA SILVA", "20261006103716", grid)
    assert actions == ["open details", "cancel details"]


def test_registration_remembers_timestamp_of_new_attachment_not_preexisting_row():
    from certidoes_app.tri7_automation import PywinautoTri7Port
    port = PywinautoTri7Port(recognizer=object())
    port._before_attached_count = 1
    observations = (
        observation("Outorgante/Cess Documento Anexado 01/10/2026 10:37:16", (10, 100, 500, 120)),
        observation("Outorgante/Cess Documento Anexado 06/10/2026 10:40:10", (10, 122, 500, 142)),
    )
    port._remember_approval_document("CERTIDÕES FISCAIS - MARIA SILVA", observations)
    assert port._approval_timestamps == {"CERTIDOES FISCAIS MARIA SILVA": "20261006104010"}


def test_candidate_can_overlap_category_border_and_have_misread_clipped_last_glyph():
    observations = (
        observation("Descrição", (490, 18, 552, 37)),
        observation("Categoria: Certidões Fiscais", (10, 37, 230, 55)),
        observation("CERTIDÕES FISCAIS - JOÃO FLORENCIO NETC", (490, 54, 730, 72)),
    )
    assert approval_candidates(observations, "CERTIDÕES FISCAIS - JOÃO FLORENCIO NETO", (0, 0, 800, 400)) == (observations[2],)


def test_negative_information_cannot_be_mistaken_for_approval_success(monkeypatch):
    from types import SimpleNamespace
    from certidoes_app.tri7_automation import PywinautoTri7Port
    port = PywinautoTri7Port(recognizer=object())
    dialog = SimpleNamespace(window_text=lambda: "Informação", descendants=lambda: [
        SimpleNamespace(window_text=lambda: "Não aprovado com sucesso."),
        SimpleNamespace(window_text=lambda: "OK"),
    ])
    monkeypatch.setattr(port, "_windows", lambda _: [dialog])
    assert port._approval_success_dialog() is None
