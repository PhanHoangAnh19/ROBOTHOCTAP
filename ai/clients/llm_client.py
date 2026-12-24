"""
llm_client.py — Gọi LLM vision (Gemini/OpenAI/Claude) từ robot với ảnh trang vở ĐÃ QUA Privacy Gate (D1, D3, D4, D5, Q8).

Theo kiến trúc (04_Kien_truc_he_thong.md): ảnh trang đi THẲNG từ robot lên LLM API,
backend chỉ nhận lại log dạng văn bản/số (POST /llm-log). Ảnh chỉ nằm trong RAM,
không ghi đĩa, không in ra log, không gửi cho backend.

Cấu hình (biến môi trường hoặc file ai/.env — đã nằm trong .gitignore):
    LLM_PROVIDER     gemini (mặc định) | openai | claude; rác/trống → gemini
    GEMINI_API_KEY   khóa API Gemini (bắt buộc để gọi thật; thiếu thì trả trạng thái "offline")
    GEMINI_MODEL     mặc định gemini-3.5-flash-lite (tự thử mô hình dự phòng nếu Google khai tử)
    OPENAI_API_KEY   khóa API OpenAI; OPENAI_MODEL mặc định gpt-4o-mini
    ANTHROPIC_API_KEY (hoặc CLAUDE_API_KEY) khóa API Claude; CLAUDE_MODEL mặc định
                     claude-3-5-haiku-latest
    LLM_TIMEOUT      giây, mặc định 15 (giá trị rác/không dương → dùng mặc định)
    AI_SESSION_IDLE_SECONDS  giây nghỉ để tự cắt phiên, mặc định 600 (rác/không dương → 600)
"""

import base64
import math
import os
import re
import secrets
import threading
import time
from collections import deque
from datetime import datetime

