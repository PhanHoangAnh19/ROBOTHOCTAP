"""Unit test nhanh cho ai/audio/vieneu_worker.py (không nạp ONNX thật)."""

import base64
import io
import json
import sys
import wave

import numpy as np
import pytest

from ai.audio.vieneu_worker import (
    DEFAULT_VIENEU_VOICE,
    VieNeuClient,
    find_vieneu_python,
    pcm_float_to_wav_bytes,
)


def test_pcm_float_to_wav_bytes_valid_mono_header():
    samples = np.sin(np.linspace(0, 2 * np.pi * 220, 2400, dtype=np.float32)) * 1.5
    wav_bytes = pcm_float_to_wav_bytes(samples, sample_rate=24000)
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 24000
        assert wf.getnframes() == 2400


def test_pcm_float_to_wav_bytes_rejects_empty():
    with pytest.raises(ValueError):
        pcm_float_to_wav_bytes(np.array([], dtype=np.float32))


def test_find_vieneu_python_uses_configured_env(tmp_path, monkeypatch):
    fake_py = tmp_path / "python"
    fake_py.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv("ROBOT_VIENEU_PYTHON", str(fake_py))
    assert find_vieneu_python() == str(fake_py)


def test_vieneu_client_protocol_mock_worker_clamps_speed_and_closes(tmp_path):
    """Dùng worker Python giả để kiểm giao thức JSON-line, WAV trả về và đóng sạch."""
    fake_worker = tmp_path / "fake_vieneu_worker.py"
    fake_worker.write_text(
        """
import base64, io, json, sys, wave

def make_wav():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\\x00\\x00" * 240)
    return base64.b64encode(buf.getvalue()).decode("ascii")

print(json.dumps({"ok": True, "ready": True, "mode": "v3nano", "sample_rate": 24000, "voices": ["Trúc Ly", "Minh Quân"]}), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    if req.get("cmd") == "quit":
        break
    assert 0.75 <= req["speed"] <= 1.35
    print(json.dumps({"ok": True, "voice": req["voice"], "wav_b64": make_wav()}), flush=True)
""",
        encoding="utf-8",
    )

    client = VieNeuClient(python_bin=sys.executable, mode="v3nano")
    client._worker_script = str(fake_worker)
    try:
        wav1 = client.synthesize("Chào con!", voice="Trúc Ly", speed=0.2)
        wav2 = client.synthesize("Thầy Khoa đây!", voice="Minh Quân", speed=3.0)
        assert wav1 and wav1[:4] == b"RIFF"
        assert wav2 and wav2[:4] == b"RIFF"
        assert "Trúc Ly" in client.available_voices
        assert "Minh Quân" in client.available_voices
    finally:
        client.close()
    assert client._proc is None


def test_vieneu_client_handles_missing_python():
    client = VieNeuClient(python_bin="", mode="v3nano")
    client._python_bin = None
    client._disabled = True
    assert not client.available
    assert client.synthesize("Xin chào", voice=DEFAULT_VIENEU_VOICE) is None


def test_vieneu_client_respects_disable_env(monkeypatch):
    monkeypatch.setenv("ROBOT_DISABLE_VIENEU", "1")
    client = VieNeuClient(python_bin=sys.executable, mode="v3nano")
    assert not client.available
    assert client.synthesize("Xin chào", voice=DEFAULT_VIENEU_VOICE) is None
