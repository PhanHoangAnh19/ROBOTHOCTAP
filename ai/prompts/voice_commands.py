"""
voice_commands.py — Bộ nhận diện lệnh thoại điều khiển Robot Học Tập 100% bằng giọng nói
(Bước 3, phục vụ Pi 5 không bàn phím).

Vai trò:
    Chuyển một câu bé nói (hoặc gõ) thành 1 trong 10 hành động của robot:
      page_capture      — chụp/đọc trang vở đang cầm
      read_letter       — đọc thư/lời nhắn của ba mẹ
      start_quiz        — chơi đố vui giải lao
      start_teach_back  — chơi Bé làm thầy / bắt lỗi
      private_chat_on   — mở chế độ tâm sự
      private_chat_off  — thoát chế độ tâm sự, quay lại học
      care_break        — nghỉ một chút / nhắc uống nước / nghỉ mắt
      snooze            — bật chế độ yên lặng tạm thời
      new_session       — sang bài/phiên học mới
      repeat_last       — đọc lại/nói lại câu vừa rồi chậm hơn

API chính:
    parse_robot_voice_command(text: str) -> dict | None
        Trả về {"action": str, "question": str, "ack_hint": str} khi khớp lệnh.
        Trả về None nếu:
          - câu là câu hỏi bài tập/chuyện trò bình thường;
          - câu là lệnh đổi thầy/cô hoặc đổi chế độ song ngữ (để
            teacher_personas.detect_voice_command xử lý, không giẫm chân);
          - text rỗng/không hợp lệ/quá dài.

Nguyên tắc an toàn & hiệu năng:
    - Module thuần Python, không I/O, không đọc giờ hệ thống, không lưu text.
    - Chịu được lỗi nhẹ của Whisper: không dấu, hoa/thường, dấu câu, từ đệm
      ("cô ơi", "nha", "đi", "giúp con"...) và vài biến thể dễ nghe nhầm.
    - Không dùng regex lồng lặp dễ bùng nổ (ReDoS): từ đệm được cắt token ở
      hai đầu trước, lõi lệnh so khớp trọn câu (`^...$`) nên chạy tuyến tính
      kể cả với câu rất dài.
    - Riêng `page_capture`: nếu bé nói kèm nội dung hỏi bài (vd "xem vở giúp
      con bài 2") thì giữ nguyên câu gốc vào `question`; nếu chỉ là lệnh trần
      ("chụp vở đi") thì `question=""`.
    - KHÔNG hijack câu hỏi học tập thông thường ("viết lá thư cho bạn",
      "câu đố toán lớp 3", "uống nước sôi có sao không", "từ yên lặng nghĩa là gì"...).
"""

import re
import unicodedata

ACTION_PAGE_CAPTURE = "page_capture"
ACTION_READ_LETTER = "read_letter"
ACTION_START_QUIZ = "start_quiz"
ACTION_START_TEACH_BACK = "start_teach_back"
ACTION_PRIVATE_CHAT_ON = "private_chat_on"
ACTION_PRIVATE_CHAT_OFF = "private_chat_off"
ACTION_CARE_BREAK = "care_break"
ACTION_SNOOZE = "snooze"
ACTION_NEW_SESSION = "new_session"
ACTION_REPEAT_LAST = "repeat_last"

ACTION_ORDER = (
    ACTION_PAGE_CAPTURE,
    ACTION_READ_LETTER,
    ACTION_START_QUIZ,
    ACTION_START_TEACH_BACK,
    ACTION_PRIVATE_CHAT_ON,
    ACTION_PRIVATE_CHAT_OFF,
    ACTION_CARE_BREAK,
    ACTION_SNOOZE,
    ACTION_NEW_SESSION,
    ACTION_REPEAT_LAST,
)

