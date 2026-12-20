"""
test_tts_expressive.py — Kiểm thử giọng đọc đa giọng & khóa riêng tư G5 (OpenCode).

Kiến trúc TTS đã chốt (Piper bị loại bỏ hoàn toàn):
    1. VieNeu-TTS offline (ONNX CPU, 6 giọng Việt thật Nam/Nữ) là động cơ CHÍNH;
       không mạng, không quota, không ghi đĩa — mỗi thầy/cô một giọng + tốc độ riêng.
    2. Gemini Expressive TTS tùy chọn (ROBOT_EXPRESSIVE_TTS=1):
       - Mặc định allow_cloud=False; thư ba mẹ `l`, tâm sự `t`, bảo vệ D6
         TUYỆT ĐỐI không gửi/cache lên cloud.
       - Cache chỉ các câu nhắc cố định REMINDERS (không cache câu trả lời/bé).
    3. Fallback: Gemini 4 model (khi bật cloud) → Edge TTS (chỉ khi allow_cloud=True)
       → eSpeak-ng chốt cuối; tuyệt đối không còn Piper hay shape giọng bằng ffmpeg.
"""

import ast
import base64
import io
import os
import queue
import subprocess
import sys
import threading
import wave

import pytest
import requests

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(CURRENT_DIR)
for path in (PROJECT_ROOT, CURRENT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from ai.audio import tts_speaker  # noqa: E402
from ai.audio.tts_speaker import (  # noqa: E402
    CACHEABLE_CLOUD_TEXTS,
    MAX_SPOKEN_ANSWER,
    REMINDERS,
    REPEAT_CUE,
    ROUTINE_TEXTS,
    VietnameseSpeaker,
    is_repeat_request,
    speech_text,
)
from ai.feedback.nudge_policy import NudgePolicy  # noqa: E402


FAKE_WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 32


class FakeCloudResponse:
    def __init__(self, payload=None, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            response = type("Response", (), {"status_code": self.status_code})()
            raise requests.HTTPError(f"HTTP {self.status_code}", response=response)

    def json(self):
        return self._payload


def _cloud_payload(audio_bytes=None, *, mime="audio/wav", finish_reason="STOP"):
    """Payload legacy generateContent (Gemini 2.5 / 3.1 fallback)."""
    audio = FAKE_WAV if audio_bytes is None else audio_bytes
    inline = {"mimeType": mime, "data": base64.b64encode(audio).decode("ascii")}
    candidate = {"content": {"parts": [{"inlineData": inline}]}}
    if finish_reason is not None:
        candidate["finishReason"] = finish_reason
    return {"candidates": [candidate]}


def _interactions_payload(audio_bytes=None, *, mime="audio/wav", mime_key="mime_type"):
    """Payload chuẩn POST /v1beta/interactions cho gemini-3.8-*-tts."""
    audio = FAKE_WAV if audio_bytes is None else audio_bytes
    audio_part = {"type": "audio", "data": base64.b64encode(audio).decode("ascii")}
    if mime is not None:
        audio_part[mime_key] = mime
    return {"steps": [{
        "type": "model_output",
        "content": [{"type": "text", "text": "phần chữ không phải audio"}, audio_part],
    }]}


def _request_text(body):
    if "input" in body:
        return body["input"][0]["content"][0]["text"]
    return body["contents"][0]["parts"][0]["text"]


class FakeVieNeu:
    """Giả lập VieNeuClient trong RAM để test không spawn ONNX thật."""

    def __init__(self, wav=FAKE_WAV):
        self.wav = wav
        self.calls = []
        self.closed = False
        self.available = wav is not None

    def synthesize(self, text, voice="", speed=1.0, **kwargs):
        self.calls.append((text, voice, speed))
        if isinstance(self.wav, Exception):
            raise self.wav
        if callable(self.wav):
            return self.wav(text, voice, speed)
        return self.wav

    def close(self):
        self.closed = True


def _make_speaker(*, cloud_key="test-key", vieneu=None, prefer_cloud=False):
    speaker = VietnameseSpeaker.__new__(VietnameseSpeaker)
    speaker._queue = queue.Queue(maxsize=4)
    speaker._stop = threading.Event()
    speaker._repeat_lock = threading.Lock()
    speaker._repeat_generation = 0
    speaker._last_repeatable = None
    speaker._nudge_policy = NudgePolicy(quiet_gap_seconds=180.0)
    speaker._reminder_counts = {}
    speaker._players = [["pw-play", "-"]]
    speaker._engines = [("eSpeak", [
        "/fake/espeak-ng", "-v", "vi", "-s", "125", "--stdout", "--stdin",
    ], None)]
    speaker._vieneu = vieneu
    speaker._vieneu_voice = "Trúc Ly"
    speaker._vieneu_speed = 1.0
    speaker._prefer_cloud = prefer_cloud
    speaker._edge = None
    speaker._edge_player = None
    speaker._edge_cache = {}
    speaker._edge_retry_at = 0.0
    speaker._ready = True
    speaker._cloud_key = cloud_key
    speaker._cloud_model = "gemini-3.8-flash-lite-tts"
    speaker._cloud_voice = "Sulafat"
    speaker._cloud_retry_at = 0.0
    speaker._cloud_model_retry_at = {}
    speaker._cloud_cache = {}
    speaker._cloud_cache_source = {}
    speaker._last_cloud_source = ""
    speaker._last_offline_shape_applied = False
    speaker._offline_pitch = 1.0
    speaker._offline_tempo = 1.0
    speaker._ffmpeg = None
    return speaker


class FakeProcess:
    def __init__(self, stdout=b"", returncode=0):
        self.stdout = stdout
        self.returncode = returncode


def _wav(seconds=0.2, rate=16000):
    return _make_real_wav(seconds, rate=rate)


def _build_with_init(monkeypatch, tmp_path, *, clear_expressive=True, extra_env=None,
                     vieneu_factory=None):
    """Dựng VietnameseSpeaker thật qua __init__ với tool giả, không spawn worker ONNX."""
    espeak = tmp_path / "espeak-ng"
    espeak.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    piper = tmp_path / "piper"
    piper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"fake")
    (tmp_path / "voice.onnx.json").write_text(
        '{"audio": {"sample_rate": 16000}}', encoding="utf-8"
    )
    for name in ("ROBOT_EDGE_BIN", "ROBOT_TTS_PREFER_CLOUD", "ROBOT_DISABLE_VIENEU"):
        monkeypatch.delenv(name, raising=False)
    if clear_expressive:
        monkeypatch.delenv("ROBOT_EXPRESSIVE_TTS", raising=False)
    monkeypatch.setenv("ROBOT_DISABLE_VIENEU", "1")
    # Piper đã bỏ hẳn: đặt env Piper cũ cũng không được dùng tới.
    monkeypatch.setenv("ROBOT_PIPER_BIN", str(piper))
    monkeypatch.setenv("ROBOT_PIPER_MODEL", str(model))
    if extra_env:
        for key, value in extra_env.items():
            monkeypatch.setenv(key, value)
    monkeypatch.setattr(
        tts_speaker.shutil, "which",
        lambda name: str(espeak) if name == "espeak-ng" and "espeak" in name else None,
    )
    if vieneu_factory is not None:
        monkeypatch.setattr(tts_speaker, "VieNeuClient", vieneu_factory, raising=False)
    monkeypatch.setattr(tts_speaker, "_load_dotenv", lambda *a, **k: None)
    return VietnameseSpeaker(enabled=True)


# ──────────────────────────────────────────────
# 1. PIPER ĐÃ BỎ HẲN — CHỈ CÒN eSpeak LÀM CHỐT CUỐI
# ──────────────────────────────────────────────

def test_piper_env_is_never_probed_or_run(monkeypatch, tmp_path):
    espeak = tmp_path / "espeak-ng"
    espeak.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    piper = tmp_path / "piper"
    piper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"fake")
    (tmp_path / "voice.onnx.json").write_text(
        '{"audio": {"sample_rate": 16000}}', encoding="utf-8"
    )
    for name in ("ROBOT_EDGE_BIN", "ROBOT_EXPRESSIVE_TTS", "ROBOT_TTS_PREFER_CLOUD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ROBOT_DISABLE_VIENEU", "1")
    monkeypatch.setenv("ROBOT_PIPER_BIN", str(piper))
    monkeypatch.setenv("ROBOT_PIPER_MODEL", str(model))
    which_calls = []

    def fake_which(name):
        which_calls.append(name)
        if name == "espeak-ng":
            return str(espeak)
        if name == "piper":
            return str(piper)
        if name == "pw-play":
            return "/usr/bin/pw-play"
        return None

    monkeypatch.setattr(tts_speaker.shutil, "which", fake_which)
    monkeypatch.setattr(tts_speaker, "_load_dotenv", lambda *a, **k: None)
    speaker = VietnameseSpeaker(enabled=True)
    assert "piper" not in [name.lower() for name in which_calls]
    assert [name for name, *_ in speaker._engines] == ["eSpeak"]
    # VieNeu bị tắt qua env (không spawn ONNX) nhưng object vẫn available=False.
    assert not getattr(getattr(speaker, "_vieneu", None), "available", False)

    ran = []

    def fake_run(cmd, **kwargs):
        ran.append([str(part) for part in cmd])
        if str(cmd[0]).endswith("espeak-ng"):
            return FakeProcess(stdout=_wav(0.2))
        return FakeProcess()

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._speak("Xin chào con yêu!", allow_cloud=False) is True
    # Không chạy executable piper nào (tên thư mục tmp_path có chữ piper nên chỉ so tên lệnh).
    basenames = [os.path.basename(str(cmd[0])).lower() for cmd in ran]
    assert "piper" not in basenames
    assert not any(str(cmd[0]).lower().endswith("piper") for cmd in ran)
    assert any(str(cmd[0]).endswith("espeak-ng") for cmd in ran)
    assert speaker.last_spoken_source == "eSpeak offline"


