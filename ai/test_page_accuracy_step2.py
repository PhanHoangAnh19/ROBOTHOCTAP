"""
test_page_accuracy_step2.py — Kiểm thử Bước 2: tối ưu đọc chữ trang vở chính xác cao.

Phủ 2 vùng OpenCode phụ trách:
    1. ai/utils/image_optimizer.py:
       - Giữ nguyên 100% mặc định 520 / 70 và hành vi preset "balanced".
       - Preset "high_accuracy": giảm nhiễu hạt giữ cạnh nét, làm đều bóng đổ,
         CLAHE lưới mịn, Unsharp vừa phải giữ dấu tiếng Việt và màu bút bi.
       - Hợp đồng dict kết quả (đúng 7 key) không đổi; preset lạ báo ValueError.
    2. ai/clients/llm_client.py:
       - PAGE_INSTRUCTION nâng cấp: đọc kỹ từng dòng/số/phép tính/đơn vị/dấu
         tiếng Việt, không bịa số khi mờ, nhắc lại đề ngắn để bé xác nhận,
         tập trung đúng bài bé hỏi (vd "bài 2"), giữ đủ guard cũ (2–3 câu ngắn,
         cô/thầy – con, không giải hộ, giữ câu khóa 'Đọc ảnh của lượt hiện tại').
       - Vẫn gửi trong systemInstruction khi ask_page và đổi cô→thầy sạch.
"""

import cv2
import numpy as np
import pytest

from ai.clients import llm_client
from ai.utils.image_optimizer import (
    DEFAULT_JPEG_QUALITY,
    DEFAULT_MAX_WIDTH,
    HIGH_ACCURACY_CLAHE_TILE_GRID,
    PRESET_BALANCED,
    PRESET_HIGH_ACCURACY,
    VALID_PRESETS,
    enhance_contrast,
    estimate_tokens_from_image,
    optimize_for_llm,
)

REPORT_RESULT_KEYS = {
    "image_bytes", "estimated_tokens", "original_tokens", "original_size_kb",
    "optimized_size_kb", "reduction_pct", "final_resolution",
}


# ──────────────────────────────────────────────
# TIỆN ÍCH TẠO ẢNH GIẢ LẬP
# ──────────────────────────────────────────────

