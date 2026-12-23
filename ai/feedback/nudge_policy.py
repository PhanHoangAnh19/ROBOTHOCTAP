"""
nudge_policy.py — Chính sách "lúc này có nên NÓI không?" cho mọi lời nhắc.

Tách khỏi main_monitor (file nặng, import MediaPipe/camera) để test tự động
không cần phần cứng. Module thuần: không đọc giờ hệ thống, không I/O, không
phụ thuộc thư viện ngoài — nơi gọi truyền mốc thời gian vào (giây, nên dùng
time.monotonic()).

Vì sao cần: log thật cho thấy 4 loại nhắc (tư thế, mất tập trung, buồn ngủ,
không thấy mặt) có thể cùng phát trong vài giây → trẻ nghe như "càm ràm".
Chính sách giữ 4 nguyên tắc "lâu lâu mới nhắc":
  1. Snooze của bé là quyền ưu tiên (trừ cờ khẩn cấp D6 / câu hỏi bài).
  2. Giữa 2 lần NÓI phải có khoảng lặng dài (mặc định 180s = 3 phút);
     HUD vẫn báo bằng hình.
  3. Cùng một loại nhắc lặp >= 2 lần trong 30 phút → chỉ nhắc bằng ánh sáng
     (visual_only), không nói nữa.
  4. Tổng cộng tối đa 3 lần NÓI (mọi loại nhắc) trong 15 phút → vượt thì chỉ
     nhắc bằng ánh sáng (visual_only), để trẻ không bị làm phiền.
Khen khi bé tự chỉnh tư thế có hạn mức riêng và KHÔNG kéo dài cooldown nhắc
tư thế (không cộng vào lịch sử nhắc, không đụng tracker của main_monitor).

API chính (Codex nối vào main_monitor):
    policy = NudgePolicy()
    action = policy.decide_nudge("posture", now)      # "voice" | "visual_only" | "snoozed"
    text   = policy.on_posture_update(is_good, now)   # câu khen hoặc None
    info   = policy.check_false_alarm_recovery("no_face", now, moved=False)
    policy.toggle_snooze(now)                         # bật/tắt tạm nghỉ 5 phút
    policy.snooze_remaining(now)                      # giây còn lại (0 = không nghỉ)
"""

from dataclasses import dataclass

SPEAK = "speak"
VISUAL = "visual"
SILENT = "silent"
ACTIONS = (SPEAK, VISUAL, SILENT)

# Giá trị trả về cho nơi gọi (theo thoả thuận nhóm).
ACTION_VOICE = "voice"
ACTION_VISUAL = "visual_only"
ACTION_SNOOZED = "snoozed"

REASON_LABELS = {
    "critical": "cờ khẩn cấp",
    "snoozed": "bé đang tạm nghỉ nhắc",
    "praise": "khen bé tự chỉnh",
    "praise_cooldown": "vừa khen xong",
    "repeat_limit": "cùng loại nhắc quá nhiều",
    "global_limit": "đã nói đủ 3 lần / 15 phút",
    "quiet_gap": "chưa hết khoảng lặng",
    "speak": "được nói",
}

PRAISE_TEXTS = (
    "Con tự ngồi thẳng lại rồi, giỏi quá trời luôn, cô khen con nha!",
    "Ui, lưng thẳng tắp luôn, cô nể con đó nha!",
    "Con tự chỉnh tư thế mà không cần cô nhắc, đỉnh thật!",
)

APOLOGY_TEXTS = (
    "Cô nhìn lộn rồi, xin lỗi con nha!",
    "Ối, cô báo nhầm mất rồi, con ngồi vẫn ngoan mà!",
    "Cô vội quá nên nhìn chưa kỹ, cô xin lỗi con nha!",
)

# Ngưỡng "phản hồi quá nhanh" theo từng loại cảnh báo (giây).
FAST_RECOVERY_SECONDS = {
    "no_face": 2.0,
    "posture": 1.5,
    "focus": 1.5,
    "drowsy": 2.0,
}