def test_espeak_engine_is_vi_config_and_no_ffmpeg_shaping(monkeypatch, tmp_path):
    speaker = _build_with_init(monkeypatch, tmp_path)
    assert [name for name, *_ in speaker._engines] == ["eSpeak"]
    _, args, sample_rate = speaker._engines[0]
    assert str(args[0]).endswith("espeak-ng")
    assert args[args.index("-v") + 1] == "vi"
    assert sample_rate is None
    assert not hasattr(speaker, "_shape_offline_wav")


# ──────────────────────────────────────────────
# 2. KHÓA RIÊNG TƯ G5: MẶC ĐỊNH LOCAL, KHÔNG CLOUD
# ──────────────────────────────────────────────

def test_say_defaults_to_allow_cloud_false():
    speaker = _make_speaker()
    assert speaker.say("Ba mẹ gửi thư cho con. Con nhớ ba mẹ lắm!")
    assert speaker._queue.get_nowait() == (
        "Ba mẹ gửi thư cho con. Con nhớ ba mẹ lắm!", False, False, 0,
    )


def test_say_reminder_allows_cloud_only_for_fixed_reminders(monkeypatch):
    speaker = _make_speaker()
    calls = []
    monkeypatch.setattr(speaker, "say", lambda text, **kw: calls.append((text, kw)) or True)
    assert speaker.say_reminder("posture") is True
    text, kw = calls[0]
    assert text in REMINDERS["posture"]
    assert kw == {"allow_edge": True, "allow_cloud": True}


def test_private_text_never_calls_cloud_even_when_key_present(monkeypatch):
    fake_vieneu = FakeVieNeu()
    speaker = _make_speaker(cloud_key="real-looking-key", vieneu=fake_vieneu)
    called = []
    monkeypatch.setattr(speaker, "_cloud_audio", lambda text: called.append(text) or FAKE_WAV)
    played = []
    monkeypatch.setattr(speaker, "_play_wav", lambda audio: played.append(audio) or True)
    # Thư ba mẹ / câu riêng tư: VieNeu offline đọc tại chỗ, Gemini/Edge không được gọi.
    assert speaker._speak("Ba mẹ gửi thư cho con. Cố lên con nhé!", allow_cloud=False) is True
    assert called == []
    assert fake_vieneu.calls == [("Ba mẹ gửi thư cho con. Cố lên con nhé!", "Trúc Ly", 1.0)]
    assert played == [FAKE_WAV]
    assert speaker.last_spoken_source == "VieNeu v3nano · Trúc Ly"


def test_private_text_say_then_worker_speak_does_not_call_cloud(monkeypatch):
    speaker = _make_speaker(cloud_key="key")
    called = []
    monkeypatch.setattr(speaker, "_cloud_audio", lambda text: called.append(text) or FAKE_WAV)
    monkeypatch.setattr(speaker, "_speak", lambda text, **kw: speaker._cloud_audio(text) if kw.get("allow_cloud") else None)
    # Mô phỏng đúng luồng queue: say() không truyền allow_cloud -> worker gọi _speak(allow_cloud=False).
    speaker.say("Con kể chuyện riêng tư nha.")
    text, allow_edge, allow_cloud, generation = speaker._queue.get_nowait()
    assert allow_cloud is False
    assert generation == 0
    speaker._speak(text, allow_edge=allow_edge, allow_cloud=allow_cloud)
    assert called == []


@pytest.mark.parametrize("failure", [
    requests.Timeout("timeout"),
    requests.ConnectionError("offline"),
    # Lỗi HTTP không thuộc 404/429/5xx (ví dụ 403): dừng ngay, không thử model kế.
    requests.HTTPError("HTTP 403", response=type("R", (), {"status_code": 403})()),
])
def test_cloud_failure_falls_back_to_espeak_offline(monkeypatch, failure):
    speaker = _make_speaker(vieneu=None)
    now = {"t": 100.0}
    monkeypatch.setattr(tts_speaker, "monotonic", lambda: now["t"])

    post_urls = []

    def fake_post(url, *args, **kwargs):
        post_urls.append(url)
        raise failure

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    espeak_calls, player_calls = [], []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("espeak-ng"):
            espeak_calls.append(cmd)
            return type("P", (), {"stdout": _wav(0.2)})()
        player_calls.append((cmd, kwargs.get("input")))
        return type("P", (), {"returncode": 0})()

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._speak("Con làm tốt lắm!", allow_cloud=True) is True
    assert len(espeak_calls) == 1
    assert len(player_calls) == 1 and player_calls[0][1].startswith(b"RIFF")
    assert speaker.last_spoken_source == "eSpeak offline"
    assert speaker._cloud_retry_at > now["t"]
    # Timeout/mất mạng/lỗi HTTP không retry được: dừng NGAY sau model đầu để
    # không treo thêm 3 lần timeout; chỉ 404/429/5xx mới thử model kế tiếp.
    assert post_urls == ["https://generativelanguage.googleapis.com/v1beta/interactions"]
    assert speaker._cloud_model_retry_at == {}


@pytest.mark.parametrize("payload", [
    {"candidates": []},
    {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}]},
    {"candidates": [{"content": {"parts": [{"text": "không có audio"}]}}]},
    _cloud_payload(audio_bytes=b"not-a-wav", mime="audio/wav"),
    {"steps": []},
    {"steps": [{"type": "model_output", "content": [{"type": "text", "text": "không có audio"}]}]},
    _interactions_payload(b"not-a-wav", mime="audio/wav"),
])
def test_cloud_invalid_payload_returns_none(monkeypatch, payload):
    speaker = _make_speaker()
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(payload))
    assert speaker._cloud_audio("Xin chào con!") is None
    assert speaker._cloud_retry_at > 0


@pytest.mark.parametrize("payload", [
    {"candidates": [{"content": {"parts": [{
        "inlineData": {"mimeType": "audio/wav", "data": "!!!@@@ khong phai base64"}}]}}]},
    {"steps": [{"type": "model_output", "content": [{
        "type": "audio", "mime_type": "audio/wav", "data": "!!!@@@ khong phai base64"}]}]},
])
def test_cloud_invalid_base64_returns_none(monkeypatch, payload):
    speaker = _make_speaker()
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(payload))
    assert speaker._cloud_audio("Xin chào con!") is None


def test_cloud_audio_success_builds_interactions_payload(monkeypatch):
    speaker = _make_speaker(cloud_key="test-key")
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update(url=url, headers=headers, json=json, timeout=timeout)
        return FakeCloudResponse(_interactions_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    audio = speaker._cloud_audio("Con làm đúng rồi! Giỏi quá!")
    assert audio == FAKE_WAV
    assert captured["url"] == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert captured["headers"]["x-goog-api-key"] == "test-key"
    assert captured["timeout"] == 12
    body = captured["json"]
    assert body["model"] == "gemini-3.8-flash-lite-tts"
    assert body["response_format"] == {"type": "audio"}
    assert body["generation_config"] == {"speech_config": [{"voice": "Sulafat"}]}
    assert body["input"] == [{
        "type": "user_input",
        "content": [{"type": "text", "text": "Con làm đúng rồi! Giỏi quá!"}],
    }]
    # Không có style_hint/song ngữ/đọc chậm → không gửi speech_metadata.
    assert "annotations" not in body["input"][0]["content"][0]
    # Không còn dùng shape legacy generateContent.
    assert "contents" not in body and "generationConfig" not in body
    # Model TTS đọc đúng nguyên văn lời cần đọc, không nhồi hướng dẫn giọng điệu.
    prompt = body["input"][0]["content"][0]["text"]
    assert prompt == "Con làm đúng rồi! Giỏi quá!"
    assert "giọng cô giáo" not in prompt
    assert "Ngắt tự nhiên" not in prompt
    assert "Chỉ đọc" not in prompt and "hướng dẫn" not in prompt.lower()
    assert speaker._last_cloud_source == "Gemini gemini-3.8-flash-lite-tts · Sulafat"
    assert speaker._cloud_cache == {}  # câu trả lời học tập không được cache


def test_cloud_success_plays_directly_and_skips_offline_engines(monkeypatch):
    speaker = _make_speaker(vieneu=None)
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(_interactions_payload(FAKE_WAV)))
    espeak_calls, player_calls = [], []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("espeak-ng"):
            espeak_calls.append(cmd)
            return type("P", (), {"stdout": _wav(0.2)})()
        player_calls.append((cmd, kwargs.get("input")))
        return type("P", (), {"returncode": 0})()

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._speak("A, con làm đúng rồi!", allow_cloud=True) is True
    assert espeak_calls == []
    assert len(player_calls) == 1 and player_calls[0][1] == FAKE_WAV
    assert speaker.last_spoken_source == "Gemini gemini-3.8-flash-lite-tts · Sulafat"