ACK_HINTS = {
    ACTION_PAGE_CAPTURE: "Con giữ vở yên một xíu để cô chụp thật nét nha!",
    ACTION_READ_LETTER: "Để cô đọc lời nhắn của ba mẹ cho con nghe nhé!",
    ACTION_START_QUIZ: "Mình chơi đố vui một chút nha con!",
    ACTION_START_TEACH_BACK: "Bây giờ con làm thầy, cô làm trò nha!",
    ACTION_PRIVATE_CHAT_ON: "Cô nghe nè, con cứ kể cho cô nghe nha.",
    ACTION_PRIVATE_CHAT_OFF: "Mình quay lại bài học tiếp nha con!",
    ACTION_CARE_BREAK: "Con nghỉ một chút và uống nước cho khỏe nha!",
    ACTION_SNOOZE: "Cô sẽ yên lặng một lát để con tập trung nha.",
    ACTION_NEW_SESSION: "Mình sang bài mới nha con!",
    ACTION_REPEAT_LAST: "Cô đọc lại chậm hơn cho con nghe nha!",
}

# Transcript giọng nói thực tế ngắn; câu dài bất thường (whisper lỗi/nhiễu)
# không cần đoán lệnh — chặn để giữ độ phức tạp O(n) tuyệt đối.
MAX_COMMAND_CHARS = 400


# ──────────────────────────────────────────────
# CHUẨN HOÁ VĂN BẢN
# ──────────────────────────────────────────────

def _fold(text: str) -> str:
    """Bỏ dấu tiếng Việt + chữ thường + ký tự lạ để so khớp lệnh (kể cả bé nói không dấu)."""
    text = (text or "").lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", text)
    ascii_text = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    ascii_text = ascii_text.replace("đ", "d")
    return " ".join(re.findall(r"[a-z0-9]+", ascii_text))


# ──────────────────────────────────────────────
# LỆNH ĐỔI THẦY/CÔ HOẶC SONG NGỮ — NHƯỜNG CHO teacher_personas.py
# ──────────────────────────────────────────────

def _is_teacher_or_language_command(text: str) -> bool:
    """
    Nhường mọi lệnh đổi thầy/cô hoặc đổi ngôn ngữ cho teacher_personas.py.
    Import lười để tránh vòng lặp import giữa các module prompts.
    """
    try:
        try:
            from ai.prompts.teacher_personas import detect_voice_command
        except ImportError:
            from prompts.teacher_personas import detect_voice_command
    except Exception:
        return False
    try:
        return detect_voice_command(text) is not None
    except Exception:
        return False


# ──────────────────────────────────────────────
# CẮT TỪ ĐỆM HAI ĐẦU (KHÔNG REGEX LỒNG LẶP)
# ──────────────────────────────────────────────

_PREFIX_PHRASES = (
    ("lam", "on"),
    ("lam", "giup"),
    ("xin", "moi"),
    ("che", "do"),
    ("bat", "dau"),
)

_LEAD_TOKENS = {
    "co", "thay", "robot", "ban", "be", "con", "em",
    "oi", "a", "o", "ne", "nhi", "da", "vang",
    "xin", "moi", "nao", "choi", "muon", "can", "minh", "cho", "thoi", "giup",
}

_TAIL_TOKENS = {
    "nha", "na", "nhe", "nhi", "di", "voi", "thoi", "luon", "ngay",
    "a", "da", "co", "khong", "con", "ha", "hen", "hong", "dau", "roi",
    "nua", "duoc", "chut", "mot", "xiu", "giup", "cho", "thay", "minh",
    "be", "em", "thi", "nay",
}


