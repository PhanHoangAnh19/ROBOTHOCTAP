"""
brain_break.py — Đố vui 3 phút giải lao kiểu "cô kể con nghe" (Voice-First, màn 10cm).

Cô đọc câu đố bằng giọng nói (HUD chỉ cần Mặt Robot mood "break" — lá xanh
giải lao), bé trả lời bằng lời/miệng qua terminal. Không cần đọc chữ trên màn
hình nhỏ, không dùng ảnh, không gọi mạng.

Nguyên tắc:
    - Ngân hàng câu đố tiểu học cố định (>= 15 câu), xoay vòng lần lượt.
    - Trả lời đúng → khen + giải thích ngắn, kết thúc lượt giải lao.
    - Sai lượt 1 → gợi ý (KHÔNG lộ đáp án); sai lượt 2 → bật mí đáp án +
      giải thích ngắn (done=True) để không kéo dài làm bé chán.
    - KHÔNG lưu, KHÔNG log, KHÔNG echo lời bé dưới bất kỳ dạng nào (G5):
      module chỉ giữ bộ đếm số và câu đố hiện tại.

API cho nơi nối (main_monitor):
    game = BrainBreakGame()
    info = game.start_round()          # {"index","label","question","text","mood":"break"}
    res = game.handle_reply(text)      # {"correct","mood","reply","done","reason"}
    res = game.give_up()               # bí quá → bật mí
    game.stats                         # chỉ số đếm, không chứa lời bé
"""

import re
import unicodedata
from dataclasses import dataclass

BRAIN_BREAK_LABEL = "[GIAI LAO 3 PHUT]"
BRAIN_BREAK_SECONDS = 180
MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class Riddle:
    subject: str
    question: str        # câu đố cô đọc lên
    answer: str          # đáp án hiển thị (chỉ lộ khi đúng / hết lượt / give_up)
    accept: tuple        # từ khoá chấp nhận (đã/không dấu đều được)
    hint: str            # gợi ý lượt 1 (không lộ đáp án)
    explain: str         # giải thích vui sau khi lộ đáp án