def test_player_failure_walks_fallback_chain_to_espeak(monkeypatch):
    offline_wav = _wav(0.25)
    espeak_wav = _wav(0.3)
    fake_vieneu = FakeVieNeu(offline_wav)
    speaker = _make_speaker(vieneu=fake_vieneu)
    posts = []
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: posts.append(k) or FakeCloudResponse(
                            _interactions_payload(FAKE_WAV)))
    played = []
    # VieNeu phát lỗi → Gemini phát lỗi → eSpeak chốt cuối phát được.
    monkeypatch.setattr(speaker, "_play_wav",
                        lambda audio: played.append(audio) or (len(played) > 2))
    espeak_calls = []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("espeak-ng"):
            espeak_calls.append(cmd)
            return type("P", (), {"stdout": espeak_wav})()
        raise AssertionError(f"Không được chạy lệnh lạ: {cmd}")

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._speak("Con thử lại nhé!", allow_cloud=True) is True
    assert len(fake_vieneu.calls) == 1 and fake_vieneu.calls[0][2] == 1.0
    assert len(posts) == 1 and len(espeak_calls) == 1
    assert played == [offline_wav, FAKE_WAV, espeak_wav]
    assert speaker.last_spoken_source == "eSpeak offline"


def test_vieneu_failure_falls_back_to_gemini_when_cloud_allowed(monkeypatch):
    fake_vieneu = FakeVieNeu(None)  # available=False (worker thiếu/lỗi)
    speaker = _make_speaker(vieneu=fake_vieneu)
    posts = []
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: posts.append(k) or FakeCloudResponse(
                            _interactions_payload(FAKE_WAV)))
    played = []
    monkeypatch.setattr(speaker, "_play_wav", lambda audio: played.append(audio) or True)
    assert speaker._speak("A, con làm đúng rồi!", allow_cloud=True) is True
    assert fake_vieneu.calls == []
    assert len(posts) == 1
    assert played == [FAKE_WAV]
    assert speaker.last_spoken_source == "Gemini gemini-3.8-flash-lite-tts · Sulafat"


def test_vieneu_exception_falls_back_to_espeak_without_cloud(monkeypatch):
    fake_vieneu = FakeVieNeu(RuntimeError("ONNX lỗi"))
    speaker = _make_speaker(vieneu=fake_vieneu)
    speaker._cloud_key = "secret"
    called = []
    monkeypatch.setattr(speaker, "_cloud_audio", lambda text: called.append(text) or FAKE_WAV)
    played = []
    monkeypatch.setattr(speaker, "_play_wav", lambda audio: played.append(audio) or True)
    espeak_wav = _wav(0.2)

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("espeak-ng"):
            return type("P", (), {"stdout": espeak_wav})()
        raise AssertionError(f"Không được chạy lệnh lạ: {cmd}")

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._speak("Con nghe cô nha!", allow_cloud=False) is True
    assert called == []
    assert played == [espeak_wav]
    assert speaker.last_spoken_source == "eSpeak offline"


def test_cloud_l16_pcm_is_wrapped_and_odd_pcm_rejected(monkeypatch):
    monkeypatch.setattr(tts_speaker, "CLOUD_TTS_MODELS", ())
    speaker = _make_speaker()
    pcm = b"\x01\x02" * 500
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(_interactions_payload(pcm, mime="audio/L16;rate=24000")))
    audio = speaker._cloud_audio("Xin chào!")
    assert audio.startswith(b"RIFF") and audio[8:12] == b"WAVE"
    with wave.open(io.BytesIO(audio)) as wav:
        assert wav.getframerate() == 24000
        assert wav.readframes(500) == pcm

    speaker2 = _make_speaker()
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(_interactions_payload(b"\x01\x02\x03", mime="audio/L16;rate=24000")))
    assert speaker2._cloud_audio("Xin chào!") is None


def test_interactions_parser_uses_last_audio_in_model_output_and_defaults_mime(monkeypatch):
    monkeypatch.setattr(tts_speaker, "CLOUD_TTS_MODELS", ())
    speaker = _make_speaker()
    alt = FAKE_WAV + b"-alt"
    payload = {"steps": [
        {"type": "user_input", "content": [{
            "type": "audio", "mime_type": "audio/wav",
            "data": base64.b64encode(FAKE_WAV).decode("ascii"),
        }]},
        {"type": "model_output", "content": [
            {"type": "text", "text": "chữ không phải audio"},
            {"type": "audio", "mime_type": "audio/wav",
             "data": base64.b64encode(FAKE_WAV).decode("ascii")},
        ]},
        {"type": "model_output", "content": [{
            "type": "audio",  # thiếu mime_type → mặc định audio/wav
            "data": base64.b64encode(alt).decode("ascii"),
        }]},
    ]}
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(payload))
    assert speaker._cloud_audio("Xin chào!") == alt


