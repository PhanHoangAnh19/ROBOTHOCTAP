"""Kết nối Wi-Fi bằng mã QR trên điện thoại (ai/utils/wifi_setup.py, ai/ui/wifi_screen.py)."""

import os
import subprocess
import sys
import time

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils import wifi_setup  # noqa: E402
from utils.wifi_setup import WifiSetup, connect_wifi, parse_wifi_qr  # noqa: E402


@pytest.mark.parametrize("text, expected", [
    ("WIFI:T:WPA;S:Nha Minh;P:12345678;;",
     {"ssid": "Nha Minh", "password": "12345678", "security": "WPA", "hidden": False}),
    ("WIFI:S:Cafe;T:nopass;P:;;", {"ssid": "Cafe", "password": "", "security": "NOPASS", "hidden": False}),
    # Ký tự đặc biệt được escape theo chuẩn: \; \, \: \\ \"
    (r"WIFI:T:WPA;S:a\;b\,c;P:p\:w\\d;H:true;;",
     {"ssid": "a;b,c", "password": "p:w\\d", "security": "WPA", "hidden": True}),
    ("wifi:t:WPA2;s:Lop 1A;p:matkhau;;",
     {"ssid": "Lop 1A", "password": "matkhau", "security": "WPA2", "hidden": False}),
    ("WIFI:S:NoType;P:abc12345;;", {"ssid": "NoType", "password": "abc12345", "security": "WPA", "hidden": False}),
])
def test_parse_wifi_qr(text, expected):
    assert parse_wifi_qr(text) == expected


@pytest.mark.parametrize("text", [
    "", None, "https://example.com", "WIFI:T:WPA;P:nossid;;", "WIFI:S:" + "x" * 33 + ";;",
    "http://192.168.1.10:5173/ghep-robot?ma=AB12CD34",  # mã QR ghép robot không phải Wi-Fi
])
def test_non_wifi_or_invalid_qr_is_ignored(text):
    assert parse_wifi_qr(text) is None


class _Res:
    def __init__(self, code, err=""):
        self.returncode, self.stderr, self.stdout = code, err, ""


def test_connect_uses_nmcli_and_never_shell(monkeypatch):
    monkeypatch.delenv("ROBOT_WIFI_DRY_RUN", raising=False)
    calls = []

    def runner(cmd, **kwargs):
        calls.append(cmd)
        assert "shell" not in kwargs
        return _Res(0)

    info = parse_wifi_qr("WIFI:T:WPA;S:Nha; rm -rf;P:pa ss;H:true;;")
    assert connect_wifi(info, runner=runner) is True
    assert calls[0][:3] == ["nmcli", "--wait", str(wifi_setup.CONNECT_TIMEOUT_SECONDS - 5)]
    assert calls[0][3:] == ["device", "wifi", "connect", "Nha", "password", "pa ss", "hidden", "yes"]


def test_connect_retries_with_sudo_only_on_permission_error(monkeypatch):
    monkeypatch.delenv("ROBOT_WIFI_DRY_RUN", raising=False)
    info = parse_wifi_qr("WIFI:T:WPA;S:Nha;P:12345678;;")
    calls = []

    def denied_then_ok(cmd, **kwargs):
        calls.append(cmd)
        return _Res(1, "Error: Not authorized to control networking.") if len(calls) == 1 else _Res(0)

    assert connect_wifi(info, runner=denied_then_ok) is True
    assert calls[1][:2] == ["sudo", "-n"]

    calls.clear()

    def wrong_password(cmd, **kwargs):
        calls.append(cmd)
        return _Res(4, "Error: Secrets were required, but not provided.")

    assert connect_wifi(info, runner=wrong_password) is False
    assert len(calls) == 1  # sai mật khẩu thì không thử sudo

    def broken(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 1)

    assert connect_wifi(info, runner=broken) is False


def test_connect_password_not_printed(monkeypatch, capsys):
    monkeypatch.delenv("ROBOT_WIFI_DRY_RUN", raising=False)
    connect_wifi(parse_wifi_qr("WIFI:T:WPA;S:Nha;P:bimat123;;"), runner=lambda cmd, **k: _Res(0))
    assert "bimat123" not in capsys.readouterr().out


def test_dry_run_does_not_touch_network(monkeypatch):
    monkeypatch.setenv("ROBOT_WIFI_DRY_RUN", "1")
    assert connect_wifi({"ssid": "x", "password": "y", "security": "WPA", "hidden": False},
                        runner=lambda *a, **k: pytest.fail("không được gọi nmcli")) is True


def _qr_frame(text: str) -> np.ndarray:
    qr = cv2.QRCodeEncoder.create().encode(text)
    if qr.ndim == 3:
        qr = cv2.cvtColor(qr, cv2.COLOR_BGR2GRAY)
    qr = cv2.resize(qr, (300, 300), interpolation=cv2.INTER_NEAREST)
    frame = np.full((480, 640, 3), 255, np.uint8)
    frame[90:390, 170:470] = cv2.cvtColor(qr, cv2.COLOR_GRAY2BGR)
    return frame


def _wait_result(wifi, now):
    for _ in range(100):
        event = wifi.update(None, now)
        if event:
            return event
        time.sleep(0.02)
    return None