import requests

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
AI_DIR = os.path.dirname(CURRENT_DIR)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
OFFLINE_ANSWER = "[Chế độ Offline] Cô chưa kết nối được AI, con thử lại sau nhé."
ERROR_ANSWER = "[Lỗi kết nối] Cô chưa nhận được câu trả lời, con chụp lại sau một chút nhé."
MAX_RETRIES = 1
# Tắt "suy nghĩ" (thinkingBudget=0) cho Gemini 2.5/3.5 để trả lời hội thoại trẻ nhanh (<1s).
# Model cũ/không hỗ trợ field này sẽ trả HTTP 400 → tự gọi lại ngay không kèm thinkingConfig.
FAST_THINKING_MODEL_RE = re.compile(r"^gemini-(?:2\.5|3\.5)(?:[-._]|$)")
FAST_THINKING_ALIASES = ("gemini-flash-lite-latest",)
_THINKING_REJECTION_MARKERS = ("thinkingconfig", "thinkingbudget", "thinking")
# Google khai tử model cũ bất kỳ lúc nào (gemini-2.5-flash đã trả 404 với khóa tạo sau 28/05/2026).
# Giữ danh sách dự phòng để robot tự chuyển model thay vì báo lỗi kết nối vô ích.
DEFAULT_MODEL = "gemini-3.5-flash-lite"
MODEL_FALLBACKS = ("gemini-3.5-flash-lite", "gemini-flash-lite-latest")
MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
# D5 (Should): tùy chọn đổi nhà cung cấp LLM qua cấu hình, mặc định vẫn là Gemini.
SUPPORTED_PROVIDERS = ("gemini", "openai", "claude")
DEFAULT_PROVIDER = "gemini"
PROVIDER_ALIASES = {
    "gemini": "gemini",
    "google": "gemini",
    "openai": "openai",
    "claude": "claude",
    "anthropic": "claude",
}
PROVIDER_LABELS = {"gemini": "Gemini", "openai": "OpenAI", "claude": "Claude"}
PROVIDER_API_KEY_ENVS = {
    "gemini": ("GEMINI_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "claude": ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY"),
}
PROVIDER_MODEL_ENVS = {
    "gemini": ("GEMINI_MODEL",),
    "openai": ("OPENAI_MODEL",),
    "claude": ("CLAUDE_MODEL", "ANTHROPIC_MODEL"),
}
DEFAULT_PROVIDER_MODELS = {
    "gemini": DEFAULT_MODEL,
    "openai": "gpt-4o-mini",
    "claude": "claude-3-5-haiku-latest",
}
OPENAI_DEFAULT_BASE_URL = "https://api.openai.com/v1"
ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2023-06-01"
REMOTE_MAX_TOKENS = 1024
REMOTE_TEMPERATURE = 0.4
# Issue #21: phiên học tối đa 5 lượt hỏi–đáp (deque 10 phần tử = 5 cặp hỏi/đáp) và
# tự cắt khi bé nghỉ quá 10 phút. Mã phiên chỉ gồm [A-Za-z0-9_-], tối đa 64 ký tự.
SESSION_MAX_TURNS = 5
SESSION_IDLE_SECONDS = 600.0
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
PAGE_INSTRUCTION = (
    "Đọc ảnh của lượt hiện tại trước khi trả lời. Đây là vở tiểu học Việt Nam: "
    "trang có thể hơi nghiêng, có ô ly/kẻ dòng, chữ bút chì nhạt hoặc bút bi xanh, "
    "có chữ gạch xóa/nháp. Hãy đọc kỹ từng dòng, từng con số, phép tính, đơn vị đo "
    "và dấu tiếng Việt (sắc, huyền, hỏi, ngã, nặng) thật chính xác; bám sát nét chữ "
    "thật trên ảnh mới, dùng các lượt trước để hiểu câu hỏi nối tiếp nhưng đừng lấy "
    "đề cũ thay cho chữ trên ảnh mới. Nếu bé nêu rõ đang hỏi bài nào (ví dụ \"bài 2\", "
    "\"câu 3\"), hãy tập trung đúng bài đó. Sau khi đọc, nhắc lại thật ngắn gọn đề bài "
    "vừa đọc được để bé xác nhận đúng bài, rồi chỉ gợi ý bước đầu, không giải hết hộ bé. "
    "Không đoán hay bịa chữ, số khi mờ; chỗ đã gạch xóa/nháp không tính là đề chính; "
    "nếu chữ không đọc được, nói rõ phần nào chưa đọc được và nhờ bé đưa trang gần hơn "
    "hoặc chụp lại. Giọng nói với bé: luôn xưng \"cô\" và gọi \"con\", ấm áp, dễ thương, "
    "có cảm xúc như cô giáo gần gũi (\"Con ơi...\", \"À ha, cô thấy rồi nè!\", "
    "\"Giỏi quá trời luôn!\"). Mỗi lượt chỉ 2–3 câu ngắn (khoảng 45–60 từ), chỉ gợi đúng "
    "1 bước nhỏ thật dễ nhớ; cuối lượt hỏi han bé như \"Con hiểu chỗ này chưa nè?\", "
    "\"Con nghe rõ hong?\", \"Con nghe kịp hong, có cần cô đọc lại chậm hơn không?\"."
)
# Lượt hỏi tiếp bằng chữ không có ảnh mới: nếu dùng PAGE_INSTRUCTION, model sẽ trả lời
# "không có ảnh" thay vì giải thích tiếp — đúng lỗi gặp khi đo Q8/#21.
FOLLOWUP_INSTRUCTION = (
    "Đây là câu hỏi nối tiếp bằng chữ, KHÔNG có ảnh mới. Hãy dựa vào nội dung trang "
    "và các lượt trước trong phiên để trả lời ngắn gọn, tự nhiên như cô giáo gần gũi "
    "đang trò chuyện với bé; không nói là thiếu ảnh. Luôn xưng \"cô\" và gọi \"con\", "
    "giọng dịu dàng, có cảm xúc; mỗi lượt chỉ 2–3 câu ngắn (khoảng 45–60 từ), gợi đúng "
    "1 bước nhỏ, cuối lượt hỏi han bé như \"Con hiểu chưa nè?\", \"Con nghe rõ hong?\", "
    "\"Có cần cô đọc lại chậm hơn không?\". Nếu câu hỏi bắt buộc phải nhìn lại trang "
    "mà ngữ cảnh chưa đủ, nhờ bé đưa trang vào khung để cô tự chụp lại khi trang đứng yên "
    "(trên laptop có thể bấm c để chụp lại ngay)."
)


