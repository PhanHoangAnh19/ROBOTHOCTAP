"""Hỏi phụ huynh lần đầu bật robot: có muốn theo dõi việc học của con trên điện thoại không?

- CÓ  -> hiện mã QR ghép robot (kèm nút "Để sau"); phụ huynh quét, đăng nhập, chọn con.
- KHÔNG -> vào thẳng mặt robot; con học được ngay, robot không gửi gì về dashboard.
- Đổi ý sau này: nói "kết nối ba mẹ" -> robot hiện lại mã QR (mã giữ nguyên).

Phụ huynh trả lời bằng cách CHẠM nút trên màn hình hoặc NÓI "có"/"không" — không cần bàn phím.
Lựa chọn lưu ở ai/.robot_setup.json (ROBOT_SETUP_FILE để đổi chỗ), chỉ hỏi một lần.
Chỉ hỏi khi robot đã tự đăng ký được với backend nhưng chưa ghép; robot đã ghép thì không bao giờ hỏi.
"""

from __future__ import annotations

import json
import os
import re
import threading
import unicodedata

import cv2
import numpy as np

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SETUP_FILE = os.path.join(AI_DIR, ".robot_setup.json")

CHOICE_YES = "yes"
CHOICE_NO = "no"

QUESTION_TITLE = "Ba mẹ có muốn theo dõi việc học của con trên điện thoại không?"
QUESTION_HINT = "Chạm vào nút hoặc nói \"có\" / \"không\""
QUESTION_SPEECH = ("Chào ba mẹ! Ba mẹ có muốn theo dõi việc học của con trên điện thoại không? "
                   "Ba mẹ chạm vào nút trên màn hình, hoặc nói có hay không nha.")
YES_SPEECH = "Ba mẹ quét mã trên màn hình bằng điện thoại để ghép robot với con nha."
NO_SPEECH = ("Dạ, mình học luôn nha. Khi nào ba mẹ muốn theo dõi trên điện thoại "
             "thì nói kết nối ba mẹ là được.")
RECONNECT_UNAVAILABLE_SPEECH = "Robot chưa kết nối được máy chủ, ba mẹ thử lại sau một chút nha."

# Màu BGR (giống thẻ QR ghép robot).
_BG = (40, 23, 15)
_WHITE = (255, 255, 255)
_YES = (94, 160, 34)      # xanh lá
_NO = (120, 110, 100)     # xám
_LATER = (90, 80, 70)


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.replace("đ", "d")
    return re.sub(r"[^a-z0-9 ]+", " ", text).strip()


_NO_RE = re.compile(r"\b(?:khong|ko|hong|thoi|de sau|bo qua|chua can|khoi)\b")
_YES_RE = re.compile(r"\b(?:dong y|muon|ok|oke|duoc|vang)\b")
# "có" phải giữ dấu: bỏ dấu thì "có" và "cô" (bé gọi cô) thành cùng một chữ.
_YES_CO_RE = re.compile(r"(?<!\w)(?:có|ừ)(?!\w)")
_RECONNECT_RE = re.compile(
    r"\b(?:ket noi|ghep|lien ket)\s+(?:voi\s+)?(?:ba me|bo me|phu huynh|dien thoai|tai khoan)\b"
    r"|\b(?:hien|cho xem|mo)\s+(?:lai\s+)?ma(?:\s+qr|\s+ghep)?\b"
)


def parse_yes_no(text: str) -> str | None:
    """'có' -> yes, 'không' -> no; câu không rõ -> None. "không" thắng "có" ("không có đâu")."""
    if not isinstance(text, str):
        return None
    norm = _normalize(text)
    if not norm or len(norm.split()) > 8:
        return None  # câu dài là bé đang nói chuyện khác, không phải trả lời có/không
    if _NO_RE.search(norm):
        return CHOICE_NO
    if _YES_RE.search(norm) or _YES_CO_RE.search(unicodedata.normalize("NFC", text.casefold())):
        return CHOICE_YES
    return None


def is_reconnect_request(text: str) -> bool:
    """Phụ huynh muốn ghép lại sau khi đã chọn 'không': "kết nối ba mẹ", "hiện mã QR"..."""
    return isinstance(text, str) and bool(_RECONNECT_RE.search(_normalize(text)))


