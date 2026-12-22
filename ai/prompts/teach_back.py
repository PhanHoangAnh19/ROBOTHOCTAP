"""
teach_back.py — Chế độ "Đổi vai: Bé làm thầy — Bắt lỗi Cô" (Protégé Effect).

Cô cố tình giải sai theo MỘT LỖI KINH ĐIỂN cố định (template, không phụ
mặc LLM), để bé phát hiện và "dạy lại" cô. Vì sao cố định:
  - Demo trước hội đồng không phụ thuộc may rủi của LLM;
  - Lỗi luôn là lỗi sư phạm thật (quên nhớ, quên bớt khi mượn, quên cộng
    phần nhớ, lẫn l/n) và LUÔN được chốt lại quy tắc đúng.

Nguyên tắc an toàn:
  - Kết thúc mỗi ván (dù bé bắt được lỗi hay hết 2 lượt gợi ý) đều chốt quy
    tắc đúng — không bao giờ để lời giải sai lơ lửng.
  - KHÔNG lưu, KHÔNG log, KHÔNG ghi đệm câu trả lời của bé (G5). Module chỉ
    giữ bộ đếm số.

API:
    game = TeachBackGame()
    round_info = game.start_round()          # dict có nhãn "[CHE DO BE LAM THAY]"
    result = game.handle_reply(cau_cua_be)   # {"caught","mood","reply","done",...}
    game.stats                              # {"rounds_started","caught","revealed"}
"""

import re
import unicodedata
from dataclasses import dataclass

TEACH_BACK_LABEL = "[CHE DO BE LAM THAY]"


@dataclass(frozen=True)
class Exercise:
    subject: str
    prompt: str          # đề bài
    robot_attempt: str   # lời giải (cố tình sai) của cô
    wrong_answer: str
    correct_answer: str
    rule: str            # quy tắc đúng — chốt cuối mỗi ván
    hint: str            # gợi ý khi bé chưa phát hiện ở lượt 1
    reveal: str          # lời giải thích khi bé bí hết lượt
    keywords: tuple      # từ khóa (đã bỏ dấu) cho thấy bé đã bắt được lỗi


DEFAULT_EXERCISES = (
    Exercise(
        subject="toan_cong_co_nho",
        prompt="Bài toán: 35 + 19 bằng bao nhiêu ạ?",
        robot_attempt=(
            "Cô tính thế này nè con: 5 cộng 9 bằng 14, viết 4 nhớ 1. "
            "3 cộng 1 bằng 4. Vậy 35 + 19 bằng 44! Cô làm đúng rồi phải không con?"
        ),
        wrong_answer="44",
        correct_answer="54",
        rule="Khi cộng có nhớ thì mình phải nhớ 1 sang hàng chục: 3 + 1 + 1 bằng 5, nên 35 + 19 bằng 54.",
        hint="Cô thấy hơi nghi nghi ở chỗ 'nhớ 1' đó... con kiểm tra lại giúp cô nha! Con nghe rõ cô hong?",
        reveal="Để cô nói thật nha: cô quên nhớ 1 rồi! ",
        keywords=("quen nho", "nho 1", "nho mot", "chua nho", "54"),
    ),
    Exercise(
        subject="toan_tru_co_nho",
        prompt="Bài toán: 52 - 27 bằng bao nhiêu ạ?",
        robot_attempt=(
            "Cô tính thế này nè con: 2 không trừ được 7, mượn 1 chục ở hàng chục: "
            "12 trừ 7 bằng 5. 5 trừ 2 bằng 3. Vậy 52 - 27 bằng 35! Đúng không con?"
        ),
        wrong_answer="35",
        correct_answer="25",
        rule="Khi mượn 1 chục thì hàng chục phải bớt đi 1: 5 bớt 1 còn 4, 4 trừ 2 bằng 2, nên 52 - 27 bằng 25.",
        hint="Cô mượn 1 chục của hàng chục rồi... mà có bớt lại chưa nhỉ? Con xem giúp cô nha! Con nghe rõ cô hong?",
        reveal="Để cô nói thật nha: cô quên bớt 1 chục đã mượn rồi! ",
        keywords=("quen bot", "chua bot", "bot 1", "muon", "25"),
    ),
    Exercise(
        subject="toan_nhan_co_nho",
        prompt="Bài toán: 24 x 3 bằng bao nhiêu ạ?",
        robot_attempt=(
            "Cô tính thế này nè con: 4 nhân 3 bằng 12, viết 2 nhớ 1. "
            "2 nhân 3 bằng 6. Vậy 24 x 3 bằng 62! Cô giỏi chưa con?"
        ),
        wrong_answer="62",
        correct_answer="72",
        rule="Khi nhân có nhớ, mình phải cộng phần nhớ vào hàng chục: 2 nhân 3 bằng 6, cộng 1 nhớ nữa là 7, nên 24 x 3 bằng 72.",
        hint="Cô thấy chữ 'nhớ 1' đứng một mình kìa... con xem cô có quên cộng nó vào không nha! Con nghe kịp hong?",
        reveal="Để cô nói thật nha: cô quên cộng 1 phần nhớ vào hàng chục rồi! ",
        keywords=("quen cong", "quen nho", "chua cong", "nho 1", "72"),
    ),
    Exercise(
        subject="tieng_viet_chinh_ta_l_n",
        prompt="Câu chính tả: 'Mẹ mua cho em một quả na chín mọng.'",
        robot_attempt="Cô viết thế này nè con: 'Mẹ mua cho em một quả la chín mọng.' Có đúng chính tả không con?",
        wrong_answer="qua la",
        correct_answer="qua na",
        rule="Quả na viết bằng chữ n: 'quả na'. Còn 'la' là tiếng la hét, không phải tên quả nha.",
        hint="Cô nghe hơi lấn cấn ở chữ đầu của tên quả đó... l hay n ta? Con nghe lại giúp cô nha!",
        reveal="Để cô nói thật nha: cô viết lẫn l và n rồi! ",
        keywords=("qua na", "chu n", "l voi n", "lan l", "nham l", "sai l"),
    ),
)

