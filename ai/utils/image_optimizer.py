"""
image_optimizer.py — Tối ưu ảnh trang vở trước khi gửi lên LLM Vision API.

Vị trí trong luồng dữ liệu:
    page_deskew.py (Quốc) → [numpy array] → image_optimizer.py (Phúc) → [bytes] → backend_client.py

Mục tiêu:
    - Giảm ≥ 70% dung lượng ảnh so với ảnh thô từ camera
    - Giữ chữ viết tay/bút chì đủ nét để LLM Vision đọc được
    - Giữ ước tính token dưới 500 tokens/lần gọi API
"""

import base64
import cv2
import numpy as np


# ──────────────────────────────────────────────
# CÁC HẰNG SỐ MẶC ĐỊNH
# ──────────────────────────────────────────────

DEFAULT_MAX_WIDTH    = 520    # px — thu nhỏ cả ảnh Pi Camera/điện thoại (1280px) lẫn webcam (640px)
DEFAULT_JPEG_QUALITY = 70     # 0–100, tối ưu dung lượng giảm >= 70% so với JPEG gốc Q95
CLAHE_CLIP_LIMIT     = 2.2    # Giới hạn khuếch đại CLAHE giữ chữ nét mà không tăng nhiễu hạt JPEG
CLAHE_TILE_GRID      = (8, 8) # Kích thước ô lưới CLAHE
# Làm đều sáng trên kênh L: ước lượng nền sáng từ ảnh thu nhỏ rồi trộn nhẹ
# để giấy dưới bóng đèn/bóng tay sáng đều mà không tạo quầng quanh nét chữ.
ILLUMINATION_STRENGTH = 0.45
ILLUMINATION_SMALL_WIDTH = 96
# Unsharp Mask nhẹ trên kênh L: tăng độ sắc nét bút chì/bút bi xanh mờ,
# amount nhỏ (0.30) + sigma 1.0 để hạn chế nhiễu hạt và quầng trắng.
UNSHARP_AMOUNT = 0.30
UNSHARP_SIGMA  = 1.0

# Preset xử lý ảnh:
#   - "balanced": giữ nguyên 100% pipeline mặc định (nhẹ, nhanh, hợp đồng 520/70).
#   - "high_accuracy": dành cho chụp trang vở đọc chữ viết tay/bút chì/bút bi trên
#     giấy ô ly — giảm nhiễu hạt giữ cạnh nét, làm đều bóng đổ mạnh hơn, CLAHE lưới
#     mịn hơn và Unsharp vừa phải để không làm vỡ dấu tiếng Việt.
PRESET_BALANCED = "balanced"
PRESET_HIGH_ACCURACY = "high_accuracy"
VALID_PRESETS = (PRESET_BALANCED, PRESET_HIGH_ACCURACY)

HIGH_ACCURACY_ILLUMINATION_STRENGTH = 0.60
HIGH_ACCURACY_CLAHE_CLIP_LIMIT = 1.8
HIGH_ACCURACY_CLAHE_TILE_GRID = (12, 12)
HIGH_ACCURACY_DENOISE_D = 5
HIGH_ACCURACY_DENOISE_SIGMA_COLOR = 16.0
HIGH_ACCURACY_DENOISE_SIGMA_SPACE = 16.0
HIGH_ACCURACY_UNSHARP_AMOUNT = 0.35
HIGH_ACCURACY_UNSHARP_SIGMA = 0.85


# ──────────────────────────────────────────────
# CÁC HÀM ĐƠN LẺ
# ──────────────────────────────────────────────

def _normalize_preset(preset: str) -> str:
    """Chuẩn hoá tên preset xử lý ảnh; preset lạ báo lỗi ngay thay vì đoán ngầm."""
    if not isinstance(preset, str):
        raise ValueError(f"preset phải là chuỗi, nhận {preset!r}")
    normalized = preset.strip().lower()
    if normalized not in VALID_PRESETS:
        raise ValueError(
            f"preset không hợp lệ: {preset!r} (chỉ hỗ trợ {', '.join(VALID_PRESETS)})"
        )
    return normalized

