"""
test_tts_expressive.py — Kiểm thử giọng đọc giàu cảm xúc & khóa riêng tư G5 (OpenCode).

Phủ 3 hợp đồng đã thống nhất với agy/Codex:
    1. Piper offline chậm, ấm hơn: length-scale 1.24, noise-scale 0.78,
       noise-w-scale 0.90, sentence-silence 0.42 (chỉnh được qua env, có clamp).
    2. Gemini Expressive TTS tùy chọn (ROBOT_EXPRESSIVE_TTS=1):
       - Mặc định allow_cloud=False; thư ba mẹ `l`, tâm sự `t`, bảo vệ D6
         TUYỆT ĐỐI không gửi/cache lên cloud.
       - Cache chỉ các câu nhắc cố định REMINDERS (không cache câu trả lời/bé).
    3. Fallback D3: cloud lỗi/timeout/trả dữ liệu hỏng/trình phát lỗi thì
       quay ngay về Piper cục bộ, có cooldown tránh spam request.
"""

import ast
import base64
import io
import os
import queue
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
FAKE_PCM = b"\x10\x00" * 800  # 1600 bytes PCM 16-bit


class FakeCloudResponse:
    def __init__(self, payload=None, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def _cloud_payload(audio_bytes=None, *, mime="audio/wav", finish_reason="STOP"):
    audio = FAKE_WAV if audio_bytes is None else audio_bytes
    inline = {"mimeType": mime, "data": base64.b64encode(audio).decode("ascii")}
    candidate = {"content": {"parts": [{"inlineData": inline}]}}
    if finish_reason is not None:
        candidate["finishReason"] = finish_reason
    return {"candidates": [candidate]}


def _make_speaker(*, cloud_key="test-key"):
    speaker = VietnameseSpeaker.__new__(VietnameseSpeaker)
    speaker._queue = queue.Queue(maxsize=4)
    speaker._stop = threading.Event()
    speaker._repeat_lock = threading.Lock()
    speaker._repeat_generation = 0
    speaker._last_repeatable = None
    speaker._nudge_policy = NudgePolicy(quiet_gap_seconds=180.0)
    speaker._reminder_counts = {}
    speaker._players = [["pw-play", "-"]]
    speaker._engines = [("Piper", [
        "/fake/piper", "-m", "/fake/voice.onnx", "--length-scale", "1.24",
        "--noise-scale", "0.78", "--noise-w-scale", "0.90",
        "--sentence-silence", "0.42", "--output-raw",
    ], 16000)]
    speaker._edge = None
    speaker._edge_player = None
    speaker._edge_cache = {}
    speaker._edge_retry_at = 0.0
    speaker._ready = True
    speaker._cloud_key = cloud_key
    speaker._cloud_model = "gemini-3.8-flash-lite-tts"
    speaker._cloud_voice = "Sulafat"
    speaker._cloud_retry_at = 0.0
    speaker._cloud_cache = {}
    return speaker


def _write_fake_piper(tmp_path):
    piper = tmp_path / "piper"
    piper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"fake")
    (tmp_path / "voice.onnx.json").write_text(
        '{"audio": {"sample_rate": 16000}}', encoding="utf-8"
    )
    return piper, model


def _build_with_init(monkeypatch, tmp_path, *, clear_expressive=True):
    piper, model = _write_fake_piper(tmp_path)
    names = ["ROBOT_EDGE_BIN", "ROBOT_PIPER_LENGTH_SCALE", "ROBOT_PIPER_SENTENCE_PAUSE"]
    if clear_expressive:
        names.append("ROBOT_EXPRESSIVE_TTS")
    for name in names:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ROBOT_PIPER_BIN", str(piper))
    monkeypatch.setenv("ROBOT_PIPER_MODEL", str(model))
    monkeypatch.setattr(
        tts_speaker.shutil, "which",
        lambda name: str(piper) if name.endswith("piper") and "espeak" not in name else None,
    )
    monkeypatch.setattr(tts_speaker, "_load_dotenv", lambda *a, **k: None)
    return VietnameseSpeaker(enabled=True)


