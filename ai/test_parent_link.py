"""Hỏi phụ huynh lần đầu bật robot: có/không theo dõi trên điện thoại (ai/ui/parent_link.py)."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ui.parent_link import (  # noqa: E402
    CHOICE_NO, CHOICE_YES, ParentLinkSetup, add_later_button, hit, is_reconnect_request,
    later_button, parse_yes_no, question_buttons, render_question_screen,
)

PAIRING = {"code": "AB12CD34", "url": "http://192.168.1.10:5173/ghep-robot?ma=AB12CD34"}


@pytest.mark.parametrize("text, expected", [
    ("Có", CHOICE_YES), ("có nha", CHOICE_YES), ("Dạ có", CHOICE_YES), ("đồng ý", CHOICE_YES),
    ("Muốn", CHOICE_YES), ("ok", CHOICE_YES),
    ("Không", CHOICE_NO), ("không có đâu", CHOICE_NO), ("thôi", CHOICE_NO), ("để sau", CHOICE_NO),
    ("bỏ qua", CHOICE_NO), ("hong", CHOICE_NO),
    ("Cô ơi", None), ("cô Lan ơi", None), ("con chào cô", None), ("", None), (None, None),
    ("Cô ơi bài này con không hiểu phép cộng có nhớ làm sao hết á cô", None),
])
def test_parse_yes_no(text, expected):
    assert parse_yes_no(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("kết nối ba mẹ", True), ("Kết nối với bố mẹ", True), ("ghép điện thoại", True),
    ("hiện mã QR", True), ("cho xem lại mã ghép", True),
    ("kết nối", False), ("con học toán", False), ("", False),
])
def test_reconnect_request(text, expected):
    assert is_reconnect_request(text) is expected


def test_screen_flow_and_choice_is_saved(tmp_path):
    path = tmp_path / "setup.json"
    setup = ParentLinkSetup(str(path))
    # Robot đã ghép (không có pairing) hoặc chưa kết nối được backend: không bao giờ hỏi.
    assert setup.screen(None) == "face"
    # Chưa ghép, chưa trả lời: hỏi.
    assert setup.screen(PAIRING) == "question"
    setup.set_choice(CHOICE_NO)
    assert setup.screen(PAIRING) == "face"
    assert json.loads(path.read_text(encoding="utf-8")) == {"parent_link": "no"}
    # Bật lại robot: nhớ lựa chọn, không hỏi nữa.
    assert ParentLinkSetup(str(path)).screen(PAIRING) == "face"
    # Đổi ý ("kết nối ba mẹ"): hiện QR; ghép xong thì về mặt robot.
    setup.set_choice(CHOICE_YES)
    assert ParentLinkSetup(str(path)).screen(PAIRING) == "pairing"
    assert setup.screen(None) == "face"


def test_bad_or_missing_setup_file_asks_again(tmp_path):
    path = tmp_path / "setup.json"
    path.write_text("{hỏng", encoding="utf-8")
    assert ParentLinkSetup(str(path)).choice is None
    path.write_text(json.dumps({"parent_link": "maybe"}), encoding="utf-8")
    assert ParentLinkSetup(str(path)).choice is None
    with pytest.raises(ValueError):
        ParentLinkSetup(str(path)).set_choice("maybe")


def test_setup_file_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_SETUP_FILE", str(tmp_path / "x.json"))
    assert ParentLinkSetup().path == str(tmp_path / "x.json")


def test_screens_fit_robot_display_and_buttons_are_touchable():
    img = render_question_screen()
    assert img.shape == (480, 800, 3)
    buttons = question_buttons()
    yes, no = buttons[CHOICE_YES], buttons[CHOICE_NO]
    for x1, y1, x2, y2 in (yes, no):
        assert 0 <= x1 < x2 <= 800 and 0 <= y1 < y2 <= 480
        assert x2 - x1 >= 200 and y2 - y1 >= 100  # đủ to để ngón tay chạm
    assert yes[2] < no[0]  # không chồng nhau
    assert hit(yes, (yes[0] + yes[2]) // 2, (yes[1] + yes[3]) // 2)
    assert not hit(yes, (no[0] + no[2]) // 2, (no[1] + no[3]) // 2)
    later = later_button()
    assert later[2] <= 800 and later[3] <= 480
    from utils.pairing_screen import render_pairing_screen
    assert add_later_button(render_pairing_screen(PAIRING)).shape == (480, 800, 3)


def test_monitor_wiring():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main_monitor.py")
    with open(path, encoding="utf-8") as f:
        src = f.read().replace("\r\n", "\n")
    # Escalation (D6) vẫn xử lý trước câu trả lời có/không.
    assert src.index('if check_escalation(question)["needs_escalation"]:') < src.index(
        "elif _handle_parent_link_text(question):")
    assert 'cv2.setMouseCallback("Mat Robot", _on_face_click)' in src
    assert 'setup_screen in ("question", "wifi")' in src  # không nhắc uống nước... khi đang hỏi phụ huynh
    assert "_show_face_image(render_question_screen())" in src


def test_unpaired_robot_sends_nothing_when_local_only(monkeypatch):
    from clients import backend_client
    calls = []
    monkeypatch.setattr(backend_client.requests, "post", lambda *a, **k: calls.append(a) or None)
    pub = backend_client.BackendEventPublisher(robot_token="", auto_claim=False)
    pub.local_only = True
    assert pub.sending_blocked
    assert pub.send_posture_alert(["Gập cổ"], 12.0, {"neck": 30, "shoulder": 2}) is False
    assert pub.send_escalation() is False
    assert pub.send_llm_log("followup", "câu hỏi", {"answer": "x", "status": "ok"}, 100) is False
    assert pub.send_parent_report({}, "tóm tắt") is False
    assert calls == []
    # Đã ghép (có token): gửi bình thường.
    paired = backend_client.BackendEventPublisher(robot_token="tok", auto_claim=False)
    paired.local_only = True
    assert not paired.sending_blocked


def test_robot_mode_blocks_sending_until_paired():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main_monitor.py")
    with open(path, encoding="utf-8") as f:
        assert "publisher.local_only = bool(pi_auto)" in f.read()