def downscale(image: np.ndarray, max_width: int = DEFAULT_MAX_WIDTH) -> np.ndarray:
    """
    Thu nhỏ ảnh về chiều rộng tối đa, giữ nguyên tỉ lệ khung hình.
    Nếu ảnh đã nhỏ hơn max_width thì trả về nguyên bản.

    Args:
        image:     Ảnh numpy array (BGR hoặc Grayscale).
        max_width: Chiều rộng tối đa cho phép (px).

    Returns:
        Ảnh đã thu nhỏ (hoặc nguyên bản nếu không cần thu).
    """
    h, w = image.shape[:2]
    if w <= max_width:
        return image

    scale = max_width / w
    new_w = max_width
    new_h = int(h * scale)
    return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)


def _level_illumination(l_channel: np.ndarray,
                        strength: float = ILLUMINATION_STRENGTH) -> np.ndarray:
    """
    Làm đều ánh sáng trên kênh L (giảm bóng đổ/đèn lệch góc).

    Ước lượng nền sáng trên một ảnh thu nhỏ (nhanh, không phụ thuộc kích thước
    gốc), chia kênh L cho nền rồi trộn nhẹ với ảnh gốc để giấy vùng tối sáng
    lên mà màu chữ và chi tiết không bị rửa trắng.
    """
    if strength <= 0 or l_channel.size == 0:
        return l_channel
    h, w = l_channel.shape[:2]
    if h < 16 or w < 16:
        return l_channel

    scale = min(1.0, float(ILLUMINATION_SMALL_WIDTH) / max(h, w))
    sw, sh = max(8, int(round(w * scale))), max(8, int(round(h * scale)))
    small = cv2.resize(l_channel, (sw, sh), interpolation=cv2.INTER_AREA)
    bg_small = cv2.GaussianBlur(
        small, (0, 0), sigmaX=max(1.0, sw / 16.0), sigmaY=max(1.0, sh / 16.0)
    )
    background = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR)
    background = cv2.max(background, 1)
    leveled = cv2.divide(l_channel, background, scale=255)
    return cv2.addWeighted(l_channel, 1.0 - strength, leveled, strength, 0)


def _unsharp_mask(l_channel: np.ndarray, amount: float = UNSHARP_AMOUNT,
                  sigma: float = UNSHARP_SIGMA) -> np.ndarray:
    """Unsharp Mask nhẹ trên kênh L để làm rõ nét chữ mờ mà không gây quầng."""
    if amount <= 0 or sigma <= 0 or l_channel.size == 0:
        return l_channel
    blurred = cv2.GaussianBlur(l_channel, (0, 0), sigmaX=sigma, sigmaY=sigma)
    return cv2.addWeighted(l_channel, 1.0 + amount, blurred, -amount, 0)


def _reduce_grain(l_channel: np.ndarray, d: int = HIGH_ACCURACY_DENOISE_D,
                  sigma_color: float = HIGH_ACCURACY_DENOISE_SIGMA_COLOR,
                  sigma_space: float = HIGH_ACCURACY_DENOISE_SIGMA_SPACE) -> np.ndarray:
    """
    Giảm nhiễu hạt nhẹ kiểu bilateral trên kênh L: làm phẳng hạt nhiễu ở nền giấy
    nhưng giữ cạnh nét chữ và dấu tiếng Việt (không nhòe nét như lọc trung bình).
    """
    if d <= 0 or l_channel.size == 0 or min(l_channel.shape[:2]) < 8:
        return l_channel
    return cv2.bilateralFilter(l_channel, d, sigma_color, sigma_space)


