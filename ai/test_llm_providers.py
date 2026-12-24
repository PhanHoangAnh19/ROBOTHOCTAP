"""Kiểm thử tùy chọn nhà cung cấp LLM (D5 Should: LLM_PROVIDER=gemini|openai|claude).

Không gọi mạng thật: `requests.post` được giả lập. Mặc định không đặt
LLM_PROVIDER phải giữ nguyên 100% hợp đồng Gemini cũ.
"""

from __future__ import annotations

import base64
import copy
import os
import sys

import pytest

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(CURRENT_DIR)
for _path in (PROJECT_ROOT, CURRENT_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from ai.clients import llm_client  # noqa: E402
from ai.clients.llm_client import PageTutorClient  # noqa: E402

GEMINI_OK = {
    "candidates": [{"content": {"parts": [{"text": "Con thử đếm lại xem có mấy cái nha!"}]}}],
    "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 18},
}
OPENAI_OK = {
    "choices": [{"message": {"role": "assistant", "content": "Con làm 3 + 4 = 7 nhé!"}}],
    "usage": {
        "prompt_tokens": 210,
        "completion_tokens": 22,
        "prompt_tokens_details": {"image_tokens": 180},
    },
}
CLAUDE_OK = {
    "content": [
        {"type": "text", "text": "Câu đầu. "},
        {"type": "text", "text": "Câu sau!"},
    ],
    "usage": {"input_tokens": 150, "output_tokens": 31},
}

ENV_KEYS = (
    "LLM_PROVIDER",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "CLAUDE_API_KEY",
    "ANTHROPIC_MODEL",
    "CLAUDE_MODEL",
    "ANTHROPIC_BASE_URL",
    "LLM_TIMEOUT",
    "AI_SESSION_IDLE_SECONDS",
)


@pytest.fixture(autouse=True)
def _clean_provider_env(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    # Không đọc ai/.env thật (có thể chứa khóa Gemini) khi chạy test.
    monkeypatch.setattr(llm_client, "_load_dotenv", lambda *args, **kwargs: None)


class FakeResponse:
    def __init__(self, status_code: int, body=None, text: str = ""):
        self.status_code = status_code
        self._body = body
        self.text = text

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakePost:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.calls.append({
            "url": url,
            "json": copy.deepcopy(json),
            "headers": copy.deepcopy(headers or {}),
            "timeout": timeout,
        })
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class NoNetwork:
    def __init__(self):
        self.calls = []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        raise AssertionError("Không được gọi mạng khi thiếu khóa của provider đã chọn")


# ──────────────────────────────────────────────────────────────────────────────
# 1. Mặc định Gemini giữ nguyên 100% hợp đồng cũ
# ──────────────────────────────────────────────────────────────────────────────

def test_default_provider_is_gemini_and_contract_unchanged(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    fake = FakePost(FakeResponse(200, GEMINI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake)

    tutor = PageTutorClient("Bạn là gia sư.")
    assert tutor.provider == llm_client.DEFAULT_PROVIDER == "gemini"
    assert tutor.provider_label == "Gemini"
    assert tutor.api_key == "gem-key"
    assert tutor.configured is True

    res = tutor.ask_page(b"\xff\xd8jpeg", "2 + 2 bằng mấy ạ?")
    assert res["status"] == "ok"
    assert res["provider"] == "Gemini"
    assert res["model"] == "gemini-3.5-flash-lite"
    assert res["answer"] == "Con thử đếm lại xem có mấy cái nha!"
    assert (res["input_tokens"], res["output_tokens"]) == (120, 18)

    call = fake.calls[0]
    assert "generativelanguage.googleapis.com" in call["url"]
    assert call["headers"]["x-goog-api-key"] == "gem-key"
    assert "gem-key" not in call["url"]
    parts = call["json"]["contents"][-1]["parts"]
    assert parts[0]["inlineData"]["data"] == base64.b64encode(b"\xff\xd8jpeg").decode("ascii")


# ──────────────────────────────────────────────────────────────────────────────
# 2. OpenAI Chat Completions
# ──────────────────────────────────────────────────────────────────────────────

def test_openai_provider_page_then_followup_contract(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-mini")
    fake = FakePost(FakeResponse(200, OPENAI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake)

    tutor = PageTutorClient("PROMPT cô giáo")
    assert tutor.provider == "openai"
    assert tutor.provider_label == "OpenAI"

    res = tutor.ask_page(b"\xff\xd8img", "3 + 4 bằng mấy?")
    assert res["status"] == "ok"
    assert res["provider"] == "OpenAI"
    assert res["model"] == "gpt-4o-mini"
    assert res["answer"] == "Con làm 3 + 4 = 7 nhé!"
    assert (res["input_tokens"], res["output_tokens"], res["image_tokens"]) == (210, 22, 180)
    assert res["committed"] is True and res["session_turns"] == 1
    assert res["session_id"] == tutor.session_id

    call = fake.calls[0]
    assert call["url"] == "https://api.openai.com/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-test"
    assert call["headers"]["Content-Type"] == "application/json"
    assert "sk-test" not in call["url"]
    payload = call["json"]
    assert payload["model"] == "gpt-4o-mini"
    assert payload["max_tokens"] == 1024 and payload["temperature"] == 0.4
    system_text = payload["messages"][0]["content"]
    assert payload["messages"][0]["role"] == "system"
    assert system_text.startswith("PROMPT cô giáo")
    assert llm_client.PAGE_INSTRUCTION in system_text
    user = payload["messages"][-1]
    assert user["role"] == "user"
    assert user["content"] == [
        {"type": "text", "text": "3 + 4 bằng mấy?"},
        {
            "type": "image_url",
            "image_url": {
                "url": "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8img").decode("ascii")
            },
        },
    ]

    followup_fake = FakePost(FakeResponse(200, {
        "choices": [{"message": {"content": "Con xem lại phép cộng nhé."}}],
        "usage": {"prompt_tokens": 80, "completion_tokens": 10},
    }))
    monkeypatch.setattr(llm_client.requests, "post", followup_fake)
    res2 = tutor.ask_followup("Con chưa hiểu chỗ này", system_prompt="PROMPT thầy", salutation="thầy")
    assert res2["status"] == "ok" and res2["committed"] is True and res2["session_turns"] == 2
    msgs = followup_fake.calls[0]["json"]["messages"]
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[1]["content"] == "3 + 4 bằng mấy?"
    assert msgs[2]["content"] == "Con làm 3 + 4 = 7 nhé!"
    assert msgs[3]["content"] == "Con chưa hiểu chỗ này"
    system_follow = msgs[0]["content"]
    assert system_follow.startswith("PROMPT thầy")
    assert llm_client._instruction_for_salutation(
        llm_client.FOLLOWUP_INSTRUCTION, "thầy"
    ) in system_follow
    # Lượt follow-up chỉ gửi chữ, không gửi lại ảnh.
    assert "image_url" not in str(msgs)


def test_openai_accepts_content_text_blocks(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    body = {
        "choices": [{"message": {"content": [
            {"type": "text", "text": "Con "},
            {"type": "text", "text": "giỏi lắm!"},
        ]}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2},
    }
    fake = FakePost(FakeResponse(200, body))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    res = PageTutorClient("P").ask_followup("?")
    assert res["status"] == "ok" and res["answer"] == "Con giỏi lắm!"
    assert res["image_tokens"] == 0


# ──────────────────────────────────────────────────────────────────────────────
# 3. Claude Messages API
# ──────────────────────────────────────────────────────────────────────────────

def test_claude_provider_page_and_followup_contract(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-key")
    monkeypatch.setenv("CLAUDE_MODEL", "claude-3-5-haiku-latest")
    fake = FakePost(FakeResponse(200, CLAUDE_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake)

    tutor = PageTutorClient("PROMPT cô")
    assert tutor.provider == "claude" and tutor.provider_label == "Claude"
    assert tutor.model == "claude-3-5-haiku-latest"

    res = tutor.ask_page(b"\xff\xd8img", "Đọc giúp cô trang này?")
    assert res["status"] == "ok"
    assert res["provider"] == "Claude"
    assert res["answer"] == "Câu đầu. Câu sau!"
    assert (res["input_tokens"], res["output_tokens"]) == (150, 31)
    assert res["committed"] is True and res["session_turns"] == 1

    call = fake.calls[0]
    assert call["url"] == "https://api.anthropic.com/v1/messages"
    assert call["headers"]["x-api-key"] == "ant-key"
    assert call["headers"]["anthropic-version"] == llm_client.ANTHROPIC_VERSION
    assert call["headers"]["Content-Type"] == "application/json"
    assert "ant-key" not in call["url"]
    payload = call["json"]
    assert payload["model"] == "claude-3-5-haiku-latest"
    assert payload["max_tokens"] == 1024 and payload["temperature"] == 0.4
    assert payload["system"].startswith("PROMPT cô")
    assert llm_client.PAGE_INSTRUCTION in payload["system"]
    user = payload["messages"][-1]
    assert user["role"] == "user"
    assert user["content"][0] == {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/jpeg",
            "data": base64.b64encode(b"\xff\xd8img").decode("ascii"),
        },
    }
    assert user["content"][1] == {"type": "text", "text": "Đọc giúp cô trang này?"}

    followup_fake = FakePost(FakeResponse(200, {
        "content": [{"type": "text", "text": "Con thử lại nhé."}],
        "usage": {"input_tokens": 70, "output_tokens": 8},
    }))
    monkeypatch.setattr(llm_client.requests, "post", followup_fake)
    res2 = tutor.ask_followup("Con chưa hiểu")
    assert res2["status"] == "ok" and res2["session_turns"] == 2 and res2["committed"] is True
    msgs = followup_fake.calls[0]["json"]["messages"]
    assert msgs == [
        {"role": "user", "content": "Đọc giúp cô trang này?"},
        {"role": "assistant", "content": "Câu đầu. Câu sau!"},
        {"role": "user", "content": "Con chưa hiểu"},
    ]


def test_claude_alias_uses_claude_key_and_anthropic_model_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("CLAUDE_API_KEY", "ant-key-fallback")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-custom-model")
    fake = FakePost(FakeResponse(200, {
        "content": [{"type": "text", "text": "Dạ!"}],
        "usage": {"input_tokens": 3, "output_tokens": 1},
    }))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    tutor = PageTutorClient("P")
    assert tutor.provider == "claude" and tutor.api_key == "ant-key-fallback"
    assert tutor.model == "claude-custom-model"
    res = tutor.ask_followup("?")
    assert res["status"] == "ok" and res["provider"] == "Claude"
    assert fake.calls[0]["headers"]["x-api-key"] == "ant-key-fallback"
    assert fake.calls[0]["json"]["model"] == "claude-custom-model"


# ──────────────────────────────────────────────────────────────────────────────
# 4. Cấu hình an toàn: alias, fallback, offline, retry, metadata hỏng
# ──────────────────────────────────────────────────────────────────────────────

def test_provider_aliases_and_explicit_argument_override_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    tutor = PageTutorClient("P", provider="openai", model="gpt-custom")
    assert tutor.provider == "openai" and tutor.provider_label == "OpenAI"
    assert tutor.model == "gpt-custom"
    assert llm_client._resolve_provider("Anthropic") == "claude"
    assert llm_client._resolve_provider("GOOGLE") == "gemini"
    assert llm_client._resolve_provider("   ") == "gemini"
    assert llm_client._resolve_provider(None) == "gemini"
    assert llm_client._resolve_provider("provider-la") == "gemini"


def test_unknown_provider_and_garbage_model_fall_back_safely(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "provider-la")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    monkeypatch.setenv("GEMINI_MODEL", "  bad model with space")
    fake = FakePost(FakeResponse(200, GEMINI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    tutor = PageTutorClient("P")
    assert tutor.provider == "gemini" and tutor.provider_label == "Gemini"
    assert tutor.model == llm_client.DEFAULT_MODEL
    assert tutor.ask_page(b"\xff\xd8x", "?")["status"] == "ok"

    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "bad model with space")
    tutor2 = PageTutorClient("P")
    assert tutor2.model == llm_client.DEFAULT_PROVIDER_MODELS["openai"]


@pytest.mark.parametrize("provider,label", [("openai", "OpenAI"), ("claude", "Claude")])
def test_missing_provider_key_is_offline_and_never_reuses_gemini_key(
    monkeypatch, provider, label
):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    monkeypatch.setenv("LLM_PROVIDER", provider)
    fake = NoNetwork()
    monkeypatch.setattr(llm_client.requests, "post", fake)
    tutor = PageTutorClient("P")
    assert tutor.api_key == "" and tutor.configured is False
    res = tutor.ask_page(b"\xff\xd8x", "?")
    assert res["status"] == "offline"
    assert res["provider"] == label
    assert res["answer"].startswith("[Chế độ Offline]")
    assert tutor.turns == 0
    assert fake.calls == []


@pytest.mark.parametrize("provider,key_env,ok_body", [
    ("openai", "OPENAI_API_KEY", OPENAI_OK),
    ("claude", "ANTHROPIC_API_KEY", CLAUDE_OK),
])
def test_remote_provider_retries_429_then_succeeds(monkeypatch, provider, key_env, ok_body):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv(key_env, "secret-key")
    fake = FakePost(FakeResponse(429), FakeResponse(200, ok_body))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _seconds: None)
    tutor = PageTutorClient("P")
    res = tutor.ask_page(b"\xff\xd8x", "?")
    assert res["status"] == "ok" and len(fake.calls) == 2
    assert tutor.turns == 1
    assert "secret-key" not in fake.calls[0]["url"]
    assert "secret-key" not in fake.calls[1]["url"]


@pytest.mark.parametrize("provider,key_env", [
    ("openai", "OPENAI_API_KEY"),
    ("claude", "ANTHROPIC_API_KEY"),
])
def test_remote_provider_non_retryable_400_stops_after_one_call(monkeypatch, provider, key_env):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv(key_env, "secret-key")
    fake = FakePost(FakeResponse(400, {"error": {"message": "bad request"}}))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _seconds: pytest.fail("không được ngủ"))
    tutor = PageTutorClient("P")
    res = tutor.ask_page(b"\xff\xd8x", "?")
    assert res["status"] == "error" and res["answer"].startswith("[Lỗi kết nối]")
    assert len(fake.calls) == 1 and tutor.turns == 0


@pytest.mark.parametrize("provider,key_env,bad_body", [
    ("openai", "OPENAI_API_KEY", {
        "choices": [{"message": {"content": "ok"}}],
        "usage": {"prompt_tokens": "khong-phai-so"},
    }),
    ("claude", "ANTHROPIC_API_KEY", {
        "content": [{"type": "text", "text": "ok"}],
        "usage": {"input_tokens": "khong-phai-so"},
    }),
])
def test_bad_usage_metadata_does_not_commit_turn_for_remote_provider(
    monkeypatch, provider, key_env, bad_body
):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv(key_env, "secret-key")
    fake = FakePost(FakeResponse(200, bad_body), FakeResponse(200, bad_body))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _seconds: None)
    tutor = PageTutorClient("P")
    res = tutor.ask_page(b"\xff\xd8x", "?")
    assert res["status"] == "error" and tutor.turns == 0
    assert len(fake.calls) == 2


def test_response_parsers_reject_empty_or_malformed_bodies():
    with pytest.raises(KeyError):
        llm_client._openai_response({"choices": [{"message": {"content": "   "}}]})
    with pytest.raises(KeyError):
        llm_client._openai_response({"choices": []})
    with pytest.raises(KeyError):
        llm_client._claude_response({"content": []})
    with pytest.raises(KeyError):
        llm_client._claude_response({"content": "   "})
    text, usage = llm_client._openai_response({
        "choices": [{"message": {"content": "A"}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2},
    })
    assert text == "A" and usage == {"input_tokens": 5, "output_tokens": 2, "image_tokens": 0}
    text, usage = llm_client._claude_response({
        "content": [{"type": "text", "text": "B"}],
        "usage": {"input_tokens": 6, "output_tokens": 3},
    })
    assert text == "B" and usage == {"input_tokens": 6, "output_tokens": 3, "image_tokens": 0}
