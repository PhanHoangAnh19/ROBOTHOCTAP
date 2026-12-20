"""
parent_report.py — Báo cáo tình hình học tập & sức khỏe của bé gửi Ba Mẹ (Bước 1).

Vai trò trong hệ thống:
    Robot tổng hợp **chỉ số đếm và chủ đề an toàn** trong một phiên học để:
      1. Gửi cảnh báo ngắn khi bé có dấu hiệu cần ba mẹ lưu ý
         (`health_warning_needed(now)`): nhắc tư thế >= 3 lần hoặc buồn ngủ/mỏi mắt
         >= 2 lần trong cửa sổ 30 phút, hoặc cờ D6 (cần người lớn hỗ trợ).
      2. Gửi báo cáo định kỳ 30 phút (`should_emit_periodic(now)`).
      3. Gửi báo cáo kết thúc phiên / khi bé rời đi (`should_emit_session_end`,
         `end_session`).

Nguyên tắc bảo vệ trẻ em (G1/G2/G5/Q9):
    - **Không nhận, không lưu, không gửi nguyên văn lời bé nói** — đặc biệt là
      lời tâm sự (`t`) hay câu D6 (`record_escalation()` KHÔNG có tham số chữ).
    - Không lưu ảnh, âm thanh, không chẩn đoán bệnh, không nhắc thuốc.
    - `record_posture(reason)` chỉ phân loại lý do thành 1 trong 4 nhóm cố định
      (gập cổ / lệch vai / cúi sát / khác) rồi bỏ chuỗi gốc, không lưu lại.
    - `record_study_turn(..., subject=...)` chỉ giữ tên môn học ngắn gọn đã làm sạch.
    - Module thuần Python: không I/O, không đọc giờ hệ thống, không phụ thuộc
      thư viện ngoài. Nơi gọi truyền `now` (nên dùng `time.monotonic()`).

API cho nơi nối (main_monitor):
    tracker = ParentReportTracker()
    # Khi có sự kiện thật trong luồng chính:
    tracker.record_posture(reason, now=now)
    tracker.record_attention("DROWSY"|"DISTRACTED"|"NO_FACE", now=now)
    tracker.record_break(now=now)          # cô nhắc nghỉ mắt + vươn vai
    tracker.record_water(now=now)          # cô nhắc uống nước
    tracker.record_study_turn(teacher_id, subject, had_page=True, now=now)
    tracker.record_escalation(now=now)     # D6 — không truyền lời bé!

    # Mỗi vòng lặp / mỗi giây:
    warning = tracker.health_warning_needed(now)
    if warning:
        publisher.send_parent_report(tracker.build_report(now), warning)
    if tracker.should_emit_session_end(now):
        report = tracker.end_session(now)
        if report:
            publisher.send_parent_report(report, report["summary_text"])
    elif tracker.should_emit_periodic(now):
        report = tracker.build_report(now)
        publisher.send_parent_report(report, report["summary_text"])

    # Khi thoát chương trình (phím q):
    report = tracker.end_session(now)
    if report:
        publisher.send_parent_report(report, report["summary_text"])

Cấu hình môi trường (tuỳ chọn, lỗi/ngoài khoảng tự về mặc định):
    AI_PARENT_ALERT_WINDOW_SECONDS          (mặc định 1800 = 30 phút)
    AI_PARENT_ALERT_COOLDOWN_SECONDS        (mặc định 900  = 15 phút)
    AI_PARENT_ESCALATION_COOLDOWN_SECONDS   (mặc định 300  = 5 phút)
    AI_PARENT_POSTURE_THRESHOLD             (mặc định 3 lần)
    AI_PARENT_DROWSY_THRESHOLD              (mặc định 2 lần)
    AI_PARENT_DISTRACTION_THRESHOLD         (mặc định 4 lần)
    AI_PARENT_LONG_SIT_MINUTES              (mặc định 45 phút)
    AI_PARENT_IDLE_SECONDS                  (mặc định 600 = 10 phút)
"""

import math
import re
import unicodedata

try:
    from ai.utils.runtime_settings import env_threshold
except ImportError:
    from utils.runtime_settings import env_threshold