def _text_page(width: int = 640, height: int = 480, paper_value: int = 245,
               ink=(90, 90, 90)) -> np.ndarray:
    page = np.full((height, width, 3), paper_value, np.uint8)
    for i, y in enumerate(range(50, height - 20, 45)):
        cv2.putText(page, f"Cau {i + 1}: 48 + 27 = 75 don vi", (30, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.85, ink, 2)
    # Dấu tiếng Việt dạng chấm nhỏ phía trên chữ
    cv2.circle(page, (width // 2, 32), 3, ink, -1)
    return page


def _noisy_shaded_page(seed: int = 7, width: int = 640, height: int = 480) -> np.ndarray:
    rng = np.random.default_rng(seed)
    page = _text_page(width, height, paper_value=245, ink=(95, 95, 95))
    noisy = np.clip(
        page.astype(np.int16) + rng.integers(-15, 16, page.shape, dtype=np.int16),
        0, 255,
    ).astype(np.uint8)
    light = (0.45 + 0.55 * np.linspace(0, 1, width))[None, :, None]
    return np.clip(noisy.astype(np.float32) * light, 0, 255).astype(np.uint8)


def _gray(image: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float64)


def _decode(result: dict) -> np.ndarray:
    decoded = cv2.imdecode(np.frombuffer(result["image_bytes"], np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None
    return decoded


# ──────────────────────────────────────────────
# 1. IMAGE OPTIMIZER — GIỮ HỢP ĐỒNG CŨ 520/70
# ──────────────────────────────────────────────

def test_mac_dinh_520_70_va_balanced_khong_doi():
    assert DEFAULT_MAX_WIDTH == 520
    assert DEFAULT_JPEG_QUALITY == 70
    assert PRESET_BALANCED == "balanced"
    assert PRESET_HIGH_ACCURACY == "high_accuracy"
    assert VALID_PRESETS == ("balanced", "high_accuracy")

    camera = _noisy_shaded_page()
    default_result = optimize_for_llm(camera)
    balanced_result = optimize_for_llm(camera, preset="balanced")

    assert set(default_result.keys()) == REPORT_RESULT_KEYS
    assert default_result == balanced_result
    w, h = default_result["final_resolution"]
    assert w == 520
    assert default_result["estimated_tokens"] == estimate_tokens_from_image(
        default_result["image_bytes"], width=w, height=h)
    assert default_result["estimated_tokens"] <= 500
    assert default_result["reduction_pct"] >= 70.0
    assert _decode(default_result).shape[:2] == (h, w)


def test_enhance_contrast_balanced_mac_dinh_va_giu_mau():
    image = np.full((240, 320, 3), 242, np.uint8)
    cv2.line(image, (20, 40), (300, 40), (40, 40, 220), 4)    # đỏ
    cv2.line(image, (20, 120), (300, 120), (220, 80, 40), 4)  # xanh dương
    cv2.line(image, (20, 200), (300, 200), (60, 160, 60), 4)  # xanh lá

    default_out = enhance_contrast(image)
    assert np.array_equal(default_out, enhance_contrast(image, preset="balanced"))
    assert default_out.shape == image.shape and default_out.dtype == np.uint8


# ──────────────────────────────────────────────
# 2. IMAGE OPTIMIZER — PRESET HIGH_ACCURACY
# ──────────────────────────────────────────────

def test_optimize_high_accuracy_giu_hop_dong_va_dung_tham_so_truyen_vao():
    camera = _noisy_shaded_page()
    result = optimize_for_llm(
        camera, max_width=1440, jpeg_quality=94, preset="high_accuracy")
    assert set(result.keys()) == REPORT_RESULT_KEYS
    decoded = _decode(result)
    w, h = result["final_resolution"]
    assert (w, h) == (640, 480)  # ảnh gốc nhỏ hơn 1440 -> không upscale
    assert decoded.shape[:2] == (h, w)
    assert result["estimated_tokens"] == estimate_tokens_from_image(
        result["image_bytes"], width=w, height=h)
    assert result["original_size_kb"] > 0
    assert result["optimized_size_kb"] > 0

    # Ảnh lớn 1280px được thu về đúng 1440 (không giảm) — vẫn đúng key/giải mã.
    large = cv2.resize(camera, (1280, 960), interpolation=cv2.INTER_CUBIC)
    large_result = optimize_for_llm(
        large, max_width=1440, jpeg_quality=94, preset="high_accuracy")
    assert large_result["final_resolution"] == (1280, 960)
    assert _decode(large_result).shape[:2] == (960, 1280)


def test_high_accuracy_preset_chap_nhan_hoa_thuong_va_khoang_trang():
    camera = _noisy_shaded_page(width=320, height=240)
    expected = optimize_for_llm(camera, preset="high_accuracy")
    for variant in (" HIGH_ACCURACY ", "High_Accuracy"):
        assert optimize_for_llm(camera, preset=variant) == expected


def test_preset_khong_hop_le_bao_loi_ngay():
    page = _text_page(width=160, height=120)
    for bad in ("ultra", "", "   ", None, 123):
        with pytest.raises(ValueError):
            optimize_for_llm(page, preset=bad)
        with pytest.raises(ValueError):
            enhance_contrast(page, preset=bad)


def test_high_accuracy_giu_hinh_dang_mau_tieng_viet_va_chuoi_xam():
    image = np.full((240, 320, 3), 242, np.uint8)
    cv2.line(image, (20, 40), (300, 40), (40, 40, 220), 4)    # đỏ
    cv2.line(image, (20, 120), (300, 120), (220, 80, 40), 4)  # xanh dương
    cv2.line(image, (20, 200), (300, 200), (60, 160, 60), 4)  # xanh lá

    out = enhance_contrast(image, preset="high_accuracy")
    assert out.shape == image.shape and out.dtype == np.uint8 and out.ndim == 3
    # Kênh màu trội của từng nét được giữ nguyên (không đảo màu).
    assert int(out[40, 150, 2]) == max(out[40, 150])
    assert int(out[120, 150, 0]) == max(out[120, 150])
    assert int(out[200, 150, 1]) == max(out[200, 150])

    # Ảnh xám 2D vẫn hoạt động.
    gray = np.full((120, 160), 230, np.uint8)
    cv2.putText(gray, "2+3", (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 80, 2)
    gray_out = enhance_contrast(gray, preset="high_accuracy")
    assert gray_out.shape == gray.shape and gray_out.dtype == np.uint8
    assert gray_out.ndim == 2

    # Ảnh rỗng/None/ảnh bé không crash.
    assert enhance_contrast(None, preset="high_accuracy") is None
    empty = np.empty((0, 0, 3), np.uint8)
    assert enhance_contrast(empty, preset="high_accuracy") is empty
    tiny = np.full((6, 6, 3), 200, np.uint8)
    tiny_out = enhance_contrast(tiny, preset="high_accuracy")
    assert tiny_out.shape == tiny.shape and tiny_out.dtype == np.uint8


def test_high_accuracy_giam_nhieu_hat_va_lam_deu_bong_do():
    shaded = _noisy_shaded_page()
    balanced = enhance_contrast(shaded, preset=PRESET_BALANCED)
    high = enhance_contrast(shaded, preset=PRESET_HIGH_ACCURACY)

    raw_gray, bal_gray, high_gray = _gray(shaded), _gray(balanced), _gray(high)

    def noise_std(g):
        # Vùng nền giấy trống phía trên, không có chữ
        return float(g[5:32, 120:520].std())

    assert noise_std(high_gray) < noise_std(bal_gray)
    assert noise_std(high_gray) < noise_std(raw_gray) * 0.75

    # Bóng đổ trái ↔ phải được làm đều hơn rõ rệt.
    before_gap = abs(raw_gray[:, :140].mean() - raw_gray[:, -140:].mean())
    after_gap = abs(high_gray[:, :140].mean() - high_gray[:, -140:].mean())
    assert after_gap < before_gap * 0.6

    # Tương phản chữ/nền trong vùng tối tăng lên.
    contrast_before = np.median(raw_gray[:, :200]) - np.percentile(raw_gray[:, :200], 3)
    contrast_after = np.median(high_gray[:, :200]) - np.percentile(high_gray[:, :200], 3)
    assert contrast_after > contrast_before * 1.15


def test_high_accuracy_giu_net_chu_va_dau_tieng_viet_khong_vo():
    shaded = _noisy_shaded_page(seed=3)
    high = enhance_contrast(shaded, preset="high_accuracy")
    raw_gray, high_gray = _gray(shaded), _gray(high)

    # Cạnh nét chữ được giữ rõ (hoặc sắc hơn) so với ảnh gốc.
    def edge_strength(g):
        roi = g[20:320, 20:400]
        gx = cv2.Sobel(roi, cv2.CV_64F, 1, 0, ksize=3)
        gy = cv2.Sobel(roi, cv2.CV_64F, 0, 1, ksize=3)
        return float(np.percentile(np.hypot(gx, gy), 99))

    assert edge_strength(high_gray) >= edge_strength(raw_gray) * 1.1

    # Dấu nhỏ (chấm) vẫn còn rõ, không bị xóa trắng hay đảo sáng.
    dot_y, dot_x = 32, 320
    dot_center = high_gray[dot_y, dot_x]
    dot_around = high_gray[dot_y, dot_x + 25]
    assert dot_center < dot_around - 60
    assert high_gray[dot_y, dot_x] < raw_gray[dot_y, dot_x] + 40  # không thành đốm trắng

    # CLAHE lưới mịn hơn mặc định (12×12).
    assert HIGH_ACCURACY_CLAHE_TILE_GRID == (12, 12)


# ──────────────────────────────────────────────
# 3. LLM CLIENT — PAGE_INSTRUCTION NÂNG CẤP
# ──────────────────────────────────────────────

def test_page_instruction_doc_ky_va_giu_guard_cu():
    p = llm_client.PAGE_INSTRUCTION

    # Câu khóa test cũ (test_session_memory.py / test_image_reading_enhancement.py)
    assert "Đọc ảnh của lượt hiện tại" in p
    for phrase in (
        "vở tiểu học", "nghiêng", "ô ly", "bút chì", "bút bi", "gạch xóa",
        "số", "phép tính", "Không đoán", 'luôn xưng "cô"', "2–3 câu ngắn",
        "45–60 từ", "1 bước nhỏ", "Con hiểu chỗ này chưa nè?",
    ):
        assert phrase in p, f"Thiếu guard cũ: {phrase}"

    # Nâng cấp Bước 2: đọc kỹ từng dòng/số/đơn vị/dấu, không bịa số,
    # nhắc lại đề ngắn để bé xác nhận, tập trung đúng bài bé nêu, không giải hộ.
    for phrase in (
        "từng dòng", "đơn vị đo", "dấu tiếng Việt", "sắc, huyền, hỏi, ngã, nặng",
        "bịa chữ, số", "nhắc lại thật ngắn gọn đề bài", "xác nhận đúng bài",
        "tập trung đúng bài", "bài 2", "không giải hết hộ bé",
    ):
        assert phrase in p, f"Thiếu hướng dẫn Bước 2: {phrase}"

    assert 300 <= len(p) <= 1200


def test_page_instruction_doi_co_sang_thay_sach_khong_vo_tu():
    thay_text = llm_client._instruction_for_salutation(llm_client.PAGE_INSTRUCTION, "thầy")
    assert thay_text == llm_client.PAGE_INSTRUCTION.replace("cô", "thầy")
    assert 'xưng "cô"' not in thay_text
    assert 'xưng "thầy"' in thay_text
    assert "thầy giáo" in thay_text
    # Không được ghép 'cô' bên trong từ khác làm vỡ chữ khi đổi vai.
    assert "thầyng" not in thay_text
    assert "Không đoán" in thay_text


def test_ask_page_gui_page_instruction_nang_cap_trong_payload(monkeypatch):
    calls = []

    class FakeResponse:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {
                "candidates": [{"content": {"parts": [{"text": "Con đọc lại đề rồi thử bước đầu nhé!"}]}}],
                "usageMetadata": {
                    "promptTokenCount": 420,
                    "candidatesTokenCount": 20,
                    "promptTokensDetails": [{"modality": "IMAGE", "tokenCount": 300}],
                },
            }

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return FakeResponse()

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    monkeypatch.setattr(llm_client, "_load_dotenv", lambda *args, **kwargs: None)

    tutor = llm_client.PageTutorClient(
        'Bạn là gia sư. Luôn xưng "cô" và gọi "con".', model="gemini-test")
    tutor.api_key = "test-key"
    result = tutor.ask_page(b"\xff\xd8jpeg", "Bài 2 làm sao ạ?")
    assert result["status"] == "ok"
    assert len(calls) == 1
    payload = calls[0]["json"]
    system_text = payload["systemInstruction"]["parts"][0]["text"]
    assert llm_client.PAGE_INSTRUCTION in system_text
    parts = payload["contents"][-1]["parts"]
    assert parts[0]["inlineData"]["mimeType"] == "image/jpeg"
    assert parts[1]["text"] == "Bài 2 làm sao ạ?"

    # Với thầy: instruction trong payload đổi sang "thầy", không còn 'xưng "cô"'.
    thay_prompt = 'Bạn là thầy giáo. Luôn xưng "thầy" và gọi "con".'
    result2 = tutor.ask_page(b"\xff\xd8jpeg", "Bài 2 làm sao thầy?", system_prompt=thay_prompt)
    assert result2["status"] == "ok"
    thay_system = calls[1]["json"]["systemInstruction"]["parts"][0]["text"]
    assert llm_client._instruction_for_salutation(llm_client.PAGE_INSTRUCTION, "thầy") in thay_system
    assert 'xưng "cô"' not in thay_system


def test_followup_instruction_giu_nguyen_khong_anh_moi():
    p = llm_client.FOLLOWUP_INSTRUCTION
    assert "KHÔNG có ảnh mới" in p
    # Giữ câu khóa test cũ nhưng không bắt buộc bàn phím trên Pi 5.
    assert "bé không cần bấm gì" in p
    assert "đưa trang vào khung" in p
    assert "tự chụp lại" in p
    assert 'Luôn xưng "cô"' in p
    # Đổi vai cô → thầy vẫn sạch, không ghép 'cô' bên trong từ khác.
    thay_text = llm_client._instruction_for_salutation(p, "thầy")
    assert "thầyng" not in thay_text
    assert "như thầy giáo gần gũi" in thay_text
