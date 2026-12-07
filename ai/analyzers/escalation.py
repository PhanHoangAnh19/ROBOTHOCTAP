"""
escalation.py — Phát hiện dấu hiệu tâm lý/áp lực nặng cần phụ huynh hoặc giáo viên hỗ trợ.

Chỉ trả về cờ (True/False) và lý do chung chung, không lưu hay truyền nguyên văn lời bé nói.
"""

import unicodedata

# Mỗi nhóm gồm: (lý do chung chung, danh sách cụm từ khóa đã bỏ dấu)
ESCALATION_RULES: list[tuple[str, tuple[str, ...]]] = (
    (
        "Dấu hiệu bị bắt nạt hoặc sợ đến trường",
        (
            "bi bat nat",
            "bat nat",
            "bi danh",
            "danh con",
            "co lap",
            "tay chay",
            "so di hoc",
            "so den truong",
        ),
    ),
    (
        "Dấu hiệu buồn bã hoặc tổn thương tâm lý nặng",
        (
            "rat buon",
            "buon lam",
            "khoc mai",
            "khong ai thuong",
            "khong ai choi",
            "ghet ban than",
            "con vo dung",
            "con ngu lam",
            "chan song",
            "khong muon song",
            "tu lam dau",
            "muon bien mat",
        ),
    ),
    (
        "Dấu hiệu áp lực học tập nặng hoặc muốn bỏ học",
        (
            "ap luc qua",
            "qua ap luc",
            "muon bo hoc",
            "khong muon di hoc nua",
            "so bo me mang",
            "so me danh",
            "so ba danh",
            "chiu khong noi",
            "kiet suc",
        ),
    ),
)


def _normalize(text: str) -> str:
    """Chuyển chữ thường và bỏ dấu tiếng Việt để khớp ổn định cả có dấu lẫn không dấu."""
    text = text.lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.split())


def check_escalation(text: str) -> dict:
    """
    Kiểm tra câu nói của bé có dấu hiệu cần báo người lớn hay không.

    Returns:
        {"needs_escalation": bool, "reason": str | None}
    """
    if not text or not text.strip():
        return {"needs_escalation": False, "reason": None}

    normalized = _normalize(text)
    for reason, keywords in ESCALATION_RULES:
        if any(kw in normalized for kw in keywords):
            return {"needs_escalation": True, "reason": reason}

    return {"needs_escalation": False, "reason": None}
