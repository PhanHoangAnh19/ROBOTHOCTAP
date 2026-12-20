"""Kiểm thử độ bền phát hiện trang vở & độ ổn định trong các điều kiện webcam thực tế."""

import cv2
import numpy as np
import pytest

from ai.detectors.capture_retry import capture_guidance_phrase
from ai.detectors.page_deskew import detect_page_contour, order_points, trim_outer_finger_margin
from ai.detectors.page_stability import PageBurstBuffer, PageStabilityDetector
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


def test_trim_outer_finger_margin_trims_only_fingertip_edge_and_preserves_q9():
    """Chỉ gọt mép ngoài <=5% khi có đầu ngón tay giữ vở; giữ nguyên nếu da nằm giữa trang (Q9)."""
    detector = PageStabilityDetector()
    clean = np.full((400, 600, 3), (240, 240, 240), dtype=np.uint8)
    assert trim_outer_finger_margin(clean).shape == clean.shape

    # Đầu ngón tay ở sát mép phải (3% chiều ngang) -> gọt mép phải, lõi vở vẫn giữ nguyên.
    edge_finger = clean.copy()
    edge_finger[:, 582:] = (150, 190, 225)
    trimmed = trim_outer_finger_margin(edge_finger, max_trim_ratio=0.05)
    assert trimmed.shape[1] < edge_finger.shape[1]
    assert trimmed.shape[0] == edge_finger.shape[0]
    assert detector.detect_skin_coverage(trimmed) < 0.01

    # Bàn tay hoặc mặt nằm giữa trang (>=6% lõi) -> KHÔNG được gọt để PrivacyGate chặn Q9.
    center_hand = clean.copy()
    center_hand[120:280, 200:400] = (150, 190, 225)
    untouched = trim_outer_finger_margin(center_hand, max_trim_ratio=0.05)
    assert untouched.shape == center_hand.shape
    assert np.array_equal(untouched, center_hand)


def test_page_burst_buffer_picks_sharpest_frame_and_clears_ram():
    """PageBurstBuffer chọn đúng khung nét nhất trong burst 5 ảnh và xóa sạch RAM sau pop_best."""
    buf = PageBurstBuffer(maxlen=5)
    sharp = _sim_webcam_page((242, 242, 242), (30, 30, 30), blur_k=1, fill=0.75)
    blurry = cv2.GaussianBlur(sharp, (15, 15), 0)

    for _ in range(3):
        buf.push(blurry)
    s_sharp = buf.push(sharp)
    buf.push(blurry)
    buf.push(blurry)  # Tràn maxlen=5 nhưng khung sharp vẫn còn trong cửa sổ 5 khung gần nhất

    assert len(buf) == 5
    best, best_score = buf.pop_best()
    assert best is not None
    assert best_score == pytest.approx(s_sharp)
    assert np.array_equal(best, sharp)
    assert len(buf) == 0
    assert buf.best_frame() == (None, 0.0)


@pytest.mark.parametrize(
    ("code", "expected_snippet"),
    [
        ("TOO_DARK", "đèn"),
        ("TOO_BRIGHT", "chói"),
        ("TOO_BLURRY", "mờ"),
        ("FACE_DETECTED", "mặt"),
        ("SKIN_RATIO_EXCEEDED", "mép ngoài"),
        ("PAGE_NOT_FOUND", "giữa khung hình"),
        ("UNKNOWN_CODE", "thử lại"),
    ],
)
def test_capture_guidance_phrase_supports_all_codes_and_salutations(code, expected_snippet):
    msg_co = capture_guidance_phrase(code, salutation="cô")
    msg_thay = capture_guidance_phrase(code, salutation="thầy")
    assert expected_snippet in msg_co.lower()
    assert "cô" in msg_co.lower()
    assert "thầy" in msg_thay.lower()
    assert "cô" not in msg_thay.lower()