def test_flow_offline_scan_connect(monkeypatch):
    monkeypatch.delenv("ROBOT_WIFI_SIMULATE_OFFLINE", raising=False)
    state = {"online": True}
    connected = []

    def connect(info):
        connected.append(info["ssid"])
        state["online"] = True
        return True

    wifi = WifiSetup(online_fn=lambda: state["online"], connect_fn=connect, start_thread=False)
    blank = np.full((480, 640, 3), 255, np.uint8)
    wifi.check_now(0.0)
    assert wifi.update(blank, 1.0) is None and not wifi.show_screen

    # Mất Wi-Fi: chờ hết thời gian tự kết nối lại rồi mới hiện màn hình.
    state["online"] = False
    wifi.check_now(10.0)
    assert wifi.update(blank, 15.0) is None
    assert wifi.update(blank, 10.0 + wifi_setup.OFFLINE_GRACE_SECONDS) == "offline"
    assert wifi.show_screen

    # Mã QR ghép robot (không phải Wi-Fi) bị bỏ qua; mã Wi-Fi thì kết nối.
    assert wifi.update(_qr_frame("http://192.168.1.10:5173/ghep-robot?ma=AB12CD34"), 40.0) is None
    assert wifi.update(_qr_frame("WIFI:T:WPA;S:Nha Moi;P:12345678;;"), 41.0) == "connecting"
    assert wifi.ssid == "Nha Moi"
    assert _wait_result(wifi, 42.0) == "connected"
    assert connected == ["Nha Moi"] and not wifi.show_screen


def test_failed_connect_allows_retry_after_cooldown(monkeypatch):
    monkeypatch.delenv("ROBOT_WIFI_SIMULATE_OFFLINE", raising=False)
    attempts = []
    wifi = WifiSetup(online_fn=lambda: False, connect_fn=lambda info: attempts.append(1) and False,
                     start_thread=False)
    wifi.check_now(0.0)
    assert wifi.update(None, 100.0) == "offline"
    frame = _qr_frame("WIFI:T:WPA;S:Nha;P:saimatkhau;;")
    assert wifi.update(frame, 101.0) == "connecting"
    assert _wait_result(wifi, 102.0) == "failed"
    assert wifi.show_screen  # vẫn ở màn hình hướng dẫn
    assert wifi.update(frame, 103.0) is None  # cùng mã: chờ một lúc mới thử lại
    assert wifi.update(frame, 101.0 + wifi_setup.RETRY_SAME_QR_SECONDS + 1) == "connecting"
    assert _wait_result(wifi, 120.0) == "failed"
    assert len(attempts) == 2


def test_dismiss_hides_screen_and_stops_scanning():
    wifi = WifiSetup(online_fn=lambda: False, connect_fn=lambda info: pytest.fail("không được kết nối"),
                     start_thread=False)
    wifi.check_now(0.0)
    assert wifi.update(None, 100.0) == "offline"
    wifi.dismiss()
    assert not wifi.show_screen
    assert wifi.update(_qr_frame("WIFI:T:WPA;S:Nha;P:12345678;;"), 101.0) is None


def test_setup_enabled_modes(monkeypatch):
    monkeypatch.delenv("ROBOT_WIFI_SIMULATE_OFFLINE", raising=False)
    monkeypatch.setenv("ROBOT_WIFI_SETUP", "off")
    assert wifi_setup.wifi_setup_enabled() is False
    monkeypatch.setenv("ROBOT_WIFI_SETUP", "on")
    assert wifi_setup.wifi_setup_enabled() is True
    monkeypatch.setenv("ROBOT_WIFI_SETUP", "auto")
    monkeypatch.setattr(wifi_setup.shutil, "which", lambda name: None)
    assert wifi_setup.wifi_setup_enabled() is False  # laptop Windows không có nmcli
    monkeypatch.setattr(wifi_setup.shutil, "which", lambda name: "/usr/bin/nmcli")
    assert wifi_setup.wifi_setup_enabled() is True


def test_network_online_reads_nmcli_state(monkeypatch):
    monkeypatch.delenv("ROBOT_WIFI_SIMULATE_OFFLINE", raising=False)
    monkeypatch.setattr(wifi_setup.shutil, "which", lambda name: "/usr/bin/nmcli")
    for state, expected in (("connected", True), ("disconnected", False), ("connecting", False),
                            ("connected (local only)", False), ("connected (site only)", True)):
        monkeypatch.setattr(wifi_setup.subprocess, "run",
                            lambda *a, _s=state, **k: subprocess.CompletedProcess(a, 0, _s + "\n", ""))
        assert wifi_setup.network_online() is expected, state
    monkeypatch.setenv("ROBOT_WIFI_SIMULATE_OFFLINE", "1")
    assert wifi_setup.network_online() is False


def test_wifi_screen_and_monitor_wiring():
    from ui.wifi_screen import render_wifi_screen
    assert render_wifi_screen().shape == (480, 800, 3)
    assert render_wifi_screen(connecting_ssid="Nha Moi").shape == (480, 800, 3)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main_monitor.py")
    with open(path, encoding="utf-8") as f:
        src = f.read().replace("\r\n", "\n")
    assert "wifi = WifiSetup() if pi_auto and wifi_setup_enabled() else None" in src
    assert "wifi_event = wifi.update(raw_frame, visual_now)" in src
    assert 'setup_screen in ("question", "wifi")' in src
