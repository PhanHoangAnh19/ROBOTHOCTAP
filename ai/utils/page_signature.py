"""
page_signature.py — Dấu vân tay rất nhẹ của trang vở để biết bé đã đổi trang (issue #21).

Mục đích: khi bé chụp một trang KHÁC, phiên học phải bắt đầu lại (không nhớ lẫn bài cũ).
Cách làm: thu nhỏ ảnh xuống 16×16 mức xám rồi so trung bình độ lệch — toàn bộ trong RAM,
không ghi đĩa (Q10), không gửi đi đâu (Q11).
"""

import cv2
import numpy as np

SIGNATURE_SIZE = 16
PAGE_CHANGE_THRESHOLD = 0.18  # độ lệch trung bình (0..1) đủ lớn để coi là trang khác


def page_signature(image) -> np.ndarray:
    """Thu nhỏ ảnh (BGR hoặc xám) thành vector 16×16 chuẩn hoá 0..1."""
    if image is None:
        return np.zeros((SIGNATURE_SIZE, SIGNATURE_SIZE), np.float32)
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (SIGNATURE_SIZE, SIGNATURE_SIZE), interpolation=cv2.INTER_AREA)
    return small.astype(np.float32) / 255.0


def pages_differ(previous, current, threshold: float = PAGE_CHANGE_THRESHOLD) -> bool:
    """True nếu trang hiện tại khác trang trước đủ nhiều để coi là 'đổi trang vở'."""
    if previous is None or current is None:
        return False
    return float(np.mean(np.abs(np.asarray(previous, np.float32) - np.asarray(current, np.float32)))) >= threshold
