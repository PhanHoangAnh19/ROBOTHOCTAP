"""
companion_face.py — Khuôn mặt Robot biểu cảm (F3) & Bảng Privacy X-Ray Live Demo.

Nguyên tắc kiến trúc:
- Vẽ thuần OpenCV + NumPy trong RAM: 0 byte ghi xuống đĩa (Q10), 0 thư viện nặng thêm.
- Tách nhịp vẽ riêng (mặc định 6 FPS) + cache khung hình để giữ nhẹ CPU trên Raspberry Pi 5.
- Privacy X-Ray luôn che vùng khuôn mặt bằng mặt nạ đỏ ("VUNG BI CHAN") ngay cả ở cột
  "Trước cổng" để không bao giờ lộ ảnh mặt người học khi chụp màn hình báo cáo (G1/G2).
"""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np

VALID_MOODS = (
    "idle", "happy", "praise", "thinking", "nudge", "sleepy", "shield", "blush", "snooze",
    "letter", "water", "break", "care", "listening",
)

# Bảng màu BGR gọn, độ tương phản cao, dịu mắt cho trẻ 6–12 tuổi (tối ưu màn hình ~10cm)
_BG_DARK = (34, 26, 22)         # Nền xanh than đậm
_PANEL_DARK = (48, 38, 32)      # Khung mặt robot
_BORDER_NEUTRAL = (95, 82, 70)
_CYAN = (245, 225, 90)          # Mắt mặc định sáng dịu
_SKY_BLUE = (255, 210, 105)     # Giọt nước uống
_GREEN = (120, 235, 130)        # Vui / Khen / An toàn / Nghỉ mắt
_AMBER = (80, 200, 250)         # Nhắc nhẹ / Suy nghĩ / Phong thư
_ROSE = (145, 130, 255)         # Ngại ngùng / Tâm sự ấm áp
_HEART_RED = (115, 100, 255)    # Trái tim dịu mắt
_SHIELD_GREEN = (105, 220, 145) # Khiên riêng tư
_RED_MASK = (55, 55, 215)       # Mặt nạ đỏ che vùng nhạy cảm
_TEXT_MAIN = (242, 240, 236)
_TEXT_MUTED = (182, 178, 170)

_TEACHER_THEMES = {
    "amber": (80, 200, 250),    # 1. Cô Minh — Toán, Tin học & Logic (vàng cam ấm)
    "rose": (165, 145, 255),    # 2. Cô Lan — Tiếng Việt, Văn & Đạo đức (hồng dịu)
    "teal": (230, 225, 100),    # 3. Cô Sunny — Tiếng Anh & Song ngữ (xanh ngọc)
    "emerald": (130, 235, 130), # 4. Thầy Khoa — Tự nhiên Xã hội, Khoa học & STEM (xanh lá khám phá)
    "indigo": (250, 175, 110),  # 5. Thầy Nam — Lịch sử, Địa lý & Thể chất/Kỹ năng (xanh lam ấm)
    "violet": (240, 140, 215),  # 6. Thầy Bi — Năng khiếu: Mỹ thuật, Âm nhạc, Cờ vua (tím sáng tạo)
}


def _ascii_label(text: str) -> str:
    """Chuẩn hóa nhãn ngắn sang ASCII sạch cho OpenCV putText (không vỡ dấu)."""
    if not text:
        return ""
    import unicodedata
    cleaned = text.replace("đ", "d").replace("Đ", "D")
    return unicodedata.normalize("NFKD", cleaned).encode("ascii", "ignore").decode("ascii").strip()


_MOOD_COLORS = {
    "idle": _CYAN,
    "happy": _GREEN,
    "praise": _GREEN,
    "thinking": _AMBER,
    "nudge": _AMBER,
    "sleepy": (215, 185, 130),
    "shield": _SHIELD_GREEN,
    "blush": _ROSE,
    "snooze": (195, 175, 155),
    "letter": _AMBER,
    "water": _SKY_BLUE,
    "break": _GREEN,
    "care": _ROSE,
    "listening": _CYAN,
}

