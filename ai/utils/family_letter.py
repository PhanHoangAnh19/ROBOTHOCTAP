"""
family_letter.py — "Lá Thư Yêu Thương từ Ba Mẹ" (E4, gói Robot Người Nhà 10cm).

Nguồn thư (ưu tiên giảm dần):
    1. Hàng đợi trong RAM do Backend/UI đẩy vào qua `push(text)` (giao diện sẵn
       cho Dashboard sau này — hiện chưa cần BE để demo).
    2. Biến môi trường `AI_FAMILY_LETTER` (tiện test/demo nhanh).
    3. File local `ai/family_letter.txt` (đã nằm trong .gitignore, KHÔNG commit).

Nguyên tắc:
    - Chỉ là 1 đoạn văn ngắn (mặc định <= 240 ký tự) để Robot đọc bằng giọng
      ấm áp; KHÔNG chứa URL/ký tự lạ/emoji, KHÔNG ghi ảnh, KHÔNG gọi mạng.
    - Mỗi thư chỉ đọc MỘT lần: `peek()` trả thư đang chờ, nơi gọi đọc xong mới
      `ack()`; chưa `ack()` (vd loa chưa phát được) thì `peek()` vẫn trả lại
      đúng thư đó để thử lại, nhưng đã `ack()` thì không bao giờ đọc lặp.
    - Thuần Python, không phụ thuộc thư viện ngoài, không đọc giờ hệ thống.

API cho nơi nối (main_monitor):
    box = FamilyLetterBox()
    text = box.peek()                 # str | None
    if text and speaker.say(f"Ba mẹ nhắn con nè: {text}"):
        box.ack()
    # Backend/UI sau này: box.push("Cố lên con nhé!")
"""

from collections import deque
import math
import os
from pathlib import Path
import re
import unicodedata

DEFAULT_ENV_VAR = "AI_FAMILY_LETTER"
DEFAULT_MAX_CHARS = 240
DEFAULT_LETTER_PATH = Path(__file__).resolve().parent.parent / "family_letter.txt"

_URL_RE = re.compile(
    r"(?:https?://|ftp://|www\.)\S+"
    r"|(?:\b[a-z0-9-]+\.)+(?:com|net|org|edu|gov|vn|io|info|me|co)\b(?:/\S*)?",
    re.IGNORECASE,
)
_SAFE_EXTRA = set(" .,!?:;'\"()-+/%…")
_MAX_READ_BYTES = 16384