DEFAULT_RIDDLES = (
    Riddle(
        subject="con_vat",
        question="Con gì có mào đỏ, sáng sớm gáy ò ó o gọi bé dậy học?",
        answer="con gà trống",
        accept=("ga trong", "con ga trong", "ga", "con ga"),
        hint="Nó có bộ lông sặc sỡ và hay đứng trên đống rơm gáy thật to đó!",
        explain="Chú gà trống gáy sáng như chiếc đồng hồ báo thức của làng quê.",
    ),
    Riddle(
        subject="con_vat",
        question="Con gì kêu meo meo, thích bắt chuột và hay nằm sưởi nắng?",
        answer="con mèo",
        accept=("meo", "con meo", "meo meo"),
        hint="Nó có bộ ria dài, leo trèo giỏi và thích ăn cá đó!",
        explain="Mèo bắt chuột giúp nhà mình sạch sẽ, nhưng nhớ rửa tay sau khi vuốt ve mèo nha.",
    ),
    Riddle(
        subject="con_vat",
        question="Con gì kêu gâu gâu và trông nhà giỏi lắm?",
        answer="con chó",
        accept=("cho", "con cho", "cun", "con cun"),
        hint="Nó là người bạn trung thành, thích chạy theo chủ và vẫy đuôi đó!",
        explain="Chó là bạn trông nhà trung thành; gặp chó lạ mình không lại gần một mình nha.",
    ),
    Riddle(
        subject="con_vat",
        question="Con gì to nhất rừng, có vòi dài và hai tai to như chiếc quạt?",
        answer="con voi",
        accept=("voi", "con voi"),
        hint="Nó dùng chiếc vòi dài để uống nước và tắm mát đó!",
        explain="Voi dùng vòi như chiếc tay dài để uống nước, nhổ cỏ và tắm mát.",
    ),
    Riddle(
        subject="con_vat",
        question="Con gì bò chậm ơi là chậm, cõng ngôi nhà trên lưng?",
        answer="con rùa",
        accept=("rua", "con rua"),
        hint="Nó có mai cứng và sống rất lâu đó!",
        explain="Rùa đi chậm nhưng rất kiên trì — chậm mà chắc con nhỉ!",
    ),
    Riddle(
        subject="con_vat",
        question="Con gì sống dưới ao, kêu ếch ộp và nhảy rất xa?",
        answer="con ếch",
        accept=("ech", "con ech", "ech op"),
        hint="Nó có đôi chân sau dài để bật nhảy và thích ngồi trên lá sen!",
        explain="Ếch bắt sâu bọ giúp cánh đồng, nên cô giáo bảo chúng mình bảo vệ ếch nha.",
    ),
    Riddle(
        subject="con_vat",
        question="Con gì có cánh, bay lượn trên trời và hót líu lo?",
        answer="con chim",
        accept=("chim", "con chim"),
        hint="Nó làm tổ trên cành cây, sáng sớm hay hót líu lo đó!",
        explain="Chim làm tổ trên cây, mình quan sát bằng mắt chứ đừng phá tổ chim nha.",
    ),
    Riddle(
        subject="con_vat",
        question="Con gì đi ngang, có hai càng to và sống dưới biển?",
        answer="con cua",
        accept=("cua", "con cua"),
        hint="Nó có mai, có càng và bò ngang trên cát đó!",
        explain="Cua bò ngang bằng hai bên chân, còn hai càng to để tự vệ.",
    ),
    Riddle(
        subject="thien_nhien",
        question="Cái gì chiếu sáng ban ngày, mọc ở đằng đông và lặn ở đằng tây?",
        answer="ông mặt trời",
        accept=("mat troi", "ong mat troi"),
        hint="Buổi trưa nó chiếu nắng xuống sân trường đó!",
        explain="Mặt trời là nguồn ánh sáng ban ngày, giúp cây xanh quang hợp.",
    ),
    Riddle(
        subject="thien_nhien",
        question="Đêm đến, cái gì lấp lánh nhỏ xíu trên bầu trời?",
        answer="ngôi sao",
        accept=("sao", "ngoi sao", "ong sao"),
        hint="Mặt trăng sáng to, còn chúng mình lấp lánh từng chấm nhỏ bên cạnh đó!",
        explain="Ngôi sao là những quả cầu lửa ở rất xa, đêm quê nhìn đẹp lắm.",
    ),
    Riddle(
        subject="thien_nhien",
        question="Mùa gì hoa phượng đỏ rực, ve kêu râm ran, bé được nghỉ học vui chơi?",
        answer="mùa hè",
        accept=("mua he", "he"),
        hint="Mùa này nóng nực, hay có kem và hoa phượng nở đỏ sân trường đó!",
        explain="Mùa hè đến thì hoa phượng nở đỏ và ve kêu râm ran; nhớ uống nước mát nha.",
    ),
    Riddle(
        subject="thien_nhien",
        question="Mùa gì trời lạnh, bé phải mặc áo ấm và quàng khăn?",
        answer="mùa đông",
        accept=("mua dong", "dong"),
        hint="Mùa này gió heo may lạnh, có Tết ông Công ông Táo đó!",
        explain="Mùa đông lạnh nên mặc đủ ấm, ăn cơm nóng và uống nước ấm cho khỏe nha.",
    ),
    Riddle(
        subject="thien_nhien",
        question="Cái gì rơi từng giọt từ trời xuống, tưới mát cây cối?",
        answer="hạt mưa",
        accept=("mua", "hat mua", "mua roi", "nuoc mua"),
        hint="Sau đó đường phố có nước đọng, cây cối được tắm mát đó!",
        explain="Mưa tưới mát cây cối và làm đầy ao hồ; gặp mưa to con nhớ mang áo mưa.",
    ),
    Riddle(
        subject="do_dung",
        question="Cái gì che nắng che mưa cho bé mỗi khi đi học?",
        answer="cái ô (hoặc cái dù)",
        accept=("cai o", "chiec o", "cai du", "chiec du", "du che", "o che"),
        hint="Bé cầm cán, xoè ra thành hình tròn trên đầu đó!",
        explain="Cái ô (còn gọi là cái dù) che nắng che mưa cho bé đi học.",
    ),
    Riddle(
        subject="do_dung",
        question="Cái gì có kim, có số, treo trên tường nhắc bé giờ đi học?",
        answer="cái đồng hồ",
        accept=("dong ho", "cai dong ho", "chiec dong ho"),
        hint="Mỗi sáng nó kêu tích tắc và có hai chiếc kim quay đều đó!",
        explain="Đồng hồ giúp mình biết giờ học, giờ nghỉ và giờ đi ngủ đúng giờ.",
    ),
    Riddle(
        subject="do_dung",
        question="Cái gì đựng sách vở, bé đeo sau lưng mỗi khi đến trường?",
        answer="cái cặp",
        accept=("cap", "cai cap", "cap sach", "ba lo", "balo"),
        hint="Nó có hai quai đeo và nhiều ngăn nhỏ xinh đó!",
        explain="Cái cặp giữ sách vở gọn gàng; nhớ soạn sách trước khi đi ngủ nha.",
    ),
    Riddle(
        subject="do_dung",
        question="Cái gì bé dùng để viết, viết càng nhiều càng ngắn dần?",
        answer="bút chì",
        accept=("but chi", "cay but chi", "cai but chi"),
        hint="Nó có thân gỗ, ruột chì đen và đầu vẽ ra nét xám đó!",
        explain="Bút chì viết được rồi tẩy đi được, vẽ sai mình tẩy sạch làm lại nha.",
    ),
    Riddle(
        subject="do_dung",
        question="Cái gì nhỏ xinh, giúp xoá sạch nét bút chì khi bé viết sai?",
        answer="cục tẩy",
        accept=("cuc tay", "gom tay", "cai tay", "vien tay"),
        hint="Nó mềm mềm, màu trắng hoặc hồng, cọ vào giấy là nét chì biến mất đó!",
        explain="Cục tẩy xoá nét bút chì, còn viết bút mực thì không tẩy được đâu nha.",
    ),
)

