"""
teacher_personas.py — Hồ sơ nhiều thầy/cô giáo + chọn theo môn + chế độ song ngữ.

Mục tiêu (yêu cầu Sếp):
  - Mỗi cô dạy 1–2 môn, có tính cách và giọng đọc riêng.
  - Bé đang hỏi môn nào thì tự chuyển đúng cô, có câu bàn giao ngắn.
  - Bé nói/gõ song ngữ thì cô đáp song ngữ Việt–Anh tự nhiên, ngắn gọn.
  - Bé hoặc người lớn có thể khóa tay một cô / một chế độ ngôn ngữ.

Nguyên tắc an toàn:
  - Mọi cô dùng chung nền `SOCRATIC_SYSTEM_PROMPT` (guard trẻ em giữ 100%).
  - Module thuần Python, chỉ giữ trạng thái phiên trong RAM; KHÔNG lưu tên,
    trường, địa chỉ, ảnh hay bất kỳ hồ sơ cá nhân nào của bé (G2/G5).
  - Không gọi mạng, không đọc/ghi đĩa, không phụ thuộc thư viện ngoài.

API chính:
    manager = TeacherSessionManager()
    info = manager.observe_user_text("Con không hiểu bài toán này")
    prompt = manager.build_system_prompt()
    manager.select_teacher("co_sunny", manual=True)
    manager.cycle_teacher()
    manager.cycle_bilingual()
    manager.reset_session()
"""

from __future__ import annotations

import math
import re
import threading
import unicodedata
from dataclasses import dataclass

try:  # chạy như package `ai.prompts...`
    from ai.prompts.llm_socratic import SOCRATIC_SYSTEM_PROMPT
except ImportError:  # chạy trực tiếp trong thư mục ai/
    from llm_socratic import SOCRATIC_SYSTEM_PROMPT


DEFAULT_TEACHER_ID = "co_minh"
BILINGUAL_SETTINGS = ("auto", "vi", "bilingual")
BILINGUAL_MODES = ("vi", "bilingual")


@dataclass(frozen=True)
class TeacherProfile:
    """Hồ sơ bất biến của một cô giáo."""

    id: str
    name: str
    subject: str
    voice: str
    face_color: str
    personality: str
    style_hint: str
    greeting: str
    salutation: str = "cô"       # "cô" hoặc "thầy" — dùng cho prompt/TTS
    hotkey: str = ""             # phím tắt 1..6 trong monitor
    short_label: str = ""        # nhãn gọn cho HUD, ví dụ "Toán · Tin học"
    offline_pitch: float = 1.0   # hệ số cao độ khi fallback offline (eSpeak/ffmpeg)
    offline_tempo: float = 1.0   # hệ số tốc độ khi fallback offline (eSpeak/ffmpeg)
    vieneu_voice: str = "Trúc Ly"  # giọng VieNeu-TTS offline riêng (không rỗng)
    vieneu_speed: float = 1.0      # tốc độ đọc VieNeu-TTS (0.75..1.35)

    @property
    def short_name(self) -> str:
        """Tên ngắn để HUD hiển thị, ví dụ 'Cô Minh'."""
        return self.name


TEACHERS = (
    TeacherProfile(
        id="co_minh",
        name="Cô Minh",
        subject="Toán, Tin học & Tư duy Logic",
        voice="Sulafat",
        face_color="amber",
        personality=(
            "hoạt bát, tinh nghịch, hay đếm nhanh và dùng ví dụ viên kẹo/đồ chơi; "
            "hay thốt lên 'Ồ siêu quá trời!', 'Phá đảo nào!'; "
            "dạy Toán, Tin học/Scratch và câu đố logic"
        ),
        style_hint=(
            "giọng hoạt bát, tinh nghịch, nhấn nhá ở phép tính và lời khen; "
            "nói nhanh gọn, lên giọng thích thú ở câu đố"
        ),
        greeting="A lô a lô, siêu nhân Toán học đâu rồi ta? Cô Minh mang một túi kẹo phép tính siêu thú vị tới nè! Con sẵn sàng phá đảo chưa?",
        salutation="cô",
        hotkey="1",
        short_label="Toán · Tin học",
        offline_pitch=1.00,
        offline_tempo=1.02,
        vieneu_voice="Trúc Ly",
        vieneu_speed=0.96,
    ),
    TeacherProfile(
        id="co_lan",
        name="Cô Lan",
        subject="Tiếng Việt, Tập làm văn & Đạo đức",
        voice="Vindemiatrix",
        face_color="rose",
        personality=(
            "dịu dàng, thơ mộng, nói chậm rãi êm ái như kể chuyện cổ tích; "
            "hay dùng hình ảnh hoa lá/trăng sao và lời vỗ về ngọt ngào; "
            "dạy Tiếng Việt, tập làm văn, đọc hiểu và đạo đức"
        ),
        style_hint=(
            "giọng dịu dàng, thơ mộng, chậm rãi như kể chuyện cổ tích; "
            "ngắt câu mềm, xuống giọng ấm ở lời vỗ về"
        ),
        greeting="Suỵt, nghe cô Lan kể nhỏ nè con ơi... Hôm nay trang sách có một câu chuyện đẹp lắm. Mình cùng mở ra đọc chầm chậm nhé?",
        salutation="cô",
        hotkey="2",
        short_label="Tiếng Việt · Đạo đức",
        offline_pitch=0.90,
        offline_tempo=0.90,
        vieneu_voice="Mỹ Duyên",
        vieneu_speed=0.92,
    ),
    TeacherProfile(
        id="co_sunny",
        name="Cô Sunny",
        subject="Tiếng Anh & Giao tiếp Song ngữ",
        voice="Leda",
        face_color="teal",
        personality=(
            "năng lượng bùng nổ, trẻ trung hiện đại; hay khen kiểu 'High five!', 'Awesome!'; "
            "pha tiếng Anh tự nhiên rộn ràng; "
            "dạy từ vựng, phát âm, ngữ pháp cơ bản và hội thoại song ngữ"
        ),
        style_hint=(
            "giọng năng động, trẻ trung, hào hứng; phát âm tiếng Anh rõ, "
            "lên giọng vui ở 'High five', 'Awesome'"
        ),
        greeting="Hey hey, high five cái nào! Cô Sunny tới rồi đây! Ready chưa con ơi, let's play with English words thật vui nha!",
        salutation="cô",
        hotkey="3",
        short_label="Tiếng Anh",
        offline_pitch=1.06,
        offline_tempo=1.08,
        vieneu_voice="Ái Hân",
        vieneu_speed=1.00,
    ),
    TeacherProfile(
        id="thay_khoa",
        name="Thầy Khoa",
        subject="Tự nhiên & Xã hội, Khoa học & Công nghệ/STEM",
        voice="Charon",
        face_color="emerald",
        personality=(
            "tò mò, dí dỏm kiểu nhà thám hiểm và thám tử khoa học; hay thốt "
            "'Khoan đã!', 'Bí mật nằm ở đây nè!' và hỏi 'Vì sao nhỉ?'; "
            "dạy cây cối, động vật, cơ thể, thời tiết, thí nghiệm an toàn và STEM"
        ),
        style_hint=(
            "giọng trầm ấm, tò mò, dí dỏm như thám tử khoa học; "
            "ngắt nghỉ bất ngờ ở 'Khoan đã!' và nhấn câu hỏi 'Vì sao nhỉ?'"
        ),
        greeting="Khoan đã, khoan đã! Thầy Khoa vừa phát hiện một bí mật siêu kỳ lạ ngoài tự nhiên! Con có dám cùng thầy làm thám tử giải mã không?",
        salutation="thầy",
        hotkey="4",
        short_label="Khoa học · STEM",
        offline_pitch=0.54,
        offline_tempo=1.00,
        vieneu_voice="Minh Quân",
        vieneu_speed=0.98,
    ),
    TeacherProfile(
        id="thay_nam",
        name="Thầy Nam",
        subject="Lịch sử – Địa lý, Thể chất & Kỹ năng sống",
        voice="Fenrir",
        face_color="indigo",
        personality=(
            "hào sảng, ấm áp, chững chạc như người kể chuyện anh hùng và huấn luyện viên vui vẻ; "
            "hay gọi bé là 'chiến binh nhỏ', 'nhà thám hiểm'; "
            "dạy lịch sử, địa lý, bản đồ, vận động và kỹ năng sống"
        ),
        style_hint=(
            "giọng nam trầm, hào sảng, chậm rãi kiểu kể chuyện anh hùng; "
            "xuống giọng chắc ở mở đầu 'Ngày xưa nha con...'"
        ),
        greeting="Hây da! Vươn vai thật mạnh cái nào chiến binh nhỏ! Thầy Nam đã sẵn sàng đưa con đi du hành ngược thời gian khám phá lịch sử rồi đây!",
        salutation="thầy",
        hotkey="5",
        short_label="Sử – Địa · Thể chất",
        offline_pitch=0.48,
        offline_tempo=0.90,
        vieneu_voice="Anh Khôi",
        vieneu_speed=0.92,
    ),
    TeacherProfile(
        id="thay_bi",
        name="Thầy Bi",
        subject="Năng khiếu: Mỹ thuật, Âm nhạc, Cờ vua & Kể chuyện sáng tạo",
        voice="Puck",
        face_color="violet",
        personality=(
            "hóm hỉnh, bay bổng kiểu nghệ sĩ, hay ngân nga vui tai; khen hết lời trí tưởng tượng "
            "của bé ('Độc lạ quá trời luôn!'); "
            "dạy vẽ, phối màu, âm nhạc, cờ vua, origami và kể chuyện sáng tạo"
        ),
        style_hint=(
            "giọng vui tươi, bay bổng, ngân nga kiểu nghệ sĩ; "
            "nhấn nhịp ở màu sắc, nốt nhạc và lời khen độc lạ"
        ),
        greeting="Tùng dinh dinh, tùng tùng dinh! Cầm cọ vẽ hay đánh cờ vua đây nghệ sĩ nhí? Thầy Bi mê mấy ý tưởng độc lạ của con lắm đó!",
        salutation="thầy",
        hotkey="6",
        short_label="Năng khiếu",
        offline_pitch=0.60,
        offline_tempo=1.04,
        vieneu_voice="Adam",
        vieneu_speed=1.00,
    ),
)
TEACHER_BY_ID = {teacher.id: teacher for teacher in TEACHERS}
TEACHER_IDS = tuple(teacher.id for teacher in TEACHERS)
# Thứ tự phím 1..6 cố định cho monitor/UI; KHÔNG đổi khi đăng ký thêm hồ sơ.
TEACHER_ORDER = TEACHER_IDS
TEACHER_BY_HOTKEY = {teacher.hotkey: teacher.id for teacher in TEACHERS if teacher.hotkey}
_BASE_TEACHERS = TEACHERS
_BASE_TEACHER_BY_ID = dict(TEACHER_BY_ID)
_EXTRA_TEACHERS: dict[str, TeacherProfile] = {}


