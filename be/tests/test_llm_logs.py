# Tầng kiểm thử: log LLM (D4, Q8) và việc server từ chối mọi dạng ảnh (Q11).
import base64
import os

import pytest
from pydantic import SecretStr

from app.platform import ai_client

CONTRACT_FIELDS = {"id", "timestamp", "mode", "question", "answer", "status", "provider", "model",
                   "input_tokens", "output_tokens", "image_tokens", "latency_ms", "cost_usd"}
FAKE_JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0" + os.urandom(3000)).decode()
EDGE_LOG = {"mode": "DAY_HOC", "question": "Con chưa hiểu bài 3", "answer": "Con thử đếm số quả táo trước nhé!",
            "status": "ok", "provider": "Gemini", "model": "gemini-2.5-flash",
            "input_tokens": 135, "output_tokens": 42, "image_tokens": 258, "latency_ms": 2310}


def count_logs(db):
    return db.execute("SELECT COUNT(*) AS n FROM llm_call_logs").fetchone()["n"]


def test_ask_ai_logs_tokens_and_latency(client, db, monkeypatch):
    reply = ai_client.LLMResult("Con thử cộng hàng đơn vị trước nhé!", provider="Gemini", model="gemini-2.5-flash",
                                input_tokens=120, output_tokens=30)
    monkeypatch.setattr("app.services.provider_service.answer", lambda *args: reply)
    assert client.post("/ask-ai", json={"question": "12 + 9?", "mode": "DAY_HOC"}).json() == {"answer": str(reply)}
    log = client.get("/llm-logs").json()["logs"][0]
    assert set(log) == CONTRACT_FIELDS
    assert (log["mode"], log["question"], log["answer"], log["status"]) == ("DAY_HOC", "12 + 9?", str(reply), "ok")
    assert (log["provider"], log["model"], log["input_tokens"], log["output_tokens"]) == ("Gemini", "gemini-2.5-flash", 120, 30)
    assert isinstance(log["latency_ms"], int) and log["latency_ms"] >= 0
    assert log["cost_usd"] is None


@pytest.mark.parametrize("error,status", [
    (ai_client.LLMNotConfigured("chưa có key"), "offline"),
    (ai_client.LLMError("timeout"), "error"),
])
def test_ask_ai_failure_is_logged_with_status(client, db, monkeypatch, error, status):
    def fail(*args):
        raise error

    monkeypatch.setattr("app.services.provider_service.answer", fail)
    answer = client.post("/ask-ai", json={"question": "Mặt trời là gì?", "mode": "THAC_MAC"}).json()["answer"]
    assert answer.startswith("[Chế độ Offline]")
    log = client.get("/llm-logs").json()["logs"][0]
    assert (log["status"], log["input_tokens"], log["output_tokens"], log["latency_ms"]) == (status, 0, 0, None)


def test_plain_string_answer_still_works(client, db, monkeypatch):
    monkeypatch.setattr("app.services.provider_service.answer", lambda *args: "Đáp án thử")
    assert client.post("/ask-ai", json={"question": "Thử"}).json() == {"answer": "Đáp án thử"}
    log = client.get("/llm-logs").json()["logs"][0]
    assert (log["status"], log["provider"], log["input_tokens"]) == ("ok", None, 0)


def test_edge_log_roundtrip_newest_first(client, db):
    assert client.post("/llm-log", json=EDGE_LOG).json() == {"status": "ok"}
    assert client.post("/llm-log", json={**EDGE_LOG, "question": "Lần hai", "cost_usd": 0.00042}).status_code == 200
    logs = client.get("/llm-logs").json()["logs"]
    assert [log["question"] for log in logs[:2]] == ["Lần hai", "Con chưa hiểu bài 3"]
    assert logs[0]["cost_usd"] == pytest.approx(0.00042)
    assert {k: logs[1][k] for k in EDGE_LOG} == EDGE_LOG
    assert db.execute("SELECT call_source FROM llm_call_logs ORDER BY llm_log_id DESC LIMIT 1").fetchone()["call_source"] == "edge"


@pytest.mark.parametrize("session_fields,expected", [
    ({}, None),
    ({"session_id": "A"}, "A"),
    ({"session_id": "A_0-" * 16}, "A_0-" * 16),
])
def test_edge_log_stores_optional_session_id(client, db, session_fields, expected):
    result = client.post("/llm-log", json={**EDGE_LOG, **session_fields})
    assert result.status_code == 200
    assert result.json() == {"status": "ok"}
    row = db.execute("SELECT session_id FROM llm_call_logs ORDER BY llm_log_id DESC LIMIT 1").fetchone()
    assert row["session_id"] == expected


@pytest.mark.parametrize("session_id", ["", "a" * 65, "phien 123", "phien/123"])
def test_edge_log_rejects_invalid_session_id_without_insert(client, db, session_id):
    before = count_logs(db)
    result = client.post("/llm-log", json={**EDGE_LOG, "session_id": session_id})
    assert result.status_code == 422
    assert count_logs(db) == before


def test_llm_logs_pagination(client, db):
    for i in range(3):
        client.post("/llm-log", json={**EDGE_LOG, "question": f"Câu {i}"})
    assert [log["question"] for log in client.get("/llm-logs?limit=2&offset=1").json()["logs"]] == ["Câu 1", "Câu 0"]
    assert client.get("/llm-logs?limit=0").status_code == 422


