"""Bé nói xong thì robot im lặng (mặt chuyển "đang suy nghĩ"); chỉ khi chờ câu trả lời
quá lâu mới nói một câu ngắn để bé biết robot vẫn đang làm việc.

Trước đây robot nói "Cô nghe rồi nha con, cô xem liền nhé" sau mọi câu: nghe máy móc,
dễ lệch giọng với câu trả lời, và mic dễ bắt lại tiếng của chính robot.
"""

from __future__ import annotations

import threading

THINKING_CUE_TEXT = "Để cô nghĩ chút nha con."
DEFAULT_DELAY_SECONDS = 4.0


class ThinkingCue:
    """Hẹn giờ một câu "để cô nghĩ chút"; an toàn khi gọi từ luồng mic và luồng chính."""

    def __init__(self, delay_seconds: float = DEFAULT_DELAY_SECONDS, text: str = THINKING_CUE_TEXT):
        self.delay_seconds = float(delay_seconds)
        self.text = text
        self._since: float | None = None
        self._lock = threading.Lock()

    @property
    def pending(self) -> bool:
        with self._lock:
            return self._since is not None

    def start(self, now: float) -> None:
        """Gọi SAU khi câu của bé đã vào hàng đợi trả lời."""
        with self._lock:
            self._since = now

    def cancel(self) -> None:
        with self._lock:
            self._since = None

    def poll(self, now: float, *, waiting: bool, can_speak: bool) -> str | None:
        """Gọi mỗi khung hình. Trả câu cần nói đúng một lần, hoặc None.

        waiting: câu hỏi còn trong hàng đợi hoặc LLM đang xử lý.
        can_speak: loa đang rảnh (không chen ngang lời nhắc khác).
        """
        with self._lock:
            if self._since is None:
                return None
            if not waiting:  # đã có câu trả lời: không cần nói gì nữa
                self._since = None
                return None
            if now - self._since < self.delay_seconds or not can_speak:
                return None
            self._since = None
            return self.text
