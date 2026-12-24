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


def capture_guidance_phrase(status_code: str | None, salutation: str = "cô") -> str:
    """Sinh câu hướng dẫn giọng nói cụ thể, dịu dàng khi ảnh trang vở chưa đạt chuẩn."""
    who = "thầy" if str(salutation or "").strip().lower() == "thầy" else "cô"
    code = str(status_code or "").strip().upper()
    phrases = {
        "TOO_DARK": f"Phòng hơi tối, con bật thêm đèn học để {who} thấy rõ chữ nha.",
        "TOO_BRIGHT": f"Trang vở hơi bị chói đèn, con nghiêng nhẹ vở một xíu giúp {who} nha.",
        "TOO_BLURRY": f"Chữ hơi mờ, con giữ vở đứng yên một giây rồi đưa gần hơn chút để {who} đọc rõ nha.",
        "FACE_DETECTED": f"{who.capitalize()} thấy mặt con trong khung rồi, con chỉ đưa trang vở vào giữa camera thôi nha.",
        "SKIN_RATIO_EXCEEDED": f"Tay con đang che chữ mất rồi, con giữ nhẹ ở hai mép ngoài trang vở giúp {who} nha.",
        "PAGE_NOT_FOUND": f"{who.capitalize()} chưa thấy rõ trang vở, con đặt trang vở ngay giữa khung hình giúp {who} nha.",
    }
    return phrases.get(
        code,
        f"{who.capitalize()} chưa đọc rõ trang vở, con giữ vở yên và đủ sáng rồi thử lại nha.",
    )