def _resolve_salutation(salutation: str | None, system_prompt: str) -> str:
    """Chọn vai xưng hô cho lời hướng dẫn; mặc định 'cô' để giữ hành vi cũ."""
    if isinstance(salutation, str):
        value = salutation.strip().casefold()
        if value in ("cô", "thầy"):
            return value
    if isinstance(system_prompt, str):
        if 'xưng "thầy"' in system_prompt or "THẦY GIÁO ĐANG DẠY" in system_prompt:
            return "thầy"
    return "cô"


def _instruction_for_salutation(instruction: str, salutation: str) -> str:
    """Đổi lời hướng dẫn 'cô' → 'thầy' khi hồ sơ giáo viên là thầy."""
    if salutation == "thầy" and isinstance(instruction, str):
        return instruction.replace("cô", "thầy")
    return instruction


def new_session_id(now: datetime | None = None) -> str:
    """
    Sinh mã phiên học ngẫu nhiên cho issue #21 (`sess_YYYYMMDD_HHMM_xxxxxx`).
    Chỉ gồm [A-Za-z0-9_-] và luôn <= 64 ký tự, KHÔNG chứa mã học sinh hay thông tin cá nhân.
    """
    moment = now or datetime.now()
    return f"sess_{moment.strftime('%Y%m%d_%H%M')}_{secrets.token_hex(3)}"


def _positive_float(value, default: float) -> float:
    """
    Đọc số thực từ biến môi trường một cách an toàn.
    Rác ('abc', ''), NaN, vô cực, 0 hoặc số âm đều quay về mặc định thay vì làm crash robot.
    """
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(parsed) or parsed <= 0:
        return default
    return parsed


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


def _fast_thinking_config(model: str) -> dict | None:
    """Trả về thinkingConfig tắt suy nghĩ cho model hội thoại Gemini 2.5/3.5, còn lại None."""
    name = str(model or "").strip().lower()
    if name in FAST_THINKING_ALIASES or FAST_THINKING_MODEL_RE.match(name):
        return {"thinkingBudget": 0}
    return None


def _is_thinking_config_rejection(res) -> bool:
    """HTTP 400 có phải do model không hỗ trợ thinkingConfig/thinkingBudget không."""
    text = ""
    try:
        raw = getattr(res, "text", None)
        if isinstance(raw, str) and raw.strip():
            text = raw
    except Exception:
        text = ""
    if not text:
        try:
            body = res.json()
            if isinstance(body, dict):
                import json as _json
                text = _json.dumps(body, ensure_ascii=False)
        except Exception:
            text = ""
    low = text.casefold()
    if any(marker in low for marker in _THINKING_REJECTION_MARKERS):
        return True
    if "generation_config" in low and ("unknown name" in low or "invalid json payload" in low):
        return True
    # Gemini 3.5 Flash Lite từ chối thinkingBudget=0 bằng 400 "INVALID_ARGUMENT" chung
    # ("Request contains an invalid argument.") không nêu tên field. Coi đây là lý do
    # cần thử lại KHÔNG kèm thinkingConfig; lỗi thật sẽ vẫn 400 ở lần gọi sau.
    return "invalid_argument" in low or "request contains an invalid argument" in low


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


def _resolve_provider(raw: str | None) -> str:
    """Đọc tên nhà cung cấp LLM; rác/trống → mặc định Gemini."""
    value = str(raw or "").strip().casefold()
    return PROVIDER_ALIASES.get(value, DEFAULT_PROVIDER)


def _provider_label(provider: str) -> str:
    return PROVIDER_LABELS.get(provider, PROVIDER_LABELS[DEFAULT_PROVIDER])