def _strip_polite_tokens(tokens: list[str]) -> list[str]:
    """Bỏ cụm/từ đệm xã giao ở đầu và cuối câu; giữ nguyên phần lõi ở giữa."""
    start, end = 0, len(tokens)
    changed = True
    while changed and start < end:
        changed = False
        # Cụm 2 từ đầu câu (vd "làm ơn", "chế độ")
        if end - start >= 2 and (tokens[start], tokens[start + 1]) in _PREFIX_PHRASES:
            start += 2
            changed = True
            continue
        if tokens[start] in _LEAD_TOKENS:
            start += 1
            changed = True
        if start < end and tokens[end - 1] in _TAIL_TOKENS:
            # Giữ "thầy" trong cụm lõi "làm thầy" (Bé làm thầy), không cắt nhầm làm từ đệm cuối.
            if tokens[end - 1] == "thay" and end - 2 >= start and tokens[end - 2] == "lam":
                pass
            else:
                end -= 1
                changed = True
    return tokens[start:end]


# ──────────────────────────────────────────────
# CHẶN HIJACK CÂU HỎI BÌNH THƯỜNG
# ──────────────────────────────────────────────

_QUESTION_GUARD_RE = re.compile(
    r"\b(?:nghia\s+la(?: gi| gi the| sao| chi)?|la\s+gi|tai\s+sao|vi\s+sao|the\s+nao|"
    r"nhu\s+the\s+nao|bao\s+nhieu|lam\s+sao|lam\s+the\s+nao|"
    r"co\s+sao(?:\s+khong)?|sao\s+khong|co\s+phai|co\s+dung|"
    r"danh\s+van\s+la|viet\s+the\s+nao|giai\s+thich|cho\s+con\s+hoi)\b"
)


# ──────────────────────────────────────────────
# CHỤP TRANG VỞ (cho phép câu hỏi đi kèm)
# ──────────────────────────────────────────────

_PAGE_CAPTURE_PATTERNS = (
    # "chụp vở", "chụp ảnh vở", "xem vở giúp con", "nhìn vở", "đọc bài trên vở"
    re.compile(
        r"\b(?:chup|xem|nhin|doc)\s+(?:(?:anh|hinh)\s+)?(?:(?:bai|trang)\s+)?"
        r"(?:(?:tren|trong|o|vao)\s+)?(?:vo)\b"
    ),
    # "xem bài này", "đọc bài này", "nhìn trang này"
    re.compile(r"\b(?:chup|xem|nhin|doc)\s+(?:bai|trang)\s+nay\b"),
    # "chụp/đọc bài trên vở"
    re.compile(r"\b(?:chup|xem|nhin|doc)\s+(?:bai|trang)\s+(?:tren|trong|o|vao)\s+(?:vo|bai)\b"),
)

# Whisper với giọng trẻ em/vùng miền hay nghe nhầm động từ "chụp" thành "chục"/"chộp".
# Chỉ nhận khi đi ngay với danh từ trang vở, và tránh cụm chúc tụng ("chúc vở diễn...").
_PAGE_CAPTURE_MISHEARD_PATTERNS = (
    re.compile(
        r"\b(?:chuc|chop)\s+(?:(?:anh|hinh)\s+)?(?:(?:bai|trang)\s+)?"
        r"(?:(?:tren|trong|o|vao)\s+)?(?:vo)\b"
        r"(?!\s+(?:dien|kich|mung|tet|sinh))"
    ),
)

# Từ thuộc lệnh chụp/đọc vở + từ đệm xã giao; còn token lạ nào là nội dung hỏi bài đi kèm.
_PAGE_FILLER_TOKENS = {
    "chup", "chuc", "chop", "xem", "nhin", "doc", "anh", "hinh", "bai", "trang", "vo",
    "nay", "tren", "trong", "o", "vao", "giup", "con", "co", "thay", "oi",
    "di", "nha", "na", "nhe", "nhi", "voi", "thoi", "luon", "ngay", "a", "da",
    "khong", "cho", "minh", "muon", "can", "lam", "on", "xin", "moi", "robot",
    "ban", "be", "em", "gium", "ho", "dum", "len", "xuong", "lai", "mot", "chut",
    "coi", "thu", "xiu", "duoc", "hong", "ha", "hen", "nua", "roi", "dau",
}