@dataclass(frozen=True)
class NudgeDecision:
    """Kết quả chi tiết một lần hỏi chính sách. action ∈ {speak, visual, silent}."""

    action: str
    reason: str
    snooze_remaining: float = 0.0
    text: str = ""

    def speaks(self) -> bool:
        return self.action == SPEAK

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "reason": self.reason,
            "snooze_remaining": round(self.snooze_remaining, 1),
            "text": self.text,
        }


class NudgePolicy:
    """
    Bộ đếm trạng thái cho lời nhắc/khen. Một instance dùng cho cả phiên học.

    Tham số:
      quiet_gap_seconds:   khoảng lặng tối thiểu giữa 2 lần NÓI bất kỳ (180s).
      snooze_seconds:      thời lượng mặc định mỗi lần bé bấm tạm nghỉ (300s).
      repeat_window_seconds / repeat_limit:
                           cùng một alert_type nói >= limit lần trong window
                           thì chuyển sang visual_only (2 lần / 30 phút).
      praise_gap_seconds:  giãn cách tối thiểu giữa 2 lời khen (120s).
      praise_window_seconds: chỉ khen nếu bé tự chỉnh trong vòng này sau cảnh báo.
      global_voice_window_seconds / global_voice_limit:
                           tổng số lần NÓI mọi loại nhắc trong cửa sổ, vượt
                           hạn mức thì visual_only (3 lần / 15 phút).
    """

    def __init__(
        self,
        quiet_gap_seconds: float = 180.0,
        snooze_seconds: float = 300.0,
        repeat_window_seconds: float = 1800.0,
        repeat_limit: int = 2,
        praise_gap_seconds: float = 120.0,
        praise_window_seconds: float = 120.0,
        global_voice_window_seconds: float = 900.0,
        global_voice_limit: int = 3,
    ):
        for name, value in (
            ("quiet_gap_seconds", quiet_gap_seconds),
            ("snooze_seconds", snooze_seconds),
            ("repeat_window_seconds", repeat_window_seconds),
            ("praise_gap_seconds", praise_gap_seconds),
            ("praise_window_seconds", praise_window_seconds),
            ("global_voice_window_seconds", global_voice_window_seconds),
        ):
            if not isinstance(value, (int, float)) or value < 0:
                raise ValueError(f"{name} phải là số >= 0, nhận {value!r}")
        for name, value in (("repeat_limit", repeat_limit), ("global_voice_limit", global_voice_limit)):
            if not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} phải là số nguyên >= 1, nhận {value!r}")

        self.quiet_gap = float(quiet_gap_seconds)
        self.snooze_seconds = float(snooze_seconds)
        self.repeat_window = float(repeat_window_seconds)
        self.repeat_limit = repeat_limit
        self.praise_gap = float(praise_gap_seconds)
        self.praise_window = float(praise_window_seconds)
        self.global_voice_window = float(global_voice_window_seconds)
        self.global_voice_limit = global_voice_limit
        self._retention_window = max(self.repeat_window, self.global_voice_window)

        self._snooze_until = 0.0
        self._last_voice_at = None
        self._last_praise_at = None
        self._spoken = []          # [(alert_type, t)] chỉ các lần đã NÓI
        self._last_alert_at = {}   # alert_type -> mốc cảnh báo gần nhất (đã hiện)
        self._posture_was_bad = False
        self._praised_since_alert = False
        self._praise_turn = 0
        self._apology_turn = 0
        self._false_alarm_count = 0
        self._recovery_stats = {"suspect": 0, "fast_recovery": 0, "unlabeled": 0, "too_late": 0}

    # ---------- Snooze ----------

    def toggle_snooze(self, now: float, duration: float = None) -> float:
        """
        Bé bấm nút tạm nghỉ: đang nghỉ thì tắt, chưa nghỉ thì bật.
        Trả về số giây còn lại sau thao tác (0 = đã tắt).
        """
        if self.snooze_remaining(now) > 0:
            self.clear_snooze()
            return 0.0
        seconds = self.snooze_seconds if duration is None else float(duration)
        if seconds <= 0:
            self.clear_snooze()
            return 0.0
        self._snooze_until = float(now) + seconds
        return self.snooze_remaining(now)

    def snooze_remaining(self, now: float) -> float:
        """Số giây còn lại của tạm nghỉ (0 nếu không tạm nghỉ)."""
        return max(0.0, self._snooze_until - float(now))

    def clear_snooze(self) -> None:
        self._snooze_until = 0.0

    # ---------- Nhắc nhở ----------

    def decide_nudge(self, alert_type: str, now: float, critical: bool = False,
                     commit: bool = True) -> str:
        """
        Trả về "voice" (nói) | "visual_only" (chỉ viền sáng) | "snoozed" (bé đang nghỉ).

        critical=True dành cho cờ khẩn cấp D6 — luôn "voice", bỏ qua snooze và
        khoảng lặng. Câu hỏi bài của bé KHÔNG đi qua đây nên không bị chặn.

        Gọi đúng 1 lần mỗi khi có cảnh báo thật sự (không gọi mỗi frame):
        chính sách tự ghi nhận "đã hiện cảnh báo" để phục vụ đếm lặp và kiểm
        tra báo nhầm. commit=False = xem trước, không ghi nhận (dùng khi cần
        biết có nói được không TRƯỚC khi đẩy vào hàng đợi TTS).
        """
        decision = self.decide(alert_type, now, critical=critical, commit=commit)
        if decision.action == SILENT:
            return ACTION_SNOOZED
        if decision.action == VISUAL:
            return ACTION_VISUAL
        return ACTION_VOICE

    def decide(
        self,
        alert_type: str,
        now: float,
        critical: bool = False,
        is_self_correction: bool = False,
        commit: bool = True,
    ) -> NudgeDecision:
        """
        Bản chi tiết của decide_nudge (có reason/text để in HUD hoặc test).

        commit=False: chỉ xem trước quyết định, KHÔNG ghi nhận gì. Nơi gọi cần
        nói trước rồi mới phát được (hàng đợi TTS đầy/loa chưa sẵn sàng) thì:
          d = policy.decide(kind, now, commit=False)
          if d.speaks() and phat_thanh_cong(...):
              policy.decide(kind, now, commit=True)
        """
        now = float(now)
        if commit:
            self._guard_clock(now)
        remaining = self.snooze_remaining(now)

        if critical:
            if commit:
                self._last_voice_at = now
                self._record_alert(alert_type, now)
            return NudgeDecision(SPEAK, "critical", remaining)

        if remaining > 0:
            return NudgeDecision(SILENT, "snoozed", remaining)

        if is_self_correction:
            if self._last_praise_at is not None and now - self._last_praise_at < self.praise_gap:
                return NudgeDecision(VISUAL, "praise_cooldown", 0.0)
            if commit:
                self._last_praise_at = now
            # Khen là phần nối tiếp của lời nhắc vừa rồi nên KHÔNG xét khoảng lặng,
            # và cố ý KHÔNG ghi vào _spoken/_last_voice_at: không kéo dài cooldown
            # nhắc tư thế, không biến lời khen thành "lần nhắc".
            return NudgeDecision(SPEAK, "praise", 0.0,
                                 self._next_text(PRAISE_TEXTS, "praise", advance=commit))

        if self._count_recent(alert_type, now) >= self.repeat_limit:
            if commit:
                self._record_alert(alert_type, now)
            return NudgeDecision(VISUAL, "repeat_limit", 0.0)

        if self._voice_gap_remaining(now) > 0:
            if commit:
                self._record_alert(alert_type, now)
            return NudgeDecision(VISUAL, "quiet_gap", 0.0)

        if self._count_global_recent(now) >= self.global_voice_limit:
            if commit:
                self._record_alert(alert_type, now)
            return NudgeDecision(VISUAL, "global_limit", 0.0)

        if commit:
            self._last_voice_at = now
            self._spoken.append((alert_type, now))
            self._trim(now)
            self._record_alert(alert_type, now)
        return NudgeDecision(SPEAK, "speak", 0.0)

    # ---------- Khen khi bé tự chỉnh ----------

    def on_posture_update(self, is_good: bool, now: float) -> str:
        """
        Gọi mỗi khi trạng thái tư thế đổi (hoặc mỗi frame — hàm tự lọc).
        Trả về câu khen nếu được phép nói, ngược lại None.

        Điều kiện khen: bé vừa từ xấu → tốt, có cảnh báo tư thế trước đó
        (trong vòng 2 phút), chưa khen cho cảnh báo này, và không vi phạm hạn
        mức 1 lần/2 phút. KHÔNG đặt ngưỡng trễ tối thiểu: bé nghe nhắc xong
        ngồi thẳng lại ngay (thường <1.5s) mới là đáng khen nhất, không được
        bỏ lỡ chỉ vì bé ngoan quá nhanh.
        """
        now = float(now)
        self._guard_clock(now)

        if not is_good:
            self._posture_was_bad = True
            return None

        if not self._posture_was_bad:
            return None

        self._posture_was_bad = False

        alert_at = self._last_alert_at.get("posture")
        if alert_at is None or self._praised_since_alert:
            return None
        if now - alert_at > self.praise_window:
            return None

        decision = self.decide("posture", now, is_self_correction=True)
        if not decision.speaks():
            return None
        self._praised_since_alert = True
        return decision.text

    # ---------- Báo nhầm ----------

    def check_false_alarm_recovery(self, alert_type: str, now: float, moved: bool = None) -> dict:
        """
        Kiểm tra một cảnh báo vừa phát có phải báo nhầm không.

        moved:
          True  = có bằng chứng bé ĐÃ đổi tư thế (landmark dịch chuyển) →
                  đây là phục hồi nhanh thật, KHÔNG phải báo nhầm.
          False = bé không hề di chuyển mà phán quyết lật → nghi báo nhầm.
          None  = chưa có bằng chứng; chỉ coi là nghi báo nhầm khi lật quá
                  nhanh (< 0.5s) — mức "suspect", cần nhãn đối chiếu mới ra Q4.

        Trả về {"false_alarm": bool, "count": int, "reply": str|None, "reason": str}.
        Lưu ý Q4: count là số NGHI báo nhầm, phải lấy mẫu dán nhãn thủ công
        (xem recovery_summary) rồi mới báo cáo tỷ lệ.
        """
        now = float(now)
        self._guard_clock(now)
        last = self._last_alert_at.get(alert_type)
        if last is None:
            return {"false_alarm": False, "count": self._false_alarm_count,
                    "reply": None, "reason": "no_alert"}

        elapsed = now - last
        limit = FAST_RECOVERY_SECONDS.get(alert_type, 1.5)
        if elapsed > limit:
            self._recovery_stats["too_late"] += 1
            return {"false_alarm": False, "count": self._false_alarm_count,
                    "reply": None, "reason": "too_late"}

        if moved is True:
            self._recovery_stats["fast_recovery"] += 1
            self._last_alert_at.pop(alert_type, None)
            return {"false_alarm": False, "count": self._false_alarm_count,
                    "reply": None, "reason": "fast_recovery"}

        if moved is False or elapsed < 0.5:
            self._false_alarm_count += 1
            self._recovery_stats["suspect"] += 1
            self._last_alert_at.pop(alert_type, None)
            reason = "flip_without_motion" if moved is False else "instant_flip"
            return {"false_alarm": True, "count": self._false_alarm_count,
                    "reply": self._next_text(APOLOGY_TEXTS, "apology"), "reason": reason}

        self._recovery_stats["unlabeled"] += 1
        return {"false_alarm": False, "count": self._false_alarm_count,
                "reply": None, "reason": "unlabeled"}

    @property
    def false_alarm_count(self) -> int:
        return self._false_alarm_count

    def recovery_summary(self) -> dict:
        """Số liệu thô cho Q4 (chưa phải tỷ lệ cuối — cần nhãn đối chiếu)."""
        return {**self._recovery_stats, "false_alarm_count": self._false_alarm_count}

    # ---------- HUD / test ----------

    def snapshot(self, now: float) -> dict:
        now = float(now)
        repeat_cutoff = now - self.repeat_window
        global_cutoff = now - self.global_voice_window
        recent = [(kind, t) for kind, t in self._spoken
                  if now - self._retention_window <= t <= now]
        return {
            "snooze_remaining": round(self.snooze_remaining(now), 1),
            "voice_gap_remaining": round(self._voice_gap_remaining(now), 1),
            "spoken_in_window": sum(1 for _, t in recent if t >= repeat_cutoff),
            "spoken_global_window": sum(1 for _, t in recent if t >= global_cutoff),
            "global_voice_remaining": max(
                0, self.global_voice_limit - sum(1 for _, t in recent if t >= global_cutoff)),
            "alert_types": sorted({kind for kind, t in recent if t >= repeat_cutoff}),
            "false_alarm_count": self._false_alarm_count,
        }

    def reset(self) -> None:
        self._snooze_until = 0.0
        self._last_voice_at = None
        self._last_praise_at = None
        self._spoken = []
        self._last_alert_at = {}
        self._posture_was_bad = False
        self._praised_since_alert = False
        self._false_alarm_count = 0
        self._recovery_stats = {"suspect": 0, "fast_recovery": 0, "unlabeled": 0, "too_late": 0}

    @staticmethod
    def label(decision: NudgeDecision) -> str:
        """Nhãn ngắn tiếng Việt để in lên HUD/log."""
        return REASON_LABELS.get(decision.reason, decision.reason)

    # ---------- Nội bộ ----------

    def _record_alert(self, alert_type: str, now: float) -> None:
        self._last_alert_at[alert_type] = now
        if alert_type == "posture":
            self._praised_since_alert = False

    def _next_text(self, texts: tuple, kind: str, advance: bool = True) -> str:
        turn = self._praise_turn if kind == "praise" else self._apology_turn
        if advance:
            if kind == "praise":
                self._praise_turn = turn + 1
            else:
                self._apology_turn = turn + 1
        return texts[turn % len(texts)]

    def _guard_clock(self, now: float) -> None:
        """Đồng hồ nhảy lùi (sleep/reset máy) → xoá mốc cũ thay vì im lặng mãi."""
        # Chỉ xét các mốc "đã xảy ra"; _snooze_until nằm ở tương lai là bình thường.
        marks = [self._last_voice_at, self._last_praise_at]
        marks += [t for _, t in self._spoken]
        marks += list(self._last_alert_at.values())
        if any(mark is not None and mark > now + 1e-6 for mark in marks):
            self._last_voice_at = None
            self._last_praise_at = None
            self._snooze_until = 0.0
            self._spoken = []
            self._last_alert_at = {}

    def _voice_gap_remaining(self, now: float) -> float:
        if self._last_voice_at is None:
            return 0.0
        return max(0.0, self.quiet_gap - (now - self._last_voice_at))

    def _count_recent(self, alert_type: str, now: float) -> int:
        # Không trim ở đây: decide(..., commit=False) phải hoàn toàn không đổi state.
        cutoff = now - self.repeat_window
        return sum(1 for spoken_type, t in self._spoken
                   if spoken_type == alert_type and t >= cutoff)

    def _count_global_recent(self, now: float) -> int:
        cutoff = now - self.global_voice_window
        return sum(1 for _, t in self._spoken if t >= cutoff)

    def _trim(self, now: float) -> None:
        cutoff = now - self._retention_window
        self._spoken = [(kind, t) for kind, t in self._spoken if t >= cutoff]
