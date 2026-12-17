"""
care_policy.py — Lời nhắc chăm sóc sức khỏe kiểu "người nhà" (Voice-First, màn 10cm).

Cô chăm sóc bé theo nhịp học – nghỉ bằng giọng nói, không cần đọc chữ nhỏ:
    - greeting (1 lần đầu phiên): chào bé ấm áp như người nhà.
    - break (mặc định mỗi 25 phút, env AI_CARE_BREAK_MINUTES): một CÂU GỘP
      đủ "uống nước + vươn vai + nhìn ra xa 20 giây" (20-20-20) → nghỉ 3 phút.
    - water (mặc định mỗi 30 phút, env AI_CARE_WATER_MINUTES): nhắc uống nước
      khi giữa hai lần nghỉ; tự nối lại nếu trùng lúc nghỉ (gộp câu, không
      nói dồn).
    - goodbye: tạm biệt cuối phiên, dặn ăn no/ngủ đủ/đánh răng (1 lần).

Nguyên tắc:
    - Thuần Python: nơi gọi truyền `now` (time.monotonic()); không I/O, không
      đọc giờ hệ thống, không lưu lời bé, không chẩn đoán/không thuốc.
    - Khoảng cách tối thiểu giữa hai lời chăm sóc (mặc định 600s = 10 phút)
      để cô không càm ràm; sự kiện trùng lịch được GỘP thành 1 câu.
    - Tôn trọng `busy=True` (đang chụp vở / chờ AI / chơi Bé làm thầy) và
      `snoozed=True` (nút z Giờ yên lặng): không phát gì; nếu bị trễ thì khi
      rảnh trả 1 câu gộp duy nhất (không xả backlog nhiều câu).

API cho nơi nối (main_monitor):
    care = CareSchedule()                      # đọc env AI_CARE_*_MINUTES
    ev = care.update(now, busy=..., snoozed=...)   # dict | None
    # {"kind": "greeting"|"water"|"break"|"goodbye",
    #  "mood": "care"|"water"|"break",
    #  "text": "..."}
    if ev: speaker.say(ev["text"])              # + đổi mood Mặt Robot theo ev["mood"]
    ... khi thoát: ev = care.goodbye(now)
"""

import math

try:
    from ai.utils.runtime_settings import env_threshold
except ImportError:
    from utils.runtime_settings import env_threshold

EVENT_KINDS = ("greeting", "water", "break", "goodbye")
EVENT_MOODS = ("care", "water", "break")

DEFAULT_WATER_MINUTES = 30.0
DEFAULT_BREAK_MINUTES = 25.0
DEFAULT_MIN_GAP_SECONDS = 600.0   # 10 phút giữa 2 lời chăm sóc

GREETING_TEXTS = (
    "Con yêu ơi, cô chào con nhé! Hôm nay con thấy thế nào? Uống một ngụm nước "
    "rồi cô con mình cùng học thật vui nha! Con nghe rõ cô hong?",
    "Cô chào con yêu! Hôm nay con có chuyện gì vui kể cô nghe với nào. "
    "Uống ngụm nước cho tỉnh táo rồi mình bắt đầu học nhé! Con sẵn sàng chưa nè?",
)

# Câu nhắc nước độc lập (chỉ nói về uống nước, ngắn gọn).
WATER_TEXTS = (
    "Con ơi, uống một ngụm nước cho tỉnh táo rồi học tiếp nha! Con nghe rõ cô hong?",
    "Bình nước của con đâu rồi? Nhấp một ngụm nước mát cho khỏe nha con yêu! "
    "Uống xong mình học tiếp nhé! Con nghe rõ cô hong?",
    "Nghỉ tay một xíu, uống nước rồi mình học tiếp nhé con! Con có cần cô nhắc lại không nè?",
)