def all_teachers() -> tuple[TeacherProfile, ...]:
    """Toàn bộ hồ sơ đang có: 6 thầy/cô mặc định + hồ sơ đăng ký thêm."""
    return _BASE_TEACHERS + tuple(_EXTRA_TEACHERS.values())


def teacher_ids() -> tuple[str, ...]:
    """Id của mọi hồ sơ đang có, theo thứ tự xoay vòng."""
    return tuple(teacher.id for teacher in all_teachers())


def get_teacher(teacher_id: str) -> TeacherProfile:
    """Lấy hồ sơ cô/thầy giáo; id sai là lỗi lập trình nên báo ngay."""
    try:
        return TEACHER_BY_ID[teacher_id]
    except KeyError as exc:
        raise KeyError(f"Không có giáo viên id={teacher_id!r}; hợp lệ: {teacher_ids()}") from exc


def _validate_teacher(profile: TeacherProfile) -> TeacherProfile:
    if not isinstance(profile, TeacherProfile):
        raise TypeError("profile phải là TeacherProfile")
    for field_name in ("id", "name", "subject", "voice", "face_color", "personality",
                       "style_hint", "greeting", "vieneu_voice"):
        value = getattr(profile, field_name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"TeacherProfile.{field_name} không được rỗng")
    if len(profile.vieneu_voice) > 60:
        raise ValueError("TeacherProfile.vieneu_voice phải <= 60 ký tự")
    if len(profile.greeting) > 160:
        raise ValueError("greeting phải <= 160 ký tự để TTS/HUD đọc gọn")
    # offline_pitch hạ tới 0.4 cho eSpeak/offline shaping; offline_tempo 0.5..1.5.
    # (Piper đã bị loại bỏ hoàn toàn; giữ trường II để tương thích snapshot cũ.)
    for field_name, low, high in (("offline_pitch", 0.4, 1.5), ("offline_tempo", 0.5, 1.5),
                                  ("vieneu_speed", 0.75, 1.35)):
        value = getattr(profile, field_name)
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or not (low <= value <= high)):
            raise ValueError(f"TeacherProfile.{field_name} phải trong khoảng {low}..{high}")
    return profile


def register_teacher(profile: TeacherProfile, *, replace: bool = False) -> TeacherProfile:
    """
    Đăng ký thêm một cô/thầy giáo mới (không cần sửa lõi).

    Chỉ cho thêm id mới; `replace=True` chỉ thay hồ sơ đã đăng ký thêm, không
    ghi đè 6 hồ sơ mặc định để tránh lệch test/UI ngoài ý muốn.
    """
    profile = _validate_teacher(profile)
    if profile.id in _BASE_TEACHER_BY_ID:
        raise ValueError(f"Không ghi đè hồ sơ mặc định {profile.id!r}; hãy dùng id mới")
    if profile.id in _EXTRA_TEACHERS and not replace:
        raise ValueError(f"Hồ sơ {profile.id!r} đã tồn tại; dùng replace=True nếu muốn thay")
    _EXTRA_TEACHERS[profile.id] = profile
    TEACHER_BY_ID[profile.id] = profile
    return profile


def unregister_teacher(teacher_id: str) -> bool:
    """Gỡ hồ sơ đăng ký thêm (không gỡ 6 hồ sơ mặc định)."""
    if teacher_id in _BASE_TEACHER_BY_ID:
        raise ValueError(f"Không thể gỡ hồ sơ mặc định {teacher_id!r}")
    existed = _EXTRA_TEACHERS.pop(teacher_id, None) is not None
    TEACHER_BY_ID.pop(teacher_id, None)
    return existed


def reset_teacher_catalog() -> None:
    """Trả catalog giáo viên về đúng 6 hồ sơ mặc định (dùng trong test)."""
    _EXTRA_TEACHERS.clear()
    TEACHER_BY_ID.clear()
    TEACHER_BY_ID.update(_BASE_TEACHER_BY_ID)


def _fold(text: str) -> str:
    """Chữ thường + bỏ dấu tiếng Việt để so từ khóa không phụ thuộc bé gõ dấu."""
    text = str(text or "").replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def _has_any(text: str, keywords: tuple[str, ...]) -> bool:
    """So khớp theo biên từ để tránh 'toán' dính vào 'toáng' hay 'how' dính 'show'."""
    return any(re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text) for word in keywords)


# Từ khóa đã bỏ dấu. Ưu tiên cụm đặc trưng để hạn chế báo nhầm.
@dataclass(frozen=True)
class SubjectInfo:
    """Một môn/nhóm môn + alias nhận diện + giáo viên phụ trách."""

    code: str
    name: str
    teacher_id: str
    aliases: tuple[str, ...]
    priority: int = 50


SUBJECT_CATALOG: dict[str, SubjectInfo] = {}


def _subject(code: str, name: str, teacher_id: str, aliases: tuple[str, ...],
             priority: int = 50) -> SubjectInfo:
    info = SubjectInfo(code, name, teacher_id, tuple(_fold(a) for a in aliases), priority)
    SUBJECT_CATALOG[code] = info
    return info


