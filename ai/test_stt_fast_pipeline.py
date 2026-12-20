"""Kiểm chứng chéo gói tăng tốc phản hồi (OpenCode):

1. LLM nhanh: `thinkingConfig={"thinkingBudget": 0}` cho Gemini 2.5/3.5 và tự
   gọi lại không kèm field khi model trả HTTP 400 (không chờ, không lặp vô hạn).
2. Cô lập riêng tư G5: `--cloud-stt`/`cloud_stt=True` chỉ được gọi Gemini Audio
   khi `allow_cloud=True`; tâm sự / thư ba mẹ / callback lỗi phải khóa offline
   (fail-closed), PCM chỉ nằm trong RAM (không ghi đĩa).
3. Sentence Pipelining của `tts_speaker`: tách câu tiếng Việt, phát câu đầu
   trước khi tổng hợp xong câu cuối, giữ nguyên câu chữ làm repeat text.
"""

from __future__ import annotations

import ast
import inspect
import io
import os
import sys
import threading
import time
import types
import wave

import pytest
import requests

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(CURRENT_DIR)
for _path in (PROJECT_ROOT, CURRENT_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from ai.audio import mic_listener, stt_worker, tts_speaker  # noqa: E402
from ai.audio.mic_listener import MicVoiceController  # noqa: E402
from ai.audio.stt_worker import WhisperSTTClient, clean_transcript, pcm_to_wav_bytes  # noqa: E402
from ai.clients import llm_client  # noqa: E402
from ai.clients.llm_client import PageTutorClient  # noqa: E402


# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

GEMINI_OK = {
    "candidates": [{"content": {"parts": [{"text": "Con thử đếm lại xem có mấy cái nha!"}]}}],
    "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 18},
}
GEMINI_OK_TEXT = "Con thử đếm lại xem có mấy cái nha!"


def _tone_chunk(amplitude: int = 2400, samples: int = 1600) -> bytes:
    import array

    arr = array.array("h", [amplitude if i % 2 == 0 else -amplitude for i in range(samples)])
    if sys.byteorder != "little":
        arr.byteswap()
    return arr.tobytes()


def _real_wav(seconds: float = 0.05, rate: int = 16000) -> bytes:
    frames = int(rate * seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x01" * frames)
    return buf.getvalue()


class FakeResponse:
    def __init__(self, status_code: int, body=None, text: str = ""):
        self.status_code = status_code
        self._body = body
        self.text = text
        self.ok = 200 <= status_code < 300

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

    def __call__(self, url, json=None, headers=None, timeout=None, **kwargs):
        import copy
        self.calls.append({"url": url, "json": copy.deepcopy(json),
                           "headers": headers or {}, "timeout": timeout})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _make_tutor(model: str = "gemini-3.5-flash-lite") -> PageTutorClient:
    tutor = PageTutorClient("Bạn là gia sư.", model=model)
    tutor.api_key = "test-key"
    return tutor


def _payload_generation_config(fake: FakePost, index: int = 0) -> dict:
    return fake.calls[index]["json"]["generationConfig"]


def _thinking_rejection() -> FakeResponse:
    return FakeResponse(
        400,
        {"error": {"message": "Invalid JSON payload received. Unknown name \"thinkingConfig\" at 'generation_config'"}},
        text='{"error":{"message":"Invalid JSON payload received. Unknown name \\"thinkingConfig\\" at \'generation_config\'"}}',
    )


# ──────────────────────────────────────────────────────────────────────────────
# 1. LLM fast thinking + fallback 400
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("model", [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-flash-lite-latest",
])
def test_fast_llm_sends_thinking_budget_zero_and_foreground_answer(monkeypatch, model):
    fake = FakePost(FakeResponse(200, GEMINI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _s: pytest.fail("không được chờ khi gọi nhanh"))
    res = _make_tutor(model).ask_page(b"\xff\xd8jpeg", "Con làm bài này sao ạ?")
    assert res["status"] == "ok" and res["answer"] == GEMINI_OK_TEXT
    assert isinstance(res["llm_latency_ms"], int) and res["llm_latency_ms"] >= 0
    cfg = _payload_generation_config(fake)
    assert cfg["thinkingConfig"] == {"thinkingBudget": 0}
    assert cfg["maxOutputTokens"] == 1024 and cfg["temperature"] == 0.4


def test_non_fast_model_never_receives_thinking_config(monkeypatch):
    fake = FakePost(FakeResponse(200, GEMINI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    res = _make_tutor("gemini-2.0-flash").ask_page(b"\xff\xd8jpeg", "?")
    assert res["status"] == "ok"
    assert "thinkingConfig" not in _payload_generation_config(fake)


def test_llm_400_thinking_rejection_retries_immediately_without_field_and_remembers(monkeypatch):
    fake = FakePost(_thinking_rejection(), FakeResponse(200, GEMINI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _s: pytest.fail("không được ngủ khi fallback 400"))
    tutor = _make_tutor("gemini-3.5-flash-lite")
    res = tutor.ask_page(b"\xff\xd8jpeg", "Câu 1?")
    assert res["status"] == "ok" and len(fake.calls) == 2
    assert "thinkingConfig" in _payload_generation_config(fake, 0)
    assert "thinkingConfig" not in _payload_generation_config(fake, 1)
    assert "gemini-3.5-flash-lite" in fake.calls[0]["url"]
    assert "gemini-3.5-flash-lite" in fake.calls[1]["url"]

    # Lượt sau nhớ model không hỗ trợ → gửi thẳng 1 request không kèm thinkingConfig.
    fake2 = FakePost(FakeResponse(200, GEMINI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake2)
    res2 = tutor.ask_followup("Câu 2?")
    assert res2["status"] == "ok" and len(fake2.calls) == 1
    assert "thinkingConfig" not in _payload_generation_config(fake2)


def test_llm_400_thinking_rejection_detected_from_json_body(monkeypatch):
    rejection = FakeResponse(400, {"error": {"message": 'Unknown name "thinkingConfig" in generation_config'}})
    rejection.text = ""
    fake = FakePost(rejection, FakeResponse(200, GEMINI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _s: pytest.fail("không được ngủ"))
    res = _make_tutor("gemini-2.5-flash").ask_page(b"\xff\xd8jpeg", "?")
    assert res["status"] == "ok" and len(fake.calls) == 2
    assert "thinkingConfig" in _payload_generation_config(fake, 0)
    assert "thinkingConfig" not in _payload_generation_config(fake, 1)


def test_llm_400_unrelated_error_is_not_retried(monkeypatch):
    fake = FakePost(FakeResponse(400, {"error": {"message": "API key not valid"}}, text="API key not valid"))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _s: pytest.fail("không được retry lỗi 400 khác"))
    res = _make_tutor("gemini-3.5-flash-lite").ask_page(b"\xff\xd8jpeg", "?")
    assert res["status"] == "error" and len(fake.calls) == 1
    assert "thinkingConfig" in _payload_generation_config(fake)


def test_llm_400_generic_invalid_argument_retries_without_thinking_and_remembers(monkeypatch):
    """Thực tế Gemini 3.5 Flash Lite trả 400 INVALID_ARGUMENT chung khi gửi thinkingBudget=0."""
    rejection = FakeResponse(
        400,
        {"error": {"code": 400, "message": "Request contains an invalid argument.", "status": "INVALID_ARGUMENT"}},
        text='{"error": {"code": 400, "message": "Request contains an invalid argument.", "status": "INVALID_ARGUMENT"}}',
    )
    fake = FakePost(rejection, FakeResponse(200, GEMINI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _s: pytest.fail("không được ngủ khi thử lại không thinkingConfig"))
    tutor = _make_tutor("gemini-3.5-flash-lite")
    res = tutor.ask_page(b"\xff\xd8jpeg", "2 + 2 bằng mấy?")
    assert res["status"] == "ok" and len(fake.calls) == 2
    assert "thinkingConfig" in _payload_generation_config(fake, 0)
    assert "thinkingConfig" not in _payload_generation_config(fake, 1)

    fake2 = FakePost(FakeResponse(200, GEMINI_OK))
    monkeypatch.setattr(llm_client.requests, "post", fake2)
    assert tutor.ask_followup("Câu tiếp?")["status"] == "ok"
    assert len(fake2.calls) == 1
    assert "thinkingConfig" not in _payload_generation_config(fake2)


def test_llm_400_generic_invalid_argument_still_fails_after_one_retry(monkeypatch):
    """Nếu bỏ thinkingConfig vẫn 400 (lỗi thật) thì dừng sau đúng 2 lần gọi, không lặp vô hạn."""
    generic_400 = FakeResponse(
        400,
        {"error": {"code": 400, "message": "Request contains an invalid argument.", "status": "INVALID_ARGUMENT"}},
    )
    fake = FakePost(generic_400, generic_400)
    monkeypatch.setattr(llm_client.requests, "post", fake)
    monkeypatch.setattr(llm_client.time, "sleep", lambda _s: pytest.fail("không được ngủ"))
    res = _make_tutor("gemini-3.5-flash-lite").ask_page(b"\xff\xd8jpeg", "?")
    assert res["status"] == "error" and len(fake.calls) == 2
    assert "thinkingConfig" in _payload_generation_config(fake, 0)
    assert "thinkingConfig" not in _payload_generation_config(fake, 1)


def test_llm_404_falls_back_to_next_fast_model(monkeypatch):
    fake = FakePost(
        FakeResponse(404, {"error": {"message": "models/old is not found"}}, text="not found"),
        FakeResponse(200, GEMINI_OK),
    )
    monkeypatch.setattr(llm_client.requests, "post", fake)
    tutor = _make_tutor("gemini-2.5-flash")
    res = tutor.ask_page(b"\xff\xd8jpeg", "?")
    assert res["status"] == "ok" and res["model"] == "gemini-3.5-flash-lite"
    assert len(fake.calls) == 2
    for idx in (0, 1):
        assert _payload_generation_config(fake, idx)["thinkingConfig"] == {"thinkingBudget": 0}
    assert tutor.model == "gemini-3.5-flash-lite"


def test_fast_thinking_config_helper_only_matches_conversation_models():
    assert llm_client._fast_thinking_config("gemini-3.5-flash-lite") == {"thinkingBudget": 0}
    assert llm_client._fast_thinking_config("gemini-2.5-flash") == {"thinkingBudget": 0}
    assert llm_client._fast_thinking_config("gemini-flash-lite-latest") == {"thinkingBudget": 0}
    assert llm_client._fast_thinking_config("gemini-2.0-flash") is None
    assert llm_client._fast_thinking_config("gemini-1.5-pro") is None
    assert llm_client._fast_thinking_config("") is None


# ──────────────────────────────────────────────────────────────────────────────
# 2. STT: cloud opt-in + G5 isolation + PCM trong RAM
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("env_value,expected", [("", False), ("0", False), ("1", True), ("true", True)])
def test_cloud_stt_is_opt_in_via_env(monkeypatch, env_value, expected):
    monkeypatch.delenv("ROBOT_DISABLE_STT", raising=False)
    if env_value:
        monkeypatch.setenv("ROBOT_CLOUD_STT", env_value)
    else:
        monkeypatch.delenv("ROBOT_CLOUD_STT", raising=False)
    assert WhisperSTTClient(python_bin=sys.executable).cloud_stt_enabled is expected


def test_explicit_cloud_stt_false_overrides_env_and_disable_env_wins(monkeypatch):
    monkeypatch.setenv("ROBOT_CLOUD_STT", "1")
    monkeypatch.delenv("ROBOT_DISABLE_STT", raising=False)
    assert WhisperSTTClient(python_bin=sys.executable, cloud_stt=False).cloud_stt_enabled is False
    assert WhisperSTTClient(python_bin=sys.executable, cloud_stt=True).cloud_stt_enabled is True
    monkeypatch.setenv("ROBOT_DISABLE_STT", "1")
    disabled = WhisperSTTClient(python_bin=sys.executable, cloud_stt=True)
    assert disabled.cloud_stt_enabled is False and disabled.available is False


def test_cloud_stt_branch_never_called_when_allow_cloud_false(monkeypatch):
    client = WhisperSTTClient(python_bin=None, cloud_stt=True)
    client._disabled = False  # cho phép nhánh cloud dù không có worker offline
    called = []

    def fake_cloud(pcm, sample_rate=16000):
        called.append((pcm, sample_rate))
        return "Cô ơi giải bài hai"

    monkeypatch.setattr(client, "_transcribe_gemini_audio", fake_cloud)
    pcm = _tone_chunk()

    # Tâm sự / thư ba mẹ / D6: allow_cloud=False → tuyệt đối không gọi Gemini Audio.
    assert client.transcribe_pcm(pcm, sample_rate=16000, allow_cloud=False) == ""
    assert called == []

    # Khi được phép rõ ràng mới gọi cloud.
    assert client.transcribe_pcm(pcm, sample_rate=16000, allow_cloud=True) == "Cô ơi giải bài hai"
    assert called == [(pcm, 16000)]
    assert client.last_latency_ms >= 0.0


def test_gemini_audio_without_key_never_calls_network(monkeypatch):
    client = WhisperSTTClient(python_bin=None, cloud_stt=True)
    monkeypatch.setattr(stt_worker, "_load_env_key", lambda _name: "")
    monkeypatch.setattr(
        stt_worker, "requests", types.SimpleNamespace(post=lambda *a, **k: pytest.fail("không được gọi mạng")),
        raising=False,
    )
    assert client._transcribe_gemini_audio(_tone_chunk()) is None


def test_gemini_audio_success_sends_wav_in_ram_and_cleans_text(monkeypatch):
    client = WhisperSTTClient(python_bin=None, cloud_stt=True)
    monkeypatch.setattr(stt_worker, "_load_env_key", lambda _name: "test-key")
    fake = FakePost(FakeResponse(200, {
        "candidates": [{"content": {"parts": [{"text": "  Cô ơi giải bài hai  "}]}}],
    }))
    monkeypatch.setattr(requests, "post", fake)
    pcm = _tone_chunk() + b"\x7f"  # lẻ byte cũng phải được cắt gọn trong RAM
    out = client._transcribe_gemini_audio(pcm, sample_rate=16000)
    assert out == "Cô ơi giải bài hai"
    assert len(fake.calls) == 1
    payload = fake.calls[0]["json"]
    part = payload["contents"][0]["parts"][1]["inline_data"]
    assert part["mime_type"] == "audio/wav"
    raw_wav = stt_worker.base64.b64decode(part["data"])
    assert raw_wav[:4] == b"RIFF" and raw_wav[8:12] == b"WAVE"
    with wave.open(io.BytesIO(raw_wav), "rb") as wf:
        assert wf.getframerate() == 16000 and wf.getnchannels() == 1
    assert client.last_error == "" and "gemini-audio" in client.active_engine


@pytest.mark.parametrize("bad_text", [
    "Cảm ơn các bạn đã theo dõi",
    "Hẹn gặp lại các bạn trong những video tiếp theo",
    "ừ",
])
def test_gemini_audio_filters_hallucination_and_keeps_offline_fallback(monkeypatch, bad_text):
    client = WhisperSTTClient(python_bin=None, cloud_stt=True)
    client._disabled = False
    monkeypatch.setattr(stt_worker, "_load_env_key", lambda _name: "test-key")
    fake = FakePost(FakeResponse(200, {
        "candidates": [{"content": {"parts": [{"text": bad_text}]}}],
    }))
    monkeypatch.setattr(requests, "post", fake)
    assert client._transcribe_gemini_audio(_tone_chunk()) == ""
    assert clean_transcript(bad_text) == ""


def test_gemini_audio_network_or_http_error_returns_none_for_offline_fallback(monkeypatch):
    client = WhisperSTTClient(python_bin=None, cloud_stt=True)
    client._disabled = False
    monkeypatch.setattr(stt_worker, "_load_env_key", lambda _name: "test-key")

    monkeypatch.setattr(
        requests, "post",
        lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("offline")),
    )
    assert client._transcribe_gemini_audio(_tone_chunk()) is None
    assert "offline" in client.last_error.lower() or "ConnectionError" in client.last_error

    fake_http = FakePost(FakeResponse(503, {"error": "down"}))
    monkeypatch.setattr(requests, "post", fake_http)
    assert client._transcribe_gemini_audio(_tone_chunk()) is None
    assert "503" in client.last_error

    # Không còn worker offline và cloud thất bại → trả rỗng an toàn, không crash.
    monkeypatch.setattr(client, "_transcribe_gemini_audio", lambda pcm, sample_rate=16000: None)
    assert client.transcribe_pcm(_tone_chunk(), allow_cloud=True) == ""


def test_pcm_to_wav_bytes_is_pure_ram_and_handles_odd_length():
    wav = pcm_to_wav_bytes(b"\x00\x01" * 160 + b"\x7f", sample_rate=16000)
    assert wav.startswith(b"RIFF") and wav[8:12] == b"WAVE"
    with wave.open(io.BytesIO(wav), "rb") as wf:
        assert wf.getnframes() == 160 and wf.getframerate() == 16000


def _make_mic_stt(calls):
    class FakeSTT:
        available = True
        last_error = ""

        def transcribe_pcm(self, pcm, sample_rate=16000, language="vi", **kwargs):
            calls.append(dict(kwargs))
            return "Cô ơi giải bài hai"

    return FakeSTT()


def test_mic_controller_forwards_allow_cloud_false_in_private_mode():
    calls = []
    state = {"allow": False}
    transcripts = []
    controller = MicVoiceController(
        _make_mic_stt(calls),
        transcripts.append,
        allow_cloud_fn=lambda: state["allow"],
        echo_guard_seconds=0.0,
        record_fn=lambda **_kw: (_tone_chunk(), {"speech_detected": True, "duration_s": 0.4}),
    )
    controller._listen_and_dispatch(manual=True)
    state["allow"] = True
    controller._listen_and_dispatch(manual=True)
    assert [c.get("allow_cloud") for c in calls] == [False, True]
    assert transcripts == ["Cô ơi giải bài hai", "Cô ơi giải bài hai"]


def test_mic_controller_allow_cloud_callback_error_fails_closed():
    """Callback xác định vùng riêng tư lỗi → phải khóa cloud (fail-closed), không chết thread."""
    calls = []

    def broken_allow():
        raise RuntimeError("state lỗi")

    controller = MicVoiceController(
        _make_mic_stt(calls),
        lambda _text: None,
        allow_cloud_fn=broken_allow,
        echo_guard_seconds=0.0,
        record_fn=lambda **_kw: (_tone_chunk(), {"speech_detected": True, "duration_s": 0.4}),
    )
    controller._listen_and_dispatch(manual=True)
    assert len(calls) == 1 and calls[0].get("allow_cloud") is False


def test_mic_controller_backward_compatible_with_stt_without_allow_cloud_kwarg():
    seen = []

    class LegacySTT:
        available = True
        last_error = ""

        def transcribe_pcm(self, pcm, sample_rate=16000, language="vi"):
            seen.append((sample_rate, language))
            return "Cô ơi"

    controller = MicVoiceController(
        LegacySTT(),
        lambda _text: None,
        allow_cloud_fn=lambda: False,
        echo_guard_seconds=0.0,
        record_fn=lambda **_kw: (_tone_chunk(), {"speech_detected": True}),
    )
    controller._listen_and_dispatch(manual=True)
    assert seen == [(16000, "vi")]


def test_slow_speaker_silence_window_extended_for_endpointing():
    assert mic_listener.DEFAULT_SILENCE_SECONDS >= 1.0


# ──────────────────────────────────────────────────────────────────────────────
# 3. Sentence Pipelining trong tts_speaker
# ──────────────────────────────────────────────────────────────────────────────

def test_split_speech_sentences_keeps_all_words_and_splits_long_utterance():
    split = getattr(tts_speaker, "_split_speech_sentences", None)
    assert callable(split), "Thiếu helper _split_speech_sentences"
    text = (
        "Con làm đúng rồi đó nha. Giỏi quá trời luôn nè! "
        "Bây giờ con thử làm tiếp bài số ba xem sao nhé?"
    )
    parts = split(text)
    assert len(parts) == 3
    assert " ".join(parts).split() == text.split()
    assert parts[0].endswith("nha.") and parts[1].endswith("nè!") and parts[2].endswith("nhé?")


def test_split_speech_sentences_single_sentence_and_short_fragments():
    split = getattr(tts_speaker, "_split_speech_sentences", None)
    assert callable(split)
    assert split("Cô ơi con làm xong rồi nha.") == []
    # Câu quá ngắn không nên tách thành mảnh rời rạc kiểu "A. B. C."
    text = "A. B. C là ba chữ cái đầu tiên trong bảng chữ cái tiếng Việt đó con."
    assert split(text) == []
    # Mảnh ngắn đầu câu được gộp vào câu dài kế tiếp, không làm mất chữ nào.
    merged = split("Ừ. Con thử làm tiếp bài số ba xem sao nhé! Rồi con kể cô nghe kết quả nữa nha con.")
    assert len(merged) == 2
    assert " ".join(merged).split() == "Ừ. Con thử làm tiếp bài số ba xem sao nhé! Rồi con kể cô nghe kết quả nữa nha con.".split()


def _make_speaker(vieneu):
    speaker = tts_speaker.VietnameseSpeaker.__new__(tts_speaker.VietnameseSpeaker)
    speaker._queue = __import__("queue").Queue(maxsize=4)
    speaker._stop = threading.Event()
    speaker._repeat_lock = threading.Lock()
    speaker._voice_profile_lock = threading.RLock()
    speaker._repeat_generation = 0
    speaker._last_repeatable = None
    speaker._vieneu = vieneu
    speaker._vieneu_voice = "Trúc Ly"
    speaker._vieneu_speed = 1.0
    speaker._prefer_cloud = False
    speaker._cloud_key = ""
    speaker._cloud_voice = "Sulafat"
    speaker._cloud_model = "gemini-3.8-flash-lite-tts"
    speaker._cloud_retry_at = 0.0
    speaker._cloud_model_retry_at = {}
    speaker._cloud_cache = {}
    speaker._cloud_cache_source = {}
    speaker._last_cloud_source = ""
    speaker._offline_pitch = 1.0
    speaker._offline_tempo = 1.0
    speaker._voice_profile_generation = 0
    speaker._voice_style_hint = ""
    speaker._voice_bilingual = False
    speaker._voice_salutation = "cô"
    speaker._last_spoken_text = ""
    speaker._last_spoken_at = 0.0
    speaker._spoken_text_lock = threading.Lock()
    speaker._edge = None
    speaker._edge_player = None
    speaker._engines = []
    speaker._players = [["pw-play", "-"]]
    speaker._ready = True
    speaker.last_spoken_source = ""
    return speaker


def test_sentence_pipelining_plays_first_sentence_before_last_is_synthesized(monkeypatch):
    events: list[tuple] = []
    sentences = [
        "Câu thứ nhất đã đủ dài để cô bắt đầu đọc ngay cho con nghe.",
        "Câu thứ hai cũng đủ dài để tổng hợp trong lúc loa đang phát câu một.",
        "Câu thứ ba là câu cuối cùng cần đọc cho con nghe xong hết nhé.",
    ]
    full_text = " ".join(sentences)

    class SlowVieNeu:
        available = True

        def synthesize(self, text, voice="", speed=1.0, **kwargs):
            idx = next((i for i, s in enumerate(sentences) if s.strip() in text), 0)
            events.append(("synth-start", idx))
            time.sleep(0.08)
            events.append(("synth-done", idx))
            return _real_wav(0.02)

    speaker = _make_speaker(SlowVieNeu())

    def fake_play(audio):
        events.append(("play-start", len([e for e in events if e[0] == "play-start"])))
        time.sleep(0.03)
        events.append(("play-done", len([e for e in events if e[0] == "play-done"])))
        return True

    monkeypatch.setattr(speaker, "_play_wav", fake_play)
    assert speaker._speak_vieneu_pipelined(full_text) is True

    synth_starts = [i for i, e in enumerate(events) if e[0] == "synth-start"]
    play_starts = [i for i, e in enumerate(events) if e[0] == "play-start"]
    assert len(synth_starts) == 3 and len(play_starts) == 3, events
    # Pipelining: câu 1 phải được phát TRƯỚC khi câu 3 bắt đầu tổng hợp.
    assert play_starts[0] < synth_starts[2], events
    # Thứ tự câu được giữ nguyên từ đầu đến cuối.
    assert [events[i][1] for i in synth_starts] == [0, 1, 2]
    assert [events[i][1] for i in play_starts] == [0, 1, 2]
    assert speaker.last_spoken_source.startswith("VieNeu v3nano")
    # Full utterance vẫn được nhớ để phát lại / chống echo.
    assert speaker.last_spoken_text == full_text


def test_sentence_pipelining_helper_returns_none_for_single_sentence_or_unavailable_engine():
    speaker = _make_speaker(None)
    assert hasattr(speaker, "_speak_vieneu_pipelined"), "Thiếu _speak_vieneu_pipelined"
    assert speaker._speak_vieneu_pipelined("Một câu thôi nhưng cũng khá dài để đọc cho con nghe nha.") is None
    speaker2 = _make_speaker(types.SimpleNamespace(available=False))
    assert speaker2._speak_vieneu_pipelined(
        "Câu một đủ dài để tách riêng ra nhé. Câu hai cũng đủ dài để tách riêng ra luôn nha."
    ) is None


def test_sentence_pipelining_falls_back_when_first_synthesis_fails(monkeypatch):
    class FailingVieNeu:
        available = True

        def __init__(self):
            self.calls = 0

        def synthesize(self, text, voice="", speed=1.0, **kwargs):
            self.calls += 1
            raise RuntimeError("worker lỗi")

    speaker = _make_speaker(FailingVieNeu())
    monkeypatch.setattr(speaker, "_play_wav", lambda _audio: True)
    # Engine lỗi → trả False để runner đi tiếp chuỗi dự phòng, không crash.
    assert speaker._speak(
        "Câu thứ nhất đã đủ dài để tách riêng ra nha. Câu thứ hai cũng đủ dài để tách riêng ra luôn đó."
    ) is False
    assert speaker._vieneu.calls >= 1


# ──────────────────────────────────────────────────────────────────────────────
# 4. main_monitor: --cloud-stt opt-in + G5 (phân tích AST, không cần phần cứng)
# ──────────────────────────────────────────────────────────────────────────────

def _monitor_source() -> str:
    with open(os.path.join(CURRENT_DIR, "main_monitor.py"), encoding="utf-8") as f:
        return f.read()


def test_main_monitor_run_monitor_defaults_cloud_stt_off_and_exposes_flag():
    from ai import main_monitor

    sig = inspect.signature(main_monitor.run_monitor)
    assert "cloud_stt" in sig.parameters
    assert sig.parameters["cloud_stt"].default is False
    src = _monitor_source()
    assert "--cloud-stt" in src
    tree = ast.parse(src)
    # WhisperSTTClient phải nhận đúng biến cloud_stt thay vì hard-code True.
    requested = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "WhisperSTTClient":
            kws = {kw.arg: ast.unparse(kw.value) for kw in node.keywords}
            requested.append(kws)
    assert requested, "Không thấy khởi tạo WhisperSTTClient trong main_monitor.py"
    assert any("cloud_stt" in kws or not kws for kws in requested)


def test_main_monitor_mic_allow_cloud_locked_when_care_chat_active():
    src = _monitor_source()
    tree = ast.parse(src)
    exprs = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "allow_cloud_fn":
            exprs.append(ast.unparse(node.value))
        # Wiring kiểu dict: {"allow_cloud_fn": lambda: cloud_stt and not care_chat}
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "allow_cloud_fn":
                    exprs.append(ast.unparse(value))
    assert exprs, "Không thấy wiring allow_cloud_fn trong main_monitor.py"
    assert any("cloud_stt" in expr and "care_chat" in expr and "not " in expr for expr in exprs), exprs


def test_main_monitor_letter_reading_window_blocks_cloud_stt():
    """Thư ba mẹ vừa đọc xong vẫn là vùng riêng tư: cloud STT phải tắt 30s kể cả khi không ở tâm sự."""
    src = _monitor_source()
    tree = ast.parse(src)
    fn = next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_speak_pending_letter"
    )
    assigns_letter_window = False
    letter_say_offline = False
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "letter_private_until" for t in node.targets
        ) and isinstance(node.value, ast.BinOp) and isinstance(node.value.left, ast.Call):
            assigns_letter_window = True
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "say" and node.args
                and isinstance(node.args[0], ast.JoinedStr)
                and any("lời nhắn của ba mẹ" in ast.unparse(v) for v in node.args[0].values)):
            for kw in node.keywords:
                if kw.arg == "allow_cloud" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                    letter_say_offline = True
    assert letter_say_offline, "Thư ba mẹ phải đọc bằng allow_cloud=False"
    assert assigns_letter_window, "Thiếu cửa sổ letter_private_until sau khi đọc thư"

    lambda_node = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "allow_cloud_fn" and isinstance(value, ast.Lambda):
                    lambda_node = value
    assert lambda_node is not None, "Không thấy lambda allow_cloud_fn trong main_monitor.py"
    expr = compile(ast.Expression(body=lambda_node), "<allow_cloud_fn>", "eval")
    now = 1000.0

    def make_allow(cloud_stt=True, care_chat=False, letter_until=now + 30.0, clock=now):
        scope = {
            "__builtins__": {},
            "cloud_stt": cloud_stt,
            "care_chat": care_chat,
            "letter_private_until": letter_until,
            "monotonic": lambda: clock,
        }
        return eval(expr, scope)

    assert make_allow()() is False, "Đang trong cửa sổ thư phải khóa cloud STT"
    assert make_allow(clock=now + 31.0)() is True, "Hết cửa sổ thư thì cloud STT mới được phép"
    assert make_allow(care_chat=True, clock=now + 31.0)() is False, "Tâm sự luôn khóa cloud STT"
    assert make_allow(cloud_stt=False, clock=now + 99.0)() is False, "Tắt --cloud-stt thì luôn offline"