# Cụm phủ định "sai" (bé bảo cô KHÔNG sai) — phải loại trước khi so từ khóa.
_NEGATED_SAI = re.compile(r"\b(?:khong|chua|dau co|co dau)\s+sai\b")
_GENERIC_KEYWORDS = ("sai", "nham", "chua dung", "khong dung", "thieu", "quen", "sot", "loi")
_VOWEL_MARKS = ("\u0300", "\u0301", "\u0303", "\u0309", "\u0323")


def _strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt để so từ khóa không phụ thuộc bé gõ có dấu hay không."""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if ch not in _VOWEL_MARKS and unicodedata.category(ch) != "Mn")


def _normalize(text: str) -> str:
    text = _strip_accents(str(text)).lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


class TeachBackGame:
    """Trò chơi đổi vai: bé làm thầy bắt lỗi cô. Mỗi lần chỉ 1 ván mở."""

    def __init__(self, exercises=None):
        self._exercises = list(exercises) if exercises is not None else list(DEFAULT_EXERCISES)
        if not self._exercises:
            raise ValueError("Cần ít nhất 1 bài mẫu")
        self._next_index = 0
        self._active = None       # Exercise đang mở
        self._attempts = 0
        self._rounds_started = 0
        self._caught = 0
        self._revealed = 0

    # ---------- Bắt đầu ván ----------

    def start_round(self, index: int = None) -> dict:
        """
        Mở ván mới. index=None → xoay vòng lần lượt qua 4 bài mẫu.
        Trả về đề cho HUD/TTS; KHÔNG chứa đáp án đúng hay quy tắc (tránh lộ).
        """
        if index is None:
            index = self._next_index
        elif not isinstance(index, int) or not 0 <= index < len(self._exercises):
            raise IndexError(f"index bài mẫu ngoài phạm vi 0..{len(self._exercises) - 1}")

        ex = self._exercises[index]
        self._next_index = (index + 1) % len(self._exercises)
        self._active = ex
        self._attempts = 0
        self._rounds_started += 1
        return {
            "index": index,
            "label": TEACH_BACK_LABEL,
            "subject": ex.subject,
            "prompt": ex.prompt,
            "robot_attempt": ex.robot_attempt,
            "wrong_answer": ex.wrong_answer,
            "text": f"{TEACH_BACK_LABEL} {ex.prompt} {ex.robot_attempt}",
        }

    # ---------- Bé trả lời ----------

    def handle_reply(self, child_text) -> dict:
        """
        Chấm câu trả lời của bé. KHÔNG lưu child_text dưới bất kỳ dạng nào.
        - Bé bắt được lỗi: caught=True, mood="blush", done=True, chốt quy tắc đúng.
        - Lượt 1 chưa thấy: mood="thinking", done=False, đưa gợi ý (chưa lộ đáp án).
        - Lượt 2 vẫn chưa thấy: done=True, mood="thinking", công khai lỗi + quy tắc đúng.
        """
        if self._active is None:
            return {
                "caught": False,
                "mood": "thinking",
                "reply": "Mình chưa mở ván mới nè, con nói \"con làm thầy\" là cô làm bài cho con bắt lỗi nha! Con sẵn sàng chưa nè?",
                "done": True,
                "reason": "no_round",
            }

        ex = self._active
        normalized = _normalize(child_text) if isinstance(child_text, str) else ""
        caught = bool(normalized) and self._is_caught(normalized, ex)

        if caught:
            self._active = None
            self._caught += 1
            reply = (
                "Ôi con giỏi quá trời, bắt lỗi đúng rồi! " + ex.rule + " "
                "Lần này con là thầy của cô đó nha! Con hiểu quy tắc này chưa nè?"
            )
            return {"caught": True, "mood": "blush", "reply": reply, "done": True, "reason": "caught"}

        self._attempts += 1
        if self._attempts == 1:
            reply = (
                "Hmm, con nhìn kỹ lại giúp cô xem có chỗ nào chưa ổn không nha. "
                + ex.hint
            )
            return {"caught": False, "mood": "thinking", "reply": reply, "done": False, "reason": "hint"}

        self._active = None
        self._revealed += 1
        reply = ex.reveal + ex.rule + " Cảm ơn con đã kiểm tra giúp cô nha! Giờ mình học tiếp nhé con!"
        return {"caught": False, "mood": "thinking", "reply": reply, "done": True, "reason": "reveal"}

    # ---------- Thống kê (chỉ số đếm — không có lời bé) ----------

    @property
    def stats(self) -> dict:
        return {
            "rounds_started": self._rounds_started,
            "caught": self._caught,
            "revealed": self._revealed,
        }

    @property
    def round_open(self) -> bool:
        return self._active is not None

    def end_round(self) -> None:
        """Đóng ván đang mở (vd khi bé chuyển sang hỏi bài khác)."""
        self._active = None
        self._attempts = 0

    @staticmethod
    def _is_caught(normalized: str, ex: Exercise) -> bool:
        cleaned = _NEGATED_SAI.sub(" ", normalized)
        keywords = _GENERIC_KEYWORDS + tuple(_normalize(k) for k in ex.keywords)
        for kw in keywords:
            if not kw:
                continue
            if kw.isdigit():
                if re.search(rf"(?<!\d){kw}(?!\d)", cleaned):
                    return True
            elif kw in cleaned:
                return True
        return False
