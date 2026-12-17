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
from analyzers.escalation import check_escalation  # noqa: E402
from clients.backend_client import BackendEventPublisher  # noqa: E402
from clients.llm_client import (  # noqa: E402
    SESSION_ID_RE,
    PageTutorClient,
    new_session_id,
)
from utils.page_signature import page_signature, pages_differ  # noqa: E402
from utils.session_gate import can_accept_followup, format_latency  # noqa: E402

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

    def __init__(self, *responses, on_call=None):
        self.responses = list(responses)
        self.calls = []
        self.on_call = on_call

    def __call__(self, url, json=None, headers=None, timeout=None):
        # Sao chép payload: code thật có thể sửa dict sau khi gửi (vd. bỏ session_id khi gặp 422)
        self.calls.append({"url": url, "json": copy.deepcopy(json), "headers": headers or {}})
        if self.on_call is not None:
            self.on_call(self)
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
    followup_prompt = fake.calls[-1]["json"]["systemInstruction"]["parts"][0]["text"]
    assert "KHÔNG có ảnh mới" in followup_prompt, "Hỏi tiếp phải dặn model đừng đòi ảnh"
    page_prompt = fake.calls[0]["json"]["systemInstruction"]["parts"][0]["text"]
    assert "Đọc ảnh của lượt hiện tại" in page_prompt, "Lượt chụp trang vẫn phải đọc ảnh"
    assert "KHÔNG có ảnh mới" not in page_prompt


# ──────────────────────────────────────────────
# 6. Gửi session_id về backend an toàn (extra="forbid")
# ──────────────────────────────────────────────

def _log_once(fake, tutor):
    publisher = BackendEventPublisher(llm_log_url="http://test/llm-log", robot_token="test-device", auto_claim=False)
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


def test_send_llm_log_tolerates_none_and_missing_fields():
    os.environ.pop("ROBOT_SESSION_LOG", None)
    fake = FakePost(FakeResponse(200, {"status": "ok"}))
    publisher = BackendEventPublisher(llm_log_url="http://test/llm-log", robot_token="test-device", auto_claim=False)
    requests.post = fake
    assert publisher.send_llm_log("DAY_HOC", None, {
        "status": "error", "answer": None,
        "input_tokens": None, "output_tokens": None, "image_tokens": None,
    }, None) is True
    payload = fake.calls[0]["json"]
    assert payload["question"] == ""
    assert payload["answer"] == ""
    assert payload["input_tokens"] == payload["output_tokens"] == payload["image_tokens"] == 0


# ──────────────────────────────────────────────
# 7. Dấu vân tay trang để biết bé đổi trang
# ──────────────────────────────────────────────

PAGE_A = ["3 + 4 = ?", "5 + 6 = ?", "7 + 8 = ?", "9 + 10 = ?"]
PAGE_B = ["12 x 3 = ?", "48 : 6 = ?", "Bài 5 trang 42", "Hết"]


def _notebook_page(lines, seed=0):
    """Trang vở mô phỏng: dòng kẻ + chữ viết tay (đủ nét để ORB bám vào)."""
    img = np.full((900, 700, 3), 248, np.uint8)
    for y in range(80, 880, 60):
        cv2.line(img, (30, y), (670, y), (205, 213, 232), 1)
    rng = np.random.default_rng(seed)
    y = 130
    for line in lines:
        x = 60
        for ch in line:
            if ch == " ":
                x += 28
                continue
            cv2.putText(img, ch, (x, y), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 1.1,
                        (25, 25, 30), 2, cv2.LINE_AA)
            x += 30 + int(rng.integers(-3, 4))
        y += 60
    return img


def test_page_signature_same_page_is_not_change():
    base = _notebook_page(PAGE_A, seed=1)
    assert pages_differ(page_signature(base), page_signature(base.copy())) is False, \
        "Cùng một trang thì không được coi là đổi trang"


