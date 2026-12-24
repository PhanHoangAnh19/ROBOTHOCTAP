"""Màn hình robot khi chưa có Wi-Fi: hướng dẫn phụ huynh đưa mã QR Wi-Fi trên điện thoại trước camera."""

from __future__ import annotations

import numpy as np

try:
    from ai.ui.parent_link import _BG, _WHITE, _draw_text_center, _wrap
except ImportError:
    from ui.parent_link import _BG, _WHITE, _draw_text_center, _wrap

OFFLINE_SPEECH = ("Robot chưa kết nối được Wi-Fi. Ba mẹ mở mã QR Wi-Fi trên điện thoại "
                  "rồi đưa trước camera giúp robot nha.")
FAILED_SPEECH = "Robot chưa kết nối được, ba mẹ kiểm tra lại mã Wi-Fi rồi đưa lại trước camera nha."
CONNECTED_SPEECH = "Robot đã kết nối Wi-Fi rồi nha!"

_STEPS = (
    "Android: Cài đặt → Wi-Fi → mạng đang dùng → Chia sẻ",
    "iPhone: ứng dụng Mật khẩu → Wi-Fi → chọn mạng → Hiện mã",
    "Đưa mã QR trước camera, cách 20–30 cm, giữ yên",
)
_MUTED = (200, 200, 200)
_ACCENT = (80, 200, 255)


def connecting_speech(ssid: str) -> str:
    return f"Robot đọc được mã rồi, đang kết nối Wi-Fi {ssid} nha."


def render_wifi_screen(width: int = 800, height: int = 480, *, connecting_ssid: str = "") -> np.ndarray:
    img = np.full((height, width, 3), _BG, np.uint8)
    title = max(22, int(height * 0.072))
    body = max(14, int(height * 0.038))
    if connecting_ssid:
        _draw_text_center(img, "Đang kết nối Wi-Fi…", width // 2, int(height * 0.36), title, _WHITE)
        _draw_text_center(img, connecting_ssid, width // 2, int(height * 0.52), title, _ACCENT)
        return img
    _draw_text_center(img, "Robot chưa có Wi-Fi", width // 2, int(height * 0.08), title, _WHITE)
    _draw_text_center(img, "Ba mẹ mở mã QR Wi-Fi trên điện thoại và đưa trước camera", width // 2,
                      int(height * 0.22), body, _ACCENT)
    y = int(height * 0.40)
    for i, step in enumerate(_STEPS, 1):
        for j, line in enumerate(_wrap(step, 64)):
            _draw_text_center(img, (f"{i}. " if j == 0 else "   ") + line, width // 2, y, body, _MUTED)
            y += int(body * 1.5)
        y += int(body * 1.2)
    return img