def _enhance_luminance(l_channel: np.ndarray, preset: str) -> np.ndarray:
    """Chuỗi tăng cường kênh sáng L theo preset đã chuẩn hoá."""
    if preset == PRESET_HIGH_ACCURACY:
        l_enhanced = _reduce_grain(l_channel)
        l_enhanced = _level_illumination(
            l_enhanced, strength=HIGH_ACCURACY_ILLUMINATION_STRENGTH)
        clahe = cv2.createCLAHE(
            clipLimit=HIGH_ACCURACY_CLAHE_CLIP_LIMIT,
            tileGridSize=HIGH_ACCURACY_CLAHE_TILE_GRID,
        )
        l_enhanced = clahe.apply(l_enhanced)
        return _unsharp_mask(
            l_enhanced,
            amount=HIGH_ACCURACY_UNSHARP_AMOUNT,
            sigma=HIGH_ACCURACY_UNSHARP_SIGMA,
        )

    l_enhanced = _level_illumination(l_channel)
    clahe = cv2.createCLAHE(clipLimit=CLAHE_CLIP_LIMIT, tileGridSize=CLAHE_TILE_GRID)
    l_enhanced = clahe.apply(l_enhanced)
    return _unsharp_mask(l_enhanced)


def enhance_contrast(image: np.ndarray, preset: str = PRESET_BALANCED) -> np.ndarray:
    """
    Tăng khả năng đọc chữ trên trang vở bằng các bước thuần OpenCV trên kênh L:
        - preset "balanced" (mặc định, giữ nguyên hành vi cũ):
            1. Làm đều ánh sáng nhẹ trên kênh L (giảm bóng đổ/đèn lệch góc)
            2. CLAHE (clipLimit=2.2) tăng tương phản cục bộ cho bút chì/bút bi nhạt
            3. Unsharp Mask nhẹ làm sắc nét nét chữ, hạn chế nhiễu và quầng
        - preset "high_accuracy" (đọc chữ viết tay/bút chì/ô ly chính xác hơn):
            1. Giảm nhiễu hạt nhẹ bằng bilateral trên kênh L, giữ cạnh nét và dấu
            2. Làm đều bóng đổ mạnh hơn (strength=0.60)
            3. CLAHE lưới mịn hơn (clipLimit=1.8, tile 12×12)
            4. Unsharp vừa phải (amount=0.35, sigma=0.85) để không vỡ dấu tiếng Việt

    Chỉ xử lý kênh sáng L trong không gian LAB nên giữ nguyên màu chữ
    (bút bi xanh/đỏ, giấy kem) và không làm đổi kích thước ảnh.

    Args:
        image:  Ảnh numpy array BGR (hoặc grayscale 2D).
        preset: "balanced" (mặc định) hoặc "high_accuracy".

    Returns:
        Ảnh cùng định dạng BGR/grayscale với chữ rõ và nền đều hơn.
    """
    preset_name = _normalize_preset(preset)
    if image is None or image.size == 0:
        return image

    # Ảnh xám: chỉ có kênh L, áp dụng trực tiếp chuỗi tăng cường.
    if image.ndim == 2:
        return _enhance_luminance(image, preset_name)

    # Chuyển sang không gian màu LAB để chỉ xử lý kênh độ sáng (L)
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    l_channel, a_channel, b_channel = cv2.split(lab)
    l_enhanced = _enhance_luminance(l_channel, preset_name)

    lab_enhanced = cv2.merge([l_enhanced, a_channel, b_channel])
    return cv2.cvtColor(lab_enhanced, cv2.COLOR_LAB2BGR)


def encode_jpeg(image: np.ndarray, quality: int = DEFAULT_JPEG_QUALITY) -> bytes:
    """
    Nén ảnh thành JPEG bytes trong bộ nhớ (không ghi file).

    Args:
        image:   Ảnh numpy array BGR.
        quality: Chất lượng JPEG (0–100).

    Returns:
        JPEG bytes.

    Raises:
        RuntimeError: Nếu encode thất bại.
    """
    success, buffer = cv2.imencode(
        ".jpg", image,
        [cv2.IMWRITE_JPEG_QUALITY, quality]
    )
    if not success:
        raise RuntimeError("encode_jpeg: cv2.imencode thất bại.")
    return buffer.tobytes()


