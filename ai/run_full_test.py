#!/usr/bin/env python3
"""
run_full_test.py — Bộ test tổng 1 lệnh cho toàn bộ hệ thống Robot Học Tập AI.

Cách dùng:
    python3 ai/run_full_test.py               # Quét tự động toàn bộ hệ thống (A -> Z)
    python3 ai/run_full_test.py --launch      # Quét tổng xong -> tự mở Robot FULL (--all) kèm giọng truyền cảm
    python3 ai/run_full_test.py --offline-voice --launch  # Mở Robot chỉ dùng giọng Piper chậm ấm 100% offline
    python3 ai/run_full_test.py --test-voice  # Nghe thử nhanh 2 giọng: Piper chậm ấm vs Gemini truyền cảm
    python3 ai/run_full_test.py --skip-live   # Bỏ qua lượt gọi Gemini thật (dùng khi không có mạng)
"""

import argparse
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
        "piper_bin = os.environ.get('ROBOT_PIPER_BIN') or os.path.expanduser('~/tts_lab/.venv/bin/piper')\n"
        "piper_model = os.environ.get('ROBOT_PIPER_MODEL') or os.path.expanduser('~/tts_lab/models/vi_VN-vais1000-medium.onnx')\n"
        "piper_ok = os.path.exists(piper_bin) and os.path.exists(piper_model)\n"
        "print(f'Webcam: {shape} | Piper TTS: {\"SẴN SÀNG\" if piper_ok else \"chưa cài/chưa trỏ biến env\"}')\n"
        "raise SystemExit(0 if cam_ok else 1)\n"
    )
    return _run_step("7. Phần cứng máy hiện tại (Webcam HD + Piper TTS)", [sys.executable, "-c", script])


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
    print("                   · 't' (tâm sự offline với cô) · 'z' (Yên lặng 5p) · 'q' (Thoát).")
    print("=" * 68 + "\n")


def _run_voice_demo() -> int:
    """Phát thử 2 mẫu giọng ngay trên loa để so sánh trực tiếp Piper chậm ấm vs Gemini truyền cảm."""
    if PROJECT_ROOT not in sys.path:
        sys.path.insert(0, PROJECT_ROOT)
    default_piper = os.path.expanduser("~/tts_lab/.venv/bin/piper")
    default_model = os.path.expanduser("~/tts_lab/models/vi_VN-vais1000-medium.onnx")
    if not os.environ.get("ROBOT_PIPER_BIN") and os.path.exists(default_piper):
        os.environ["ROBOT_PIPER_BIN"] = default_piper
    if not os.environ.get("ROBOT_PIPER_MODEL") and os.path.exists(default_model):
        os.environ["ROBOT_PIPER_MODEL"] = default_model
    os.environ["ROBOT_EXPRESSIVE_TTS"] = "1"

    from ai.audio.tts_speaker import VietnameseSpeaker

    sample = (
        "Con ơi, cô thấy bài toán này dễ thương lắm nè! "
        "Mình cộng hàng đơn vị trước nha. "
        "Con nghe rõ hong, có cần cô đọc chậm lại cho con không?"
    )
    speaker = VietnameseSpeaker(enabled=True)
    if not speaker._ready:
        print("❌ Loa hoặc bộ đọc chưa sẵn sàng.")
        return 1
    try:
        print("\n🔊 [1/3] Giọng PIPER OFFLINE mới (chậm rãi 1.32 + ngắt câu 0.42s)...")
        speaker._speak(sample, allow_cloud=False)
        for idx, (voice, desc) in enumerate(
            [("Sulafat", "ấm áp dịu dàng"), ("Leda", "trẻ trung dễ thương")], start=2
        ):
            speaker._cloud_voice = voice
            speaker._cloud_cache.clear()
            print(f"🔊 [{idx}/3] Giọng CÔ GIÁO GEMINI · {voice} ({desc}, diễn cảm nhấn nhá)...")
            speaker._speak(sample, allow_cloud=True)
        print("✅ Đã phát xong 3 giọng! Đổi giọng mặc định bằng: ROBOT_GEMINI_TTS_VOICE=Sulafat|Leda|Aoede")
    finally:
        speaker.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Chạy bộ kiểm tra tổng toàn hệ thống Robot Học Tập AI.")
    parser.add_argument("--launch", action="store_true", help="Tự mở main_monitor.py --all sau khi mọi test tự động PASS.")
    parser.add_argument("--test-voice", action="store_true", help="Nghe thử nhanh 2 mẫu giọng (Piper chậm ấm vs Gemini truyền cảm).")
    parser.add_argument("--offline-voice", action="store_true", help="Chỉ dùng giọng Piper offline khi chạy --launch (tắt Gemini TTS).")
    parser.add_argument("--skip-live", action="store_true", help="Bỏ qua bước gọi Gemini thật (check_llm.py --vision).")
    parser.add_argument("--no-tts", action="store_true", help="Tắt loa khi dùng kèm --launch.")
    args = parser.parse_args()

    if args.test_voice:
        return _run_voice_demo()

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
    default_piper = os.path.expanduser("~/tts_lab/.venv/bin/piper")
    default_model = os.path.expanduser("~/tts_lab/models/vi_VN-vais1000-medium.onnx")
    if not env.get("ROBOT_PIPER_BIN") and os.path.exists(default_piper):
        env["ROBOT_PIPER_BIN"] = default_piper
    if not env.get("ROBOT_PIPER_MODEL") and os.path.exists(default_model):
        env["ROBOT_PIPER_MODEL"] = default_model
    if not args.offline_voice and not args.no_tts:
        env.setdefault("ROBOT_EXPRESSIVE_TTS", "1")
    env.setdefault("AI_FAMILY_LETTER", "Cố lên con ơi, học xong bài Toán tối mẹ thưởng kem nha!")

    _print_interactive_checklist()
    cmd = [sys.executable, "ai/main_monitor.py", "--all"]
    if args.no_tts:
        cmd.append("--no-tts")
    return subprocess.call(cmd, cwd=PROJECT_ROOT, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
