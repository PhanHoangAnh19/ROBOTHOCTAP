"""
main_monitor.py — Màn hình giám sát tổng hợp cho Robot Học Tập (Tuần 1–5 — Cột mốc M2).

Chạy:
    python main_monitor.py              # mặc định: chạy cả Pose + Attention + Privacy Gate
    python main_monitor.py --pose       # chỉ giám sát tư thế ngồi
    python main_monitor.py --attention  # chỉ giám sát buồn ngủ + quay đầu
    python main_monitor.py --gate       # chỉ giám sát cắt trang vở + Cổng riêng tư (Privacy Gate)
    python main_monitor.py --all        # tường minh chạy toàn bộ 3 luồng (giống mặc định)
    python main_monitor.py --question "Bài 3 con chưa hiểu"   # câu hỏi của bé gửi kèm ảnh trang

Phím tắt khi chạy:
    'c' : Chụp → Cổng riêng tư → (qua) tối ưu ảnh → hỏi LLM vision chạy nền → in phản hồi + gửi log
          (chỉ chữ/số) về backend /llm-log; (bị chặn) ghi lý do chặn về backend, 0 byte ảnh ra ngoài.
          Cần GEMINI_API_KEY trong biến môi trường hoặc ai/.env; thiếu key → chế độ offline.
    'm' : Bật/Tắt chế độ [Tự động xóa/làm mờ mặt] vs [Chặn nghiêm ngặt]
    'b' : Đổi kiểu che mặt giữa [BLUR - Làm mờ Pixelate] và [BLACKOUT - Hộp đen]
    'n' : Bắt đầu phiên học mới (xoá ngữ cảnh bài cũ) — issue #21
    's' : Lưu ảnh mẫu kiểm thử vào ai/data/privacy_passed/ hoặc privacy_blocked/
    'q' : Thoát chương trình

Hỏi tiếp không cần chụp lại (issue #21): gõ câu hỏi vào terminal rồi Enter. Robot dùng lịch sử
chữ của phiên hiện tại (tối đa 5 lượt) để trả lời nối mạch. Ảnh cũ KHÔNG được giữ lại (Q10).
"""

import os
import sys
import cv2
import time
import queue
from time import monotonic
import argparse
import threading
import numpy as np

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(CURRENT_DIR)
for p in [PROJECT_ROOT, CURRENT_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

try:
    from ai.detectors.posture_math import calculate_shoulder_tilt, calculate_neck_tilt, calculate_head_desk_proxy
    from ai.detectors.face_attention import calculate_ear_single_eye, estimate_head_pose_yaw_pitch
    from ai.detectors.page_deskew import detect_page_contour
    from ai.detectors.page_stability import PageStabilityDetector
    from ai.detectors.privacy_gate import PrivacyGateDetector
    from ai.detectors.capture_retry import CaptureRetry
    from ai.audio.tts_speaker import VietnameseSpeaker, is_repeat_request, speech_text
    from ai.ui.companion_face import RobotFaceRenderer, render_privacy_xray
    from ai.prompts.teach_back import TeachBackGame
    from ai.prompts.brain_break import BrainBreakGame
    from ai.utils.family_letter import FamilyLetterBox
    from ai.feedback.care_policy import BREAK_TEXTS, CareSchedule
    from ai.analyzers.escalation import check_escalation
    from ai.analyzers.posture_tracker import PostureDebounceTracker
    from ai.analyzers.eye_state import EyeStateFilter, blink_closed
    from ai.clients.backend_client import BackendEventPublisher
    from ai.clients.llm_client import PageTutorClient
    from ai.prompts.llm_socratic import SOCRATIC_SYSTEM_PROMPT
    from ai.utils.image_optimizer import optimize_for_llm
    from ai.utils.page_signature import page_signature, pages_differ
    from ai.utils.session_gate import can_accept_followup, format_latency
    from ai.utils.runtime_settings import env_threshold
    from ai.utils.pairing_screen import draw_pairing_overlay
except ImportError:
    from detectors.posture_math import calculate_shoulder_tilt, calculate_neck_tilt, calculate_head_desk_proxy
    from detectors.face_attention import calculate_ear_single_eye, estimate_head_pose_yaw_pitch
    from detectors.page_deskew import detect_page_contour
    from detectors.page_stability import PageStabilityDetector
    from detectors.privacy_gate import PrivacyGateDetector
    from detectors.capture_retry import CaptureRetry
    from audio.tts_speaker import VietnameseSpeaker, is_repeat_request, speech_text
    from ui.companion_face import RobotFaceRenderer, render_privacy_xray
    from prompts.teach_back import TeachBackGame
    from prompts.brain_break import BrainBreakGame
    from utils.family_letter import FamilyLetterBox
    from feedback.care_policy import BREAK_TEXTS, CareSchedule
    from analyzers.escalation import check_escalation
    from analyzers.posture_tracker import PostureDebounceTracker
    from analyzers.eye_state import EyeStateFilter, blink_closed
    from clients.backend_client import BackendEventPublisher
    from clients.llm_client import PageTutorClient
    from prompts.llm_socratic import SOCRATIC_SYSTEM_PROMPT
    from utils.image_optimizer import optimize_for_llm
    from utils.page_signature import page_signature, pages_differ
    from utils.session_gate import can_accept_followup, format_latency
    from utils.runtime_settings import env_threshold
    from utils.pairing_screen import draw_pairing_overlay

PAGE_MODE = "DAY_HOC"  # Chế độ gợi mở Socratic cho bài trên trang vở
DEFAULT_PAGE_QUESTION = "Con đang làm bài trên trang vở này, cô gợi ý giúp con từng bước nhé."


# ──────────────────────────────────────────────
# KHỞI TẠO MODEL
# ──────────────────────────────────────────────

def _find_model(filename: str) -> str | None:
    candidates = [
        os.path.join(CURRENT_DIR, "models", filename),
        os.path.join(CURRENT_DIR, filename),
        os.path.join(PROJECT_ROOT, filename),
    ]
    return next((p for p in candidates if os.path.exists(p)), None)


def _load_pose_detector():
    model_path = _find_model("pose_landmarker_lite.task")
    if not model_path:
        print("❌ Không tìm thấy pose_landmarker_lite.task!")
        return None
    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=model_path),
        running_mode=vision.RunningMode.IMAGE,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
        num_poses=1,
    )
    return vision.PoseLandmarker.create_from_options(options)


def _load_face_detector():
    model_path = _find_model("face_landmarker.task")
    if not model_path:
        print("❌ Không tìm thấy face_landmarker.task!")
        return None
    options = vision.FaceLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=model_path),
        running_mode=vision.RunningMode.IMAGE,
        num_faces=2,
        output_face_blendshapes=True,
        min_face_detection_confidence=0.35,
        min_face_presence_confidence=0.35,
    )
    return vision.FaceLandmarker.create_from_options(options)