def test_page_signature_survives_rotation_shift_light_blur_and_jpeg():
    base = _notebook_page(PAGE_A, seed=1)
    h, w = base.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), 2.0, 0.98)
    matrix[0, 2] += 12
    matrix[1, 2] -= 9
    moved = cv2.warpAffine(base, matrix, (w, h), borderValue=(248, 248, 248))
    bright = np.clip(moved.astype(np.int16) + 22, 0, 255).astype(np.uint8)
    blurred = cv2.GaussianBlur(bright, (3, 3), 0)
    ok, encoded = cv2.imencode(".jpg", blurred, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
    assert ok, "Không mã hoá được JPEG mẫu"
    distorted = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    assert pages_differ(page_signature(base), page_signature(distorted)) is False, \
        "Cùng trang nhưng rung tay/đổi sáng/nén JPEG không được coi là đổi trang"


def test_page_signature_different_page_is_change():
    page_a = page_signature(_notebook_page(PAGE_A, seed=1))
    page_b = page_signature(_notebook_page(PAGE_B, seed=2))
    assert pages_differ(page_a, page_b) is True, "Trang khác nội dung phải nhận ra là đổi trang"


def test_page_signature_handles_empty_bgra_float_and_tiny_images():
    base = _notebook_page(PAGE_A, seed=1)
    # Ảnh 4 kênh BGRA không được làm nổ cvtColor
    bgra = cv2.cvtColor(base, cv2.COLOR_BGR2BGRA)
    assert pages_differ(page_signature(base), page_signature(bgra)) is False
    # Ảnh rỗng (0 byte) không được làm nổ cv2.resize
    empty = np.zeros((0, 0, 3), np.uint8)
    assert page_signature(empty)["keypoints"] == 0
    assert pages_differ(page_signature(empty), page_signature(empty)) is False
    assert pages_differ(page_signature(base), page_signature(empty)) is True, \
        "Trang đang có nội dung mà ảnh mới trắng/không đọc được thì phải mở phiên mới"
    # Ảnh 1×1 và ảnh NaN/float cũng phải chịu được
    assert page_signature(np.zeros((1, 1, 3), np.uint8))["keypoints"] == 0
    nan_image = np.full((200, 200, 3), np.nan, np.float32)
    assert page_signature(nan_image)["keypoints"] == 0
    float_image = base.astype(np.float32) / 255.0
    assert page_signature(float_image)["keypoints"] > 0
    # Chưa có trang trước
    assert pages_differ(None, page_signature(base)) is False


# ──────────────────────────────────────────────
# 8. Biến môi trường rác không được làm crash robot
# ──────────────────────────────────────────────

def test_garbage_env_falls_back_to_defaults():
    keys = ("LLM_TIMEOUT", "AI_SESSION_IDLE_SECONDS")
    originals = {k: os.environ.get(k) for k in keys}
    try:
        for raw in ("abc", "", "-1", "0", "nan", "inf"):
            os.environ["LLM_TIMEOUT"] = raw
            os.environ["AI_SESSION_IDLE_SECONDS"] = raw
            tutor = make_tutor()
            assert tutor.timeout == 15.0, f"LLM_TIMEOUT={raw!r} → {tutor.timeout}"
            assert tutor.idle_seconds == 600.0, f"AI_SESSION_IDLE_SECONDS={raw!r} → {tutor.idle_seconds}"
    finally:
        for key, value in originals.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_valid_env_and_explicit_args_are_honoured():
    keys = ("LLM_TIMEOUT", "AI_SESSION_IDLE_SECONDS")
    originals = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["LLM_TIMEOUT"] = "7.5"
        os.environ["AI_SESSION_IDLE_SECONDS"] = "120"
        tutor = make_tutor()
        assert tutor.timeout == 7.5 and tutor.idle_seconds == 120.0
        assert PageTutorClient("x", timeout=0).timeout == 15.0
        assert PageTutorClient("x", timeout=-3).timeout == 15.0
        assert PageTutorClient("x", timeout=2.5).timeout == 2.5
        assert PageTutorClient("x", idle_seconds=-1).idle_seconds == 600.0
    finally:
        for key, value in originals.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# ──────────────────────────────────────────────
# 9. Đổi phiên GIỮA LÚC LLM đang chờ (race condition #21)
# ──────────────────────────────────────────────

def test_session_reset_during_llm_call_does_not_pollute_new_session():
    holder = {"armed": False}

    def reset_mid_call(_fake):
        if holder["armed"]:
            holder["armed"] = False
            holder["new_id"] = holder["tutor"].start_new_session(reason="manual")

    fake = FakePost(FakeResponse(200, GEMINI_OK), on_call=reset_mid_call)
    llm_client.requests.post = fake
    tutor = make_tutor()
    holder.update(tutor=tutor, armed=True)
    old_id = tutor.session_id

    res = tutor.ask_page(b"page-1", "Cau cua phien cu")

    assert res["status"] == "ok", res
    assert res["session_id"] == old_id, "Câu trả lời phải ghi nhận đúng phiên đã đặt câu hỏi"
    assert res["committed"] is False, "Không được ghi lượt của phiên cũ vào phiên mới"
    assert tutor.session_id == holder["new_id"]
    assert tutor.turns == 0 and len(tutor.history) == 0, \
        "Đổi phiên giữa lúc chờ LLM không được để lịch sử cũ ô nhiễm phiên mới"
    assert res["session_turns"] == 0


def test_bad_usage_metadata_does_not_commit_turn():
    bad_body = {
        "candidates": [{"content": {"parts": [{"text": "Tra loi"}]}}],
        "usageMetadata": {"promptTokenCount": "khong-phai-so"},
    }
    fake = FakePost(FakeResponse(200, bad_body), FakeResponse(200, bad_body))
    llm_client.requests.post = fake
    tutor = make_tutor()
    res = tutor.ask_page(b"page-1", "Cau 1")
    assert res["status"] == "error", res
    assert tutor.turns == 0, "Metadata token hỏng không được ghi lịch sử (tránh retry làm trùng lượt)"


def test_successful_turn_reports_session_metadata():
    llm_client.requests.post = ok_posts(1)
    tutor = make_tutor()
    res = tutor.ask_page(b"page-1", "Cau 1")
    assert res["committed"] is True
    assert res["session_id"] == tutor.session_id
    assert res["session_turns"] == 1


# ──────────────────────────────────────────────
# 10. Cổng nhận câu hỏi gõ terminal + định dạng độ trễ
# ──────────────────────────────────────────────

def test_followup_blocked_while_capturing_busy_or_empty():
    tutor = object()
    assert can_accept_followup(tutor, None, False, False) is True, "Robot rảnh + có câu hỏi → nhận"
    assert can_accept_followup(tutor, object(), False, False) is False, \
        "Đang CaptureRetry thì KHÔNG được nhận câu hỏi gõ terminal"
    assert can_accept_followup(tutor, None, True, False) is False, "LLM đang bận → chờ"
    assert can_accept_followup(None, None, False, False) is False, "Không có phiên học → bỏ qua"
    assert can_accept_followup(tutor, None, False, True) is False, "Hàng đợi rỗng → bỏ qua"


def test_format_latency_handles_none_and_invalid():
    assert format_latency(None) == "--"
    assert format_latency(-1) == "--"
    assert format_latency(float("nan")) == "--"
    assert format_latency(float("inf")) == "--"
    assert format_latency("123") == "--"
    assert format_latency(0) == "0.0s"
    assert format_latency(1234) == "1.2s"


# ──────────────────────────────────────────────
# 11. Cờ ESCALATION (#18) không rò nguyên văn lời bé
# ──────────────────────────────────────────────

def test_escalation_payload_contains_no_child_text():
    fake = FakePost(FakeResponse(200, {"status": "ok"}))
    requests.post = fake
    publisher = BackendEventPublisher(backend_url="http://test/sensor-event", robot_token="test-device", auto_claim=False)
    sensitive = "Con bi ban danh o lop"
    assert check_escalation(sensitive)["needs_escalation"] is True
    assert publisher.send_escalation() is True
    payload = fake.calls[0]["json"]
    assert payload["event_type"] == "ESCALATION"
    assert payload["detail"] == "Cần phụ huynh/giáo viên quan tâm hỗ trợ"
    assert sensitive.lower() not in str(payload).lower(), "Không được gửi nguyên văn lời bé lên backend"


# ──────────────────────────────────────────────
# 12. Model Gemini bị khai tử (404) → tự chuyển model dự phòng
# ──────────────────────────────────────────────

def _with_model_env(value, fn):
    keys = ("GEMINI_MODEL", "GEMINI_API_KEY")
    originals = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["GEMINI_MODEL"] = value
        os.environ.pop("GEMINI_API_KEY", None)
        return fn()
    finally:
        for key, old in originals.items():
            os.environ.pop(key, None)
            if old is not None:
                os.environ[key] = old


def test_dead_model_falls_back_to_working_one():
    def run():
        # Google trả 404 cho model cũ, sau đó 200 cho model dự phòng
        fake = FakePost(FakeResponse(404, {"error": {"message": "no longer available"}}),
                        FakeResponse(200, GEMINI_OK))
        llm_client.requests.post = fake
        tutor = PageTutorClient("Bạn là gia sư.")
        tutor.api_key = "test-key"
        res = tutor.ask_page(b"page-1", "Cau 1")
        assert res["status"] == "ok", res
        assert len(fake.calls) == 2, "404 phải thử lại đúng 1 lần với model dự phòng"
        assert "gemini-2.5-flash" in fake.calls[0]["url"]
        assert "gemini-3.5-flash-lite" in fake.calls[1]["url"], "Lần 2 phải đổi sang model dự phòng"
        assert res["model"] == "gemini-3.5-flash-lite", "Báo cáo phải ghi model thực sự đã trả lời"
        assert tutor.model == "gemini-3.5-flash-lite", "Model chạy được phải được giữ cho lượt sau"
        # Lượt sau dùng luôn model vừa chạy được, không 404 lại
        fake2 = FakePost(FakeResponse(200, GEMINI_OK))
        llm_client.requests.post = fake2
        assert tutor.ask_followup("Cau 2")["status"] == "ok"
        assert tutor.model in fake2.calls[0]["url"]

    _with_model_env("gemini-2.5-flash", run)


def test_all_models_dead_returns_error_not_crash():
    def run():
        fake = FakePost(*[FakeResponse(404, {"error": {"message": "not found"}})
                          for _ in range(len(llm_client.MODEL_FALLBACKS) + 1)])
        llm_client.requests.post = fake
        tutor = PageTutorClient("Bạn là gia sư.")
        tutor.api_key = "test-key"
        res = tutor.ask_page(b"page-1", "Cau 1")
        assert res["status"] == "error", res
        assert "Lỗi kết nối" in res["answer"]
        assert tutor.turns == 0, "404 không được ghi lượt vào lịch sử phiên"

    _with_model_env("gemini-2.5-flash", run)


def test_garbage_model_env_uses_default():
    def run():
        for raw in ("", "  ", "co khoang trang", "https://x/y", "a" * 200):
            assert PageTutorClient("x").model == llm_client.DEFAULT_MODEL, repr(raw)

    _with_model_env("", run)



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
    env_keys = ("ROBOT_SESSION_LOG", "LLM_TIMEOUT", "AI_SESSION_IDLE_SECONDS")
    original_env = {key: os.environ.pop(key, None) for key in env_keys}
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    try:
        results = [run(n, f) for n, f in tests]
    finally:
        requests.post = original_post
        llm_client.time.sleep = original_sleep
        for key in env_keys:
            os.environ.pop(key, None)
            if original_env[key] is not None:
                os.environ[key] = original_env[key]
    print(f"\nKết quả: {sum(results)}/{len(results)} đạt")
    sys.exit(0 if all(results) else 1)