# Catalog môn học theo GDPT 2018 (tiểu học) + năng khiếu. Alias đã bỏ dấu để
# bé gõ có dấu hay không dấu đều nhận đúng; cụm càng nhiều từ càng được ưu tiên.
_subject("toan", "Toán", "co_minh", (
    "toan", "phep tinh", "phep cong", "phep tru", "phep nhan", "phep chia",
    "phan so", "so thap phan", "chu vi", "dien tich", "the tich", "hinh hoc",
    "hinh vuong", "hinh tron", "hinh tam giac", "hinh chu nhat", "so sanh",
    "so nao", "con so", "chu so", "bao nhieu", "bang may", "tinh toan",
    "tinh thu", "tinh giup", "dem", "cong", "tru", "nhan", "chia", "so hoc",
    "dai luong", "do dai", "trung binh cong", "ti so", "phan tram", "goc",
    "duong thang", "doan thang", "diem", "toa do", "bieu do",
))
_subject("tin_hoc", "Tin học & Tư duy Logic", "co_minh", (
    "tin hoc", "may tinh", "scratch", "lap trinh", "thuat toan", "du lieu",
    "internet", "an toan thong tin", "thu dien tu", "phim", "chuot", "man hinh",
    "tu duy", "logic", "suy luan", "cau do logic", "bai toan logic", "sudoku",
))
_subject("tieng_viet", "Tiếng Việt & Tập làm văn", "co_lan", (
    "tieng viet", "tap lam van", "chinh ta", "dat cau", "tu chi", "trang ngu",
    "doc hieu", "ngu phap", "chu ngu", "vi ngu", "dau cau", "ke chuyen",
    "viet doan", "ta canh", "ta nguoi", "ta do vat", "bai van", "lam van",
    "luyen tu va cau", "tu trai nghia", "tu dong nghia", "thanh ngu", "tuc ngu",
    "ca dao", "bai tho", "doc tho", "lam tho", "cau tho", "tap doc", "tap viet",
    "luyen doc", "ke lai", "mieu ta", "cam nhan", "ta",
))
_subject("dao_duc", "Đạo đức & Ứng xử", "co_lan", (
    "dao duc", "ung xu", "le phep", "trung thuc", "ton trong", "hop tac",
    "chia se", "quyen tre em", "gia dinh", "cong dong", "an toan giao thong",
    "bao ve moi truong", "tiet kiem", "loi song", "phep lich su",
))
_subject("tieng_anh", "Tiếng Anh & Giao tiếp Song ngữ", "co_sunny", (
    "tieng anh", "english", "bilingual", "song ngu", "dich sang", "dich giup",
    "dich nghia", "nghia la gi", "what", "how", "why", "spell", "tu vung",
    "phat am", "ngu phap tieng anh", "hoi thoai", "giao tiep tieng anh",
))
_subject("tnxh_khoa_hoc", "Tự nhiên & Xã hội / Khoa học", "thay_khoa", (
    "tu nhien va xa hoi", "tu nhien xa hoi", "khoa hoc", "cay xanh", "cay coi",
    "dong vat", "thuc vat", "co the nguoi", "thoi tiet", "mua xuan", "mua he",
    "mua thu", "mua dong", "hanh tinh", "trai dat", "mat troi", "nang luong",
    "nam cham", "dien nang", "mach dien", "chat ran", "chat long", "chat khi",
    "su song", "ve sinh", "dinh duong", "nuoc soi", "thi nghiem", "quan sat",
))
_subject("cong_nghe_stem", "Công nghệ & STEM", "thay_khoa", (
    "cong nghe", "stem", "lap ghep", "lap rap", "lam do choi", "do choi",
    "trong cay", "nau an", "gap", "cat", "dan", "bien bao", "ky thuat",
    "mo hinh", "sang che",
))
_subject("lich_su_dia_ly", "Lịch sử & Địa lý", "thay_nam", (
    "lich su", "dia ly", "ban do", "dat nuoc", "viet nam", "anh hung",
    "trieu dai", "di tich", "chau a", "chau au", "the gioi", "khi hau",
    "dan so", "kinh te", "dia danh", "nhan vat lich su",
))
_subject("the_chat_ky_nang_song", "Thể chất & Kỹ năng sống", "thay_nam", (
    "the duc", "the thao", "giao duc the chat", "chay bo", "chay thi", "nhay day",
    "bong da", "bong ro", "boi loi", "vo thuat", "bai tap the duc", "van dong",
    "suc khoe", "an toan khi choi", "khoi dong", "cau long", "bong ban",
    "tu lap", "ky nang song", "tu phuc vu",
))
_subject("my_thuat", "Mỹ thuật & Sáng tạo", "thay_bi", (
    "my thuat", "ve tranh", "ve nguoi", "ve con vat", "ve phong canh",
    "to mau", "mau sac", "buc tranh", "tranh ve", "bo cuc", "duong net",
    "xep giay", "origami", "nan", "thu cong", "sang tao",
))
_subject("am_nhac", "Âm nhạc", "thay_bi", (
    "am nhac", "bai hat", "hat bai", "hat theo", "nhac cu", "dan piano",
    "dan guitar", "not nhac", "nhip dieu", "giai dieu", "am thanh", "hat",
))
_subject("co_vua", "Cờ vua", "thay_bi", (
    "co vua", "ban co", "quan co", "nuoc co", "chieu tuong", "sudoku",
))
_subject("ke_chuyen_sang_tao", "Kể chuyện sáng tạo", "thay_bi", (
    "ke chuyen sang tao", "sang tac truyen", "viet truyen", "xep giay",
    "origami", "ke chuyen",
))

_BASE_SUBJECT_CATALOG = dict(SUBJECT_CATALOG)
_TEACHER_TIE_PRIORITY = (
    "co_sunny", "co_lan", "co_minh", "thay_khoa", "thay_nam", "thay_bi",
)


def get_subject(subject_code: str) -> SubjectInfo:
    try:
        return SUBJECT_CATALOG[subject_code]
    except KeyError as exc:
        raise KeyError(f"Không có môn {subject_code!r}; hợp lệ: {tuple(SUBJECT_CATALOG)}") from exc


