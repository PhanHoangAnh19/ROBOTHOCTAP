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
    'a' : Bật/Tắt chế độ tự động làm mờ mặt (Auto-Anonymize)
    'b' : Đổi kiểu che mặt giữa [BLUR - Làm mờ Pixelate] và [BLACKOUT - Hộp đen]
    'n' : Bắt đầu phiên học mới (xoá ngữ cảnh bài cũ) — issue #21
    's' : Lưu ảnh mẫu kiểm thử vào ai/data/privacy_passed/ hoặc privacy_blocked/
    'q' : Thoát chương trình

Hỏi tiếp không cần chụp lại (issue #21): gõ câu hỏi vào terminal rồi Enter. Robot dùng lịch sử
chữ của phiên hiện tại (tối đa 5 lượt) để trả lời nối mạch. Ảnh cũ KHÔNG được giữ lại (Q10).

Mic/STT offline: chạy với --mic rồi nhấn 'm' để nói một câu; hoặc --mic-auto để tự nghe
khi loa/LLM rảnh. Âm thanh chỉ tồn tại trong RAM, STT không gửi nội dung giọng lên mạng.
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
    from ai.detectors.page_deskew import detect_page_contour, trim_outer_finger_margin
    from ai.detectors.page_stability import PageBurstBuffer, PageStabilityDetector
    from ai.detectors.privacy_gate import PrivacyGateDetector
    from ai.detectors.capture_retry import CaptureRetry, capture_guidance_phrase
    from ai.audio.tts_speaker import VietnameseSpeaker, is_repeat_request, speech_text
    from ai.audio.stt_worker import WhisperSTTClient
    from ai.audio import mic_listener as mic_listener_api
    from ai.audio.mic_listener import MicVoiceController, find_mic_backend
    from ai.ui.companion_face import RobotFaceRenderer, render_privacy_xray
    from ai.prompts.teach_back import TeachBackGame
    from ai.prompts.brain_break import BrainBreakGame
    from ai.utils.family_letter import FamilyLetterBox
    from ai.feedback.care_policy import BREAK_TEXTS, CareSchedule
    from ai.feedback.parent_report import ParentReportTracker
    from ai.feedback.thinking_cue import ThinkingCue
    from ai.prompts.teacher_personas import TeacherSessionManager, TEACHER_ORDER, TEACHER_BY_ID
    from ai.prompts.voice_commands import parse_robot_voice_command
    from ai.analyzers.escalation import check_escalation
    from ai.analyzers.posture_tracker import PostureDebounceTracker
    from ai.analyzers.eye_state import EyeStateFilter, blink_closed
    from ai.clients.backend_client import BackendEventPublisher
    from ai.clients.llm_client import PageTutorClient
    from ai.detectors.inference_backend import (
        CpuMediaPipeFaceBackend,
        CpuMediaPipePoseBackend,
        create_face_backend,
        create_pose_backend,
    )
    from ai.prompts.llm_socratic import SOCRATIC_SYSTEM_PROMPT
    from ai.utils.image_optimizer import optimize_for_llm
    from ai.utils.pairing_screen import draw_pairing_overlay
    from ai.utils.pi_camera import (
        PiCameraCapture,
        load_camera_config,
        open_camera_source,
        open_secondary_camera,
    )
    from ai.utils.page_signature import page_signature, pages_differ
    from ai.utils.session_gate import can_accept_followup, format_latency
    from ai.utils.runtime_settings import env_threshold
except ImportError:
    from detectors.posture_math import calculate_shoulder_tilt, calculate_neck_tilt, calculate_head_desk_proxy
    from detectors.face_attention import calculate_ear_single_eye, estimate_head_pose_yaw_pitch
    from detectors.page_deskew import detect_page_contour, trim_outer_finger_margin
    from detectors.page_stability import PageBurstBuffer, PageStabilityDetector
    from detectors.privacy_gate import PrivacyGateDetector
    from detectors.capture_retry import CaptureRetry, capture_guidance_phrase
    from audio.tts_speaker import VietnameseSpeaker, is_repeat_request, speech_text
    from audio.stt_worker import WhisperSTTClient
    from audio import mic_listener as mic_listener_api
    from audio.mic_listener import MicVoiceController, find_mic_backend
    from ui.companion_face import RobotFaceRenderer, render_privacy_xray
    from prompts.teach_back import TeachBackGame
    from prompts.brain_break import BrainBreakGame
    from utils.family_letter import FamilyLetterBox
    from feedback.care_policy import BREAK_TEXTS, CareSchedule
    from feedback.parent_report import ParentReportTracker
    from feedback.thinking_cue import ThinkingCue
    from prompts.teacher_personas import TeacherSessionManager, TEACHER_ORDER, TEACHER_BY_ID
    from prompts.voice_commands import parse_robot_voice_command
    from analyzers.escalation import check_escalation
    from analyzers.posture_tracker import PostureDebounceTracker
    from analyzers.eye_state import EyeStateFilter, blink_closed
    from clients.backend_client import BackendEventPublisher
    from clients.llm_client import PageTutorClient
    from detectors.inference_backend import (
        CpuMediaPipeFaceBackend,
        CpuMediaPipePoseBackend,
        create_face_backend,
        create_pose_backend,
    )
    from prompts.llm_socratic import SOCRATIC_SYSTEM_PROMPT
    from utils.image_optimizer import optimize_for_llm
    from utils.pairing_screen import draw_pairing_overlay
    from utils.pi_camera import (
        PiCameraCapture,
        load_camera_config,
        open_camera_source,
        open_secondary_camera,
    )
    from utils.page_signature import page_signature, pages_differ
    from utils.session_gate import can_accept_followup, format_latency
    from utils.runtime_settings import env_threshold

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
    use_hailo = os.getenv("AI_INFERENCE_BACKEND", "cpu").strip().lower() == "hailo"
    try:
        backend = create_pose_backend(model_path)
    except Exception as exc:
        print(f"⚠️ Không khởi tạo được backend suy luận Pose ({type(exc).__name__}).", flush=True)
        return None
    if use_hailo and getattr(backend, "backend_name", "") != "hailo_npu":
        try:
            backend.close()
        except Exception:
            pass
        return _create_cpu_pose_detector(model_path)
    return _ensure_hailo_backend_supported(backend, "infer_pose", lambda: _create_cpu_pose_detector(model_path))


def _load_face_detector():
    model_path = _find_model("face_landmarker.task")
    if not model_path:
        print("❌ Không tìm thấy face_landmarker.task!")
        return None
    use_hailo = os.getenv("AI_INFERENCE_BACKEND", "cpu").strip().lower() == "hailo"
    if not use_hailo:
        return _create_cpu_face_detector(model_path)
    try:
        backend = create_face_backend(model_path)
    except Exception as exc:
        print(f"⚠️ Không khởi tạo được backend suy luận Face ({type(exc).__name__}).", flush=True)
        return None
    # Giữ nguyên FaceLandmarker CPU hiện tại khi đang dùng CPU để bảo toàn num_faces,
    # confidence và face blendshapes phục vụ bộ lọc chớp mắt.
    if getattr(backend, "backend_name", "") != "hailo_npu":
        try:
            backend.close()
        except Exception:
            pass
        return _create_cpu_face_detector(model_path)
    return _ensure_hailo_backend_supported(backend, "infer_face", lambda: _create_cpu_face_detector(model_path))


def _create_cpu_pose_detector(model_path: str):
    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=model_path),
        running_mode=vision.RunningMode.IMAGE,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
        num_poses=1,
    )
    return CpuMediaPipePoseBackend(vision.PoseLandmarker.create_from_options(options))


def _create_cpu_face_detector(model_path: str):
    options = vision.FaceLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=model_path),
        running_mode=vision.RunningMode.IMAGE,
        num_faces=2,
        output_face_blendshapes=True,
        min_face_detection_confidence=0.35,
        min_face_presence_confidence=0.35,
    )
    return CpuMediaPipeFaceBackend(vision.FaceLandmarker.create_from_options(options))