def _provider_api_key(provider: str) -> str:
    for env_name in PROVIDER_API_KEY_ENVS.get(provider, ()):
        value = os.environ.get(env_name, "")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _provider_model(provider: str, explicit_model: str | None = None) -> str:
    """Chọn model theo provider; tên rác quay về mặc định an toàn."""
    raw_model = str(explicit_model).strip() if explicit_model else ""
    if not raw_model:
        for env_name in PROVIDER_MODEL_ENVS.get(provider, ()):
            candidate = os.environ.get(env_name, "")
            if isinstance(candidate, str) and candidate.strip():
                raw_model = candidate.strip()
                break
    fallback = DEFAULT_PROVIDER_MODELS.get(provider, DEFAULT_MODEL)
    return raw_model if MODEL_NAME_RE.match(raw_model) else fallback


def _text_parts(parts) -> str:
    if not isinstance(parts, list):
        return ""
    return "".join(
        part["text"] for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    )


def _current_image_part(parts) -> tuple[str, str] | None:
    if not isinstance(parts, list):
        return None
    for part in parts:
        if not isinstance(part, dict):
            continue
        inline = part.get("inlineData")
        if isinstance(inline, dict) and isinstance(inline.get("data"), str) and inline.get("data"):
            mime = inline.get("mimeType")
            return (mime if isinstance(mime, str) and mime else "image/jpeg", inline["data"])
    return None


def _history_as_messages(history) -> list[dict]:
    """Chuyển lịch sử phiên (role user/model kiểu Gemini) sang messages user/assistant."""
    messages = []
    for turn in history or []:
        if not isinstance(turn, dict):
            continue
        role = "assistant" if turn.get("role") == "model" else "user"
        messages.append({"role": role, "content": _text_parts(turn.get("parts"))})
    return messages


def _openai_base_url() -> str:
    raw = str(os.environ.get("OPENAI_BASE_URL") or OPENAI_DEFAULT_BASE_URL).strip().rstrip("/")
    return raw or OPENAI_DEFAULT_BASE_URL


def _anthropic_base_url() -> str:
    raw = str(os.environ.get("ANTHROPIC_BASE_URL") or ANTHROPIC_DEFAULT_BASE_URL).strip().rstrip("/")
    return raw or ANTHROPIC_DEFAULT_BASE_URL


def _build_openai_request(model: str, system_text: str, history, parts, api_key: str):
    messages = [{"role": "system", "content": system_text}]
    messages.extend(_history_as_messages(history))
    question = _text_parts(parts)
    image = _current_image_part(parts)
    if image is not None:
        mime, data = image
        content = [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
        ]
    else:
        content = question
    messages.append({"role": "user", "content": content})
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": REMOTE_MAX_TOKENS,
        "temperature": REMOTE_TEMPERATURE,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    return f"{_openai_base_url()}/chat/completions", payload, headers


def _build_claude_request(model: str, system_text: str, history, parts, api_key: str):
    messages = _history_as_messages(history)
    question = _text_parts(parts)
    image = _current_image_part(parts)
    if image is not None:
        mime, data = image
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}},
            {"type": "text", "text": question},
        ]
    else:
        content = question
    messages.append({"role": "user", "content": content})
    payload = {
        "model": model,
        "max_tokens": REMOTE_MAX_TOKENS,
        "temperature": REMOTE_TEMPERATURE,
        "system": system_text,
        "messages": messages,
    }
    headers = {
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_VERSION,
        "Content-Type": "application/json",
    }
    return f"{_anthropic_base_url()}/messages", payload, headers


def _openai_response(body: dict) -> tuple[str, dict]:
    if not isinstance(body, dict):
        raise KeyError("body")
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise KeyError("choices")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise KeyError("message")
    content = message.get("content")
    if isinstance(content, str):
        text = content.strip()
    elif isinstance(content, list):
        text = "".join(
            block.get("text", "") for block in content
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        ).strip()
    else:
        raise KeyError("content")
    if not text:
        raise KeyError("empty")
    usage = body.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    details = usage.get("prompt_tokens_details")
    if not isinstance(details, dict):
        details = {}
    parsed_usage = {
        "input_tokens": int(usage.get("prompt_tokens", 0) or 0),
        "output_tokens": int(usage.get("completion_tokens", 0) or 0),
        "image_tokens": int(details.get("image_tokens", 0) or 0),
    }
    return text, parsed_usage