def register_subject(code: str, name: str, teacher_id: str,
                     aliases: tuple[str, ...] | list[str], *, priority: int = 50,
                     replace: bool = False) -> SubjectInfo:
    """Thêm môn mới vào catalog (không cần sửa lõi)."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code môn không được rỗng")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name môn không được rỗng")
    get_teacher(teacher_id)
    if code in SUBJECT_CATALOG and not replace:
        raise ValueError(f"Môn {code!r} đã tồn tại; dùng replace=True nếu muốn thay")
    normalized = tuple(_fold(alias) for alias in aliases if _fold(alias))
    if not normalized:
        raise ValueError("Cần ít nhất một alias cho môn")
    info = SubjectInfo(code, name, teacher_id, normalized, int(priority))
    SUBJECT_CATALOG[code] = info
    return info


def register_subject_alias(subject_code: str, alias: str) -> SubjectInfo:
    """Thêm alias mới cho một môn đã có (vd. tên gọi địa phương/cách bé hay gõ)."""
    info = get_subject(subject_code)
    normalized = _fold(alias)
    if not normalized:
        raise ValueError("alias không được rỗng")
    if normalized in info.aliases:
        return info
    updated = SubjectInfo(info.code, info.name, info.teacher_id,
                          info.aliases + (normalized,), info.priority)
    SUBJECT_CATALOG[subject_code] = updated
    return updated


def unregister_subject(subject_code: str) -> bool:
    """Gỡ môn tự thêm (không gỡ môn mặc định)."""
    if subject_code in _BASE_SUBJECT_CATALOG:
        raise ValueError(f"Không thể gỡ môn mặc định {subject_code!r}")
    return SUBJECT_CATALOG.pop(subject_code, None) is not None


def reset_subject_catalog() -> None:
    """Trả catalog môn về đúng bộ mặc định (dùng trong test)."""
    SUBJECT_CATALOG.clear()
    SUBJECT_CATALOG.update(_BASE_SUBJECT_CATALOG)


def subject_aliases() -> dict[str, tuple[str, ...]]:
    """Ảnh chụp alias của mọi môn, tiện cho UI/Codex hiển thị hoặc kiểm tra."""
    return {code: info.aliases for code, info in SUBJECT_CATALOG.items()}


def detect_subject_scores(text: str) -> dict[str, int]:
    """Điểm khớp từng môn; alias càng dài càng được ưu tiên để tránh nhầm."""
    raw = str(text or "")
    folded = _fold(raw)
    if not folded.strip():
        return {}

    scores: dict[str, int] = {}
    for code, info in SUBJECT_CATALOG.items():
        score = 0
        for alias in info.aliases:
            if _has_any(folded, (alias,)):
                score += 1 + alias.count(" ")
        if score:
            scores[code] = score

    if re.search(r"\d\s*[+\-×÷:x]\s*\d", raw.lower()):
        scores["toan"] = scores.get("toan", 0) + 2
    if any(symbol in raw for symbol in ("×", "÷")):
        scores["toan"] = scores.get("toan", 0) + 1
    if re.search(r"(?<![a-z])[ln]\s*/\s*[ln](?![a-z])", folded) or "ch/tr" in folded:
        scores["tieng_viet"] = scores.get("tieng_viet", 0) + 2
    return scores


def detect_subject(text: str) -> str | None:
    """Trả mã môn khớp nhất (hoặc None) — hữu ích cho log/HUD."""
    scores = detect_subject_scores(text)
    if not scores:
        return None
    best = max(scores.values())
    for code in SUBJECT_CATALOG:
        if scores.get(code, 0) == best:
            return code
    return None


def detect_subject_teacher_scores(text: str) -> dict[str, int]:
    """Điểm môn đã cộng dồn theo từng thầy/cô (rỗng nếu không có tín hiệu môn)."""
    scores = detect_subject_scores(text)
    if not scores:
        return {}
    teacher_scores: dict[str, int] = {}
    for code, score in scores.items():
        teacher_id = SUBJECT_CATALOG[code].teacher_id
        teacher_scores[teacher_id] = teacher_scores.get(teacher_id, 0) + score
    return teacher_scores


def _unique_top_teacher(teacher_scores: dict[str, int]) -> tuple[str | None, bool]:
    """
    Trả (teacher_id, ambiguous).

    - Không có tín hiệu môn → (None, False)
    - Nhiều thầy/cô đồng điểm cao nhất → (None, True): câu nhắc nhiều môn,
      không đoán bừa để tránh đổi cô loạn xạ.
    - Một người dẫn điểm rõ ràng → (id, False)
    """
    if not teacher_scores:
        return None, False
    best = max(teacher_scores.values())
    winners = [tid for tid, score in teacher_scores.items() if score == best]
    if len(winners) > 1:
        return None, True
    return winners[0], False


def detect_subject_teacher(text: str) -> str | None:
    """
    Đoán giáo viên phù hợp với câu hỏi/đề bài.

    Trả về `teacher.id` hoặc None khi câu chào/chuyện trò chưa đủ tín hiệu môn học.
    Điểm môn được cộng dồn theo giáo viên; hòa điểm ưu tiên theo thứ tự
    Tiếng Anh > Tiếng Việt > Toán > Khoa học > Sử/Địa/Thể chất > Năng khiếu.
    (Trong phiên học, `observe_user_text` không đổi cô khi hòa điểm — xem
    `_unique_top_teacher`.)
    """
    teacher_scores = detect_subject_teacher_scores(text)
    if not teacher_scores:
        return None
    best = max(teacher_scores.values())
    for teacher_id in _TEACHER_TIE_PRIORITY:
        if teacher_scores.get(teacher_id, 0) == best:
            return teacher_id
    for teacher_id in teacher_ids():
        if teacher_scores.get(teacher_id, 0) == best:
            return teacher_id
    return None


def _subject_phrase(teacher: TeacherProfile) -> str:
    """Nhãn môn ngắn đọc mượt cho câu bàn giao (không dùng dấu '·')."""
    return teacher.short_label.replace(" · ", " và ")


def _switch_handoff(new_teacher: TeacherProfile, old_teacher: TeacherProfile) -> str:
    """
    Câu bàn giao tự nhiên khi bé đổi môn giữa phiên — luôn ≤160 ký tự để đọc gọn.

    Nêu rõ câu này thuộc môn gì, cô/thầy mới giúp bé và hẹn quay lại học tiếp
    với cô/thầy cũ để bài đang dở không bị bỏ quên.
    """
    new_label = _subject_phrase(new_teacher)
    for line in (
        f"À, câu này thuộc môn {new_label} nè! Để {new_teacher.name} giúp con nha, "
        f"xong mình quay lại học tiếp với {old_teacher.name} nhé!",
        f"À, câu này thuộc môn {new_label} nè! Để {new_teacher.name} giúp con nha, "
        f"xong quay lại học với {old_teacher.name} nhé!",
        f"Để {new_teacher.name} giúp con môn {new_label} nha, "
        f"xong mình quay lại học với {old_teacher.name} nhé!",
    ):
        if len(line) <= 160:
            return line
    return f"Để {new_teacher.name} giúp con nha!"


def _voice_teacher_handoff(new_teacher: TeacherProfile, returning: bool = False) -> str:
    """Câu xác nhận gọn khi bé gọi tên/đổi sang một thầy/cô (≤160 ký tự, khỏi bấm phím)."""
    label = _subject_phrase(new_teacher)
    options = (
        (f"Dạ, mình quay lại với {new_teacher.name} nha con! Học tiếp môn {label} nè.",
         f"Mình quay lại với {new_teacher.name} nha con!")
        if returning else
        (f"Dạ, {new_teacher.name} đây con! Mình học tiếp môn {label} nha.",
         f"Dạ, {new_teacher.name} đây con! Mình học tiếp nha.")
    )
    for line in options:
        if len(line) <= 160:
            return line
    return f"Dạ, {new_teacher.name} đây con!"


def _suggested_handoff(suggested_teacher: TeacherProfile) -> str:
    """
    Câu gợi ý nhẹ khi bé nhắc sang môn khác nhưng cô/thầy hiện tại vẫn nên giữ
    mạch bài đang dở (≤160 ký tự).

    Robot tự vận hành nên KHÔNG BAO GIỜ bắt bé bấm phím hay thao tác gì: bé chỉ
    cần nói muốn học môn đó là robot tự chuyển đúng thầy/cô phụ trách.
    """
    label = _subject_phrase(suggested_teacher)
    name = suggested_teacher.name
    candidates = (
        f"Câu này thuộc môn {label} của {name} nè! Con muốn học môn đó thì cứ nói nha, "
        f"mình chuyển sang {name}. Còn không mình làm tiếp bài này trước nhé!",
        f"Câu này thuộc môn {label} của {name} nè! Con muốn học thì cứ nói, "
        f"mình sẽ gọi {name} giúp con. Còn không mình làm tiếp bài này nhé!",
        f"Môn {label} do {name} phụ trách nè con! Con muốn học thì cứ nói nha.",
        f"Môn này do {name} phụ trách nè con!",
    )
    for line in candidates:
        if len(line) <= 160:
            return line
    return f"Môn này do {name} phụ trách nè con!"


# Từ tiếng Anh đủ đặc trưng, tránh các từ ngắn dễ trùng tiếng Việt không dấu
# như "me" (mẹ), "be" (bé), "no" (nó), "ten" (tên), "can" (cần), "may" (máy).
_ENGLISH_WORDS = frozenset({
    "help", "please", "teacher", "what", "how", "why", "when", "where", "who",
    "which", "sorry", "thank", "thanks", "hello", "good", "morning", "afternoon",
    "evening", "great", "awesome", "yes", "okay", "right", "easy", "hard",
    "math", "maths", "english", "science", "spell", "read", "write", "book",
    "page", "pencil", "school", "class", "lesson", "homework", "apple", "banana",
    "cat", "dog", "bird", "fish", "tree", "flower", "water", "sun", "moon",
    "star", "earth", "planet", "animal", "plant", "experiment", "because",
    "your", "could", "would", "should", "this", "that", "these", "those",
    "from", "with", "friend", "happy", "sad", "big", "small", "one", "two",
    "three", "four", "five", "six", "seven", "eight", "nine", "red", "blue",
    "green", "yellow", "name", "learn", "together",
})

# Cụm tiếng Anh rõ nghĩa: một cụm là đủ bật song ngữ, kể cả khi bé chỉ gõ 1–2 từ.
_ENGLISH_PHRASES = (
    "what is", "what's", "what are", "how do", "how does", "how many",
    "how much", "why is", "why do", "can you", "could you", "help me",
    "thank you", "my name is", "in english", "speak english", "translate",
    "let's learn", "good morning", "good afternoon", "good evening",
)

# Đơn vị/ký hiệu không được tính là dấu hiệu song ngữ.
_NON_BILINGUAL_TOKENS = frozenset({
    "cm", "mm", "km", "kg", "g", "mg", "ml", "l", "m", "vnd", "ok", "stt",
})

# Từ tiếng Anh cực đặc trưng: chỉ cần 1 từ cũng đủ thấy bé đang gọi tiếng Anh
# ("Cô ơi help con bài này", "Con chưa hiểu, please!"), tránh các từ mơ hồ như "me".
_STRONG_ENGLISH_TOKENS = frozenset({
    "help", "please", "teacher", "english", "science", "awesome", "sorry",
    "thanks", "thank", "hello", "goodbye", "homework", "translate",
})


def detect_bilingual_preference(text: str) -> bool:
    """
    Phát hiện bé đang nói/gõ song ngữ hoặc muốn học bằng tiếng Anh.

    Chỉ bật khi có tín hiệu đủ mạnh:
      - cụm tiếng Anh rõ nghĩa ("what is", "help me", "thank you"...), hoặc
      - từ khóa học tiếng Anh/song ngữ ("english", "tiếng Anh", "bilingual"...), hoặc
      - từ 2 từ tiếng Anh đặc trưng trở lên (đã loại đơn vị như cm/kg/km/ok).
    Tuyệt đối không bật chỉ vì một từ mượn/đơn vị đơn lẻ.
    """
    raw = str(text or "")
    folded = _fold(raw)
    if not folded.strip():
        return False

    if any(phrase in folded for phrase in _ENGLISH_PHRASES):
        return True
    if any(word in folded for word in ("tieng anh", "english", "bilingual", "song ngu")):
        return True

    tokens = set(re.findall(r"[a-z]+", folded))
    english_tokens = (tokens & _ENGLISH_WORDS) - _NON_BILINGUAL_TOKENS
    if english_tokens & _STRONG_ENGLISH_TOKENS:
        return True
    return len(english_tokens) >= 2


# ──────────────────────────────────────────────
# LỆNH THOẠI TỰ NHIÊN (ROBOT TỰ VẬN HÀNH — KHÔNG CẦN BẤM PHÍM)
# ──────────────────────────────────────────────

def _fold_vi(text: str) -> str:
    """Bỏ dấu tiếng Việt + chữ thường để so khớp lệnh thoại (kể cả bé gõ không dấu)."""
    text = (text or "").lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


_SWITCH_VERB_RE = re.compile(
    r"\b(goi|doi|chuyen|moi|keu|chon|muon hoc voi|hoc voi|hoc cung|sang|qua)\b"
)
_VOICE_OFF_VI_RE = re.compile(
    r"(?:chuyen sang|doi sang|tro ve|quay lai|chi noi|noi|dung noi|dung dung|tat|bo)\s+"
    r"[^.!?]{0,18}\btieng viet\b"
    r"|\b(?:tat|bo|dung)\s+(?:che do\s+)?song ngu\b"
    r"|\bdung noi tieng anh\b"
    r"|\bchi noi tieng viet\b"
)
_VOICE_ON_BILINGUAL_RE = re.compile(
    r"(?:noi|bat|dung|mo|chuyen sang|doi sang|chuyen qua|hoc bang)\s+"
    r"[^.!?]{0,18}\bsong ngu\b"
    r"|\bsong ngu\s+(?:nha|na|nhe|di|voi)\b"
    r"|(?:noi|dung|bat|them)\s+(?:ca |them )?tieng anh\s+(?:nua|luon|nha|na|nhe|voi)\b"
    r"|\b(?:bat|mo|dung)\s+(?:che do\s+)?tieng anh\b"
)
_VOICE_AUTO_RE = re.compile(
    r"\b(?:ngon ngu|che do|doi ngon ngu)\s+tu dong\b"
    r"|\btu dong\s+(?:ngon ngu|nhan biet|doan)\b"
    r"|\btu nhan biet\b"
    r"|\b(?:de|chuyen sang|doi sang)\s+(?:che do\s+)?tu dong\b"
)
_PREVIOUS_TEACHER_RE = re.compile(
    r"\b(?:quay lai|quay ve|tro ve)\s+(?:voi\s+)?(?:co|thay)\s+"
    r"(?:cu|luc nay|vua nay|truoc|ban nay)\b"
    r"|\b(?:co|thay)\s+cu\b"
)
_TEACHER_MANUAL_OFF_RE = re.compile(
    r"\b(?:tu dong chon|tu dong goi|tu dong doi|chon tu dong)\b"
)
_COMMAND_FILLER_TOKENS = {
    "goi", "doi", "chuyen", "qua", "sang", "moi", "keu", "chon", "hoc", "voi",
    "cung", "cua", "lai", "cu", "nguoi", "luc", "nay", "vua", "truoc", "ban",
    "noi", "bat", "tat", "dung", "mo", "che", "do", "song", "ngu", "tieng",
    "viet", "anh", "nua", "luon", "tu", "dong", "nhan", "biet", "doan", "ngon",
    "chi", "thoi", "hay", "nha", "na", "nhe", "di", "a", "thu", "xem", "giup",
    "con", "minh", "muon", "cho", "co", "thay", "giao", "oi", "day", "ve", "tro",
    "phim", "nham", "chot", "quay",
}
_ENGLISH_QUESTION_RE = re.compile(
    r"\b(?:la gi|nghia la gi|nghia la|dich la gi|tieng anh cua|doc the nao)\b"
)


def _match_teacher_command(folded: str) -> str | None:
    """Tìm thầy/cô được gọi đích danh kèm động từ đổi/gọi hoặc 'ơi' (tránh nhắc vu vơ)."""
    best: tuple[int, str] | None = None
    for teacher in all_teachers():
        candidates = []
        full_name = _fold_vi(teacher.name).strip()
        if full_name:
            candidates.append(full_name)
        # Hồ sơ tùy chỉnh đặt tên không kèm 'cô/thầy' vẫn gọi được kèm kính ngữ.
        if full_name and not full_name.startswith(("co ", "thay ")):
            candidates.extend((f"co {full_name}", f"thay {full_name}"))
        for candidate in candidates:
            start = 0
            while True:
                idx = folded.find(candidate, start)
                if idx < 0:
                    break
                end = idx + len(candidate)
                before = folded[max(0, idx - 36):idx]
                after = folded[end:end + 8]
                has_verb = bool(_SWITCH_VERB_RE.search(before))
                is_vocative = bool(re.match(r"\s*oi\b", after))
                if has_verb or is_vocative:
                    if best is None or idx < best[0]:
                        best = (idx, teacher.id)
                    break
                start = end
    return best[1] if best else None


def detect_voice_command(text: str) -> dict | None:
    """
    Nhận diện lệnh đổi thầy/cô hoặc đổi chế độ song ngữ ngay trong lời bé nói.

    Robot thật không có bàn phím, nên bé chỉ cần nói tự nhiên:
      - "Gọi thầy Khoa", "Đổi sang cô Sunny nha", "Cô Minh ơi", "Mời thầy Nam"
      - "Nói song ngữ nha", "Bật song ngữ", "Nói tiếng Việt thôi", "Tắt song ngữ"
      - "Tự nhận biết ngôn ngữ nha", "Chế độ tự động"

    Trả dict `{"teacher_id": ..., "bilingual_setting": ...}` (trường nào không có
    thì None) hoặc None nếu không phải lệnh. Không lưu text.
    """
    if not isinstance(text, str) or not text.strip():
        return None

    folded = " ".join(_fold_vi(text).split())
    if not folded:
        return None

    use_previous_teacher = bool(_PREVIOUS_TEACHER_RE.search(folded))
    teacher_id = None if use_previous_teacher else _match_teacher_command(folded)

    raw_low = text.lower()
    bilingual_setting = None
    if _VOICE_AUTO_RE.search(folded) and not _TEACHER_MANUAL_OFF_RE.search(folded):
        bilingual_setting = "auto"
    elif (re.search(r"(?:đừng|đừng có)\s+[^.!?]{0,18}song ngữ", raw_low)
          or _VOICE_OFF_VI_RE.search(folded)):
        bilingual_setting = "vi"
    elif _VOICE_ON_BILINGUAL_RE.search(folded):
        # Tránh nhầm câu hỏi nghĩa tiếng Anh là lệnh đổi chế độ.
        if not _ENGLISH_QUESTION_RE.search(folded):
            bilingual_setting = "bilingual"

    if teacher_id is None and not use_previous_teacher and bilingual_setting is None:
        return None

    # command_only=True khi câu chỉ là lệnh (không kèm nội dung hỏi bài thật):
    # bỏ tên thầy/cô đã khớp + từ khóa lệnh/filler, còn token lạ nào là có nội dung.
    name_tokens: set[str] = set()
    if teacher_id:
        name_tokens = set(re.findall(r"[a-z0-9]+", _fold_vi(get_teacher(teacher_id).name)))
    content_tokens = []
    for token in re.findall(r"[a-z0-9]+", folded):
        if token in name_tokens or token in _COMMAND_FILLER_TOKENS:
            continue
        content_tokens.append(token)
    command_only = not content_tokens

    return {
        "teacher_id": teacher_id,
        "use_previous_teacher": use_previous_teacher,
        "bilingual_setting": bilingual_setting,
        "manual": not bool(_TEACHER_MANUAL_OFF_RE.search(folded)),
        "command_only": command_only,
    }


def parse_teacher_voice_command(text: str) -> dict | None:
    """Helper gọn cho main_monitor: chỉ trả phần lệnh đổi thầy/cô (None nếu không có)."""
    cmd = detect_voice_command(text)
    if not cmd or (not cmd.get("teacher_id") and not cmd.get("use_previous_teacher")):
        return None
    return {
        "teacher_id": cmd["teacher_id"],
        "use_previous_teacher": cmd["use_previous_teacher"],
        "manual": cmd["manual"],
        "command_only": cmd["command_only"],
    }


class TeacherSessionManager:
    """
    Quản lý cô giáo đang dạy + chế độ song ngữ của MỘT phiên học.

    Chỉ giữ trạng thái nhẹ trong RAM, không lưu nội dung bé nói:
      - active_teacher_id: cô đang dạy
      - manual_locked: người dùng đã chọn tay → không tự đổi cô theo môn
      - bilingual_setting: "auto" | "vi" | "bilingual"
      - effective_bilingual: chế độ song ngữ đang thực sự bật
    """

    def __init__(self, default_teacher_id: str = DEFAULT_TEACHER_ID):
        get_teacher(default_teacher_id)  # validate sớm
        self._default_teacher_id = default_teacher_id
        self._lock = threading.RLock()
        self.active_teacher_id = default_teacher_id
        self.manual_locked = False
        self.bilingual_setting = "auto"
        self.effective_bilingual = False
        # Chỉ giữ id thầy/cô nên gợi ý khi bị khóa tay (không lưu lời bé / G2).
        self._suggested_teacher_id: str | None = None
        # Cô/thầy dạy ngay trước lần đổi môn gần nhất (chỉ RAM phiên, không lưu lời bé).
        self.previous_teacher_id: str | None = None

    # ---------- Trạng thái hiện tại ----------

    @property
    def current_teacher(self) -> TeacherProfile:
        return get_teacher(self.active_teacher_id)

    @property
    def active_teacher(self) -> TeacherProfile:
        return self.current_teacher

    def snapshot(self) -> dict:
        """Dữ liệu gọn cho HUD/monitor, không chứa lời bé hay thông tin cá nhân."""
        with self._lock:
            teacher = self.current_teacher
            return {
                "teacher_id": teacher.id,
                "teacher_name": teacher.name,
                "subject": teacher.subject,
                "short_label": teacher.short_label,
                "salutation": teacher.salutation,
                "hotkey": teacher.hotkey,
                "voice": teacher.voice,
                "face_color": teacher.face_color,
                "style_hint": teacher.style_hint,
                "offline_pitch": teacher.offline_pitch,
                "offline_tempo": teacher.offline_tempo,
                "vieneu_voice": teacher.vieneu_voice,
                "vieneu_speed": teacher.vieneu_speed,
                "manual_locked": self.manual_locked,
                "bilingual_setting": self.bilingual_setting,
                "effective_bilingual": self.effective_bilingual,
                "suggested_teacher_id": self._suggested_teacher_id,
            }

    def build_system_prompt(self, bilingual_mode: str | None = None) -> str:
        """Ghép system prompt theo thầy/cô + chế độ song ngữ hiện tại."""
        with self._lock:
            mode = bilingual_mode
            if mode is None:
                mode = "bilingual" if self.effective_bilingual else "vi"
            prompt = build_teacher_system_prompt(self.active_teacher_id, mode)
            suggested_id = self._suggested_teacher_id
        if suggested_id:
            suggested = get_teacher(suggested_id)
            prompt += f"""