def test_cloud_cache_only_fixed_templates_and_bounded(monkeypatch):
    speaker = _make_speaker()
    posts = []

    def fake_post(url, headers=None, json=None, timeout=None):
        assert url.endswith("/interactions")
        posts.append(_request_text(json))
        return FakeCloudResponse(_interactions_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    private_text = "Con kể chuyện riêng tư của con cho cô nghe nhé."
    assert private_text not in CACHEABLE_CLOUD_TEXTS
    assert speaker._cloud_audio(private_text) == FAKE_WAV
    assert speaker._cloud_audio(private_text) == FAKE_WAV
    assert len(posts) == 2  # câu tự do KHÔNG được cache
    assert speaker._cloud_cache == {}

    # Nhắc cố định + mẫu cố định (chào/nghỉ/uống nước) được cache RAM.
    for template in (REMINDERS["posture"][0], sorted(CACHEABLE_CLOUD_TEXTS - ROUTINE_TEXTS)[0]):
        assert template in CACHEABLE_CLOUD_TEXTS and len(template) <= 160
        before = len(posts)
        assert speaker._cloud_audio(template) == FAKE_WAV
        assert speaker._cloud_audio(template) == FAKE_WAV
        assert len(posts) == before + 1
        assert (speaker._cloud_voice, template) in speaker._cloud_cache
        assert speaker._cloud_cache[(speaker._cloud_voice, template)] == FAKE_WAV

    # Cache tối đa 32 mục, đẩy cũ ra FIFO, không phình vô hạn.
    extra = {f"Nhắc cố định số {i}." for i in range(40)}
    monkeypatch.setattr(tts_speaker, "CACHEABLE_CLOUD_TEXTS", CACHEABLE_CLOUD_TEXTS | extra)
    for text in sorted(extra):
        assert speaker._cloud_audio(text) == FAKE_WAV
    assert len(speaker._cloud_cache) <= 32
    assert len(speaker._cloud_cache_source) <= 32
    assert len(posts) == 2 + 2 + 40


def test_cloud_disabled_without_key_or_without_expressive_flag(monkeypatch, tmp_path):
    speaker = _make_speaker(cloud_key="")
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Không được gọi mạng khi thiếu key")))
    assert speaker._cloud_audio("Xin chào!") is None

    monkeypatch.setenv("GEMINI_API_KEY", "secret-key")
    monkeypatch.delenv("ROBOT_EXPRESSIVE_TTS", raising=False)
    s1 = _build_with_init(monkeypatch, tmp_path)
    assert s1._cloud_key == ""

    monkeypatch.setenv("ROBOT_EXPRESSIVE_TTS", "1")
    s2 = _build_with_init(monkeypatch, tmp_path, clear_expressive=False)
    assert s2._cloud_key == "secret-key"
    assert s2._cloud_voice == "Sulafat"
    assert s2._cloud_model == "gemini-3.8-flash-lite-tts"


def test_cloud_cooldown_avoids_request_spam_then_retries(monkeypatch):
    speaker = _make_speaker()
    now = {"t": 100.0}
    monkeypatch.setattr(tts_speaker, "monotonic", lambda: now["t"])
    calls = {"n": 0}
    post_urls = []

    def fake_post(url, *a, **k):
        calls["n"] += 1
        post_urls.append(url)
        raise requests.Timeout("timeout")

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    assert speaker._cloud_audio("Câu một") is None
    assert speaker._cloud_audio("Câu hai") is None
    # Timeout mạng dừng ngay sau model đầu; lần hai trong 60s không gọi mạng nào.
    assert calls["n"] == 1
    assert len(post_urls) == 1
    assert speaker._cloud_retry_at == pytest.approx(160.0)
    assert speaker._cloud_model_retry_at == {}

    now["t"] = 161.0
    assert speaker._cloud_audio("Câu ba") is None
    assert calls["n"] == 2


def test_interactions_429_falls_back_to_legacy_generate_content_25(monkeypatch):
    speaker = _make_speaker(cloud_key="test-key")
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, headers, json, timeout))
        if url.endswith("/interactions"):
            return FakeCloudResponse({"error": "quota"}, status_code=429)
        return FakeCloudResponse(_cloud_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    assert speaker._cloud_audio("Con chào cô!") == FAKE_WAV
    assert len(calls) == 2
    assert calls[0][0] == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert calls[0][2]["model"] == "gemini-3.8-flash-lite-tts"
    assert ":generateContent" in calls[1][0]
    assert "gemini-2.5-flash-preview-tts" in calls[1][0]
    legacy_body = calls[1][2]
    assert legacy_body["contents"] == [{"parts": [{"text": "Con chào cô!"}]}]
    assert legacy_body["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert legacy_body["generationConfig"]["speechConfig"]["voiceConfig"][
        "prebuiltVoiceConfig"]["voiceName"] == "Sulafat"
    assert speaker._last_cloud_source == "Gemini gemini-2.5-flash-preview-tts · Sulafat"
    assert speaker._cloud_model_retry_at["gemini-3.8-flash-lite-tts"] > 0


def test_model_fallback_loop_tries_all_routes_in_order(monkeypatch):
    speaker = _make_speaker(cloud_key="test-key")
    attempts = []

    def fake_post(url, headers=None, json=None, timeout=None):
        if url.endswith("/interactions"):
            model = json["model"]
        else:
            model = url.split("/models/", 1)[1].split(":generateContent", 1)[0]
        attempts.append((model, url))
        if model == "gemini-3.8-flash-tts":
            return FakeCloudResponse(_interactions_payload(FAKE_WAV))
        return FakeCloudResponse({"error": "quota"}, status_code=429)

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    assert speaker._cloud_audio("Con làm tốt lắm!") == FAKE_WAV
    assert [model for model, _ in attempts] == [
        "gemini-3.8-flash-lite-tts",
        "gemini-2.5-flash-preview-tts",
        "gemini-3.1-flash-tts-preview",
        "gemini-3.8-flash-tts",
    ]
    assert [url.endswith("/interactions") for _, url in attempts] == [
        True, False, False, True,
    ]
    assert "gemini-3.1-flash-tts-preview:generateContent" in attempts[2][1]
    assert speaker._last_cloud_source == "Gemini gemini-3.8-flash-tts · Sulafat"
    assert set(speaker._cloud_model_retry_at) == {
        "gemini-3.8-flash-lite-tts",
        "gemini-2.5-flash-preview-tts",
        "gemini-3.1-flash-tts-preview",
    }


def test_default_order_prefers_vieneu_over_gemini_even_when_cloud_allowed(monkeypatch):
    fake_vieneu = FakeVieNeu()
    speaker = _make_speaker(vieneu=fake_vieneu)
    posts = []
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: posts.append(k) or FakeCloudResponse(
                            _interactions_payload(FAKE_WAV)))
    played = []
    monkeypatch.setattr(speaker, "_play_wav", lambda audio: played.append(audio) or True)
    assert speaker._speak("Con làm toán giỏi quá!", allow_cloud=True) is True
    assert fake_vieneu.calls == [("Con làm toán giỏi quá!", "Trúc Ly", 1.0)]
    assert posts == []  # VieNeu thành công thì không gọi Gemini
    assert played == [FAKE_WAV]
    assert speaker.last_spoken_source == "VieNeu v3nano · Trúc Ly"


def test_prefer_cloud_orders_gemini_before_vieneu_and_falls_back(monkeypatch):
    fake_vieneu = FakeVieNeu()
    speaker = _make_speaker(vieneu=fake_vieneu, prefer_cloud=True)
    posts = []
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: posts.append(k) or FakeCloudResponse(
                            _interactions_payload(FAKE_WAV)))
    played = []
    monkeypatch.setattr(speaker, "_play_wav", lambda audio: played.append(audio) or True)
    assert speaker._speak("Con chào cô ạ!", allow_cloud=True) is True
    assert len(posts) == 1 and fake_vieneu.calls == []
    assert played == [FAKE_WAV]
    assert speaker.last_spoken_source == "Gemini gemini-3.8-flash-lite-tts · Sulafat"

    # Gemini lỗi mạng → VieNeu offline đỡ ngay, không câm.
    offline_wav = _wav(0.25)
    fake_vieneu2 = FakeVieNeu(offline_wav)
    speaker2 = _make_speaker(vieneu=fake_vieneu2, prefer_cloud=True)

    def fail_post(*a, **k):
        raise requests.Timeout("timeout")

    monkeypatch.setattr(tts_speaker.requests, "post", fail_post)
    played2 = []
    monkeypatch.setattr(speaker2, "_play_wav", lambda audio: played2.append(audio) or True)
    assert speaker2._speak("Con chào cô ạ!", allow_cloud=True) is True
    assert len(fake_vieneu2.calls) == 1
    assert played2 == [offline_wav]
    assert speaker2.last_spoken_source == "VieNeu v3nano · Trúc Ly"
    assert speaker2._cloud_retry_at > 0


def test_edge_fallback_used_only_when_cloud_allowed_and_matches_gender_voice(monkeypatch):
    speaker = _make_speaker(vieneu=None, cloud_key="test-key")
    speaker._edge = "/usr/bin/edge-tts"
    speaker._edge_player = "/usr/bin/ffplay"
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: (_ for _ in ()).throw(requests.Timeout("offline")))
    assert speaker.set_voice_profile(
        "Sulafat", "vui tươi", False, "cô",
        vieneu_voice="Trúc Ly", vieneu_speed=0.96) is True
    edge_calls, player_calls = [], []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("edge-tts"):
            edge_calls.append(cmd)
            return type("P", (), {"stdout": b"edge-audio", "returncode": 0})()
        player_calls.append((cmd, kwargs))
        return type("P", (), {"stdout": b"", "returncode": 0})()

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._speak("Xin chào con yêu!", allow_cloud=True) is True
    assert len(edge_calls) == 1 and len(player_calls) == 1
    cmd = edge_calls[0]
    assert cmd[0] == "/usr/bin/edge-tts"
    assert cmd[cmd.index("--voice") + 1] == "vi-VN-HoaiMyNeural"
    assert "--rate=-7%" in cmd and "--pitch=+0Hz" in cmd
    assert cmd == [
        "/usr/bin/edge-tts", "--voice", "vi-VN-HoaiMyNeural",
        "--rate=-7%", "--pitch=+0Hz", "--text", "Xin chào con yêu!",
        "--write-media", "-", "--no-progress",
    ]
    player_cmd, player_kwargs = player_calls[0]
    assert player_cmd[0] == "/usr/bin/ffplay" and "-nodisp" in player_cmd
    assert player_kwargs["input"] == b"edge-audio"
    assert speaker.last_spoken_source == "Edge TTS · vi-VN-HoaiMyNeural"

    # Đổi sang thầy: giọng Edge phải đổi sang nam, tốc độ map theo vieneu_speed.
    assert speaker.set_voice_profile(
        "Sulafat", "trầm ấm", False, "thầy",
        vieneu_voice="Minh Quân", vieneu_speed=0.98) is True
    assert speaker._speak("Thầy ơi, con chào thầy!", allow_cloud=True) is True
    cmd2 = edge_calls[-1]
    assert cmd2[cmd2.index("--voice") + 1] == "vi-VN-NamMinhNeural"
    assert "--rate=-6%" in cmd2
    assert speaker.last_spoken_source == "Edge TTS · vi-VN-NamMinhNeural"


def test_edge_never_used_when_cloud_not_allowed_g5(monkeypatch):
    espeak_wav = _wav(0.2)
    speaker = _make_speaker(vieneu=None, cloud_key="real-key")
    speaker._edge = "/usr/bin/edge-tts"
    speaker._edge_player = "/usr/bin/ffplay"
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd[0])
        if str(cmd[0]).endswith("espeak-ng"):
            return type("P", (), {"stdout": espeak_wav})()
        return type("P", (), {"returncode": 0})()

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("Không được gọi cloud")))
    assert speaker._speak("Thư riêng của ba mẹ.", allow_edge=True, allow_cloud=False) is True
    assert not any(str(cmd).endswith("edge-tts") for cmd in seen)
    assert any(str(cmd).endswith("espeak-ng") for cmd in seen)
    assert speaker.last_spoken_source == "eSpeak offline"