def _ensure_hailo_backend_supported(backend, infer_method: str, cpu_factory):
    """Avoid selecting the Hailo adapter unless the installed runtime exposes this model pipeline."""
    if getattr(backend, "backend_name", "") != "hailo_npu":
        return backend
    runtime = getattr(backend, "_vdevice", None)
    if callable(getattr(runtime, infer_method, None)):
        return backend
    if os.getenv("AI_INFERENCE_FALLBACK", "1").strip().lower() in ("0", "false", "no", "off"):
        backend.close()
        raise RuntimeError(f"Hailo runtime chưa có pipeline {infer_method}; fallback CPU đang tắt.")
    try:
        backend.close()
    except Exception:
        pass
    print(f"⚠️ Hailo runtime chưa có pipeline {infer_method}; dùng CPU MediaPipe để monitor tiếp tục an toàn.", flush=True)
    return cpu_factory()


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


def _hands_free_capture_is_due(*, enabled, gate_enabled, capture_active, llm_busy,
                               care_chat_active, teach_back_active, brain_break_active,
                               pending_followup, speaker_idle, page_stable, page_available,
                               page_is_new, now, last_capture_at, privacy_safe=False,
                               cooldown=12.0):
    """Điều kiện thuần cho tự chụp: chỉ trang mới, hệ thống rảnh, đủ cooldown."""
    return bool(
        enabled and gate_enabled and not capture_active and not llm_busy
        and not care_chat_active and not teach_back_active and not brain_break_active
        and not pending_followup and speaker_idle and page_stable and page_available
        and page_is_new and privacy_safe and now - last_capture_at >= cooldown
    )


def _page_contains_detected_face(corners, face_result, frame_shape, *, min_inside_ratio=0.15):
    """Fail closed when a detected face overlaps the candidate page polygon."""
    if corners is None or face_result is None:
        return False
    faces = getattr(face_result, "face_landmarks", None) or ()
    if not faces:
        return False
    h, w = frame_shape[:2]
    polygon = np.asarray(corners, dtype=np.float32).reshape(-1, 2)
    if polygon.shape[0] < 3 or h <= 0 or w <= 0:
        return False
    for landmarks in faces:
        if not landmarks:
            continue
        points = np.asarray([(float(point.x) * w, float(point.y) * h)
                             for point in landmarks], dtype=np.float32)
        inside = sum(cv2.pointPolygonTest(polygon, (float(x), float(y)), False) >= 0
                     for x, y in points)
        if inside / max(1, len(points)) >= min_inside_ratio:
            return True
    return False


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
                (20, 78), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (200, 255, 200), 2)
    cv2.putText(frame, f"[POSE] State:{track_info['state']} Bad:{track_info['bad_duration']:.1f}s",
                (20, 101), cv2.FONT_HERSHEY_SIMPLEX, 0.52, state_color, 2)

    return neck_angle, shoulder_angle, track_info


def _process_attention(frame, h, w, detector, publisher,
                       drowsy_tracker: PostureDebounceTracker,
                       distract_tracker: PostureDebounceTracker,
                       run_inference: bool, face_cache: dict, speaker, announce, min_ear=0.20,
                       no_face_seconds=10.0, parent_report=None):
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
            if parent_report is not None:
                parent_report.record_attention("DROWSY", now=monotonic())

    if not has_face and eye_filter.should_warn_no_face(
            now, threshold=no_face_seconds, cooldown=drowsy_tracker.cooldown):
        message = "Cô chưa thấy mặt con nè. Con nhìn về phía camera một xíu nha."
        announce(320, "CANH BAO: KHONG THAY MAT!", message, reminder="no_face")
        if parent_report is not None:
            parent_report.record_attention("NO_FACE", now=monotonic())


    # 2. Cập nhật bộ đếm Debounce + Cooldown 120s cho Quay đầu (DISTRACTED)
    distract_info = distract_tracker.update(looking_away, [f"Quay dau (Yaw:{yaw_ratio:.2f})"] if looking_away else [])
    if looking_away:
        status_yaw = f"QUAY DAU ({distract_info['bad_duration']:.1f}s | {distract_info['state']})"
    elif has_face:
        status_yaw = f"Nhin thang (Yaw:{yaw_ratio:.2f} | {distract_info['state']})"

    if distract_info.get("alert"):
        announce(285, "CANH BAO: MAT TAP TRUNG!", f"Quay đầu liên tục {distract_info['bad_duration']:.1f}s", reminder="away")

        publisher.send_attention_alert("DISTRACTED", f"Quay đầu mất tập trung liên tục {distract_info['bad_duration']:.1f}s")
        if parent_report is not None:
            parent_report.record_attention("DISTRACTED", now=monotonic())

    cv2.putText(frame, f"[ATTN] Eye: {status_ear}",
                (20, 125), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 255, 0) if has_face else (0, 255, 255), 2)
    cv2.putText(frame, f"[ATTN] Head: {status_yaw}",
                (20, 148), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (255, 200, 0) if has_face else (0, 255, 255), 2)