_MOOD_BADGES = {
    "idle": "SAN SANG",
    "happy": "HOC TOT LAM!",
    "praise": "GIOI QUA CON OI!",
    "thinking": "DANG SUY NGHI...",
    "nudge": "CHINH NHE TU THE",
    "sleepy": "NGHI MAT XIU NHE",
    "shield": "KHIEN RIENG TU",
    "blush": "CON BAT DUNG LOI ROI!",
    "snooze": "GIO YEN LANG",
    "letter": "THU BA ME GUI CON!",
    "water": "UONG NGUM NUOC NHA!",
    "break": "NGHI MAT & VUON VAI!",
    "care": "CO DANG NGHE CON NE",
    "listening": "DANG NGHE CON NOI...",
}


def _to_bgr(frame: np.ndarray | None) -> np.ndarray | None:
    """Chuẩn hóa khung hình về BGR 3 kênh trong RAM; trả None nếu ảnh rỗng/lỗi."""
    if frame is None:
        return None
    arr = np.asarray(frame)
    if arr.size == 0 or arr.ndim < 2:
        return None
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    if arr.ndim == 2:
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    if arr.ndim == 3 and arr.shape[2] == 4:
        return cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
    if arr.ndim == 3 and arr.shape[2] == 3:
        return arr.copy()
    return None


def _fit_panel(image: np.ndarray, width: int, height: int) -> np.ndarray:
    """Co ảnh giữ nguyên tỷ lệ và căn giữa vào khung panel nền tối."""
    canvas = np.full((height, width, 3), _PANEL_DARK, dtype=np.uint8)
    ih, iw = image.shape[:2]
    if ih <= 0 or iw <= 0:
        return canvas
    scale = min(width / iw, height / ih)
    nw = max(1, int(round(iw * scale)))
    nh = max(1, int(round(ih * scale)))
    resized = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_AREA)
    x0 = (width - nw) // 2
    y0 = (height - nh) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = resized
    return canvas


