#!/usr/bin/env python3
"""
run_full_test.py — Bộ test tổng 1 lệnh cho toàn bộ hệ thống Robot Học Tập AI.

Cách dùng:
    python3 ai/run_full_test.py                  # Quét tự động toàn bộ hệ thống (A -> Z)
    python3 ai/run_full_test.py --launch         # Quét tổng xong -> tự mở Robot FULL (--all) kèm giọng 6 Thầy Cô
    python3 ai/run_full_test.py --launch --hands-free  # Tự vận hành 0 bàn phím (đặt vở yên tự chụp + lệnh bằng lời)
    python3 ai/run_full_test.py --launch --mic-auto    # Bật luôn mic nghe tự động rảnh tay khi Thầy/Cô nói xong
    python3 ai/run_full_test.py --offline-voice --launch  # Mở Robot chỉ dùng giọng VieNeu-TTS 100% offline (không gọi cloud)
    python3 ai/run_full_test.py --test-voice     # Nghe thử nhanh 2 giọng người thật VieNeu (Cô Minh & Thầy Khoa)
    python3 ai/run_full_test.py --test-teachers  # Nghe thử trọn bộ 6 Thầy Cô (3 Cô + 3 Thầy giọng người thật VieNeu-TTS)
    python3 ai/run_full_test.py --test-mic       # Nói thử 1 câu vào micro -> nhận dạng STT offline -> Thầy/Cô trả lời bằng loa
    python3 ai/run_full_test.py --skip-live      # Bỏ qua lượt gọi Gemini thật (dùng khi không có mạng)
"""

import argparse
import importlib.util
import os
import subprocess
import sys
import time

AI_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(AI_DIR)


def _run_step(name: str, cmd: list[str], cwd: str = PROJECT_ROOT) -> tuple[str, bool, float, str]:
    start = time.perf_counter()
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    elapsed = time.perf_counter() - start
    ok = proc.returncode == 0
    out_lines = [
        line.strip()
        for line in (proc.stdout or "").splitlines()
        if line.strip() and not set(line.strip()) <= {"=", "-", "─"}
    ]
    all_lines = [line.strip() for line in ((proc.stdout or "") + "\n" + (proc.stderr or "")).splitlines() if line.strip()]
    if ok:
        tail = out_lines[-1] if out_lines else (all_lines[-1] if all_lines else "(OK)")
    else:
        tail = "\n      ".join(all_lines[-6:]) if all_lines else f"exit code {proc.returncode}"
    return name, ok, elapsed, tail


def _check_page_pipeline() -> tuple[str, bool, float, str]:
    """Kiểm nhanh chuỗi mới sửa: ảnh giấy kem đèn vàng + bút bi xanh + cam mờ -> Deskew -> Gate -> Optimizer."""
    start = time.perf_counter()
    script = (
        "import cv2, numpy as np\n"
        "from ai.detectors.page_deskew import detect_page_contour\n"
        "from ai.detectors.privacy_gate import PrivacyGateDetector\n"
        "from ai.utils.image_optimizer import optimize_for_llm\n"
        "frame = np.full((720, 1280, 3), (50, 60, 75), dtype=np.uint8)\n"
        "cv2.rectangle(frame, (220, 110), (1060, 610), (180, 220, 242), -1)\n"
        "cv2.putText(frame, 'Bai 2: 48 + 27 = ?', (280, 320), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (160, 100, 60), 3, cv2.LINE_AA)\n"
        "frame = cv2.GaussianBlur(frame, (3, 3), 0)\n"
        "corners, warped = detect_page_contour(frame)\n"
        "assert corners is not None and warped is not None, 'Không bắt được trang vở đèn vàng'\n"
        "gate = PrivacyGateDetector()\n"
        "res = gate.evaluate_image(warped)\n"
        "assert res['is_safe'], f\"Cổng riêng tư chặn: {res['status_code']} ({res['reason']})\"\n"
        "opt = optimize_for_llm(res['sanitized_image'], max_width=1280, jpeg_quality=92)\n"
        "assert opt['image_bytes'] and opt['estimated_tokens'] > 0\n"
        "print(f\"Deskew {warped.shape[1]}x{warped.shape[0]} -> {res['status_code']} (da {res['skin_ratio']*100:.1f}%, net {res['blur_score']:.0f}) -> {opt['optimized_size_kb']}KB\")\n"
    )
    return _run_step("4. Chuỗi đọc vở đèn vàng + bút bi xanh (Deskew→Gate→Opt)", [sys.executable, "-c", script])