# ---------- Hằng số công khai ----------

DEFAULT_WINDOW_SECONDS = 1800.0            # 30 phút
DEFAULT_COOLDOWN_SECONDS = 900.0           # 15 phút
DEFAULT_ESCALATION_COOLDOWN_SECONDS = 300.0
DEFAULT_POSTURE_THRESHOLD = 3
DEFAULT_DROWSY_THRESHOLD = 2
DEFAULT_DISTRACTION_THRESHOLD = 4
DEFAULT_LONG_SIT_MINUTES = 45.0
DEFAULT_IDLE_SECONDS = 600.0
DEFAULT_PERIODIC_SECONDS = 1800.0
SUMMARY_MAX_CHARS = 400

FLAG_ESCALATION = "escalation"
FLAG_POSTURE_REPEATED = "posture_repeated"
FLAG_DROWSY_REPEATED = "drowsy_repeated"
FLAG_DISTRACTION_REPEATED = "distraction_repeated"
FLAG_LONG_SITTING = "long_sitting"
HEALTH_FLAG_ORDER = (
    FLAG_ESCALATION,
    FLAG_POSTURE_REPEATED,
    FLAG_DROWSY_REPEATED,
    FLAG_DISTRACTION_REPEATED,
    FLAG_LONG_SITTING,
)

POSTURE_LABELS = {
    "neck": "gập cổ",
    "shoulder": "lệch vai",
    "close": "cúi sát bàn",
    "other": "tư thế chưa chuẩn",
}

REPORT_KEYS = (
    "duration_minutes",
    "posture_alerts",
    "drowsy_alerts",
    "distracted_alerts",
    "water_breaks",
    "eye_breaks",
    "study_turns",
    "pages_read",
    "subjects_studied",
    "health_flags",
    "needs_parent_attention",
    "summary_text",
)


# ---------- Hàm tiện ích thuần ----------

def _valid_now(now) -> float:
    if (not isinstance(now, (int, float)) or isinstance(now, bool)
            or not math.isfinite(now)):
        raise ValueError(f"now phải là số hữu hạn, nhận {now!r}")
    return float(now)


def _positive(value, name: str) -> float:
    if (not isinstance(value, (int, float)) or isinstance(value, bool)
            or not math.isfinite(value) or value <= 0):
        raise ValueError(f"{name} phải là số dương hữu hạn, nhận {value!r}")
    return float(value)


def _non_negative(value, name: str) -> float:
    if (not isinstance(value, (int, float)) or isinstance(value, bool)
            or not math.isfinite(value) or value < 0):
        raise ValueError(f"{name} phải là số >= 0 hữu hạn, nhận {value!r}")
    return float(value)


