# Tầng service: ánh xạ cảnh báo, hỏi đáp và ghi lịch sử với hành vi tương thích bản cũ.
import time

from app.common.exceptions import BusinessError
from app.config import get_settings
from app.common.timeutil import legacy_timestamp
from app.platform.ai_client import LLMError, LLMNotConfigured
from app.repositories import event_repository as repository
from app.repositories import llm_log_repository
from app.services import prompt_service, provider_service

CATEGORIES = {
    "TU_THE_CO": "Cảnh báo Gập Cổ",
    "TU_THE_VAI": "Cảnh báo Nghiêng Vai",
    "KHOANG_CACH_MAT": "Khoảng Cách Đầu - Bàn",
    "MAT_TAP_TRUNG": "Cảnh báo Mất Tập Trung",
    "CONG_RIENG_TU": "Cổng Riêng Tư Chặn Ảnh",
    "ESCALATION": "Cảnh Báo Cần Hỗ Trợ Cảm Xúc",
    "BAO_CAO_HOC_TAP": "Báo Cáo Tình Hình Học Tập",
    "CANH_BAO_SUC_KHOE": "Cảnh Báo Sức Khỏe Lặp Lại",
}


def ask(connection, question, mode, robot_id=None, session_id=None):
    category, system_prompt = prompt_service.resolve(connection, mode)
    history_args = {}
    if session_id is not None:
        history_args["history"] = llm_log_repository.conversation_history(connection, session_id)
        system_prompt += (
            "\nDùng lịch sử để tiếp tục đúng bài đang học. Khi học sinh hỏi tiếp, nhắc lại bài và "
            "các số, bước tính đang làm (kể cả số nhớ nếu có). Không coi một bước đã hoàn thành "
            "khi học sinh chưa xác nhận kết quả. Chỉ gợi mở bước tiếp theo, không nói đáp án cuối."
            " Chỉ dùng dữ kiện học sinh cung cấp. Nếu câu hỏi và lịch sử chưa có bài cụ thể, "
            "hãy hỏi học sinh đang làm bài gì, không tự tạo bài hoặc số liệu."
        )
    started = time.monotonic()
    try:
        answer = provider_service.answer(connection, system_prompt, question, **history_args)
        status = "ok"
    except LLMNotConfigured:
        answer, status = None, "offline"
    except (LLMError, BusinessError):
        answer, status = None, "error"
    latency_ms = round((time.monotonic() - started) * 1000)
    if answer is None:
        answer = (f"[Chế độ Offline] Đã nhận câu hỏi '{question}'. "
                  "(Kiểm tra lại API Key để AI trả lời thực tế).")
    repository.insert(connection, mode, category, f"Hỏi: {question} ➔ Đáp: {answer}", 5, robot_id)
    llm_log_repository.insert(
        connection, "server", mode, question, str(answer), status,
        provider=getattr(answer, "provider", None), model=getattr(answer, "model", None),
        input_tokens=getattr(answer, "input_tokens", 0), output_tokens=getattr(answer, "output_tokens", 0),
        image_tokens=getattr(answer, "image_tokens", 0), latency_ms=latency_ms if status == "ok" else None,
        session_id=session_id,
    )
    return {"answer": answer}


def receive(connection, event_type, detail, robot_id=None):
    category = CATEGORIES.get(event_type, "Cảnh báo Hệ Thống")
    repository.insert(connection, event_type, category, detail, robot_id=robot_id)
    return {"status": "ok"}


def history(connection):
    rows = repository.latest(connection)
    for row in rows:
        row["timestamp"] = legacy_timestamp(row["timestamp"], get_settings().timezone)
    return rows


def health(connection):
    return {"status": "ok", "database": "ok" if repository.ping(connection) else "error"}
