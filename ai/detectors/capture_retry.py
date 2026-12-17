"""Giữ thời điểm và số lượt chụp, không giữ ảnh giữa các lượt."""


class CaptureRetry:
    def __init__(self, retries=3, interval=0.4, frame_timeout=3.0):
        self.retries_left = retries
        self.interval = interval
        self.frame_timeout = frame_timeout
        self.next_frame_at = 0.0
        self.deadline = None
        self.finished = False

    def step(self, now, page, evaluate):
        """Trả (kết quả lượt này, đã kết thúc) khi có ảnh mới hoặc hết thời gian."""
        if self.finished:
            return None, True
        if self.deadline is None:
            self.deadline = now + self.frame_timeout
        if now >= self.deadline:
            self.finished = True
            return None, True
        if page is None or now < self.next_frame_at:
            return None, False
        result = evaluate(page)
        if result["is_safe"] or self.retries_left == 0:
            self.finished = True
        else:
            self.retries_left -= 1
            self.next_frame_at = now + self.interval
            self.deadline = self.next_frame_at + self.frame_timeout
        return result, self.finished