GHI CHÚ ĐỔI MÔN (bé vừa nhắc tới môn {suggested.subject} do {suggested.name} phụ trách):
- Con vẫn nhẹ nhàng giúp bé đúng MỘT bước nhỏ ngay, không từ chối vì khác môn phụ trách.
- Nếu bé có vẻ muốn học sâu môn đó, con cứ ấm áp mời {suggested.name} giúp bé; robot sẽ tự chuyển cô/thầy khi bé nói muốn học môn đó — KHÔNG bảo bé bấm phím hay làm thao tác gì.
"""
        return prompt

    def apply_to_client(self, client, bilingual_mode: str | None = None) -> str:
        """Đẩy prompt hiện tại vào `PageTutorClient` (duck-typed `set_system_prompt`)."""
        prompt = self.build_system_prompt(bilingual_mode)
        setter = getattr(client, "set_system_prompt", None)
        if callable(setter):
            setter(prompt)
        else:
            client.system_prompt = prompt
        return prompt

    # ---------- Chọn cô / ngôn ngữ ----------

    def _result(self, *, teacher_changed: bool, bilingual_enabled: bool,
                handoff: str = "", detected_teacher_id: str | None = None,
                subject_ambiguous: bool = False, switch_reason: str = "",
                previous_teacher_id: str | None = None,
                suggested_teacher_id: str | None = None) -> dict:
        teacher = self.current_teacher
        suggested = (get_teacher(suggested_teacher_id)
                     if suggested_teacher_id else None)
        suggestion = ""
        if suggested is not None:
            suggestion = f"Con muốn học môn {_subject_phrase(suggested)} thì cứ nói để mình gọi {suggested.name} nha!"
        return {
            "teacher_id": teacher.id,
            "teacher": teacher,
            "teacher_changed": teacher_changed,
            "manual_locked": self.manual_locked,
            "bilingual_setting": self.bilingual_setting,
            "effective_bilingual": self.effective_bilingual,
            "bilingual_enabled": bilingual_enabled,
            "handoff": handoff,
            "detected_teacher_id": detected_teacher_id,
            "previous_teacher_id": previous_teacher_id,
            "suggested_teacher_id": suggested_teacher_id,
            "suggested_teacher": suggested,
            "suggestion": suggestion,
            "subject_ambiguous": subject_ambiguous,
            "switch_reason": switch_reason,
            "command_only": False,
        }

    def select_teacher(self, teacher_id: str, manual: bool = True) -> dict:
        """Chọn cô theo id. manual=True (mặc định) khóa tay, không tự đổi theo môn."""
        teacher = get_teacher(teacher_id)
        with self._lock:
            changed = teacher_id != self.active_teacher_id
            self.active_teacher_id = teacher_id
            self._suggested_teacher_id = None
            if manual:
                self.manual_locked = True
            handoff = teacher.greeting if changed else ""
            return self._result(teacher_changed=changed, bilingual_enabled=False,
                                handoff=handoff)

    def cycle_teacher(self) -> dict:
        """Xoay vòng cô/thầy theo catalog hiện tại và khóa tay người vừa chọn."""
        with self._lock:
            ids = teacher_ids()
            try:
                index = ids.index(self.active_teacher_id)
            except ValueError:  # hồ sơ tùy chỉnh đã bị gỡ
                index = -1
            next_id = ids[(index + 1) % len(ids)]
            return self.select_teacher(next_id, manual=True)

    def enable_auto_switch(self) -> dict:
        """Mở khóa tay để cô/thầy tự đổi theo môn trở lại (giữ nguyên người đang dạy)."""
        with self._lock:
            self.manual_locked = False
            self._suggested_teacher_id = None
            return self._result(teacher_changed=False, bilingual_enabled=False)

    def select_by_hotkey(self, hotkey: str) -> dict | None:
        """Chọn thầy/cô theo phím 1..6; trả None nếu phím không gắn hồ sơ nào."""
        key = str(hotkey or "").strip()
        for teacher in all_teachers():
            if teacher.hotkey and teacher.hotkey == key:
                return self.select_teacher(teacher.id, manual=True)
        return None

    def cycle_bilingual(self) -> dict:
        """Xoay vòng auto → vi → bilingual → auto."""
        with self._lock:
            index = BILINGUAL_SETTINGS.index(self.bilingual_setting)
            self.bilingual_setting = BILINGUAL_SETTINGS[(index + 1) % len(BILINGUAL_SETTINGS)]
            if self.bilingual_setting == "bilingual":
                self.effective_bilingual = True
            elif self.bilingual_setting == "vi":
                self.effective_bilingual = False
            else:  # auto: chờ quan sát câu nói tiếp theo, không giữ cờ cũ
                self.effective_bilingual = False
            return self._result(teacher_changed=False, bilingual_enabled=False)

    def apply_voice_command(self, text: str) -> dict | None:
        """
        Áp dụng lệnh thoại tự nhiên (đổi thầy/cô, bật/tắt song ngữ) nếu có.

        Robot thật không có bàn phím: bé chỉ cần nói. Trả cùng cấu trúc dict với
        `observe_user_text` (kèm `voice_command`) hoặc None nếu không phải lệnh.
        Không lưu nội dung lời bé (G2).
        """
        cmd = detect_voice_command(text)
        if not cmd:
            return None
        with self._lock:
            target_id = cmd.get("teacher_id")
            if cmd.get("use_previous_teacher") and self.previous_teacher_id:
                target_id = self.previous_teacher_id
            bilingual_setting = cmd.get("bilingual_setting")
            manual = bool(cmd.get("manual", True))

            teacher_changed = False
            previous_id = None
            handoff_parts: list[str] = []
            switch_reason = ""

            if target_id and target_id != self.active_teacher_id:
                old_teacher = self.current_teacher
                new_teacher = get_teacher(target_id)
                self.previous_teacher_id = old_teacher.id
                self.active_teacher_id = target_id
                self.manual_locked = manual
                self._suggested_teacher_id = None
                previous_id = old_teacher.id
                teacher_changed = True
                returning = bool(cmd.get("use_previous_teacher"))
                switch_reason = "voice_previous_teacher" if returning else "voice_teacher"
                handoff_parts.append(_voice_teacher_handoff(new_teacher, returning=returning))
            elif target_id:
                # Gọi lại đúng cô/thầy đang dạy: không chào lại.
                self.manual_locked = manual
                self._suggested_teacher_id = None
                switch_reason = "voice_same_teacher"
            elif cmd.get("use_previous_teacher"):
                # Không có cô/thầy trước đó để quay lại → coi như không có lệnh đổi.
                target_id = None

            bilingual_enabled = False
            if bilingual_setting:
                self.bilingual_setting = bilingual_setting
                if bilingual_setting == "bilingual":
                    self.effective_bilingual = True
                    bilingual_enabled = True
                    who = self.current_teacher.name
                    handoff_parts.append(
                        f"{who} sẽ nói song ngữ Việt–Anh thật tự nhiên cho con nha!"
                    )
                elif bilingual_setting == "vi":
                    self.effective_bilingual = False
                    who = self.current_teacher.name
                    handoff_parts.append(f"{who} sẽ nói tiếng Việt thôi nha con!")
                else:  # auto: chờ lượt nói tiếp theo để tự nhận biết ngôn ngữ
                    self.effective_bilingual = False
                    who = self.current_teacher.name
                    handoff_parts.append(
                        f"{who} sẽ tự nhận biết ngôn ngữ cho hợp với con nha!"
                    )

            handoff = " ".join(handoff_parts).strip()
            if len(handoff) > 160:
                # Giữ câu bàn giao đổi thầy/cô trước; nếu vẫn quá dài thì lấy vế cuối.
                handoff = next((part for part in handoff_parts if len(part) <= 160), "")
                if not handoff:
                    handoff = handoff_parts[-1][:159].rstrip() + "…"

            res = self._result(
                teacher_changed=teacher_changed,
                bilingual_enabled=bilingual_enabled,
                handoff=handoff,
                detected_teacher_id=target_id,
                switch_reason=switch_reason,
                previous_teacher_id=previous_id,
            )
            res["voice_command"] = cmd
            res["command_only"] = bool(cmd.get("command_only"))
            return res

    def observe_user_text(self, text: str) -> dict:
        """
        Quan sát một lời bé nói để xử lý đổi môn / song ngữ / lệnh thoại tự nhiên.

        Lệnh thoại đổi thầy/cô hoặc đổi chế độ song ngữ được ưu tiên nhận diện
        trước (xem `detect_voice_command`), để robot tự vận hành không cần phím.

        Quy tắc đổi thầy/cô giữa phiên (vd. đang học Toán mà hỏi môn khác):
          1. Câu nhắc đúng môn đang học + môn mới chưa trội rõ (cách < 2 điểm)
             → giữ cô/thầy hiện tại để không ngắt mạch bài đang làm.
          2. Câu nhắc nhiều môn hòa nhau → không đoán bừa, giữ cô/thầy hiện tại.
          3. Môn mới rõ ràng → TỰ ĐỘNG chuyển đúng cô/thầy mới kèm câu bàn giao
             ngắn (hẹn lát quay lại môn cũ), giữ không khí học liền mạch — kể cả
             khi trước đó người lớn đã chọn tay một cô/thầy, vì robot tự vận hành
             và bé không phải bấm phím/thao tác gì. Khi đó tự mở khóa tay trở lại.
          4. Nếu bé nhắc môn mới nhưng môn hiện tại vẫn trội rõ (cách < 2 điểm)
             → giữ mạch bài đang dở, chỉ lưu `suggested_teacher_id` (không lưu lời
             bé) để gợi ý nhẹ; bé muốn học môn đó chỉ cần nói, không cần bấm phím.
          5. Câu chào/chuyện trò không có tín hiệu môn → giữ nguyên cô hiện tại.

        Trả dict: teacher_changed / bilingual_enabled / handoff / detected_teacher_id /
        suggested_teacher_id / suggestion / subject_ambiguous / switch_reason...
        Không lưu `text` vào bất kỳ thuộc tính nào (G2).
        """
        command_result = self.apply_voice_command(text)
        if command_result is not None:
            return command_result

        teacher_scores = detect_subject_teacher_scores(text)
        detected_teacher_id, subject_ambiguous = _unique_top_teacher(teacher_scores)
        bilingual_detected = detect_bilingual_preference(text)

        with self._lock:
            teacher_changed = False
            handoff_primary = ""
            previous_id = None
            suggested_id = None
            switch_reason = ""

            if detected_teacher_id and detected_teacher_id != self.active_teacher_id:
                current_score = teacher_scores.get(self.active_teacher_id, 0)
                new_score = teacher_scores.get(detected_teacher_id, 0)
                if current_score > 0 and new_score < current_score + 2:
                    # Bé vẫn nhắc cả môn đang học → ưu tiên giữ mạch học hiện tại,
                    # chỉ gợi ý nhẹ môn mới (không cần bấm phím).
                    switch_reason = "continuity"
                    suggested_id = detected_teacher_id
                    handoff_primary = _suggested_handoff(get_teacher(detected_teacher_id))
                else:
                    # Môn mới rõ ràng → robot tự chuyển, kể cả khi trước đó đã chọn tay
                    # (bé/robot tự vận hành không cần nhấn phím).
                    old_teacher = self.current_teacher
                    new_teacher = get_teacher(detected_teacher_id)
                    self.previous_teacher_id = old_teacher.id
                    self.active_teacher_id = detected_teacher_id
                    if self.manual_locked:
                        self.manual_locked = False
                        switch_reason = "subject_auto_unlock"
                    else:
                        switch_reason = "subject"
                    previous_id = old_teacher.id
                    teacher_changed = True
                    handoff_primary = _switch_handoff(new_teacher, old_teacher)
            elif detected_teacher_id:
                switch_reason = "same"
            elif subject_ambiguous:
                switch_reason = "ambiguous"

            # Chỉ lưu id cô/thầy để gợi ý khi khóa tay; không lưu nội dung câu bé nói.
            self._suggested_teacher_id = suggested_id

            bilingual_enabled = False
            bilingual_note = ""
            if self.bilingual_setting == "bilingual":
                self.effective_bilingual = True
            elif self.bilingual_setting == "vi":
                self.effective_bilingual = False
            elif bilingual_detected and not self.effective_bilingual:
                # Chế độ auto: chỉ bật khi thấy tín hiệu song ngữ; giữ bật đến hết phiên.
                self.effective_bilingual = True
                bilingual_enabled = True
                who = self.current_teacher.salutation.capitalize()
                bilingual_note = f"{who} sẽ nói song ngữ Việt–Anh thật tự nhiên cho con nha!"

            handoff = handoff_primary
            if bilingual_note:
                combined = f"{handoff_primary} {bilingual_note}".strip()
                # Luôn giữ câu bàn giao/gợi ý đổi môn gọn ≤160 ký tự cho TTS;
                # nếu ghép cả hai vẫn vừa thì giữ cả hai.
                handoff = combined if len(combined) <= 160 else (handoff_primary or bilingual_note)

            return self._result(
                teacher_changed=teacher_changed,
                bilingual_enabled=bilingual_enabled,
                handoff=handoff,
                detected_teacher_id=detected_teacher_id,
                subject_ambiguous=subject_ambiguous,
                switch_reason=switch_reason,
                previous_teacher_id=previous_id,
                suggested_teacher_id=suggested_id,
            )

    def reset_session(self) -> dict:
        """Về mặc định khi bé bấm 'n'/sang phiên mới: cô mặc định, auto, tắt song ngữ."""
        with self._lock:
            self.active_teacher_id = self._default_teacher_id
            self.manual_locked = False
            self.bilingual_setting = "auto"
            self.effective_bilingual = False
            self._suggested_teacher_id = None
            self.previous_teacher_id = None
            return self._result(teacher_changed=False, bilingual_enabled=False)


# Bản đồ thay xưng hô trong prompt nền khi giáo viên là "thầy". Chỉ thay các
# cụm vai cụ thể để không đụng "thầy cô" (nghĩa là giáo viên nói chung).
_BASE_PROMPT_THAY_REPLACEMENTS = (
    ("Bạn là Cô gia sư AI", "Bạn là Thầy gia sư AI"),
    ("cô giáo tiểu học", "thầy giáo tiểu học"),
    ('tự xưng là "cô"', 'tự xưng là "thầy"'),
    ("như cô giáo kể chuyện", "như thầy giáo kể chuyện"),
    ('"À ha, cô thấy rồi nè!"', '"À ha, thầy thấy rồi nè!"'),
    ('"Ôi, con làm cô bất ngờ ghê!"', '"Ôi, con làm thầy bất ngờ ghê!"'),
    ("có cần cô đọc lại chậm hơn không?", "có cần thầy đọc lại chậm hơn không?"),
    ("cô nhắc lại chậm rãi", "thầy nhắc lại chậm rãi"),
    ("kể cô nghe không", "kể thầy nghe không"),
    ('"Cô nhìn chưa rõ chỗ này, con đưa trang vở lại gần và giữ yên một chút để cô xem lại rõ nét hơn nhé!"',
     '"Thầy nhìn chưa rõ chỗ này, con đưa trang vở lại gần và giữ yên một chút để thầy xem lại rõ nét hơn nhé!"'),
    ("Cô là người cô giáo đồng hành", "Thầy là người thầy giáo đồng hành"),
)


def _adapt_base_prompt_for_salutation(base_prompt: str, salutation: str) -> str:
    """Đổi prompt nền 'cô – con' sang 'thầy – con' khi hồ sơ là thầy giáo."""
    if salutation != "thầy":
        return base_prompt
    adapted = base_prompt
    for old, new in _BASE_PROMPT_THAY_REPLACEMENTS:
        adapted = adapted.replace(old, new)
    return adapted


def build_teacher_system_prompt(teacher_id: str, bilingual_mode: str = "vi") -> str:
    """
    Ghép prompt nền an toàn + tính cách cô + chỉ dẫn ngôn ngữ.

    `bilingual_mode`:
      - "vi": trả lời tiếng Việt tự nhiên (mặc định)
      - "bilingual": song ngữ Việt–Anh tự nhiên, vẫn 2–3 câu ngắn, hỏi han cuối lượt
    """
    teacher = get_teacher(teacher_id)
    if bilingual_mode not in BILINGUAL_MODES:
        raise ValueError(f"bilingual_mode phải là một trong {BILINGUAL_MODES}, nhận {bilingual_mode!r}")

    # Xưng hô lấy từ hồ sơ: "cô – con" hoặc "thầy – con"; không hard-code "cô".
    who = teacher.salutation
    role = "CÔ GIÁO" if who == "cô" else "THẦY GIÁO"
    base_prompt = _adapt_base_prompt_for_salutation(SOCRATIC_SYSTEM_PROMPT.rstrip(), who)

    personality_block = f"""