# Câu nghỉ 3 phút — LUÔN gộp đủ: uống nước + vươn vai + nhìn xa 20 giây (20-20-20).
BREAK_TEXTS = (
    "Con học chăm quá trời! Cô nhắc nghỉ ba phút thôi: uống một ngụm nước, "
    "vươn vai thật cao và nhìn ra xa hai mươi giây cho mắt khỏe nhé con! Con nhớ chưa nè?",
    "Đến giờ nghỉ ba phút rồi con ơi! Uống nước, vươn vai vài cái rồi nhìn ra xa "
    "hai mươi giây cho mắt nghỉ ngơi nha! Con nghe rõ cô hong?",
    "Sạc pin ba phút nào con yêu! Uống ngụm nước, vươn vai cho giãn cột sống và "
    "tập nhìn ra xa hai mươi giây thật khỏe mắt nhé! Cô đợi con nha! Con làm được hong?",
)

GOODBYE_TEXTS = (
    "Tạm biệt con yêu! Tối nay con ăn cơm no, đánh răng sạch rồi đi ngủ thật sớm "
    "để mai khỏe mạnh học vui nha! Cô chào con!",
    "Hôm nay con học giỏi lắm! Tạm biệt con yêu, nhớ uống đủ nước và ngủ đủ giấc nha! "
    "Mai cô con mình học tiếp nhé!",
)


def _valid_positive(value, name: str) -> float:
    if (not isinstance(value, (int, float)) or isinstance(value, bool)
            or not math.isfinite(value) or value <= 0):
        raise ValueError(f"{name} phải là số dương hữu hạn, nhận {value!r}")
    return float(value)


def _valid_non_negative(value, name: str) -> float:
    if (not isinstance(value, (int, float)) or isinstance(value, bool)
            or not math.isfinite(value) or value < 0):
        raise ValueError(f"{name} phải là số >= 0 hữu hạn, nhận {value!r}")
    return float(value)


def _valid_now(now) -> float:
    if (not isinstance(now, (int, float)) or isinstance(now, bool)
            or not math.isfinite(now)):
        raise ValueError(f"now phải là số hữu hạn, nhận {now!r}")
    return float(now)


def _make_event(kind: str, mood: str, text: str) -> dict:
    return {"kind": kind, "mood": mood, "text": text}


