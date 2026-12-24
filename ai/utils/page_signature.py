"""
page_signature.py — Dấu vân tay trang vở để biết bé đã đổi trang (issue #21).

Mục đích: khi bé chụp một trang KHÁC, phiên học phải bắt đầu lại (không nhớ lẫn bài cũ).

Cách làm: trích đặc trưng ORB (góc cạnh của nét chữ) rồi so khớp hình học bằng
homography RANSAC khi cần quyết định "có phải cùng một trang không".
Cách này bền với rung tay, xoay nhẹ, lệch vị trí, đổi độ sáng, mờ nhẹ và nén JPEG —
những thứ mà phép so điểm ảnh thu nhỏ trước đây không chịu được.

Toàn bộ xử lý trong RAM: không ghi đĩa (Q10), không gửi đi đâu (Q11).
Ảnh rỗng/hỏng/sai số kênh (xám, BGR, BGRA) không làm nổ chương trình: trả chữ ký rỗng.
"""

import cv2
import numpy as np

SIGNATURE_MAX_SIDE = 560   # cạnh dài nhất khi trích đặc trưng (đủ nét, vẫn nhẹ cho Pi 5)
ORB_FEATURES = 600
MIN_FEATURES = 12          # dưới ngưỡng này coi như ảnh không có nét chữ
PAGE_MATCH_MIN_INLIERS = 60  # >= 60 điểm khớp hình học mới coi là cùng một trang
RANSAC_REPROJ_PX = 5.0
MATCH_RATIO = 0.75
MATCH_MAX_DISTANCE = 60


def _to_gray(image):
    """Chuyển ảnh về mức xám uint8; trả None nếu ảnh rỗng/hỏng/sai số kênh."""
    if image is None:
        return None
    try:
        arr = np.asarray(image)
    except Exception:
        return None
    if arr.size == 0 or arr.ndim not in (2, 3):
        return None
    try:
        if arr.ndim == 3:
            channels = arr.shape[2]
            if channels == 4:
                arr = cv2.cvtColor(arr, cv2.COLOR_BGRA2GRAY)
            elif channels == 3:
                arr = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
            elif channels == 1:
                arr = arr[:, :, 0]
            else:
                return None
    except cv2.error:
        return None
    if arr.ndim != 2 or min(arr.shape[:2]) < 2:
        return None
    if arr.dtype != np.uint8:
        # Ảnh float/NaN (một số pipeline xử lý ảnh trả về) cũng phải chịu được
        arr = np.nan_to_num(arr.astype(np.float32), nan=0.0, posinf=255.0, neginf=0.0)
        if arr.size and float(arr.max()) <= 1.0:
            arr = arr * 255.0  # ảnh float chuẩn hoá 0..1
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    return arr


def page_signature(image) -> dict:
    """
    Trả chữ ký trang: {"points": Nx2, "descriptors": Nx32 uint8 | None, "keypoints": int}.
    Không bao giờ ném lỗi, kể cả với ảnh None/rỗng/1×1/4 kênh/float.
    """
    empty = {"points": np.zeros((0, 2), np.float32), "descriptors": None, "keypoints": 0}
    gray = _to_gray(image)
    if gray is None:
        return empty

    h, w = gray.shape[:2]
    scale = SIGNATURE_MAX_SIDE / float(max(h, w))
    if scale < 1.0:
        gray = cv2.resize(
            gray,
            (max(2, int(round(w * scale))), max(2, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )

    orb = cv2.ORB_create(nfeatures=ORB_FEATURES, fastThreshold=10)
    try:
        keypoints, descriptors = orb.detectAndCompute(gray, None)
    except cv2.error:
        return empty
    if not keypoints or descriptors is None:
        return empty

    points = np.float32([kp.pt for kp in keypoints])
    if len(points) < MIN_FEATURES:
        return {"points": points, "descriptors": None, "keypoints": len(points)}
    return {"points": points, "descriptors": descriptors, "keypoints": len(points)}


def _match_inliers(previous: dict, current: dict) -> int:
    """Số điểm khớp hình học (RANSAC inlier) giữa hai chữ ký; 0 nếu không đủ dữ kiện."""
    points_a, desc_a = previous.get("points"), previous.get("descriptors")
    points_b, desc_b = current.get("points"), current.get("descriptors")
    if desc_a is None or desc_b is None:
        return 0
    try:
        matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
        pairs = matcher.knnMatch(desc_a, desc_b, k=2)
    except cv2.error:
        return 0
    good = [m for m, n in pairs
            if m.distance < MATCH_RATIO * n.distance and m.distance < MATCH_MAX_DISTANCE]
    if len(good) < 8:
        return 0
    source = points_a[[m.queryIdx for m in good]].reshape(-1, 1, 2)
    target = points_b[[m.trainIdx for m in good]].reshape(-1, 1, 2)
    try:
        matrix, mask = cv2.findHomography(source, target, cv2.RANSAC, RANSAC_REPROJ_PX)
    except cv2.error:
        return 0
    if matrix is None or mask is None:
        return 0
    return int(mask.sum())


def pages_differ(previous, current, threshold: int = PAGE_MATCH_MIN_INLIERS) -> bool:
    """
    True nếu trang hiện tại khác trang trước đủ chắc chắn để mở phiên học mới.

    - Chưa có trang trước (None) → False (lượt chụp đầu tiên).
    - Một trong hai ảnh gần như không có nét chữ (trang trắng/ảnh hỏng) trong khi ảnh kia
      có nội dung → True (đã lật sang trang khác hoặc trang bị che).
    - Cả hai đều không có nét chữ → False (không đủ căn cứ, giữ nguyên phiên).
    """
    if previous is None or current is None:
        return False
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return False

    prev_has_content = previous.get("keypoints", 0) >= MIN_FEATURES
    curr_has_content = current.get("keypoints", 0) >= MIN_FEATURES
    if not prev_has_content or not curr_has_content:
        return prev_has_content != curr_has_content

    return _match_inliers(previous, current) < threshold
