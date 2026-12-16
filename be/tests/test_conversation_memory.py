"""Issue #21: kiểm tra SQL thật và payload nhà cung cấp, không gọi LLM ngoài."""
import uuid

import pytest
from pydantic import SecretStr

from app.platform import ai_client
from app.repositories import llm_log_repository
from app.services import prompt_service, provider_service


def session():
    return "memory-" + uuid.uuid4().hex


@pytest.fixture(params=["gemini", "openai-env", "openai-db"])
def upstream(request, monkeypatch):
    sent = []
    settings = ai_client.get_settings()
    monkeypatch.setattr(settings, "llm_base_url", "https://example.invalid/v1" if request.param == "openai-env" else "")
    monkeypatch.setattr(settings, "gemini_api_key", SecretStr("unused"))
    provider = {"base_url": "https://example.invalid/v1", "encrypted_api_key": "unused",
                "model": "test-model", "name": "Test provider"}
    monkeypatch.setattr(provider_service.repository, "active", lambda connection: provider if request.param == "openai-db" else None)
    monkeypatch.setattr(provider_service, "decrypt_api_key", lambda encrypted: "unused")

    def fake_request(url, data, headers):
        sent.append(data)
        return {"choices": [{"message": {"content": "Gợi ý tiếp theo"}}],
                "candidates": [{"content": {"parts": [{"text": "Gợi ý tiếp theo"}]}}]}

    monkeypatch.setattr(ai_client, "_request", fake_request)
    return request.param, sent


def user_model_pairs(upstream):
    kind, sent = upstream
    if kind == "gemini":
        return [(item["role"], item["parts"][0]["text"]) for item in sent[-1]["contents"]]
    return [("model" if item["role"] == "assistant" else item["role"], item["content"])
            for item in sent[-1]["messages"] if item["role"] != "system"]


def test_two_turns_keep_roles_and_system_separate(client, db, upstream):
    sid = session()
    for question in ["35 + 19", "rồi sao nữa robot?"]:
        assert client.post("/ask-ai", json={"question": question, "mode": "DAY_HOC", "session_id": sid}).status_code == 200
    assert user_model_pairs(upstream) == [("user", "35 + 19"), ("model", "Gợi ý tiếp theo"), ("user", "rồi sao nữa robot?")]
    kind, sent = upstream
    if kind == "gemini":
        assert sent[0]["systemInstruction"] == sent[1]["systemInstruction"]
        assert set(sent[-1]) == {"systemInstruction", "contents"}
    else:
        assert sent[0]["messages"][0] == sent[1]["messages"][0]
        assert sent[-1]["messages"][0]["role"] == "system"
    assert len(llm_log_repository.conversation_history(db, sid)) == 2


def test_latest_five_turns_in_chronological_order(client, db, upstream):
    sid = session()
    for i in range(7):
        llm_log_repository.insert(db, "server", "DAY_HOC", f"Q{i}", f"A{i}", "ok", session_id=sid)
    assert client.post("/ask-ai", json={"question": "next", "session_id": sid}).status_code == 200
    expected = [(role, f"{prefix}{i}") for i in range(2, 7) for role, prefix in [("user", "Q"), ("model", "A")]]
    assert user_model_pairs(upstream) == expected + [("user", "next")]


def test_sessions_are_isolated_and_no_session_loads_nothing(client, db, upstream, monkeypatch):
    first, second = session(), session()
    llm_log_repository.insert(db, "server", "DAY_HOC", "secret first question", "first answer", "ok", session_id=first)
    assert client.post("/ask-ai", json={"question": "new session", "session_id": second}).status_code == 200
    assert user_model_pairs(upstream) == [("user", "new session")]
    assert client.post("/ask-ai", json={"question": "continue", "session_id": first}).status_code == 200
    assert user_model_pairs(upstream) == [("user", "secret first question"), ("model", "first answer"), ("user", "continue")]

    def forbidden_lookup(*args):
        pytest.fail("Request không session_id không được nạp lịch sử")

    monkeypatch.setattr(llm_log_repository, "conversation_history", forbidden_lookup)
    for payload in [{"question": "legacy"}, {"question": "legacy", "session_id": None}]:
        assert client.post("/ask-ai", json=payload).status_code == 200
        assert user_model_pairs(upstream) == [("user", "legacy")]
        kind, sent = upstream
        original_prompt = prompt_service.resolve(db, "GIAI_TOAN")[1]
        if kind == "gemini":
            assert sent[-1]["systemInstruction"] == {"parts": [{"text": original_prompt}]}
        else:
            assert sent[-1]["messages"][0] == {"role": "system", "content": original_prompt}
    assert db.execute("SELECT session_id FROM llm_call_logs ORDER BY llm_log_id DESC LIMIT 1").fetchone()["session_id"] is None


def test_error_offline_and_expired_turns_are_excluded(client, db, upstream):
    sid = session()
    for status in ["error", "offline", "ok"]:
        log_id = llm_log_repository.insert(db, "server", "DAY_HOC", status, "excluded", status, session_id=sid)
        if status == "ok":
            db.execute("UPDATE llm_call_logs SET occurred_at = clock_timestamp() - INTERVAL '31 minutes' WHERE llm_log_id = %s", (log_id,))
    valid = llm_log_repository.insert(db, "server", "DAY_HOC", "recent", "included", "ok", session_id=sid)
    db.execute("UPDATE llm_call_logs SET occurred_at = clock_timestamp() - INTERVAL '29 minutes' WHERE llm_log_id = %s", (valid,))
    assert client.post("/ask-ai", json={"question": "next", "session_id": sid}).status_code == 200
    assert user_model_pairs(upstream) == [("user", "recent"), ("model", "included"), ("user", "next")]


@pytest.mark.parametrize("sid", ["", "x" * 65, "space id", "abc\n", "có-dấu", "a/b", 123, [], "data:image/png;base64,abc"])
def test_invalid_session_returns_422_without_writes(client, db, sid):
    before = [db.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"] for table in ["learning_events", "llm_call_logs"]]
    assert client.post("/ask-ai", json={"question": "test", "session_id": sid}).status_code == 422
    after = [db.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"] for table in ["learning_events", "llm_call_logs"]]
    assert before == after


def test_session_64_characters_is_allowed(client, db, upstream):
    sid = "Ab9_-" + "x" * 59
    assert client.post("/ask-ai", json={"question": "hello", "session_id": sid}).status_code == 200
    assert len(llm_log_repository.conversation_history(db, sid)) == 1


@pytest.mark.parametrize("payload", [
    {"question": "data:image/png;base64,abc"},
    {"question": "A" * 300},
    {"question": "test", "image": "abc"},
])
def test_session_keeps_q11_and_extra_forbid(client, db, payload):
    before = [db.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"] for table in ["learning_events", "llm_call_logs"]]
    assert client.post("/ask-ai", json={**payload, "session_id": session()}).status_code == 422
    after = [db.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"] for table in ["learning_events", "llm_call_logs"]]
    assert before == after
