"""Kiểm thử độ bền phát hiện trang vở & độ ổn định trong các điều kiện webcam thực tế."""

import cv2
import numpy as np
import pytest

from ai.detectors.page_deskew import detect_page_contour, order_points
from ai.detectors.page_stability import PageStabilityDetector
from ai.test_capture_acceptance import PageDetectionTests


def _sim_webcam_page(bg_bgr, ink_bgr, blur_k=3, fill=0.65, size=(480, 640)):
    h, w = size
    img = np.full((h, w, 3), (55, 65, 80), dtype=np.uint8)
    mx, my = int(w * (1 - fill) / 2), int(h * (1 - fill) / 2)
    cv2.rectangle(img, (mx, my), (w - mx, h - my), bg_bgr, -1)
    for row in range(6):
        y = my + 35 + row * max(26, (h - 2 * my - 50) // 6)
        cv2.putText(
            img,
            f"Bai {row + 1}: 35 + 19 = ? (tinh nham)",
            (mx + 20, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55 if w <= 640 else 0.9,
            ink_bgr,
            1 if w <= 640 else 2,
            cv2.LINE_AA,
        )
    if blur_k > 1:
        img = cv2.GaussianBlur(img, (blur_k, blur_k), 0)
    return img


@pytest.mark.parametrize(
    ("name", "bg_bgr", "ink_bgr", "blur_k", "fill"),
    [
        ("white_black_pen", (242, 242, 242), (35, 35, 35), 1, 0.65),
        ("bright_white_lamp_v252", (252, 252, 252), (40, 40, 40), 1, 0.65),
        ("warm_indoor_cream_paper", (180, 220, 242), (70, 80, 95), 3, 0.65),
        ("soft_webcam_blue_pen", (220, 232, 240), (175, 115, 75), 3, 0.65),
        ("soft_webcam_pale_pencil", (225, 230, 235), (145, 145, 145), 3, 0.65),
        ("smaller_held_notebook", (230, 236, 240), (60, 60, 60), 3, 0.45),
    ],
)
def test_detects_notebook_across_real_lighting_and_pens(name, bg_bgr, ink_bgr, blur_k, fill):
    img = _sim_webcam_page(bg_bgr, ink_bgr, blur_k=blur_k, fill=fill)
    corners, warped = detect_page_contour(img)
    assert corners is not None, f"Không bắt được trang cho ca {name}"
    assert warped is not None and warped.shape[0] >= 100 and warped.shape[1] >= 100


def test_hd_frame_preserves_high_resolution_warped_crop():
    """Phát hiện trên ảnh thu nhỏ 640px nhưng cắt phẳng phải dùng ảnh gốc HD 1280×720."""
    hd = _sim_webcam_page((185, 222, 240), (80, 85, 100), blur_k=3, fill=0.65, size=(720, 1280))
    corners, warped = detect_page_contour(hd)
    assert corners is not None and warped is not None
    assert max(warped.shape[:2]) >= 700, f"Crop bị thu nhỏ quá mức: {warped.shape}"


def test_rotated_45_deg_order_points_has_four_distinct_corners():
    diamond = np.array([[100, 0], [200, 100], [100, 200], [0, 100]], dtype=np.float32)
    ordered = order_points(diamond)
    unique = {tuple(np.round(pt, 1)) for pt in ordered}
    assert len(unique) == 4


def test_still_rejects_wall_with_person_and_plain_backgrounds():
    assert detect_page_contour(PageDetectionTests._wall_with_person())[0] is None
    for val in (250, 200, 120, 30):
        assert detect_page_contour(np.full((480, 640, 3), val, dtype=np.uint8))[0] is None


def test_stability_does_not_flag_warm_cream_paper_as_hand():
    detector = PageStabilityDetector()
    cream_page = np.full((300, 400, 3), (180, 220, 242), dtype=np.uint8)
    shadowed_cream = (cream_page * 0.68).astype(np.uint8)
    assert detector.detect_skin_coverage(cream_page) < 0.05
    assert detector.detect_skin_coverage(shadowed_cream) < 0.05
    real_skin = np.full((300, 400, 3), (150, 190, 225), dtype=np.uint8)
    assert detector.detect_skin_coverage(real_skin) > 0.80


def test_detects_shadowed_warm_cream_notebook_with_gradient():
    """Giấy kem đèn vàng bị bóng đổ (gradient 0.68 -> 1.0) vẫn bắt được trang, không bị ăn nhầm thành da."""
    img = _sim_webcam_page((180, 220, 242), (160, 100, 60), blur_k=3, fill=0.65, size=(720, 1280))
    grad = np.linspace(0.68, 1.0, img.shape[1])[None, :, None]
    shadowed = np.clip(img * grad, 0, 255).astype(np.uint8)
    corners, warped = detect_page_contour(shadowed)
    assert corners is not None and warped is not None