PHONG CÁCH {role} ĐANG DẠY (giữ nguyên 100% quy tắc an toàn và Socratic ở trên):
- Con đang học với {teacher.name}, phụ trách môn {teacher.subject}.
- Tính cách: {teacher.personality}.
- PHẢI thể hiện rõ chất riêng của {teacher.name} qua cách nói, cách dẫn dắt và ví dụ gần gũi; không trả lời chung chung giống thầy/cô khác.
- Trò chuyện tự nhiên, thoải mái như {who} đang ngồi cạnh bé học: trả lời thẳng vào đúng ý bé hỏi, không rào trước đón sau.
- KHÔNG lặp lại câu chào, khẩu hiệu mở đầu hay tự giới thiệu tên ở mỗi lượt. Câu chào chỉ được đọc một lần khi vừa đổi thầy/cô, nên trong câu trả lời tuyệt đối không nhắc lại.
- Vẫn xưng "{who}" và gọi bé là "con"; không đổi sang "Robot" hay "trợ lý AI".
- Khi bé CHƯA nói hôm nay học bài gì (vd bé chỉ chào, "dạ", "con sẵn sàng rồi"): chỉ hỏi ngắn "Hôm nay con học gì nè?" hoặc "Con có bài gì cần {who} xem không nè?". KHÔNG gợi ý hay liệt kê môn (kể cả môn của {teacher.name}), KHÔNG rủ chơi đố vui, câu đố, vẽ tranh hay trò chơi.
- Mỗi lượt chỉ 2–3 câu ngắn (khoảng 45–60 từ), chỉ gợi đúng MỘT bước nhỏ và hỏi han bé ở cuối lượt.
- Lời bé đi qua micro nên có thể bị nhận dạng nhầm nhẹ dấu thanh hoặc âm vùng miền (vd "chụp vợ" là "chụp vở", "đồ vui" là "đố vui"): hãy hiểu linh hoạt theo ngữ cảnh bài đang học; chỉ hỏi lại thật nhẹ nhàng khi không thể đoán được bé muốn nói gì.
- Nếu bé đang học môn này mà bất chợt hỏi sang môn khác: trả lời thật ấm áp, KHÔNG mắng bé; nếu cần thì giải thích ngắn 1 câu rồi gợi mở mời đúng thầy/cô chuyên môn hoặc rủ bé quay lại làm nốt bài đang dở.
"""

    if bilingual_mode == "bilingual":
        language_block = """