# ──────────────────────────────────────────────
# XỬ LÝ TỪNG FRAME (CÓ CACHE TỐI ƯU FPS)
# ──────────────────────────────────────────────

def _landmark_input(frame):
    h, w = frame.shape[:2]
    if w > 640:
        frame = cv2.resize(frame, (640, max(1, round(h * 640 / w))), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)


def _center_page_candidate(frame):
    """Chỉ xét vùng giữa khi người dùng chủ động chụp và không tìm thấy cạnh giấy."""
    h, w = frame.shape[:2]
    ix, iy = round(w * 0.07), round(h * 0.07)
    crop = frame[iy:h - iy, ix:w - ix]
    if min(crop.shape[:2]) < 64:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    if gray.shape[1] > 640:
        gray = cv2.resize(gray, (640, max(1, round(gray.shape[0] * 640 / gray.shape[1]))),
                          interpolation=cv2.INTER_AREA)
    if np.count_nonzero(gray >= 100) < 0.55 * gray.size:
        return None
    ink = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, np.ones((15, 15), np.uint8))
    if np.count_nonzero(ink >= 18) < 0.006 * gray.size:
        return None
    return crop


LEFT_EYE_INDICES  = [33, 160, 158, 133, 153, 144]
RIGHT_EYE_INDICES = [362, 385, 387, 263, 373, 380]


def _process_pose(frame, h, w, detector, tracker, publisher, run_inference: bool, pose_cache: dict, speaker, announce,
                  min_visibility=0.5, max_neck_angle=25.0, max_shoulder_angle=10.0):
    """Phát hiện tư thế ngồi (chạy inference xen kẽ để giữ FPS cao 15-20 FPS)."""
    if run_inference:
        pose_cache["result"] = detector.detect(_landmark_input(frame))

    result = pose_cache.get("result")
    is_bad, reasons, neck_angle, shoulder_angle = False, [], 0.0, 0.0

    lm = result.pose_landmarks[0] if result and result.pose_landmarks else None
    landmarks_visible = lm is not None and all(
        lm[i].visibility >= min_visibility for i in (0, 11, 12)
    ) and max(lm[7].visibility, lm[8].visibility) >= min_visibility
    if landmarks_visible:
        nose           = (int(lm[0].x * w),  int(lm[0].y * h))
        left_ear       = (int(lm[7].x * w),  int(lm[7].y * h))
        right_ear      = (int(lm[8].x * w),  int(lm[8].y * h))
        left_shoulder  = (int(lm[11].x * w), int(lm[11].y * h))
        right_shoulder = (int(lm[12].x * w), int(lm[12].y * h))

        chosen_ear      = left_ear      if lm[7].visibility >= lm[8].visibility else right_ear
        chosen_shoulder = left_shoulder if lm[7].visibility >= lm[8].visibility else right_shoulder

        neck_angle     = calculate_neck_tilt(chosen_ear, chosen_shoulder)
        shoulder_angle = calculate_shoulder_tilt(left_shoulder, right_shoulder)
        too_close, _   = calculate_head_desk_proxy(nose, left_shoulder, right_shoulder, h, w)

        if neck_angle > max_neck_angle:
            is_bad = True
            reasons.append(f"Gap co ({neck_angle:.1f}°>{max_neck_angle:g}°)")
        if shoulder_angle > max_shoulder_angle:
            is_bad = True
            reasons.append(f"Lech vai ({shoulder_angle:.1f}°>{max_shoulder_angle:g}°)")
        if too_close:
            is_bad = True
            reasons.append("Cui sat ban")

        cv2.line(frame, left_shoulder, right_shoulder, (255, 200, 0), 2)
        cv2.line(frame, chosen_ear, chosen_shoulder, (0, 255, 255), 2)
        cv2.circle(frame, chosen_ear, 5, (0, 0, 255), -1)
        cv2.circle(frame, chosen_shoulder, 5, (0, 255, 0), -1)

    track_info = tracker.update(is_bad, reasons)
    if not landmarks_visible:
        track_info = {**track_info, "state": "NO_POSE", "alert": False}

    if track_info.get("alert"):

        publisher.send_posture_alert(reasons, track_info["bad_duration"],
                                     {"neck": neck_angle, "shoulder": shoulder_angle})
        announce(215, "CANH BAO: NGOI THANG LUNG!", track_info["message"], reminder="posture")

    state_color = (0, 255, 0) if track_info["state"] == "GOOD" else \
                  (0, 0, 255) if track_info["state"] == "ALERT_TRIGGERED" else (0, 165, 255)
    pose_hud = (f"[POSE] Neck:{neck_angle:.1f}  Shoulder:{shoulder_angle:.1f}"
                if landmarks_visible else "[POSE] Khong du moc tu the")
    cv2.putText(frame, pose_hud,
                (20, 55), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (200, 255, 200), 2)
    cv2.putText(frame, f"[POSE] State:{track_info['state']} Bad:{track_info['bad_duration']:.1f}s",
                (20, 78), cv2.FONT_HERSHEY_SIMPLEX, 0.52, state_color, 2)

    return neck_angle, shoulder_angle, track_info


