"""Ổn định tín hiệu nhắm mắt qua các frame rung / mất landmark.

Vì sao cần: webcam thật (nhất là khi tay che mặt) làm landmark chập chờn.
Nếu đưa thẳng is_drowsy vào PostureDebounceTracker, mỗi frame mất mặt sẽ
update(False) và reset bộ đếm, nên bé nhắm mắt / che mắt bao lâu cũng
không bao giờ đủ ngưỡng 3 giây (HUD hiện "NHAM MAT (0.0s)").

Lớp này giải quyết 3 việc:
1. Làm trơn EAR bằng EMA để bớt nhiễu.
2. Hysteresis (Schmitt trigger): vào trạng thái nhắm ở ngưỡng thấp,
   chỉ thoát khi EAR vượt ngưỡng cao hơn -> không nhấp nháy quanh 0.20.
3. Giữ quyết định cũ trong `grace` giây khi mất landmark; mất mặt lâu
   hơn `no_face_warn_after` giây thì báo "không thấy mặt" (có cooldown).
"""


def blink_closed(face_blendshapes, threshold: float = 0.5):
    """Đọc blendshape MediaPipe để biết mắt có nhắm thật hay không.

    Vì sao cần: khi bé nhìn xuống bàn/điện thoại, landmark mí mắt bị ép lại
    làm EAR tụt xuống ~0.10 dù mắt vẫn mở -> báo oan "buồn ngủ". Blendshape
    ``eyeBlinkLeft/Right`` chỉ cao khi mí mắt thực sự khép, còn ``eyeLookDown``
    mới là tín hiệu nhìn xuống.

    Trả:
        True  - cả hai mắt nhắm thật (eyeBlink >= threshold)
        False - ít nhất một mắt mở (nhìn xuống / liếc / tay che một bên)
        None  - không có dữ liệu blendshape -> caller quay về dùng EAR
    """
    if not face_blendshapes:
        return None
    try:
        categories = face_blendshapes[0]
    except (IndexError, TypeError):
        return None

    scores = {}
    for category in categories or []:
        name = getattr(category, "category_name", None)
        if name is not None:
            scores[name] = float(getattr(category, "score", 0.0))

    left = scores.get("eyeBlinkLeft")
    right = scores.get("eyeBlinkRight")
    if left is None or right is None:
        return None
    # Lấy mắt mở hơn (min) để một bên bị khuất/che không kéo cả khuôn mặt vào "nhắm".
    return min(left, right) >= threshold


class EyeStateFilter:
    def __init__(self, enter=0.18, exit=0.23, alpha=0.45, grace=0.8):
        self.enter = enter
        self.exit = exit
        self.alpha = alpha
        self.grace = grace
        self.smooth = None
        self.drowsy = False
        self.last_face_at = None
        self.no_face_since = None
        self.warned_no_face = False
        self.next_no_face_warn_at = 0.0

    def update(self, now: float, has_face: bool, ear: float, blink=None):
        """Trả (quyết định nhắm mắt, EAR đã làm trơn).

        ``blink`` là kết quả ``blink_closed(...)`` từ blendshape MediaPipe:
        - True  -> mắt nhắm thật, ưu tiên hơn EAR;
        - False -> mắt đang mở thật (nhìn xuống làm EAR thấp), chặn báo oan;
        - None  -> không có blendshape, dùng EAR + hysteresis như cũ.

        Quyết định: True = nhắm, False = mở, None = không biết (mất mặt quá lâu).
        """
        if has_face:
            if self.last_face_at is not None and now - self.last_face_at > self.grace:
                self.smooth = None
                self.drowsy = False
            self.last_face_at = now
            self.no_face_since = None
            self.warned_no_face = False
            self.smooth = (ear if self.smooth is None
                           else self.alpha * ear + (1.0 - self.alpha) * self.smooth)
            if blink is not None:
                self.drowsy = bool(blink)
                return self.drowsy, self.smooth
            if self.drowsy:
                self.drowsy = self.smooth < self.exit
            else:
                self.drowsy = self.smooth < self.enter
            return self.drowsy, self.smooth

        if self.no_face_since is None:
            self.no_face_since = now
        if self.last_face_at is not None and now - self.last_face_at <= self.grace:
            return self.drowsy, self.smooth
        return None, self.smooth

    def no_face_duration(self, now: float) -> float:
        if self.no_face_since is None:
            return 0.0
        return max(0.0, now - self.no_face_since)

    def should_warn_no_face(self, now: float, threshold=10.0, cooldown=120.0) -> bool:
        """Báo 'không thấy mặt' khi mất mặt liên tục, có cooldown chống spam."""
        if self.no_face_duration(now) < threshold:
            return False
        if self.warned_no_face or now < self.next_no_face_warn_at:
            return False
        self.warned_no_face = True
        self.next_no_face_warn_at = now + cooldown
        return True