def _match_page_capture(folded: str, raw_text: str) -> dict | None:
    if not any(pattern.search(folded)
               for pattern in (*_PAGE_CAPTURE_PATTERNS, *_PAGE_CAPTURE_MISHEARD_PATTERNS)):
        return None
    tokens = folded.split()
    # Giữ câu gốc khi có token nội dung lạ (vd "bài 2", "câu 3", "đúng không")
    # hoặc cấu trúc hỏi rõ ràng; lệnh trần ("chụp vở đi") thì question rỗng.
    has_question_content = (
        any(token not in _PAGE_FILLER_TOKENS for token in tokens)
        or bool(_QUESTION_GUARD_RE.search(folded))
        or raw_text.rstrip().endswith("?")
    )
    return {
        "action": ACTION_PAGE_CAPTURE,
        "question": raw_text if has_question_content else "",
        "ack_hint": ACK_HINTS[ACTION_PAGE_CAPTURE],
    }


# ──────────────────────────────────────────────
# CÁC LỆNH CÒN LẠI — LÕI SO KHỚP TRỌN CÂU
# ──────────────────────────────────────────────

def _compile_cores(cores: tuple[str, ...]) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(r"^(?:" + core + r")$") for core in cores)


_CORE_PATTERNS: dict[str, tuple[re.Pattern, ...]] = {
    ACTION_READ_LETTER: _compile_cores((
        r"(?:doc|mo|nghe|xem)\s+(?:la\s+)?(?:thu|tu)"
        r"(?:\s+(?:cua\s+)?(?:ba\s+me|bo\s+me|ba|me))?",
        r"(?:thu|tu)(?:\s+(?:cua\s+)?(?:ba\s+me|bo\s+me|ba|me))?",
        r"(?:co\s+)?(?:thu|tu)(?:\s+(?:cua\s+)?(?:ba\s+me|bo\s+me|ba|me))?"
        r"\s+(?:khong|chua|moi|nao|dau)",
        r"(?:la\s+)?thu",
    )),
    ACTION_START_QUIZ: _compile_cores((
        r"(?:do\s+(?:vui|dzui|zui)|du\s+do|quiz|do\s+meo)",
        r"(?:hoi|ra|cho)\s+(?:(?:con|minh|be)\s+)?(?:mot\s+)?"
        r"(?:cau\s+)?do(?:\s+(?:vui|dzui|zui))?",
        # "đọc đố vui"/"đọc câu đố" là lệnh quiz, nhưng "đọc đó" (doc do) là nói thường.
        r"doc\s+(?:(?:con|minh|be)\s+)?(?:mot\s+)?"
        r"(?:cau\s+do(?:\s+(?:vui|dzui|zui))?|do\s+(?:vui|dzui|zui))",
        r"(?:mot\s+)?cau\s+do(?:\s+(?:vui|dzui|zui))?",
    )),
    ACTION_START_TEACH_BACK: _compile_cores((
        r"(?:doi\s+vai\s+)?(?:lam\s+thay|lam\s+co\s+giao|lam\s+gia\s+su)",
        r"doi\s+vai",
        r"bat\s+loi",
    )),
    ACTION_PRIVATE_CHAT_OFF: _compile_cores((
        r"(?:thoat|dung|ket\s+thuc|tat|bo)\s+(?:che\s+do\s+)?tam\s+(?:su|xu)",
        r"(?:thoi\s+)?khong\s+(?:muon\s+)?tam\s+(?:su|xu)",
        r"hoc\s+tiep",
        r"quay\s+lai\s+(?:hoc|bai)",
        r"thoi\s+khong\s+ke\s+chuyen",
    )),
    ACTION_PRIVATE_CHAT_ON: _compile_cores((
        r"(?:noi\s+chuyen\s+)?tam\s+(?:su|xu)",
    )),
    ACTION_CARE_BREAK: _compile_cores((
        r"nghi(?:\s+(?:mot\s+)?(?:chut|lat|ti|xiu|xi|ngoi|mat|giai\s+lao))?",
        r"nghi\s+mat",
        r"thu\s+gian\s+mat",
        r"nghi\s+giai\s+lao",
        r"uong\s+nuoc(?:\s+mat)?",
    )),
    ACTION_SNOOZE: _compile_cores((
        r"(?:tam\s+)?yen\s+(?:lang|lan)",
        r"(?:tam\s+)?im\s+(?:lang|lan)",
    )),
    ACTION_NEW_SESSION: _compile_cores((
        r"(?:sang|qua|chuyen\s+sang|mo)\s+(?:bai|trang)\s+moi",
        r"bai\s+moi",
        r"hoc\s+bai\s+khac",
        r"doi\s+(?:bai|trang)\s+moi",
        r"phien\s+moi",
    )),
    ACTION_REPEAT_LAST: _compile_cores((
        r"(?:doc|noi)\s+lai(?:\s+cham\s+hon)?",
        r"nghe\s+lai",
        r"doc\s+cham\s+(?:lai|hon)",
        r"noi\s+cham\s+(?:lai|hon)",
        r"lap\s+lai",
    )),
}