class ParentLinkSetup:
    """Lưu lựa chọn của phụ huynh và quyết định màn hình robot hiện gì."""

    def __init__(self, path: str | None = None):
        self.path = path or os.environ.get("ROBOT_SETUP_FILE") or DEFAULT_SETUP_FILE
        self._lock = threading.Lock()
        self._choice = self._load()

    def _load(self) -> str | None:
        try:
            with open(self.path, encoding="utf-8") as f:
                value = json.load(f).get("parent_link")
        except (OSError, ValueError, AttributeError):
            return None
        return value if value in (CHOICE_YES, CHOICE_NO) else None

    @property
    def choice(self) -> str | None:
        with self._lock:
            return self._choice

    def set_choice(self, choice: str) -> None:
        if choice not in (CHOICE_YES, CHOICE_NO):
            raise ValueError(f"choice phải là yes/no, nhận {choice!r}")
        with self._lock:
            self._choice = choice
            try:
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"parent_link": choice}, f)
                os.replace(tmp, self.path)
            except OSError:
                pass  # thẻ nhớ chỉ đọc: vẫn nhớ trong phiên này

    def screen(self, pairing) -> str:
        """'face' | 'question' | 'pairing' — robot chưa ghép (có pairing) mới hỏi/hiện QR."""
        if not isinstance(pairing, dict):
            return "face"
        choice = self.choice
        if choice is None:
            return "question"
        return "pairing" if choice == CHOICE_YES else "face"


# ──────────────────────────────────────────────
# Vẽ màn hình (800x480). Có Pillow + font TrueType thì viết tiếng Việt có dấu, không thì chữ không dấu.
# ──────────────────────────────────────────────

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
)
_font_cache: dict[int, object] = {}


def _font(size: int):
    if size in _font_cache:
        return _font_cache[size]
    font = None
    try:
        from PIL import ImageFont
        for path in _FONT_CANDIDATES:
            if os.path.exists(path):
                font = ImageFont.truetype(path, size)
                break
    except Exception:  # noqa: BLE001 — thiếu Pillow/font thì dùng chữ không dấu của OpenCV
        font = None
    _font_cache[size] = font
    return font


def _ascii(text: str) -> str:
    text = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn").replace("đ", "d").replace("Đ", "D")


def _draw_text_center(img, text: str, center_x: int, y: int, size: int, color) -> None:
    """Vẽ chữ căn giữa theo center_x; y là đỉnh dòng chữ."""
    font = _font(size)
    if font is not None:
        from PIL import Image, ImageDraw
        pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(pil)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        draw.text((center_x - (right - left) // 2 - left, y - top), text, font=font,
                  fill=(color[2], color[1], color[0]))
        img[:] = cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)
        return
    plain = _ascii(text)
    scale = size / 30.0
    (tw, th), _ = cv2.getTextSize(plain, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)
    cv2.putText(img, plain, (center_x - tw // 2, y + th), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 2,
                cv2.LINE_AA)


def _wrap(text: str, max_chars: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > max_chars:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        lines.append(line)
    return lines


def _button(img, rect, label: str, color) -> None:
    x1, y1, x2, y2 = rect
    cv2.rectangle(img, (x1, y1), (x2, y2), color, -1)
    cv2.rectangle(img, (x1, y1), (x2, y2), _WHITE, 2)
    size = max(18, int((y2 - y1) * 0.42))
    _draw_text_center(img, label, (x1 + x2) // 2, (y1 + y2) // 2 - size // 2 - 2, size, _WHITE)


def question_buttons(width: int = 800, height: int = 480) -> dict[str, tuple[int, int, int, int]]:
    """Vùng chạm của hai nút CÓ / KHÔNG (x1, y1, x2, y2)."""
    bw, bh = int(width * 0.34), int(height * 0.24)
    gap = int(width * 0.06)
    y1 = int(height * 0.56)
    x_yes = width // 2 - gap // 2 - bw
    x_no = width // 2 + gap // 2
    return {CHOICE_YES: (x_yes, y1, x_yes + bw, y1 + bh), CHOICE_NO: (x_no, y1, x_no + bw, y1 + bh)}


def render_question_screen(width: int = 800, height: int = 480) -> np.ndarray:
    img = np.full((height, width, 3), _BG, np.uint8)
    title_size = max(20, int(height * 0.068))
    y = int(height * 0.10)
    for line in _wrap(QUESTION_TITLE, 34):
        _draw_text_center(img, line, width // 2, y, title_size, _WHITE)
        y += int(title_size * 1.35)
    _draw_text_center(img, QUESTION_HINT, width // 2, y + int(height * 0.02), max(14, int(height * 0.04)),
                      (200, 200, 200))
    buttons = question_buttons(width, height)
    _button(img, buttons[CHOICE_YES], "CÓ", _YES)
    _button(img, buttons[CHOICE_NO], "KHÔNG", _NO)
    return img


def later_button(width: int = 800, height: int = 480) -> tuple[int, int, int, int]:
    """Nút "Để sau" ở góc phải dưới màn hình QR (ngoài thẻ QR ở giữa)."""
    bw, bh = int(width * 0.19), int(height * 0.13)
    return (width - bw - 12, height - bh - 12, width - 12, height - 12)


def add_later_button(pairing_img: np.ndarray) -> np.ndarray:
    h, w = pairing_img.shape[:2]
    _button(pairing_img, later_button(w, h), "Để sau", _LATER)
    return pairing_img


def hit(rect, x: int, y: int) -> bool:
    x1, y1, x2, y2 = rect
    return x1 <= x <= x2 and y1 <= y <= y2