class CareSchedule:
    """
    Lịch lời chăm sóc sức khỏe. Một instance dùng cho một phiên học.

    Tham số:
      water_minutes:    chu kỳ nhắc uống nước (mặc định 30 phút / env).
      break_minutes:    chu kỳ nhắc nghỉ mắt + vươn vai (mặc định 25 phút / env).
      min_gap_seconds:  giãn cách tối thiểu giữa 2 lời chăm sóc (mặc định 600s).
    """

    def __init__(self, water_minutes=None, break_minutes=None,
                 min_gap_seconds: float = DEFAULT_MIN_GAP_SECONDS):
        if water_minutes is None:
            water_minutes = env_threshold(
                "AI_CARE_WATER_MINUTES", DEFAULT_WATER_MINUTES, 5.0, 180.0)
        if break_minutes is None:
            break_minutes = env_threshold(
                "AI_CARE_BREAK_MINUTES", DEFAULT_BREAK_MINUTES, 5.0, 120.0)
        water_minutes = _valid_positive(water_minutes, "water_minutes")
        break_minutes = _valid_positive(break_minutes, "break_minutes")
        self.water_seconds = water_minutes * 60.0
        self.break_seconds = break_minutes * 60.0
        self.min_gap_seconds = _valid_non_negative(min_gap_seconds, "min_gap_seconds")
        self._reset_state()

    def _reset_state(self) -> None:
        self._started = False
        self._finished = False
        self._next_water = None
        self._next_break = None
        self._last_event_at = None
        self._last_now = None
        self._water_turn = 0
        self._break_turn = 0
        self._greeting_turn = 0
        self._goodbye_turn = 0

    # ---------- Cập nhật theo từng frame/mốc thời gian ----------

    def update(self, now: float, busy: bool = False, snoozed: bool = False):
        """
        Gọi đều đặn (mỗi frame cũng được). Trả event dict hoặc None.

        - `busy=True`: đang chụp vở / chờ AI / Bé làm thầy → chưa phát gì.
        - `snoozed=True`: bé bấm Giờ yên lặng → chưa phát gì.
        - Lần đầu gọi khi rảnh: bắt đầu tính giờ phiên + trả greeting.
        - Nhiều mốc đến hạn cùng lúc (vd vừa hết giờ nghỉ vừa hết giờ nước):
          GỘP thành 1 câu break duy nhất, không nói 2 lần liền nhau.
        """
        now = _valid_now(now)
        if busy or snoozed:
            self._last_now = now
            return None
        if self._finished:
            self._last_now = now
            return None

        # Đồng hồ nhảy lùi (máy sleep/reset): neo lại mốc, không im vĩnh viễn.
        if self._last_now is not None and now < self._last_now - 1e-6:
            self._last_now = now
            if self._started:
                self._next_break = now + self.break_seconds
                self._next_water = now + self.water_seconds
                self._last_event_at = None
            return None
        self._last_now = now

        if not self._started:
            self._started = True
            self._next_break = now + self.break_seconds
            self._next_water = now + self.water_seconds
            self._last_event_at = now
            return _make_event(
                "greeting", "care", self._next_text(GREETING_TEXTS, "greeting"))

        break_due = self._next_break is not None and now >= self._next_break
        water_due = self._next_water is not None and now >= self._next_water
        if not break_due and not water_due:
            return None

        if (self._last_event_at is not None
                and now - self._last_event_at < self.min_gap_seconds):
            return None

        if break_due:
            self._next_break = now + self.break_seconds
            if water_due:
                # Trùng lịch: câu break đã gồm uống nước + vươn vai + nhìn xa.
                self._next_water = now + self.water_seconds
            self._last_event_at = now
            return _make_event(
                "break", "break", self._next_text(BREAK_TEXTS, "break"))

        # Chỉ water đến hạn.
        self._next_water = now + self.water_seconds
        self._last_event_at = now
        return _make_event("water", "water", self._next_text(WATER_TEXTS, "water"))

    # ---------- Kết thúc phiên ----------

    def goodbye(self, now: float, busy: bool = False, snoozed: bool = False):
        """Tạm biệt 1 lần khi kết phiên. Trả event hoặc None."""
        now = _valid_now(now)
        if busy or snoozed or self._finished:
            return None
        self._finished = True
        self._last_now = now
        self._last_event_at = now
        return _make_event(
            "goodbye", "care", self._next_text(GOODBYE_TEXTS, "goodbye"))

    # ---------- Tiện ích ----------

    def snapshot(self, now: float) -> dict:
        now = _valid_now(now)
        if self._started:
            water_remaining = round(max(0.0, self._next_water - now), 1)
            break_remaining = round(max(0.0, self._next_break - now), 1)
        else:
            water_remaining = break_remaining = None
        return {
            "started": self._started,
            "finished": self._finished,
            "water_remaining": water_remaining,
            "break_remaining": break_remaining,
        }

    def reset(self) -> None:
        """Bắt đầu phiên mới."""
        self._reset_state()

    def _next_text(self, texts: tuple, kind: str) -> str:
        attr = {
            "greeting": "_greeting_turn",
            "water": "_water_turn",
            "break": "_break_turn",
            "goodbye": "_goodbye_turn",
        }[kind]
        turn = getattr(self, attr)
        setattr(self, attr, turn + 1)
        return texts[turn % len(texts)]


__all__ = [
    "CareSchedule", "EVENT_KINDS", "EVENT_MOODS",
    "GREETING_TEXTS", "WATER_TEXTS", "BREAK_TEXTS", "GOODBYE_TEXTS",
    "DEFAULT_WATER_MINUTES", "DEFAULT_BREAK_MINUTES", "DEFAULT_MIN_GAP_SECONDS",
]