def _process_attention(frame, h, w, detector, publisher,
                       drowsy_tracker: PostureDebounceTracker,
                       distract_tracker: PostureDebounceTracker,
                       run_inference: bool, face_cache: dict, speaker, announce, min_ear=0.20,
                       no_face_seconds=10.0):
    """
    Phát hiện nhắm mắt + quay đầu sử dụng PostureDebounceTracker riêng biệt
    với thời gian chờ cooldown 120s (2 phút) đồng bộ với phần tư thế ngồi.
    """
    if run_inference:
        face_cache["result"] = detector.detect(_landmark_input(frame))

    result = face_cache.get("result")
    has_face = bool(result and result.face_landmarks)
    status_ear = "Khong thay mat"
    status_yaw = "Khong thay mat"

    looking_away = False
    avg_ear = 0.0
    yaw_ratio = 0.0

    if has_face:
        lm     = result.face_landmarks[0]
        pts_2d = [(l.x * w, l.y * h) for l in lm]

        ear_left  = calculate_ear_single_eye([pts_2d[i] for i in LEFT_EYE_INDICES])
        ear_right = calculate_ear_single_eye([pts_2d[i] for i in RIGHT_EYE_INDICES])
        avg_ear   = (ear_left + ear_right) / 2.0

        yaw_ratio, looking_away = estimate_head_pose_yaw_pitch(pts_2d)

    eye_filter = face_cache.get("eye_filter")
    if eye_filter is None:
        eye_filter = face_cache["eye_filter"] = EyeStateFilter(enter=min_ear, exit=min(1, min_ear + 0.05))
    now = monotonic()
    # Quay đầu làm EAR không đáng tin; dùng cả hai mắt để tránh báo do một mắt khuất.
    eyes_measurable = has_face and not looking_away
    if has_face and looking_away:
        eye_filter.update(now, True, eye_filter.exit)
        eye_filter.smooth = None
        eye_filter.drowsy = False
        is_drowsy, filtered_ear = False, None
        status_ear = "Khong do mat khi quay dau"
    else:
        ear = max(ear_left, ear_right) if eyes_measurable else 0.0
        blink = blink_closed(getattr(result, "face_blendshapes", None)) if eyes_measurable else None
        is_drowsy, filtered_ear = eye_filter.update(now, has_face, ear, blink=blink)

    # Mất mốc ngắn: giữ bộ đếm nhưng chỉ cảnh báo khi một mẫu nhìn thấy mắt xác nhận.
    if has_face or is_drowsy is None:
        reasons = [f"Nham mat (EAR:{filtered_ear:.2f})"] if is_drowsy else []
        drowsy_info = drowsy_tracker.update(bool(is_drowsy), reasons)
        if eyes_measurable:
            eye_label = "NHAM MAT" if is_drowsy else "Mo mat"
            status_ear = (f"{eye_label} ({drowsy_info['bad_duration']:.1f}s | "
                          f"EAR:{avg_ear:.2f} | {drowsy_info['state']})")
        if eyes_measurable and drowsy_info.get("alert"):
            announce(250, "CANH BAO: BUON NGU!", f"Nhắm mắt liên tục {drowsy_info['bad_duration']:.1f}s", reminder="drowsy")

            publisher.send_attention_alert("DROWSY", f"Nhắm mắt liên tục {drowsy_info['bad_duration']:.1f}s")

    if not has_face and eye_filter.should_warn_no_face(
            now, threshold=no_face_seconds, cooldown=drowsy_tracker.cooldown):
        message = "Cô chưa thấy mặt con nè. Con nhìn về phía camera một xíu nha."
        announce(320, "CANH BAO: KHONG THAY MAT!", message, reminder="no_face")


    # 2. Cập nhật bộ đếm Debounce + Cooldown 120s cho Quay đầu (DISTRACTED)
    distract_info = distract_tracker.update(looking_away, [f"Quay dau (Yaw:{yaw_ratio:.2f})"] if looking_away else [])
    if looking_away:
        status_yaw = f"QUAY DAU ({distract_info['bad_duration']:.1f}s | {distract_info['state']})"
    elif has_face:
        status_yaw = f"Nhin thang (Yaw:{yaw_ratio:.2f} | {distract_info['state']})"

    if distract_info.get("alert"):
        announce(285, "CANH BAO: MAT TAP TRUNG!", f"Quay đầu liên tục {distract_info['bad_duration']:.1f}s", reminder="away")

        publisher.send_attention_alert("DISTRACTED", f"Quay đầu mất tập trung liên tục {distract_info['bad_duration']:.1f}s")

    cv2.putText(frame, f"[ATTN] Eye: {status_ear}",
                (20, 103), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 255, 0) if has_face else (0, 255, 255), 2)
    cv2.putText(frame, f"[ATTN] Head: {status_yaw}",
                (20, 126), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (255, 200, 0) if has_face else (0, 255, 255), 2)