def estimate_tokens_from_image(image_bytes: bytes, width: int = None, height: int = None) -> int:
    """
    Ước tính số token tiêu thụ khi gửi ảnh lên LLM Vision API (Claude / Gemini / GPT Vision).

    Cách tính chuẩn theo tài liệu Vision API:
        Token ảnh được tính theo diện tích điểm ảnh (pixel):
            tokens ≈ (width × height) / 750
        Ví dụ: Ảnh 640×480 ≈ 410 tokens; ảnh sau thu nhỏ 520×390 ≈ 270 tokens.

    Args:
        image_bytes: Ảnh dạng bytes (đã nén JPEG).
        width:       Chiều rộng ảnh (tự giải mã từ image_bytes nếu không truyền).
        height:      Chiều cao ảnh (tự giải mã từ image_bytes nếu không truyền).

    Returns:
        Số token ước tính theo diện tích pixel (int).
    """
    if width is None or height is None:
        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if decoded is not None:
            height, width = decoded.shape[:2]
        else:
            b64_len = len(base64.b64encode(image_bytes))
            return max(1, int(b64_len / 750))

    return max(1, int((width * height) / 750))


# ──────────────────────────────────────────────
# HÀM TỔNG HỢP — DÙNG TRONG PRODUCTION
# ──────────────────────────────────────────────

def optimize_for_llm(
    image: np.ndarray,
    max_width: int = DEFAULT_MAX_WIDTH,
    jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    preset: str = PRESET_BALANCED,
) -> dict:
    """
    Pipeline tổng hợp: nhận ảnh từ page_deskew.py, trả ra dict sẵn sàng gửi API.

    Thứ tự xử lý:
        1. Đo kích thước JPEG gốc chuẩn (Q=95) trước khi xử lý để so sánh công bằng
        2. Downscale về max_width (mặc định 520px — thu nhỏ cả ảnh 1280px lẫn 640px)
        3. Tăng cường đọc chữ: làm đều sáng + CLAHE + Unsharp Mask nhẹ
           (hoặc pipeline "high_accuracy" khi đọc chữ viết tay cần chính xác cao)
        4. Nén JPEG ở mức jpeg_quality
        5. Ước tính token theo diện tích pixel (width × height) / 750

    Preset mặc định "balanced" giữ nguyên 100% mặc định 520px / Q70 cho tương thích cũ.
    """
    preset_name = _normalize_preset(preset)

    # Kích thước JPEG gốc (Q=95) trước khi tối ưu để so sánh công bằng JPEG vs JPEG
    orig_jpeg_bytes = encode_jpeg(image, quality=95)
    original_size_kb = len(orig_jpeg_bytes) / 1024.0
    orig_h, orig_w = image.shape[:2]
    original_tokens = estimate_tokens_from_image(orig_jpeg_bytes, width=orig_w, height=orig_h)

    # Bước 1: Thu nhỏ
    img = downscale(image, max_width)

    # Bước 2: Làm đều sáng + tăng tương phản + làm sắc nét chữ
    img = enhance_contrast(img, preset=preset_name)

    # Bước 3: Nén JPEG
    image_bytes = encode_jpeg(img, jpeg_quality)

    # Bước 4: Thống kê công bằng (JPEG gốc Q95 vs JPEG đã tối ưu)
    optimized_size_kb = len(image_bytes) / 1024.0
    reduction_pct = (1.0 - optimized_size_kb / max(0.1, original_size_kb)) * 100.0
    h, w = img.shape[:2]
    estimated_tokens = estimate_tokens_from_image(image_bytes, width=w, height=h)

    return {
        "image_bytes":       image_bytes,
        "estimated_tokens":  estimated_tokens,
        "original_tokens":   original_tokens,
        "original_size_kb":  round(original_size_kb, 1),
        "optimized_size_kb": round(optimized_size_kb, 1),
        "reduction_pct":     round(reduction_pct, 1),
        "final_resolution":  (w, h),
    }
