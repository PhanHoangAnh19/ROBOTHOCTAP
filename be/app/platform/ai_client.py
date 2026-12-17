# Tầng nền tảng: gọi LLM văn bản, timeout/retry; trả kèm token để ghi log, không ghi nội dung.
import json
import time
import urllib.error
import urllib.request

from app.common.logger import get_logger
from app.config import get_settings

logger = get_logger(__name__)


class LLMError(Exception):
    pass


class LLMNotConfigured(LLMError):
    """Chưa có provider nào được cấu hình: coi là chế độ offline, không phải lỗi gọi."""


class LLMResult(str):
    """Câu trả lời LLM (dùng như chuỗi thường) kèm số liệu cho log LLM: provider, model, token."""

    def __new__(cls, text, *, provider=None, model=None, input_tokens=0, output_tokens=0, image_tokens=0):
        obj = super().__new__(cls, text)
        obj.provider = provider
        obj.model = model
        obj.input_tokens = input_tokens
        obj.output_tokens = output_tokens
        obj.image_tokens = image_tokens
        return obj


def _int(value):
    return value if isinstance(value, int) and value >= 0 else 0


def _usage(body):
    """Đọc token từ `usage` (OpenAI) hoặc `usageMetadata` (Gemini); thiếu thì trả 0."""
    usage = body.get("usage", body.get("usageMetadata", {}))
    if not isinstance(usage, dict):
        return {"input": 0, "output": 0, "image": 0}
    image = 0
    details = usage.get("promptTokensDetails")
    if isinstance(details, list):
        image = sum(_int(item.get("tokenCount")) for item in details
                    if isinstance(item, dict) and item.get("modality") == "IMAGE")
    return {
        "input": _int(usage.get("prompt_tokens", usage.get("promptTokenCount"))),
        "output": _int(usage.get("completion_tokens", usage.get("candidatesTokenCount"))),
        "image": image,
    }


def _request(url, data, headers):
    settings = get_settings()
    for attempt in range(settings.llm_retries + 1):
        started = time.monotonic()
        try:
            request = urllib.request.Request(
                url, data=json.dumps(data).encode("utf-8"),
                headers={"Content-Type": "application/json", **headers},
            )
            with urllib.request.urlopen(request, timeout=settings.llm_timeout) as result:
                body = json.loads(result.read().decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("Phản hồi LLM phải là JSON object")
            logger.info("llm latency_ms=%.1f tokens=%s", (time.monotonic() - started) * 1000, _usage(body))
            return body
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            logger.warning("llm attempt=%s latency_ms=%.1f error_type=%s",
                           attempt + 1, (time.monotonic() - started) * 1000, type(exc).__name__)
            retryable = not isinstance(exc, urllib.error.HTTPError) or exc.code == 429 or exc.code >= 500
            if not retryable or attempt == settings.llm_retries:
                raise LLMError("Không gọi được LLM") from None
            time.sleep(min(0.25 * (2 ** attempt), 2))


def openai_completion(base_url, api_key, model, system_prompt, question, history=None):
    messages = [{"role": "system", "content": system_prompt}]
    for turn in history or []:
        messages.extend([
            {"role": "user", "content": turn["question"]},
            {"role": "assistant", "content": turn["answer"]},
        ])
    messages.append({"role": "user", "content": question})
    result = _request(
        base_url.rstrip("/") + "/chat/completions",
        {"model": model, "messages": messages}, {"Authorization": f"Bearer {api_key}"},
    )
    try:
        text = result["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, AttributeError, TypeError):
        raise LLMError("Phản hồi LLM không hợp lệ") from None
    tokens = _usage(result)
    return LLMResult(text, provider="OpenAI-compatible", model=model, input_tokens=tokens["input"],
                     output_tokens=tokens["output"], image_tokens=tokens["image"])


def gemini_text(body):
    """Ghép mọi mảnh văn bản của câu trả lời Gemini (bỏ mảnh "suy nghĩ"); Gemini đôi khi tách
    một câu trả lời thành nhiều parts, chỉ đọc parts[0] sẽ cắt cụt (vd "Chào con. Con hỏi")."""
    parts = body["candidates"][0]["content"]["parts"]
    text = "".join(p["text"] for p in parts if isinstance(p, dict) and "text" in p and not p.get("thought"))
    if not text.strip():
        raise KeyError("Gemini không trả văn bản")
    return text.strip()


def gemini_completion(system_prompt, question, history=None):
    settings = get_settings()
    api_key = settings.gemini_api_key.get_secret_value()
    if not api_key:
        raise LLMNotConfigured("Chưa cấu hình Gemini")
    contents = []
    for turn in history or []:
        contents.extend([
            {"role": "user", "parts": [{"text": turn["question"]}]},
            {"role": "model", "parts": [{"text": turn["answer"]}]},
        ])
    contents.append({"role": "user", "parts": [{"text": question}]})
    result = _request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent",
        # Prompt hệ thống đi riêng qua systemInstruction: nếu ghép chung một chuỗi với câu hỏi,
        # prompt dài (có ví dụ mẫu) khiến model tưởng câu hỏi là một phần ví dụ và bỏ qua nó.
        {"systemInstruction": {"parts": [{"text": system_prompt}]},
         "contents": contents},
        {"x-goog-api-key": api_key},
    )
    try:
        text = gemini_text(result)
    except (KeyError, IndexError, AttributeError, TypeError):
        raise LLMError("Phản hồi Gemini không hợp lệ") from None
    tokens = _usage(result)
    return LLMResult(text, provider="Gemini", model=settings.gemini_model, input_tokens=tokens["input"],
                     output_tokens=tokens["output"], image_tokens=tokens["image"])
