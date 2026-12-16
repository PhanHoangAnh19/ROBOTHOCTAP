from datetime import datetime, timedelta, timezone
import json
from urllib import request

from app.platform import ai_client
from app.services import provider_service


def test_session_id_validation(client):
    bad_special = client.post(
        "/ask-ai",
        json={"question": "1 + 1 bằng mấy?", "session_id": "bad session!"},
    )
    assert bad_special.status_code == 422

    bad_too_long = client.post(
        "/ask-ai",
        json={"question": "1 + 1 bằng mấy?", "session_id": "a" * 65},
    )
    assert bad_too_long.status_code == 422


def test_gemini_payload_order_and_session_isolation(client, monkeypatch):
    captured_calls = []

    def fake_gemini_completion(system_prompt, question, history=None):
        captured_calls.append(
            {
                "system_prompt": system_prompt,
                "question": question,
                "history": history,
            }
        )
        return f"Gợi ý cho: {question}"

    monkeypatch.setattr(provider_service.repository, "active", lambda connection: None)
    monkeypatch.setattr(ai_client, "gemini_completion", fake_gemini_completion)

    r1 = client.post(
        "/ask-ai",
        json={
            "question": "35 + 19 bằng bao nhiêu vậy robot, con tính ra 44",
            "mode": "GIAI_TOAN",
            "session_id": "sess-math-1",
        },
    )
    assert r1.status_code == 200

    r2 = client.post(
        "/ask-ai",
        json={
            "question": "5 cộng 9 bằng 14 rồi sao nữa robot ơi",
            "mode": "GIAI_TOAN",
            "session_id": "sess-math-1",
        },
    )
    assert r2.status_code == 200
    assert len(captured_calls[-1]["history"]) == 1
    assert captured_calls[-1]["history"][0]["question"] == "35 + 19 bằng bao nhiêu vậy robot, con tính ra 44"
    assert captured_calls[-1]["history"][0]["answer"] == r1.json()["answer"]

    r_other = client.post(
        "/ask-ai",
        json={
            "question": "rồi sao nữa robot?",
            "mode": "GIAI_TOAN",
            "session_id": "sess-math-2",
        },
    )
    assert r_other.status_code == 200
    assert captured_calls[-1]["history"] == []

    r_no_session = client.post(
        "/ask-ai",
        json={"question": "2 + 3 bằng mấy?", "mode": "GIAI_TOAN"},
    )
    assert r_no_session.status_code == 200
    assert captured_calls[-1]["history"] == []


def test_gemini_request_body_roles_user_model_user(monkeypatch):
    sent_payloads = []

    class DummyResponse:
        def __init__(self, payload):
            self._payload = payload

        def read(self):
            return json.dumps(self._payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    def fake_urlopen(req, timeout=10):
        body = json.loads(req.data.decode("utf-8"))
        sent_payloads.append(body)
        return DummyResponse(
            {
                "candidates": [
                    {"content": {"parts": [{"text": "Bước tiếp theo là cộng hàng chục nhé."}]}}
                ]
            }
        )

    monkeypatch.setattr(request, "urlopen", fake_urlopen)

    reply = ai_client.gemini_completion(
        system_prompt="Gợi ý từng bước, không nói thẳng đáp án.",
        question="rồi sao nữa robot?",
        history=[
            {
                "question": "35 + 19 bằng bao nhiêu vậy robot, con tính ra 44",
                "answer": "5 cộng 9 bằng mấy hả con?",
            }
        ],
    )
    assert reply == "Bước tiếp theo là cộng hàng chục nhé."
    assert len(sent_payloads) == 1
    payload = sent_payloads[0]
    assert payload["systemInstruction"]["parts"][0]["text"] == "Gợi ý từng bước, không nói thẳng đáp án."
    roles = [item["role"] for item in payload["contents"]]
    assert roles == ["user", "model", "user"]
    assert payload["contents"][-1]["parts"][0]["text"] == "rồi sao nữa robot?"


def test_session_history_limit_and_time_decay(client, db, monkeypatch):
    monkeypatch.setattr(provider_service.repository, "active", lambda connection: None)
    monkeypatch.setattr(
        ai_client,
        "gemini_completion",
        lambda system_prompt, question, history=None: f"Đáp: {question}",
    )

    for idx in range(7):
        res = client.post(
            "/ask-ai",
            json={
                "question": f"Câu hỏi số {idx + 1}",
                "mode": "GIAI_TOAN",
                "session_id": "sess-limit-5",
            },
        )
        assert res.status_code == 200

    old_time = datetime.now(timezone.utc) - timedelta(minutes=35)
    db.execute(
        "INSERT INTO learning_events (occurred_at, event_kind, category_label, event_detail, duration_minutes, session_id) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (old_time, "GIAI_TOAN", "Giải Toán", "Hỏi: Bài cũ 35 phút ➔ Đáp: Đáp cũ", 5, "sess-expired"),
    )

    captured = []
    monkeypatch.setattr(
        ai_client,
        "gemini_completion",
        lambda system_prompt, question, history=None: captured.append(history) or "OK",
    )

    r8 = client.post(
        "/ask-ai",
        json={
            "question": "Câu hỏi số 8",
            "mode": "GIAI_TOAN",
            "session_id": "sess-limit-5",
        },
    )
    assert r8.status_code == 200
    assert len(captured[0]) == 5
    assert captured[0][0]["question"] == "Câu hỏi số 3"
    assert captured[0][-1]["question"] == "Câu hỏi số 7"

    r_old = client.post(
        "/ask-ai",
        json={
            "question": "Câu hỏi mới sau 35 phút",
            "mode": "GIAI_TOAN",
            "session_id": "sess-expired",
        },
    )
    assert r_old.status_code == 200
    assert captured[1] == []