# ──────────────────────────────────────────────
# 1. PIPER OFFLINE: CHẬM, ẤM, CHỈNH ĐƯỢC QUA ENV
# ──────────────────────────────────────────────

def test_piper_defaults_are_slower_and_warm(monkeypatch, tmp_path):
    """Chốt thông số Codex/agy đã đo thật trên Piper vais1000: 1.32 / 0.72 / 0.42."""
    speaker = _build_with_init(monkeypatch, tmp_path)
    engine = next(e for e in speaker._engines if e[0] == "Piper")
    args = engine[1]

    def val(flag):
        return args[args.index(flag) + 1]

    assert float(val("--length-scale")) == pytest.approx(1.32)
    assert float(val("--length-scale")) > 1.25  # chậm hơn nữa so với 1.25 trước đó
    assert float(val("--noise-scale")) == pytest.approx(0.72)
    assert float(val("--sentence-silence")) == pytest.approx(0.42)
    assert "--output-raw" in args
    assert "--noise-w-scale" not in args  # model vais1000 dùng noise-scale 0.72 đỡ rè


def test_piper_prosody_env_overrides_and_clamps(monkeypatch, tmp_path):
    piper, model = _write_fake_piper(tmp_path)
    for name in ("ROBOT_EXPRESSIVE_TTS", "ROBOT_EDGE_BIN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ROBOT_PIPER_BIN", str(piper))
    monkeypatch.setenv("ROBOT_PIPER_MODEL", str(model))
    monkeypatch.setenv("ROBOT_PIPER_LENGTH_SCALE", "1.35")
    monkeypatch.setenv("ROBOT_PIPER_SENTENCE_PAUSE", "0.5")
    monkeypatch.setattr(
        tts_speaker.shutil, "which",
        lambda name: str(piper) if name.endswith("piper") and "espeak" not in name else None,
    )
    monkeypatch.setattr(tts_speaker, "_load_dotenv", lambda *a, **k: None)
    speaker = VietnameseSpeaker(enabled=True)
    args = next(e for e in speaker._engines if e[0] == "Piper")[1]
    val = lambda flag: args[args.index(flag) + 1]
    assert float(val("--length-scale")) == pytest.approx(1.35)
    assert float(val("--sentence-silence")) == pytest.approx(0.5)

    # Giá trị ngoài biên phải quay về mặc định, không crash và không đưa số rác vào CLI.
    monkeypatch.setenv("ROBOT_PIPER_LENGTH_SCALE", "9.9")
    monkeypatch.setenv("ROBOT_PIPER_SENTENCE_PAUSE", "-5")
    speaker2 = VietnameseSpeaker(enabled=True)
    args2 = next(e for e in speaker2._engines if e[0] == "Piper")[1]
    val2 = lambda flag: args2[args2.index(flag) + 1]
    assert float(val2("--length-scale")) == pytest.approx(1.32)
    assert float(val2("--sentence-silence")) == pytest.approx(0.42)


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
    speaker = _make_speaker(cloud_key="real-looking-key")
    called = []
    monkeypatch.setattr(speaker, "_cloud_audio", lambda text: called.append(text) or FAKE_WAV)
    played = []
    monkeypatch.setattr(speaker, "_play_wav", lambda audio: played.append(audio) or True)
    piper_calls = []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("piper"):
            piper_calls.append(cmd)
            return type("P", (), {"stdout": FAKE_PCM})()
        raise AssertionError(f"Không được chạy lệnh lạ: {cmd}")

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    speaker._speak("Ba mẹ gửi thư cho con. Cố lên con nhé!", allow_cloud=False)
    assert called == []
    assert len(piper_calls) == 1
    assert len(played) == 1 and played[0].startswith(b"RIFF")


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
    requests.HTTPError("429"),
])
def test_cloud_failure_falls_back_to_piper(monkeypatch, failure):
    speaker = _make_speaker()
    monkeypatch.setattr(tts_speaker.monotonic, "monotonic", lambda: 100.0) if False else None
    now = {"t": 100.0}
    monkeypatch.setattr(tts_speaker, "monotonic", lambda: now["t"])

    def fake_post(*args, **kwargs):
        raise failure

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    piper_calls, player_calls = [], []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("piper"):
            piper_calls.append(cmd)
            return type("P", (), {"stdout": FAKE_PCM})()
        player_calls.append((cmd, kwargs.get("input")))
        return type("P", (), {"returncode": 0})()

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    speaker._speak("Con làm tốt lắm!", allow_cloud=True)
    assert len(piper_calls) == 1
    assert len(player_calls) == 1 and player_calls[0][1].startswith(b"RIFF")
    assert speaker._cloud_retry_at > now["t"]


