import io
import subprocess
import threading
import wave

import pytest

from ai.audio import tts_speaker
from ai.audio.tts_speaker import VietnameseSpeaker, _edge_profile


def make_wav(seconds):
    sample_rate = 24000
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\0\0" * sample_rate * seconds)
    return stream.getvalue()


def make_player():
    speaker = VietnameseSpeaker.__new__(VietnameseSpeaker)
    speaker._stop = threading.Event()
    speaker._players = [["pw-play", "-"], ["paplay"], ["aplay", "-q"]]
    speaker._player_retry_at = 0.0
    return speaker


@pytest.mark.parametrize("seconds,expected", [(1, 30), (31, 46)])
def test_wav_player_timeout_tracks_audio_duration(monkeypatch, seconds, expected):
    speaker = make_player()
    seen = []

    def run(command, **kwargs):
        seen.append((command, kwargs["timeout"]))
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(tts_speaker.subprocess, "run", run)
    assert speaker._play_wav(make_wav(seconds)) is True
    assert seen == [(speaker._players[0], expected)]


def test_timed_out_player_does_not_replay_on_other_backends_or_next_phrase(monkeypatch):
    speaker = make_player()
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(tts_speaker.subprocess, "run", run)
    audio = make_wav(1)
    assert speaker._play_wav(audio) is False
    assert calls == [speaker._players[0]]

    # A short cooldown prevents every queued phrase from blocking for another timeout.
    assert speaker._play_wav(audio) is False
    assert calls == [speaker._players[0]]


@pytest.mark.parametrize(
    "vieneu_voice,salutation,expected_voice",
    [
        ("Trúc Ly", "cô", "vi-VN-HoaiMyNeural"),
        ("Mỹ Duyên", "cô", "vi-VN-HoaiMyNeural"),
        ("Ái Hân", "cô", "vi-VN-HoaiMyNeural"),
        ("Minh Quân", "thầy", "vi-VN-NamMinhNeural"),
        ("Anh Khôi", "thầy", "vi-VN-NamMinhNeural"),
        ("Adam", "thầy", "vi-VN-NamMinhNeural"),
    ],
)
def test_edge_profile_uses_correct_gender_and_distinct_timbre_settings(
    vieneu_voice, salutation, expected_voice
):
    voice, rate, pitch = _edge_profile("Sulafat", salutation, vieneu_voice, 1.0)
    assert voice == expected_voice
    assert rate.endswith("%")
    assert pitch.endswith("Hz")


def test_edge_teacher_profiles_have_distinct_rate_pitch_pairs():
    profiles = [
        _edge_profile("Sulafat", "cô", voice_name, speed)
        for voice_name, speed in (("Trúc Ly", 1.05), ("Mỹ Duyên", 0.90), ("Ái Hân", 1.08))
    ]
    assert len({(rate, pitch) for _voice, rate, pitch in profiles}) == 3
    male = [
        _edge_profile("Charon", "thầy", voice_name, speed)
        for voice_name, speed in (("Minh Quân", 1.00), ("Anh Khôi", 0.92), ("Adam", 1.04))
    ]
    assert len({(rate, pitch) for _voice, rate, pitch in male}) == 3
