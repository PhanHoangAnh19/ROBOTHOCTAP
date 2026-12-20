"""Unit & integration tests cho bộ Mic + STT Offline (100% RAM, 0 file đĩa Q10, G5/D6)."""

from __future__ import annotations

import array
import json
import subprocess
import sys
import threading
import time

from ai.analyzers.escalation import check_escalation
from ai.audio.mic_listener import (
    CHUNK_BYTES,
    MicVoiceController,
    is_self_echo,
    pcm_clip_ratio,
    pcm_rms,
    preprocess_pcm_for_stt,
    record_utterance_from_chunks,
    speech_band_rms,
)
from ai.audio.stt_worker import (
    VI_INITIAL_PROMPT,
    WhisperSTTClient,
    clean_transcript,
    find_stt_python,
    pcm_to_wav_bytes,
)
from ai.prompts.teacher_personas import TeacherSessionManager


def _tone_chunk(amplitude: int, samples: int = CHUNK_BYTES // 2) -> bytes:
    """Tạo 1 chunk PCM 16-bit mono với biên độ cố định trong RAM."""
    arr = array.array("h", [amplitude if i % 2 == 0 else -amplitude for i in range(samples)])
    if sys.byteorder != "little":
        arr.byteswap()
    return arr.tobytes()


def test_clean_transcript_filters_whisper_hallucinations():
    assert clean_transcript("Cảm ơn các bạn đã theo dõi!") == ""
    assert clean_transcript("Thank you for watching.") == ""
    assert clean_transcript("   ...   ") == ""
    assert clean_transcript("  Cô Minh ơi, 48 cộng 27 làm sao? ") == "Cô Minh ơi, 48 cộng 27 làm sao?"


def test_stt_client_respects_disable_env(monkeypatch):
    monkeypatch.setenv("ROBOT_DISABLE_STT", "1")
    client = WhisperSTTClient(python_bin=sys.executable, model_size="base")
    assert not client.available
    assert client.transcribe_pcm(_tone_chunk(1000)) == ""


def test_find_stt_python_uses_configured_env(tmp_path, monkeypatch):
    fake_py = tmp_path / "python"
    fake_py.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv("ROBOT_STT_PYTHON", str(fake_py))
    assert find_stt_python() == str(fake_py)


def test_stt_client_json_protocol_mock_worker_and_zero_disk_files(tmp_path):
    """Kiểm giao thức JSON-line qua stdin/stdout RAM và xác nhận 0 file âm thanh ghi ra đĩa (Q10)."""
    fake_worker = tmp_path / "fake_stt_worker.py"
    fake_worker.write_text(
        """
import base64, json, sys

print(json.dumps({"ok": True, "ready": True, "model": "mock"}), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    if req.get("cmd") == "quit":
        break
    raw = base64.b64decode(req["pcm_b64"])
    assert len(raw) > 0
    print(json.dumps({"ok": True, "text": "Gọi thầy Khoa hỏi vì sao trời mưa?"}), flush=True)
""",
        encoding="utf-8",
    )
    before = set(tmp_path.iterdir())
    client = WhisperSTTClient(python_bin=sys.executable, model_size="mock")
    client._worker_script = str(fake_worker)
    try:
        assert client.warm_up() is True
        text = client.transcribe_pcm(_tone_chunk(1500), sample_rate=16000, language="vi")
        assert text == "Gọi thầy Khoa hỏi vì sao trời mưa?"
    finally:
        client.close()
    assert client._proc is None
    assert set(tmp_path.iterdir()) == before  # 0 file ghi thêm ra đĩa (Q10)


def test_pcm_rms_and_record_utterance_auto_stops_on_silence():
    quiet = _tone_chunk(60)
    loud = _tone_chunk(2200)
    assert pcm_rms(quiet) < 100
    assert pcm_rms(loud) > 2000

    # 3 chunk nền êm + 4 chunk nói + 6 chunk im lặng (silence_seconds=0.4s -> dừng sau 4 chunk im)
    stream = [quiet] * 3 + [loud] * 4 + [quiet] * 6
    pcm, stats = record_utterance_from_chunks(
        iter(stream),
        sample_rate=16000,
        chunk_ms=100,
        max_seconds=5.0,
        silence_seconds=0.4,
        start_timeout=2.0,
    )
    assert stats["speech_detected"] is True
    assert stats["cancelled"] is False
    assert len(pcm) > 0
    # Phải dừng trước khi đọc hết toàn bộ 6 chunk im cuối nhờ auto-stop
    assert stats["duration_s"] <= 1.2


def test_record_utterance_timeout_and_cancel_return_empty():
    quiet = _tone_chunk(40)
    pcm, stats = record_utterance_from_chunks(
        iter([quiet] * 20),
        chunk_ms=100,
        start_timeout=0.6,
        silence_seconds=0.3,
    )
    assert pcm == b""
    assert stats["speech_detected"] is False

    pcm2, stats2 = record_utterance_from_chunks(
        iter([_tone_chunk(2500)] * 10),
        chunk_ms=100,
        is_cancelled_fn=lambda: True,
    )
    assert pcm2 == b""
    assert stats2["cancelled"] is True


def test_mic_controller_echo_guard_blocks_when_speaker_busy():
    record_calls = []
    transcripts = []

    class FakeSTT:
        available = True
        last_error = ""

        def transcribe_pcm(self, pcm, sample_rate=16000, language="vi"):
            return "Không được gọi khi loa đang bận"

    def fake_record(**kwargs):
        record_calls.append(kwargs)
        return _tone_chunk(2000), {"speech_detected": True, "duration_s": 0.5, "error": ""}

    ctrl = MicVoiceController(
        FakeSTT(),
        transcripts.append,
        is_busy_fn=lambda: True,
        auto_listen=True,
        echo_guard_seconds=0.5,
        record_fn=fake_record,
    )
    ctrl.start()
    try:
        ctrl.trigger_once()
        time.sleep(0.25)
    finally:
        ctrl.close()
    assert record_calls == []
    assert transcripts == []


def test_mic_controller_manual_trigger_dispatches_and_reports_errors():
    states = []
    transcripts = []
    errors = []
    done = threading.Event()

    class FakeSTT:
        available = True
        last_error = ""

        def transcribe_pcm(self, pcm, sample_rate=16000, language="vi"):
            return "Gọi thầy Khoa"

    def ok_record(**kwargs):
        return _tone_chunk(2200), {"speech_detected": True, "duration_s": 0.4, "error": ""}

    def on_text(txt):
        transcripts.append(txt)
        done.set()

    ctrl = MicVoiceController(
        FakeSTT(),
        on_text,
        is_busy_fn=lambda: False,
        on_state=states.append,
        on_error=errors.append,
        echo_guard_seconds=0.0,
        record_fn=ok_record,
    )
    try:
        assert ctrl.trigger_once() is True
        assert done.wait(timeout=2.0)
    finally:
        ctrl.close()
    assert transcripts == ["Gọi thầy Khoa"]
    assert "listening" in states and "transcribing" in states
    assert errors == []

    # Kiểm báo lỗi thiết bị mic qua on_error + last_error
    err_done = threading.Event()

    def err_record(**kwargs):
        return b"", {"speech_detected": False, "duration_s": 0.0, "error": "Mic busy"}

    ctrl_err = MicVoiceController(
        FakeSTT(),
        lambda _t: None,
        on_error=lambda msg: (errors.append(msg), err_done.set()),
        echo_guard_seconds=0.0,
        record_fn=err_record,
    )
    try:
        assert ctrl_err.trigger_once() is True
        assert err_done.wait(timeout=2.0)
        assert ctrl_err.last_error == "Mic busy"
    finally:
        ctrl_err.close()
    assert errors == ["Mic busy"]


def test_spoken_transcript_safety_d6_and_teacher_command_routing():
    esc = check_escalation("Ở lớp con bị bạn đánh")
    assert esc["needs_escalation"] is True

    mgr = TeacherSessionManager()
    info = mgr.observe_user_text("Gọi thầy Khoa")
    assert mgr.current_teacher.id == "thay_khoa"
    assert info["command_only"] is True


def test_cli_help_exposes_mic_flags():
    for script, expected in (
        ("ai/main_monitor.py", ("--mic", "--mic-auto")),
        ("ai/run_full_test.py", ("--test-mic", "--mic-auto")),
    ):
        proc = subprocess.run([sys.executable, script, "--help"], capture_output=True, text=True, check=True)
        for flag in expected:
            assert flag in proc.stdout


def test_initial_prompt_includes_zero_keyboard_voice_commands():
    prompt_lower = VI_INITIAL_PROMPT.lower()
    for phrase in ("chụp vở", "đọc thư", "đố vui", "bé làm thầy", "tâm sự", "uống nước", "yên lặng", "sang bài mới", "đọc lại"):
        assert phrase in prompt_lower


def test_stt_warm_up_async_runs_in_background_and_respects_disabled(monkeypatch):
    monkeypatch.setenv("ROBOT_DISABLE_STT", "1")
    disabled_client = WhisperSTTClient(python_bin=sys.executable, model_size="base")
    assert disabled_client.warm_up_async() is None

    monkeypatch.delenv("ROBOT_DISABLE_STT", raising=False)
    called = threading.Event()
    client = WhisperSTTClient(python_bin=sys.executable, model_size="base")
    monkeypatch.setattr(client, "warm_up", lambda: (called.set() or True))
    t = client.warm_up_async()
    assert t is not None
    assert called.wait(timeout=2.0)
    t.join(timeout=2.0)


def test_mic_controller_auto_listen_deduplicates_errors_and_recovers():
    errors = []
    transcripts = []
    recovered = threading.Event()
    attempt = {"n": 0}

    class FakeSTT:
        available = True
        last_error = ""

        def transcribe_pcm(self, pcm, sample_rate=16000, language="vi"):
            return "chụp vở giúp con"

    def flaky_record(**kwargs):
        attempt["n"] += 1
        if attempt["n"] <= 2:
            return b"", {"speech_detected": False, "duration_s": 0.0, "error": "USB mic disconnected"}
        return _tone_chunk(2200), {"speech_detected": True, "duration_s": 0.4, "error": ""}

    def on_text(txt):
        transcripts.append(txt)
        recovered.set()

    ctrl = MicVoiceController(
        FakeSTT(),
        on_text,
        on_error=errors.append,
        auto_listen=True,
        echo_guard_seconds=0.0,
        record_fn=flaky_record,
    )
    ctrl.start()
    try:
        assert recovered.wait(timeout=4.0)
    finally:
        ctrl.close()

    assert transcripts[0] == "chụp vở giúp con"
    assert errors == ["USB mic disconnected"]  # Không spam lặp lại lỗi giống nhau khi rớt tạm thời
    assert ctrl.last_error == ""


def test_single_click_noise_does_not_trigger_phantom_speech():
    """Tiếng gõ phím/quạt chỉ 1 nhịp 100ms không được kích hoạt tự thoại khi phòng im lặng."""
    quiet = _tone_chunk(60)
    click = _tone_chunk(2500)
    stream = [quiet] * 3 + [click] + [quiet] * 8
    pcm, stats = record_utterance_from_chunks(
        iter(stream),
        chunk_ms=100,
        silence_seconds=0.4,
        start_timeout=1.5,
    )
    assert stats["speech_detected"] is False
    assert pcm == b""


def test_preprocess_pcm_boosts_soft_child_voice_without_clipping():
    soft_voice = _tone_chunk(700)
    boosted = preprocess_pcm_for_stt(soft_voice)
    assert len(boosted) == len(soft_voice)
    assert pcm_rms(boosted) > pcm_rms(soft_voice) * 3.0


def test_is_self_echo_blocks_speaker_loopback_and_allows_real_questions():
    spoken = "A lô a lô, siêu nhân Toán học đâu rồi ta? Cô Minh mang túi kẹo phép tính tới nè!"
    assert is_self_echo("siêu nhân toán học đâu rồi ta", spoken) is True
    assert is_self_echo("Cô Minh mang túi kẹo phép tính", spoken) is True
    assert is_self_echo("Cô ơi 48 cộng 27 làm sao?", spoken) is False
    assert is_self_echo("Đọc thư ba mẹ", spoken) is False


def test_clean_transcript_blocks_prompt_echo_and_youtube_hallucinations():
    assert clean_transcript("Cô Minh, Cô Lan, Cô Sunny, Thầy Khoa") == ""
    assert clean_transcript("Hãy đăng ký kênh để xem thêm nhé") == ""
    assert clean_transcript("Cô Minh ơi bài 2 tính sao ạ?") == "Cô Minh ơi bài 2 tính sao ạ?"


def test_auto_listen_drops_single_syllable_ambient_fillers():
    transcripts = []
    done = threading.Event()
    calls = {"n": 0}

    class FakeSTT:
        available = True
        last_error = ""

        def transcribe_pcm(self, pcm, sample_rate=16000, language="vi"):
            calls["n"] += 1
            return "À..." if calls["n"] == 1 else "Đọc thư ba mẹ"

    def ok_record(**kwargs):
        return _tone_chunk(2000), {"speech_detected": True, "duration_s": 0.4, "error": ""}

    def on_text(txt):
        transcripts.append(txt)
        done.set()

    ctrl = MicVoiceController(
        FakeSTT(),
        on_text,
        auto_listen=True,
        echo_guard_seconds=0.0,
        record_fn=ok_record,
    )
    ctrl.start()
    try:
        assert done.wait(timeout=3.0)
    finally:
        ctrl.close()
    assert transcripts
    assert transcripts[0] == "Đọc thư ba mẹ"
    assert all(t == "Đọc thư ba mẹ" for t in transcripts)


def test_speech_band_rms_suppresses_low_frequency_fan_hum_and_detects_clipping():
    """Tiếng ù quạt 60Hz rất lớn bị lọc thông cao 250Hz triệt mạnh trước VAD; clip nặng được phát hiện."""
    import math

    sr = 16000
    n = CHUNK_BYTES // 2
    hum60 = array.array("h", [int(12000 * math.sin(2 * math.pi * 60.0 * i / sr)) for i in range(n)]).tobytes()
    voice1k = array.array("h", [int(4000 * math.sin(2 * math.pi * 1000.0 * i / sr)) for i in range(n)]).tobytes()
    clipped = _tone_chunk(32767)

    assert pcm_rms(hum60) > 8000
    assert speech_band_rms(hum60, sample_rate=sr) < 1200  # Bị lọc giảm mạnh so với RMS thô
    assert speech_band_rms(voice1k, sample_rate=sr) > 2200  # Giọng nói 1kHz giữ nguyên rõ nét
    assert pcm_clip_ratio(clipped) == 1.0
    assert pcm_clip_ratio(voice1k) == 0.0


def test_high_noise_floor_threshold_is_not_capped_at_2400():
    """Nếu nền ồn cao (vd mic gain cao RMS ~3500), ngưỡng tự thích ứng > 3500 để không bị kẹt thu 10s."""
    noisy_idle = _tone_chunk(3500)
    pcm, stats = record_utterance_from_chunks(
        iter([noisy_idle] * 12),
        chunk_ms=100,
        silence_seconds=0.4,
        start_timeout=0.8,
    )
    assert stats["threshold"] > 5000
    assert stats["speech_detected"] is False
    assert pcm == b""


def test_speaking_immediately_at_window_start_is_captured_with_baseline_noise_floor():
    """Nếu bé bắt đầu nói ngay đầu cửa sổ 200ms khi đã có nền phòng trượt, không được để giọng làm hỏng noise_floor."""
    loud = _tone_chunk(2600)
    quiet = _tone_chunk(80)
    # Bé nói ngay từ chunk 1 (không có khoảng lặng mở đầu) rồi im lặng
    stream = [loud] * 5 + [quiet] * 6
    pcm, stats = record_utterance_from_chunks(
        iter(stream),
        chunk_ms=100,
        silence_seconds=0.4,
        start_timeout=2.0,
        baseline_noise_floor=90.0,
    )
    assert stats["speech_detected"] is True
    assert len(pcm) > 0


def test_manual_trigger_waits_brief_echo_guard_instead_of_silently_dropping():
    """Bấm 'm' ngay sau khi loa vừa tắt sẽ chờ hết echo_guard ngắn rồi thu luôn thay vì mất lượt im lặng."""
    busy = {"flag": True}
    transcripts = []
    done = threading.Event()

    class FakeSTT:
        available = True
        last_error = ""

        def transcribe_pcm(self, pcm, sample_rate=16000, language="vi"):
            return "Cô ơi giải bài 2"

    def ok_record(**kwargs):
        return _tone_chunk(2200), {"speech_detected": True, "duration_s": 0.4, "error": ""}

    ctrl = MicVoiceController(
        FakeSTT(),
        lambda txt: (transcripts.append(txt), done.set()),
        is_busy_fn=lambda: busy["flag"],
        echo_guard_seconds=0.15,
        record_fn=ok_record,
    )
    ctrl.start()
    try:
        assert ctrl.trigger_once() is True
        time.sleep(0.08)
        busy["flag"] = False
        assert done.wait(timeout=2.5)
    finally:
        ctrl.close()
    assert transcripts == ["Cô ơi giải bài 2"]


def test_clean_transcript_normalizes_zipformer_uppercase_and_drops_silence_filler():
    assert clean_transcript("GỌI THẦY KHOA HỎI VÌ SAO TRỜI MƯA") == "Gọi thầy khoa hỏi vì sao trời mưa"
    assert clean_transcript("Ừ") == ""
    assert clean_transcript("  ờ  ") == ""


def test_pcm_to_wav_bytes_encodes_valid_16khz_mono_in_ram():
    import io, wave

    raw = _tone_chunk(1200)
    wav_bytes = pcm_to_wav_bytes(raw, sample_rate=16000)
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.readframes(wf.getnframes()) == raw


def test_cloud_stt_respects_g5_allow_cloud_false_and_falls_back_offline(monkeypatch, tmp_path):
    """Khi allow_cloud=False (chế độ tâm sự t), TUYỆT ĐỐI không gọi Gemini Audio dù cloud_stt=True."""
    cloud_calls = []

    fake_worker = tmp_path / "fake_offline_worker.py"
    fake_worker.write_text(
        """
import json, sys
print(json.dumps({"ok": True, "ready": True, "engine": "zipformer-mock"}), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    if req.get("cmd") == "quit":
        break
    print(json.dumps({"ok": True, "text": "CON MUỐN TÂM SỰ", "engine": "zipformer-mock"}), flush=True)
""",
        encoding="utf-8",
    )

    client = WhisperSTTClient(python_bin=sys.executable, cloud_stt=True)
    client._worker_script = str(fake_worker)

    def fake_gemini(pcm, sample_rate=16000):
        cloud_calls.append(len(pcm))
        return "Cô ơi giải bài 2"

    monkeypatch.setattr(client, "_transcribe_gemini_audio", fake_gemini)
    try:
        # 1. allow_cloud=True -> dùng Gemini Audio
        t1 = client.transcribe_pcm(_tone_chunk(1500), allow_cloud=True)
        assert t1 == "Cô ơi giải bài 2"
        assert len(cloud_calls) == 1

        # 2. allow_cloud=False (G5 tâm sự) -> KHÔNG gọi cloud, dùng worker offline
        t2 = client.transcribe_pcm(_tone_chunk(1500), allow_cloud=False)
        assert t2 == "Con muốn tâm sự"
        assert len(cloud_calls) == 1  # Không tăng!
        assert client.active_engine == "zipformer-mock"

        # 3. Nếu cloud lỗi (trả None) -> tự lùi về worker offline êm ru
        monkeypatch.setattr(client, "_transcribe_gemini_audio", lambda pcm, sample_rate=16000: None)
        t3 = client.transcribe_pcm(_tone_chunk(1500), allow_cloud=True)
        assert t3 == "Con muốn tâm sự"
    finally:
        client.close()


def test_mic_controller_forwards_allow_cloud_fn_for_private_mode():
    received_allow = []
    done = threading.Event()
    private_mode = {"on": True}

    class FakeSTT:
        available = True
        last_error = ""

        def transcribe_pcm(self, pcm, sample_rate=16000, language="vi", *, allow_cloud=True):
            received_allow.append(allow_cloud)
            return "Con đang buồn một chút"

    def ok_record(**kwargs):
        return _tone_chunk(2000), {"speech_detected": True, "duration_s": 0.4, "error": ""}

    ctrl = MicVoiceController(
        FakeSTT(),
        lambda _t: done.set(),
        allow_cloud_fn=lambda: not private_mode["on"],
        echo_guard_seconds=0.0,
        record_fn=ok_record,
    )
    try:
        assert ctrl.trigger_once() is True
        assert done.wait(timeout=2.0)
    finally:
        ctrl.close()
    assert received_allow == [False]
