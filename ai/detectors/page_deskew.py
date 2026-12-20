import cv2
import numpy as np


def order_points(pts):
    """
    Sắp xếp 4 tọa độ góc theo thứ tự chuẩn:
    [Top-Left, Top-Right, Bottom-Right, Bottom-Left]
    """
    points = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    center = points.mean(axis=0)
    offsets = points - center
    clockwise = points[np.argsort(np.arctan2(offsets[:, 1], offsets[:, 0]))]
    # Tổng tọa độ xác định góc bắt đầu, còn thứ tự vòng tránh chọn trùng góc
    # khi trang xoay chéo và nhiều đỉnh có cùng tổng hoặc hiệu tọa độ.
    first = np.lexsort((clockwise[:, 1], clockwise.sum(axis=1)))[0]
    return np.roll(clockwise, -int(first), axis=0)


def four_point_transform(image, pts):
    """
    Thực hiện phép biến đổi phối cảnh Perspective Transform để duỗi thẳng trang giấy
    dựa trên 4 điểm góc đã sắp xếp.
    """
    rect = order_points(pts)
    (tl, tr, br, bl) = rect

    # Tính chiều rộng lớn nhất của trang vở
    width_a = np.linalg.norm(br - bl)
    width_b = np.linalg.norm(tr - tl)
    max_w = max(int(width_a), int(width_b))

    # Tính chiều cao lớn nhất của trang vở
    height_a = np.linalg.norm(tr - br)
    height_b = np.linalg.norm(tl - bl)
    max_h = max(int(height_a), int(height_b))

    # Giới hạn kích thước tối thiểu để tránh lỗi crash
    max_w = max(max_w, 100)
    max_h = max(max_h, 100)

    # Tọa độ 4 góc đích sau khi duỗi phẳng
    dst = np.array([
        [0, 0],
        [max_w - 1, 0],
        [max_w - 1, max_h - 1],
        [0, max_h - 1]
    ], dtype="float32")

    M = cv2.getPerspectiveTransform(rect, dst)
    warped = cv2.warpPerspective(image, M, (max_w, max_h))
    return warped, (max_w, max_h)


def _max_skin_blob_ratio(skin_mask: np.ndarray, total_pixels: int) -> float:
    """Tỷ lệ diện tích cụm da liên thông lớn nhất (phân biệt mặt/đầu người với vài đầu ngón tay cầm mép vở)."""
    if total_pixels <= 0 or cv2.countNonZero(skin_mask) == 0:
        return 0.0
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(skin_mask, connectivity=8)
    if num_labels <= 1:
        return 0.0
    largest = int(np.max(stats[1:, cv2.CC_STAT_AREA]))
    return largest / float(total_pixels)


