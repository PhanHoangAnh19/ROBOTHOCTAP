"""
check_llm.py — Kiểm tra nhanh khóa Gemini và luồng gọi LLM mà KHÔNG cần camera.

Dùng khi mới điền `ai/.env` hoặc nghi ngờ đổi model/khóa:
    python3 ai/check_llm.py            # chỉ gửi 1 câu chữ ngắn
    python3 ai/check_llm.py --vision   # gửi thêm 1 ảnh trang vở tổng hợp (tạo trong RAM)

Không in khóa, không đọc/ghi ảnh ra đĩa (Q10). Mã thoát 0 = gọi được, 1 = lỗi.
"""

import argparse
import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, CURRENT_DIR)

from clients.llm_client import PageTutorClient  # noqa: E402

SYSTEM_PROMPT = "Bạn là trợ lý học tập, trả lời ngắn gọn bằng tiếng Việt."


def _synthetic_page() -> bytes:
    """Sinh 1 trang vở có dòng kẻ + phép tính ngay trong RAM, không ghi đĩa."""
    import cv2
    import numpy as np

    img = np.full((900, 700, 3), 248, np.uint8)
    for y in range(80, 880, 60):
        cv2.line(img, (30, y), (670, y), (205, 213, 232), 1)
    cv2.putText(img, "35 + 19 = ?", (60, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (20, 20, 20), 4)
    ok, encoded = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise RuntimeError("Không mã hoá được ảnh mẫu")
    return encoded.tobytes()


def main() -> int:
    parser = argparse.ArgumentParser(description="Kiểm tra nhanh Gemini cho robot học tập")
    parser.add_argument("--vision", action="store_true", help="Gửi thêm ảnh trang vở tổng hợp để kiểm luồng ảnh")
    args = parser.parse_args()

    tutor = PageTutorClient(SYSTEM_PROMPT)
    print("🔑 Khóa:", "đã nạp" if tutor.configured else "CHƯA có (đang offline)")
    print("🧠 Model cấu hình:", tutor.model)
    if not tutor.configured:
        print("\n👉 Tạo ai/.env từ ai/.env.example rồi điền GEMINI_API_KEY, sau đó chạy lại.")
        return 1

    failed = False
    turns = [("chữ", lambda: tutor.ask_followup("2 + 2 bằng mấy? Trả lời đúng 1 từ."))]
    if args.vision:
        page = _synthetic_page()
        turns.append(("ảnh", lambda: tutor.ask_page(page, "Trên trang có phép tính gì?")))

    for label, call in turns:
        res = call()
        ok = res.get("status") == "ok"
        failed = failed or not ok
        print(f"\n── Lượt {label}: {'OK' if ok else 'LỖI'} ──")
        print("   model thực tế:", res.get("model"))
        print("   độ trễ:", f"{res.get('llm_latency_ms')} ms" if res.get("llm_latency_ms") is not None else "--")
        print("   token vào/ảnh/ra:",
              res.get("input_tokens"), "/", res.get("image_tokens"), "/", res.get("output_tokens"))
        print("   trả lời:", (res.get("answer") or "").strip()[:200])

    print("\n" + ("✅ Gọi LLM thành công." if not failed else
                  "❌ Chưa gọi được — xem thông báo phía trên rồi kiểm tra khóa/mạng/model."))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