def clean_letter(text, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """
    Chuẩn hoá 1 lá thư cho TTS:
      - Bỏ URL/domain, emoji, ký tự điều khiển, ký tự lạ;
      - Gộp xuống dòng/khoảng trắng thành 1 dòng;
      - Cắt gọn <= max_chars (có dấu … nếu bị cắt).
    Trả về "" nếu rỗng/không có nội dung đọc được.
    """
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 1:
        raise ValueError(f"max_chars phải là số nguyên >= 1, nhận {max_chars!r}")
    if text is None:
        return ""
    text = str(text)
    text = unicodedata.normalize("NFC", text)
    text = _URL_RE.sub(" ", text)

    kept = []
    for ch in text:
        if ch in "\u200b\u200c\u200d\ufeff":
            continue
        if ch.isalnum() or ch in _SAFE_EXTRA:
            kept.append(ch)
        elif ch.isspace():
            kept.append(" ")
        # còn lại (emoji, ký hiệu, dấu kết hợp lẻ...) bỏ
    cleaned = "".join(kept)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;:-")
    # gom dấu câu lặp lại kiểu "!!!!" -> "!" cho giọng đọc tự nhiên
    cleaned = re.sub(r"([!?.,])\1{2,}", r"\1\1", cleaned)
    cleaned = re.sub(r"\s+([,.!?;:])", r"\1", cleaned)
    cleaned = cleaned.strip()
    if not cleaned:
        return ""
    if len(cleaned) > max_chars:
        if max_chars == 1:
            return "…"
        cut = cleaned[: max_chars - 1].rstrip(" ,;:-")
        cleaned = cut + "…"
    return cleaned[:max_chars]


class FamilyLetterBox:
    """
    Hộp thư 1 lần đọc cho Robot. Một instance dùng cho cả phiên.

    path:        file thư local (mặc định ai/family_letter.txt).
    env_var:     tên biến môi trường (mặc định AI_FAMILY_LETTER).
    max_chars:   giới hạn ký tự sau làm sạch (mặc định 240).
    env:         mapping thay thế os.environ (dùng cho test).
    """

    def __init__(
        self,
        path=None,
        env_var: str = DEFAULT_ENV_VAR,
        max_chars: int = DEFAULT_MAX_CHARS,
        env=None,
    ):
        if not isinstance(env_var, str) or not env_var.strip():
            raise ValueError("env_var phải là chuỗi không rỗng")
        if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 1:
            raise ValueError(f"max_chars phải là số nguyên >= 1, nhận {max_chars!r}")
        self.path = Path(path) if path is not None else DEFAULT_LETTER_PATH
        self.env_var = env_var
        self.max_chars = max_chars
        self._env = env
        self._queue = deque()       # thư Backend/UI đẩy vào (chờ đọc)
        self._acked_signature = None
        self._pending = None        # {"text", "source", "signature"} đang chờ ack

    # ---------- Giao diện Backend/UI (sẵn sàng nối sau) ----------

    def push(self, text) -> bool:
        """Nhận 1 dòng thư từ Backend/UI. Trả True nếu thư hợp lệ và đã xếp hàng."""
        cleaned = clean_letter(text, self.max_chars)
        if not cleaned:
            return False
        self._queue.append(cleaned)
        return True

    # ---------- Đọc thư ----------

    @property
    def pending(self):
        return self._pending["text"] if self._pending is not None else None

    def peek(self):
        """
        Trả thư đang chờ đọc (str) hoặc None. KHÔNG tự xoá thư: nơi gọi phải
        gọi `ack()` sau khi đã đưa vào loa thành công. Gọi lại `peek()` khi
        chưa `ack()` sẽ trả lại đúng thư đó (an toàn khi phát lỗi).
        """
        if self._pending is not None:
            return self._pending["text"]

        if self._queue:
            text = self._queue[0]
            self._pending = {"text": text, "source": "queue", "signature": None}
            return text

        text, source = self._read_local_source()
        if not text:
            return None
        if self._acked_signature == text:
            return None
        self._pending = {"text": text, "source": source, "signature": text}
        return text

    def ack(self) -> bool:
        """Xác nhận đã đọc thư đang chờ → thư không bao giờ bị đọc lặp."""
        if self._pending is None:
            return False
        source = self._pending["source"]
        if source == "queue":
            if self._queue and self._queue[0] == self._pending["text"]:
                self._queue.popleft()
        else:
            self._acked_signature = self._pending["signature"]
        self._pending = None
        return True

    def reset(self, clear_queue: bool = False) -> None:
        """Xoá trạng thái chờ/đã đọc (đầu phiên mới). Tuỳ chọn xoá luôn hàng đợi."""
        self._pending = None
        self._acked_signature = None
        if clear_queue:
            self._queue.clear()

    # ---------- Nội bộ ----------

    def _read_env_map(self):
        return os.environ if self._env is None else self._env

    def _read_file_text(self) -> str:
        try:
            with open(self.path, "r", encoding="utf-8", errors="ignore") as handle:
                return handle.read(_MAX_READ_BYTES)
        except (OSError, ValueError, TypeError):
            return ""

    def _read_local_source(self):
        env_map = self._read_env_map()
        env_raw = env_map.get(self.env_var, "") if env_map is not None else ""
        env_text = clean_letter(env_raw, self.max_chars) if isinstance(env_raw, str) else ""
        if env_text:
            return env_text, "env"
        file_text = clean_letter(self._read_file_text(), self.max_chars)
        if file_text:
            return file_text, "file"
        return "", None


def _finite_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


__all__ = ["FamilyLetterBox", "clean_letter", "DEFAULT_ENV_VAR", "DEFAULT_MAX_CHARS", "DEFAULT_LETTER_PATH"]
