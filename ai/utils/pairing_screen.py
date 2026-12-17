"""Màn hình ghép robot: mã QR + mã ghép, hiện trên màn hình robot khi chưa được ghép với bé nào.

Phụ huynh mở camera điện thoại quét mã -> trang /ghep-robot?ma=<mã> -> đăng nhập / đăng ký -> chọn con -> ghép.
Dùng OpenCV (cv2.QRCodeEncoder), không thêm thư viện. Chữ dùng font Hershey của OpenCV nên viết không dấu.

- draw_pairing_overlay(frame, info): dán thẻ QR lên khung hình camera (main_monitor).
- render_pairing_screen(info, w, h): ảnh toàn màn hình cho màn hình khuôn mặt robot (Raspberry Pi).
- Chạy thử: python -m utils.pairing_screen [mã] [url] -> lưu pairing_preview.png (không mở camera).
"""
import cv2
import numpy as np

_FONT = cv2.FONT_HERSHEY_SIMPLEX
_INK = (40, 23, 15)        # gần màu thanh bên dashboard (#0f1729), BGR
_BRAND = (245, 69, 106)    # #6a45f5, BGR
_MUTED = (120, 110, 100)


def make_qr(text: str, size: int) -> np.ndarray:
    """Ảnh QR vuông size x size (BGR), có viền trắng (quiet zone) để điện thoại quét dễ."""
    qr = cv2.QRCodeEncoder.create().encode(text)
    if qr.ndim == 3:
        qr = cv2.cvtColor(qr, cv2.COLOR_BGR2GRAY)
    qr = cv2.copyMakeBorder(qr, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=255)
    qr = cv2.resize(qr, (size, size), interpolation=cv2.INTER_NEAREST)
    return cv2.cvtColor(qr, cv2.COLOR_GRAY2BGR)


def _center_text(img, text, y, scale, color, thickness=1):
    (tw, _), _ = cv2.getTextSize(text, _FONT, scale, thickness)
    cv2.putText(img, text, ((img.shape[1] - tw) // 2, y), _FONT, scale, color, thickness, cv2.LINE_AA)


def _pretty_code(code: str) -> str:
    return f"{code[:4]} {code[4:]}" if len(code) == 8 else code


def render_pairing_card(info: dict, width: int = 320) -> np.ndarray:
    """Thẻ trắng: tiêu đề, mã QR, mã ghép, hướng dẫn ngắn."""
    s = width / 320
    qr_size = int(width * 0.78)
    height = int(qr_size + 150 * s)
    card = np.full((height, width, 3), 255, np.uint8)
    cv2.rectangle(card, (0, 0), (width - 1, int(34 * s)), _BRAND, -1)
    _center_text(card, "QUET MA DE GHEP ROBOT", int(23 * s), 0.55 * s, (255, 255, 255), max(1, int(1.5 * s)))
    x = (width - qr_size) // 2
    y = int(42 * s)
    card[y:y + qr_size, x:x + qr_size] = make_qr(info["url"], qr_size)
    y += qr_size + int(30 * s)
    _center_text(card, "Ma ghep: " + _pretty_code(info["code"]), y, 0.7 * s, _INK, max(1, int(2 * s)))
    _center_text(card, "Mo camera dien thoai, quet ma,", y + int(30 * s), 0.45 * s, _MUTED, 1)
    _center_text(card, "dang nhap roi chon con de ghep.", y + int(52 * s), 0.45 * s, _MUTED, 1)
    cv2.rectangle(card, (0, 0), (width - 1, height - 1), (220, 220, 220), 1)
    return card


def draw_pairing_overlay(frame: np.ndarray, info: dict) -> np.ndarray:
    """Dán thẻ QR vào góc phải khung hình camera (cao tối đa ~85% khung)."""
    h, w = frame.shape[:2]
    card = render_pairing_card(info, width=320)
    scale = min(1.0, (h * 0.85) / card.shape[0], (w * 0.45) / card.shape[1])
    if scale < 1.0:
        card = cv2.resize(card, (int(card.shape[1] * scale), int(card.shape[0] * scale)), interpolation=cv2.INTER_AREA)
    ch, cw = card.shape[:2]
    x, y = w - cw - 12, 12
    frame[y:y + ch, x:x + cw] = card
    return frame


def render_pairing_screen(info: dict, width: int = 800, height: int = 480) -> np.ndarray:
    """Toàn màn hình (vd màn hình 7 inch 800x480 của robot): nền tối, thẻ QR ở giữa."""
    screen = np.full((height, width, 3), _INK, np.uint8)
    card_w = min(int(width * 0.9), int(height * 0.95 / 1.25))
    card = render_pairing_card(info, width=card_w)
    if card.shape[0] > height - 16:
        k = (height - 16) / card.shape[0]
        card = cv2.resize(card, (int(card.shape[1] * k), height - 16), interpolation=cv2.INTER_AREA)
    ch, cw = card.shape[:2]
    y, x = (height - ch) // 2, (width - cw) // 2
    screen[y:y + ch, x:x + cw] = card
    return screen


if __name__ == "__main__":
    import sys
    code = sys.argv[1] if len(sys.argv) > 1 else "AB12CD34"
    url = sys.argv[2] if len(sys.argv) > 2 else f"http://192.168.1.10:5173/ghep-robot?ma={code}"
    cv2.imwrite("pairing_preview.png", render_pairing_screen({"code": code, "url": url}))
    print("saved pairing_preview.png")
