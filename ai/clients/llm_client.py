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
import re
import secrets
import time
from collections import deque
from datetime import datetime

import requests

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
AI_DIR = os.path.dirname(CURRENT_DIR)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
OFFLINE_ANSWER = "[Chế độ Offline] Robot chưa kết nối được AI, con thử lại sau nhé."
ERROR_ANSWER = "[Lỗi kết nối] Robot chưa nhận được câu trả lời, con chụp lại sau một chút nhé."
MAX_RETRIES = 1
# Issue #21: phiên học tối đa 5 lượt hỏi–đáp (deque 10 phần tử = 5 cặp hỏi/đáp) và
# tự cắt khi bé nghỉ quá 10 phút. Mã phiên chỉ gồm [A-Za-z0-9_-], tối đa 64 ký tự.
SESSION_MAX_TURNS = 5
SESSION_IDLE_SECONDS = 600.0
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
PAGE_INSTRUCTION = (
    "Đọc ảnh của lượt hiện tại trước khi trả lời. Nêu ngắn gọn phần đề bài thực sự "
    "đọc được, rồi gợi ý bước đầu. Dùng các lượt trước để hiểu câu hỏi nối tiếp, "
    "nhưng đừng lấy đề cũ thay cho chữ trên ảnh mới. Nếu chữ không đọc được, "
    "nói rõ phần nào chưa đọc được và nhờ đưa trang gần hơn hoặc chụp lại. "
    "Không đoán chữ hoặc số bị mờ."
)


def new_session_id(now: datetime | None = None) -> str:
    """
    Sinh mã phiên học ngẫu nhiên cho issue #21 (`sess_YYYYMMDD_HHMM_xxxxxx`).
    Chỉ gồm [A-Za-z0-9_-] và luôn <= 64 ký tự, KHÔNG chứa mã học sinh hay thông tin cá nhân.
    """
    moment = now or datetime.now()
    return f"sess_{moment.strftime('%Y%m%d_%H%M')}_{secrets.token_hex(3)}"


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

    def __init__(self, system_prompt: str, model: str | None = None, timeout: float | None = None,
                 idle_seconds: float | None = None):
        # 10 phần tử = 5 lượt hỏi–đáp gần nhất của phiên (issue #21). Chỉ chữ, không bao giờ giữ ảnh (Q10).
        self.history = deque(maxlen=SESSION_MAX_TURNS * 2)
        _load_dotenv()
        self.system_prompt = system_prompt
        self.api_key = os.environ.get("GEMINI_API_KEY", "")
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        self.timeout = timeout or float(os.environ.get("LLM_TIMEOUT", "15"))
        self.idle_seconds = float(idle_seconds if idle_seconds is not None
                                  else os.environ.get("AI_SESSION_IDLE_SECONDS", SESSION_IDLE_SECONDS))
        self.session_id = new_session_id()
        self.last_reset_reason = "start"
        self._last_activity = time.monotonic()

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    @property
    def turns(self) -> int:
        """Số lượt hỏi–đáp đang giữ trong phiên hiện tại (tối đa 5)."""
        return len(self.history) // 2

    def session_expired(self) -> bool:
        """Bé nghỉ quá lâu (mặc định >10 phút) thì coi như sang phiên khác."""
        return (time.monotonic() - self._last_activity) > self.idle_seconds

    def start_new_session(self, reason: str = "manual") -> str:
        """
        Mở phiên học mới: sinh mã mới và xoá lịch sử chữ của phiên cũ (ảnh chưa bao giờ nằm trong lịch sử).
        Lý do: 'manual' (bấm 'n'), 'idle' (nghỉ quá lâu), 'page' (đổi trang vở).
        """
        self.session_id = new_session_id()
        self.history.clear()
        self._last_activity = time.monotonic()
        self.last_reset_reason = reason
        return self.session_id

    def session_label(self) -> str:
        return f"{self.session_id} · {self.turns} lượt"

    def _touch_session(self) -> None:
        """Tự cắt phiên khi nghỉ quá lâu rồi ghi nhận lượt đang hoạt động."""
        if self.session_expired():
            self.start_new_session(reason="idle")
        self._last_activity = time.monotonic()

    def ask_page(self, image_jpeg: bytes, question: str, estimated_image_tokens: int = 0) -> dict:
        """
        Gửi ảnh JPEG (đã qua cổng + đã tối ưu) và câu hỏi của bé. Không bao giờ ném lỗi:
        luôn trả dict dùng được cho log, kể cả khi offline/lỗi mạng (D3 suy giảm êm).
        """
        return self._ask(
            parts=[
                {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(image_jpeg).decode("ascii")}},
                {"text": question},
            ],
            question=question,
            estimated_image_tokens=estimated_image_tokens,
        )

    def ask_followup(self, question: str) -> dict:
        """
        Hỏi tiếp trong cùng phiên mà không cần chụp lại trang (issue #21, mục 3.3).
        Chỉ gửi chữ, không kèm ảnh — lịch sử phiên giúp robot hiểu câu nối tiếp.
        """
        return self._ask(parts=[{"text": question}], question=question, estimated_image_tokens=0)

    def _ask(self, parts: list, question: str, estimated_image_tokens: int = 0) -> dict:
        result = {
            "status": "offline", "answer": OFFLINE_ANSWER, "provider": "Gemini", "model": self.model,
            "input_tokens": 0, "output_tokens": 0, "image_tokens": 0, "llm_latency_ms": None,
        }
        if not self.configured:
            return result

        self._touch_session()
        payload = {
            "systemInstruction": {"parts": [{"text": f"{self.system_prompt}\n\n{PAGE_INSTRUCTION}"}]},
            "contents": [*self.history, {"role": "user", "parts": parts}],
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
                chunks = body["candidates"][0]["content"]["parts"]
                text = "".join(p["text"] for p in chunks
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