def test_edge_profile_salutation_hard_rule_and_clamped_rate():
    female, rate, _ = tts_speaker._edge_profile("Sulafat", "cô", "Adam", 1.0)
    assert female == "vi-VN-HoaiMyNeural"
    male, rate2, _ = tts_speaker._edge_profile("Sulafat", "thầy", "Trúc Ly", 1.0)
    assert male == "vi-VN-NamMinhNeural"
    _, slow, _ = tts_speaker._edge_profile("Sulafat", "cô", "Trúc Ly", 0.0)
    _, fast, _ = tts_speaker._edge_profile("Sulafat", "cô", "Trúc Ly", 2.0)
    assert slow == "-20%" and fast == "+18%"
    # Tốc độ rác không làm vỡ fallback Edge.
    voice, rate3, pitch = tts_speaker._edge_profile("Sulafat", "thầy", "Adam", "rác")
    assert voice == "vi-VN-NamMinhNeural" and rate3 == "+2%" and pitch == "+5Hz"


def test_main_monitor_never_sends_private_voice_to_cloud():
    """Thư ba mẹ (l), tâm sự (t), bảo vệ D6 và lời nhắc tĩnh không được allow_cloud=True."""
    source = open(os.path.join(CURRENT_DIR, "main_monitor.py"), encoding="utf-8").read()
    tree = ast.parse(source)
    say_calls = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "say" and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "speaker"):
            arg_src = ast.get_source_segment(source, node.args[0]) if node.args else ""
            allow_cloud = None
            for kw in node.keywords:
                if kw.arg == "allow_cloud":
                    allow_cloud = ast.literal_eval(kw.value)
            say_calls.append((arg_src, allow_cloud))

    assert say_calls, "Không tìm thấy speaker.say nào trong main_monitor.py"
    allowed_cloud_exprs = {
        'speech_text(res["answer"])',
        'event["text"]',
        'quiz["reply"]',
        'quiz["text"]',
        'activity["text"]',
        'feedback["reply"]',
        # Thông báo giao diện do hệ thống sinh (chỉ tên thầy/cô, môn, chế độ ngôn
        # ngữ — không chứa lời bé hay dữ liệu riêng tư) để đọc bằng giọng giáo viên.
        'handoff',
        'f"{who} đã đổi cách nói sang {mode_name} nha con."',
        'f"Mình sang bài mới với {profile[\'teacher_name\']} nha con."',
    }
    cloud_true = {arg for arg, allow in say_calls if allow is True}
    assert cloud_true <= allowed_cloud_exprs, f"Có lời nói riêng tư bị đẩy lên cloud: {cloud_true - allowed_cloud_exprs}"
    assert any("lời nhắn của ba mẹ gửi cho con" in arg for arg, allow in say_calls if allow is not True)
    assert any(arg == "greeting" for arg, allow in say_calls if allow is not True)
    assert any(arg == "response" for arg, allow in say_calls if allow is not True)
    assert any(arg == "message" for arg, allow in say_calls if allow is not True)
    for arg, allow in say_calls:
        if any(token in arg for token in ("letter", "greeting", "response", "message")):
            assert allow is not True, f"Lời nhắc riêng tư bị allow_cloud=True: {arg}"


def test_speech_text_still_cleans_formatting():
    cleaned = speech_text("**A!** Con làm đúng rồi 😊 [xem thêm](http://x)")
    assert "**" not in cleaned and "😊" not in cleaned
    assert "Con làm đúng rồi" in cleaned


# ──────────────────────────────────────────────
# 3. ĐỌC LẠI CHẬM HƠN (repeat_last) — KHÔNG LƯU CÂU RIÊNG TƯ
# ──────────────────────────────────────────────

def _start_worker(speaker, monkeypatch, result=True):
    started = []
    state = {"result": result}

    def fake_speak(text, *, allow_edge=False, allow_cloud=False):
        started.append((text, allow_edge, allow_cloud))
        return state["result"]

    monkeypatch.setattr(speaker, "_speak", fake_speak)
    thread = threading.Thread(target=speaker._run, daemon=True)
    thread.start()
    return thread, started, state


def _stop_worker(speaker, thread):
    speaker._stop.set()
    thread.join(timeout=1.0)


def test_worker_remembers_only_successful_cloud_sentences(monkeypatch):
    speaker = _make_speaker()
    thread, started, state = _start_worker(speaker, monkeypatch, result=True)
    try:
        speaker.say("Con làm đúng rồi!", allow_cloud=True)
        speaker._queue.join()
        assert started[-1] == ("Con làm đúng rồi!", False, True)
        assert speaker._last_repeatable == "Con làm đúng rồi!"

        # Câu riêng tư (allow_cloud=False) dù phát thành công cũng KHÔNG lưu để đọc lại qua cloud.
        speaker.say("Thư riêng của ba mẹ.", allow_cloud=False)
        speaker._queue.join()
        assert started[-1] == ("Thư riêng của ba mẹ.", False, False)
        assert speaker._last_repeatable == "Con làm đúng rồi!"

        # Phát lỗi (cloud lỗi + Piper lỗi) thì không được ghi nhớ.
        state["result"] = False
        speaker.say("Câu phát lỗi.", allow_cloud=True)
        speaker._queue.join()
        assert speaker._last_repeatable == "Con làm đúng rồi!"
    finally:
        _stop_worker(speaker, thread)


def test_clear_repeat_discards_old_sentence_and_stale_generation(monkeypatch):
    speaker = _make_speaker()
    speaker.say("Câu cũ nha con.", allow_cloud=True)       # generation 0
    speaker.clear_repeat()                                 # generation 1
    speaker.say("Câu mới nè con.", allow_cloud=True)       # generation 1
    thread, started, _ = _start_worker(speaker, monkeypatch, result=True)
    try:
        speaker._queue.join()
        assert [t for t, _, _ in started] == ["Câu cũ nha con.", "Câu mới nè con."]
        # Câu cũ (gen 0) đến trễ KHÔNG được ghi đè câu mới (gen 1).
        assert speaker._last_repeatable == "Câu mới nè con."

        speaker.clear_repeat()
        assert speaker._last_repeatable is None
        assert speaker.repeat_last() is False
    finally:
        _stop_worker(speaker, thread)


def test_repeat_last_reads_cue_plus_old_sentence_on_cloud_only():
    speaker = _make_speaker()
    assert speaker.repeat_last() is False
    speaker._last_repeatable = "Con làm đúng rồi! Giỏi quá trời luôn!"
    assert speaker.repeat_last() is True
    text, allow_edge, allow_cloud, generation = speaker._queue.get_nowait()
    assert text == REPEAT_CUE + "Con làm đúng rồi! Giỏi quá trời luôn!"
    assert allow_cloud is True
    assert allow_edge is False
    assert generation == -1  # remember=False → không tự ghi đè câu gốc
    assert speaker._last_repeatable == "Con làm đúng rồi! Giỏi quá trời luôn!"


def test_repeat_playback_does_not_become_new_last_sentence(monkeypatch):
    speaker = _make_speaker()
    speaker._last_repeatable = "Câu gốc."
    thread, started, _ = _start_worker(speaker, monkeypatch, result=True)
    try:
        assert speaker.repeat_last() is True
        speaker._queue.join()
        assert started[-1][0] == REPEAT_CUE + "Câu gốc."
        assert speaker._last_repeatable == "Câu gốc."
    finally:
        _stop_worker(speaker, thread)