@pytest.mark.parametrize("change", [
    {"image": FAKE_JPEG_B64},
    {"image_base64": "x"},
    {"answer": FAKE_JPEG_B64},
    {"question": "xem ảnh data:image/jpeg;base64,/9j/4AAQ"},
    {"mode": "data:image/png;base64,iVBORw0KGgo"},
    {"provider": "data:image/png;base64,iVBORw0KGgo"},
    {"model": "data:image/png;base64,iVBORw0KGgo"},
    {"session_id": "data:image/png;base64,iVBORw0KGgo"},
    {"status": "done"},
    {"input_tokens": -1},
    {"latency_ms": -5},
    {"question": "a" * 2001},
])
def test_edge_log_rejects_images_and_bad_values(client, db, change):
    before = count_logs(db)
    assert client.post("/llm-log", json={**EDGE_LOG, **change}).status_code == 422
    assert count_logs(db) == before


@pytest.mark.parametrize("endpoint,payload", [
    ("/sensor-event", {"event_type": "TU_THE_CO", "detail": FAKE_JPEG_B64}),
    ("/sensor-event", {"event_type": "TU_THE_CO", "detail": "data:image/png;base64,iVBORw0KGgo"}),
    ("/ask-ai", {"question": FAKE_JPEG_B64}),
])
def test_q11_image_hidden_in_text_is_rejected(client, db, endpoint, payload):
    before = db.execute("SELECT COUNT(*) AS n FROM learning_events").fetchone()["n"]
    assert client.post(endpoint, json=payload).status_code == 422
    assert db.execute("SELECT COUNT(*) AS n FROM learning_events").fetchone()["n"] == before


def test_privacy_gate_block_event_label(client, db):
    client.post("/sensor-event", json={"event_type": "CONG_RIENG_TU", "detail": "Phát hiện 1 khuôn mặt"})
    assert client.get("/events").json()["events"][0]["category_name"] == "Cổng Riêng Tư Chặn Ảnh"


def test_v1_llm_log_requires_device_and_admin(client, db, admin):
    headers, _ = admin
    assert client.post("/api/v1/llm-log", json=EDGE_LOG).status_code == 401
    assert client.post("/api/v1/llm-log", headers=headers, json=EDGE_LOG).status_code == 401
    assert client.get("/api/v1/llm-logs").status_code == 401
    device_id = client.post("/api/v1/devices", headers=headers, json={"name": "Robot log"}).json()["id"]
    token = client.post(f"/api/v1/devices/{device_id}/token", headers=headers).json()["token"]
    assert client.post("/api/v1/llm-log", headers={"Authorization": "Bearer " + token}, json=EDGE_LOG).status_code == 200
    assert client.get("/api/v1/llm-logs", headers=headers).json()["logs"][0]["question"] == EDGE_LOG["question"]


def test_v1_llm_log_stores_session_id_for_device(client, db, admin):
    headers, _ = admin
    device_id = client.post("/api/v1/devices", headers=headers, json={"name": "Robot log theo phiên"}).json()["id"]
    token = client.post(f"/api/v1/devices/{device_id}/token", headers=headers).json()["token"]

    result = client.post(
        "/api/v1/llm-log",
        headers={"Authorization": f"Bearer {token}"},
        json={**EDGE_LOG, "session_id": "Robot_1-Session_2"},
    )
    assert result.status_code == 200
    row = db.execute("SELECT session_id, robot_id FROM llm_call_logs ORDER BY llm_log_id DESC LIMIT 1").fetchone()
    assert row == {"session_id": "Robot_1-Session_2", "robot_id": device_id}


def test_gemini_sends_system_prompt_separately(monkeypatch):
    sent = {}

    def fake_request(url, data, headers):
        sent.update(data)
        return {"candidates": [{"content": {"parts": [{"text": "Con thử nghĩ xem nhé."}]}}],
                "usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 20}}

    monkeypatch.setattr(ai_client.get_settings(), "gemini_api_key", SecretStr("test-key"))
    monkeypatch.setattr(ai_client, "_request", fake_request)
    result = ai_client.gemini_completion("Bạn là Robot gia sư.", "[Vở viết tay nhòe mực] Đọc giúp con")
    assert result == "Con thử nghĩ xem nhé." and result.input_tokens == 300
    assert sent["systemInstruction"] == {"parts": [{"text": "Bạn là Robot gia sư."}]}
    assert sent["contents"] == [{"role": "user", "parts": [{"text": "[Vở viết tay nhòe mực] Đọc giúp con"}]}]


def test_gemini_joins_all_text_parts():
    split = {"candidates": [{"content": {"parts": [
        {"text": "Chào con. Con hỏi", "thoughtSignature": "abc"},
        {"text": " một câu rất thú vị."},
        {"text": "(suy nghĩ nội bộ)", "thought": True},
    ]}}]}
    assert ai_client.gemini_text(split) == "Chào con. Con hỏi một câu rất thú vị."
    with pytest.raises(KeyError):
        ai_client.gemini_text({"candidates": [{"content": {"parts": [{"thoughtSignature": "x"}]}}]})


def test_usage_parsing_openai_and_gemini():
    assert ai_client._usage({"usage": {"prompt_tokens": 10, "completion_tokens": 4}}) == {"input": 10, "output": 4, "image": 0}
    gemini = {"usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 50, "promptTokensDetails": [
        {"modality": "TEXT", "tokenCount": 42}, {"modality": "IMAGE", "tokenCount": 258}]}}
    assert ai_client._usage(gemini) == {"input": 300, "output": 50, "image": 258}
    assert ai_client._usage({"usage": None}) == {"input": 0, "output": 0, "image": 0}
    assert ai_client._usage({"usage": {"prompt_tokens": -3, "completion_tokens": "x"}}) == {"input": 0, "output": 0, "image": 0}
