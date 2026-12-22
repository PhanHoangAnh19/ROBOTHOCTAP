"""
test_image_reading_enhancement.py — Kiểm thử nâng cấp đọc ảnh trang vở (OpenCode).

Phủ 3 vùng đã thống nhất với agy/Codex cho sự cố Sếp báo (#1236):
    1. privacy_gate.py:
       - KHÔNG phóng to crop nhỏ khi đo Laplacian (hết báo oan TOO_BLURRY).
       - Nền giấy trắng 250–252 dưới đèn học không bị chặn oan TOO_BRIGHT,
         nhưng đốm chói trắng tinh (255) vẫn bị chặn.
       - Giấy kem dưới đèn vàng không bị nhận nhầm là da tay, da thật vẫn bị chặn (Q9).
    2. image_optimizer.py:
       - Làm đều sáng + CLAHE + Unsharp Mask giúp chữ trong bóng tối rõ hơn,
         giữ màu/chất lượng ảnh và hợp đồng `optimize_for_llm`.
    3. llm_client.py:
       - PAGE_INSTRUCTION hướng dẫn đọc vở tiểu học VN (ô ly, bút chì, gạch xóa,
         ưu tiên số/phép tính) và vẫn được gửi trong systemInstruction.
"""

import os
import sys

import cv2
import numpy as np
import pytest

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(CURRENT_DIR)
for path in (PROJECT_ROOT, CURRENT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from ai.clients import llm_client  # noqa: E402
from ai.detectors.privacy_gate import PrivacyGateDetector  # noqa: E402
from ai.utils.image_optimizer import (  # noqa: E402
    enhance_contrast,
    estimate_tokens_from_image,
    optimize_for_llm,
)


# ──────────────────────────────────────────────
# TIỆN ÍCH TẠO ẢNH GIẢ LẬP
# ──────────────────────────────────────────────

def _make_gate(with_real_skin: bool = False) -> PrivacyGateDetector:
    gate = PrivacyGateDetector.__new__(PrivacyGateDetector)
    gate.max_skin_ratio = 0.08
    gate.max_cluster_ratio = 0.05
    gate.min_blur_score = 40.0
    gate.min_luminance = 45.0
    gate.max_clipped_fraction = 0.18
    gate.max_glare_blob_fraction = 0.03
    gate.detect_faces = lambda image: (0, [])
    if not with_real_skin:
        gate.compute_skin_segmentation = lambda image: (0.0, 0.0, None, [])
    return gate


def _text_page(width: int = 640, height: int = 480, paper_value=251,
               ink=(35, 35, 35)) -> np.ndarray:
    page = np.full((height, width, 3), paper_value, np.uint8)
    for i, y in enumerate(range(50, height - 20, 45)):
        cv2.putText(page, f"{i + 1}) 12 + 7 = 19", (40, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.95, ink, 2)
    return page


def _group4_samples(limit: int = 5):
    pattern = os.path.join(CURRENT_DIR, "data", "adversarial_tests",
                           "group4_clean_page")
    if not os.path.isdir(pattern):
        return []
    files = sorted(
        os.path.join(pattern, name) for name in os.listdir(pattern)
        if name.lower().endswith((".jpg", ".jpeg", ".png"))
    )
    return files[:limit]


# ──────────────────────────────────────────────
# 1. PRIVACY GATE
# ──────────────────────────────────────────────

def test_small_crop_blur_score_does_not_upscale():
    """Crop 400px phải đo đúng Laplacian gốc, không bị phóng to làm tụt điểm."""
    small = cv2.resize(_text_page(), (400, 300), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    raw_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())

    gate = _make_gate()
    score = gate.compute_blur_score(small)
    assert score == pytest.approx(raw_score, rel=1e-6)
    assert score >= gate.min_blur_score

    # Nếu từng bị upscale lên 640 thì điểm tụt mạnh — khoá lại để không tái diễn.
    upscaled = cv2.resize(small, (640, 480), interpolation=cv2.INTER_LINEAR)
    assert gate.compute_blur_score(upscaled) < score * 0.5


def test_large_frame_is_downscaled_before_blur_score():
    large = cv2.resize(_text_page(), (1280, 960), interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(large, cv2.COLOR_BGR2GRAY)
    expected_gray = cv2.resize(gray, (640, 480), interpolation=cv2.INTER_AREA)
    expected = float(cv2.Laplacian(expected_gray, cv2.CV_64F).var())
    gate = _make_gate()
    assert gate.compute_blur_score(large) == pytest.approx(expected, rel=1e-6)


@pytest.mark.parametrize("paper_value", [250, 251, 252])
def test_bright_white_paper_under_lamp_not_blocked(paper_value):
    gate = _make_gate()
    result = gate.evaluate_image(_text_page(paper_value=paper_value))
    assert result["is_safe"], f"Giấy trắng V={paper_value} bị chặn oan: {result['status_code']}"
    assert result["status_code"] == "SAFE_PAGE"


def test_true_glare_white_blob_still_blocked():
    gate = _make_gate()
    image = _text_page(paper_value=251)
    mask = np.zeros(image.shape[:2], np.uint8)
    cv2.ellipse(mask, (320, 240), (120, 70), 0, 0, 360, 255, -1)
    image[mask > 0] = (255, 255, 255)
    result = gate.evaluate_image(image)
    assert not result["is_safe"]
    assert result["status_code"] in ("TOO_BRIGHT", "GLARE_DETECTED")


def test_cream_paper_under_yellow_lamp_not_treated_as_skin():
    gate = _make_gate(with_real_skin=True)
    cream = _text_page(paper_value=251, ink=(60, 60, 120))
    cream[:] = np.where(cream == 251, np.array([180, 220, 242], np.uint8), cream)

    ratio, cluster, _, _ = gate.compute_skin_segmentation(cream)
    assert ratio < 0.01, f"Giấy kem bị nhận nhầm là da: {ratio:.3f}"
    assert cluster < 0.01
    result = gate.evaluate_image(cream, auto_anonymize=True)
    assert result["status_code"] == "SAFE_PAGE", result


def test_shadowed_cream_paper_not_treated_as_skin():
    """Giấy kem đèn vàng bị bóng đổ (V tụt <180) vẫn không được nhận nhầm là da tay."""
    page = np.full((480, 640, 3), (180, 220, 242), np.uint8)
    for i, y in enumerate(range(50, 460, 45)):
        cv2.putText(page, f"{i + 1}) 12 + 7 = 19", (40, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.95, (150, 90, 40), 2)
    light = (0.50 + 0.50 * np.linspace(0, 1, page.shape[1]))[None, :, None]
    shaded = np.clip(page.astype(np.float32) * light, 0, 255).astype(np.uint8)

    gate = _make_gate(with_real_skin=True)
    ratio, cluster, _, _ = gate.compute_skin_segmentation(shaded)
    assert ratio < 0.01, f"Giấy kem đổ bóng bị nhận nhầm là da: {ratio:.3f}"
    assert cluster < 0.01
    result = gate.evaluate_image(shaded, auto_anonymize=True)
    assert result["status_code"] == "SAFE_PAGE", result


def test_real_skin_still_blocked_for_q9():
    gate = _make_gate(with_real_skin=True)
    skin = _text_page(paper_value=251, ink=(35, 35, 35))
    skin[skin[:, :, 0] == 251] = np.array([150, 190, 225], np.uint8)
    ratio, cluster, _, _ = gate.compute_skin_segmentation(skin)
    assert ratio > 0.5 and cluster > 0.3
    result = gate.evaluate_image(skin, auto_anonymize=False)
    assert not result["is_safe"]
    assert result["status_code"] in ("SKIN_RATIO_EXCEEDED", "SKIN_CLUSTER_INTRUSION")


def test_real_clean_page_samples_pass_with_real_skin_mask():
    samples = _group4_samples(5)
    if not samples:
        pytest.skip("Không có ảnh mẫu group4_clean_page")
    gate = _make_gate(with_real_skin=True)
    for path in samples:
        image = cv2.imread(path)
        assert image is not None, path
        result = gate.evaluate_image(image)
        assert result["status_code"] == "SAFE_PAGE", f"{os.path.basename(path)}: {result}"


# ──────────────────────────────────────────────
# 2. IMAGE OPTIMIZER
# ──────────────────────────────────────────────

def test_enhance_contrast_evens_shadow_and_lifts_text_contrast():
    page = _text_page(paper_value=248, ink=(120, 120, 120))  # bút chì nhạt
    light = (0.50 + 0.50 * np.linspace(0, 1, page.shape[1]))[None, :, None]
    shaded = np.clip(page.astype(np.float32) * light, 0, 255).astype(np.uint8)
    assert shaded.dtype == np.uint8

    enhanced = enhance_contrast(shaded)
    assert enhanced.shape == shaded.shape and enhanced.dtype == np.uint8

    def gray(im):
        return cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float64)

    before_gray, after_gray = gray(shaded), gray(enhanced)
    # Độ lệch nền giữa vùng tối bên trái và vùng sáng bên phải giảm rõ.
    before_gap = abs(before_gray[440:475, :140].mean() - before_gray[440:475, -140:].mean())
    after_gap = abs(after_gray[440:475, :140].mean() - after_gray[440:475, -140:].mean())
    assert after_gap < before_gap * 0.75

    # Tương phản chữ/nền trong vùng tối tăng lên (nét chữ vẫn tối hơn nền).
    left_before = before_gray[:, :180]
    left_after = after_gray[:, :180]
    contrast_before = np.median(left_before) - np.percentile(left_before, 3)
    contrast_after = np.median(left_after) - np.percentile(left_after, 3)
    assert contrast_after > contrast_before * 1.15

    # Độ sắc nét cạnh chữ tăng nhờ CLAHE + Unsharp Mask.
    lap_before = cv2.Laplacian(before_gray, cv2.CV_64F).var()
    lap_after = cv2.Laplacian(after_gray, cv2.CV_64F).var()
    assert lap_after > lap_before * 1.3


def test_enhance_contrast_preserves_color_and_layout():
    image = np.full((240, 320, 3), 242, np.uint8)
    cv2.line(image, (20, 40), (300, 40), (40, 40, 220), 4)    # đỏ
    cv2.line(image, (20, 120), (300, 120), (220, 80, 40), 4)  # xanh dương
    cv2.line(image, (20, 200), (300, 200), (60, 160, 60), 4)  # xanh lá

    out = enhance_contrast(image)
    assert out.shape == image.shape and out.dtype == np.uint8
    # Kênh màu trội của từng nét được giữ nguyên (không đảo màu).
    assert int(out[40, 150, 2]) == max(out[40, 150])
    assert int(out[120, 150, 0]) == max(out[120, 150])
    assert int(out[200, 150, 1]) == max(out[200, 150])


def test_enhance_contrast_handles_grayscale_and_empty():
    gray = np.full((120, 160), 230, np.uint8)
    cv2.putText(gray, "2+3", (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 80, 2)
    out = enhance_contrast(gray)
    assert out.shape == gray.shape and out.dtype == np.uint8 and out.ndim == 2

    assert enhance_contrast(None) is None
    empty = np.empty((0, 0, 3), np.uint8)
    assert enhance_contrast(empty) is empty


def test_optimize_for_llm_contract_and_compression():
    rng = np.random.default_rng(0)
    page = _text_page(paper_value=248, ink=(95, 95, 95))
    noisy = np.clip(page.astype(np.int16) + rng.integers(-12, 12, page.shape, dtype=np.int16),
                    0, 255).astype(np.uint8)
    camera = cv2.resize(noisy, (1280, 960), interpolation=cv2.INTER_CUBIC)

    result = optimize_for_llm(camera, max_width=520, jpeg_quality=70)
    expected_keys = {
        "image_bytes", "estimated_tokens", "original_tokens", "original_size_kb",
        "optimized_size_kb", "reduction_pct", "final_resolution",
    }
    assert set(result.keys()) == expected_keys
    decoded = cv2.imdecode(np.frombuffer(result["image_bytes"], np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None
    w, h = result["final_resolution"]
    assert decoded.shape[:2] == (h, w) and w == 520
    assert result["estimated_tokens"] == estimate_tokens_from_image(
        result["image_bytes"], width=w, height=h)
    assert result["estimated_tokens"] <= 500
    assert result["reduction_pct"] >= 70.0


# ──────────────────────────────────────────────
# 3. LLM PROMPT
# ──────────────────────────────────────────────

def test_page_instruction_covers_vietnamese_notebook_cases():
    p = llm_client.PAGE_INSTRUCTION
    assert "Đọc ảnh của lượt hiện tại" in p  # test_session_memory.py dựa vào câu này
    for phrase in ("vở tiểu học", "nghiêng", "ô ly", "bút chì", "bút bi",
                   "gạch xóa", "số", "phép tính", "Không đoán"):
        assert phrase in p, f"Thiếu hướng dẫn đọc ảnh: {phrase}"
    assert 300 <= len(p) <= 1200


def test_followup_instruction_still_assumes_no_image():
    p = llm_client.FOLLOWUP_INSTRUCTION
    assert "KHÔNG có ảnh mới" in p
    assert "bé không cần bấm gì" in p


def test_ask_page_sends_upgraded_instruction_in_payload(monkeypatch):
    calls = []

    class FakeResponse:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {
                "candidates": [{"content": {"parts": [{"text": "Con đếm thử 12 rồi cộng 7 nhé!"}]}}],
                "usageMetadata": {"promptTokenCount": 420, "candidatesTokenCount": 20,
                                  "promptTokensDetails": [{"modality": "IMAGE", "tokenCount": 258}]},
            }

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return FakeResponse()

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    monkeypatch.setattr(llm_client, "_load_dotenv", lambda *args, **kwargs: None)
    tutor = llm_client.PageTutorClient("Bạn là gia sư của Robot Học Tập.", model="gemini-test")
    tutor.api_key = "test-key"

    result = tutor.ask_page(b"\xff\xd8jpeg", "12 + 7 bằng mấy ạ?")
    assert result["status"] == "ok"
    assert len(calls) == 1
    payload = calls[0]["json"]
    system_text = payload["systemInstruction"]["parts"][0]["text"]
    assert llm_client.PAGE_INSTRUCTION in system_text
    parts = payload["contents"][-1]["parts"]
    assert parts[0]["inlineData"]["mimeType"] == "image/jpeg"
    assert parts[1]["text"] == "12 + 7 bằng mấy ạ?"