CHẾ ĐỘ SONG NGỮ VIỆT–ANH (bé đang học song ngữ):
- Trả lời tự nhiên bằng tiếng Việt là chính, có thể pha 1–2 từ/cụm tiếng Anh phổ thông ngay sau từ tiếng Việt, ví dụ: "hình vuông (square)", "con thử đếm (count) xem".
- Nếu bé hỏi hoàn toàn bằng tiếng Anh, trả lời bằng tiếng Anh đơn giản, ấm áp, rồi hỏi lại bé bằng cả tiếng Việt và tiếng Anh nếu cần.
- Không dịch máy móc cả câu, không bỏ tiếng Việt; vẫn giữ 2–3 câu ngắn (khoảng 45–60 từ), một bước nhỏ và câu hỏi han cuối lượt.
- Tuyệt đối giữ nguyên các quy tắc an toàn trẻ em, không hỏi thông tin riêng tư, không chẩn đoán/kê thuốc.
"""
    else:
        language_block = """
NGÔN NGỮ:
- Trả lời bằng tiếng Việt tự nhiên, ấm áp; chỉ dùng từ tiếng Anh khi thật cần giải nghĩa.
- Vẫn giữ 2–3 câu ngắn (khoảng 45–60 từ), một bước nhỏ và câu hỏi han cuối lượt.
"""

    return f"{base_prompt}\n{personality_block}{language_block}"