@pytest.mark.parametrize("payload", [
    {"candidates": []},
    {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}]},
    {"candidates": [{"content": {"parts": [{"text": "không có audio"}]}}]},
    _cloud_payload(audio_bytes=b"not-a-wav", mime="audio/wav"),
])
def test_cloud_invalid_payload_returns_none(monkeypatch, payload):
    speaker = _make_speaker()
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(payload))
    assert speaker._cloud_audio("Xin chào con!") is None
    assert speaker._cloud_retry_at > 0


def test_cloud_invalid_base64_returns_none(monkeypatch):
    speaker = _make_speaker()
    payload = {"candidates": [{"content": {"parts": [{
        "inlineData": {"mimeType": "audio/wav", "data": "!!!@@@ khong phai base64"}}]}}]}
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(payload))
    assert speaker._cloud_audio("Xin chào con!") is None


def test_cloud_audio_success_builds_expressive_payload(monkeypatch):
    speaker = _make_speaker(cloud_key="test-key")
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update(url=url, headers=headers, json=json, timeout=timeout)
        return FakeCloudResponse(_cloud_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    audio = speaker._cloud_audio("Con làm đúng rồi! Giỏi quá!")
    assert audio == FAKE_WAV
    assert "gemini-3.8-flash-lite-tts" in captured["url"]
    assert captured["url"].endswith(":generateContent")
    assert captured["headers"]["x-goog-api-key"] == "test-key"
    assert captured["timeout"] == 12
    body = captured["json"]
    assert body["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert body["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Sulafat"
    prompt = body["contents"][0]["parts"][0]["text"]
    assert "giọng cô giáo tiểu học Việt Nam dịu dàng, dễ thương" in prompt
    assert "Ngắt tự nhiên sau dấu phẩy" in prompt
    assert "Con làm đúng rồi! Giỏi quá!" in prompt
    assert speaker._cloud_cache == {}  # câu trả lời học tập không được cache


def test_cloud_success_plays_directly_and_skips_piper(monkeypatch):
    speaker = _make_speaker()
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(_cloud_payload(FAKE_WAV)))
    piper_calls, player_calls = [], []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("piper"):
            piper_calls.append(cmd)
            return type("P", (), {"stdout": FAKE_PCM})()
        player_calls.append((cmd, kwargs.get("input")))
        return type("P", (), {"returncode": 0})()

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    speaker._speak("A, con làm đúng rồi!", allow_cloud=True)
    assert piper_calls == []
    assert len(player_calls) == 1 and player_calls[0][1] == FAKE_WAV


def test_player_failure_falls_back_to_piper(monkeypatch):
    speaker = _make_speaker()
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(_cloud_payload(FAKE_WAV)))
    played = []
    monkeypatch.setattr(speaker, "_play_wav", lambda audio: played.append(audio) or (len(played) > 1))
    piper_calls = []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("piper"):
            piper_calls.append(cmd)
            return type("P", (), {"stdout": FAKE_PCM})()
        raise AssertionError(f"Không được chạy lệnh lạ: {cmd}")

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    speaker._speak("Con thử lại nhé!", allow_cloud=True)
    assert len(piper_calls) == 1
    assert len(played) == 2  # cloud WAV (fail) -> WAV Piper (ok)
    assert played[0] == FAKE_WAV and played[1].startswith(b"RIFF")