# Cụm cho biết bé chịu/không đoán (không được coi là trúng từ khoá nào).
_GIVE_UP_MARKERS = (
    "khong biet", "hong biet", "chiu", "thua roi", "bo tay",
    "khong phai", "khong la", "dau phai", "chua phai", "khong dung",
)
_VOWEL_MARKS = ("\u0300", "\u0301", "\u0303", "\u0309", "\u0323")


def _strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt để so khớp không phụ thuộc bé gõ có dấu hay không."""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if ch not in _VOWEL_MARKS and unicodedata.category(ch) != "Mn")


def _normalize(text) -> str:
    if not isinstance(text, str):
        return ""
    text = _strip_accents(text).lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


class BrainBreakGame:
    """Đố vui giải lao 3 phút. Mỗi lần chỉ mở 1 câu, tối đa 2 lượt đoán."""

    def __init__(self, riddles=None):
        self._riddles = list(riddles) if riddles is not None else list(DEFAULT_RIDDLES)
        if not self._riddles:
            raise ValueError("Cần ít nhất 1 câu đố")
        self._next_index = 0
        self._active = None       # Riddle đang mở
        self._attempts = 0
        self._rounds_started = 0
        self._correct = 0
        self._revealed = 0

    # ---------- Mở câu đố ----------

    def start_round(self, index: int = None) -> dict:
        """
        Mở câu đố mới. index=None → xoay vòng lần lượt qua ngân hàng câu đố.
        Trả về câu hỏi cho TTS/HUD; KHÔNG chứa đáp án/gợi ý/giải thích.
        """
        if index is None:
            index = self._next_index
        elif not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(self._riddles):
            raise IndexError(f"index câu đố ngoài phạm vi 0..{len(self._riddles) - 1}")

        riddle = self._riddles[index]
        self._next_index = (index + 1) % len(self._riddles)
        self._active = riddle
        self._attempts = 0
        self._rounds_started += 1
        return {
            "index": index,
            "label": BRAIN_BREAK_LABEL,
            "subject": riddle.subject,
            "question": riddle.question,
            "text": f"{BRAIN_BREAK_LABEL} Giải lao chút nào con ơi! Cô đố con nè: {riddle.question}",
            "mood": "break",
        }

    # ---------- Bé trả lời / bỏ cuộc ----------

    def handle_reply(self, child_text) -> dict:
        """
        Chấm câu trả lời của bé. KHÔNG lưu/echo child_text dưới bất kỳ dạng nào.
        - Đúng: correct=True, done=True, khen + giải thích ngắn.
        - Sai lượt 1: done=False, gợi ý (không lộ đáp án).
        - Sai lượt 2: done=True, bật mí đáp án + giải thích.
        """
        if self._active is None:
            return {
                "correct": False,
                "mood": "break",
                "reply": "Mình chưa mở câu đố nào hết nè, con bấm mở câu mới trước rồi cô đố con nha! Con sẵn sàng chưa nè?",
                "done": True,
                "reason": "no_round",
            }

        riddle = self._active
        matched = self._matches(child_text, riddle)
        if matched:
            self._active = None
            self._correct += 1
            reply = (
                f"Ôi con đoán trúng rồi, giỏi quá trời luôn! Đáp án là {riddle.answer} đó con. "
                f"{riddle.explain} Giờ mình quay lại học tiếp thật vui nha! Con nghe rõ cô hong?"
            )
            return {"correct": True, "mood": "praise", "reply": reply, "done": True, "reason": "correct"}

        self._attempts += 1
        if self._attempts < MAX_ATTEMPTS:
            reply = ("Chưa trúng rồi con, nghĩ thêm chút nữa nha, cô tin con làm được! "
                     "Gợi ý cho con nè: " + riddle.hint + " Con nghe rõ cô hong?")
            return {"correct": False, "mood": "thinking", "reply": reply, "done": False, "reason": "hint"}

        return self._reveal("reveal")

    def give_up(self) -> dict:
        """Bé bí quá → bật mí đáp án (done=True). Không lưu gì của bé."""
        if self._active is None:
            return {
                "correct": False,
                "mood": "break",
                "reply": "Không có câu đố nào đang mở hết á, con bấm mở câu mới rồi cô đố con nha!",
                "done": True,
                "reason": "no_round",
            }
        return self._reveal("give_up")

    def _reveal(self, reason: str) -> dict:
        riddle = self._active
        self._active = None
        self._revealed += 1
        reply = (
            f"Để cô bật mí nha con: đáp án là {riddle.answer} đó! {riddle.explain} "
            "Không sao đâu con, lần sau mình đoán trúng liền à! Giờ mình quay lại học tiếp nha!"
        )
        return {
            "correct": False,
            "mood": "break",
            "reply": reply,
            "done": True,
            "reason": reason,
            "revealed": True,
        }

    # ---------- Trạng thái & thống kê (chỉ số đếm, không có lời bé) ----------

    @property
    def stats(self) -> dict:
        return {
            "rounds_started": self._rounds_started,
            "correct": self._correct,
            "revealed": self._revealed,
        }

    @property
    def round_open(self) -> bool:
        return self._active is not None

    def end_round(self) -> None:
        """Đóng câu đố đang mở (vd bé muốn học tiếp ngay)."""
        self._active = None
        self._attempts = 0

    # ---------- So khớp ----------

    @staticmethod
    def _matches(child_text, riddle: Riddle) -> bool:
        normalized = _normalize(child_text)
        if not normalized:
            return False
        for marker in _GIVE_UP_MARKERS:
            if marker in normalized:
                return False
        tokens = normalized.split()
        for kw in riddle.accept:
            kw_tokens = _normalize(kw).split()
            if not kw_tokens or len(kw_tokens) > len(tokens):
                continue
            for start in range(len(tokens) - len(kw_tokens) + 1):
                if tokens[start:start + len(kw_tokens)] == kw_tokens:
                    return True
        return False


__all__ = [
    "BrainBreakGame", "Riddle", "DEFAULT_RIDDLES",
    "BRAIN_BREAK_LABEL", "BRAIN_BREAK_SECONDS", "MAX_ATTEMPTS",
]
