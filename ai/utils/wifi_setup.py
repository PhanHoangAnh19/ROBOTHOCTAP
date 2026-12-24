"""Kết nối Wi-Fi cho robot không có bàn phím: phụ huynh đưa mã QR Wi-Fi trên điện thoại trước camera.

Android (Cài đặt -> Wi-Fi -> Chia sẻ) và iPhone (iOS 18, ứng dụng Mật khẩu -> Wi-Fi) hiện được mã QR
chuẩn "WIFI:T:WPA;S:<tên>;P:<mật khẩu>;;". Robot đọc mã bằng OpenCV ngay trong RAM (không lưu ảnh),
rồi gọi NetworkManager (nmcli) để kết nối; mật khẩu được NetworkManager lưu, không in ra log.

Biến môi trường:
    ROBOT_WIFI_SETUP=auto|on|off   auto (mặc định): bật khi máy có nmcli (Raspberry Pi OS Bookworm)
    ROBOT_WIFI_SIMULATE_OFFLINE=1  thử trên laptop: coi như mất Wi-Fi để hiện màn hình quét mã
    ROBOT_WIFI_DRY_RUN=1           thử trên laptop: đọc mã nhưng KHÔNG đổi Wi-Fi thật
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import threading
import time

import cv2

OFFLINE_GRACE_SECONDS = 20.0   # mới bật máy, Wi-Fi cần vài giây để tự kết nối: chưa hiện màn hình ngay
CHECK_INTERVAL_SECONDS = 5.0
SCAN_INTERVAL_SECONDS = 0.3
RETRY_SAME_QR_SECONDS = 15.0
CONNECT_TIMEOUT_SECONDS = 45

_ESCAPABLE = set('\\;,:"')


def _split_fields(body: str) -> list[str]:
    """Tách 'T:WPA;S:a\\;b;P:x;;' theo dấu ; chưa escape."""
    fields, cur, i = [], [], 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body) and body[i + 1] in _ESCAPABLE:
            cur.append(body[i + 1])
            i += 2
            continue
        if ch == ";":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    if cur:
        fields.append("".join(cur))
    return [f for f in fields if f]


def parse_wifi_qr(text: str) -> dict | None:
    """'WIFI:T:WPA;S:Nha Minh;P:12345678;;' -> {'ssid', 'password', 'security', 'hidden'}; mã khác -> None."""
    if not isinstance(text, str) or not text[:5].upper() == "WIFI:":
        return None
    info = {"ssid": "", "password": "", "security": "", "hidden": False}
    for field in _split_fields(text[5:]):
        key, sep, value = field.partition(":")
        if not sep:
            continue
        key = key.strip().upper()
        if key == "S":
            info["ssid"] = value
        elif key == "P":
            info["password"] = value
        elif key == "T":
            info["security"] = value.strip().upper()
        elif key == "H":
            info["hidden"] = value.strip().lower() == "true"
    if not info["ssid"] or len(info["ssid"]) > 32:
        return None
    if info["security"] in ("", "NOPASS"):
        info["security"] = "NOPASS" if not info["password"] else "WPA"
    return info


def wifi_setup_enabled() -> bool:
    mode = os.environ.get("ROBOT_WIFI_SETUP", "auto").strip().lower()
    if mode == "off":
        return False
    if mode == "on" or os.environ.get("ROBOT_WIFI_SIMULATE_OFFLINE") == "1":
        return True
    return shutil.which("nmcli") is not None


def network_online() -> bool:
    """Có mạng hay không. Ưu tiên NetworkManager; không có nmcli thì thử mở đường ra ngoài (không gửi gói)."""
    if os.environ.get("ROBOT_WIFI_SIMULATE_OFFLINE") == "1":
        return False
    if shutil.which("nmcli"):
        try:
            state = subprocess.run(["nmcli", "-t", "-f", "STATE", "general"], capture_output=True,
                                   text=True, timeout=5).stdout.strip().lower()
            if state:
                return state.startswith("connected") and "local only" not in state
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return not s.getsockname()[0].startswith("127.")
    except OSError:
        return False


def _nmcli_connect_args(info: dict) -> list[str]:
    args = ["nmcli", "--wait", str(CONNECT_TIMEOUT_SECONDS - 5), "device", "wifi", "connect", info["ssid"]]
    if info["security"] != "NOPASS" and info["password"]:
        args += ["password", info["password"]]
    if info["hidden"]:
        args += ["hidden", "yes"]
    return args


def connect_wifi(info: dict, runner=subprocess.run) -> bool:
    """Kết nối bằng nmcli; thiếu quyền thì thử lại qua sudo -n (Pi của dự án cấu hình sudo không mật khẩu).
    Mật khẩu chỉ nằm trong tham số gọi nmcli, không bao giờ in ra."""
    if os.environ.get("ROBOT_WIFI_DRY_RUN") == "1":
        return True
    args = _nmcli_connect_args(info)
    for cmd in (args, ["sudo", "-n", *args]):
        try:
            res = runner(cmd, capture_output=True, text=True, timeout=CONNECT_TIMEOUT_SECONDS)
        except (OSError, subprocess.SubprocessError):
            continue
        if res.returncode == 0:
            return True
        err = (res.stderr or "").lower()
        if "not authorized" not in err and "permission" not in err and "insufficient" not in err:
            return False  # sai mật khẩu / không thấy mạng: sudo cũng không giúp
    return False


class WifiSetup:
    """Theo dõi mạng nền; khi mất Wi-Fi thì quét mã QR Wi-Fi trong khung hình camera và tự kết nối.

    Gọi `update(frame, now)` mỗi khung hình từ luồng chính. Trả sự kiện để main_monitor nói/hiện:
      "offline" (lần đầu hiện màn hình), "connecting" (đọc được mã), "connected", "failed".
    """

    def __init__(self, *, online_fn=network_online, connect_fn=connect_wifi, start_thread: bool = True):
        self._online_fn = online_fn
        self._connect_fn = connect_fn
        self._lock = threading.Lock()
        self._online = True
        self._offline_since: float | None = None
        self._screen_shown = False
        self._connecting = False
        self._result: str | None = None
        self._last_scan = 0.0
        self._last_payload = ""
        self._last_payload_at = 0.0
        self.ssid = ""
        self._dismissed = False  # phụ huynh bấm "Để sau": phiên này không hiện màn hình Wi-Fi nữa
        self._force_online = False  # chỉ dùng khi thử trên laptop (ROBOT_WIFI_SIMULATE_OFFLINE)
        self._detector = cv2.QRCodeDetector()
        if start_thread:
            threading.Thread(target=self._watch, name="wifi-watch", daemon=True).start()

    def _watch(self):
        while True:
            self.check_now()
            time.sleep(CHECK_INTERVAL_SECONDS)

    def check_now(self, now: float | None = None) -> None:
        online = self._force_online or bool(self._online_fn())
        now = time.monotonic() if now is None else now
        with self._lock:
            self._online = online
            if online:
                self._offline_since = None
            elif self._offline_since is None:
                self._offline_since = now

    @property
    def show_screen(self) -> bool:
        """True khi đã mất mạng quá thời gian chờ (hoặc đang kết nối): màn hình robot hiện hướng dẫn Wi-Fi."""
        with self._lock:
            return (self._screen_shown or self._connecting) and not self._dismissed

    def dismiss(self) -> None:
        """Chỗ này không có Wi-Fi: vào mặt robot, không quét mã nữa cho tới lần bật sau."""
        with self._lock:
            self._dismissed = True

    @property
    def connecting(self) -> bool:
        with self._lock:
            return self._connecting

    def _decode(self, frame) -> str:
        try:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
            text, _points, _ = self._detector.detectAndDecode(gray)
        except cv2.error:
            return ""
        return text or ""

    def _connect_bg(self, info: dict) -> None:
        ok = False
        try:
            ok = bool(self._connect_fn(info))
        finally:
            if ok:
                if os.environ.get("ROBOT_WIFI_SIMULATE_OFFLINE") == "1":
                    self._force_online = True  # thử trên laptop: coi như đã có mạng
                self.check_now()
            with self._lock:
                self._connecting = False
                self._result = "connected" if ok else "failed"
                if ok:
                    self._screen_shown = False

    def update(self, frame, now: float) -> str | None:
        with self._lock:
            result, self._result = self._result, None
            if result:
                return result
            if self._dismissed or self._online or self._offline_since is None:
                return None
            if not self._screen_shown:
                if now - self._offline_since < OFFLINE_GRACE_SECONDS:
                    return None
                self._screen_shown = True
                return "offline"
            if self._connecting or now - self._last_scan < SCAN_INTERVAL_SECONDS or frame is None:
                return None
            self._last_scan = now
        payload = self._decode(frame)
        info = parse_wifi_qr(payload)
        if info is None:
            return None
        with self._lock:
            if payload == self._last_payload and now - self._last_payload_at < RETRY_SAME_QR_SECONDS:
                return None
            self._last_payload, self._last_payload_at = payload, now
            self._connecting = True
            self.ssid = info["ssid"]
        threading.Thread(target=self._connect_bg, args=(info,), name="wifi-connect", daemon=True).start()
        return "connecting"