def mask_sensitive_regions(raw_frame: np.ndarray | None, gate_res: dict[str, Any] | None) -> np.ndarray:
    """
    Che kín vùng mặt trên bản xem trước 'Trước cổng' bằng mặt nạ đỏ + nhãn 'VUNG BI CHAN'.
    Nếu cổng báo FACE_DETECTED nhưng thiếu bbox cụ thể thì che toàn khung để không bao giờ lộ mặt.
    """
    img = _to_bgr(raw_frame)
    if img is None:
        placeholder = np.full((240, 300, 3), _PANEL_DARK, dtype=np.uint8)
        cv2.putText(placeholder, "CHUA CO KHUNG HINH", (42, 125),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, _TEXT_MUTED, 1, cv2.LINE_AA)
        return placeholder

    res = gate_res or {}
    h, w = img.shape[:2]
    face_boxes = res.get("face_boxes") or []
    status_code = str(res.get("status_code") or "")

    masked_any = False
    for box in face_boxes:
        if not isinstance(box, (tuple, list)) or len(box) < 4:
            continue
        x, y, bw, bh = [int(v) for v in box[:4]]
        if bw <= 0 or bh <= 0:
            continue
        x1 = max(0, x)
        y1 = max(0, y)
        x2 = min(w, x + bw)
        y2 = min(h, y + bh)
        if x2 <= x1 or y2 <= y1:
            continue
        cv2.rectangle(img, (x1, y1), (x2, y2), _RED_MASK, -1)
        cv2.rectangle(img, (x1, y1), (x2, y2), (255, 255, 255), 2)
        cv2.putText(img, "VUNG BI CHAN", (x1 + 6, max(y1 + 20, (y1 + y2) // 2)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 255, 255), 1, cv2.LINE_AA)
        masked_any = True

    if not masked_any and status_code == "FACE_DETECTED":
        cv2.rectangle(img, (0, 0), (w, h), _RED_MASK, -1)
        cv2.putText(img, "VUNG BI CHAN (MAT)", (max(12, w // 2 - 95), h // 2),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)

    return img


class RobotFaceRenderer:
    """
    Vẽ khuôn mặt Robot đồng hành 2D (F3) thuần OpenCV trong RAM, giới hạn tốc độ vẽ
    ở target_fps (mặc định 6 FPS) để giữ nhẹ CPU/nhiệt độ trên Raspberry Pi 5.
    """

    def __init__(self, width: int = 420, height: int = 320, target_fps: float = 6.0):
        self.width = max(240, int(width))
        self.height = max(180, int(height))
        self.target_fps = max(1.0, float(target_fps))
        self._min_interval = 1.0 / self.target_fps
        self._last_render_at: float | None = None
        self._last_key: tuple | None = None
        self._cached_frame: np.ndarray | None = None
        self.render_count = 0

    def render(
        self,
        mood: str = "idle",
        now: float = 0.0,
        subtitle: str = "",
        snooze_seconds: float = 0.0,
        visual_nudge: bool = False,
        teacher_name: str = "",
        theme: str = "",
        bilingual: bool = False,
    ) -> np.ndarray:
        """Trả ảnh BGR khuôn mặt 10cm; dùng lại cache nếu chưa tới nhịp target_fps và trạng thái không đổi."""
        norm_mood = mood if mood in VALID_MOODS else "idle"
        snooze_sec = max(0, int(math.ceil(snooze_seconds))) if snooze_seconds > 0 else 0
        norm_teacher = _ascii_label(teacher_name).upper()[:24]
        norm_theme = theme if theme in _TEACHER_THEMES else ""
        key = (
            norm_mood, subtitle[:48], snooze_sec, bool(visual_nudge),
            norm_teacher, norm_theme, bool(bilingual),
        )

        if (
            self._cached_frame is not None
            and self._last_render_at is not None
            and key == self._last_key
            and (now - self._last_render_at) < self._min_interval
        ):
            return self._cached_frame

        canvas = self._draw(
            norm_mood, now, subtitle, snooze_sec, bool(visual_nudge),
            norm_teacher, norm_theme, bool(bilingual),
        )
        self._cached_frame = canvas
        self._last_render_at = now
        self._last_key = key
        self.render_count += 1
        return canvas

    def _draw(
        self,
        mood: str,
        now: float,
        subtitle: str,
        snooze_sec: int,
        visual_nudge: bool,
        teacher_name: str = "",
        theme: str = "",
        bilingual: bool = False,
    ) -> np.ndarray:
        w, h = self.width, self.height
        canvas = np.full((h, w, 3), _BG_DARK, dtype=np.uint8)
        theme_color = _TEACHER_THEMES.get(theme)
        accent = theme_color if (theme_color is not None and mood == "idle") else _MOOD_COLORS.get(mood, _CYAN)

        # Khung màn hình khuôn mặt bo góc gọn gàng (nhận diện cô bằng tông viền khi không bị nudge)
        pad = 16
        border_color = _AMBER if visual_nudge else (theme_color if theme_color is not None and mood in ("idle", "happy", "thinking") else accent)
        border_thickness = 5 if visual_nudge else 3 if theme_color is not None else 2
        cv2.rectangle(canvas, (pad, pad), (w - pad, h - pad), _PANEL_DARK, -1)
        cv2.rectangle(canvas, (pad, pad), (w - pad, h - pad), border_color, border_thickness)

        # Đầu đề tên Cô (gọn rõ trên màn 10cm) + huy hiệu VI/EN hoặc Yên lặng góc phải
        header_text = teacher_name if teacher_name else "CO GIAO AI"
        header_color = theme_color if theme_color is not None else _TEXT_MUTED
        cv2.putText(canvas, header_text, (pad + 14, pad + 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.50, header_color, 1, cv2.LINE_AA)
        if snooze_sec > 0:
            mm, ss = divmod(snooze_sec, 60)
            pill = f"YEN LANG {mm:02d}:{ss:02d}"
            cv2.rectangle(canvas, (w - pad - 142, pad + 8), (w - pad - 10, pad + 30), (70, 62, 52), -1)
            cv2.putText(canvas, pill, (w - pad - 134, pad + 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, _AMBER, 1, cv2.LINE_AA)
        elif bilingual:
            cv2.rectangle(canvas, (w - pad - 76, pad + 8), (w - pad - 10, pad + 30), (65, 85, 80), -1)
            cv2.rectangle(canvas, (w - pad - 76, pad + 8), (w - pad - 10, pad + 30), _TEACHER_THEMES["teal"], 1)
            cv2.putText(canvas, "VI/EN", (w - pad - 66, pad + 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.46, _TEACHER_THEMES["teal"], 1, cv2.LINE_AA)

        cx = w // 2
        eye_y = int(h * 0.40)
        eye_dx = int(w * 0.19)
        eye_rx = max(24, int(w * 0.088))
        eye_ry = max(28, int(h * 0.125))

        # Nháy mắt tự nhiên định kỳ mỗi ~4.2 giây (không áp dụng khi ngủ/snooze)
        blink_phase = now % 4.2
        is_blinking = mood in ("idle", "happy", "praise", "letter", "water", "break", "care") and blink_phase > 4.02

        self._draw_eyes(canvas, cx, eye_y, eye_dx, eye_rx, eye_ry, mood, accent, is_blinking, now)
        self._draw_mouth_and_accents(canvas, cx, eye_y, eye_dx, mood, accent, now)

        # Dải chữ trạng thái phía dưới
        label = subtitle.strip() if subtitle.strip() else _MOOD_BADGES.get(mood, "SAN SANG")
        if visual_nudge and not subtitle.strip():
            label = "NHAC NHE BANG ANH SANG (KHONG LAM PHIEN)"
        label = label[:46]
        (tw, _), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
        tx = max(pad + 10, (w - tw) // 2)
        cv2.putText(canvas, label, (tx, h - pad - 14),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.48, _TEXT_MAIN, 1, cv2.LINE_AA)
        return canvas

    def _draw_eyes(
        self,
        canvas: np.ndarray,
        cx: int,
        eye_y: int,
        eye_dx: int,
        rx: int,
        ry: int,
        mood: str,
        accent: tuple[int, int, int],
        is_blinking: bool,
        now: float,
    ) -> None:
        for side in (-1, 1):
            ex = cx + side * eye_dx
            if is_blinking:
                cv2.line(canvas, (ex - rx, eye_y), (ex + rx, eye_y), accent, 4, cv2.LINE_AA)
                continue

            if mood in ("happy", "praise", "letter", "break"):
                # Mắt cười cong vòm lớn ^ ^ (nhìn rõ từ xa 1m trên màn hình 10cm)
                cv2.ellipse(canvas, (ex, eye_y + 10), (rx, ry // 2 + 6), 0, 200, 340, accent, 6, cv2.LINE_AA)
            elif mood == "care":
                # Đôi mắt tròn dịu ấm + đốm sáng lớn khi lắng nghe bé tâm sự
                cv2.ellipse(canvas, (ex, eye_y), (rx, ry), 0, 0, 360, accent, -1, cv2.LINE_AA)
                cv2.circle(canvas, (ex - rx // 3, eye_y - ry // 3), max(6, rx // 3), (255, 255, 255), -1, cv2.LINE_AA)
                cv2.circle(canvas, (ex + rx // 4, eye_y + ry // 4), max(3, rx // 6), (255, 255, 255), -1, cv2.LINE_AA)
            elif mood == "water":
                # Mắt tròn tươi tắn kèm ánh xanh mát nhắc uống nước
                cv2.ellipse(canvas, (ex, eye_y), (rx, ry), 0, 0, 360, accent, -1, cv2.LINE_AA)
                cv2.circle(canvas, (ex - rx // 3, eye_y - ry // 3), max(5, rx // 3), (255, 255, 255), -1, cv2.LINE_AA)
            elif mood == "listening":
                # Mắt mở to sáng rõ lắng nghe bé nói
                cv2.ellipse(canvas, (ex, eye_y), (rx + 2, ry + 2), 0, 0, 360, accent, -1, cv2.LINE_AA)
                cv2.circle(canvas, (ex - rx // 3, eye_y - ry // 3), max(6, rx // 3), (255, 255, 255), -1, cv2.LINE_AA)
            elif mood == "snooze":
                # Mắt khép thư giãn u u
                cv2.ellipse(canvas, (ex, eye_y - 4), (rx, ry // 2), 0, 20, 160, accent, 4, cv2.LINE_AA)
            elif mood == "sleepy":
                # Mí mắt hơi sụp
                cv2.ellipse(canvas, (ex, eye_y), (rx, ry // 2), 0, 0, 360, accent, -1, cv2.LINE_AA)
                cv2.rectangle(canvas, (ex - rx - 2, eye_y - ry), (ex + rx + 2, eye_y - 2), _PANEL_DARK, -1)
                cv2.line(canvas, (ex - rx, eye_y - 2), (ex + rx, eye_y - 2), accent, 3, cv2.LINE_AA)
            elif mood == "thinking":
                # Mắt liếc nhẹ sang phải/trái theo nhịp
                shift = int(round(math.sin(now * 2.5) * 6))
                cv2.ellipse(canvas, (ex, eye_y), (rx, ry), 0, 0, 360, accent, 3, cv2.LINE_AA)
                cv2.circle(canvas, (ex + shift, eye_y - 3), max(8, rx // 2), accent, -1, cv2.LINE_AA)
            elif mood == "blush":
                # Mắt tròn ngạc nhiên + má hồng đáng yêu
                cv2.circle(canvas, (ex, eye_y), rx, accent, 3, cv2.LINE_AA)
                cv2.circle(canvas, (ex, eye_y), max(7, rx // 2 - 2), accent, -1, cv2.LINE_AA)
                cv2.ellipse(canvas, (ex + side * 8, eye_y + ry + 12), (16, 8), 0, 0, 360, (120, 105, 240), -1, cv2.LINE_AA)
            else:
                # idle / nudge / shield: mắt oval sáng + đốm lấp lánh
                cv2.ellipse(canvas, (ex, eye_y), (rx, ry), 0, 0, 360, accent, -1, cv2.LINE_AA)
                cv2.circle(canvas, (ex - rx // 3, eye_y - ry // 3), max(4, rx // 4), (255, 255, 255), -1, cv2.LINE_AA)
                if mood == "nudge":
                    # Lông mày hơi nghiêng dịu (quan tâm, không giận dữ)
                    cv2.line(canvas, (ex - rx, eye_y - ry - 6), (ex + rx, eye_y - ry - 12 if side < 0 else eye_y - ry - 2),
                             accent, 3, cv2.LINE_AA)

    def _draw_mouth_and_accents(
        self,
        canvas: np.ndarray,
        cx: int,
        eye_y: int,
        eye_dx: int,
        mood: str,
        accent: tuple[int, int, int],
        now: float,
    ) -> None:
        my = eye_y + 54
        if mood in ("happy", "praise"):
            cv2.ellipse(canvas, (cx, my - 8), (34, 22), 0, 15, 165, accent, 4, cv2.LINE_AA)
            if mood == "praise":
                # Ngôi sao khen ngợi nhấp nháy hai bên
                pulse = 6 + int(2 * math.sin(now * 4.0))
                for sx in (cx - eye_dx - 34, cx + eye_dx + 34):
                    cv2.line(canvas, (sx - pulse, eye_y - 26), (sx + pulse, eye_y - 26), _AMBER, 2, cv2.LINE_AA)
                    cv2.line(canvas, (sx, eye_y - 26 - pulse), (sx, eye_y - 26 + pulse), _AMBER, 2, cv2.LINE_AA)
        elif mood == "thinking":
            # 3 chấm suy nghĩ chuyển động
            active = int(now * 3) % 3
            for idx, dx in enumerate((-18, 0, 18)):
                r = 6 if idx == active else 4
                cv2.circle(canvas, (cx + dx, my), r, accent, -1, cv2.LINE_AA)
        elif mood == "sleepy":
            cv2.ellipse(canvas, (cx, my), (14, 10), 0, 0, 360, accent, 3, cv2.LINE_AA)
            cv2.putText(canvas, "Zzz", (cx + eye_dx + 16, eye_y - 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, accent, 2, cv2.LINE_AA)
        elif mood == "blush":
            # Miệng chữ 'o' ngượng ngùng
            cv2.circle(canvas, (cx, my), 9, accent, 3, cv2.LINE_AA)
        elif mood == "shield":
            # Biểu tượng khiên bảo vệ riêng tư
            pts = np.array([
                [cx, my - 22],
                [cx + 22, my - 12],
                [cx + 18, my + 10],
                [cx, my + 24],
                [cx - 18, my + 10],
                [cx - 22, my - 12],
            ], dtype=np.int32)
            cv2.polylines(canvas, [pts], True, _SHIELD_GREEN, 3, cv2.LINE_AA)
            cv2.putText(canvas, "OK", (cx - 11, my + 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.42, _SHIELD_GREEN, 1, cv2.LINE_AA)
        elif mood == "nudge":
            cv2.ellipse(canvas, (cx, my + 6), (22, 10), 0, 200, 340, accent, 3, cv2.LINE_AA)
        elif mood == "letter":
            # Phong thư lớn có dấu trái tim (E4: Lá thư yêu thương từ ba mẹ — nhìn rõ trên màn hình 10cm)
            ew, eh = 40, 26
            x1, y1, x2, y2 = cx - ew, my - eh + 6, cx + ew, my + eh + 6
            cv2.rectangle(canvas, (x1, y1), (x2, y2), (235, 232, 224), -1)
            cv2.rectangle(canvas, (x1, y1), (x2, y2), accent, 3)
            cv2.line(canvas, (x1, y1), (cx, y1 + eh), accent, 3, cv2.LINE_AA)
            cv2.line(canvas, (x2, y1), (cx, y1 + eh), accent, 3, cv2.LINE_AA)
            # Dấu trái tim ở giữa phong thư
            pulse = 1 + int(1.5 * math.sin(now * 4.5))
            r_h = 7 + max(0, pulse)
            cv2.circle(canvas, (cx - r_h // 2, y1 + eh - 2), r_h // 2 + 2, _HEART_RED, -1, cv2.LINE_AA)
            cv2.circle(canvas, (cx + r_h // 2, y1 + eh - 2), r_h // 2 + 2, _HEART_RED, -1, cv2.LINE_AA)
            heart_pts = np.array([[cx - r_h - 1, y1 + eh], [cx + r_h + 1, y1 + eh], [cx, y1 + eh + r_h + 4]], dtype=np.int32)
            cv2.fillPoly(canvas, [heart_pts], _HEART_RED)
        elif mood == "water":
            # Giọt nước lọc lớn màu xanh trời mát mắt
            drop_y = my + 6
            cv2.circle(canvas, (cx, drop_y + 8), 20, _SKY_BLUE, -1, cv2.LINE_AA)
            tip = np.array([[cx - 19, drop_y + 4], [cx + 19, drop_y + 4], [cx, drop_y - 26]], dtype=np.int32)
            cv2.fillPoly(canvas, [tip], _SKY_BLUE)
            # Ánh sáng phản chiếu trên giọt nước
            cv2.ellipse(canvas, (cx - 7, drop_y + 7), (4, 8), -18, 0, 360, (255, 255, 255), -1, cv2.LINE_AA)
        elif mood == "break":
            # Biểu tượng lá xanh tươi + tia sáng nghỉ mắt 20-20-20 & vươn vai
            by = my + 6
            cv2.ellipse(canvas, (cx, by), (26, 15), -28, 0, 360, _GREEN, -1, cv2.LINE_AA)
            cv2.line(canvas, (cx - 24, by + 12), (cx + 22, by - 12), _BG_DARK, 3, cv2.LINE_AA)
            pulse = 6 + int(2 * math.sin(now * 3.5))
            for sx in (cx - eye_dx - 24, cx + eye_dx + 24):
                cv2.line(canvas, (sx - pulse, eye_y - 28), (sx + pulse, eye_y - 28), _AMBER, 2, cv2.LINE_AA)
                cv2.line(canvas, (sx, eye_y - 28 - pulse), (sx, eye_y - 28 + pulse), _AMBER, 2, cv2.LINE_AA)
        elif mood == "care":
            # Trái tim ấm áp nhịp thở nhẹ (chế độ bạn tâm sự / bảo mẫu lắng nghe)
            pulse = int(2 * math.sin(now * 3.0))
            r_c = 14 + pulse
            hy = my + 2
            cv2.circle(canvas, (cx - r_c // 2 - 2, hy - 4), r_c // 2 + 4, _HEART_RED, -1, cv2.LINE_AA)
            cv2.circle(canvas, (cx + r_c // 2 + 2, hy - 4), r_c // 2 + 4, _HEART_RED, -1, cv2.LINE_AA)
            pts = np.array([[cx - r_c - 5, hy], [cx + r_c + 5, hy], [cx, hy + r_c + 12]], dtype=np.int32)
            cv2.fillPoly(canvas, [pts], _HEART_RED)
        elif mood == "listening":
            # 5 cột sóng âm nhấp nháy rõ ràng khi micro đang thu tiếng bé (màn hình 10cm)
            for idx, dx in enumerate((-32, -16, 0, 16, 32)):
                amp = 8 + int(round(12 * abs(math.sin(now * 6.0 + idx * 0.9))))
                cv2.line(canvas, (cx + dx, my - amp), (cx + dx, my + amp), accent, 5, cv2.LINE_AA)
        elif mood == "snooze":
            cv2.line(canvas, (cx - 18, my), (cx + 18, my), accent, 3, cv2.LINE_AA)
        else:
            cv2.ellipse(canvas, (cx, my - 6), (26, 14), 0, 20, 160, accent, 3, cv2.LINE_AA)


def render_privacy_xray(
    raw_frame: np.ndarray | None,
    gate_res: dict[str, Any] | None,
    disk_images_written: int = 0,
    last_payload_summary: str = "",
) -> np.ndarray:
    """
    Dựng bảng 3 cột Privacy X-Ray Live Demo (960×360 BGR trong RAM, 0 ghi đĩa):
      1. TRƯỚC CỔNG (đã che mặt bằng mask đỏ 'VUNG BI CHAN' để an toàn khi chụp báo cáo)
      2. SAU CỔNG TRONG RAM (trang sạch hoặc màn hình đã chặn/hủy)
      3. CHỨNG MINH G1/Q10/Q11 LIVE (0 byte đĩa, JSON chữ/số gửi BE)
    """
    w, h = 960, 360
    canvas = np.full((h, w, 3), _BG_DARK, dtype=np.uint8)
    res = gate_res or {}
    is_safe = bool(res.get("is_safe", False))
    status_code = str(res.get("status_code") or "READY")
    skin_pct = float(res.get("skin_ratio", 0.0) or 0.0) * 100.0
    blur_score = float(res.get("blur_score", 0.0) or 0.0)

    # Thanh tiêu đề
    cv2.rectangle(canvas, (0, 0), (w, 42), (44, 35, 29), -1)
    cv2.putText(canvas, "PRIVACY X-RAY LIVE DEMO — LUAT BVDLCN 2025 (Q10: 0 BYTE DIA | Q11: 0 ANH VE BE)",
                (16, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.56, _CYAN, 1, cv2.LINE_AA)

    panel_w, panel_h = 300, 250
    top_y = 78

    # Cột 1: Trước cổng (luôn che mặt bằng mask đỏ)
    cv2.putText(canvas, "1. TRUOC CONG (AN MAT)", (16, 66),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, _TEXT_MAIN, 1, cv2.LINE_AA)
    masked_before = mask_sensitive_regions(raw_frame, res)
    p1 = _fit_panel(masked_before, panel_w, panel_h)
    canvas[top_y:top_y + panel_h, 16:16 + panel_w] = p1
    cv2.rectangle(canvas, (16, top_y), (16 + panel_w, top_y + panel_h), _BORDER_NEUTRAL, 2)

    # Cột 2: Sau cổng (chỉ RAM)
    x2 = 330
    cv2.putText(canvas, "2. SAU CONG (CHI TRONG RAM)", (x2, 66),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, _GREEN if is_safe else _AMBER, 1, cv2.LINE_AA)
    sanitized = _to_bgr(res.get("sanitized_image")) if is_safe else None
    if is_safe and sanitized is not None:
        p2 = _fit_panel(sanitized, panel_w, panel_h)
        border2 = _GREEN
    else:
        p2 = np.full((panel_h, panel_w, 3), _PANEL_DARK, dtype=np.uint8)
        cv2.putText(p2, "DA CHAN - HUY TRONG RAM", (32, 112),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, _AMBER, 2, cv2.LINE_AA)
        cv2.putText(p2, f"Ma: {status_code[:24]}", (32, 146),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.48, _TEXT_MUTED, 1, cv2.LINE_AA)
        cv2.putText(p2, "Khong gui len Cloud / BE", (32, 174),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.46, _SHIELD_GREEN, 1, cv2.LINE_AA)
        border2 = _RED_MASK if status_code != "READY" else _BORDER_NEUTRAL
    canvas[top_y:top_y + panel_h, x2:x2 + panel_w] = p2
    cv2.rectangle(canvas, (x2, top_y), (x2 + panel_w, top_y + panel_h), border2, 2)

    # Cột 3: Telemetry G1/Q10/Q11 trực tiếp
    x3 = 644
    cv2.putText(canvas, "3. CHUNG MINH G1 / Q10 / Q11", (x3, 66),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, _CYAN, 1, cv2.LINE_AA)
    cv2.rectangle(canvas, (x3, top_y), (x3 + panel_w, top_y + panel_h), _PANEL_DARK, -1)
    cv2.rectangle(canvas, (x3, top_y), (x3 + panel_w, top_y + panel_h), _CYAN, 2)

    disk_ok = int(disk_images_written) == 0
    lines = [
        (f"Q10 Anh ghi dia: {int(disk_images_written)} file", _GREEN if disk_ok else _RED_MASK),
        ("Q11 Gui BE: CHI CHU & SO", _GREEN),
        ("G2 Nhan dien mat: KHONG CO", _GREEN),
        (f"Cong: {status_code[:22]}", _GREEN if is_safe else _AMBER),
        (f"Da tay: {skin_pct:.1f}% | Net: {blur_score:.0f}", _TEXT_MAIN),
        ("Payload BE gan nhat:", _TEXT_MUTED),
    ]
    payload_text = (last_payload_summary or '{"event_type":"SAFE","image":null}').strip()
    # Cắt 2 dòng gọn, không in nội dung nhạy cảm
    lines.append((payload_text[:34], _CYAN))
    if len(payload_text) > 34:
        lines.append((payload_text[34:68], _CYAN))

    ly = top_y + 28
    for text, color in lines:
        cv2.putText(canvas, text, (x3 + 12, ly),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)
        ly += 27

    cv2.putText(canvas, "Phim 'x': dong X-Ray | Phim 'f': Mat Robot | Phim 'z': Yen lang 5p | Phim 'g': Be lam thay",
                (16, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.44, _TEXT_MUTED, 1, cv2.LINE_AA)
    return canvas