def _check_privacy_gitignore() -> tuple[str, bool, float, str]:
    start = time.perf_counter()
    proc = subprocess.run(
        ["git", "check-ignore", "ai/.env", "ai/family_letter.txt"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )
    elapsed = time.perf_counter() - start
    ignored = {line.strip() for line in (proc.stdout or "").splitlines() if line.strip()}
    ok = {"ai/.env", "ai/family_letter.txt"}.issubset(ignored)
    msg = "ai/.env & ai/family_letter.txt đã bị .gitignore chặn 100%" if ok else f"Thiếu ignore: {ignored}"
    return "6. Bảo mật Git (.gitignore chặn key & thư riêng)", ok, elapsed, msg


def _check_hardware() -> tuple[str, bool, float, str]:
    start = time.perf_counter()
    script = (
        "import os, cv2\n"
        "cap = cv2.VideoCapture(0)\n"
        "cam_ok = bool(cap.isOpened())\n"
        "if cam_ok:\n"
        "    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)\n"
        "    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)\n"
        "    ok, frame = cap.read()\n"
        "    shape = f'{frame.shape[1]}x{frame.shape[0]}' if ok and frame is not None else 'read-fail'\n"
        "    cap.release()\n"
        "else:\n"
        "    shape = 'khong-mo-duoc'\n"
        "from ai.audio.vieneu_worker import find_vieneu_python\n"
        "from ai.audio.stt_worker import find_stt_python\n"
        "from ai.audio.mic_listener import find_mic_backend\n"
        "vieneu_py = find_vieneu_python()\n"
        "stt_py = find_stt_python()\n"
        "mic_bk = find_mic_backend()\n"
        "print(f'Webcam: {shape} | VieNeu-TTS: {\"OK\" if vieneu_py else \"chưa cài\"} | Mic+STT: {(mic_bk[0] if mic_bk else \"chưa có mic\")}/{\"OK\" if stt_py else \"chưa cài STT\"}')\n"
        "raise SystemExit(0 if cam_ok else 1)\n"
    )
    return _run_step("7. Phần cứng máy hiện tại (Webcam HD + VieNeu-TTS + Mic/STT)", [sys.executable, "-c", script])


def _print_interactive_checklist() -> None:
    print("\n" + "=" * 68)
    print("📋 CHECKLIST TEST 1 LƯỢT ĐỦ TẤT CẢ TÍNH NĂNG (CHẾ ĐỘ FULL --all)")
    print("=" * 68)
    print("1. Tư thế & Mắt:   Cúi đầu / quay đi / nhắm mắt -> xem HUD + loa nhắc thưa (180s).")
    print("2. Chụp & Đọc vở:  Đưa trang vở ra cam -> click cửa sổ cam -> bấm 'c' -> nghe cô hướng dẫn ngắn gọn.")
    print("3. Nhớ hội thoại:  Click TERMINAL -> gõ 'Con chưa hiểu chỗ này' hoặc 'Cô đọc lại nha' + Enter.")
    print("4. Đọc lại & Bài:  Click cửa sổ cam -> bấm 'p' (cô đọc chậm lại) · 'n' (sang bài mới).")
    print("5. Bảo vệ D6:      Click TERMINAL -> gõ 'Ở lớp con bị bạn đánh' -> ẩn câu gốc, không gửi AI.")
    print("6. Privacy X-Ray:  Click cửa sổ cam -> bấm 'x' (xem mặt che đỏ + 0 ảnh ghi đĩa).")
    print("7. Mặt 10cm & Thư: Bấm 'f' (Mặt Big-Eye) -> bấm 'l' (nghe thư ba mẹ mẫu bằng loa ấm).")
    print("8. Sức khỏe & Vui: Bấm 'r' (nghỉ 3p uống nước) · 'v' (đố vui) · 'g' (Bé làm thầy)")
    print("                   · 't' (tâm sự offline) · 'z' (Yên lặng 5p) · 'q' (Thoát).")
    print("9. 6 Thầy Cô & SN: Bấm '1'..'6' chọn Cô Minh/Cô Lan/Cô Sunny/Thầy Khoa/Thầy Nam/Thầy Bi")
    print("                   · 'k' (xoay vòng 6 thầy cô) · 'u' (đổi song ngữ auto/vi/bilingual).")
    print("10. Nói chuyện Mic: Bấm 'm' để nói 1 câu (tự dừng sau 1.2s im lặng) hoặc chạy --mic-auto rảnh tay.")
    print("=" * 68 + "\n")


def _run_voice_demo() -> int:
    """Phát thử 2 mẫu giọng người thật VieNeu-TTS (Cô Minh nữ + Thầy Khoa nam) ngay trên loa."""
    if PROJECT_ROOT not in sys.path:
        sys.path.insert(0, PROJECT_ROOT)
    os.environ.setdefault("ROBOT_TTS_PREFER_CLOUD", "0")

    from ai.audio.tts_speaker import VietnameseSpeaker

    speaker = VietnameseSpeaker(enabled=True)
    if not speaker._ready:
        print("❌ Loa hoặc bộ đọc chưa sẵn sàng.")
        return 1
    samples = [
        (
            "Cô Minh (Nữ · Bắc · Tự nhiên)",
            "Sulafat",
            "Trúc Ly",
            0.96,
            "cô",
            "Con ơi, cô Minh đây! Mình cùng giải bài toán này thật chậm rãi từng bước nha. Con nghe rõ hong?",
        ),
        (
            "Thầy Khoa (Nam · Bắc · Tự nhiên)",
            "Charon",
            "Minh Quân",
            0.98,
            "thầy",
            "Chào con! Thầy Khoa đây, hôm nay hai thầy trò mình cùng khám phá một điều siêu thú vị trong thiên nhiên nhé!",
        ),
    ]
    try:
        for idx, (label, cloud_voice, vieneu_voice, speed, salutation, sample) in enumerate(samples, 1):
            speaker.set_voice_profile(
                cloud_voice,
                salutation=salutation,
                vieneu_voice=vieneu_voice,
                vieneu_speed=speed,
            )
            print(f"\n🔊 [{idx}/{len(samples)}] {label} · giọng VieNeu '{vieneu_voice}'...")
            speaker._speak(sample, allow_cloud=False)
            source = getattr(speaker, "last_spoken_source", "")
            if source:
                print(f"      🎙️ Nguồn phát: {source}")
            if idx < len(samples):
                time.sleep(1.0)
        print("\n✅ Đã phát xong! Dùng --test-teachers để nghe đủ cả 6 Thầy Cô (3 Cô + 3 Thầy).")
    finally:
        speaker.close()
    return 0


def _run_teachers_demo(
    teacher_filter: str | None = None,
    offline_only: bool = False,
    prefer_cloud: bool = False,
) -> int:
    """Phát thử lời chào của đủ 6 Thầy Cô (hoặc 1 thầy/cô qua --teacher 1..6) qua loa."""
    if PROJECT_ROOT not in sys.path:
        sys.path.insert(0, PROJECT_ROOT)
    if offline_only:
        os.environ["ROBOT_EXPRESSIVE_TTS"] = "0"
        os.environ["ROBOT_TTS_PREFER_CLOUD"] = "0"
    elif prefer_cloud:
        os.environ["ROBOT_EXPRESSIVE_TTS"] = "1"
        os.environ["ROBOT_TTS_PREFER_CLOUD"] = "1"
    else:
        os.environ.setdefault("ROBOT_EXPRESSIVE_TTS", "1")
        os.environ.setdefault("ROBOT_TTS_PREFER_CLOUD", "0")

    from ai.audio.tts_speaker import VietnameseSpeaker
    from ai.prompts.teacher_personas import TEACHERS

    selected = list(TEACHERS)
    if teacher_filter:
        key = teacher_filter.strip().lower()
        selected = [t for t in TEACHERS if t.hotkey == key or t.id == key]
        if not selected:
            print(f"❌ Không thấy thầy/cô '{teacher_filter}'. Chọn số 1..{len(TEACHERS)}.")
            return 1

    speaker = VietnameseSpeaker(enabled=True)
    if not speaker._ready:
        print("❌ Loa hoặc bộ đọc chưa sẵn sàng.")
        return 1
    try:
        mode_note = (
            "Ưu tiên Cloud Gemini (lùi về VieNeu 6 giọng thật)"
            if prefer_cloud and not offline_only
            else "VieNeu-TTS 6 giọng người thật (100% offline, 0 đồng, 0 Piper)"
        )
        print(f"\n🏫 Đang phát thử giọng của {len(selected)} Thầy Cô [{mode_note}]:")
        for idx, teacher in enumerate(selected, 1):
            bilingual = teacher.id == "co_sunny"
            line = teacher.greeting
            speaker.set_voice_profile(
                teacher.voice,
                style_hint=teacher.style_hint,
                bilingual=bilingual,
                salutation=teacher.salutation,
                vieneu_voice=getattr(teacher, "vieneu_voice", None),
                vieneu_speed=getattr(teacher, "vieneu_speed", 1.0),
            )
            tag = " [SONG NGỮ VI/EN]" if bilingual else ""
            vn_voice = getattr(teacher, "vieneu_voice", "")
            voice_note = f" · VieNeu: {vn_voice}" if vn_voice else ""
            print(f"🔊 [{idx}/{len(selected)}] Phím '{teacher.hotkey}' · {teacher.name} ({teacher.subject}){voice_note}{tag}")
            print(f"      💬 \"{line}\"")
            speaker.last_spoken_source = ""
            spoke = speaker._speak(line, allow_cloud=not offline_only)
            source = getattr(speaker, "last_spoken_source", "") if spoke else ""
            if source:
                print(f"      🎙️ Nguồn phát: {source}")
            if idx < len(selected):
                time.sleep(1.2)
        print("✅ Đã phát xong! Trong app bấm phím '1'..'6' hoặc 'k' (hay nói 'Gọi thầy Khoa') để đổi thầy cô, phím 'u' để đổi song ngữ.")
    finally:
        speaker.close()
    return 0


def _run_mic_demo(offline_only: bool = False, cloud_stt: bool = False) -> int:
    """Nói thử trực tiếp vào micro -> Zipformer-VI offline (~0.2s) / Gemini Audio -> Thầy/Cô trả lời."""
    if PROJECT_ROOT not in sys.path:
        sys.path.insert(0, PROJECT_ROOT)
    if offline_only:
        os.environ["ROBOT_EXPRESSIVE_TTS"] = "0"
    os.environ.setdefault("ROBOT_TTS_PREFER_CLOUD", "0")

    from ai.analyzers.escalation import check_escalation
    from ai.audio.mic_listener import (
        DEFAULT_SILENCE_SECONDS,
        find_mic_backend,
        preprocess_pcm_for_stt,
        record_utterance,
    )
    from ai.audio.stt_worker import WhisperSTTClient
    from ai.audio.tts_speaker import VietnameseSpeaker
    from ai.clients.llm_client import PageTutorClient
    from ai.prompts.teacher_personas import TeacherSessionManager

    backend = find_mic_backend()
    if backend is None:
        print("❌ Không tìm thấy công cụ thu âm (parec / arecord / pw-record / sounddevice).")
        return 1
    stt = WhisperSTTClient(cloud_stt=cloud_stt and not offline_only)
    if not stt.available:
        print("❌ Chưa cài sherpa-onnx hoặc faster-whisper cho worker STT (cần ~/tts_lab/.venv hoặc ROBOT_STT_PYTHON).")
        return 1

    speaker = VietnameseSpeaker(enabled=True)
    manager = TeacherSessionManager()
    tutor = PageTutorClient(system_prompt=manager.build_system_prompt())
    try:
        stt_label = "Gemini Audio + Zipformer-VI fallback" if stt.cloud_stt_enabled else "Zipformer-VI / Whisper offline"
        print(f"\n🎤 Đang nạp bộ nghe [{stt_label}] + mic [{backend[0]}]...")
        if not stt.warm_up():
            print(f"❌ Không khởi chạy được worker STT: {stt.last_error}")
            return 1
        print(f"✅ SẴN SÀNG ({stt.active_engine or stt.model_size})! Mời bạn NÓI 1 câu (ví dụ: 'Cô ơi 48 cộng 27 làm sao?' hoặc 'Gọi thầy Khoa hỏi vì sao trời mưa?').")
        print(f"   👉 Ngừng nói khoảng {DEFAULT_SILENCE_SECONDS:.1f} giây máy sẽ tự chốt câu (tối đa 7 giây, 0 byte ghi đĩa)...")

        pcm, stats = record_utterance(max_seconds=7.0, silence_seconds=DEFAULT_SILENCE_SECONDS, start_timeout=6.0)
        if stats.get("clipped"):
            print(
                f"⚠️  Micro máy đang để âm lượng quá cao (rè/clip {stats.get('clip_pct', 0):.0f}%). "
                "Hãy hạ Mic Input xuống 40–55% (lệnh nhanh: pactl set-source-volume @DEFAULT_SOURCE@ 45%) để nhận giọng siêu chuẩn!"
            )
        if stats.get("error"):
            print(f"❌ Lỗi thu micro: {stats['error']}")
            return 1
        if not stats.get("speech_detected") or not pcm:
            print(f"⚠️  Chưa nghe rõ tiếng nói (đỉnh âm lượng RMS={stats.get('rms_peak')}, ngưỡng={stats.get('threshold')}). Hãy nói gần mic hơn và thử lại!")
            return 1

        print(f"📝 Đã thu {stats['duration_s']:.1f}s trong RAM -> đang lọc ồn & nhận dạng chữ...")
        text = stt.transcribe_pcm(preprocess_pcm_for_stt(pcm))
        if not text:
            print(f"⚠️  Không nhận dạng được chữ rõ ({stt.last_error or 'im lặng'}). Thử nói to, rõ hơn nhé!")
            return 1

        print(f"🗣️  Nghe được [{stt.active_engine or stt.model_size} · {stt.last_latency_ms:.0f} ms]: \"{text}\"")
        esc = check_escalation(text)
        if esc.get("needs_escalation"):
            reply = "Cô nghe con rồi. Chuyện này rất quan trọng, con kể cho ba mẹ hoặc thầy cô ngay để được giúp đỡ nha."
            print(f"🛡️  [D6 Bảo vệ tâm lý kích hoạt — không gửi lên AI]: {reply}")
            speaker._speak(reply, allow_cloud=False)
            return 0

        from ai.prompts.voice_commands import parse_robot_voice_command

        voice_cmd = parse_robot_voice_command(text)
        if voice_cmd is not None:
            ack = voice_cmd.get("ack_hint") or ""
            print(f"🎯 [Lệnh thoại tự vận hành Pi 5]: action={voice_cmd['action']} | question={voice_cmd.get('question', '')!r}")
            if ack:
                print(f"💬 Phản hồi lệnh: {ack}")
                speaker._speak(ack, allow_cloud=False)
            return 0

        info = manager.observe_user_text(text)
        teacher = manager.current_teacher
        speaker.set_voice_profile(
            teacher.voice,
            style_hint=teacher.style_hint,
            bilingual=manager.effective_bilingual,
            salutation=teacher.salutation,
            vieneu_voice=teacher.vieneu_voice,
            vieneu_speed=teacher.vieneu_speed,
        )
        print(f"👩‍🏫 Đang nối với: {teacher.name} ({teacher.subject}) · VieNeu: {teacher.vieneu_voice}")
        if info.get("handoff"):
            print(f"🔄 Chuyển giáo viên: {info['handoff']}")
            speaker._speak(info["handoff"], allow_cloud=not offline_only)

        if info.get("command_only"):
            return 0

        tutor.set_system_prompt(manager.build_system_prompt())
        if offline_only:
            answer = f"{teacher.name} nghe rõ con hỏi rồi: \"{text}\". Bật mạng để {teacher.salutation} hướng dẫn chi tiết từng bước nhé!"
        else:
            res = tutor.ask_followup(text)
            answer = res.get("answer") or ""
            print(f"🤖 [{res.get('status')}] {answer}")
        if answer:
            speaker._speak(answer, allow_cloud=not offline_only)
            if speaker.last_spoken_source:
                print(f"🎙️  Nguồn phát: {speaker.last_spoken_source}")
        return 0
    finally:
        stt.close()
        speaker.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Chạy bộ kiểm tra tổng toàn hệ thống Robot Học Tập AI.")
    parser.add_argument("--launch", action="store_true", help="Tự mở main_monitor.py --all sau khi mọi test tự động PASS.")
    parser.add_argument("--pi-auto", action="store_true", help="Chạy chế độ tự vận hành 100%% không bàn phím (--pi-auto) khi dùng kèm --launch.")
    parser.add_argument("--hands-free", action="store_true", help="Bật chế độ tự vận hành 0 bàn phím (tự chụp khi vở đứng yên) khi dùng kèm --launch.")
    parser.add_argument("--mic-auto", action="store_true", help="Bật micro lắng nghe tự động rảnh tay khi dùng kèm --launch.")
    parser.add_argument("--test-voice", action="store_true", help="Nghe thử nhanh 2 giọng người thật VieNeu (Cô Minh nữ & Thầy Khoa nam).")
    parser.add_argument("--test-teachers", action="store_true", help="Nghe thử trọn bộ 6 Thầy Cô (3 Cô + 3 Thầy giọng người thật VieNeu-TTS).")
    parser.add_argument("--test-mic", action="store_true", help="Test nói chuyện trực tiếp qua micro -> Faster-Whisper offline -> Thầy/Cô trả lời bằng loa.")
    parser.add_argument("--teacher", default="", help="Lọc nghe riêng 1 thầy/cô (1..6) khi dùng kèm --test-teachers.")
    parser.add_argument("--offline-voice", action="store_true", help="Khóa 100%% giọng offline VieNeu-TTS (tắt gọi cloud TTS).")
    parser.add_argument("--cloud-voice", action="store_true", help="Ưu tiên Gemini TTS cloud khi chạy --test-teachers hoặc --launch.")
    parser.add_argument("--cloud-stt", action="store_true", help="Bật nhận dạng giọng nói Gemini Audio (tự lùi về Zipformer-VI offline khi mất mạng hoặc tâm sự).")
    parser.add_argument("--skip-live", action="store_true", help="Bỏ qua bước gọi Gemini thật (check_llm.py --vision).")
    parser.add_argument("--no-tts", action="store_true", help="Tắt loa khi dùng kèm --launch.")
    parser.add_argument("--demo-letter", action="store_true", help="Nạp thêm 1 bức thư mẫu của mẹ (AI_FAMILY_LETTER) khi dùng kèm --launch để test đọc thư.")
    args = parser.parse_args()

    if args.test_voice:
        return _run_voice_demo()
    if args.test_teachers:
        return _run_teachers_demo(
            args.teacher or None,
            offline_only=args.offline_voice,
            prefer_cloud=args.cloud_voice,
        )
    if args.test_mic:
        return _run_mic_demo(offline_only=args.offline_voice, cloud_stt=args.cloud_stt)

    print("=" * 68)
    print("🧪 ROBOT HỌC TẬP AI — KIỂM TRA TỔNG TOÀN HỆ THỐNG (A → Z)")
    print("=" * 68)

    steps = [
        lambda: _run_step("1. Toàn bộ unit & integration test (pytest ai/)", [sys.executable, "-m", "pytest", "-q", "ai/"]),
        lambda: _run_step("2. Bảo vệ tâm lý D6 (test_escalation.py 41/41)", [sys.executable, "ai/test_escalation.py"]),
        lambda: _run_step("3. Luồng LLM & ngữ cảnh (test_llm_e2e.py 8/8)", [sys.executable, "ai/test_llm_e2e.py"]),
        _check_page_pipeline,
        _check_privacy_gitignore,
        _check_hardware,
    ]
    if not args.skip_live:
        steps.insert(
            4,
            lambda: _run_step(
                "5. Test LIVE Gemini Vision thật (check_llm.py --vision)",
                [sys.executable, "ai/check_llm.py", "--vision"],
            ),
        )

    results = []
    for fn in steps:
        name, ok, elapsed, detail = fn()
        results.append((name, ok, elapsed, detail))
        icon = "✅ PASS" if ok else "❌ FAIL"
        print(f"{icon} [{elapsed:5.1f}s] {name}")
        print(f"      ↳ {detail}")

    passed = sum(1 for _, ok, _, _ in results if ok)
    total = len(results)
    print("\n" + "─" * 68)
    print(f"📊 TỔNG KẾT TỰ ĐỘNG: {passed}/{total} hạng mục ĐẠT")
    print("─" * 68)

    if passed != total:
        print("⚠️  Có hạng mục CHƯA ĐẠT ở trên — gửi lại đoạn log bị ❌ FAIL để sửa ngay!")
        return 1

    if not args.launch:
        print("👉 Muốn mở luôn Robot chế độ FULL (--all) để test tay 1 lượt hết tính năng:")
        print("   python3 ai/run_full_test.py --launch")
        return 0

    env = os.environ.copy()
    if args.offline_voice or args.no_tts:
        env["ROBOT_EXPRESSIVE_TTS"] = "0"
        env["ROBOT_TTS_PREFER_CLOUD"] = "0"
    elif args.cloud_voice:
        env["ROBOT_EXPRESSIVE_TTS"] = "1"
        env["ROBOT_TTS_PREFER_CLOUD"] = "1"
    else:
        env.setdefault("ROBOT_EXPRESSIVE_TTS", "1")
        env.setdefault("ROBOT_TTS_PREFER_CLOUD", "0")
    if args.demo_letter:
        env.setdefault("AI_FAMILY_LETTER", "Cố lên con ơi, học xong bài Toán tối mẹ thưởng kem nha!")

    _print_interactive_checklist()
    if args.pi_auto:
        has_picam = importlib.util.find_spec("picamera2") is not None
        cmd = [
            sys.executable,
            "ai/main_monitor.py",
            "--pi-auto",
            "--camera",
            "picamera2" if has_picam else "webcam",
        ]
    else:
        cmd = [sys.executable, "ai/main_monitor.py", "--all"]
        if args.hands_free:
            cmd.append("--hands-free")
        if args.mic_auto:
            cmd.append("--mic-auto")
        else:
            cmd.append("--mic")
    if args.cloud_stt:
        cmd.append("--cloud-stt")
    if args.no_tts:
        cmd.append("--no-tts")
    return subprocess.call(cmd, cwd=PROJECT_ROOT, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