def test_cloud_l16_pcm_is_wrapped_and_odd_pcm_rejected(monkeypatch):
    speaker = _make_speaker()
    pcm = b"\x01\x02" * 500
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(_cloud_payload(pcm, mime="audio/L16;rate=24000")))
    audio = speaker._cloud_audio("Xin chào!")
    assert audio.startswith(b"RIFF") and audio[8:12] == b"WAVE"
    with wave.open(io.BytesIO(audio)) as wav:
        assert wav.getframerate() == 24000
        assert wav.readframes(500) == pcm

    speaker2 = _make_speaker()
    monkeypatch.setattr(tts_speaker.requests, "post",
                        lambda *a, **k: FakeCloudResponse(_cloud_payload(b"\x01\x02\x03", mime="audio/L16;rate=24000")))
    assert speaker2._cloud_audio("Xin chào!") is None


def test_cloud_cache_only_fixed_templates_and_bounded(monkeypatch):
    speaker = _make_speaker()
    posts = []

    def fake_post(url, headers=None, json=None, timeout=None):
        posts.append(json["contents"][0]["parts"][0]["text"])
        return FakeCloudResponse(_cloud_payload(FAKE_WAV))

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
        assert template in speaker._cloud_cache

    # Cache tối đa 32 mục, đẩy cũ ra FIFO, không phình vô hạn.
    extra = {f"Nhắc cố định số {i}." for i in range(40)}
    monkeypatch.setattr(tts_speaker, "CACHEABLE_CLOUD_TEXTS", CACHEABLE_CLOUD_TEXTS | extra)
    for text in sorted(extra):
        assert speaker._cloud_audio(text) == FAKE_WAV
    assert len(speaker._cloud_cache) <= 32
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

    def fake_post(*a, **k):
        calls["n"] += 1
        raise requests.Timeout("timeout")

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    assert speaker._cloud_audio("Câu một") is None
    assert speaker._cloud_audio("Câu hai") is None
    assert calls["n"] == 1
    assert speaker._cloud_retry_at == pytest.approx(160.0)

    now["t"] = 161.0
    assert speaker._cloud_audio("Câu ba") is None
    assert calls["n"] == 2


def test_cloud_key_present_skips_edge_reminder_wait(monkeypatch):
    speaker = _make_speaker()
    edge_calls = []
    monkeypatch.setattr(speaker, "_play_edge_reminder", lambda text: edge_calls.append(text) or True)
    monkeypatch.setattr(speaker, "_cloud_audio", lambda text: None)
    piper_calls = []

    def fake_run(cmd, **kwargs):
        if cmd and str(cmd[0]).endswith("piper"):
            piper_calls.append(cmd)
            return type("P", (), {"stdout": FAKE_PCM})()
        return type("P", (), {"returncode": 0})()

    monkeypatch.setattr(tts_speaker.subprocess, "run", fake_run)
    speaker._speak(REMINDERS["posture"][0], allow_edge=True, allow_cloud=True)
    assert edge_calls == []
    assert len(piper_calls) == 1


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


def test_repeat_cloud_prompt_asks_slower_and_clearer_pauses(monkeypatch):
    speaker = _make_speaker()
    captured = []

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.append(json["contents"][0]["parts"][0]["text"])
        return FakeCloudResponse(_cloud_payload(FAKE_WAV))

    monkeypatch.setattr(tts_speaker.requests, "post", fake_post)
    assert speaker._cloud_audio(REPEAT_CUE + "Câu gốc.") == FAKE_WAV
    assert speaker._cloud_audio("Câu thường.") == FAKE_WAV
    assert "Lần này đọc chậm hơn nữa và ngắt rõ giữa các ý." in captured[0]
    assert "Lần này đọc chậm hơn nữa" not in captured[1]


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
        lambda *a, **k: posts.append(1) or FakeCloudResponse(_cloud_payload(FAKE_WAV)),
    )
    assert speaker._cloud_audio(long_template) == FAKE_WAV
    assert speaker._cloud_audio(long_template) == FAKE_WAV
    assert len(posts) == 2  # quá 160 ký tự KHÔNG được cache
    assert speaker._cloud_cache == {}