_MATCH_ORDER = (
    ACTION_READ_LETTER,
    ACTION_PRIVATE_CHAT_OFF,
    ACTION_PRIVATE_CHAT_ON,
    ACTION_START_QUIZ,
    ACTION_START_TEACH_BACK,
    ACTION_CARE_BREAK,
    ACTION_SNOOZE,
    ACTION_NEW_SESSION,
    ACTION_REPEAT_LAST,
)


# ──────────────────────────────────────────────
# API CHÍNH
# ──────────────────────────────────────────────

def parse_robot_voice_command(text: str) -> dict | None:
    """
    Nhận diện lệnh thoại điều khiển robot trong một câu nói của bé.

    Trả về dict {"action": str, "question": str, "ack_hint": str} hoặc None.
    Không lưu text, không I/O. Không bao giờ ném lỗi với input lạ.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    raw_text = " ".join(text.strip().split())
    if len(raw_text) > MAX_COMMAND_CHARS:
        return None
    folded = _fold(raw_text)
    if not folded:
        return None

    # 1) Lệnh đổi thầy/cô hoặc song ngữ → để teacher_personas xử lý.
    if _is_teacher_or_language_command(raw_text):
        return None

    # 2) Lệnh chụp/đọc trang vở (được phép mang theo câu hỏi đi kèm).
    page_capture = _match_page_capture(folded, raw_text)
    if page_capture is not None:
        return page_capture

    # 3) Câu hỏi giải thích/định nghĩa/so sánh → câu hỏi học bình thường, không phải lệnh.
    if _QUESTION_GUARD_RE.search(folded):
        return None

    # 4) Cắt từ đệm hai đầu rồi so khớp trọn câu với lõi lệnh.
    core = " ".join(_strip_polite_tokens(folded.split()))
    if not core:
        return None
    for action in _MATCH_ORDER:
        for pattern in _CORE_PATTERNS[action]:
            if pattern.match(core):
                return {
                    "action": action,
                    "question": "",
                    "ack_hint": ACK_HINTS[action],
                }
    return None


__all__ = [
    "parse_robot_voice_command",
    "ACTION_PAGE_CAPTURE",
    "ACTION_READ_LETTER",
    "ACTION_START_QUIZ",
    "ACTION_START_TEACH_BACK",
    "ACTION_PRIVATE_CHAT_ON",
    "ACTION_PRIVATE_CHAT_OFF",
    "ACTION_CARE_BREAK",
    "ACTION_SNOOZE",
    "ACTION_NEW_SESSION",
    "ACTION_REPEAT_LAST",
    "ACTION_ORDER",
    "ACK_HINTS",
    "MAX_COMMAND_CHARS",
]