def _positive_int(value, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{name} phải là số nguyên >= 1, nhận {value!r}")
    return int(value)


def _env_float(name: str, default: float, low: float, high: float) -> float:
    return float(env_threshold(name, default, low, high))


def _env_int(name: str, default: int, low: int, high: int) -> int:
    return int(round(env_threshold(name, default, float(low), float(high))))


def _fold(text: str) -> str:
    """Chữ thường, bỏ dấu tiếng Việt (chỉ dùng để phân loại, không lưu chuỗi gốc)."""
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.replace("đ", "d").replace("Đ", "D")
    return text.casefold()


_NECK_TOKEN_RE = re.compile(r"\bco\b")


def _classify_posture_reason(reason) -> str:
    """Phân loại lý do tư thế thành 4 nhóm cố định; bỏ hoàn toàn chuỗi gốc."""
    if not isinstance(reason, str):
        return "other"
    folded = _fold(reason)
    if any(k in folded for k in ("sat ban", "khoang cach", "cui", "close")):
        return "close"
    if ("gap co" in folded or "cui co" in folded or "neck" in folded
            or _NECK_TOKEN_RE.search(folded)):
        return "neck"
    if any(k in folded for k in ("lech vai", "vai", "shoulder")):
        return "shoulder"
    return "other"


def _normalize_attention(state) -> str | None:
    """Chuẩn hoá trạng thái chú ý -> 'drowsy' | 'distracted' | None."""
    if not isinstance(state, str):
        return None
    folded = _fold(state).strip()
    if folded in ("drowsy", "buon ngu", "ngu gat", "moi mat", "nhammat"):
        return "drowsy"
    if folded in ("distracted", "no_face", "away", "mat tap trung", "quay dau", "khong thay mat"):
        return "distracted"
    return None


def _clean_subject(subject) -> str:
    """Giữ tên môn học ngắn gọn, in được cho phụ huynh; bỏ ký tự lạ/chuỗi quá dài."""
    if not isinstance(subject, str):
        return ""
    text = unicodedata.normalize("NFC", subject)
    kept = []
    for ch in text:
        if ch.isalnum() or ch in " -_&/.":
            kept.append(ch)
        elif ch.isspace():
            kept.append(" ")
    cleaned = " ".join("".join(kept).split())
    return cleaned[:40].strip()


def _dominant_reason(reason_counts: dict) -> str:
    best_key = "other"
    best_val = -1
    for key in ("neck", "shoulder", "close", "other"):
        val = int(reason_counts.get(key, 0))
        if val > best_val:
            best_key, best_val = key, val
    return POSTURE_LABELS.get(best_key, POSTURE_LABELS["other"])


def _cap_text(text: str, limit: int = SUMMARY_MAX_CHARS) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[:limit]
    cut = text[: limit - 1].rstrip()
    if " " in cut and len(cut) > 40:
        cut = cut.rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut + "…"


def _fmt_minutes(minutes: float) -> str:
    if minutes < 1.0:
        return "dưới 1 phút"
    rounded = round(minutes)
    if abs(minutes - rounded) < 0.05:
        return f"{int(rounded)} phút"
    return f"{minutes:.1f} phút".replace(".0 phút", " phút")


class ParentReportTracker:
    """
    Bộ thu thập số liệu an toàn cho báo cáo Ba Mẹ trong 1 phiên học.

    Mọi phương thức `record_*` chấp nhận thêm `now=<float>` (tuỳ chọn):
      - Có `now`: mốc thời gian sự kiện chính xác -> thời lượng phiên & cửa sổ cảnh
        báo chuẩn.
      - Không có `now`: dùng mốc `now` gần nhất mà các hàm kiểm tra đã thấy; nếu
        chưa có mốc nào thì tự neo vào lần gọi `now` kế tiếp (không crash).
    """

    def __init__(
        self,
        *,
        window_seconds=None,
        cooldown_seconds=None,
        escalation_cooldown_seconds=None,
        posture_threshold=None,
        drowsy_threshold=None,
        distraction_threshold=None,
        long_sit_minutes=None,
        idle_seconds=None,
    ):
        if window_seconds is None:
            window_seconds = _env_float(
                "AI_PARENT_ALERT_WINDOW_SECONDS", DEFAULT_WINDOW_SECONDS, 60.0, 7200.0)
        if cooldown_seconds is None:
            cooldown_seconds = _env_float(
                "AI_PARENT_ALERT_COOLDOWN_SECONDS", DEFAULT_COOLDOWN_SECONDS, 0.0, 7200.0)
        if escalation_cooldown_seconds is None:
            escalation_cooldown_seconds = _env_float(
                "AI_PARENT_ESCALATION_COOLDOWN_SECONDS",
                DEFAULT_ESCALATION_COOLDOWN_SECONDS, 0.0, 7200.0)
        if posture_threshold is None:
            posture_threshold = _env_int(
                "AI_PARENT_POSTURE_THRESHOLD", DEFAULT_POSTURE_THRESHOLD, 1, 50)
        if drowsy_threshold is None:
            drowsy_threshold = _env_int(
                "AI_PARENT_DROWSY_THRESHOLD", DEFAULT_DROWSY_THRESHOLD, 1, 50)
        if distraction_threshold is None:
            distraction_threshold = _env_int(
                "AI_PARENT_DISTRACTION_THRESHOLD", DEFAULT_DISTRACTION_THRESHOLD, 1, 100)
        if long_sit_minutes is None:
            long_sit_minutes = _env_float(
                "AI_PARENT_LONG_SIT_MINUTES", DEFAULT_LONG_SIT_MINUTES, 10.0, 240.0)
        if idle_seconds is None:
            idle_seconds = _env_float(
                "AI_PARENT_IDLE_SECONDS", DEFAULT_IDLE_SECONDS, 30.0, 7200.0)

        self.window_seconds = _positive(window_seconds, "window_seconds")
        self.cooldown_seconds = _non_negative(cooldown_seconds, "cooldown_seconds")
        self.escalation_cooldown_seconds = _non_negative(
            escalation_cooldown_seconds, "escalation_cooldown_seconds")
        self.posture_threshold = _positive_int(posture_threshold, "posture_threshold")
        self.drowsy_threshold = _positive_int(drowsy_threshold, "drowsy_threshold")
        self.distraction_threshold = _positive_int(
            distraction_threshold, "distraction_threshold")
        self.long_sit_minutes = _positive(long_sit_minutes, "long_sit_minutes")
        self.idle_seconds = _positive(idle_seconds, "idle_seconds")

        self._clock_last = None
        self._lifetime = {
            "sessions": 0,
            "duration_minutes": 0.0,
            "posture_alerts": 0,
            "drowsy_alerts": 0,
            "distracted_alerts": 0,
            "water_breaks": 0,
            "eye_breaks": 0,
            "study_turns": 0,
            "pages_read": 0,
            "escalation_count": 0,
        }
        # Cooldown cảnh báo giữ lại giữa các phiên để không làm phiền ba mẹ.
        self._last_warn_at = {"posture": None, "drowsy": None, "escalation": None}
        self._reset_session_state()

    # ---------- Trạng thái phiên ----------

    def _reset_session_state(self) -> None:
        self._clock_last = None
        self._session_started_at = None
        self._last_activity_at = None
        self._last_periodic_at = None
        self._last_break_at = None
        self._window_started_at = None

        self._posture_alerts = 0
        self._drowsy_alerts = 0
        self._distracted_alerts = 0
        self._water_breaks = 0
        self._eye_breaks = 0
        self._study_turns = 0
        self._pages_read = 0
        self._escalation_count = 0
        self._subjects = []          # [(fold, display)] — giữ thứ tự xuất hiện
        self._reason_counts = {"neck": 0, "shoulder": 0, "close": 0, "other": 0}

        self._win_posture = 0
        self._win_drowsy = 0
        self._win_distracted = 0
        self._win_escalation = 0
        self._win_reason_counts = {"neck": 0, "shoulder": 0, "close": 0, "other": 0}

    def _has_any_record(self) -> bool:
        return bool(
            self._posture_alerts or self._drowsy_alerts or self._distracted_alerts
            or self._water_breaks or self._eye_breaks or self._study_turns
            or self._pages_read or self._escalation_count
        )

    def has_activity(self) -> bool:
        """Phiên có hoạt động học/giám sát đáng gửi báo cáo chưa (không tính nhắc nước/nghỉ đơn lẻ)."""
        return bool(
            self._posture_alerts or self._drowsy_alerts or self._distracted_alerts
            or self._study_turns or self._pages_read or self._escalation_count
        )

    def _observe_time(self, now) -> float:
        now = _valid_now(now)
        if self._clock_last is not None and now < self._clock_last - 1e-9:
            # Đồng hồ nhảy lùi (máy ngủ/reset): neo lại mốc, giữ số đếm, bỏ cooldown cũ.
            anchor = now
            if self._session_started_at is not None:
                self._session_started_at = anchor
            if self._last_activity_at is not None:
                self._last_activity_at = anchor
            if self._last_periodic_at is not None:
                self._last_periodic_at = anchor
            if self._last_break_at is not None:
                self._last_break_at = anchor
            if self._window_started_at is not None:
                self._window_started_at = anchor
            for key in self._last_warn_at:
                self._last_warn_at[key] = None
        self._clock_last = now
        if self._session_started_at is None and self._has_any_record():
            self._session_started_at = now
            self._last_activity_at = now
            self._last_periodic_at = now
            if self._window_started_at is None:
                self._window_started_at = now
        return now

    def _touch(self, now) -> None:
        """Cập nhật mốc thời gian cho 1 sự kiện vừa ghi nhận."""
        t = _valid_now(now) if now is not None else self._clock_last
        if t is None:
            return  # chưa có mốc nào: sẽ neo khi hàm nhận `now` được gọi
        self._observe_time(t)
        if self._session_started_at is None:
            self._session_started_at = t
            self._last_periodic_at = t
            if self._window_started_at is None:
                self._window_started_at = t
        self._last_activity_at = t

    def _roll_window(self, now: float) -> None:
        if self._window_started_at is None:
            self._window_started_at = now
            return
        if now - self._window_started_at >= self.window_seconds - 1e-9:
            self._window_started_at = now
            self._win_posture = 0
            self._win_drowsy = 0
            self._win_distracted = 0
            self._win_escalation = 0
            self._win_reason_counts = {"neck": 0, "shoulder": 0, "close": 0, "other": 0}

    # ---------- Ghi nhận sự kiện sạch (chỉ số đếm, không nguyên văn) ----------

    def _count_window(self, now, kind: str, category: str | None = None) -> None:
        """Cộng bộ đếm cửa sổ cảnh báo; tự roll cửa sổ theo đúng mốc sự kiện."""
        t = _valid_now(now) if now is not None else self._clock_last
        if t is not None:
            self._roll_window(t)
        if kind == "posture":
            self._win_posture += 1
            self._win_reason_counts[category] += 1
        elif kind == "drowsy":
            self._win_drowsy += 1
        elif kind == "distracted":
            self._win_distracted += 1
        elif kind == "escalation":
            self._win_escalation += 1

    def record_posture(self, reason, *, now=None) -> None:
        """Ghi nhận 1 lần nhắc tư thế. `reason` chỉ dùng để phân loại rồi bỏ."""
        category = _classify_posture_reason(reason)
        self._posture_alerts += 1
        self._reason_counts[category] += 1
        self._touch(now)
        self._count_window(now, "posture", category)

    def record_attention(self, state, *, now=None) -> None:
        """Ghi nhận 1 cảnh báo chú ý: DROWSY -> buồn ngủ; DISTRACTED/NO_FACE -> mất tập trung."""
        category = _normalize_attention(state)
        if category is None:
            return
        if category == "drowsy":
            self._drowsy_alerts += 1
        else:
            self._distracted_alerts += 1
        self._touch(now)
        self._count_window(now, category)

    def record_water(self, *, now=None) -> None:
        self._water_breaks += 1
        self._touch(now)

    def record_break(self, *, now=None) -> None:
        self._eye_breaks += 1
        self._touch(now)
        t = _valid_now(now) if now is not None else self._clock_last
        if t is not None:
            self._last_break_at = t

    def record_study_turn(self, teacher_id=None, subject="", had_page=False, *, now=None) -> None:
        """Ghi nhận 1 lượt học/hỏi bài. KHÔNG nhận câu hỏi hay câu trả lời của bé."""
        self._study_turns += 1
        if had_page:
            self._pages_read += 1
        cleaned = _clean_subject(subject)
        if cleaned:
            key = cleaned.casefold()
            if all(existing_key != key for existing_key, _ in self._subjects):
                self._subjects.append((key, cleaned))
        self._touch(now)

    def record_escalation(self, *, now=None) -> None:
        """D6: chỉ tăng bộ đếm — CỐ Ý không có tham số lời bé để bảo vệ G2/G5."""
        self._escalation_count += 1
        self._touch(now)
        self._count_window(now, "escalation")

    # ---------- Cảnh báo sức khỏe cho ba mẹ ----------

    def _window_label(self) -> str:
        minutes = int(round(self.window_seconds / 60.0))
        return f"{max(1, minutes)} phút"

    def _cooldown_ok(self, key: str, now: float, cooldown: float) -> bool:
        last = self._last_warn_at.get(key)
        if last is None:
            return True
        return (now - last) >= cooldown - 1e-9

    def health_warning_needed(self, now, *, commit: bool = True) -> str | None:
        """
        Trả câu cảnh báo ngắn cho ba mẹ nếu trong cửa sổ cảnh báo (mặc định 30 phút):
          - D6 (`record_escalation`) — khẩn, cooldown ngắn (mặc định 5 phút);
          - buồn ngủ/mỏi mắt >= drowsy_threshold (mặc định 2 lần);
          - nhắc tư thế >= posture_threshold (mặc định 3 lần).
        Mỗi loại có cooldown riêng (mặc định 15 phút) để không spam ba mẹ.

        `commit=True` (mặc định): ghi nhận đã cảnh báo (đặt cooldown + reset bộ đếm
        cửa sổ của loại đó). `commit=False`: chỉ xem trước.
        """
        now = self._observe_time(now)
        self._roll_window(now)
        if not self._has_any_record():
            return None

        parts = []
        triggered = []

        if self._win_escalation > 0 and self._cooldown_ok(
                "escalation", now, self.escalation_cooldown_seconds):
            parts.append(
                "⚠️ Bé có dấu hiệu cần người lớn quan tâm hỗ trợ. "
                "Ba mẹ hãy trò chuyện nhẹ nhàng với con sớm nhé!"
            )
            triggered.append("escalation")

        if (self._win_drowsy >= self.drowsy_threshold
                and self._cooldown_ok("drowsy", now, self.cooldown_seconds)):
            parts.append(
                f"⚠️ Bé có dấu hiệu buồn ngủ/mỏi mắt {self._win_drowsy} lần trong "
                f"{self._window_label()} qua. Ba mẹ nhắc con nghỉ ngơi, uống nước "
                "và kiểm tra giấc ngủ của con nhé!"
            )
            triggered.append("drowsy")

        if (self._win_posture >= self.posture_threshold
                and self._cooldown_ok("posture", now, self.cooldown_seconds)):
            reason_text = _dominant_reason(self._win_reason_counts)
            parts.append(
                f"⚠️ Bé bị nhắc tư thế ngồi {self._win_posture} lần trong "
                f"{self._window_label()} qua (chủ yếu {reason_text}). "
                "Ba mẹ kiểm tra giúp con tư thế ngồi, ghế và ánh sáng bàn học nhé!"
            )
            triggered.append("posture")

        if not parts:
            return None

        warning_text = _cap_text(" ".join(parts), SUMMARY_MAX_CHARS)
        if commit:
            for kind in triggered:
                self._last_warn_at[kind] = now
                if kind == "escalation":
                    self._win_escalation = 0
                elif kind == "drowsy":
                    self._win_drowsy = 0
                elif kind == "posture":
                    self._win_posture = 0
                    self._win_reason_counts = {
                        "neck": 0, "shoulder": 0, "close": 0, "other": 0}
        return warning_text

    # ---------- Lịch gửi báo cáo ----------

    def should_emit_periodic(self, now, interval_seconds: float = DEFAULT_PERIODIC_SECONDS) -> bool:
        """
        True nếu phiên đang có hoạt động và đã đến kỳ báo cáo định kỳ
        (mặc định mỗi 30 phút). Khi trả True sẽ tự tính lại mốc kỳ kế tiếp.
        """
        now = self._observe_time(now)
        interval = _positive(interval_seconds, "interval_seconds")
        if not self.has_activity():
            return False
        if self._last_periodic_at is None:
            self._last_periodic_at = now
            return False
        if now - self._last_periodic_at >= interval - 1e-9:
            self._last_periodic_at = now
            return True
        return False

    def should_emit_session_end(self, now, idle_seconds=None) -> bool:
        """True nếu bé đã im/không có hoạt động ghi nhận đủ lâu (mặc định 10 phút)."""
        now = self._observe_time(now)
        idle = (self.idle_seconds if idle_seconds is None
                else _positive(idle_seconds, "idle_seconds"))
        if not self.has_activity() or self._last_activity_at is None:
            return False
        return (now - self._last_activity_at) >= idle - 1e-9

    # ---------- Tạo báo cáo ----------

    def _long_sitting_minutes(self, now: float) -> float:
        if self._session_started_at is None:
            return 0.0
        anchor = self._session_started_at
        if self._last_break_at is not None and self._last_break_at > anchor:
            anchor = self._last_break_at
        return max(0.0, (now - anchor) / 60.0)

    def _compute_flags(self, now: float) -> list[str]:
        flags = []
        if self._escalation_count >= 1:
            flags.append(FLAG_ESCALATION)
        if self._posture_alerts >= self.posture_threshold:
            flags.append(FLAG_POSTURE_REPEATED)
        if self._drowsy_alerts >= self.drowsy_threshold:
            flags.append(FLAG_DROWSY_REPEATED)
        if self._distracted_alerts >= self.distraction_threshold:
            flags.append(FLAG_DISTRACTION_REPEATED)
        if self.has_activity() and self._long_sitting_minutes(now) >= self.long_sit_minutes:
            flags.append(FLAG_LONG_SITTING)
        return flags

    def _compose_summary(self, now: float, duration_minutes: float, flags: list[str]) -> str:
        pieces = []

        if flags and FLAG_ESCALATION in flags:
            pieces.append(
                "⚠️ Bé có dấu hiệu cần người lớn quan tâm hỗ trợ; robot đã trấn an con "
                "và không lưu lời con nói. Ba mẹ hãy trò chuyện nhẹ nhàng với con sớm nhé!"
            )

        if not self.has_activity() and not self._has_any_record():
            return _cap_text("Chưa có hoạt động học tập hay cảnh báo nào trong phiên này ạ.")

        header = f"Báo cáo phiên học {_fmt_minutes(duration_minutes)}:"
        learning_bits = []
        if self._study_turns > 0:
            turn_text = f"Bé đã học {self._study_turns} lượt"
            if self._subjects:
                names = ", ".join(display for _, display in self._subjects)
                turn_text += f" ({names})"
            learning_bits.append(turn_text)
        if self._pages_read > 0:
            learning_bits.append(f"đọc {self._pages_read} trang vở")
        if learning_bits:
            pieces.append(header + " " + ", ".join(learning_bits) + ".")
        else:
            pieces.append(header + " bé chưa hỏi bài hay đọc trang vở nào.")

        health_bits = []
        if self._posture_alerts > 0:
            health_bits.append(
                f"bị nhắc tư thế {self._posture_alerts} lần "
                f"(chủ yếu {_dominant_reason(self._reason_counts)})"
            )
        if self._drowsy_alerts > 0:
            health_bits.append(f"có dấu hiệu buồn ngủ/mỏi mắt {self._drowsy_alerts} lần")
        if self._distracted_alerts > 0:
            health_bits.append(f"mất tập trung {self._distracted_alerts} lần")

        reminders = []
        if self._water_breaks > 0:
            reminders.append(f"uống nước {self._water_breaks} lần")
        if self._eye_breaks > 0:
            reminders.append(f"nghỉ mắt {self._eye_breaks} lần")

        escalation_note = FLAG_ESCALATION in flags
        detail = "; ".join(health_bits)
        if health_bits:
            if escalation_note:
                health_sentence = (
                    f"Về sức khỏe: bé có dấu hiệu cần người lớn quan tâm hỗ trợ; bé {detail}."
                )
            else:
                health_sentence = f"Về sức khỏe: bé {detail}."
            if reminders:
                health_sentence += " Cô cũng đã nhắc " + " và ".join(reminders) + "."
        else:
            if escalation_note:
                health_sentence = (
                    "Về sức khỏe: bé có dấu hiệu cần người lớn quan tâm hỗ trợ (cô đã báo ở trên); "
                    "chưa có cảnh báo tư thế hay buồn ngủ"
                )
            else:
                health_sentence = "Về sức khỏe: chưa có cảnh báo tư thế hay buồn ngủ"
            if reminders:
                health_sentence += "; cô đã nhắc " + " và ".join(reminders)
            health_sentence += "."
        pieces.append(health_sentence)

        advice = []
        if FLAG_ESCALATION not in flags:
            if FLAG_POSTURE_REPEATED in flags:
                advice.append("ba mẹ kiểm tra giúp con tư thế ngồi, ghế và ánh sáng bàn học")
            if FLAG_DROWSY_REPEATED in flags:
                advice.append("ba mẹ cho con nghỉ ngơi và để ý giấc ngủ của con")
            if FLAG_DISTRACTION_REPEATED in flags:
                advice.append("ba mẹ cùng con sắp xếp góc học ít xao nhãng hơn")
            if FLAG_LONG_SITTING in flags:
                advice.append("ba mẹ nhắc con đứng lên vận động và nghỉ mắt giữa giờ")
        if advice:
            pieces.append("Lưu ý: " + "; ".join(advice) + " nhé!")
        elif not flags:
            pieces.append("Bé đang học ngoan, ba mẹ cứ yên tâm nhé!")

        return _cap_text(" ".join(pieces), SUMMARY_MAX_CHARS)

    def build_report(self, now) -> dict:
        """
        Trả báo cáo sạch hiện tại cho ba mẹ (KHÔNG reset bộ đếm, KHÔNG đổi cooldown).
        Đúng 12 trường theo hợp đồng với BE/BackendEventPublisher.
        """
        now = self._observe_time(now)
        duration_minutes = 0.0
        if self._session_started_at is not None:
            duration_minutes = max(0.0, (now - self._session_started_at) / 60.0)
        duration_minutes = round(duration_minutes, 1)
        flags = self._compute_flags(now)
        return {
            "duration_minutes": duration_minutes,
            "posture_alerts": int(self._posture_alerts),
            "drowsy_alerts": int(self._drowsy_alerts),
            "distracted_alerts": int(self._distracted_alerts),
            "water_breaks": int(self._water_breaks),
            "eye_breaks": int(self._eye_breaks),
            "study_turns": int(self._study_turns),
            "pages_read": int(self._pages_read),
            "subjects_studied": [display for _, display in self._subjects],
            "health_flags": flags,
            "needs_parent_attention": bool(flags),
            "summary_text": self._compose_summary(now, duration_minutes, flags),
        }

    # ---------- Kết thúc phiên & thống kê tích luỹ ----------

    def end_session(self, now):
        """
        Chốt phiên: trả báo cáo cuối cùng (hoặc None nếu chưa có hoạt động), cộng dồn
        vào thống kê tích luỹ rồi reset bộ đếm cho phiên mới.
        """
        now = self._observe_time(now)
        if not self.has_activity():
            self._reset_session_state()
            return None
        report = self.build_report(now)
        lt = self._lifetime
        lt["sessions"] += 1
        lt["duration_minutes"] = round(
            lt["duration_minutes"] + report["duration_minutes"], 1)
        lt["posture_alerts"] += report["posture_alerts"]
        lt["drowsy_alerts"] += report["drowsy_alerts"]
        lt["distracted_alerts"] += report["distracted_alerts"]
        lt["water_breaks"] += report["water_breaks"]
        lt["eye_breaks"] += report["eye_breaks"]
        lt["study_turns"] += report["study_turns"]
        lt["pages_read"] += report["pages_read"]
        lt["escalation_count"] += self._escalation_count
        self._reset_session_state()
        return report

    def lifetime_snapshot(self) -> dict:
        """Tổng hợp tích luỹ qua các phiên đã chốt (chép ra dict mới)."""
        return dict(self._lifetime)


__all__ = [
    "ParentReportTracker",
    "REPORT_KEYS",
    "SUMMARY_MAX_CHARS",
    "DEFAULT_WINDOW_SECONDS",
    "DEFAULT_COOLDOWN_SECONDS",
    "DEFAULT_ESCALATION_COOLDOWN_SECONDS",
    "DEFAULT_POSTURE_THRESHOLD",
    "DEFAULT_DROWSY_THRESHOLD",
    "DEFAULT_DISTRACTION_THRESHOLD",
    "DEFAULT_LONG_SIT_MINUTES",
    "DEFAULT_IDLE_SECONDS",
    "DEFAULT_PERIODIC_SECONDS",
    "FLAG_ESCALATION",
    "FLAG_POSTURE_REPEATED",
    "FLAG_DROWSY_REPEATED",
    "FLAG_DISTRACTION_REPEATED",
    "FLAG_LONG_SITTING",
    "HEALTH_FLAG_ORDER",
    "POSTURE_LABELS",
]