def test_repeat_cloud_payload_sends_exact_text_without_speed_instruction(monkeypatch):
    speaker = _make_speaker()
    captured = []

    def fake_post(url, headers=None, json=None, timeout=None):
        assert url.endswith("/interactions")
        captured.append(json)
        return FakeCloudResponse(_interactions_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    assert speaker._cloud_audio(REPEAT_CUE + "Câu gốc.") == FAKE_WAV
    assert speaker._cloud_audio("Câu thường.") == FAKE_WAV
    # Text gửi đi vẫn là nguyên văn câu cần đọc; chỉ thêm annotation tốc độ
    # qua speech_metadata, không nhồi câu hướng dẫn để model khỏi đọc to.
    texts = [_request_text(body) for body in captured]
    assert texts == [REPEAT_CUE + "Câu gốc.", "Câu thường."]
    assert all("Lần này đọc chậm hơn nữa" not in text for text in texts)
    assert all("Chỉ đọc nguyên văn" not in text for text in texts)
    first_content = captured[0]["input"][0]["content"][0]
    assert first_content["annotations"] == [
        {"type": "speech_metadata", "style": "slowly, with clear pauses"}
    ]
    assert "annotations" not in captured[1]["input"][0]["content"][0]


@pytest.mark.parametrize("phrase", [
    "đọc lại",
    "Cô ơi đọc lại giúp con",
    "Cô đọc lại cho con nghe",
    "con nghe hong kịp",
    "Con nghe không kịp",
    "nhanh quá",
    "chưa nghe rõ",
    "Cô đọc lại đi",
    "cô đọc lại được hong",
])
def test_is_repeat_request_accepts_gentle_child_requests(phrase):
    assert is_repeat_request(phrase) is True


@pytest.mark.parametrize("phrase", [
    "", "12 + 7 bằng mấy ạ?", "con làm được rồi", "con hiểu rồi cô",
])
def test_is_repeat_request_rejects_normal_classroom_talk(phrase):
    assert is_repeat_request(phrase) is False


# ──────────────────────────────────────────────
# 4. speech_text: XƯNG "CÔ", GIỚI HẠN NGẮN + HỎI NGHE KỊP
# ──────────────────────────────────────────────

def test_speech_text_replaces_robot_self_reference_with_co():
    cleaned = speech_text("Robot ơi, Robot sẽ đọc chậm hơn cho con nha!")
    assert "Robot" not in cleaned
    assert cleaned.startswith("Cô ơi")
    assert "Cô sẽ đọc" in cleaned


def test_speech_text_caps_length_and_adds_listening_check():
    long = " ".join(["Con làm toán giỏi lắm nha."] * 30)
    out = speech_text(long)
    assert len(out) <= MAX_SPOKEN_ANSWER
    assert out.endswith("Con nghe kịp hong?")
    assert out.count("Con nghe kịp hong?") == 1


def test_speech_text_cuts_at_whole_sentence_not_mid_word():
    long = "Câu một ngắn thôi. " * 30
    out = speech_text(long)
    assert len(out) <= MAX_SPOKEN_ANSWER
    cue = "Con nghe kịp hong?"
    assert out.endswith(cue)
    body = out[:-(len(cue) + 1)]
    assert body.endswith(".")
    for piece in body.split(". "):
        assert piece.strip() in ("Câu một ngắn thôi", "Câu một ngắn thôi.")


def test_cloud_cache_skips_texts_longer_than_160_chars(monkeypatch):
    speaker = _make_speaker()
    long_template = "Nhắc cố định rất dài " + "a" * 160 + "."
    assert len(long_template) > 160
    monkeypatch.setattr(tts_speaker, "CACHEABLE_CLOUD_TEXTS", CACHEABLE_CLOUD_TEXTS | {long_template})
    posts = []
    monkeypatch.setattr(
        tts_speaker.requests, "post",
        lambda url, *a, **k: posts.append(url) or FakeCloudResponse(_interactions_payload(FAKE_WAV)),
    )
    monkeypatch.setattr(tts_speaker, "CLOUD_TTS_MODELS", ())
    assert speaker._cloud_audio(long_template) == FAKE_WAV
    assert speaker._cloud_audio(long_template) == FAKE_WAV
    assert len(posts) == 2  # quá 160 ký tự KHÔNG được cache
    assert speaker._cloud_cache == {}


# ──────────────────────────────────────────────
# 4. HỒ SƠ GIỌNG THEO THẦY/CÔ + SONG NGỮ (set_voice_profile)
# ──────────────────────────────────────────────

def test_set_voice_profile_applies_fields_clears_cache_and_validates(monkeypatch):
    speaker = _make_speaker()
    speaker._cloud_cache = {"câu cũ": b"RIFF-old"}
    changed = speaker.set_voice_profile("Leda", "  giọng   năng động  ", True, "thầy")
    assert changed is True
    assert speaker._cloud_voice == "Leda"
    assert speaker._voice_style_hint == "giọng năng động"
    assert speaker._voice_bilingual is True
    assert speaker._voice_salutation == "thầy"
    assert speaker._voice_profile_generation == 1
    assert speaker._cloud_cache == {}
    assert speaker._vieneu_voice == "Trúc Ly"
    assert speaker._vieneu_speed == 1.0
    assert speaker._offline_pitch == 1.0 and speaker._offline_tempo == 1.0

    # Gọi lại đúng hồ sơ → không đổi, cache giữ nguyên.
    speaker._cloud_cache = {"giữ": b"RIFF-keep"}
    assert speaker.set_voice_profile("Leda", "giọng năng động", True, "thầy") is False
    assert speaker._cloud_cache == {"giữ": b"RIFF-keep"}
    assert speaker._voice_profile_generation == 1

    # Giá trị rác: giọng sai mẫu → mặc định; xưng hô lạ → "cô"; style_hint cắt 400 ký tự.
    monkeypatch.delenv("ROBOT_GEMINI_TTS_VOICE", raising=False)
    assert speaker.set_voice_profile("bad voice!", "", False, "bạn") is True
    assert speaker._cloud_voice == "Sulafat"
    assert speaker._voice_salutation == "cô"
    assert speaker.set_voice_profile("Puck", "x" * 600, "yes", 123) is True
    assert len(speaker._voice_style_hint) == 400
    assert speaker._voice_bilingual is False  # chỉ True thật mới bật
    assert speaker._voice_salutation == "cô"
    assert speaker._offline_pitch == 1.0 and speaker._offline_tempo == 1.0

    # offline_pitch/offline_tempo cũ vẫn nhận (tương thích), clamp đúng, vô hiệu cache.
    speaker._cloud_cache = {"cũ2": b"RIFF-old2"}
    assert speaker.set_voice_profile(
        "Fenrir", "x" * 600, "yes", 123, offline_pitch=0.76, offline_tempo=1.04) is True
    assert speaker._offline_pitch == pytest.approx(0.76)
    assert speaker._offline_tempo == pytest.approx(1.04)
    assert speaker._cloud_cache == {}
    assert speaker.set_voice_profile(
        "Fenrir", "x" * 600, "yes", 123, offline_pitch=0.76, offline_tempo=1.04) is False

    # Chỉ offline_pitch/tempo đổi cũng phải vô hiệu cache.
    speaker._cloud_cache = {"giữ2": b"RIFF-keep2"}
    assert speaker.set_voice_profile(
        "Fenrir", "x" * 600, "yes", 123, offline_pitch=0.70, offline_tempo=1.04) is True
    assert speaker._cloud_cache == {}
    assert speaker.set_voice_profile(
        "Fenrir", "x" * 600, "yes", 123, offline_pitch=9.9, offline_tempo=0.1) is True
    assert speaker._offline_pitch == 1.0 and speaker._offline_tempo == 1.0
    assert speaker.set_voice_profile(
        "Fenrir", "x" * 600, "yes", 123, offline_pitch="rác", offline_tempo="rác") is False
    assert speaker._offline_pitch == 1.0 and speaker._offline_tempo == 1.0


def test_set_voice_profile_vieneu_fields_validation_and_cache_invalidation():
    speaker = _make_speaker()
    speaker._cloud_cache = {"cũ": b"RIFF-old"}
    assert speaker.set_voice_profile(
        "Sulafat", "", False, "cô", vieneu_voice="Minh Quân", vieneu_speed=0.98) is True
    assert speaker._vieneu_voice == "Minh Quân"
    assert speaker._vieneu_speed == pytest.approx(0.98)
    assert speaker._cloud_cache == {}
    gen = speaker._voice_profile_generation

    # Cùng hồ sơ → False, giữ cache.
    speaker._cloud_cache = {"giữ": b"RIFF-keep"}
    assert speaker.set_voice_profile(
        "Sulafat", "", False, "cô", vieneu_voice="Minh Quân", vieneu_speed=0.98) is False
    assert speaker._cloud_cache == {"giữ": b"RIFF-keep"}
    assert speaker._voice_profile_generation == gen

    # Chỉ đổi giọng VieNeu hoặc tốc độ VieNeu cũng phải vô hiệu cache.
    assert speaker.set_voice_profile(
        "Sulafat", "", False, "cô", vieneu_voice="Anh Khôi", vieneu_speed=0.98) is True
    assert speaker._cloud_cache == {} and speaker._vieneu_voice == "Anh Khôi"
    assert speaker.set_voice_profile(
        "Sulafat", "", False, "cô", vieneu_voice="Anh Khôi", vieneu_speed=1.20) is True
    assert speaker._vieneu_speed == pytest.approx(1.20)

    # Biên hợp lệ 0.75..1.35 được giữ đúng.
    assert speaker.set_voice_profile(
        "Sulafat", "", False, "cô", vieneu_voice="  Adam  ", vieneu_speed=0.75) is True
    assert speaker._vieneu_voice == "Adam" and speaker._vieneu_speed == 0.75
    assert speaker.set_voice_profile(
        "Sulafat", "", False, "cô", vieneu_voice="Adam", vieneu_speed=1.35) is True
    assert speaker._vieneu_speed == 1.35

    # Ngoài miền / rác → mặc định an toàn 1.0, không crash.
    for bad_speed in (0.74, 1.36, 0.0, -1.0, float("nan"), float("inf"), "rác", None, True):
        speaker.set_voice_profile(
            "Sulafat", "", False, "cô", vieneu_voice="Adam", vieneu_speed=bad_speed)
        assert speaker._vieneu_speed == 1.0, bad_speed

    # Giọng rỗng / toàn khoảng trắng / quá 60 ký tự / sai kiểu → giọng mặc định.
    for bad_voice in ("", "   ", "x" * 61, None, 123, "😀" * 61):
        speaker.set_voice_profile(
            "Sulafat", "", False, "cô", vieneu_voice=bad_voice, vieneu_speed=1.0)
        assert speaker._vieneu_voice == tts_speaker.DEFAULT_VIENEU_VOICE
    # Tên 60 ký tự hợp lệ vẫn giữ nguyên (đã strip).
    sixty = "A" * 60
    speaker.set_voice_profile(
        "Sulafat", "", False, "cô", vieneu_voice=f"  {sixty}  ", vieneu_speed=1.0)
    assert speaker._vieneu_voice == sixty


def test_offline_espeak_ignores_deprecated_pitch_tempo_and_reports_plain_source(monkeypatch):
    espeak_wav = _wav(0.2)
    speaker = _make_speaker(vieneu=None)
    speaker._ffmpeg = "/usr/bin/ffmpeg"  # có ffmpeg cũng KHÔNG được shaping nữa
    assert speaker.set_voice_profile(
        "Fenrir", "trầm ấm", False, "thầy", vieneu_voice="Minh Quân",
        vieneu_speed=0.98, offline_pitch=0.48, offline_tempo=0.90) is True
    # Hai trường cũ vẫn được lưu để tương thích snapshot nhưng không tác động giọng đọc.
    assert speaker._offline_pitch == pytest.approx(0.48)
    assert speaker._offline_tempo == pytest.approx(0.90)
    assert not hasattr(speaker, "_shape_offline_wav")

    espeak_calls, player_calls = [], []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("espeak-ng"):
            espeak_calls.append(cmd)
            return type("P", (), {"stdout": espeak_wav})()
        player_calls.append((cmd, kwargs.get("input")))
        return type("P", (), {"returncode": 0})()

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._speak("Thầy ơi cây hút khí gì?", allow_cloud=False) is True
    assert len(espeak_calls) == 1 and len(player_calls) == 1
    flat = " ".join(" ".join(str(part) for part in cmd) for cmd in espeak_calls)
    assert "ffmpeg" not in flat and "rubberband" not in flat and "asetrate" not in flat
    assert espeak_calls[0][:4] == [speaker._engines[0][1][0], "-v", "vi", "-s"]
    assert player_calls[0][1] == espeak_wav
    assert speaker.last_spoken_source == "eSpeak offline"


def test_vieneu_uses_teacher_voice_speed_and_reports_source(monkeypatch):
    fake_vieneu = FakeVieNeu()
    speaker = _make_speaker(vieneu=fake_vieneu)
    assert speaker.set_voice_profile(
        "Fenrir", "hào sảng", False, "thầy",
        vieneu_voice="Anh Khôi", vieneu_speed=0.92) is True
    played = []
    monkeypatch.setattr(speaker, "_play_wav", lambda audio: played.append(audio) or True)
    assert speaker._speak("Thầy ơi, con làm xong rồi!", allow_cloud=True) is True
    assert fake_vieneu.calls == [("Thầy ơi, con làm xong rồi!", "Anh Khôi", 0.92)]
    assert played == [FAKE_WAV]
    assert speaker.last_spoken_source == "VieNeu v3nano · Anh Khôi"


def test_vieneu_repeat_cue_slows_speed_with_floor(monkeypatch):
    fake_vieneu = FakeVieNeu()
    speaker = _make_speaker(vieneu=fake_vieneu, cloud_key="")
    monkeypatch.setattr(speaker, "_play_wav", lambda audio: True)
    assert speaker.set_voice_profile(
        "Sulafat", "vui", False, "cô", vieneu_voice="Trúc Ly", vieneu_speed=1.0) is True
    assert speaker._speak("Câu bình thường.", allow_cloud=True) is True
    assert fake_vieneu.calls[-1][2] == pytest.approx(1.0)

    # Câu đọc lại (cue của cô) đọc chậm hơn ~0.88 lần; sàn 0.75.
    assert speaker._speak(REPEAT_CUE + "Câu gốc cô ơi.", allow_cloud=True) is True
    assert fake_vieneu.calls[-1][2] == pytest.approx(0.88)

    assert speaker.set_voice_profile(
        "Sulafat", "vui", False, "cô", vieneu_voice="Trúc Ly", vieneu_speed=0.80) is True
    assert speaker._speak(REPEAT_CUE + "Câu gốc cô ơi.", allow_cloud=True) is True
    assert fake_vieneu.calls[-1][2] == pytest.approx(0.75)  # max(0.75, 0.704)

    # Cue của thầy cũng được giảm tốc.
    assert speaker.set_voice_profile(
        "Fenrir", "trầm", False, "thầy", vieneu_voice="Minh Quân", vieneu_speed=1.0) is True
    assert speaker._speak("Để thầy đọc chậm lại cho con nghe rõ nha. Câu gốc.", allow_cloud=True) is True
    assert fake_vieneu.calls[-1][2] == pytest.approx(0.88)


def test_cloud_payload_uses_teacher_voice_and_exact_text_only(monkeypatch):
    speaker = _make_speaker()
    speaker.set_voice_profile("Enceladus", "giọng trầm ấm kể chuyện", True, "thầy")
    captured = []

    post_urls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        post_urls.append(url)
        captured.append(json)
        return FakeCloudResponse(_interactions_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    text_thay = "Thầy ơi cây xanh hút khí gì ạ?"
    assert speaker._cloud_audio(text_thay) == FAKE_WAV
    body = captured[0]
    assert body["model"] == "gemini-3.8-flash-lite-tts"
    assert body["generation_config"]["speech_config"] == [{"voice": "Enceladus"}]
    # Nội dung gửi đi đúng nguyên văn lời cần đọc; giọng/tính cách chỉ nằm ở
    # speech_config + speech_metadata annotation, không nhồi vào text.
    assert body["input"] == [{
        "type": "user_input",
        "content": [{
            "type": "text",
            "text": text_thay,
            "annotations": [{
                "type": "speech_metadata",
                "style": ("giọng trầm ấm kể chuyện; Natural Vietnamese-English "
                          "bilingual pronunciation, clear English words"),
            }],
        }],
    }]
    prompt = body["input"][0]["content"][0]["text"]
    assert prompt == text_thay
    assert "Đọc bằng giọng" not in prompt
    assert "giọng trầm ấm kể chuyện" not in prompt
    assert "song ngữ Việt–Anh" not in prompt
    assert "contents" not in body and "generationConfig" not in body
    # Hồ sơ xưng hô/tính cách/song ngữ vẫn được lưu đúng cho các lớp khác dùng.
    assert speaker._voice_salutation == "thầy"
    assert speaker._voice_style_hint == "giọng trầm ấm kể chuyện"
    assert speaker._voice_bilingual is True

    # Cô + không song ngữ: đổi giọng Gemini, nội dung vẫn chỉ đúng nguyên văn.
    speaker.set_voice_profile("Sulafat", "giọng hoạt bát", False, "cô")
    text_co = "Con làm 5 + 7 bằng mấy?"
    assert speaker._cloud_audio(text_co) == FAKE_WAV
    body2 = captured[1]
    assert body2["generation_config"]["speech_config"] == [{"voice": "Sulafat"}]
    assert body2["input"][0]["content"] == [{
        "type": "text",
        "text": text_co,
        "annotations": [{"type": "speech_metadata", "style": "giọng hoạt bát"}],
    }]
    prompt2 = body2["input"][0]["content"][0]["text"]
    assert "Đọc bằng giọng" not in prompt2
    assert "giọng hoạt bát" not in prompt2
    assert "song ngữ Việt–Anh" not in prompt2
    assert post_urls == [
        "https://generativelanguage.googleapis.com/v1beta/interactions",
        "https://generativelanguage.googleapis.com/v1beta/interactions",
    ]
    assert speaker._voice_salutation == "cô"
    assert speaker._voice_bilingual is False


def test_set_voice_profile_invalidates_cloud_cache_between_teachers(monkeypatch):
    cacheable = sorted((t for t in CACHEABLE_CLOUD_TEXTS if len(t) <= 160), key=len)[0]
    speaker = _make_speaker()
    speaker.set_voice_profile("Sulafat", "vui tươi", False, "cô")
    posts = []

    def fake_post(url, headers=None, json=None, timeout=None):
        assert url.endswith("/interactions")
        posts.append(json["generation_config"]["speech_config"][0]["voice"])
        return FakeCloudResponse(_interactions_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    assert speaker._cloud_audio(cacheable) == FAKE_WAV
    assert speaker._cloud_audio(cacheable) == FAKE_WAV  # cache hit
    assert posts == ["Sulafat"]

    # Đổi cô → cache cũ bị xoá, phải gọi lại bằng giọng mới thay vì đọc nhầm giọng cũ.
    assert speaker.set_voice_profile("Fenrir", "bay bổng", False, "thầy") is True
    assert speaker._cloud_cache == {}
    assert speaker._cloud_audio(cacheable) == FAKE_WAV
    assert posts == ["Sulafat", "Fenrir"]
    assert speaker._cloud_audio(cacheable) == FAKE_WAV  # cache hit cho giọng mới
    assert posts == ["Sulafat", "Fenrir"]

    # Chỉ đổi xưng hô (cô ↔ thầy) cũng phải vô hiệu cache.
    assert speaker.set_voice_profile("Fenrir", "bay bổng", False, "cô") is True
    assert speaker._cloud_cache == {}


def test_cloud_discards_stale_audio_if_profile_changes_mid_request(monkeypatch):
    speaker = _make_speaker()
    speaker.set_voice_profile("Sulafat", "vui tươi", False, "cô")
    cacheable = sorted((t for t in CACHEABLE_CLOUD_TEXTS if len(t) <= 160), key=len)[0]
    older_generation = speaker._voice_profile_generation

    post_calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        post_calls.append(url)
        # Giả lập bé/người lớn đổi cô ngay lúc request đang bay.
        speaker.set_voice_profile("Fenrir", "bay bổng", True, "thầy")
        assert speaker._voice_profile_generation > older_generation
        return FakeCloudResponse(_interactions_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    # Câu trả lời tự do: bỏ audio cũ, không cache.
    assert speaker._cloud_audio("Câu trả lời của cô cũ.") is None
    assert speaker._cloud_cache == {}
    assert len(post_calls) == 1 and post_calls[0].endswith("/interactions")
    # Câu mẫu cố định: cũng bỏ audio cũ, tuyệt đối không ghi cache cho giọng thầy mới.
    speaker.set_voice_profile("Sulafat", "khác", False, "cô")
    before = speaker._voice_profile_generation
    assert speaker._cloud_audio(cacheable) is None
    assert speaker._cloud_cache == {}
    assert speaker._voice_profile_generation > before
    assert len(post_calls) == 2


def test_repeat_last_uses_thay_cue_and_slow_pace_for_thay(monkeypatch):
    speaker = _make_speaker()
    speaker.set_voice_profile("Enceladus", "trầm ấm", False, "thầy")
    speaker._last_repeatable = "Con đặt phép tính trước rồi mới cộng nha."
    said = []
    monkeypatch.setattr(speaker, "say",
                        lambda text, **kw: said.append((text, kw)) or True)
    assert speaker.repeat_last() is True
    text, kw = said[0]
    assert text.startswith("Để thầy đọc chậm lại cho con nghe rõ nha. ")
    assert speaker._last_repeatable == "Con đặt phép tính trước rồi mới cộng nha."
    assert kw == {"allow_cloud": True, "remember": False}

    speaker.set_voice_profile("Leda", "năng động", False, "cô")
    assert speaker.repeat_last() is True
    assert said[1][0].startswith(REPEAT_CUE)

    # Lời nhắc đọc lại của thầy: contents chỉ là nguyên văn (đã có cue "Để thầy
    # đọc chậm lại..."), không nhồi thêm câu hướng dẫn tốc độ để model khỏi đọc to.
    speaker.set_voice_profile("Enceladus", "trầm ấm", False, "thầy")
    prompts = []

    bodies = []

    def fake_post(url, headers=None, json=None, timeout=None):
        assert url.endswith("/interactions")
        bodies.append(json)
        prompts.append(_request_text(json))
        return FakeCloudResponse(_interactions_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    assert speaker._cloud_audio(text) == FAKE_WAV
    assert prompts == [text]
    assert text.startswith("Để thầy đọc chậm lại")
    assert "Lần này đọc chậm hơn nữa" not in prompts[0]
    content = bodies[0]["input"][0]["content"][0]
    assert content["text"] == text
    assert content["annotations"] == [{
        "type": "speech_metadata",
        "style": "trầm ấm; slowly, with clear pauses",
    }]
    assert speaker._voice_salutation == "thầy"


# ──────────────────────────────────────────────
# 5. _play_wav: TIMEOUT ĐỘNG THEO ĐỘ DÀI WAV + DỪNG FALLBACK KHI TIMEOUT
# ──────────────────────────────────────────────

def _make_real_wav(seconds: float, rate: int = 16000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * int(rate * seconds))
    return buffer.getvalue()


@pytest.mark.parametrize("seconds,expected_timeout", [
    (0.5, 30),    # min 30s cho audio ngắn
    (1.0, 30),
    (15.0, 30),
    (16.0, 31),
    (18.5, 34),   # ceil(18.5)=19 + 15
    (45.0, 60),   # WAV dài 45s không bị cắt oan
])
def test_play_wav_timeout_scales_with_wav_duration(monkeypatch, seconds, expected_timeout):
    speaker = _make_speaker()
    speaker._players = [["pw-play", "-"]]
    wav = _make_real_wav(seconds)
    calls = []

    def fake_run(player, **kwargs):
        calls.append((player, kwargs))
        return None

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._play_wav(wav) is True
    assert len(calls) == 1
    assert calls[0][0] == ["pw-play", "-"]
    assert calls[0][1]["input"] == wav
    assert calls[0][1]["timeout"] == expected_timeout


def test_play_wav_invalid_wav_keeps_safe_min_timeout(monkeypatch):
    speaker = _make_speaker()
    speaker._players = [["pw-play", "-"]]
    seen = []

    def fake_run(player, **kwargs):
        seen.append(kwargs["timeout"])
        return None

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._play_wav(b"khong-phai-wav") is True
    assert seen == [30]


def test_play_wav_timeout_stops_fallback_players_and_reports_once(monkeypatch, capsys):
    speaker = _make_speaker()
    speaker._players = [["pw-play", "-"], ["paplay"], ["aplay", "-q"]]
    calls = []
    wav = _make_real_wav(5.0)

    def fake_run(player, **kwargs):
        calls.append((player, kwargs["timeout"]))
        raise subprocess.TimeoutExpired(player, kwargs["timeout"])

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._play_wav(wav) is False
    # Chỉ thử pw-play đúng 1 lần; KHÔNG chạy tiếp paplay/aplay để không cộng dồn 30s.
    assert calls == [(["pw-play", "-"], 30)]
    out = capsys.readouterr().out
    assert "pw-play" in out
    assert "quá thời lượng chờ (30s)" in out
    assert "paplay" not in out
    assert "timed out" not in out


def test_play_wav_non_timeout_player_error_still_tries_next_player(monkeypatch):
    speaker = _make_speaker()
    speaker._players = [["pw-play", "-"], ["paplay"], ["aplay", "-q"]]
    calls = []
    wav = _make_real_wav(1.0)

    def fake_run(player, **kwargs):
        calls.append(player)
        if player[0] == "pw-play":
            raise FileNotFoundError("pw-play biến mất")
        return None

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    assert speaker._play_wav(wav) is True
    assert calls == [["pw-play", "-"], ["paplay"]]


def test_speak_timeout_sets_player_cooldown_and_falls_back_to_espeak_engine(monkeypatch):
    speaker = _make_speaker(vieneu=None)
    cloud_urls = []
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda url, *a, **k: cloud_urls.append(url) or FakeCloudResponse(
                            _interactions_payload(FAKE_WAV)))
    espeak_calls = []
    players = []
    clock = [1000.0]
    timed_out = [False]

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("espeak-ng"):
            espeak_calls.append(cmd)
            return type("P", (), {"stdout": _wav(0.2)})()
        players.append(cmd)
        if cmd and cmd[0] == "pw-play" and not timed_out[0]:
            timed_out[0] = True
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))
        return type("P", (), {"returncode": 0})()

    speaker._players = [["pw-play", "-"], ["paplay"]]
    monkeypatch.setattr(tts_speaker, "monotonic", lambda: clock[0])
    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    # Cloud timeout ở pw-play → dừng phát, không thử paplay; eSpeak vẫn tạo
    # WAV dự phòng nhưng playback bị hoãn do cooldown 60s để không treo tiếp.
    assert speaker._speak("Con thử làm tiếp nha!", allow_cloud=True) is False
    assert cloud_urls == ["https://generativelanguage.googleapis.com/v1beta/interactions"]
    assert len(espeak_calls) == 1
    assert players == [["pw-play", "-"]]
    assert speaker._player_retry_at == 1000.0 + tts_speaker.PLAYER_RETRY_SECONDS

    # Câu kế tiếp trong 60s không chạm trình phát lần nào.
    players.clear()
    espeak_calls.clear()
    clock[0] += 30.0
    assert speaker._speak("Con học tiếp nha!", allow_cloud=True) is False
    assert len(espeak_calls) == 1  # engine vẫn dựng WAV, nhưng playback bị chặn cooldown
    assert players == []

    # Hết cooldown thì phát lại bình thường.
    clock[0] += tts_speaker.PLAYER_RETRY_SECONDS
    assert speaker._speak("Con học tiếp nha!", allow_cloud=False) is True
    assert players[-1] == ["pw-play", "-"]
    assert speaker.last_spoken_source == "eSpeak offline"
