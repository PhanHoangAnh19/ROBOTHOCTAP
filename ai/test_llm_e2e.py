"""
test_llm_e2e.py — Kiểm thử luồng Trang vở → LLM vision → log về backend (tuần 5, D1/D3/D4/Q8/Q11).

Không cần API key, không cần mạng: Gemini và backend được giả lập.
Chạy:  python test_llm_e2e.py
"""

import base64
import json
import os
import sys

import cv2
import numpy as np
import requests

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, CURRENT_DIR)

from clients import llm_client  # noqa: E402
from clients.backend_client import BackendEventPublisher  # noqa: E402
from clients.llm_client import PageTutorClient  # noqa: E402
from utils.image_optimizer import optimize_for_llm  # noqa: E402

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
        self.calls.append({"url": url, "json": json, "headers": headers or {}})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def sample_page_jpeg():
    page = np.full((600, 800, 3), 245, np.uint8)
    cv2.putText(page, "3 + 4 = ?", (80, 300), cv2.FONT_HERSHEY_SIMPLEX, 3, (20, 20, 20), 6)
    return optimize_for_llm(page)


def make_tutor(key="test-key"):
    os.environ.pop("GEMINI_API_KEY", None)
    tutor = PageTutorClient("Bạn là gia sư.")
    tutor.api_key = key
    return tutor


def run(name, fn):
    try:
        fn()
        print(f"  ✅ {name}")
        return True
    except AssertionError as exc:
        print(f"  ❌ {name}: {exc}")
        return False


def test_offline_without_key():
    fake = FakePost()
    llm_client.requests.post = fake
    res = make_tutor(key="").ask_page(b"\xff\xd8jpeg", "Bài này sao ạ?")
    assert res["status"] == "offline", res
    assert res["answer"].startswith("[Chế độ Offline]")
    assert fake.calls == [], "Không có key thì không được gọi mạng"


def test_ok_reads_tokens_and_sends_image_only_to_llm():
    opt = sample_page_jpeg()
    fake = FakePost(FakeResponse(200, GEMINI_OK))
    llm_client.requests.post = fake
    res = make_tutor().ask_page(opt["image_bytes"], "Bài này sao ạ?", opt["estimated_tokens"])
    assert res["status"] == "ok", res
    assert res["answer"] == "Con thử đếm xem có mấy quả táo trước nhé!"
    assert (res["input_tokens"], res["output_tokens"], res["image_tokens"]) == (420, 50, 258), res
    assert isinstance(res["llm_latency_ms"], int)
    call = fake.calls[0]
    assert "generativelanguage.googleapis.com" in call["url"]
    parts = call["json"]["contents"][0]["parts"]
    assert parts[0]["inlineData"]["mimeType"] == "image/jpeg"
    assert base64.b64decode(parts[0]["inlineData"]["data"]) == opt["image_bytes"]
    assert call["headers"]["x-goog-api-key"] == "test-key"
    assert "key=" not in call["url"], "API key không được nằm trong URL"


def test_answer_split_into_parts_is_joined():
    body = json.loads(json.dumps(GEMINI_OK))
    body["candidates"][0]["content"]["parts"] = [
        {"text": "Chào con. Con hỏi", "thoughtSignature": "abc"}, {"text": " bài này hay lắm!"},
        {"text": "(suy nghĩ nội bộ)", "thought": True}]
    llm_client.requests.post = FakePost(FakeResponse(200, body))
    res = make_tutor().ask_page(b"\xff\xd8jpeg", "?")
    assert res["status"] == "ok" and res["answer"] == "Chào con. Con hỏi bài này hay lắm!", res


def test_retry_then_ok_and_estimated_image_tokens_fallback():
    body = json.loads(json.dumps(GEMINI_OK))
    body["usageMetadata"].pop("promptTokensDetails")
    fake = FakePost(FakeResponse(503), FakeResponse(200, body))
    llm_client.requests.post = fake
    llm_client.time.sleep = lambda s: None
    res = make_tutor().ask_page(b"\xff\xd8jpeg", "?", estimated_image_tokens=270)
    assert res["status"] == "ok" and len(fake.calls) == 2, res
    assert res["image_tokens"] == 270


def test_network_error_degrades_gracefully():
    fake = FakePost(requests.Timeout(), requests.ConnectionError())
    llm_client.requests.post = fake
    res = make_tutor().ask_page(b"\xff\xd8jpeg", "?")
    assert res["status"] == "error" and res["answer"].startswith("[Lỗi kết nối]"), res
    assert len(fake.calls) == 2


def test_non_retryable_http_error():
    fake = FakePost(FakeResponse(400, {"error": "bad"}))
    llm_client.requests.post = fake
    res = make_tutor().ask_page(b"\xff\xd8jpeg", "?")
    assert res["status"] == "error" and len(fake.calls) == 1, res


def test_backend_log_has_no_image():
    import clients.backend_client as backend_client
    fake = FakePost(FakeResponse(200, {"status": "ok"}), FakeResponse(200, {"status": "ok"}))
    backend_client.requests.post = fake
    pub = BackendEventPublisher(send_cooldown=0)
    llm_res = {"status": "ok", "answer": "Con thử lại nhé" * 400, "provider": "Gemini", "model": "m",
               "input_tokens": 420, "output_tokens": 50, "image_tokens": 258}
    assert pub.send_llm_log("DAY_HOC", "Câu hỏi", llm_res, 3120)
    assert pub.send_privacy_block("BLOCKED_FACE", "Phát hiện 1 khuôn mặt")
    log, block = fake.calls[0], fake.calls[1]
    assert log["url"].endswith("/llm-log")
    assert set(log["json"]) == {"mode", "question", "answer", "status", "provider", "model",
                                "input_tokens", "output_tokens", "image_tokens", "latency_ms"}
    assert len(log["json"]["answer"]) <= 4000, "answer phải được cắt cho vừa giới hạn backend"
    assert block["url"].endswith("/sensor-event") and block["json"]["event_type"] == "CONG_RIENG_TU"
    for call in fake.calls:
        text = json.dumps(call["json"], ensure_ascii=False)
        assert "inlineData" not in text and "/9j/" not in text, "Backend không được nhận ảnh"


def test_page_context_keeps_last_five_text_turns_and_only_current_image():
    fake = FakePost(*(FakeResponse(200, GEMINI_OK) for _ in range(7)))
    llm_client.requests.post = fake
    tutor = make_tutor()
    for i in range(7):
        assert tutor.ask_page(f"page-{i}".encode(), f"Cau {i}")["status"] == "ok"
    payload = fake.calls[-1]["json"]
    turns = payload["contents"]
    assert len(turns) == 11
    assert [turn["parts"][0]["text"] for turn in turns[:-1:2]] == [
        f"Cau {i}" for i in range(1, 6)
    ]
    assert all("inlineData" not in part for turn in turns[:-1] for part in turn["parts"])
    assert base64.b64decode(turns[-1]["parts"][0]["inlineData"]["data"]) == b"page-6"


if __name__ == "__main__":
    print("🧪 Kiểm thử luồng Trang vở → LLM → Backend (giả lập, không gọi mạng)")
    original_post, original_sleep = requests.post, llm_client.time.sleep
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    try:
        results = [run(n, f) for n, f in tests]
    finally:
        requests.post = original_post
        llm_client.time.sleep = original_sleep
    print(f"\nKết quả: {sum(results)}/{len(results)} đạt")
    sys.exit(0 if all(results) else 1)