def _has_authentic_page_content(
    inner_mask: np.ndarray,
    gray: np.ndarray,
    hsv: np.ndarray,
    paper_mask: np.ndarray,
    ink_on_paper: np.ndarray,
    *,
    min_paper_ratio: float,
    min_core_ink_ratio: float = 0.004,
) -> bool:
    """
    Xác thực vùng lõi bên trong tứ giác thật sự là TRANG GIẤY CÓ CHỮ / DÒNG KẺ,
    tránh nhận nhầm bất kỳ đồ vật 4 góc nào (hộp trắng trơn, cửa tủ, khung cửa sổ,
    bảng trắng vẽ 1 khối, bàn phím laptop, màn hình/áp phích màu, rèm/màn vải mờ, tường trống).
    """
    inner_pixels = int(cv2.countNonZero(inner_mask))
    if inner_pixels < 900:
        return False

    inner_paper_pixels = int(cv2.countNonZero(cv2.bitwise_and(paper_mask, inner_mask)))
    if (inner_paper_pixels / float(inner_pixels)) < min_paper_ratio:
        return False

    # Kiểm độ sáng giấy (trung vị >= 120, phân vị sáng p80 >= 145) & độ bão hòa màu trong lõi:
    # loại màn vải/tường xám mờ (p80 ~ 135) và mảng áp phích màu rực.
    inner_bool = inner_mask > 0
    v_vals = hsv[:, :, 2][inner_bool]
    s_vals = hsv[:, :, 1][inner_bool]
    if v_vals.size == 0 or float(np.median(v_vals)) < 120.0 or float(np.percentile(v_vals, 80)) < 145.0:
        return False
    if float(np.mean(s_vals > 120)) > 0.14:
        return False

    # Kiểm độ sắc nét biên chữ thật (loại rèm/màn chống muỗi/nếp vải mờ có Laplacian ~ 6, Canny ~ 0.0009)
    ys, xs = np.where(inner_bool)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    inner_w = max(1, x1 - x0)
    inner_h = max(1, y1 - y0)
    sub_gray = gray[y0:y1, x0:x1]
    sub_mask = inner_mask[y0:y1, x0:x1] > 0
    lap_vals = cv2.Laplacian(sub_gray, cv2.CV_64F)[sub_mask]
    if lap_vals.size == 0 or float(np.var(lap_vals)) < 22.0:
        return False
    canny_sub = cv2.Canny(sub_gray, 50, 140)
    canny_edge_ratio = float(np.count_nonzero(canny_sub[sub_mask])) / float(inner_pixels)
    if canny_edge_ratio < 0.0025:
        return False

    inner_ink = cv2.bitwise_and(ink_on_paper, inner_mask)
    ink_pixels = int(cv2.countNonZero(inner_ink))
    core_ink_ratio = ink_pixels / float(inner_pixels)
    if core_ink_ratio < min_core_ink_ratio or core_ink_ratio > 0.62:
        return False

    # Phân tích cấu trúc nét mực trong lõi (đã bỏ viền ngoài 8% của vật thể):
    # - Phép mở hình thái học 11x11 xóa sạch chữ viết tay, chữ in nhỏ và dòng kẻ ô ly (nét mảnh 1..8px),
    #   nhưng GIỮ NGUYÊN các khối đặc lớn như phím bàn phím laptop, hình tròn đặc, tay nắm tủ, mảng tối.
    solid_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11))
    solid_blocks = cv2.morphologyEx(inner_ink, cv2.MORPH_OPEN, solid_kernel, iterations=1)
    solid_ratio = cv2.countNonZero(solid_blocks) / float(max(1, ink_pixels))
    if solid_ratio > 0.25:
        return False

    # Đếm số thành phần nét chữ/dòng kẻ thật (trừ phần khối đặc)
    thin_ink = cv2.bitwise_and(inner_ink, cv2.bitwise_not(solid_blocks))

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(thin_ink, connectivity=8)
    if num_labels <= 1:
        return False

    stroke_count = 0
    for idx in range(1, num_labels):
        area = int(stats[idx, cv2.CC_STAT_AREA])
        bw = int(stats[idx, cv2.CC_STAT_WIDTH])
        bh = int(stats[idx, cv2.CC_STAT_HEIGHT])
        if area < 4:
            continue
        # Loại một khung chữ thập dày đơn lẻ trải kín cả ngang lẫn dọc (vd khung cửa sổ)
        if bw >= inner_w * 0.75 and bh >= inner_h * 0.75 and num_labels <= 6:
            continue
        stroke_count += 1

    # Phải có ít nhất 4 nét chữ / dòng kẻ thật bên trong trang (loại sạch hộp trắng/cửa tủ/khung cửa sổ/bảng trống)
    return stroke_count >= 4