def _draw_monitor_alerts(frame, alerts, now):
    for y, (title, expires_at) in alerts.items():
        if now < expires_at:
            cv2.rectangle(frame, (12, y - 23), (frame.shape[1] - 12, y + 7), (20, 20, 20), -1)
            cv2.putText(frame, title, (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (80, 180, 255), 2)


def _process_page_and_gate(frame, raw_frame, h, w, stability_detector, last_gate_result: dict,
                           auto_anonymize: bool, anonymize_mode: str,
                           run_page_detect: bool, page_cache: dict, face_result=None):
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

    if _page_contains_detected_face(corners, face_result, raw_frame.shape):
        # A person in the detected polygon is not a page; avoid green page HUD
        # and prevent hands-free capture from occupying the mic/capture queue.
        corners, warped = None, None
        stability = stability_detector.check_stability(None, None)
        page_cache.update(corners=None, warped=None, stability=stability)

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
                (20, 172), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 255, 255), 2)
    cv2.putText(frame, gate_str,
                (20, 195), cv2.FONT_HERSHEY_SIMPLEX, 0.50, gate_color, 2)
    cv2.putText(frame, "'c': Chup | 'm': Mic | 'a': Auto-Blur | '1-6': Thay/Co | 'q': Thoat",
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


def _queue_study_report(report_events, teacher_id, subject, *, had_page: bool):
    """Queue only aggregate metadata from a successful study turn; never the prompt/text."""
    if report_events is None:
        return
    try:
        report_events.put_nowait(("study_turn", teacher_id, subject, bool(had_page)))
    except queue.Full:
        pass


def _ask_llm_in_background(tutor, publisher, image_jpeg: bytes, est_tokens: int,
                           question: str, t_capture: float, llm_state: dict, speaker=None,
                           system_prompt: str | None = None, salutation: str | None = None,
                           report_events=None, teacher_id=None, subject=""):
    """
    Chạy trong luồng nền để camera + cảnh báo tư thế không bị đứng khi chờ LLM (D3).
    Ảnh chỉ tồn tại trong RAM của luồng này và được giải phóng khi hàm kết thúc (Q10).
    """
    if system_prompt is None:
        res = tutor.ask_page(image_jpeg, question, est_tokens)
    else:
        res = tutor.ask_page(image_jpeg, question, est_tokens,
                             system_prompt=system_prompt, salutation=salutation)
    del image_jpeg
    # Q8: độ trễ tính từ lúc bấm chụp tới lúc có phản hồi (gồm cổng + tối ưu + LLM)
    total_ms = round((time.perf_counter() - t_capture) * 1000)
    if speaker is not None and res["status"] == "ok" and res.get("committed") is not False:
        speaker.say(speech_text(res["answer"]), allow_cloud=True)
        _queue_study_report(report_events, teacher_id, subject, had_page=True)
    llm_state.update(busy=False, status=res["status"], latency_ms=total_ms)
    _report_llm_turn(publisher, tutor, question, res, total_ms)


def _ask_followup_in_background(tutor, publisher, question: str, t_start: float, llm_state: dict,
                                speaker=None, system_prompt: str | None = None,
                                salutation: str | None = None, report_events=None,
                                teacher_id=None, subject=""):
    """Lượt hỏi tiếp bằng chữ trong cùng phiên — không chụp lại, không gửi ảnh (issue #21)."""
    if system_prompt is None:
        res = tutor.ask_followup(question)
    else:
        res = tutor.ask_followup(question, system_prompt=system_prompt, salutation=salutation)
    total_ms = round((time.perf_counter() - t_start) * 1000)
    if speaker is not None and res["status"] == "ok" and res.get("committed") is not False:
        speaker.say(speech_text(res["answer"]), allow_cloud=True)
        _queue_study_report(report_events, teacher_id, subject, had_page=False)
    llm_state.update(busy=False, status=res["status"], latency_ms=total_ms)
    _report_llm_turn(publisher, tutor, question, res, total_ms)


def _start_followup(question: str, tutor, publisher, speaker, llm_state: dict,
                    system_prompt: str | None = None, salutation: str | None = None,
                    report_events=None, teacher_id=None, subject="", parent_report=None) -> None:
    """
    Một câu bé gõ trong terminal: kiểm tra dấu hiệu cần người lớn hỗ trợ TRƯỚC,
    nếu không thì mới hỏi tiếp LLM. Gọi hàm này ở luồng chính cho gọn.
    """
    if check_escalation(question)["needs_escalation"]:
        # Không in nguyên văn câu của bé và không gửi đi đâu — chỉ báo hiệu cần người lớn (#18).
        message = "Cô đang nghe con. Con có thể kể với ba mẹ hoặc thầy cô mà con tin để được giúp nha."
        print("\n💬 Câu bé vừa nói cần người lớn hỗ trợ (nội dung được ẩn để bảo vệ riêng tư).")
        print(message)
        if parent_report is not None:
            parent_report.record_escalation(now=monotonic())
        speaker.say(message)
        llm_state.update(busy=True, status="")
        threading.Thread(target=_send_escalation_in_background,
                         args=(publisher, llm_state), daemon=True).start()
        return
    print(f"\n💬 Hỏi tiếp (không chụp lại): {question}")
    llm_state.update(busy=True, status="")
    threading.Thread(target=_ask_followup_in_background,
                     args=(tutor, publisher, question, time.perf_counter(), llm_state,
                           speaker, system_prompt, salutation, report_events,
                           teacher_id, subject), daemon=True).start()


def _resolve_alert_thresholds(publisher) -> dict:
    """Đọc ngưỡng thời gian tư thế/tập trung từ BE; khi offline/401 dùng ngưỡng cấu hình qua .env (B2/B4/G3)."""
    default_bad = env_threshold("AI_POSTURE_BAD_SECONDS", 10.0, 2.0, 120.0)
    default_cooldown = env_threshold("AI_REMINDER_COOLDOWN_SECONDS", 120.0, 10.0, 600.0)
    default_debounce = env_threshold("AI_ATTN_DEBOUNCE_SECONDS", 3.0, 1.0, 30.0)
    return publisher.fetch_settings(
        default_bad_threshold=default_bad,
        default_cooldown=default_cooldown,
        default_debounce=default_debounce,
    )


def _apply_alert_thresholds(cfg: dict, tracker, drowsy_tracker, distract_tracker, distract_seconds: float) -> tuple[float, float, float]:
    """Áp dụng 3 ngưỡng thời gian (từ BE hoặc .env) lên các bộ đếm đang chạy."""
    bad_thresh = max(2.0, min(120.0, float(cfg.get("posture_bad_threshold_seconds", 10.0))))
    cooldown_sec = max(10.0, min(600.0, float(cfg.get("reminder_cooldown_seconds", 120.0))))
    attn_debounce = max(1.0, min(30.0, float(cfg.get("debounce_seconds", 3.0))))
    tracker.bad_threshold = bad_thresh
    tracker.cooldown = cooldown_sec
    drowsy_tracker.bad_threshold = attn_debounce
    drowsy_tracker.cooldown = cooldown_sec
    distract_tracker.bad_threshold = max(float(distract_seconds), attn_debounce)
    distract_tracker.cooldown = cooldown_sec
    return bad_thresh, cooldown_sec, attn_debounce


def _refresh_alert_thresholds_if_ready(
    publisher,
    current_cfg: dict,
    tracker,
    drowsy_tracker,
    distract_tracker,
    distract_seconds: float,
) -> dict:
    """Đồng bộ lại GET /api/v1/settings sau khi robot nhận token ghép QR/auto-claim hoặc khi Web đổi ngưỡng."""
    has_token = bool(
        getattr(publisher, "robot_token", "")
        or os.getenv("BACKEND_ACCESS_TOKEN")
        or os.getenv("ROBOT_DEVICE_TOKEN")
        or os.getenv("ROBOT_API_TOKEN")
    )
    if not has_token:
        return current_cfg
    new_cfg = _resolve_alert_thresholds(publisher)
    if new_cfg.get("source") != "backend_api":
        return current_cfg
    changed = (
        current_cfg.get("source") != "backend_api"
        or new_cfg["posture_bad_threshold_seconds"] != current_cfg.get("posture_bad_threshold_seconds")
        or new_cfg["reminder_cooldown_seconds"] != current_cfg.get("reminder_cooldown_seconds")
        or new_cfg["debounce_seconds"] != current_cfg.get("debounce_seconds")
    )
    if changed:
        bad_thresh, cooldown_sec, attn_debounce = _apply_alert_thresholds(
            new_cfg, tracker, drowsy_tracker, distract_tracker, distract_seconds
        )
        print(
            f"⚙️  Đồng bộ ngưỡng từ Backend: Tư thế sai={bad_thresh:.0f}s | Tập trung={attn_debounce:.0f}s | Cooldown={cooldown_sec:.0f}s",
            flush=True,
        )
    return new_cfg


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
                enable_tts: bool = True, camera: str = "webcam",
                camera_index: int | None = None, secondary_camera_index: int | None = None,
                log_metrics: bool = False, hands_free: bool = False,
                mic_enabled: bool = False, mic_auto: bool = False,
                auto_read_letter: bool = False, pi_auto: bool = False,
                cloud_stt: bool = False):
    cloud_stt = bool(cloud_stt or os.getenv("ROBOT_CLOUD_STT", "0") == "1")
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
    stability_det = PageStabilityDetector(max_hand_coverage=0.15) if enable_gate else None
    page_burst = PageBurstBuffer(maxlen=5) if enable_gate else None

    if enable_pose and pose_detector is None:
        return
    if enable_attention and face_detector is None:
        return

    # Đọc ngưỡng cảnh báo từ API /api/v1/settings của BE (fallback cấu hình .env: 10s, 120s, 3s)
    publisher = BackendEventPublisher()
    if hasattr(publisher, "start_heartbeat"):
        publisher.start_heartbeat()
    parent_report = ParentReportTracker()
    parent_report_events: queue.Queue[tuple] = queue.Queue(maxsize=32)
    cfg = _resolve_alert_thresholds(publisher)
    bad_thresh = cfg["posture_bad_threshold_seconds"]
    cooldown_sec = cfg["reminder_cooldown_seconds"]
    attn_debounce = cfg["debounce_seconds"]
    print(f"⚙️  Ngưỡng cấu hình ({cfg['source']}): Tư thế sai={bad_thresh:.0f}s | Tập trung={attn_debounce:.0f}s | Cooldown={cooldown_sec:.0f}s")

    teacher_mgr = TeacherSessionManager()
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
    settings_sync = {
        "busy": False,
        "next_at": monotonic() + (5.0 if cfg.get("source") != "backend_api" else 60.0),
        "cfg": cfg,
    }

    def _sync_settings_worker():
        try:
            settings_sync["cfg"] = _refresh_alert_thresholds_if_ready(
                publisher,
                settings_sync["cfg"],
                tracker,
                drowsy_tracker,
                distract_tracker,
                distract_seconds,
            )
        except Exception:
            pass
        finally:
            settings_sync["busy"] = False

    passed_dir  = os.path.join(CURRENT_DIR, "data", "privacy_passed")
    blocked_dir = os.path.join(CURRENT_DIR, "data", "privacy_blocked")
    if enable_gate and save_samples:
        os.makedirs(passed_dir, exist_ok=True)
        os.makedirs(blocked_dir, exist_ok=True)

    camera_config = load_camera_config(
        primary_mode=camera,
        primary_index=camera_index,
        secondary_index=secondary_camera_index,
    )
    camera = camera_config.primary_mode
    try:
        cap = open_camera_source(
            camera,
            camera_config.primary_index,
            width=1280,
            height=720,
            cv2_module=cv2,
        )
    except (ImportError, RuntimeError, OSError) as exc:
        print(f"Không mở được {camera}: {exc}", flush=True)
        return
    if not cap.isOpened():
        print(f"⚠️ Không mở được camera chính {camera_config.primary_index} ({camera})!")
        return
    secondary_cap = open_secondary_camera(camera_config, cv2_module=cv2)
    if secondary_cap is not None:
        print(
            f"📷 Camera phụ {camera_config.secondary_index} đã mở; dùng cho phát hiện trang vở, "
            "camera chính tiếp tục theo dõi tư thế/khuôn mặt.",
            flush=True,
        )

    speaker = VietnameseSpeaker(enabled=enable_tts)

    def sync_teacher_profile():
        """Đồng bộ profile trong RAM sang prompt LLM, TTS và HUD."""
        profile = teacher_mgr.snapshot()
        if tutor is not None:
            teacher_mgr.apply_to_client(tutor)
        speaker.set_voice_profile(
            profile["voice"], profile.get("style_hint", ""),
            bilingual=profile["effective_bilingual"], salutation=profile["salutation"],
            vieneu_voice=profile.get("vieneu_voice", ""),
            vieneu_speed=profile.get("vieneu_speed", 1.0),
            offline_pitch=profile.get("offline_pitch", 1.0),
            offline_tempo=profile.get("offline_tempo", 1.0),
        )
        return profile

    def speak_teacher_handoff(info):
        """Nếu đổi giáo viên thì đổi giọng trước khi đọc câu bàn giao."""
        # Đồng bộ cả khi chỉ đổi ngôn ngữ VI/auto; lần gọi lặp không đổi profile là no-op.
        profile = sync_teacher_profile()
        handoff = info.get("handoff", "")
        suggested_id = info.get("suggested_teacher_id")
        if not handoff and suggested_id:
            suggested = TEACHER_BY_ID.get(suggested_id)
            if suggested:
                handoff = (
                    f"Môn này hợp với {suggested.name} hơn nè. "
                    f"Con bấm phím {suggested.hotkey} nếu muốn học cùng {suggested.name} nhé."
                )
        if handoff:
            print(handoff)
            # Khi bị khóa tay, profile vẫn hiện tại nên câu gợi ý giữ giọng giáo viên hiện tại.
            speaker.say(handoff, allow_cloud=True)
        return profile

    teacher_profile = sync_teacher_profile()
    pose_thresholds = (
        env_threshold("AI_POSE_MIN_VISIBILITY", 0.5, 0, 1),
        env_threshold("AI_POSE_MAX_NECK_ANGLE", 25.0, 0, 90),
        env_threshold("AI_POSE_MAX_SHOULDER_ANGLE", 10.0, 0, 90),
    )
    min_ear = env_threshold("AI_ATTENTION_MIN_EAR", 0.20, 0, 1)
    capture = None
    capture_started = 0.0
    capture_result = None
    pending_page_question = None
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

    def _focus_detected_page():
        """Best-effort Pi camera AF; webcam/OpenCV backends without the API are unaffected."""
        focus = getattr(cap, "focus_on_page", None)
        if secondary_cap is not None:
            focus = getattr(secondary_cap, "focus_on_page", None)
        if not callable(focus):
            return False
        try:
            shape = page_raw_frame.shape if secondary_cap is not None else raw_frame.shape
            return bool(focus(corners, shape))
        except Exception as exc:
            print(f"[CAMERA] AF trang vở tạm thời không dùng được ({type(exc).__name__}).", flush=True)
            return False

    prev_time      = time.time()
    smoothed_fps   = 0.0
    frame_idx      = 0
    metric_start = monotonic()
    metric_frames = metric_pose = 0

    pose_cache = {"result": None}
    face_cache = {"result": None}
    page_cache = {"corners": None, "warped": None, "stability": None}

    # Q9/C3 fail-closed default: block any crop containing a face/skin above
    # threshold. The existing `a` hotkey can opt into auto-anonymization for tests.
    auto_anonymize = False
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
    last_hands_free_capture_at = float("-inf")

    print("✅ Camera sẵn sàng.")
    if hands_free and enable_gate:
        print("🤲 [HANDS-FREE] Tự chụp trang mới khi vở đứng yên; cooldown 12 giây, vẫn qua Privacy Gate.")
    if enable_gate:
        print("👉 Phím tắt Cổng riêng tư (Privacy Gate):")
        print("   - Phím 'c': Chụp & kiểm duyệt qua Privacy Gate (Tự động làm mờ mặt + Tối ưu Token)")
        print("   - Phím 'n': Bắt đầu phiên học mới (xoá ngữ cảnh bài cũ) — issue #21")
        print("   - Phím 'a': Bật/Tắt tự động làm mờ mặt (Auto-Anonymize).")
        print("   - Phím 'b': Đổi kiểu che mặt BLUR (Làm mờ Pixelate) / BLACKOUT (Hộp đen)")
        if save_samples:
            print("   - Phím 's': Lưu ảnh mẫu đã kiểm duyệt (--save-samples đang BẬT)")
        else:
            print("   - [Q10] Chế độ mặc định 0 byte ảnh ghi ra đĩa (thêm --save-samples nếu cần lưu mẫu)")
    print("   - Phím 'f': Mở/tắt mặt robot.")
    print("   - Phím 'l': Nghe thư ba mẹ trên loa.")
    print("   - Phím 'p': Nghe cô đọc lại câu vừa phát.")
    if mic_enabled or mic_auto:
        print("   - Phím 'm': Nói một câu; mic tự dừng khi con im lặng khoảng 1.2 giây.")
        print("     Âm thanh chỉ xử lý trong RAM; STT chạy offline, không gửi nội dung giọng lên mạng.")
    if mic_auto:
        print("🎙️ [MIC-AUTO] Tự lắng nghe khi hệ thống rảnh; mic khóa khi loa hoặc LLM đang hoạt động.")
    teacher_hotkeys = " · ".join(
        f"{index + 1}: {TEACHER_BY_ID[teacher_id].name}"
        for index, teacher_id in enumerate(TEACHER_ORDER)
        if teacher_id in TEACHER_BY_ID
    )
    print(f"   - Phím '1'–'6': Chọn thầy/cô ({teacher_hotkeys}); 'k': xoay vòng; 'u': đổi ngôn ngữ.")
    print("   - Mặc định: tự chọn thầy/cô và nhận biết song ngữ từ câu hỏi; các phím trên chỉ để đổi thủ công.")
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

    def _input_mode(text):
        """Choose the active conversation mode; page capture requires an explicit command."""
        return "care" if care_chat else "quiz" if brain_break.round_open else "study"

    def _stdin_reader():
        try:
            for line in sys.stdin:
                text = line.strip()
                if not text:
                    continue
                if text in ("q", "quit", "exit"):
                    break
                mode = _input_mode(text)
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
            queued = speaker.say(event["text"], allow_cloud=True)
            if queued:
                if event["kind"] in {"water", "break"}:
                    parent_report.record_water(now=now)
                if event["kind"] == "break":
                    parent_report.record_break(now=now)
    next_letter_check = 0.0
    letter_visible_until = 0.0
    # Replies immediately after a parent letter are private even outside care_chat.
    letter_private_until = 0.0
    auto_read_letter = bool(auto_read_letter or hands_free)
    parent_message_queue: queue.Queue[dict] = queue.Queue()
    parent_poll = {"busy": False, "next_at": 0.0}
    parent_api_url = getattr(publisher, "parent_messages_url", None)
    parent_poll_enabled = isinstance(parent_api_url, str) and bool(parent_api_url.strip())

    def _poll_parent_messages():
        try:
            for message in publisher.fetch_pending_parent_messages():
                if isinstance(message, dict):
                    try:
                        parent_message_queue.put_nowait(message)
                    except queue.Full:
                        break
        except Exception:
            # Parent messaging is optional; a missing/new BE route must not stop the robot.
            pass
        finally:
            parent_poll["busy"] = False

    def _schedule_parent_ack(message_id):
        if message_id is None:
            return
        threading.Thread(
            target=publisher.ack_parent_message, args=(message_id,), daemon=True,
        ).start()

    def _speak_pending_letter():
        nonlocal letter_visible_until, letter_private_until
        letter = letter_box.peek()
        if not letter:
            print("Hiện chưa có thư mới.")
            speaker.say("Cô chưa thấy lời nhắn mới của ba mẹ đâu con.", allow_cloud=False)
            return False
        if not enable_tts:
            print("Có thư ba mẹ. Bật loa rồi nhấn l để nghe.")
            return False
        # A parent letter is private by default: never send it to cloud TTS.
        message_id = getattr(letter_box, "pending_message_id", None)
        if not isinstance(message_id, (str, int)):
            message_id = None
        if speaker.say(f"Cô có lời nhắn của ba mẹ gửi cho con nè. {letter}", allow_cloud=False):
            letter_box.ack()
            letter_visible_until = monotonic() + 6.0
            letter_private_until = monotonic() + 30.0
            _schedule_parent_ack(message_id)
            return True
        print("Có thư ba mẹ. Cô đang bận hoặc loa chưa sẵn sàng, con thử lại sau nha.")
        return False

    def _execute_voice_command(command):
        """Apply one allowlisted command on the monitor thread; never execute raw transcript."""
        nonlocal care_chat, care_chat_turns, break_until, capture, capture_started
        nonlocal capture_result, pending_page_question, teach_mood, teach_mood_until
        nonlocal last_page_signature, quiet_after_activity_until
        nonlocal next_care_after_manual_break
        action = command.get("action") if isinstance(command, dict) else None
        question = command.get("question", "") if isinstance(command, dict) else ""
        hint = command.get("ack_hint", "") if isinstance(command, dict) else ""
        busy = capture is not None or llm_state["busy"]

        if action == "page_capture":
            if not enable_gate or tutor is None:
                print("Chế độ đọc trang vở đang tắt.")
                return False
            if busy:
                print("Cô đang xem bài trước; con đợi cô một xíu nha.")
                speaker.say("Cô đang xem bài trước; con đợi cô một xíu nha.", allow_cloud=False)
                return False
            care_chat = False
            brain_break.end_round()
            teach_back.end_round()
            teach_mood_until = 0.0
            pending_page_question = question.strip() or None
            _focus_detected_page()
            capture = CaptureRetry(retries=capture_retries)
            capture_started = time.perf_counter()
            capture_result = None
            quiet_after_activity_until = monotonic() + 10.0
            if hint:
                speaker.say(hint, allow_cloud=False)
            print("Đang chụp trang vở theo lời con; con giữ vở yên một chút nhé.", flush=True)
            return True

        if action == "read_letter":
            return _speak_pending_letter()

        if action == "start_quiz":
            if busy:
                print("Cô đang bận với lượt trước; mình chờ một chút nha.")
                return False
            care_chat = False
            teach_back.end_round()
            teach_mood_until = 0.0
            quiz = brain_break.start_round()
            break_until = max(break_until, monotonic() + 180.0)
            print(quiz["text"], flush=True)
            speaker.say(quiz["text"], allow_cloud=True)
            return True

        if action == "start_teach_back":
            if busy:
                print("Cô đang bận với lượt trước; mình chờ một chút nha.")
                return False
            care_chat = False
            brain_break.end_round()
            activity = teach_back.start_round()
            teach_mood, teach_mood_until = "thinking", monotonic() + 5.0
            print(f"\n{activity['text']}", flush=True)
            speaker.say(activity["text"], allow_cloud=True)
            return True

        if action == "private_chat_on":
            if busy:
                print("Cô đang xem bài trước; con đợi cô xíu nha.")
                speaker.say("Cô đang xem bài trước; con đợi cô xíu nha.", allow_cloud=False)
                return False
            brain_break.end_round()
            teach_back.end_round()
            teach_mood_until = 0.0
            care_chat = True
            care_chat_turns = 0
            if hint:
                speaker.say(hint, allow_cloud=False)
            return True

        if action == "private_chat_off":
            care_chat = False
            care_chat_turns = 0
            if hint:
                speaker.say(hint, allow_cloud=False)
            return True

        if action == "care_break":
            if busy:
                print("Cô đang bận với lượt trước; mình nghỉ ngay sau đó nha.")
                speaker.say("Cô đang bận một chút; xong lượt này cô nhắc con nghỉ nha.", allow_cloud=False)
                return False
            care_chat = False
            brain_break.end_round()
            teach_back.end_round()
            teach_mood_until = 0.0
            now = monotonic()
            play_care_event({"kind": "break", "mood": "break", "text": BREAK_TEXTS[0]}, now)
            next_care_after_manual_break = now + 600.0
            return True

        if action == "snooze":
            if speaker.quiet_seconds_remaining() <= 0:
                if hint:
                    speaker.say(hint, allow_cloud=False)
                speaker.toggle_quiet_mode()
            else:
                speaker.say("Cô vẫn yên lặng thêm một lát nha.", allow_cloud=False)
            return True

        if action == "new_session":
            if tutor is None or busy:
                print("Chưa thể mở phiên mới khi cô đang xử lý bài.")
                return False
            care_chat = False
            brain_break.end_round()
            teach_back.end_round()
            teach_mood_until = 0.0
            sid = tutor.start_new_session(reason="manual")
            teacher_mgr.reset_session()
            profile = sync_teacher_profile()
            speaker.clear_repeat()
            last_page_signature = None
            print(f"[SESSION] {sid} · 0 lượt (phiên mới — đã xoá ngữ cảnh bài cũ)")
            speaker.say(f"Mình sang bài mới với {profile['teacher_name']} nha con.", allow_cloud=True)
            return True

        if action == "repeat_last":
            if not speaker.repeat_last():
                speaker.say("Cô chưa có câu nào để đọc lại.", allow_cloud=False)
            return True

        return False
    teach_mood = ""
    teach_mood_until = 0.0
    face_renderer = RobotFaceRenderer()
    mic_state = {"state": "idle", "changed_at": 0.0, "last_error": ""}
    # Bé nói xong: im lặng, mặt "đang suy nghĩ"; chờ quá vài giây mới nói "Để cô nghĩ chút nha con."
    thinking_cue = ThinkingCue(env_threshold("ROBOT_THINKING_CUE_SECONDS", 4.0, 1.0, 15.0))
    stt_client = None
    mic_controller = None

    def mic_is_busy():
        return (not speaker.is_idle() or llm_state["busy"] or capture is not None
                or not followup_queue.empty())

    def on_mic_state(state):
        mic_state["state"] = state
        mic_state["changed_at"] = monotonic()
        if state == "listening":
            mic_state["last_error"] = ""
        if pi_auto and state in {"listening", "transcribing"}:
            print(f"[MIC] {state}", flush=True)

    def on_mic_error(message):
        # Lỗi thiết bị là an toàn để báo; không đưa nội dung lời bé vào log.
        mic_state["last_error"] = str(message or "Mic/STT error")[:64]
        print(f"[MIC] {message}", flush=True)

    def on_mic_transcript(text):
        """Chỉ đẩy transcript tạm vào hàng đợi chung; không ghi nội dung ra log/đĩa."""
        if not isinstance(text, str) or not text.strip():
            return
        mic_state["last_error"] = ""
        echo_checker = getattr(mic_listener_api, "is_self_echo", None)
        if callable(echo_checker) and echo_checker(
                text, getattr(speaker, "last_spoken_text", "")):
            print("[MIC] Bỏ qua tiếng vọng từ loa.", flush=True)
            return
        # Không nói "cô nghe rồi" ngay: mặt robot chuyển "đang suy nghĩ" khi LLM chạy; chỉ khi
        # chờ quá lâu mới nói một câu ngắn. Không áp dụng cho D6, tâm sự/đố vui hay lệnh điều khiển.
        wants_thinking_cue = (not check_escalation(text).get("needs_escalation")
                              and parse_robot_voice_command(text) is None
                              and not care_chat and not teach_back.round_open and not brain_break.round_open)
        mode = _input_mode(text)
        try:
            followup_queue.put_nowait((text.strip(), mode))
            if wants_thinking_cue:
                thinking_cue.start(monotonic())
            word_count = len(text.split())
            print(f"[MIC] Đã nhận tiếng nói ({word_count} từ); đang xử lý riêng tư.", flush=True)
        except queue.Full:
            print("[MIC] Hàng đợi đang bận; câu nói này chưa được xử lý.", flush=True)

    if mic_enabled or mic_auto:
        try:
            try:
                stt_client = WhisperSTTClient(cloud_stt=cloud_stt)
            except TypeError:
                # Keep tiny test doubles and older callers compatible during rollout.
                stt_client = WhisperSTTClient()
            backend = find_mic_backend()
            if not stt_client.available:
                print(f"🎙️ STT chưa sẵn sàng: {stt_client.last_error or 'cài faster-whisper hoặc kiểm tra ROBOT_STT_PYTHON'}")
            elif backend is None:
                print("🎙️ Chưa tìm thấy thiết bị/công cụ thu mic (pw-record, parec, arecord hoặc sounddevice).")
            else:
                warm_up_async = getattr(stt_client, "warm_up_async", None)
                if callable(warm_up_async):
                    # Tải Whisper ở worker nền để khởi động Pi 5 không khựng camera/HUD.
                    warm_up_async()
                mic_kwargs = {
                    "is_busy_fn": mic_is_busy,
                    "on_state": on_mic_state,
                    "on_error": on_mic_error,
                    "auto_listen": mic_auto,
                    "echo_guard_seconds": 1.1,
                    "language": "vi",
                    "allow_cloud_fn": lambda: (
                        cloud_stt and not care_chat and monotonic() >= letter_private_until
                    ),
                }
                try:
                    mic_controller = MicVoiceController(
                        stt_client, on_mic_transcript, **mic_kwargs,
                    )
                except TypeError:
                    # Temporary compatibility with a controller test double built against the old API.
                    mic_kwargs.pop("allow_cloud_fn", None)
                    mic_controller = MicVoiceController(
                        stt_client, on_mic_transcript, **mic_kwargs,
                    )
                mic_controller.start()
                stt_label = getattr(stt_client, "active_engine", "") or getattr(stt_client, "model_size", "offline")
                print(f"🎙️ Mic sẵn sàng ({backend[0]}, STT {stt_label}).")
                if cloud_stt:
                    print("☁️ Cloud STT đang bật: audio lời học tập có thể gửi tới Gemini; tắt bằng bỏ --cloud-stt.")
                if mic_auto:
                    print("   Bé nói sau khi cô đọc xong; cô sẽ tự dừng nghe khi con ngừng nói.")
        except Exception as error:
            print(f"🎙️ Không khởi tạo được mic/STT: {type(error).__name__}.")

    show_face = bool(pi_auto)
    show_xray = False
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
        page_raw_frame = raw_frame
        if secondary_cap is not None:
            secondary_ok, secondary_frame = secondary_cap.read()
            if secondary_ok and secondary_frame is not None and getattr(secondary_frame, "size", 0):
                if secondary_frame.shape[:2] != (h, w):
                    secondary_frame = cv2.resize(secondary_frame, (w, h), interpolation=cv2.INTER_AREA)
                page_raw_frame = secondary_frame.copy()
            else:
                print("⚠️ Camera phụ mất tín hiệu; tiếp tục phát hiện trang trên camera chính.", flush=True)
                try:
                    secondary_cap.release()
                except Exception:
                    pass
                secondary_cap = None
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
            if run_pose_inf and posture.get("alert"):
                for reason in posture.get("reasons") or ["other"]:
                    parent_report.record_posture(reason, now=monotonic())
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

        if log_metrics:
            metric_frames += 1
            metric_pose += int(enable_pose and run_pose_inf)
            metric_now = monotonic()
            elapsed = metric_now - metric_start
            if elapsed >= 60:
                try:
                    with open("/sys/class/thermal/thermal_zone0/temp", encoding="ascii") as temp_file:
                        temperature = f"{int(temp_file.read()) / 1000:.1f}"
                except (OSError, ValueError):
                    temperature = "NA"
                print(f"[METRICS] mode={'+'.join(mode_label)} camera={camera} size={w}x{h} "
                      f"interval_s={elapsed:.1f} fps={metric_frames / elapsed:.2f} "
                      f"pose_fps={metric_pose / elapsed:.2f} cpu_c={temperature}", flush=True)
                metric_start = metric_now
                metric_frames = metric_pose = 0

        if enable_attention:
            _process_attention(frame, h, w, face_detector, publisher,
                               drowsy_tracker, distract_tracker, run_attn_inf, face_cache, speaker, announce, min_ear,
                               no_face_seconds, parent_report)

        warped = None
        if enable_gate:
            corners, warped, stability = _process_page_and_gate(
                frame, page_raw_frame, h, w, stability_det, last_gate_res,
                auto_anonymize, anonymize_mode, run_page_inf, page_cache,
                face_result=face_cache.get("result") if secondary_cap is None else None,
            )
            if run_page_inf:
                if warped is not None and stability.get("is_stable", False):
                    page_burst.push(trim_outer_finger_margin(warped))
                else:
                    # Do not let a prior page/frame survive a detected movement or page loss.
                    page_burst.clear()
            # Tự động quét Cổng riêng tư khi trang vở thật đứng yên đủ 1.0s (cooldown 2.0s)
            if capture is None and stability["is_stable"] and warped is not None and now - last_auto_gate_time > 2.0:
                last_auto_gate_time = now
                last_gate_res = privacy_gate.evaluate_image(
                    warped, auto_anonymize=auto_anonymize, anonymize_mode=anonymize_mode
                )

            hands_free_ready = (
                hands_free and capture is None and not llm_state["busy"] and not care_chat
                and not teach_back.round_open and not brain_break.round_open
                and followup_queue.empty() and speaker.is_idle()
                and stability.get("is_stable", False) and warped is not None
            )
            if hands_free_ready:
                candidate_signature = page_signature(warped)
                hands_free_now = monotonic()
                if _hands_free_capture_is_due(
                        enabled=hands_free, gate_enabled=enable_gate,
                        capture_active=capture is not None, llm_busy=llm_state["busy"],
                        care_chat_active=care_chat, teach_back_active=teach_back.round_open,
                        brain_break_active=brain_break.round_open,
                        pending_followup=not followup_queue.empty(), speaker_idle=speaker.is_idle(),
                        page_stable=stability.get("is_stable", False), page_available=warped is not None,
                        page_is_new=pages_differ(last_page_signature, candidate_signature),
                        privacy_safe=bool(last_gate_res.get("is_safe")),
                        now=hands_free_now, last_capture_at=last_hands_free_capture_at,
                        cooldown=12.0,
                ):
                    _focus_detected_page()
                    capture = CaptureRetry(retries=capture_retries)
                    capture_started = time.perf_counter()
                    capture_result = None
                    last_hands_free_capture_at = hands_free_now
                    print("[HANDS-FREE] Thấy trang mới đứng yên — cô tự chụp và kiểm tra riêng tư nha.", flush=True)

        cv2.putText(frame, f"FPS: {smoothed_fps:.1f}  Mode: {'+'.join(mode_label)}",
                    (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (255, 255, 255), 2)
        mic_error = mic_state.get("last_error", "")
        mic_label = (f"CANH BAO: {mic_error}" if mic_error else
                     "DANG NGHE" if mic_state["state"] == "listening" else
                     "DANG XU LY" if mic_state["state"] == "transcribing" else
                     "SAN SANG" if mic_controller is not None else "TAT")
        teacher_profile = teacher_mgr.snapshot()
        language_label = "VI/EN" if teacher_profile["effective_bilingual"] else "VI"
        teacher_label = (f"{teacher_profile['teacher_name']} | {teacher_profile['short_label']} | "
                         f"{language_label} [{teacher_profile['hotkey']}]")
        for label, y, color in (
                (teacher_label, 30, (255, 220, 170)),
                (f"[MIC] {mic_label}", 55,
                 (0, 180, 255) if mic_error else
                 (120, 255, 150) if mic_label != "TAT" else (160, 160, 160))):
            text_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 2)[0][0]
            cv2.putText(frame, label, (max(20, w - text_width - 20), y),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.48, color, 2)
        if tutor and (llm_state["busy"] or llm_state["status"]):
            if llm_state["busy"]:
                llm_text = "AI: dang doc trang vo..."
            else:
                llm_text = (f"AI: {llm_state['status']} ({format_latency(llm_state.get('latency_ms'))})"
                            " - xem console")
            cv2.putText(frame, llm_text, (20, 218), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
            cv2.putText(frame, f"Phien: {tutor.session_id} ({tutor.turns} luot)", (20, 241),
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
        cue_text = thinking_cue.poll(
            visual_now,
            waiting=llm_state["busy"] or capture is not None or not followup_queue.empty(),
            can_speak=speaker.is_idle())
        if cue_text:
            speaker.say(cue_text, allow_cloud=False, remember=False)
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

        # Worker threads return only bounded aggregate metadata, never child text.
        while True:
            try:
                report_event = parent_report_events.get_nowait()
            except queue.Empty:
                break
            if report_event and report_event[0] == "study_turn":
                _, teacher_id, subject, had_page = report_event
                parent_report.record_study_turn(
                    teacher_id, subject, had_page=had_page, now=visual_now,
                )

        cur_sid = getattr(tutor, "session_id", None) if tutor is not None else None
        warning = parent_report.health_warning_needed(visual_now)
        if warning:
            report = dict(parent_report.build_report(visual_now))
            report["report_type"] = "HEALTH_ALERT"
            if cur_sid:
                report["session_id"] = cur_sid
            publisher.send_parent_report(report, warning)

        if parent_report.should_emit_session_end(visual_now):
            report = parent_report.end_session(visual_now)
            if report:
                report = dict(report)
                report["report_type"] = "SESSION_END"
                if cur_sid:
                    report["session_id"] = cur_sid
                publisher.send_parent_report(report, report["summary_text"])
        elif parent_report.should_emit_periodic(visual_now):
            report = dict(parent_report.build_report(visual_now))
            report["report_type"] = "PERIODIC"
            if cur_sid:
                report["session_id"] = cur_sid
            publisher.send_parent_report(report, report["summary_text"])

        if visual_now >= settings_sync["next_at"] and not settings_sync["busy"]:
            settings_sync["busy"] = True
            interval = 5.0 if settings_sync["cfg"].get("source") != "backend_api" else 60.0
            settings_sync["next_at"] = visual_now + interval
            try:
                threading.Thread(target=_sync_settings_worker, args=(), daemon=True).start()
            except Exception:
                settings_sync["busy"] = False

        if parent_poll_enabled and visual_now >= parent_poll["next_at"]:
            if not parent_poll["busy"]:
                parent_poll["busy"] = True
                parent_poll["next_at"] = visual_now + 30.0
                try:
                    threading.Thread(target=_poll_parent_messages, daemon=True).start()
                except Exception:
                    parent_poll["busy"] = False
        while True:
            try:
                remote_message = parent_message_queue.get_nowait()
            except queue.Empty:
                break
            message_id = remote_message.get("id")
            accepted = letter_box.ingest_remote_message(
                message_id,
                remote_message.get("content", ""),
                remote_message.get("sender_label", ""),
            )
            if accepted:
                # Set the pending item now so the companion face shows the envelope.
                letter_box.peek()
            elif (message_id is not None
                  and str(message_id) in getattr(letter_box, "seen_remote_ids", ())
                  and not letter_box.is_remote_pending(message_id)):
                # Retry a server ACK if the message was already spoken before a network failure.
                _schedule_parent_ack(message_id)
        if (auto_read_letter and enable_tts and letter_box.pending
                and letter_box.pending_is_remote
                and not quiet_remaining and capture is None and not llm_state["busy"]
                and not care_chat and not teach_back.round_open and not brain_break.round_open
                and followup_queue.empty() and speaker.is_idle()):
            _speak_pending_letter()
        _draw_monitor_alerts(frame, alerts, visual_now)
        if show_face and visual_now >= next_face_frame:
            visual_nudge = any(expiry > visual_now for _, expiry in alerts.values())
            mood = ("listening" if mic_state["state"] == "listening" else
                    "snooze" if quiet_remaining else "thinking" if llm_state["busy"] else
                    "care" if care_chat else care_mood if visual_now < care_mood_until else
                    "break" if visual_now < break_until else "praise" if visual_now < praise_until else
                    "nudge" if visual_nudge else
                    teach_mood if visual_now < teach_mood_until else
                    "letter" if letter_box.pending_is_remote or visual_now < letter_visible_until else "idle")
            cv2.imshow("Mat Robot", face_renderer.render(
                mood=mood, now=visual_now, snooze_seconds=quiet_remaining,
                visual_nudge=visual_nudge,
                teacher_name=teacher_profile["teacher_name"],
                theme=teacher_profile["face_color"],
                bilingual=teacher_profile["effective_bilingual"],
            ))
            next_face_frame = visual_now + 1.0 / 6.0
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
        elif key == ord('m') and mic_controller is not None:
            if mic_controller.trigger_once():
                print("🎙️ Cô đang nghe con nói; con nói xong nghỉ một chút là cô nhận câu nha.", flush=True)
            else:
                error_text = getattr(mic_controller, "last_error", "")
                print(f"🎙️ Mic chưa sẵn sàng hoặc đang bận. {error_text or 'Kiểm tra thiết bị mic/STT.'}", flush=True)
        elif ord('1') <= key <= ord('6'):
            info = teacher_mgr.select_by_hotkey(chr(key))
            if info is not None:
                profile = speak_teacher_handoff(info)
                print(f"[GIÁO VIÊN] {profile['teacher_name']} · {profile['short_label']} · "
                      f"{'VI/EN' if profile['effective_bilingual'] else 'VI'} (đã chọn thủ công)")
        elif key == ord('k'):
            info = teacher_mgr.cycle_teacher()
            profile = speak_teacher_handoff(info)
            print(f"[GIÁO VIÊN] {profile['teacher_name']} · {profile['short_label']} · "
                  f"{'VI/EN' if profile['effective_bilingual'] else 'VI'}")
        elif key == ord('u'):
            teacher_mgr.cycle_bilingual()
            profile = sync_teacher_profile()
            mode_name = {
                "auto": "tự nhận biết ngôn ngữ",
                "vi": "chỉ tiếng Việt",
                "bilingual": "song ngữ Việt–Anh",
            }.get(profile["bilingual_setting"], "tự nhận biết ngôn ngữ")
            print(f"[NGÔN NGỮ] Đã chuyển sang {mode_name}.")
            who = profile["salutation"].capitalize()
            speaker.say(f"{who} đã đổi cách nói sang {mode_name} nha con.", allow_cloud=True)
        elif key == ord('r'):
            if not care_busy and not quiet_remaining:
                now = monotonic()
                play_care_event({"kind": "break", "mood": "break", "text": BREAK_TEXTS[0]}, now)
                next_care_after_manual_break = now + 600.0
        elif key == ord('l'):
            if capture is None and not llm_state["busy"] and speaker.is_idle() and not care_chat and not brain_break.round_open:
                _speak_pending_letter()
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
        elif enable_gate and key == ord('a'):
            auto_anonymize = not auto_anonymize
            print(f"🔄 Chế độ Auto-Anonymize (Tự động xóa mặt): {'BẬT' if auto_anonymize else 'TẮT (Chặn nghiêm ngặt)'}")
            # Cập nhật lại ngay cửa sổ phụ nếu đã có ảnh chụp
            if last_captured_target is None:
                last_capture_is_page = warped is not None
                last_captured_target = (warped if last_capture_is_page else page_raw_frame).copy()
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
                last_captured_target = (warped if last_capture_is_page else page_raw_frame).copy()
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
                teacher_mgr.reset_session()
                profile = sync_teacher_profile()
                speaker.clear_repeat()
                last_page_signature = None
                print(f"[SESSION] {sid} · 0 lượt (phiên mới — đã xoá ngữ cảnh bài cũ)")
                if was_busy:
                    print("   ⏳ Lượt AI đang chờ sẽ trả lời xong nhưng KHÔNG được ghi vào phiên mới.")
                speaker.say(f"Mình sang bài mới với {profile['teacher_name']} nha con.", allow_cloud=True)
        elif enable_gate and key == ord('c') and not care_chat:
            brain_break.end_round()
            teach_back.end_round()
            teach_mood_until = 0.0
            if capture is not None or llm_state["busy"]:
                print("Cô đang xem bài trước. Con đợi cô một xíu nha.")
            elif check_escalation(page_question)["needs_escalation"]:
                message = "Cô đang nghe con. Con có thể kể với ba mẹ hoặc thầy cô mà con tin để được giúp nha."
                print(message)
                parent_report.record_escalation(now=monotonic())
                speaker.say(message)
                llm_state.update(busy=True, status="")
                threading.Thread(target=_send_escalation_in_background,
                                 args=(publisher, llm_state), daemon=True).start()
            else:
                _focus_detected_page()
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
                last_captured_target = (warped if last_capture_is_page else page_raw_frame).copy()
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
                _start_followup(
                    question, tutor, publisher, speaker, llm_state,
                    parent_report=parent_report,
                )
            elif (voice_command := parse_robot_voice_command(question)) is not None:
                _execute_voice_command(voice_command)
            elif reply_mode == "page_capture" and enable_gate:
                pending_page_question = question
                _focus_detected_page()
                capture = CaptureRetry(retries=capture_retries)
                capture_started = time.perf_counter()
                capture_result = None
                print("Đang lấy nét trang vở cho câu con vừa hỏi; con giữ vở yên xíu nha.", flush=True)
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
            elif not care_chat and is_repeat_request(question):
                if not speaker.repeat_last():
                    print("Cô chưa có câu nào để đọc lại.")
            else:
                teach_back.end_round()
                teach_mood_until = 0.0
                teacher_info = teacher_mgr.observe_user_text(question)
                profile = speak_teacher_handoff(teacher_info)
                if not teacher_info.get("command_only", False):
                    _start_followup(
                        question, tutor, publisher, speaker, llm_state,
                        system_prompt=teacher_mgr.build_system_prompt(),
                        salutation=profile["salutation"],
                        report_events=parent_report_events,
                        teacher_id=profile.get("teacher_id"),
                        subject=profile.get("subject", ""),
                        parent_report=parent_report,
                    )

        if capture is None:
            continue

        # Chọn ảnh nét nhất trong burst RAM; pop_best xóa buffer ngay sau mỗi lần thử.
        capture_now = time.perf_counter()
        candidate = None
        if run_page_inf and capture_now >= capture.next_frame_at:
            candidate, _burst_score = page_burst.pop_best()
            if candidate is None and warped is not None:
                candidate = trim_outer_finger_margin(warped)
        if (candidate is None and capture_now - capture_started >= 1.5
                and capture_now >= capture.next_frame_at):
            candidate = _center_page_candidate(page_raw_frame)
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
        page_burst.clear()
        quiet_after_activity_until = monotonic() + 10.0
        if result and result["is_safe"] and result.get("sanitized_image") is not None:
            # Đổi sang trang KHÁC thì mở phiên mới để không nhớ lẫn bài cũ (issue #21).
            if tutor is not None:
                current_signature = page_signature(result["sanitized_image"])
                if pages_differ(last_page_signature, current_signature):
                    sid = tutor.start_new_session(reason="page")
                    teacher_mgr.reset_session()
                    sync_teacher_profile()
                    speaker.clear_repeat()
                    print(f"[SESSION] {sid} · 0 lượt (đổi trang vở)")
                last_page_signature = current_signature
            question_for_page = pending_page_question or page_question
            pending_page_question = None
            page_teacher_info = teacher_mgr.observe_user_text(question_for_page)
            page_profile = speak_teacher_handoff(page_teacher_info)
            optimized = optimize_for_llm(
                result["sanitized_image"], max_width=1440, jpeg_quality=94,
                preset="high_accuracy",
            )
            llm_state.update(busy=True, status="")
            threading.Thread(
                target=_ask_llm_in_background,
                args=(tutor, publisher, optimized["image_bytes"], optimized["estimated_tokens"],
                      question_for_page, capture_started, llm_state, speaker,
                      teacher_mgr.build_system_prompt(), page_profile["salutation"],
                      parent_report_events, page_profile.get("teacher_id"),
                      page_profile.get("subject", "")),
                daemon=True,
            ).start()
        else:
            blocked = capture_result or {
                "status_code": "PAGE_NOT_FOUND",
                "reason": "Không có khung trang vở phù hợp để chụp.",
            }
            pending_page_question = None
            profile = teacher_mgr.snapshot()
            message = capture_guidance_phrase(blocked.get("status_code"), profile.get("salutation", "cô"))
            announce(355, f"CHUP TRANG: {blocked['status_code']}", message)
            speaker.say(message)
            threading.Thread(target=publisher.send_privacy_block,
                             args=(blocked["status_code"], blocked["reason"]), daemon=True).start()

    final_report = parent_report.end_session(monotonic())
    if final_report:
        final_report = dict(final_report)
        final_report["report_type"] = "SESSION_END"
        cur_sid = getattr(tutor, "session_id", None) if tutor is not None else None
        if cur_sid:
            final_report["session_id"] = cur_sid
        publisher.send_parent_report(final_report, final_report["summary_text"])
    if mic_controller is not None:
        mic_controller.close()
    if stt_client is not None:
        stt_client.close()
    if page_burst is not None:
        page_burst.clear()
    speaker.close()
    cap.release()
    if secondary_cap is not None:
        secondary_cap.release()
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
    parser.add_argument("--camera", choices=("webcam", "picamera2"), default=None,
                        help="Nguồn camera: webcam USB hoặc Pi Camera qua Picamera2 (mặc định webcam; --pi-auto mặc định Pi Camera)")
    parser.add_argument("--camera-index", type=int, default=None,
                        help="Index camera chính (mặc định AI_CAMERA_INDEX hoặc 0)")
    parser.add_argument("--secondary-camera-index", type=int, default=None,
                        help="Index camera phụ tùy chọn để đọc trang vở; mặc định AI_SECONDARY_CAMERA_INDEX hoặc tắt")
    parser.add_argument("--log-metrics", action="store_true",
                        help="In FPS monitor, FPS pose và nhiệt độ CPU mỗi phút")
    parser.add_argument("--hands-free", action="store_true",
                        help="Tự chụp trang vở mới khi đứng yên ổn định (vẫn qua Privacy Gate)")
    parser.add_argument("--mic", action="store_true",
                        help="Bật micro/STT offline; nhấn phím 'm' để nói một câu")
    parser.add_argument("--mic-auto", action="store_true",
                        help="Tự lắng nghe offline khi robot rảnh (ngụ ý --mic)")
    parser.add_argument("--cloud-stt", action="store_true",
                        help="Cho phép Gemini nhận dạng audio khi được mic cho phép (mặc định STT offline)")
    parser.add_argument("--auto-read-letter", action="store_true",
                        help="Tự đọc thư ba mẹ khi hệ thống rảnh (luôn offline; hands-free cũng bật chế độ này)")
    group.add_argument("--pi-auto", "--robot-auto", dest="pi_auto", action="store_true",
                       help="Pi 5 tự chạy đủ POSE/ATTENTION/GATE + hands-free + mic-auto + tự đọc thư; vẫn giữ phím test")
    args = parser.parse_args()

    common = {"save_samples": args.save_samples, "page_question": args.question,
              "capture_retries": args.capture_retries, "enable_tts": not args.no_tts,
              "camera": args.camera or ("picamera2" if args.pi_auto else "webcam"),
              "camera_index": args.camera_index,
              "secondary_camera_index": args.secondary_camera_index,
              "log_metrics": args.log_metrics,
              "hands_free": args.hands_free or args.pi_auto,
              "mic_enabled": args.mic or args.mic_auto or args.pi_auto,
              "mic_auto": args.mic_auto or args.pi_auto,
              "cloud_stt": args.cloud_stt,
              "auto_read_letter": args.auto_read_letter or args.pi_auto,
              "pi_auto": args.pi_auto}
    if args.pi_auto:
        run_monitor(enable_pose=True, enable_attention=True, enable_gate=True, **common)
    elif args.pose:
        run_monitor(enable_pose=True,  enable_attention=False, enable_gate=False, **common)
    elif args.attention:
        run_monitor(enable_pose=False, enable_attention=True,  enable_gate=False, **common)
    elif args.gate:
        run_monitor(enable_pose=False, enable_attention=False, enable_gate=True,  **common)
    else:
        run_monitor(enable_pose=True,  enable_attention=True,  enable_gate=True,  **common)
