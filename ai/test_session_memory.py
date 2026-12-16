"""
test_session_memory.py — Kiểm thử bộ nhớ hội thoại theo phiên (issue #21, phần AI).

Không cần API key, không cần mạng: Gemini và backend đều được giả lập.
Chạy:  python test_session_memory.py
"""

import copy
import os
import sys

import cv2
import numpy as np
import requests

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, CURRENT_DIR)

from clients import llm_client  # noqa: E402
from clients.backend_client import BackendEventPublisher  # noqa: E402
from clients.llm_client import (  # noqa: E402
    SESSION_ID_RE,
    PageTutorClient,
    new_session_id,
)
from utils.page_signature import page_signature, pages_differ  # noqa: E402

GEMINI_OK = {
    "candidates": [{"content": {"parts": [{"text": "Con thử đếm xem có mấy quả táo trước nhé!"}]}}],
    "usageMetadata": {"promptTokenCount": 420, "candidatesTokenCount": 35, "thoughtsTokenCount": 15,
                      "promptTokensDetails": [{"modality": "TEXT", "tokenCount": 162},
                                              {"modality": "IMAGE", "tokenCount": 258}]},
}


class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakePost:
    """Thay requests.post: trả lần lượt các phản hồi cho sẵn và ghi lại mọi request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, json=None, headers=None, timeout=None):
        # Sao chép payload: code thật có thể sửa dict sau khi gửi (vd. bỏ session_id khi gặp 422)
        self.calls.append({"url": url, "json": copy.deepcopy(json), "headers": headers or {}})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_tutor(key="test-key"):
    os.environ.pop("GEMINI_API_KEY", None)
    tutor = PageTutorClient("Bạn là gia sư.")
    tutor.api_key = key
    return tutor


def ok_posts(count):
    return FakePost(*(FakeResponse(200, GEMINI_OK) for _ in range(count)))


# ──────────────────────────────────────────────
# 1. Mã phiên
# ──────────────────────────────────────────────

def test_session_id_format_is_safe():
    ids = {new_session_id() for _ in range(200)}
    assert len(ids) == 200, "Mã phiên phải ngẫu nhiên, không trùng"
    for sid in ids:
        assert SESSION_ID_RE.fullmatch(sid), f"Mã phiên sai định dạng: {sid}"
        assert len(sid) <= 64, f"Mã phiên quá 64 ký tự: {sid}"
        assert sid.startswith("sess_"), sid


def test_new_tutor_has_session_id_and_zero_turns():
    tutor = make_tutor()
    assert SESSION_ID_RE.fullmatch(tutor.session_id), tutor.session_id
    assert tutor.turns == 0 and len(tutor.history) == 0


# ──────────────────────────────────────────────
# 2. Phiên mới: xoá ngữ cảnh
# ──────────────────────────────────────────────

def test_start_new_session_clears_history_and_changes_id():
    llm_client.requests.post = ok_posts(2)
    tutor = make_tutor()
    first_id = tutor.session_id
    assert tutor.ask_page(b"page-1", "Cau 1")["status"] == "ok"
    assert tutor.ask_page(b"page-2", "Cau 2")["status"] == "ok"
    assert tutor.turns == 2

    new_id = tutor.start_new_session(reason="manual")
    assert new_id != first_id, "Bấm 'n' phải sinh mã phiên mới"
    assert tutor.session_id == new_id
    assert tutor.turns == 0 and len(tutor.history) == 0, "Phiên mới phải xoá sạch ngữ cảnh cũ"
    assert tutor.last_reset_reason == "manual"


def test_two_sessions_do_not_leak_context():
    fake = ok_posts(3)
    llm_client.requests.post = fake
    tutor = make_tutor()
    tutor.ask_page(b"page-A1", "Bai toan 35 + 19")
    tutor.ask_page(b"page-A2", "roi sao nua robot")

    tutor.start_new_session(reason="manual")
    tutor.ask_page(b"page-B1", "Bai moi 12 x 3")

    contents = fake.calls[-1]["json"]["contents"]
    assert len(contents) == 1, f"Phiên mới không được gửi lịch sử phiên cũ: {len(contents)} lượt"
    texts = [p.get("text", "") for p in contents[0]["parts"] if isinstance(p, dict)]
    assert not any("35 + 19" in t for t in texts), "Lịch sử phiên cũ bị rò sang phiên mới"


# ──────────────────────────────────────────────
# 3. Tự cắt phiên khi nghỉ quá lâu (>10 phút)
# ──────────────────────────────────────────────

def test_idle_over_ten_minutes_starts_new_session():
    fake = ok_posts(2)
    llm_client.requests.post = fake
    tutor = make_tutor()
    old_id = tutor.session_id
    tutor.ask_page(b"page-1", "Cau 1")
    assert tutor.turns == 1

    # Giả lập bé nghỉ 601 giây (> 10 phút theo issue #21)
    tutor._last_activity -= 601
    assert tutor.session_expired() is True
    tutor.ask_page(b"page-2", "Cau 2")

    assert tutor.session_id != old_id, "Nghỉ quá 10 phút phải mở phiên mới"
    assert tutor.last_reset_reason == "idle"
    contents = fake.calls[-1]["json"]["contents"]
    assert len(contents) == 1, "Sau khi hết phiên, không được gửi ngữ cảnh cũ"


def test_active_session_does_not_expire_before_ten_minutes():
    llm_client.requests.post = ok_posts(2)
    tutor = make_tutor()
    tutor.ask_page(b"page-1", "Cau 1")
    tutor._last_activity -= 60  # mới nghỉ 1 phút
    assert tutor.session_expired() is False
    sid = tutor.session_id
    tutor.ask_page(b"page-2", "Cau 2")
    assert tutor.session_id == sid and tutor.turns == 2


# ──────────────────────────────────────────────
# 4. Giữ đúng 5 lượt gần nhất, không giữ ảnh
# ──────────────────────────────────────────────

def test_keeps_last_five_turns_only_text():
    fake = ok_posts(7)
    llm_client.requests.post = fake
    tutor = make_tutor()
    for i in range(7):
        assert tutor.ask_page(f"page-{i}".encode(), f"Cau {i}")["status"] == "ok"

    assert tutor.turns == 5, f"Chỉ giữ 5 lượt, đang giữ {tutor.turns}"
    contents = fake.calls[-1]["json"]["contents"]
    assert len(contents) == 11, f"5 lượt cũ (10) + lượt mới (1), đang {len(contents)}"
    assert all("inlineData" not in part for turn in contents[:-1] for part in turn["parts"]), \
        "Lịch sử chỉ được giữ chữ, không giữ ảnh cũ (Q10)"
    assert [t["parts"][0]["text"] for t in contents[:-1:2]] == [f"Cau {i}" for i in range(1, 6)]


def test_failed_turn_is_not_added_to_history():
    llm_client.requests.post = FakePost(FakeResponse(400, {"error": "bad"}))
    tutor = make_tutor()
    assert tutor.ask_page(b"page-1", "Cau loi")["status"] == "error"
    assert tutor.turns == 0, "Lượt lỗi không được tính vào bộ nhớ phiên"


def test_offline_does_not_touch_session():
    fake = FakePost()
    llm_client.requests.post = fake
    tutor = make_tutor(key="")
    sid = tutor.session_id
    assert tutor.ask_page(b"page-1", "Cau 1")["status"] == "offline"
    assert tutor.session_id == sid and tutor.turns == 0
    assert fake.calls == [], "Chế độ offline không được gọi mạng"


# ──────────────────────────────────────────────
# 5. Hỏi tiếp không cần chụp lại
# ──────────────────────────────────────────────

def test_followup_shares_session_and_sends_no_image():
    fake = ok_posts(2)
    llm_client.requests.post = fake
    tutor = make_tutor()
    sid = tutor.session_id
    tutor.ask_page(b"page-1", "35 + 19 bang bao nhieu a")
    res = tutor.ask_followup("roi sao nua robot")

    assert res["status"] == "ok"
    assert tutor.session_id == sid, "Hỏi tiếp phải ở cùng phiên"
    assert tutor.turns == 2
    last = fake.calls[-1]["json"]["contents"]
    assert len(last) == 3, f"1 lượt cũ (2) + câu hỏi tiếp (1), đang {len(last)}"
    assert [p.get("text") for p in last[-1]["parts"]] == ["roi sao nua robot"]
    assert all("inlineData" not in p for p in last[-1]["parts"]), "Hỏi tiếp không được gửi ảnh"


# ──────────────────────────────────────────────
# 6. Gửi session_id về backend an toàn (extra="forbid")
# ──────────────────────────────────────────────

def _log_once(fake, tutor):
    publisher = BackendEventPublisher(llm_log_url="http://test/llm-log")
    requests.post = fake
    return publisher.send_llm_log("DAY_HOC", "Cau hoi", {"status": "ok", "answer": "Tra loi"}, 1234,
                                  session_id=tutor.session_id)


def test_session_id_off_by_default():
    os.environ.pop("ROBOT_SESSION_LOG", None)
    fake = FakePost(FakeResponse(200, {"status": "ok"}))
    assert _log_once(fake, make_tutor()) is True
    assert "session_id" not in fake.calls[0]["json"], "Mặc định KHÔNG gửi session_id (BE còn extra='forbid')"


def test_session_id_sent_when_flag_on():
    os.environ["ROBOT_SESSION_LOG"] = "1"
    try:
        fake = FakePost(FakeResponse(200, {"status": "ok"}))
        tutor = make_tutor()
        assert _log_once(fake, tutor) is True
        assert fake.calls[0]["json"]["session_id"] == tutor.session_id
    finally:
        os.environ.pop("ROBOT_SESSION_LOG", None)


def test_422_retries_without_session_id():
    os.environ["ROBOT_SESSION_LOG"] = "1"
    try:
        fake = FakePost(FakeResponse(422, {"detail": "extra_forbidden"}), FakeResponse(200, {"status": "ok"}))
        assert _log_once(fake, make_tutor()) is True
        assert len(fake.calls) == 2, "Gặp 422 phải gửi lại đúng 1 lần"
        assert "session_id" in fake.calls[0]["json"]
        assert "session_id" not in fake.calls[1]["json"], "Lần gửi lại phải bỏ session_id"
    finally:
        os.environ.pop("ROBOT_SESSION_LOG", None)


# ──────────────────────────────────────────────
# 7. Dấu vân tay trang để biết bé đổi trang
# ──────────────────────────────────────────────

def _page(text):
    img = np.full((600, 800, 3), 245, np.uint8)
    cv2.putText(img, text, (60, 300), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (20, 20, 20), 6)
    return img


def test_page_signature_same_page_is_not_change():
    a = page_signature(_page("3 + 4 = ?"))
    b = page_signature(_page("3 + 4 = ?"))
    assert pages_differ(a, b) is False, "Cùng một trang thì không được coi là đổi trang"


def test_page_signature_different_page_is_change():
    a = page_signature(_page("3 + 4 = ?"))
    other = np.full((600, 800, 3), 30, np.uint8)  # trang tối, nội dung khác hẳn
    assert pages_differ(a, page_signature(other)) is True, "Trang khác phải nhận ra là đổi trang"


def test_page_signature_handles_missing_image():
    assert pages_differ(None, page_signature(_page("x"))) is False
    assert page_signature(None).shape == (16, 16)


if __name__ == "__main__":
    print("🧪 Kiểm thử bộ nhớ hội thoại theo phiên (issue #21) — giả lập, không gọi mạng")

    def run(name, fn):
        try:
            fn()
            print(f"  ✅ {name}")
            return True
        except AssertionError as exc:
            print(f"  ❌ {name}: {exc}")
            return False

    original_post, original_sleep = requests.post, llm_client.time.sleep
    original_flag = os.environ.pop("ROBOT_SESSION_LOG", None)
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    try:
        results = [run(n, f) for n, f in tests]
    finally:
        requests.post = original_post
        llm_client.time.sleep = original_sleep
        os.environ.pop("ROBOT_SESSION_LOG", None)
        if original_flag is not None:
            os.environ["ROBOT_SESSION_LOG"] = original_flag
    print(f"\nKết quả: {sum(results)}/{len(results)} đạt")
    sys.exit(0 if all(results) else 1)