def detect_page_contour(image):
    """
    Phát hiện trang sách/vở bền vững trong nhiều điều kiện ánh sáng & webcam thực tế:
      - Chuẩn hoá ảnh làm việc về cạnh dài <= 640px để mọi kernel hình thái học đồng nhất
        giữa webcam 640×480, 1280×720 và ảnh điện thoại, rồi ánh xạ 4 góc về ảnh gốc HD
        trước khi cắt phẳng (four_point_transform) để giữ chữ sắc nét tối đa.
      - Chiến lược A (Paper + Ink Content Grouping): Bắt vùng giấy có chữ/số/ô ly kể cả khi
        viết bút bi xanh nhạt, bút chì mờ, đèn vàng ấm hoặc tay cầm mép vở.
      - Chiến lược B (Canny Quad + Convex Hull): Bắt tờ giấy phẳng 4 góc rõ nét.
      - Chiến lược C (Paper Blob trên nền bàn): Bắt trang giấy sáng trên bàn gỗ/tối màu ngay
        cả khi chữ thưa hoặc viền mờ.
      - Vẫn loại nghiêm ngặt tường trơn và cảnh có mặt người (wall_with_person).
    """
    if (not isinstance(image, np.ndarray) or image.size == 0 or image.ndim != 3
            or image.shape[2] != 3 or image.dtype != np.uint8):
        return None, None

    orig_h, orig_w = image.shape[:2]
    max_dim = max(orig_h, orig_w)
    scale = 640.0 / float(max_dim) if max_dim > 640 else 1.0
    if scale < 1.0:
        work = cv2.resize(
            image,
            (max(1, int(round(orig_w * scale))), max(1, int(round(orig_h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = image

    h, w = work.shape[:2]
    frame_area = h * w
    min_area = frame_area * 0.05
    max_area = frame_area * 0.98

    gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(work, cv2.COLOR_BGR2HSV)
    ycrcb = cv2.cvtColor(work, cv2.COLOR_BGR2YCrCb)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)

    # 1. Mặt nạ da người: loại trừ mặt/tay người nhưng không ăn nhầm giấy trắng/kem dưới đèn vàng ấm kể cả vùng đổ bóng
    # (giấy đèn vàng có tông vàng H >= 17, S <= 95, V >= 80 và Cr <= 145; còn da người thật thiên đỏ-cam H <= 17 hoặc Cr > 145)
    skin_hsv = cv2.inRange(hsv, np.array([0, 42, 55], dtype=np.uint8), np.array([23, 255, 255], dtype=np.uint8))
    skin_ycrcb = cv2.inRange(ycrcb, np.array([0, 138, 77], dtype=np.uint8), np.array([255, 175, 127], dtype=np.uint8))
    warm_paper_hsv = cv2.inRange(hsv, np.array([17, 0, 80], dtype=np.uint8), np.array([32, 95, 255], dtype=np.uint8))
    warm_paper_cr = cv2.inRange(ycrcb, np.array([0, 0, 0], dtype=np.uint8), np.array([255, 145, 255], dtype=np.uint8))
    warm_paper_guard = cv2.bitwise_and(warm_paper_hsv, warm_paper_cr)
    skin_mask = cv2.bitwise_and(cv2.bitwise_and(skin_hsv, skin_ycrcb), cv2.bitwise_not(warm_paper_guard))
    skin_mask = cv2.morphologyEx(skin_mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)), iterations=1)
    skin_mask = cv2.dilate(skin_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)), iterations=1)

    # 2. Mặt nạ nền giấy: yêu cầu đủ sáng (V >= 105) và bão hòa thấp (S <= 105) để loại tủ xám/laptop tối
    #    nhưng vẫn bắt tốt giấy kem dưới đèn vàng ấm và vùng giấy đổ bóng nhẹ.
    paper_mask = cv2.inRange(hsv, np.array([0, 0, 105], dtype=np.uint8), np.array([180, 105, 255], dtype=np.uint8))
    paper_mask = cv2.bitwise_and(paper_mask, cv2.bitwise_not(skin_mask))

    # 3. Mặt nạ nét chữ / ô ly / bút chì nhạt (dùng ảnh làm mượt nhẹ để triệt nhiễu hạt tường, giữ trọn nét bút)
    soft_gray = cv2.GaussianBlur(gray, (3, 3), 0)
    kernel_bh = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
    blackhat = cv2.morphologyEx(soft_gray, cv2.MORPH_BLACKHAT, kernel_bh)
    _, ink_bh = cv2.threshold(blackhat, 10, 255, cv2.THRESH_BINARY)

    # Kết hợp ngưỡng cục bộ bắt nét mảnh bút bi xanh/bút chì trên nền sáng không đều
    ink_adapt = cv2.adaptiveThreshold(
        soft_gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 21, 9
    )
    ink_adapt = cv2.morphologyEx(ink_adapt, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)), iterations=1)
    ink_mask = cv2.bitwise_or(ink_bh, ink_adapt)
    ink_mask = cv2.bitwise_and(ink_mask, cv2.bitwise_not(skin_mask))

    paper_dil = cv2.dilate(paper_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11)), iterations=1)
    ink_on_paper = cv2.bitwise_and(ink_mask, paper_dil)

    candidates = []  # list of (hull, is_strict_canny_quad)

    # Chiến lược A: Gom cụm vùng giấy có chứa nét chữ/hình vẽ (bắt nhạy khi cầm sách trên tay hoặc đèn lệch)
    ink_grouped = cv2.dilate(ink_on_paper, cv2.getStructuringElement(cv2.MORPH_RECT, (37, 37)), iterations=2)
    page_blob = cv2.bitwise_and(ink_grouped, paper_dil)
    page_blob = cv2.morphologyEx(page_blob, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (21, 21)), iterations=2)
    cnts_a, _ = cv2.findContours(page_blob, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in cnts_a:
        hull = cv2.convexHull(c)
        area = cv2.contourArea(hull)
        if min_area <= area <= max_area:
            candidates.append((hull, False))

    # Chiến lược B: Canny đa ngưỡng + Convex Hull
    for low, high in [(18, 60), (35, 110)]:
        edged = cv2.Canny(blurred, low, high)
        closed = cv2.morphologyEx(edged, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)), iterations=2)
        cnts_b, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts_b:
            hull = cv2.convexHull(c)
            area = cv2.contourArea(hull)
            if min_area <= area <= max_area:
                candidates.append((hull, True))

    # Chiến lược C: Khối giấy sáng nổi bật trên nền bàn tối/gỗ (hữu ích khi vở ít chữ hoặc biên mờ)
    paper_clean = cv2.morphologyEx(paper_mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)), iterations=1)
    paper_clean = cv2.morphologyEx(paper_clean, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)), iterations=2)
    cnts_c, _ = cv2.findContours(paper_clean, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in cnts_c:
        hull = cv2.convexHull(c)
        area = cv2.contourArea(hull)
        if min_area <= area <= max_area:
            candidates.append((hull, False))

    # Ưu tiên ứng viên có diện tích lớn nhất (cả trang sách thay vì 1 khung nhỏ)
    candidates = sorted(candidates, key=lambda item: cv2.contourArea(item[0]), reverse=True)[:16]

    best_corners = None
    for hull, is_canny in candidates:
        peri = cv2.arcLength(hull, True)
        pts = None
        exact_quad = False
        for eps in [0.02, 0.03, 0.04, 0.06]:
            approx = cv2.approxPolyDP(hull, eps * peri, True)
            if len(approx) == 4 and cv2.isContourConvex(approx):
                pts = approx.reshape(4, 2).astype("float32")
                exact_quad = True
                break
        if pts is None:
            rect = cv2.minAreaRect(hull)
            pts = np.asarray(cv2.boxPoints(rect), dtype=np.float32)

        rect_ord = order_points(pts)
        rect_ord[:, 0] = np.clip(rect_ord[:, 0], 0, w - 1)
        rect_ord[:, 1] = np.clip(rect_ord[:, 1], 0, h - 1)

        (tl, tr, br, bl) = rect_ord
        w_a = np.linalg.norm(br - bl)
        w_b = np.linalg.norm(tr - tl)
        h_a = np.linalg.norm(tr - br)
        h_b = np.linalg.norm(tl - bl)
        max_w, min_w = max(w_a, w_b), min(w_a, w_b)
        max_h, min_h = max(h_a, h_b), min(h_a, h_b)

        if min_w < 60 or min_h < 60:
            continue
        aspect = max_w / max(1.0, max_h)
        if not (0.38 <= aspect <= 2.6):
            continue
        if (max_w / max(1.0, min_w)) > 2.4 or (max_h / max(1.0, min_h)) > 2.4:
            continue

        # Đếm số góc sát mép khung hình (tờ A4 giơ gần cam có thể chạm 3-4 mép nếu có chữ thật)
        margin = 6
        touches = sum(1 for (px, py) in rect_ord if px <= margin or py <= margin or px >= (w - margin) or py >= (h - margin))

        # Kiểm tra mật độ giấy, da người & nội dung chữ THẬT trong vùng lõi (co 8% vào trong để bỏ viền hộp/khung)
        quad_mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillConvexPoly(quad_mask, np.int32(rect_ord), 255)
        quad_pixels = max(1, cv2.countNonZero(quad_mask))

        skin_in_quad_mask = cv2.bitwise_and(skin_mask, quad_mask)
        skin_in_quad = cv2.countNonZero(skin_in_quad_mask) / quad_pixels

        if skin_in_quad >= 0.14 or _max_skin_blob_ratio(skin_in_quad_mask, quad_pixels) >= 0.06:
            continue

        erode_px = max(7, int(round(min(min_w, min_h) * 0.08)))
        erode_k = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * erode_px + 1, 2 * erode_px + 1))
        inner_mask = cv2.erode(quad_mask, erode_k, iterations=1)

        # Bắt buộc phải là trang giấy thật có nét chữ / dòng kẻ sắc nét bên trong lõi (KHÔNG nhận vật 4 góc trơn/rèm mờ!)
        min_paper = 0.72 if touches >= 3 else 0.45
        min_ink = 0.008 if touches >= 3 else 0.004
        if _has_authentic_page_content(
            inner_mask,
            gray,
            hsv,
            paper_mask,
            ink_on_paper,
            min_paper_ratio=min_paper,
            min_core_ink_ratio=min_ink,
        ):
            best_corners = rect_ord
            break

    # Fallback: Trang A4/vở giơ sát camera phủ kín khung (4 cạnh ra ngoài khung), chỉ kích hoạt khi có chữ thật
    # và không có cụm da lớn (mặt/đầu người ở góc tường sáng)
    if best_corners is None:
        ix, iy = max(8, int(w * 0.08)), max(8, int(h * 0.08))
        roi_slice = (slice(iy, h - iy), slice(ix, w - ix))
        roi_pixels = max(1, (h - 2 * iy) * (w - 2 * ix))
        roi_skin_mask = skin_mask[roi_slice]
        roi_skin = cv2.countNonZero(roi_skin_mask) / roi_pixels
        roi_skin_blob = _max_skin_blob_ratio(roi_skin_mask, roi_pixels)

        my, mx = h // 2, w // 2
        quad_slices = (
            (slice(iy, my), slice(ix, mx)),
            (slice(iy, my), slice(mx, w - ix)),
            (slice(my, h - iy), slice(ix, mx)),
            (slice(my, h - iy), slice(mx, w - ix)),
        )
        max_quad_skin = max(
            cv2.countNonZero(skin_mask[sl]) / max(1, (sl[0].stop - sl[0].start) * (sl[1].stop - sl[1].start))
            for sl in quad_slices
        )

        roi_mask = np.zeros((h, w), dtype=np.uint8)
        roi_mask[roi_slice] = 255
        if (
            roi_skin < 0.08
            and roi_skin_blob < 0.06
            and max_quad_skin < 0.15
            and _has_authentic_page_content(
                roi_mask,
                gray,
                hsv,
                paper_mask,
                ink_on_paper,
                min_paper_ratio=0.72,
                min_core_ink_ratio=0.008,
            )
        ):
            ox, oy = max(4, int(w * 0.04)), max(4, int(h * 0.04))
            best_corners = np.array(
                [[ox, oy], [w - 1 - ox, oy], [w - 1 - ox, h - 1 - oy], [ox, h - 1 - oy]],
                dtype="float32",
            )

    if best_corners is not None:
        if scale < 1.0:
            best_corners = best_corners / float(scale)
            best_corners[:, 0] = np.clip(best_corners[:, 0], 0, orig_w - 1)
            best_corners[:, 1] = np.clip(best_corners[:, 1], 0, orig_h - 1)
        warped, _ = four_point_transform(image, best_corners)
        return best_corners, warped

    return None, None


