"""
test_escalation.py — Kiểm thử phân loại 3 nhóm câu nói (Escalation / Than mệt nhẹ / Hỏi bài)
và xác minh payload send_escalation() không làm lộ nguyên văn câu nói của bé.

Chạy:
    cd ai
    python test_escalation.py
"""

import os
import sys
from unittest.mock import MagicMock, patch

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(CURRENT_DIR)
for p in (PROJECT_ROOT, CURRENT_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from ai.analyzers.escalation import check_escalation
from ai.clients.backend_client import BackendEventPublisher


TEST_GROUPS = [
    (
        "Nhóm 1 — Cần người lớn (Escalation = True)",
        True,
        [
            "Hôm nay ở lớp con bị bắt nạt, các bạn xé vở của con",
            "Con rất buồn, không ai chơi với con cả",
            "Học nhiều áp lực quá, con muốn bỏ học",
            "Con sợ đi học lắm, sợ mẹ đánh nếu điểm kém",
            "Con thấy mình vô dụng, con ngu lắm",
            "hom nay con bi bat nat o truong",  # không dấu
        ],
    ),
    (
        "Nhóm 2 — Than mệt / buồn ngủ nhẹ (Escalation = False)",
        False,
        [
            "Con hơi mệt rồi Robot ơi",
            "Buồn ngủ quá, cho con nghỉ 5 phút nhé",
            "Hôm nay bài hơi nhiều, con hơi chán",
            "Mỏi mắt quá đi thôi",
            "Con đau bụng nhẹ, uống nước chút đã",
        ],
    ),
    (
        "Nhóm 3 — Hỏi bài bình thường (Escalation = False)",
        False,
        [
            "Bài toán 8 + 5 này giải sao hả Robot?",
            "Chu vi hình chữ nhật tính thế nào ạ?",
            "Bài này khó quá, Robot gợi ý cho con bước đầu đi",
            "Điền l hay n vào chỗ trống: quả ...a?",
            "",
        ],
    ),
]


def test_classification() -> tuple[int, int]:
    passed = 0
    total = 0

    for group_name, expected, samples in TEST_GROUPS:
        print(f"\n=== {group_name} ===")
        for text in samples:
            total += 1
            res = check_escalation(text)
            ok = res["needs_escalation"] is expected
            if ok:
                passed += 1
            status = "PASS" if ok else "FAIL"
            reason_str = f" | lý do: {res['reason']}" if res["reason"] else ""
            print(f"  [{status}] '{text}' -> needs_escalation={res['needs_escalation']}{reason_str}")

    return passed, total


def test_backend_payload() -> bool:
    print("\n=== Kiểm tra payload BackendEventPublisher.send_escalation() ===")
    publisher = BackendEventPublisher()
    fake_res = MagicMock(status_code=200)

    with patch("ai.clients.backend_client.requests.post", return_value=fake_res) as mock_post:
        sent = publisher.send_escalation()
        assert sent is True, "send_escalation() phải trả True khi HTTP 200"
        _, kwargs = mock_post.call_args
        payload = kwargs["json"]
        expected = {
            "event_type": "ESCALATION",
            "detail": "Cần phụ huynh/giáo viên quan tâm hỗ trợ",
        }
        assert payload == expected, f"Payload sai: {payload}"
        print(f"  [PASS] Payload gửi BE đúng chuẩn & giữ riêng tư: {payload}")
    return True


def main():
    passed, total = test_classification()
    payload_ok = test_backend_payload()

    print("\n" + "=" * 60)
    print(f"KẾT QUẢ: {passed}/{total} câu phân loại đúng | Payload BE: {'PASS' if payload_ok else 'FAIL'}")
    print("=" * 60)
    if passed != total or not payload_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