def _make_non_page_four_corner_object(kind: str) -> np.ndarray:
    """Dựng các đồ vật 4 góc ngoài đời thật rất dễ bị nhận nhầm là trang vở."""
    if kind == "blank_white_box":
        img = np.full((480, 640, 3), (60, 70, 80), np.uint8)
        cv2.rectangle(img, (140, 80), (500, 400), (242, 242, 242), -1)
        return img
    if kind == "window_frame":
        img = np.full((480, 640, 3), (75, 80, 85), np.uint8)
        cv2.rectangle(img, (120, 60), (520, 420), (235, 240, 245), -1)
        cv2.rectangle(img, (120, 60), (520, 420), (50, 50, 50), 8)
        cv2.line(img, (320, 60), (320, 420), (50, 50, 50), 8)
        cv2.line(img, (120, 240), (520, 240), (50, 50, 50), 8)
        return img
    if kind == "whiteboard_single_blob":
        img = np.full((480, 640, 3), (65, 70, 75), np.uint8)
        cv2.rectangle(img, (100, 70), (540, 410), (245, 245, 245), -1)
        cv2.rectangle(img, (100, 70), (540, 410), (90, 90, 90), 6)
        cv2.circle(img, (320, 240), 45, (40, 40, 40), -1)
        return img
    if kind == "grey_cabinet_door":
        img = np.full((480, 640, 3), (40, 45, 50), np.uint8)
        cv2.rectangle(img, (150, 50), (490, 430), (95, 98, 102), -1)
        cv2.rectangle(img, (150, 50), (490, 430), (50, 50, 55), 4)
        cv2.rectangle(img, (450, 210), (465, 270), (35, 35, 35), -1)
        return img
    if kind == "colorful_box_or_poster":
        img = np.full((480, 640, 3), (50, 55, 60), np.uint8)
        cv2.rectangle(img, (140, 70), (500, 410), (220, 175, 45), -1)
        cv2.rectangle(img, (160, 100), (480, 240), (45, 75, 225), -1)
        cv2.putText(img, "GAME BOX", (190, 330), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (20, 20, 20), 3)
        return img
    if kind == "dark_laptop_screen":
        img = np.full((480, 640, 3), (200, 205, 210), np.uint8)
        cv2.rectangle(img, (110, 70), (530, 390), (28, 32, 38), -1)
        cv2.rectangle(img, (110, 70), (530, 390), (15, 15, 18), 8)
        for r in range(7):
            cv2.putText(img, f"def func_{r}(x): return x + {r}", (140, 115 + r * 35), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (220, 235, 240), 1)
        return img
    if kind == "silver_keyboard":
        img = np.full((480, 640, 3), (50, 50, 50), np.uint8)
        cv2.rectangle(img, (80, 120), (560, 360), (175, 178, 182), -1)
        for r in range(5):
            for c in range(12):
                x0 = 100 + c * 37
                y0 = 140 + r * 40
                cv2.rectangle(img, (x0, y0), (x0 + 28, y0 + 28), (35, 35, 38), -1)
        return img
    if kind == "cupboard_wall_bezel":
        img = np.full((480, 640, 3), (85, 90, 95), np.uint8)
        cv2.rectangle(img, (130, 60), (510, 420), (225, 225, 225), -1)
        cv2.rectangle(img, (150, 80), (490, 400), (195, 195, 195), 4)
        return img
    if kind == "soft_curtain_or_mosquito_net":
        img = np.full((480, 640, 3), (60, 65, 70), np.uint8)
        # Vải màn/rèm màu xám sáng nhăn mềm phủ rộng như phòng ngủ thật (không có nét chữ sắc nét)
        ys, xs = np.mgrid[0:440, 0:610]
        wave = (128 + 14 * np.sin(xs / 26.0 + ys / 45.0) + 8 * np.cos(ys / 19.0)).clip(95, 150).astype(np.uint8)
        img[20:460, 15:625] = np.dstack([wave + 4, wave, wave - 4])
        img = cv2.GaussianBlur(img, (9, 9), 0)
        return img
    raise ValueError(kind)


@pytest.mark.parametrize(
    "kind",
    [
        "blank_white_box",
        "window_frame",
        "whiteboard_single_blob",
        "grey_cabinet_door",
        "colorful_box_or_poster",
        "dark_laptop_screen",
        "silver_keyboard",
        "cupboard_wall_bezel",
        "soft_curtain_or_mosquito_net",
    ],
)
def test_rejects_non_page_four_corner_objects(kind):
    """Không được nhận nhầm bất kỳ đồ vật 4 góc nào (hộp trắng, cửa sổ, tủ, bàn phím, màn hình) thành vở."""
    corners, warped = detect_page_contour(_make_non_page_four_corner_object(kind))
    assert corners is None and warped is None, f"Nhận nhầm đồ vật 4 góc '{kind}' thành trang vở!"
