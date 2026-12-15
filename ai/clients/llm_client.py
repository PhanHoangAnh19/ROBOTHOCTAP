"""
llm_client.py — Gọi LLM vision (Gemini) từ robot với ảnh trang vở ĐÃ QUA Privacy Gate (D1, D3, D4, Q8).

Theo kiến trúc (04_Kien_truc_he_thong.md): ảnh trang đi THẲNG từ robot lên LLM API,
backend chỉ nhận lại log dạng văn bản/số (POST /llm-log). Ảnh chỉ nằm trong RAM,
không ghi đĩa, không in ra log, không gửi cho backend.

Cấu hình (biến môi trường hoặc file ai/.env — đã nằm trong .gitignore):
    GEMINI_API_KEY   khóa API (bắt buộc để gọi thật; thiếu thì trả trạng thái "offline")
    GEMINI_MODEL     mặc định gemini-2.5-flash
    LLM_TIMEOUT      giây, mặc định 15
"""

import base64
import os
import time
from collections import deque

import requests

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
AI_DIR = os.path.dirname(CURRENT_DIR)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
OFFLINE_ANSWER = "[Chế độ Offline] Robot chưa kết nối được AI, con thử lại sau nhé."
ERROR_ANSWER = "[Lỗi kết nối] Robot chưa nhận được câu trả lời, con chụp lại sau một chút nhé."
MAX_RETRIES = 1
PAGE_INSTRUCTION = (
    "Đọc ảnh của lượt hiện tại trước khi trả lời. Nêu ngắn gọn phần đề bài thực sự "
    "đọc được, rồi gợi ý bước đầu. Dùng các lượt trước để hiểu câu hỏi nối tiếp, "
    "nhưng đừng lấy đề cũ thay cho chữ trên ảnh mới. Nếu chữ không đọc được, "
    "nói rõ phần nào chưa đọc được và nhờ đưa trang gần hơn hoặc chụp lại. "
    "Không đoán chữ hoặc số bị mờ."
)


def _load_dotenv(path: str = os.path.join(AI_DIR, ".env")) -> None:
    """Đọc ai/.env đơn giản (KEY=VALUE); biến môi trường đã có thì giữ nguyên."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _usage(body: dict) -> dict:
    usage = body.get("usageMetadata") or {}
    image = sum(
        d.get("tokenCount", 0) for d in usage.get("promptTokensDetails", []) or []
        if isinstance(d, dict) and d.get("modality") == "IMAGE"
    )
    return {
        "input_tokens": int(usage.get("promptTokenCount", 0) or 0),
        # Gemini 2.5 tính tiền cả token "suy nghĩ" như token đầu ra
        "output_tokens": int(usage.get("candidatesTokenCount", 0) or 0) + int(usage.get("thoughtsTokenCount", 0) or 0),
        "image_tokens": int(image or 0),
    }


class PageTutorClient:
    """Hỏi LLM về một trang vở đã được Privacy Gate cho qua."""

    def __init__(self, system_prompt: str, model: str | None = None, timeout: float | None = None):
        self.history = deque(maxlen=10)
        _load_dotenv()
        self.system_prompt = system_prompt
        self.api_key = os.environ.get("GEMINI_API_KEY", "")
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        self.timeout = timeout or float(os.environ.get("LLM_TIMEOUT", "15"))

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def ask_page(self, image_jpeg: bytes, question: str, estimated_image_tokens: int = 0) -> dict:
        """
        Gửi ảnh JPEG (đã qua cổng + đã tối ưu) và câu hỏi của bé. Không bao giờ ném lỗi:
        luôn trả dict dùng được cho log, kể cả khi offline/lỗi mạng (D3 suy giảm êm).
        """
        result = {
            "status": "offline", "answer": OFFLINE_ANSWER, "provider": "Gemini", "model": self.model,
            "input_tokens": 0, "output_tokens": 0, "image_tokens": 0, "llm_latency_ms": None,
        }
        if not self.configured:
            return result

        payload = {
            "systemInstruction": {"parts": [{"text": f"{self.system_prompt}\n\n{PAGE_INSTRUCTION}"}]},
            "contents": [*self.history, {"role": "user", "parts": [
                {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(image_jpeg).decode("ascii")}},
                {"text": question},
            ]}],
            "generationConfig": {"maxOutputTokens": 1024, "temperature": 0.4},
        }
        url = GEMINI_URL.format(model=self.model)
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}

        for attempt in range(MAX_RETRIES + 1):
            started = time.perf_counter()
            try:
                res = requests.post(url, json=payload, headers=headers, timeout=self.timeout)
                retryable = res.status_code == 429 or res.status_code >= 500
                if res.status_code != 200:
                    if retryable and attempt < MAX_RETRIES:
                        time.sleep(0.5)
                        continue
                    break
                body = res.json()
                # Ghép mọi mảnh văn bản (Gemini đôi khi tách câu trả lời thành nhiều parts), bỏ mảnh "suy nghĩ"
                parts = body["candidates"][0]["content"]["parts"]
                text = "".join(p["text"] for p in parts
                               if isinstance(p, dict) and "text" in p and not p.get("thought")).strip()
                if not text:
                    raise KeyError("empty")
                self.history.extend((
                    {"role": "user", "parts": [{"text": question}]},
                    {"role": "model", "parts": [{"text": text}]},
                ))
                result.update(status="ok", answer=text,
                              llm_latency_ms=round((time.perf_counter() - started) * 1000), **_usage(body))
                if not result["image_tokens"]:
                    result["image_tokens"] = int(estimated_image_tokens)
                return result
            except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
                if attempt < MAX_RETRIES:
                    time.sleep(0.5)
                    continue
        result.update(status="error", answer=ERROR_ANSWER)
        return result
