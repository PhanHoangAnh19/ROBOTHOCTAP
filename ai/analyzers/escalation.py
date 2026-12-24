"""
escalation.py — Phát hiện dấu hiệu tâm lý/áp lực nặng cần phụ huynh hoặc giáo viên hỗ trợ.

Chỉ trả về cờ (True/False) và lý do chung chung, không lưu hay truyền nguyên văn lời bé nói.

Nguyên tắc khớp:
    - Chuẩn hoá chữ thường, bỏ dấu tiếng Việt để bắt được cả câu có dấu lẫn không dấu.
    - Khớp theo CỤM TỪ có ranh giới từ (word boundary), không khớp chuỗi con, tránh
      các báo nhầm kiểu "có lắp" -> "cô lập", "chặn sông" -> "chán sống".
    - Ưu tiên bắt đủ ca nguy hiểm (tự làm đau, bị đánh, bỏ học) hơn là bỏ sót.
"""

import re
import unicodedata

# Mỗi nhóm gồm: (lý do chung chung, danh sách cụm từ khóa đã bỏ dấu)
ESCALATION_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Dấu hiệu bị bắt nạt hoặc sợ đến trường",
        (
            "bi bat nat",
            "bi ban bat nat",
            "bat nat con",
            "bat nat ban",
            "bi ban danh",
            "ban danh con",
            "bi danh",
            "danh con",
            "bi bo danh",
            "bi me danh",
            "bo danh con",
            "me danh con",
            "ba danh con",
            "co giao danh",
            "thay giao danh",
            "bi chui",
            "bi ban chui",
            "ban chui con",
            "cac ban chui",
            "bi mia mai",
            "bi co lap",
            "co lap con",
            "tay chay",
            "bi xe vo",
            "xe vo con",
            "con so di hoc",
            "so di hoc lam",
            "so den truong",
            "so phai den truong",
            "so me danh",
            "so ba danh",
            "so bo me mang",
        ),
    ),
    (
        "Dấu hiệu buồn bã, tổn thương tâm lý hoặc tự làm đau bản thân",
        (
            "rat buon",
            "buon lam",
            "buon qua",
            "khoc mai",
            "khong ai thuong",
            "khong ai choi",
            "ghet ban than",
            "con vo dung",
            "con ngu lam",
            "con chan song",
            "chan song qua",
            "chan song lam",
            "khong muon song",
            "khong thiet song",
            "muon chet",
            "con tu tu",
            "muon tu tu",
            "dinh tu tu",
            "se tu tu",
            "da tu tu",
            "tu tu mat",
            "tu tu chet",
            "tu sat",
            "tu hai ban than",
            "tu lam dau",
            "muon cat tay",
            "cat tay",
            "nhay lau",
            "muon bien mat",
        ),
    ),
    (
        "Dấu hiệu áp lực học tập nặng hoặc muốn bỏ học",
        (
            "ap luc qua",
            "qua ap luc",
            "muon bo hoc",
            "khong muon di hoc",
            "khong thich di hoc",
            "khong muon den truong",
            "chiu khong noi",
            "kiet suc",
        ),
    ),
)

# Các cụm nói quá/thành ngữ vô hại chứa từ khoá nhạy cảm.
# Nếu câu chỉ rơi vào các cụm này thì bỏ qua cụm từ khoá tương ứng.
HYPERBOLE_GUARDS: dict[str, tuple[str, ...]] = {
    "rat buon": ("rat buon ngu",),
    "buon qua": ("buon ngu qua",),
    "bi danh": ("bi danh dau", "bi danh gia"),
    "muon chet": (
        "cuoi muon chet",
        "muon chet cuoi",
        "vui muon chet",
        "do muon chet",
        "nong muon chet",
        "met muon chet",
        "buon ngu muon chet",
        "ghet muon chet",
    ),
    "con tu tu": (
        "con tu tu lam",
        "con tu tu thoi",
        "con tu tu di",
        "con tu tu roi",
        "con tu tu chut",
        "con tu tu nao",
        "con tu tu nhe",
    ),
    "cat tay": ("cat tay ao",),
}


# Một số cụm bỏ dấu bị trùng nghĩa với từ vô hại. Khi câu gốc có dấu, phân biệt lại
# bằng chính dấu tiếng Việt để không báo nhầm (bí danh ≠ bị đánh, chặn sông ≠ chán sống...).
ACCENTED_DISAMBIGUATION: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # khoá -> (các dạng vô hại, các dạng nguy hiểm)
    "bi danh": (("bí danh",), ("bị đánh",)),
    "con chan song": (("chặn sông",), ("chán sống",)),
    "con tu tu": (("từ từ",), ("tự tử",)),
}


def _normalize(text: str) -> str:
    """Chuyển chữ thường và bỏ dấu tiếng Việt để khớp ổn định cả có dấu lẫn không dấu."""
    text = text.lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.split())


def _phrase_pattern(phrase: str) -> re.Pattern:
    """Khớp nguyên cụm từ, không dính vào từ khác (tránh 'co lap' khớp trong 'co lap' cua 'có lắp')."""
    return re.compile(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])")


_PATTERN_CACHE: dict[str, re.Pattern] = {}


def _contains_phrase(normalized: str, phrase: str) -> bool:
    pattern = _PATTERN_CACHE.get(phrase)
    if pattern is None:
        pattern = _PATTERN_CACHE[phrase] = _phrase_pattern(phrase)
    return pattern.search(normalized) is not None


def check_escalation(text: str) -> dict:
    """
    Kiểm tra câu nói của bé có dấu hiệu cần báo người lớn hay không.

    Returns:
        {"needs_escalation": bool, "reason": str | None}
    """
    if not text or not text.strip():
        return {"needs_escalation": False, "reason": None}

    normalized = _normalize(text)
    original_lower = text.lower()
    for reason, keywords in ESCALATION_RULES:
        for keyword in keywords:
            if not _contains_phrase(normalized, keyword):
                continue
            disambiguation = ACCENTED_DISAMBIGUATION.get(keyword)
            if disambiguation:
                harmless_forms, dangerous_forms = disambiguation
                if (any(form in original_lower for form in harmless_forms)
                        and not any(form in original_lower for form in dangerous_forms)):
                    continue
            guards = HYPERBOLE_GUARDS.get(keyword, ())
            if guards:
                remaining = normalized
                for guard in guards:
                    remaining = _phrase_pattern(guard).sub(" | ", remaining)
                if not _contains_phrase(remaining, keyword):
                    continue
            return {"needs_escalation": True, "reason": reason}

    return {"needs_escalation": False, "reason": None}