def trim_outer_finger_margin(warped: np.ndarray, max_trim_ratio: float = 0.05) -> np.ndarray:
    """
    Gọt nhẹ tối đa 5% ở từng mép ngoài nếu chỉ có đầu ngón tay giữ mép vở
    nhưng phần lõi (90% giữa trang) sạch da — giúp bé dễ chụp vở hơn mà KHÔNG
    bao giờ che giấu mặt người hay bàn tay nằm giữa trang (giữ chặt Q9).
    """
    if warped is None or warped.size == 0 or warped.ndim != 3:
        return warped
    h, w = warped.shape[:2]
    if h < 120 or w < 120:
        return warped

    ratio = max(0.01, min(0.08, float(max_trim_ratio)))
    hsv = cv2.cvtColor(warped, cv2.COLOR_BGR2HSV)
    ycrcb = cv2.cvtColor(warped, cv2.COLOR_BGR2YCrCb)
    skin_hsv = cv2.inRange(hsv, np.array([0, 42, 55], dtype=np.uint8), np.array([23, 255, 255], dtype=np.uint8))
    skin_ycrcb = cv2.inRange(ycrcb, np.array([0, 138, 77], dtype=np.uint8), np.array([255, 175, 127], dtype=np.uint8))
    warm_paper_hsv = cv2.inRange(hsv, np.array([17, 0, 80], dtype=np.uint8), np.array([32, 95, 255], dtype=np.uint8))
    warm_paper_cr = cv2.inRange(ycrcb, np.array([0, 0, 0], dtype=np.uint8), np.array([255, 145, 255], dtype=np.uint8))
    warm_paper_guard = cv2.bitwise_and(warm_paper_hsv, warm_paper_cr)
    skin_mask = cv2.bitwise_and(cv2.bitwise_and(skin_hsv, skin_ycrcb), cv2.bitwise_not(warm_paper_guard))

    dy = max(4, int(round(h * ratio)))
    dx = max(4, int(round(w * ratio)))
    core = skin_mask[dy:h - dy, dx:w - dx]
    core_ratio = cv2.countNonZero(core) / max(1, core.size)
    # Nếu giữa trang đã có nhiều da (mặt/bàn tay che chữ) thì giữ nguyên để Privacy Gate chặn Q9.
    if core_ratio >= 0.06:
        return warped

    def _edge_skin(strip: np.ndarray) -> float:
        return cv2.countNonZero(strip) / max(1, strip.size)

    top = dy if _edge_skin(skin_mask[:dy, :]) >= 0.08 else 0
    bottom = dy if _edge_skin(skin_mask[h - dy:, :]) >= 0.08 else 0
    left = dx if _edge_skin(skin_mask[:, :dx]) >= 0.08 else 0
    right = dx if _edge_skin(skin_mask[:, w - dx:]) >= 0.08 else 0

    if top == 0 and bottom == 0 and left == 0 and right == 0:
        return warped
    trimmed = warped[top:h - bottom, left:w - right]
    if trimmed.shape[0] < 80 or trimmed.shape[1] < 80:
        return warped
    return trimmed.copy()