def _claude_response(body: dict) -> tuple[str, dict]:
    if not isinstance(body, dict):
        raise KeyError("body")
    content = body.get("content")
    if isinstance(content, str):
        text = content.strip()
    elif isinstance(content, list):
        text = "".join(
            block.get("text", "") for block in content
            if isinstance(block, dict)
            and block.get("type", "text") == "text"
            and isinstance(block.get("text"), str)
        ).strip()
    else:
        raise KeyError("content")
    if not text:
        raise KeyError("empty")
    usage = body.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    parsed_usage = {
        "input_tokens": int(usage.get("input_tokens", 0) or 0),
        "output_tokens": int(usage.get("output_tokens", 0) or 0),
        "image_tokens": 0,
    }
    return text, parsed_usage


class PageTutorClient:
    """Hỏi LLM về một trang vở đã được Privacy Gate cho qua."""

    def __init__(self, system_prompt: str, model: str | None = None, timeout: float | None = None,
                 idle_seconds: float | None = None, provider: str | None = None):
        # 10 phần tử = 5 lượt hỏi–đáp gần nhất của phiên (issue #21). Chỉ chữ, không bao giờ giữ ảnh (Q10).
        self.history = deque(maxlen=SESSION_MAX_TURNS * 2)
        # Khoá bảo vệ phiên khi luồng nền LLM chạy song song với thao tác đổi phiên của người dùng.
        self._lock = threading.RLock()
        self._session_seq = 0
        _load_dotenv()
        self.system_prompt = system_prompt
        # D5: LLM_PROVIDER=gemini (mặc định) | openai | claude; tham số provider thắng env.
        raw_provider = provider if provider is not None else os.environ.get("LLM_PROVIDER")
        self.provider = _resolve_provider(raw_provider)
        self.provider_label = _provider_label(self.provider)
        self.api_key = _provider_api_key(self.provider)
        # Tên model rác (khoảng trắng, URL lạ) quay về mặc định thay vì gọi API bằng chuỗi hỏng.
        self.model = _provider_model(self.provider, model)
        self.timeout = _positive_float(
            timeout if timeout is not None else os.environ.get("LLM_TIMEOUT"), 15.0
        )
        self.idle_seconds = _positive_float(
            idle_seconds if idle_seconds is not None else os.environ.get("AI_SESSION_IDLE_SECONDS"),
            SESSION_IDLE_SECONDS,
        )
        self.session_id = new_session_id()
        self.last_reset_reason = "start"
        self._last_activity = time.monotonic()
        # Model đã trả HTTP 400 vì không hỗ trợ thinkingConfig (khỏi gửi lại field này).
        self._thinking_unsupported_models: set[str] = set()

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def set_system_prompt(self, prompt: str) -> None:
        """
        Đổi prompt nền theo cô giáo / chế độ song ngữ hiện tại (teacher_personas).

        Chỉ đổi prompt của các lượt SAU; lịch sử phiên đang giữ vẫn nguyên.
        Prompt rỗng hoặc sai kiểu là lỗi lập trình nên báo ngay để tránh gửi
        systemInstruction hỏng lên API.
        """
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("system_prompt phải là chuỗi không rỗng")
        with self._lock:
            self.system_prompt = prompt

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

        An toàn khi luồng nền đang chờ LLM: `_session_seq` tăng lên, nên câu trả lời của
        phiên cũ về sau sẽ KHÔNG được ghi vào lịch sử phiên mới (issue #21).
        """
        with self._lock:
            self.session_id = new_session_id()
            self.history.clear()
            self._last_activity = time.monotonic()
            self.last_reset_reason = reason
            self._session_seq += 1
            return self.session_id

    def session_label(self) -> str:
        return f"{self.session_id} · {self.turns} lượt"

    def _begin_turn(self):
        """Chốt (seq, session_id, lịch sử) ngay trước khi gọi HTTP; tự cắt phiên nếu nghỉ quá lâu."""
        with self._lock:
            if self.session_expired():
                self.start_new_session(reason="idle")
            self._last_activity = time.monotonic()
            return self._session_seq, self.session_id, list(self.history)

    def _commit_turn(self, seq: int, question: str, answer: str) -> bool:
        """
        Ghi lượt vào lịch sử CHỈ khi phiên chưa bị đổi trong lúc chờ LLM.
        Trả False nếu lượt này thuộc phiên đã đóng (bấm 'n'/đổi trang) — không làm ô nhiễm phiên mới.
        """
        with self._lock:
            if self._session_seq != seq:
                return False
            self.history.extend((
                {"role": "user", "parts": [{"text": question}]},
                {"role": "model", "parts": [{"text": answer}]},
            ))
            self._last_activity = time.monotonic()
            return True

    def ask_page(self, image_jpeg: bytes, question: str, estimated_image_tokens: int = 0,
                 system_prompt: str | None = None,
                 salutation: str | None = None) -> dict:
        """
        Gửi ảnh JPEG (đã qua cổng + đã tối ưu) và câu hỏi của bé. Không bao giờ ném lỗi:
        luôn trả dict dùng được cho log, kể cả khi offline/lỗi mạng (D3 suy giảm êm).

        `system_prompt`: prompt theo thầy/cô giáo/chế độ song ngữ cho riêng lượt này.
        Bỏ trống → dùng prompt nền đã đặt bằng `set_system_prompt`/lúc khởi tạo.
        `salutation`: "cô" | "thầy" để chỉnh lời hướng dẫn cho khớp vai; bỏ trống thì
        tự nhận ra từ `system_prompt` nếu có.
        """
        return self._ask(
            parts=[
                {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(image_jpeg).decode("ascii")}},
                {"text": question},
            ],
            question=question,
            estimated_image_tokens=estimated_image_tokens,
            system_prompt=system_prompt,
            salutation=salutation,
        )

    def ask_followup(self, question: str, system_prompt: str | None = None,
                     salutation: str | None = None) -> dict:
        """
        Hỏi tiếp trong cùng phiên mà không cần chụp lại trang (issue #21, mục 3.3).
        Chỉ gửi chữ, không kèm ảnh — lịch sử phiên giúp robot hiểu câu nối tiếp.

        `system_prompt`: prompt theo thầy/cô giáo/chế độ song ngữ cho riêng lượt này.
        """
        return self._ask(parts=[{"text": question}], question=question, estimated_image_tokens=0,
                         instruction=FOLLOWUP_INSTRUCTION, system_prompt=system_prompt,
                         salutation=salutation)

    def _ask(self, parts: list, question: str, estimated_image_tokens: int = 0,
             instruction: str = PAGE_INSTRUCTION, system_prompt: str | None = None,
             salutation: str | None = None) -> dict:
        result = {
            "status": "offline", "answer": OFFLINE_ANSWER, "provider": self.provider_label,
            "model": self.model,
            "input_tokens": 0, "output_tokens": 0, "image_tokens": 0, "llm_latency_ms": None,
            # Trả kèm phiên để báo cáo/log ghi đúng phiên, kể cả khi phiên bị đổi giữa chừng (#21).
            "session_id": self.session_id, "session_turns": self.turns, "committed": False,
        }
        if not self.configured:
            return result

        session_seq, active_session_id, history = self._begin_turn()
        prior_turns = len(history) // 2
        result.update(session_id=active_session_id, session_turns=prior_turns)
        # Prompt theo cô/chế độ song ngữ chỉ áp cho lượt này nếu được truyền vào;
        # prompt rỗng/sai kiểu quay về prompt nền để không gửi systemInstruction hỏng.
        with self._lock:
            base_prompt = self.system_prompt
        if isinstance(system_prompt, str) and system_prompt.strip():
            base_prompt = system_prompt
        effective_instruction = _instruction_for_salutation(
            instruction, _resolve_salutation(salutation, base_prompt)
        )
        system_text = f"{base_prompt}\n\n{effective_instruction}"
        turn_started = time.perf_counter()
        if self.provider != "gemini":
            return self._ask_remote(
                result=result, session_seq=session_seq, question=question,
                estimated_image_tokens=estimated_image_tokens, history=history,
                parts=parts, prior_turns=prior_turns, system_text=system_text,
                turn_started=turn_started,
            )
        base_generation_config = {"maxOutputTokens": 1024, "temperature": 0.4}
        payload = {
            "systemInstruction": {"parts": [{"text": system_text}]},
            "contents": [*history, {"role": "user", "parts": parts}],
            "generationConfig": dict(base_generation_config),
        }
        model_choices = [self.model] + [m for m in MODEL_FALLBACKS if m != self.model]
        model_index = 0
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        attempt = 0
        while attempt <= MAX_RETRIES:
            model = model_choices[model_index]
            url = GEMINI_URL.format(model=model)
            result["model"] = model
            generation_config = dict(base_generation_config)
            thinking_config = _fast_thinking_config(model)
            if thinking_config is not None and model not in self._thinking_unsupported_models:
                generation_config["thinkingConfig"] = thinking_config
            payload["generationConfig"] = generation_config
            try:
                res = requests.post(url, json=payload, headers=headers, timeout=self.timeout)
                if res.status_code == 404 and model_index + 1 < len(model_choices):
                    # Model cấu hình bị Google khai tử hoặc không cấp quyền → thử model dự phòng.
                    # Không tính là một lần retry mạng nên không chờ thêm.
                    model_index += 1
                    continue
                if (res.status_code == 400 and "thinkingConfig" in generation_config
                        and _is_thinking_config_rejection(res)):
                    # Model không hỗ trợ thinkingConfig → gọi lại ngay cùng model không kèm field này.
                    self._thinking_unsupported_models.add(model)
                    continue
                retryable = res.status_code == 429 or res.status_code >= 500
                if res.status_code != 200:
                    if retryable and attempt < MAX_RETRIES:
                        attempt += 1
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
                # Đọc token TRƯỚC khi ghi lịch sử: nếu metadata hỏng thì không được commit
                # rồi retry làm trùng lượt trong bộ nhớ phiên.
                usage = _usage(body)
                committed = self._commit_turn(session_seq, question, text)
                if model_index:
                    # Model dự phòng chạy được → dùng luôn cho các lượt sau, khỏi 404 mỗi lượt.
                    self.model = model
                result.update(status="ok", answer=text, committed=committed,
                              session_turns=prior_turns + (1 if committed else 0),
                              llm_latency_ms=round((time.perf_counter() - turn_started) * 1000), **usage)
                if not result["image_tokens"]:
                    result["image_tokens"] = int(estimated_image_tokens)
                return result
            except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
                attempt += 1
                if attempt > MAX_RETRIES:
                    break
                time.sleep(0.5)
        result.update(status="error", answer=ERROR_ANSWER)
        return result

    def _ask_remote(self, *, result: dict, session_seq: int, question: str,
                    estimated_image_tokens: int, history, parts, prior_turns: int,
                    system_text: str, turn_started: float) -> dict:
        """Gọi OpenAI Chat Completions hoặc Claude Messages theo cấu hình D5."""
        model = self.model
        result["model"] = model
        if self.provider == "openai":
            url, payload, headers = _build_openai_request(
                model, system_text, history, parts, self.api_key
            )
            parse_response = _openai_response
        else:
            url, payload, headers = _build_claude_request(
                model, system_text, history, parts, self.api_key
            )
            parse_response = _claude_response
        attempt = 0
        while attempt <= MAX_RETRIES:
            try:
                res = requests.post(url, json=payload, headers=headers, timeout=self.timeout)
                if res.status_code == 429 or res.status_code >= 500:
                    if attempt < MAX_RETRIES:
                        attempt += 1
                        time.sleep(0.5)
                        continue
                    break
                if res.status_code != 200:
                    break
                body = res.json()
                text, usage = parse_response(body)
                committed = self._commit_turn(session_seq, question, text)
                result.update(status="ok", answer=text, committed=committed,
                              session_turns=prior_turns + (1 if committed else 0),
                              llm_latency_ms=round((time.perf_counter() - turn_started) * 1000), **usage)
                if not result["image_tokens"]:
                    result["image_tokens"] = int(estimated_image_tokens)
                return result
            except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
                attempt += 1
                if attempt > MAX_RETRIES:
                    break
                time.sleep(0.5)
        result.update(status="error", answer=ERROR_ANSWER)
        return result