def _draw_monitor_alerts(frame, alerts, now):
    for y, (title, expires_at) in alerts.items():
        if now < expires_at:
            cv2.rectangle(frame, (12, y - 23), (frame.shape[1] - 12, y + 7), (20, 20, 20), -1)
            cv2.putText(frame, title, (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (80, 180, 255), 2)


def _process_page_and_gate(frame, raw_frame, h, w, stability_detector, last_gate_result: dict,
                           auto_anonymize: bool, anonymize_mode: str,
                           run_page_detect: bool, page_cache: dict):
    """
    Phát hiện 4 góc trang sách/vở (Deskew), kiểm tra độ ổn định (Stability)
    và hiển thị trạng thái Cổng riêng tư (Privacy Gate).
    """
    if run_page_detect:
        corners, warped = detect_page_contour(raw_frame)
        stability = stability_detector.check_stability(corners, warped)
        page_cache["corners"] = corners
        page_cache["warped"] = warped
        page_cache["stability"] = stability
    else:
        corners = page_cache.get("corners")
        warped = page_cache.get("warped")
        stability = page_cache.get("stability") or stability_detector.check_stability(None, None)

    if corners is not None:
        corners_int = np.int32(corners)
        border_color = (0, 255, 0) if stability["is_stable"] else (0, 165, 255)
        cv2.polylines(frame, [corners_int], True, border_color, 2)
        for i, pt in enumerate(corners_int):
            cv2.circle(frame, tuple(pt), 5, (0, 0, 255), -1)
            cv2.putText(frame, str(i + 1), (pt[0] - 8, pt[1] - 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)

    gate_color = (255, 200, 0) if last_gate_result["status_code"] == "PASSED_AUTO_ANONYMIZED" else \
                 (0, 255, 0) if last_gate_result["is_safe"] else (0, 100, 255)

    page_str = (f"Trang vo: {stability['status_msg']} | Bam c" if corners is not None
                else "Dat vo o giua - bam c de chup")
    gate_str = f"[GATE] {last_gate_result['status']} | Auto-Blur:{'ON' if auto_anonymize else 'OFF'} ({anonymize_mode.upper()})"

    cv2.putText(frame, f"[PAGE] {page_str}",
                (20, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 255, 255), 2)
    cv2.putText(frame, gate_str,
                (20, 173), cv2.FONT_HERSHEY_SIMPLEX, 0.50, gate_color, 2)
    cv2.putText(frame, "Phim 'c': Quet Gate & Xoa Mat | 'm': Auto-Blur | 'b': Blur/Black | 's': Luu",
                (15, h - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (200, 255, 255), 1)

    return corners, warped, stability


def _show_gate_subwindow(privacy_gate, source_img, gate_res, subwindow_positioned_ref: list):
    """Hiển thị cửa sổ phụ Cổng riêng tư bên phải màn hình, đảm bảo mặt đã được làm mờ 100%."""
    if source_img is None:
        return
    win_name = "Trang Vo & Cong Rieng Tu (Deskew + Privacy Gate)"
    # draw_hud tự động lấy sanitized_image (đã làm mờ mặt) để hiển thị
    hud_img = privacy_gate.draw_hud(source_img, gate_res)
    if not subwindow_positioned_ref[0]:
        cv2.namedWindow(win_name, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
        cv2.resizeWindow(win_name, 800, 600)
    cv2.imshow(win_name, hud_img)
    if not subwindow_positioned_ref[0]:
        try:
            cv2.moveWindow(win_name, 40, 60)
        except Exception:
            pass
        subwindow_positioned_ref[0] = True


def _report_llm_turn(publisher, tutor, question: str, res: dict, total_ms: int):
    """In phản hồi và gửi log chữ/số về backend — dùng chung cho lượt chụp trang và lượt hỏi tiếp."""
    # Ghi log đúng phiên đã hỏi, không phải phiên hiện tại nếu người dùng đổi phiên giữa chừng (#21).
    session_id = res.get("session_id") or tutor.session_id
    turns = res.get("session_turns", tutor.turns)
    print("\n" + "─" * 60)
    print(f"🤖 PHẢN HỒI LLM [{res['status']}] — {total_ms / 1000:.1f}s"
          + (f" (LLM {format_latency(res.get('llm_latency_ms'))})" if res.get("llm_latency_ms") else ""))
    print(f"   Phiên: {session_id} · {turns} lượt")
    print(f"   Token: vào {res['input_tokens']} (ảnh {res['image_tokens']}) | ra {res['output_tokens']}")
    print(f"   {res['answer']}")
    if res["status"] == "ok" and res.get("committed") is False:
        print("   ⚠️ Phiên đã đổi trong lúc chờ LLM — lượt của phiên cũ KHÔNG được ghi vào phiên mới.")
    logged = publisher.send_llm_log(PAGE_MODE, question, res, total_ms if res["status"] == "ok" else None,
                                    session_id=session_id)
    print(f"   📝 Log LLM gửi backend: {'OK' if logged else 'thất bại (backend tắt?)'}")
    print("─" * 60 + "\n")


def _ask_llm_in_background(tutor, publisher, image_jpeg: bytes, est_tokens: int,
                           question: str, t_capture: float, llm_state: dict, speaker=None):
    """
    Chạy trong luồng nền để camera + cảnh báo tư thế không bị đứng khi chờ LLM (D3).
    Ảnh chỉ tồn tại trong RAM của luồng này và được giải phóng khi hàm kết thúc (Q10).
    """
    res = tutor.ask_page(image_jpeg, question, est_tokens)
    del image_jpeg
    # Q8: độ trễ tính từ lúc bấm chụp tới lúc có phản hồi (gồm cổng + tối ưu + LLM)
    total_ms = round((time.perf_counter() - t_capture) * 1000)
    if speaker is not None and res["status"] == "ok" and res.get("committed") is not False:
        speaker.say(speech_text(res["answer"]), allow_cloud=True)
    llm_state.update(busy=False, status=res["status"], latency_ms=total_ms)
    _report_llm_turn(publisher, tutor, question, res, total_ms)


def _ask_followup_in_background(tutor, publisher, question: str, t_start: float, llm_state: dict, speaker=None):
    """Lượt hỏi tiếp bằng chữ trong cùng phiên — không chụp lại, không gửi ảnh (issue #21)."""
    res = tutor.ask_followup(question)
    total_ms = round((time.perf_counter() - t_start) * 1000)
    if speaker is not None and res["status"] == "ok" and res.get("committed") is not False:
        speaker.say(speech_text(res["answer"]), allow_cloud=True)
    llm_state.update(busy=False, status=res["status"], latency_ms=total_ms)
    _report_llm_turn(publisher, tutor, question, res, total_ms)


def _start_followup(question: str, tutor, publisher, speaker, llm_state: dict) -> None:
    """
    Một câu bé gõ trong terminal: kiểm tra dấu hiệu cần người lớn hỗ trợ TRƯỚC,
    nếu không thì mới hỏi tiếp LLM. Gọi hàm này ở luồng chính cho gọn.
    """
    if check_escalation(question)["needs_escalation"]:
        # Không in nguyên văn câu của bé và không gửi đi đâu — chỉ báo hiệu cần người lớn (#18).
        message = "Cô đang nghe con. Con có thể kể với ba mẹ hoặc thầy cô mà con tin để được giúp nha."
        print("\n💬 Câu bé vừa nói cần người lớn hỗ trợ (nội dung được ẩn để bảo vệ riêng tư).")
        print(message)
        speaker.say(message)
        llm_state.update(busy=True, status="")
        threading.Thread(target=_send_escalation_in_background,
                         args=(publisher, llm_state), daemon=True).start()
        return
    print(f"\n💬 Hỏi tiếp (không chụp lại): {question}")
    llm_state.update(busy=True, status="")
    threading.Thread(target=_ask_followup_in_background,
                     args=(tutor, publisher, question, time.perf_counter(), llm_state, speaker), daemon=True).start()


def _send_escalation_in_background(publisher, llm_state):
    try:
        delivered = publisher.send_escalation()
        print("Cờ hỗ trợ đã gửi." if delivered else "Chưa gửi được cờ hỗ trợ (hoặc đang cooldown).")
    finally:
        llm_state.update(busy=False)


# ──────────────────────────────────────────────
# VÒNG LẶP CHÍNH
# ──────────────────────────────────────────────

def run_monitor(enable_pose: bool, enable_attention: bool, enable_gate: bool = True, save_samples: bool = False,
                page_question: str = DEFAULT_PAGE_QUESTION, capture_retries: int = 3,
                enable_tts: bool = True):
    mode_label = []
    if enable_pose:      mode_label.append("POSE")
    if enable_attention: mode_label.append("ATTENTION")
    if enable_gate:      mode_label.append("PRIVACY_GATE")

    print("=" * 68)
    print(f"🚀 ROBOT HỌC TẬP — MONITOR TỔNG HỢP v3.2 (MỐC M2) [{' + '.join(mode_label)}]")
    print("=" * 68)

    # Khởi tạo model cần thiết (Chia sẻ chung face_detector & pose_detector để không tốn gấp đôi RAM/CPU)
    pose_detector = _load_pose_detector() if (enable_pose or enable_gate) else None
    face_detector = _load_face_detector() if (enable_attention or enable_gate) else None
    privacy_gate  = PrivacyGateDetector(
        max_skin_ratio=0.08, max_cluster_ratio=0.05,
        shared_face_detector=face_detector, shared_pose_detector=pose_detector
    ) if enable_gate else None
    stability_det = PageStabilityDetector(required_duration=1.0, movement_threshold=18.0, max_hand_coverage=0.15) if enable_gate else None

    if enable_pose and pose_detector is None:
        return
    if enable_attention and face_detector is None:
        return

    # Đọc ngưỡng cảnh báo từ API /api/v1/settings của BE (fallback an toàn: 10s, 120s, 3s)
    publisher = BackendEventPublisher()
    publisher.start_heartbeat()
    cfg = publisher.fetch_settings(default_bad_threshold=10.0, default_cooldown=120.0, default_debounce=3.0)
    bad_thresh = cfg["posture_bad_threshold_seconds"]
    cooldown_sec = cfg["reminder_cooldown_seconds"]
    attn_debounce = cfg["debounce_seconds"]
    print(f"⚙️  Ngưỡng cấu hình ({cfg['source']}): Tư thế sai={bad_thresh:.0f}s | Tập trung={attn_debounce:.0f}s | Cooldown={cooldown_sec:.0f}s")

    tutor = PageTutorClient(SOCRATIC_SYSTEM_PROMPT) if enable_gate else None
    llm_state = {"busy": False, "status": "", "latency_ms": None}
    if tutor:
        print(f"🤖 LLM vision: {tutor.model if tutor.configured else 'CHƯA CÓ GEMINI_API_KEY → chế độ offline'}")

    # Mỗi luồng cảnh báo dùng PostureDebounceTracker riêng với Cooldown 120s đồng bộ
    tracker          = PostureDebounceTracker(bad_duration_threshold=bad_thresh, cooldown_seconds=cooldown_sec)
    drowsy_tracker   = PostureDebounceTracker(bad_duration_threshold=attn_debounce, cooldown_seconds=cooldown_sec)
    distract_seconds = env_threshold("AI_DISTRACT_SECONDS", 12.0, 3.0, 60.0)
    no_face_seconds = env_threshold("AI_NO_FACE_SECONDS", 20.0, 5.0, 120.0)
    distract_tracker = PostureDebounceTracker(
        bad_duration_threshold=max(distract_seconds, attn_debounce), cooldown_seconds=cooldown_sec,
    )

    passed_dir  = os.path.join(CURRENT_DIR, "data", "privacy_passed")
    blocked_dir = os.path.join(CURRENT_DIR, "data", "privacy_blocked")
    if enable_gate and save_samples:
        os.makedirs(passed_dir, exist_ok=True)
        os.makedirs(blocked_dir, exist_ok=True)

    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("⚠️ Không mở được webcam!")
        return

    try:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    except (AttributeError, cv2.error):
        pass  # Một số camera/backend chỉ cho dùng độ phân giải mặc định.

    speaker = VietnameseSpeaker(enabled=enable_tts)
    pose_thresholds = (
        env_threshold("AI_POSE_MIN_VISIBILITY", 0.5, 0, 1),
        env_threshold("AI_POSE_MAX_NECK_ANGLE", 25.0, 0, 90),
        env_threshold("AI_POSE_MAX_SHOULDER_ANGLE", 10.0, 0, 90),
    )
    min_ear = env_threshold("AI_ATTENTION_MIN_EAR", 0.20, 0, 1)
    capture = None
    capture_started = 0.0
    capture_result = None
    alerts = {}

    next_notification_at = 0.0
    quiet_after_activity_until = 0.0

    def announce(y, title, detail, *, reminder=None):
        nonlocal next_notification_at
        now = monotonic()
        if reminder is not None:
            if (now < max(next_notification_at, quiet_after_activity_until)
                    or speaker.quiet_seconds_remaining()
                    or capture is not None or llm_state["busy"] or teach_back.round_open or brain_break.round_open
                    or care_chat or now < max(break_until, care_mood_until)
                    or not speaker.is_idle()):
                return
            next_notification_at = now + 30
            speaker.say_reminder(reminder)
        alerts[y] = (title, now + 4.0)
        print(f"[{title}] {detail}", flush=True)

    prev_time      = time.time()
    smoothed_fps   = 0.0
    frame_idx      = 0

    pose_cache = {"result": None}
    face_cache = {"result": None}
    page_cache = {"corners": None, "warped": None, "stability": None}

    auto_anonymize = True
    anonymize_mode = "blur"
    saved_count    = 0
    subwin_moved   = [False]
    last_captured_target = None
    last_capture_is_page = False
    last_page_signature = None  # dấu vân tay trang vừa hỏi — đổi trang thì mở phiên mới (#21)
    last_gate_res  = {
        "is_safe": True,
        "status": "SAN_SANG",
        "status_code": "READY",
        "reason": "Nhan 'c' hoac giu yen vo 1s de quet Cong rieng tu",
        "faces_count": 0,
        "face_boxes": [],
        "skin_ratio": 0.0,
        "max_cluster_ratio": 0.0,
        "skin_clusters": [],
        "blur_score": 0.0,
        "is_blurry": False,
        "sanitized_image": None,
    }
    last_auto_gate_time = 0.0

    print("✅ Camera sẵn sàng.")
    if enable_gate:
        print("👉 Phím tắt Cổng riêng tư (Privacy Gate):")
        print("   - Phím 'c': Chụp & kiểm duyệt qua Privacy Gate (Tự động làm mờ mặt + Tối ưu Token)")
        print("   - Phím 'n': Bắt đầu phiên học mới (xoá ngữ cảnh bài cũ) — issue #21")
        print("   - Phím 'm': Bật/Tắt chế độ Tự động xóa/làm mờ mặt (Auto-Anonymize)")
        print("   - Phím 'b': Đổi kiểu che mặt BLUR (Làm mờ Pixelate) / BLACKOUT (Hộp đen)")
        if save_samples:
            print("   - Phím 's': Lưu ảnh mẫu đã kiểm duyệt (--save-samples đang BẬT)")
        else:
            print("   - [Q10] Chế độ mặc định 0 byte ảnh ghi ra đĩa (thêm --save-samples nếu cần lưu mẫu)")
    print("   - Phím 'f': Mở/tắt mặt robot.")
    print("   - Phím 'l': Nghe thư ba mẹ trên loa.")
    print("   - Phím 'p': Nghe cô đọc lại câu vừa phát.")
    print("   - Phím 'r': Bắt đầu nghỉ 3 phút.")
    if enable_gate:
        print("   - Phím 'x': Mở/tắt bảng Cổng riêng tư của lần chụp gần nhất.")
    print("   - Phím 'z': Bật/tắt 5 phút yên lặng cho lời nhắc tự động.")
    print("   - Phím 'q': Thoát chương trình.")

    # Hỏi tiếp không cần chụp lại: đọc câu bé gõ trong terminal ở luồng nền, xử lý ở luồng chính.
    followup_queue: queue.Queue[tuple[str, str]] = queue.Queue()
    care_chat = False
    care_chat_turns = 0
    brain_break = BrainBreakGame()

    def _stdin_reader():
        try:
            for line in sys.stdin:
                text = line.strip()
                if not text:
                    continue
                if text in ("q", "quit", "exit"):
                    break
                mode = "care" if care_chat else "quiz" if brain_break.round_open else "study"
                followup_queue.put((text, mode))
        except Exception:
            return

    has_terminal_input = tutor is not None and sys.stdin is not None and sys.stdin.isatty()
    if has_terminal_input:
        threading.Thread(target=_stdin_reader, daemon=True).start()
        print("💬 Gõ câu hỏi rồi Enter để hỏi tiếp mà KHÔNG cần chụp lại (cùng phiên học, #21).")

    if has_terminal_input:
        print("   - Phím 'g': Chơi Bé làm thầy, trả lời bằng terminal.")
        print("   - Phím 't': Mở hoặc đóng chế độ tâm sự bằng chữ.")
        print("   - Phím 'v': Chơi đố vui giải lao hoặc xem đáp án.")
    teach_back = TeachBackGame()
    letter_box = FamilyLetterBox()
    care_schedule = CareSchedule()
    care_mood = ""
    care_mood_until = 0.0
    break_until = 0.0
    next_care_after_manual_break = 0.0

    def play_care_event(event, now):
        nonlocal care_mood, care_mood_until, break_until
        care_mood = event["mood"]
        care_mood_until = now + 8.0
        if event["kind"] == "break":
            break_until = now + 180.0
        if enable_tts:
            speaker.say(event["text"], allow_cloud=True)
    next_letter_check = 0.0
    letter_visible_until = 0.0
    teach_mood = ""
    teach_mood_until = 0.0
    face_renderer = RobotFaceRenderer()
    show_face = show_xray = False
    xray_source = xray_result = None
    next_face_frame = 0.0
    bad_posture_visible = False
    praise_until = 0.0
    while cap.isOpened():
        ok, frame = cap.read()
        if not ok:
            break

        if brain_break.round_open and monotonic() >= break_until:
            brain_break.end_round()
        if (capture is not None or llm_state["busy"] or teach_back.round_open
                or brain_break.round_open or care_chat):
            quiet_after_activity_until = monotonic() + 10.0

        frame_idx += 1
        raw_frame = frame.copy()
        h, w = frame.shape[:2]
        now  = time.time()
        dt   = now - prev_time
        prev_time = now

        if dt > 0:
            fps = 1.0 / dt
            smoothed_fps = fps if smoothed_fps == 0.0 else (0.85 * smoothed_fps + 0.15 * fps)

        # Chạy xen kẽ Pose (frame chẵn) và Attention (frame lẻ) khi bật cả 2 để FPS tăng gấp đôi (15-22 FPS)
        both_heavy = enable_pose and enable_attention
        run_pose_inf = True if not both_heavy else (frame_idx % 2 == 0)
        run_attn_inf = True if not both_heavy else (frame_idx % 2 == 1)
        run_page_inf = capture is not None or frame_idx % 2 == 0

        if enable_pose:
            _, _, posture = _process_pose(frame, h, w, pose_detector, tracker, publisher,
                                          run_pose_inf, pose_cache, speaker, announce, *pose_thresholds)
            if run_pose_inf:
                if posture["state"] == "NO_POSE":
                    bad_posture_visible = False
                elif posture["state"] != "GOOD":
                    bad_posture_visible = True
                    speaker.observe_posture(False)
                elif bad_posture_visible:
                    if speaker.observe_posture(True):
                        praise_until = monotonic() + 3.0
                    bad_posture_visible = False

        if enable_attention:
            _process_attention(frame, h, w, face_detector, publisher,
                               drowsy_tracker, distract_tracker, run_attn_inf, face_cache, speaker, announce, min_ear,
                               no_face_seconds)

        warped = None
        if enable_gate:
            corners, warped, stability = _process_page_and_gate(
                frame, raw_frame, h, w, stability_det, last_gate_res,
                auto_anonymize, anonymize_mode, run_page_inf, page_cache
            )
            # Tự động quét Cổng riêng tư khi trang vở thật đứng yên đủ 1.0s (cooldown 2.0s)
            if capture is None and stability["is_stable"] and warped is not None and now - last_auto_gate_time > 2.0:
                last_auto_gate_time = now
                last_gate_res = privacy_gate.evaluate_image(
                    warped, auto_anonymize=auto_anonymize, anonymize_mode=anonymize_mode
                )

        cv2.putText(frame, f"FPS: {smoothed_fps:.1f}  Mode: {'+'.join(mode_label)}",
                    (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (255, 255, 255), 2)
        if tutor and (llm_state["busy"] or llm_state["status"]):
            if llm_state["busy"]:
                llm_text = "AI: dang doc trang vo..."
            else:
                llm_text = (f"AI: {llm_state['status']} ({format_latency(llm_state.get('latency_ms'))})"
                            " - xem console")
            cv2.putText(frame, llm_text, (20, 196), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
            cv2.putText(frame, f"Phien: {tutor.session_id} ({tutor.turns} luot)", (20, 222),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)

        quiet_remaining = speaker.quiet_seconds_remaining()
        if quiet_remaining:
            minutes, seconds = divmod(quiet_remaining, 60)
            cv2.putText(frame, f"Yen lang {minutes:02d}:{seconds:02d} [z]",
                        (20, max(25, h - 40)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.55, (255, 225, 140), 2)
        if monotonic() < praise_until and not quiet_remaining:
            cv2.putText(frame, "Con tu chinh lai tu the roi!",
                        (20, max(25, h - 40)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.55, (100, 235, 100), 2)
        visual_now = monotonic()
        care_busy = (capture is not None or llm_state["busy"] or teach_back.round_open
                     or care_chat or brain_break.round_open or not followup_queue.empty() or not speaker.is_idle()
                     or visual_now < max(quiet_after_activity_until, break_until))
        event = care_schedule.update(
            visual_now,
            busy=care_busy or visual_now < next_care_after_manual_break,
            snoozed=bool(quiet_remaining),
        )
        if event:
            play_care_event(event, visual_now)
        if visual_now >= next_letter_check:
            letter_box.peek()
            next_letter_check = visual_now + 5.0
        _draw_monitor_alerts(frame, alerts, visual_now)
        if show_face and visual_now >= next_face_frame:
            visual_nudge = any(expiry > visual_now for _, expiry in alerts.values())
            mood = ("snooze" if quiet_remaining else "thinking" if llm_state["busy"] else
                    "care" if care_chat else care_mood if visual_now < care_mood_until else
                    "break" if visual_now < break_until else "praise" if visual_now < praise_until else
                    "nudge" if visual_nudge else
                    teach_mood if visual_now < teach_mood_until else
                    "letter" if letter_box.pending or visual_now < letter_visible_until else "idle")
            cv2.imshow("Mat Robot", face_renderer.render(
                mood=mood, now=visual_now, snooze_seconds=quiet_remaining,
                visual_nudge=visual_nudge,
            ))
            next_face_frame = visual_now + 1.0 / 6.0
        # Robot chưa ghép với bé nào -> hiện mã QR ghép trên màn hình (tự biến mất khi đã nhận token)
        pairing = getattr(publisher, "pairing_screen", None)
        if isinstance(pairing, dict):
            draw_pairing_overlay(frame, pairing)

        cv2.imshow("Robot Hoc Tap - Monitor", frame)
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        elif key == ord('p'):
            if capture is None and not llm_state["busy"] and not care_chat:
                if not speaker.repeat_last():
                    print("Cô chưa có câu nào để đọc lại.")
        elif key == ord('r'):
            if not care_busy and not quiet_remaining:
                now = monotonic()
                play_care_event({"kind": "break", "mood": "break", "text": BREAK_TEXTS[0]}, now)
                next_care_after_manual_break = now + 600.0
        elif key == ord('l'):
            if capture is None and not llm_state["busy"] and speaker.is_idle() and not care_chat and not brain_break.round_open:
                letter = letter_box.peek()
                if letter and enable_tts and speaker.say(f"Cô có lời nhắn của ba mẹ gửi cho con nè. {letter}"):
                    letter_box.ack()
                    letter_visible_until = monotonic() + 6.0
                elif letter:
                    print("Có thư ba mẹ. Bật loa rồi nhấn l để nghe.")
                else:
                    print("Hiện chưa có thư mới.")
        elif key == ord('f'):
            show_face = not show_face
            if not show_face:
                cv2.destroyWindow("Mat Robot")
        elif enable_gate and key == ord('x'):
            show_xray = not show_xray
            if show_xray:
                cv2.imshow("Privacy X-Ray", render_privacy_xray(
                    xray_source, xray_result, saved_count, "Preview local, khong gui payload",
                ))
            else:
                cv2.destroyWindow("Privacy X-Ray")
        elif has_terminal_input and key == ord('v') and not care_chat:
            if brain_break.round_open:
                quiz = brain_break.give_up()
                print(quiz["reply"])
                speaker.say(quiz["reply"], allow_cloud=True)
            elif (capture is None and not llm_state["busy"] and not teach_back.round_open
                  and followup_queue.empty() and not quiet_remaining):
                quiz = brain_break.start_round()
                break_until = max(break_until, monotonic() + 180.0)
                print(f"{quiz['text']} Gõ câu trả lời rồi nhấn Enter.")
                speaker.say(quiz["text"], allow_cloud=True)
        elif has_terminal_input and key == ord('t'):
            if care_chat:
                care_chat = False
                print("Đã kết thúc tâm sự. Con có thể quay lại bài đang dở.")
            elif capture is None and not llm_state["busy"] and followup_queue.empty():
                teach_back.end_round()
                brain_break.end_round()
                care_chat = True
                care_chat_turns = 0
                greeting = "Cô nghe nè. Con muốn kể cô nghe chuyện gì?"
                print(greeting)
                speaker.say(greeting)
        elif has_terminal_input and key == ord('g') and not care_chat and not brain_break.round_open:
            if teach_back.round_open:
                teach_back.end_round()
                teach_mood_until = 0.0
                print("[Bé làm thầy] Đã kết thúc lượt chơi.")
            elif capture is None and not llm_state["busy"] and followup_queue.empty():
                activity = teach_back.start_round()
                teach_mood, teach_mood_until = "thinking", monotonic() + 5
                print(f"\n{activity['text']} Gõ câu trả lời rồi nhấn Enter.")
                speaker.say(activity["text"], allow_cloud=True)
        elif key == ord('z'):
            speaker.toggle_quiet_mode()
        elif enable_gate and key == ord('m'):
            auto_anonymize = not auto_anonymize
            print(f"🔄 Chế độ Auto-Anonymize (Tự động xóa mặt): {'BẬT' if auto_anonymize else 'TẮT (Chặn nghiêm ngặt)'}")
            # Cập nhật lại ngay cửa sổ phụ nếu đã có ảnh chụp
            if last_captured_target is None:
                last_capture_is_page = warped is not None
                last_captured_target = (warped if last_capture_is_page else raw_frame).copy()
            last_gate_res = privacy_gate.evaluate_image(
                last_captured_target, auto_anonymize=auto_anonymize, anonymize_mode=anonymize_mode,
                is_page_crop=last_capture_is_page,
            )
            _show_gate_subwindow(privacy_gate, last_captured_target, last_gate_res, subwin_moved)
        elif enable_gate and key == ord('b'):
            anonymize_mode = "blackout" if anonymize_mode == "blur" else "blur"
            print(f"🎨 Kiểu che mặt: {anonymize_mode.upper()}")
            if last_captured_target is None:
                last_capture_is_page = warped is not None
                last_captured_target = (warped if last_capture_is_page else raw_frame).copy()
            last_gate_res = privacy_gate.evaluate_image(
                last_captured_target, auto_anonymize=auto_anonymize, anonymize_mode=anonymize_mode,
                is_page_crop=last_capture_is_page,
            )
            _show_gate_subwindow(privacy_gate, last_captured_target, last_gate_res, subwin_moved)
        elif enable_gate and key == ord('n') and not care_chat:
            brain_break.end_round()
            teach_back.end_round()
            teach_mood_until = 0.0
            if tutor is None:
                print("Chế độ đọc trang vở đang tắt nên không có phiên học để đổi.")
            else:
                was_busy = llm_state["busy"]
                sid = tutor.start_new_session(reason="manual")
                speaker.clear_repeat()
                last_page_signature = None
                print(f"[SESSION] {sid} · 0 lượt (phiên mới — đã xoá ngữ cảnh bài cũ)")
                if was_busy:
                    print("   ⏳ Lượt AI đang chờ sẽ trả lời xong nhưng KHÔNG được ghi vào phiên mới.")
                speaker.say("Mình sang bài mới nha con.")
        elif enable_gate and key == ord('c') and not care_chat:
            brain_break.end_round()
            teach_back.end_round()
            teach_mood_until = 0.0
            if capture is not None or llm_state["busy"]:
                print("Cô đang xem bài trước. Con đợi cô một xíu nha.")
            elif check_escalation(page_question)["needs_escalation"]:
                message = "Cô đang nghe con. Con có thể kể với ba mẹ hoặc thầy cô mà con tin để được giúp nha."
                print(message)
                speaker.say(message)
                llm_state.update(busy=True, status="")
                threading.Thread(target=_send_escalation_in_background,
                                 args=(publisher, llm_state), daemon=True).start()
            else:
                capture = CaptureRetry(retries=capture_retries)
                capture_started = time.perf_counter()
                capture_result = None
                print("Đang chụp trang vở, con giữ vở yên một chút nhé.")
        elif enable_gate and key == ord('s'):
            if not save_samples:
                print("🔒 [Q10 Privacy-by-Design] Mặc định tắt lưu ảnh xuống đĩa (0 byte ghi đĩa). Chạy kèm cờ --save-samples nếu cần lưu mẫu test.")
                continue
            if last_captured_target is None:
                last_capture_is_page = warped is not None
                last_captured_target = (warped if last_capture_is_page else raw_frame).copy()
            last_gate_res = privacy_gate.evaluate_image(
                last_captured_target, auto_anonymize=auto_anonymize, anonymize_mode=anonymize_mode,
                is_page_crop=last_capture_is_page,
            )
            _show_gate_subwindow(privacy_gate, last_captured_target, last_gate_res, subwin_moved)
            saved_count += 1
            ts = int(time.time())
            save_img = last_gate_res["sanitized_image"] if last_gate_res.get("sanitized_image") is not None else last_captured_target
            if last_gate_res["is_safe"]:
                path = os.path.join(passed_dir, f"passed_{last_gate_res['status_code']}_{ts}_{saved_count:02d}.jpg")
                cv2.imwrite(path, save_img)
                print(f"📸 [PASSED] Đã lưu ảnh an toàn: {path}")
            else:
                path = os.path.join(blocked_dir, f"blocked_{last_gate_res['status_code']}_{ts}_{saved_count:02d}.jpg")
                cv2.imwrite(path, save_img)
                print(f"🚫 [BLOCKED] Đã lưu mẫu bị chặn: {path}")

        # Lượt hỏi tiếp bằng chữ (issue #21): chỉ nhận khi robot đang rảnh VÀ không chạy CaptureRetry.
        if can_accept_followup(tutor, capture, llm_state["busy"], followup_queue.empty()):
            question, reply_mode = followup_queue.get_nowait()
            quiet_after_activity_until = monotonic() + 10.0
            if check_escalation(question)["needs_escalation"]:
                care_chat = False
                brain_break.end_round()
                teach_back.end_round()
                teach_mood_until = 0.0
                _start_followup(question, tutor, publisher, speaker, llm_state)
            elif not care_chat and reply_mode != "care" and is_repeat_request(question):
                if not speaker.repeat_last():
                    print("Cô chưa có câu nào để đọc lại.")
            elif reply_mode == "care" or care_chat:
                response = (
                    "Cảm ơn con đã kể. Con muốn nghỉ một lát hay kể thêm cho cô nghe hong?"
                    if care_chat_turns == 0 else
                    "Cô nghe con. Nếu con muốn được giúp, mình có thể kể với ba mẹ "
                    "hoặc thầy cô mà con tin nhé."
                )
                if care_chat:
                    care_chat_turns += 1
                    print(response)
                    speaker.say(response)
            elif reply_mode == "quiz" or brain_break.round_open:
                if brain_break.round_open:
                    quiz = brain_break.handle_reply(question)
                    care_mood, care_mood_until = quiz["mood"], monotonic() + 5.0
                    print(quiz["reply"])
                    speaker.say(quiz["reply"], allow_cloud=True)
            elif teach_back.round_open:
                feedback = teach_back.handle_reply(question)
                teach_mood, teach_mood_until = feedback["mood"], monotonic() + 5
                print(f"[Bé làm thầy] {feedback['reply']}")
                speaker.say(feedback["reply"], allow_cloud=True)
            else:
                teach_back.end_round()
                teach_mood_until = 0.0
                _start_followup(question, tutor, publisher, speaker, llm_state)

        if capture is None:
            continue

        # Chỉ dùng ảnh ở frame hiện tại, không tái sử dụng crop ở frame cache.
        capture_now = time.perf_counter()
        candidate = warped if run_page_inf else None
        if (candidate is None and capture_now - capture_started >= 1.5
                and capture_now >= capture.next_frame_at):
            candidate = _center_page_candidate(raw_frame)
        result, finished = capture.step(
            capture_now, candidate,
            lambda image: privacy_gate.evaluate_image(
                image, auto_anonymize=auto_anonymize, anonymize_mode=anonymize_mode
            ),
        )
        if result is not None:
            capture_result = last_gate_res = result
            last_captured_target = candidate.copy()
            last_capture_is_page = True
            _show_gate_subwindow(privacy_gate, last_captured_target, result, subwin_moved)
            xray_source, xray_result = last_captured_target, result
            if show_xray:
                cv2.imshow("Privacy X-Ray", render_privacy_xray(
                    xray_source, xray_result, saved_count, "Preview local, khong gui payload",
                ))
            print(f"[Chụp trang] {result['status_code']}: {result['reason']}"
                  + (f" (nét {result['blur_score']:.0f}/{privacy_gate.min_blur_score:.0f})"
                     if result.get("blur_score") is not None else ""))
        if not finished:
            continue
        capture = None
        quiet_after_activity_until = monotonic() + 10.0
        if result and result["is_safe"] and result.get("sanitized_image") is not None:
            # Đổi sang trang KHÁC thì mở phiên mới để không nhớ lẫn bài cũ (issue #21).
            if tutor is not None:
                current_signature = page_signature(result["sanitized_image"])
                if pages_differ(last_page_signature, current_signature):
                    sid = tutor.start_new_session(reason="page")
                    speaker.clear_repeat()
                    print(f"[SESSION] {sid} · 0 lượt (đổi trang vở)")
                last_page_signature = current_signature
            optimized = optimize_for_llm(result["sanitized_image"], max_width=1280, jpeg_quality=92)
            llm_state.update(busy=True, status="")
            threading.Thread(
                target=_ask_llm_in_background,
                args=(tutor, publisher, optimized["image_bytes"], optimized["estimated_tokens"],
                      page_question, capture_started, llm_state, speaker),
                daemon=True,
            ).start()
        else:
            blocked = capture_result or {
                "status_code": "PAGE_NOT_FOUND",
                "reason": "Không có khung trang vở phù hợp để chụp.",
            }
            message = "Cô nhìn chưa rõ chữ. Con giữ vở yên rồi cho cô xem lại nha."
            announce(355, f"CHUP TRANG: {blocked['status_code']}", message)
            speaker.say(message)
            threading.Thread(target=publisher.send_privacy_block,
                             args=(blocked["status_code"], blocked["reason"]), daemon=True).start()

    speaker.close()
    cap.release()
    cv2.destroyAllWindows()
    if pose_detector:
        pose_detector.close()
    if face_detector:
        face_detector.close()


# ──────────────────────────────────────────────
# ENTRY POINT
# ──────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Robot Học Tập — Monitor tổng hợp (Mốc M2)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pose",      action="store_true", help="Chỉ giám sát tư thế ngồi")
    group.add_argument("--attention", action="store_true", help="Chỉ giám sát buồn ngủ + quay đầu")
    group.add_argument("--gate",      action="store_true", help="Chỉ giám sát cắt trang vở + Cổng riêng tư")
    group.add_argument("--all",       action="store_true", help="Chạy cả Pose + Attention + Privacy Gate (mặc định)")
    parser.add_argument("--save-samples", action="store_true", help="Cho phép phím 's' lưu ảnh mẫu test xuống đĩa (mặc định tắt để đảm bảo Q10: 0 byte ghi đĩa)")
    parser.add_argument("--question", default=DEFAULT_PAGE_QUESTION, help="Câu hỏi của bé gửi kèm ảnh trang vở khi nhấn 'c'")
    parser.add_argument("--capture-retries", type=int, choices=range(4), default=3,
                        help="Số lượt chụp lại tối đa sau lượt đầu (0–3, mặc định 3)")
    parser.add_argument("--no-tts", action="store_true", help="Tắt lời nhắc bằng loa")
    args = parser.parse_args()

    common = {"save_samples": args.save_samples, "page_question": args.question,
              "capture_retries": args.capture_retries, "enable_tts": not args.no_tts}
    if args.pose:
        run_monitor(enable_pose=True,  enable_attention=False, enable_gate=False, **common)
    elif args.attention:
        run_monitor(enable_pose=False, enable_attention=True,  enable_gate=False, **common)
    elif args.gate:
        run_monitor(enable_pose=False, enable_attention=False, enable_gate=True,  **common)
    else:
        run_monitor(enable_pose=True,  enable_attention=True,  enable_gate=True,  **common)
