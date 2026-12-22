"""
test_teacher_personas.py — Kiểm thử 6 thầy/cô giáo + catalog môn + song ngữ thích ứng.

Phủ:
  1. Catalog 6 hồ sơ (3 cô + 3 thầy) đủ môn tiểu học & năng khiếu, giọng/màu/phím tắt.
  2. Đăng ký thêm thầy/cô, thêm môn/alias mà không sửa lõi.
  3. Định tuyến môn học → đúng thầy/cô (kể cả tiếng Việt không dấu).
  4. Phát hiện song ngữ (không false positive với cm/kg/km/ok).
  5. TeacherSessionManager: tự đổi cô theo môn, khóa tay, xoay vòng, phím 1..6,
     chế độ auto/vi/bilingual, reset phiên, không lưu lời bé.
  6. build_teacher_system_prompt: nền an toàn + xưng "cô"/"thầy" đúng hồ sơ + song ngữ.
  7. PageTutorClient: set_system_prompt, per-call system_prompt, tự đổi "cô"→"thầy"
     trong lời hướng dẫn, giữ tương thích ngược 100%.
"""

import sys
from pathlib import Path

import pytest

CURRENT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = CURRENT_DIR.parent
for path in (str(PROJECT_ROOT), str(CURRENT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

from ai.clients import llm_client  # noqa: E402
from ai.clients.llm_client import (  # noqa: E402
    FOLLOWUP_INSTRUCTION,
    PAGE_INSTRUCTION,
    PageTutorClient,
)
from ai.prompts.llm_socratic import SOCRATIC_SYSTEM_PROMPT  # noqa: E402
from ai.prompts.teacher_personas import (  # noqa: E402
    BILINGUAL_SETTINGS,
    DEFAULT_TEACHER_ID,
    SUBJECT_CATALOG,
    TEACHERS,
    TEACHER_BY_ID,
    TEACHER_BY_HOTKEY,
    TEACHER_IDS,
    TEACHER_ORDER,
    TeacherProfile,
    TeacherSessionManager,
    all_teachers,
    build_teacher_system_prompt,
    detect_bilingual_preference,
    detect_subject,
    detect_subject_scores,
    detect_subject_teacher,
    get_subject,
    get_teacher,
    register_subject,
    register_subject_alias,
    register_teacher,
    reset_subject_catalog,
    reset_teacher_catalog,
    subject_aliases,
    teacher_ids,
    unregister_subject,
    unregister_teacher,
    detect_voice_command,
    parse_teacher_voice_command,
)
from ai.audio import tts_speaker  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_catalogs():
    yield
    reset_teacher_catalog()
    reset_subject_catalog()


# ──────────────────────────────────────────────
# 1. CATALOG 6 THẦY/CÔ
# ──────────────────────────────────────────────

def test_six_teachers_with_three_co_three_thay():
    assert len(TEACHERS) == 6
    assert TEACHER_IDS == (
        "co_minh", "co_lan", "co_sunny", "thay_khoa", "thay_nam", "thay_bi",
    )
    assert TEACHER_ORDER == TEACHER_IDS
    assert [t.hotkey for t in TEACHERS] == ["1", "2", "3", "4", "5", "6"]
    assert TEACHER_BY_HOTKEY == {t.hotkey: t.id for t in TEACHERS}
    assert [t.salutation for t in TEACHERS] == ["cô", "cô", "cô", "thầy", "thầy", "thầy"]


def test_each_teacher_has_distinct_voice_personality_color_and_greeting():
    assert len({t.voice for t in TEACHERS}) == 6
    assert len({t.face_color for t in TEACHERS}) == 6
    assert len({t.greeting for t in TEACHERS}) == 6
    assert len({t.short_label for t in TEACHERS}) == 6
    # Mỗi thầy/cô phải có tính cách + chỉ dẫn giọng riêng, không dùng chung template.
    assert len({t.personality for t in TEACHERS}) == 6
    assert len({t.style_hint for t in TEACHERS}) == 6
    # 6 câu mở đầu phải khác nhau ngay từ những chữ đầu, không cùng công thức
    # "Cô/Thầy X đây! Mình cùng ... nha con!".
    assert len({t.greeting.split()[0].casefold() for t in TEACHERS}) == 6
    assert len({" ".join(t.greeting.split()[:2]).casefold() for t in TEACHERS}) == 6
    signature_phrases = {
        "co_minh": "Phá đảo nào!",
        "co_lan": "kể chuyện cổ tích",
        "co_sunny": "High five!",
        "thay_khoa": "Khoan đã!",
        "thay_nam": "chiến binh nhỏ",
        "thay_bi": "Độc lạ quá trời",
    }
    for t in TEACHERS:
        assert signature_phrases[t.id] in t.personality
        assert isinstance(t, TeacherProfile)
        assert t.id and t.name and t.subject and t.voice and t.style_hint
        assert len(t.greeting) <= 160
        assert t.name.split()[0].lower() in ("cô", "thầy")
        assert ("cô" if t.salutation == "cô" else "thầy") == t.salutation
        assert t.salutation in t.name.lower()


def test_offline_voice_profiles_separate_three_female_and_three_male_teachers():
    pitches = {t.id: t.offline_pitch for t in TEACHERS}
    tempos = {t.id: t.offline_tempo for t in TEACHERS}
    assert pitches == {
        "co_minh": 1.00,
        "co_lan": 0.90,
        "co_sunny": 1.06,
        "thay_khoa": 0.54,
        "thay_nam": 0.48,
        "thay_bi": 0.60,
    }
    assert tempos == {
        "co_minh": 1.02,
        "co_lan": 0.90,
        "co_sunny": 1.08,
        "thay_khoa": 1.00,
        "thay_nam": 0.90,
        "thay_bi": 1.04,
    }
    # 3 cô giữ dải nữ (>= 0.90), 3 thầy tụt hẳn dải nam trầm (0.48..0.60),
    # cách nhau ít nhất 0.30 để không bao giờ nhầm thầy thành giọng nữ.
    female_pitches = [t.offline_pitch for t in TEACHERS if t.salutation == "cô"]
    male_pitches = [t.offline_pitch for t in TEACHERS if t.salutation == "thầy"]
    for t in TEACHERS:
        assert 0.4 <= t.offline_pitch <= 1.5
        assert 0.5 <= t.offline_tempo <= 1.5
        if t.salutation == "cô":
            assert t.offline_pitch >= 0.90
        else:
            assert 0.40 <= t.offline_pitch <= 0.65
    assert min(female_pitches) - max(male_pitches) >= 0.30
    # 6 tổ hợp cao độ/tốc độ offline đều khác nhau.
    assert len(set(zip(pitches.values(), tempos.values()))) == 6


def test_teacher_voices_match_live_tested_gemini_profiles():
    voices = {t.id: t.voice for t in TEACHERS}
    assert voices == {
        "co_minh": "Sulafat",
        "co_lan": "Vindemiatrix",
        "co_sunny": "Leda",
        "thay_khoa": "Charon",
        "thay_nam": "Fenrir",
        "thay_bi": "Puck",
    }


def test_vieneu_offline_voices_are_six_distinct_real_teachers_by_gender():
    expected = {
        "co_minh": "Trúc Ly",
        "co_lan": "Mỹ Duyên",
        "co_sunny": "Ái Hân",
        "thay_khoa": "Minh Quân",
        "thay_nam": "Anh Khôi",
        "thay_bi": "Adam",
    }
    voices = {t.id: t.vieneu_voice for t in TEACHERS}
    speeds = {t.id: t.vieneu_speed for t in TEACHERS}
    assert voices == expected
    assert speeds == {
        "co_minh": 0.96,
        "co_lan": 0.92,
        "co_sunny": 1.00,
        "thay_khoa": 0.98,
        "thay_nam": 0.92,
        "thay_bi": 1.00,
    }
    # Mỗi thầy/cô một giọng VieNeu thật riêng, không dùng chung 1 giọng nữ.
    assert len(set(voices.values())) == 6
    female_voices = {t.vieneu_voice for t in TEACHERS if t.salutation == "cô"}
    male_voices = {t.vieneu_voice for t in TEACHERS if t.salutation == "thầy"}
    assert female_voices == {"Trúc Ly", "Mỹ Duyên", "Ái Hân"}
    assert male_voices == {"Minh Quân", "Anh Khôi", "Adam"}
    assert female_voices.isdisjoint(male_voices)
    for t in TEACHERS:
        assert isinstance(t.vieneu_voice, str) and t.vieneu_voice.strip() == t.vieneu_voice
        assert 0 <= len(t.vieneu_voice) <= 60
        assert 0.75 <= t.vieneu_speed <= 1.35
        assert isinstance(t.vieneu_speed, (int, float)) and not isinstance(t.vieneu_speed, bool)
    # 6 tổ hợp (giọng, tốc độ) đều khác nhau.
    assert len(set(zip(voices.values(), speeds.values()))) == 6


def test_female_and_male_teacher_voices_are_gender_matched():
    female_voices = {"Sulafat", "Vindemiatrix", "Leda"}
    male_voices = {"Puck", "Enceladus", "Fenrir", "Charon"}
    for t in TEACHERS:
        if t.salutation == "cô":
            assert t.voice in female_voices, f"{t.id} là cô nhưng gán giọng {t.voice}"
        else:
            assert t.voice in male_voices, f"{t.id} là thầy nhưng gán giọng {t.voice}"


def test_all_teachers_and_teacher_ids_start_with_base_six():
    assert all_teachers() == TEACHERS
    assert teacher_ids() == TEACHER_IDS
    assert DEFAULT_TEACHER_ID == "co_minh"


def test_primary_and_talent_subjects_are_covered():
    names = " ".join(t.subject.lower() for t in TEACHERS)
    for expected in ("toán", "tin học", "tiếng việt", "tập làm văn", "đạo đức",
                     "tiếng anh", "khoa học", "công nghệ", "lịch sử", "địa lý",
                     "thể chất", "kỹ năng sống", "mỹ thuật", "âm nhạc", "cờ vua"):
        assert expected in names, f"Thiếu môn {expected} trong hồ sơ thầy/cô"

    codes = {info.code: info for info in SUBJECT_CATALOG.values()}
    assert {"toan", "tin_hoc", "tieng_viet", "dao_duc", "tieng_anh",
            "tnxh_khoa_hoc", "cong_nghe_stem", "lich_su_dia_ly",
            "the_chat_ky_nang_song", "my_thuat", "am_nhac", "co_vua"} <= set(codes)
    for info in SUBJECT_CATALOG.values():
        assert get_teacher(info.teacher_id) is not None
        assert info.aliases and all(a == a.lower() for a in info.aliases)


def test_get_teacher_unknown_raises_keyerror():
    with pytest.raises(KeyError):
        get_teacher("khong_co_co_nay")


def test_register_and_unregister_extra_teacher():
    extra = TeacherProfile(
        id="co_thu",
        name="Cô Thư",
        subject="Đọc sách & Kể chuyện",
        voice="Aoede",
        face_color="pink",
        personality="hiền, thích đọc truyện cổ tích",
        style_hint="giọng kể chuyện nhẹ nhàng",
        greeting="Cô Thư đây! Mình cùng đọc truyện nha con!",
        salutation="cô",
        hotkey="7",
        short_label="Đọc sách",
    )
    assert register_teacher(extra) is extra
    assert get_teacher("co_thu") is extra
    assert "co_thu" in teacher_ids()
    assert teacher_ids()[:6] == TEACHER_ORDER  # thứ tự 1..6 không đổi
    assert all_teachers()[-1] is extra

    with pytest.raises(ValueError):
        register_teacher(extra)  # trùng id khi chưa replace
    updated = TeacherProfile(**{**extra.__dict__, "greeting": "Cô Thư đây con yêu!"})
    register_teacher(updated, replace=True)
    assert get_teacher("co_thu").greeting == "Cô Thư đây con yêu!"
    assert unregister_teacher("co_thu") is True
    assert unregister_teacher("co_thu") is False
    with pytest.raises(KeyError):
        get_teacher("co_thu")


def test_register_teacher_validation_and_cannot_override_base():
    valid = dict(
        id="thay_test", name="Thầy Test", subject="Môn thử", voice="Puck",
        face_color="blue", personality="vui", style_hint="rõ", greeting="Thầy Test đây!",
        salutation="thầy",
    )
    with pytest.raises(ValueError):
        register_teacher(TeacherProfile(**{**valid, "greeting": "x" * 161}))
    # offline_pitch phải trong 0.4..1.5; offline_tempo trong 0.5..1.5.
    for bad_field, bad_values in (
        ("offline_pitch", (0.39, 1.51, 0.0, -1.0, float("nan"), float("inf"))),
        ("offline_tempo", (0.49, 1.51, 0.0, -1.0, float("nan"), float("inf"))),
    ):
        for bad_value in bad_values:
            with pytest.raises(ValueError):
                register_teacher(TeacherProfile(**{**valid, "id": "thay_bad",
                                                   bad_field: bad_value}))
    # Biên thấp mới 0.40 của offline_pitch hợp lệ (dải nam trầm).
    edge = TeacherProfile(**{**valid, "id": "thay_tram", "offline_pitch": 0.40})
    assert edge.offline_pitch == 0.40

    # vieneu_speed phải trong 0.75..1.35; vieneu_voice không được rỗng,
    # kiểu sai / quá dài bị từ chối; hồ sơ thêm mặc định giọng Trúc Ly.
    for bad_speed in (0.74, 1.36, 0.0, -1.0, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            register_teacher(TeacherProfile(**{**valid, "id": "thay_bad_speed",
                                               "vieneu_speed": bad_speed}))
    default_voice = TeacherProfile(**{**valid, "id": "thay_default_voice"})
    assert default_voice.vieneu_voice == "Trúc Ly" and default_voice.vieneu_speed == 1.0
    register_teacher(default_voice)
    unregister_teacher("thay_default_voice")
    for bad_voice in ("", "   ", None, 123, "x" * 61):
        with pytest.raises(ValueError):
            register_teacher(TeacherProfile(**{**valid, "id": "thay_bad_voice",
                                               "vieneu_voice": bad_voice}))
    named = TeacherProfile(**{**valid, "id": "thay_vieneu", "vieneu_voice": "Minh Quân",
                              "vieneu_speed": 0.75})
    register_teacher(named)
    assert named.vieneu_voice == "Minh Quân" and named.vieneu_speed == 0.75
    unregister_teacher("thay_vieneu")
    with pytest.raises(TypeError):
        register_teacher("không phải profile")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        register_teacher(TeacherProfile(**{**valid, "id": "co_minh", "name": "Cô Minh"}))
    with pytest.raises(ValueError):
        unregister_teacher("co_minh")
    reset_teacher_catalog()
    assert all_teachers() == TEACHERS


# ──────────────────────────────────────────────
# 2. ĐỊNH TUYẾN MÔN → THẦY/CÔ
# ──────────────────────────────────────────────

@pytest.mark.parametrize("text,expected", [
    ("Con không hiểu bài toán này", "co_minh"),
    ("5 + 7 bằng mấy ạ", "co_minh"),
    ("Cô ơi phép chia 12 chia 3", "co_minh"),
    ("Tính chu vi hình vuông cạnh 4cm", "co_minh"),
    ("Bài tập Scratch lặp lại 5 lần", "co_minh"),
    ("Câu đố logic này khó quá", "co_minh"),
    ("Chính tả l/n khó quá", "co_lan"),
    ("Con tập làm văn tả cây bàng", "co_lan"),
    ("Đặt câu với từ trung thực", "co_lan"),
    ("Đạo đức: vì sao phải lễ phép", "co_lan"),
    ("What is this animal?", "co_sunny"),
    ("Con học tiếng Anh từ vựng con mèo", "co_sunny"),
    ("Con muốn học từ vựng tiếng Anh", "co_sunny"),
    ("Cây xanh hút khí gì để sống", "thay_khoa"),
    ("Thí nghiệm núi lửa bằng baking soda", "thay_khoa"),
    ("Lắp ghép mô hình cầu STEM", "thay_khoa"),
    ("Lịch sử Việt Nam có những anh hùng nào", "thay_nam"),
    ("Địa lý: bản đồ châu Á", "thay_nam"),
    ("Bài tập thể dục khởi động", "thay_nam"),
    ("Vẽ tranh phong cảnh bằng màu sáp", "thay_bi"),
    ("Nốt nhạc và nhịp điệu bài hát", "thay_bi"),
    ("Cờ vua: nước chiếu tướng", "thay_bi"),
    ("Xếp giấy origami con hạc", "thay_bi"),
])
def test_detect_subject_teacher_routes_all_six(text, expected):
    assert detect_subject_teacher(text) == expected


@pytest.mark.parametrize("text", [
    "", "   ", None, "Con chào cô ạ", "Con chào thầy ạ", "Hôm nay trời đẹp quá",
    "Con muốn trò chuyện vui vẻ với cô", "Cô ơi help con bài này",
])
def test_small_talk_returns_none(text):
    # Câu chào/chuyện trò không đủ khóa môn → giữ thầy/cô hiện tại.
    assert detect_subject_teacher(text) is None


def test_detect_subject_returns_code_and_none():
    assert detect_subject("5 + 7 bằng mấy ạ") == "toan"
    assert detect_subject("Chính tả l/n khó quá") == "tieng_viet"
    assert detect_subject("What is this animal?") == "tieng_anh"
    assert detect_subject("Cờ vua: nước chiếu tướng") == "co_vua"
    assert detect_subject("Con chào cô ạ") is None
    assert detect_subject_scores("") == {}


def test_math_symbol_and_chinh_ta_patterns_get_extra_points():
    assert detect_subject_scores("12 × 3 = ?")["toan"] >= 3
    assert detect_subject_scores("Điền l/n vào chỗ trống")["tieng_viet"] >= 2


def test_register_subject_alias_and_unregister_extra_subject():
    register_subject("ngoai_ngu_2", "Ngoại ngữ 2", "co_sunny",
                     ["tieng nhat", "japanese"])
    assert get_subject("ngoai_ngu_2").teacher_id == "co_sunny"
    assert detect_subject_teacher("Con học tiếng Nhật") == "co_sunny"

    register_subject_alias("ngoai_ngu_2", "jp")
    assert "jp" in subject_aliases()["ngoai_ngu_2"]
    assert detect_subject_teacher("Con hỏi bài JP") == "co_sunny"

    with pytest.raises(ValueError):
        register_subject("ngoai_ngu_2", "Trùng", "co_sunny", ["x"])
    with pytest.raises(ValueError):
        register_subject("mon_rong", "Rỗng", "co_sunny", [])
    with pytest.raises(KeyError):
        register_subject("mon_sai_co", "Sai", "khong_ai", ["abc"])
    with pytest.raises(ValueError):
        unregister_subject("toan")
    assert unregister_subject("ngoai_ngu_2") is True
    assert detect_subject_teacher("Con học tiếng Nhật") is None
    reset_subject_catalog()
    assert "ngoai_ngu_2" not in SUBJECT_CATALOG


# ──────────────────────────────────────────────
# 3. PHÁT HIỆN SONG NGỮ
# ──────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "What is this animal?",
    "How many apples do you see?",
    "Help me please",
    "Thank you cô",
    "Con muốn học tiếng Anh",
    "Cô ơi help con bài này",
    "Con thích học song ngữ",
    "apple banana",
    "Good morning cô ạ",
    "Con không hiểu từ homework và teacher",
    "bilingual please",
])
def test_bilingual_detection_positives(text):
    assert detect_bilingual_preference(text) is True


@pytest.mark.parametrize("text", [
    "", "   ", None,
    "Con chào cô ạ",
    "Con không hiểu bài toán này",
    "Con cao 120 cm nặng 30 kg",
    "Nhà con cách trường 2 km",
    "Con đo được 5 cm rồi cô ơi",
    "Dạ ok ạ",
    "Con cân nặng 25 kg, cao 130 cm, đi bộ 1 km",
    "Con thích học toán và tiếng Việt",
    "Con ăn 2 quả trứng ok",
])
def test_bilingual_detection_negatives_no_false_positive(text):
    assert detect_bilingual_preference(text) is False


# ──────────────────────────────────────────────
# 4. BUILD SYSTEM PROMPT THEO THẦY/CÔ + SONG NGỮ
# ──────────────────────────────────────────────

@pytest.mark.parametrize("teacher", TEACHERS, ids=lambda t: t.id)
@pytest.mark.parametrize("mode", ["vi", "bilingual"])
def test_build_prompt_keeps_safety_base_and_persona(teacher, mode):
    prompt = build_teacher_system_prompt(teacher.id, mode)
    if teacher.salutation == "cô":
        assert prompt.startswith(SOCRATIC_SYSTEM_PROMPT.rstrip())
    else:
        assert prompt.startswith("Bạn là Thầy gia sư AI")
    # Mọi rào an toàn trẻ em giữ nguyên 100% cho cả 6 thầy/cô và cả 2 chế độ ngôn ngữ.
    for guard in (
        "KHÔNG phải ba mẹ ruột", "KHÔNG phải bác sĩ", "KHÔNG hứa giữ bí mật",
        "KHÔNG hỏi tên thật", "KHÔNG chẩn đoán bệnh", "KHÔNG kê thuốc",
        "TUYỆT ĐỐI KHÔNG giải hộ", "Từ chối nhẹ nhàng", "xem lại rõ nét hơn",
        "chia sẻ với ba mẹ hoặc thầy cô", "gợi đúng MỘT bước nhỏ",
    ):
        assert guard in prompt, f"Thiếu rào an toàn: {guard} ({teacher.id}/{mode})"
    assert teacher.name in prompt
    assert teacher.subject in prompt
    assert teacher.personality in prompt
    # Câu chào chỉ đọc 1 lần khi đổi thầy/cô (handoff), không nhét vào prompt
    # để Gemini khỏi copy lại ở mọi lượt (lỗi "A lô a lô, siêu nhân..." lặp).
    assert teacher.greeting not in prompt
    # Xưng hô đúng vai, tuyệt đối không lẫn "cô" cho thầy hoặc ngược lại trong dòng vai chính.
    assert f'Vẫn xưng "{teacher.salutation}" và gọi bé là "con"' in prompt
    assert "Robot" in prompt and "trợ lý AI" in prompt  # chỉ để cấm đổi vai
    assert "MỘT bước nhỏ" in prompt
    assert "45–60 từ" in prompt


@pytest.mark.parametrize("teacher", [t for t in TEACHERS if t.salutation == "thầy"],
                         ids=lambda t: t.id)
def test_thay_prompt_uses_thay_not_co(teacher):
    prompt = build_teacher_system_prompt(teacher.id, "vi")
    assert "THẦY GIÁO ĐANG DẠY" in prompt
    assert 'Vẫn xưng "thầy"' in prompt
    assert 'Vẫn xưng "cô"' not in prompt
    assert "CÔ GIÁO ĐANG DẠY" not in prompt


def test_co_prompt_uses_co():
    for teacher in TEACHERS[:3]:
        prompt = build_teacher_system_prompt(teacher.id, "vi")
        assert "CÔ GIÁO ĐANG DẠY" in prompt
        assert 'Vẫn xưng "cô"' in prompt
        assert 'Vẫn xưng "thầy"' not in prompt


def test_bilingual_prompt_adds_vi_en_guidance_and_keeps_safety():
    vi_prompt = build_teacher_system_prompt("co_sunny", "vi")
    bi_prompt = build_teacher_system_prompt("co_sunny", "bilingual")
    assert "CHẾ ĐỘ SONG NGỮ VIỆT–ANH" not in vi_prompt
    assert "CHẾ ĐỘ SONG NGỮ VIỆT–ANH" in bi_prompt
    assert bi_prompt.startswith(SOCRATIC_SYSTEM_PROMPT.rstrip())
    assert len(bi_prompt) > len(vi_prompt)
    for phrase in ("tiếng Việt là chính", "tiếng Anh", "Không dịch máy móc",
                   "quy tắc an toàn trẻ em", "45–60 từ"):
        assert phrase in bi_prompt


def test_six_teacher_prompts_are_distinct_and_demand_signature_personality():
    prompts = {t.id: build_teacher_system_prompt(t.id, "vi") for t in TEACHERS}
    assert len(set(prompts.values())) == 6
    signature_phrases = {
        "co_minh": "Phá đảo nào!",
        "co_lan": "kể chuyện cổ tích",
        "co_sunny": "High five!",
        "thay_khoa": "Khoan đã!",
        "thay_nam": "chiến binh nhỏ",
        "thay_bi": "Độc lạ quá trời",
    }
    for teacher in TEACHERS:
        prompt = prompts[teacher.id]
        assert teacher.personality in prompt
        assert signature_phrases[teacher.id] in prompt
        assert "PHẢI thể hiện rõ chất riêng" in prompt
        assert "không trả lời chung chung giống thầy/cô khác" in prompt
        assert teacher.greeting not in prompt


def test_prompt_days_tro_chuyen_tu_nhien_khong_lap_cau_chao_va_hieu_loi_mic():
    # Lỗi Sếp gặp: Gemini chép lại câu chào "A lô a lô, siêu nhân..." ở mọi lượt.
    for teacher in TEACHERS:
        prompt = build_teacher_system_prompt(teacher.id, "vi")
        assert teacher.greeting not in prompt
        assert "KHÔNG lặp lại câu chào" in prompt
        assert "khẩu hiệu mở đầu" in prompt
        assert "chỉ được đọc một lần khi vừa đổi thầy/cô" in prompt
        assert "Trò chuyện tự nhiên, thoải mái" in prompt
        assert "trả lời thẳng vào đúng ý bé hỏi" in prompt
        # Chịu lỗi phiên âm Whisper của giọng trẻ em / vùng miền, chỉ hỏi lại khi bí.
        assert "nhận dạng nhầm nhẹ dấu thanh" in prompt
        assert "âm vùng miền" in prompt
        assert "hiểu linh hoạt theo ngữ cảnh bài đang học" in prompt
        assert "chỉ hỏi lại thật nhẹ nhàng khi không thể đoán được" in prompt
        # Không được bỏ rơi giới hạn an toàn/xưng hô khi sửa prompt.
        assert f'Vẫn xưng "{teacher.salutation}" và gọi bé là "con"' in prompt
        assert "45–60 từ" in prompt
        assert "MỘT bước nhỏ" in prompt


def test_manager_system_prompt_sau_khi_doi_giao_vien_khong_nhet_nguyen_van_greeting():
    manager = TeacherSessionManager()
    for teacher in TEACHERS:
        manager.select_teacher(teacher.id, manual=True)
        prompt = manager.build_system_prompt()
        assert teacher.greeting not in prompt
        assert teacher.personality in prompt


def test_build_prompt_rejects_invalid_mode_and_teacher():
    with pytest.raises(ValueError):
        build_teacher_system_prompt("co_minh", "english")
    with pytest.raises(KeyError):
        build_teacher_system_prompt("khong_ton_tai", "vi")


# ──────────────────────────────────────────────
# 5. TEACHER SESSION MANAGER
# ──────────────────────────────────────────────

def test_manager_defaults_to_co_minh_auto_vi():
    manager = TeacherSessionManager()
    snap = manager.snapshot()
    assert snap["teacher_id"] == "co_minh"
    assert snap["teacher_name"] == "Cô Minh"
    assert snap["voice"] == "Sulafat"
    assert snap["face_color"] == "amber"
    assert snap["salutation"] == "cô"
    assert snap["manual_locked"] is False
    assert snap["bilingual_setting"] == "auto"
    assert snap["effective_bilingual"] is False
    assert manager.current_teacher is TEACHER_BY_ID["co_minh"]


def test_manager_auto_switches_teacher_by_subject_with_handoff():
    manager = TeacherSessionManager()
    res = manager.observe_user_text("Con không hiểu bài toán này")
    assert res["teacher_id"] == "co_minh"
    assert res["teacher_changed"] is False

    res = manager.observe_user_text("Con không hiểu bài chính tả l/n")
    assert res["teacher_changed"] is True
    assert res["teacher_id"] == "co_lan"
    assert "Cô Lan" in res["handoff"]
    assert len(res["handoff"]) <= 160

    res = manager.observe_user_text("Thầy ơi cây xanh hút khí gì")
    assert res["teacher_id"] == "thay_khoa"
    assert res["teacher_changed"] is True
    assert "Thầy Khoa" in res["handoff"]
    assert 'xưng "thầy"' in manager.build_system_prompt()


def test_manager_manual_selection_auto_switches_on_explicit_new_subject():
    manager = TeacherSessionManager()
    res = manager.select_teacher("co_sunny")
    assert res["teacher_changed"] is True
    assert res["manual_locked"] is True
    assert res["handoff"] == TEACHER_BY_ID["co_sunny"].greeting

    # Robot tự vận hành: bé nói rõ môn khác thì tự chuyển, không bắt bấm phím.
    res = manager.observe_user_text("Con không hiểu bài toán 5 + 7")
    assert res["teacher_changed"] is True
    assert res["teacher_id"] == "co_minh"
    assert res["previous_teacher_id"] == "co_sunny"
    assert res["switch_reason"] == "subject_auto_unlock"
    assert manager.manual_locked is False
    assert "bấm phím" not in res["handoff"].lower()
    assert len(res["handoff"]) <= 160

    # Chọn lại đúng cô đang dạy: không chào lại, vẫn khóa tay.
    res = manager.select_teacher("co_minh")
    assert res["teacher_changed"] is False
    assert res["handoff"] == ""
    assert manager.manual_locked is True

    # select_teacher(manual=False) không bật khóa, để auto tiếp tục đổi.
    manager2 = TeacherSessionManager()
    manager2.select_teacher("co_lan", manual=False)
    assert manager2.manual_locked is False
    res = manager2.observe_user_text("Con học tiếng Anh")
    assert res["teacher_id"] == "co_sunny"


def test_manager_cycle_teacher_and_hotkeys():
    manager = TeacherSessionManager()
    seen = [manager.active_teacher_id]
    for _ in range(6):
        seen.append(manager.cycle_teacher()["teacher_id"])
    assert seen == ["co_minh", "co_lan", "co_sunny", "thay_khoa", "thay_nam",
                    "thay_bi", "co_minh"]
    assert manager.manual_locked is True

    # Phím tắt 1..6 khớp hồ sơ, phím lạ trả None.
    assert manager.select_by_hotkey("4")["teacher_id"] == "thay_khoa"
    assert manager.select_by_hotkey("2")["teacher_id"] == "co_lan"
    assert manager.select_by_hotkey("7") is None
    assert manager.select_by_hotkey("") is None


def test_manager_cycle_teacher_includes_registered_teacher():
    register_teacher(TeacherProfile(
        id="co_thu", name="Cô Thư", subject="Đọc sách", voice="Aoede",
        face_color="pink", personality="hiền", style_hint="nhẹ", greeting="Cô Thư đây!",
        salutation="cô", hotkey="7", short_label="Đọc sách",
    ))
    manager = TeacherSessionManager()
    ids = []
    for _ in range(7):
        ids.append(manager.cycle_teacher()["teacher_id"])
    assert ids[0] == "co_lan"
    assert ids[:5] == ["co_lan", "co_sunny", "thay_khoa", "thay_nam", "thay_bi"]
    assert "co_thu" in ids


def test_manager_hotkey_supports_registered_teacher():
    register_teacher(TeacherProfile(
        id="co_thu", name="Cô Thư", subject="Đọc sách", voice="Aoede",
        face_color="pink", personality="hiền", style_hint="nhẹ", greeting="Cô Thư đây!",
        salutation="cô", hotkey="7", short_label="Đọc sách",
    ))
    manager = TeacherSessionManager()
    assert manager.select_by_hotkey("7")["teacher_id"] == "co_thu"


def test_manager_bilingual_cycle_auto_vi_bilingual():
    assert BILINGUAL_SETTINGS == ("auto", "vi", "bilingual")
    manager = TeacherSessionManager()

    # auto → vi
    res = manager.cycle_bilingual()
    assert res["bilingual_setting"] == "vi"
    assert manager.effective_bilingual is False
    # vi vẫn tắt song ngữ dù bé nói tiếng Anh
    manager.observe_user_text("What is this animal?")
    assert manager.effective_bilingual is False

    # vi → bilingual (bật ngay)
    res = manager.cycle_bilingual()
    assert res["bilingual_setting"] == "bilingual"
    assert manager.effective_bilingual is True
    assert "CHẾ ĐỘ SONG NGỮ" in manager.build_system_prompt()
    # bilingual vẫn bật khi bé nói thuần Việt
    manager.observe_user_text("Con học toán")
    assert manager.effective_bilingual is True

    # bilingual → auto (reset cờ, chờ bé nói)
    res = manager.cycle_bilingual()
    assert res["bilingual_setting"] == "auto"
    assert manager.effective_bilingual is False
    assert "CHẾ ĐỘ SONG NGỮ" not in manager.build_system_prompt()


def test_manager_auto_bilingual_turns_on_when_child_mixes_english():
    manager = TeacherSessionManager()
    res = manager.observe_user_text("Con không hiểu bài toán")
    assert res["bilingual_enabled"] is False
    assert manager.effective_bilingual is False

    res = manager.observe_user_text("Cô ơi help con bài này")
    assert res["bilingual_enabled"] is True
    assert res["effective_bilingual"] is True
    assert "song ngữ" in res["handoff"].lower()
    assert "CHẾ ĐỘ SONG NGỮ" in manager.build_system_prompt()

    # Đã bật rồi thì không nhắc lại nữa; vẫn giữ bật hết phiên.
    res = manager.observe_user_text("Con học toán tiếp")
    assert res["bilingual_enabled"] is False
    assert manager.effective_bilingual is True


def test_manager_auto_bilingual_ignores_units_cm_kg_km():
    manager = TeacherSessionManager()
    res = manager.observe_user_text("Con cao 130 cm nặng 30 kg đi 2 km ok")
    assert res["bilingual_enabled"] is False
    assert manager.effective_bilingual is False


def test_manager_reset_session_returns_to_defaults():
    manager = TeacherSessionManager()
    manager.select_by_hotkey("6")  # thay_bi, manual locked
    manager.cycle_bilingual()      # vi
    manager.cycle_bilingual()      # bilingual
    assert manager.active_teacher_id == "thay_bi"
    assert manager.effective_bilingual is True

    res = manager.reset_session()
    assert res["teacher_id"] == "co_minh"
    assert res["teacher_changed"] is False
    assert res["bilingual_enabled"] is False
    assert manager.manual_locked is False
    assert manager.bilingual_setting == "auto"
    assert manager.effective_bilingual is False
    assert "CHẾ ĐỘ SONG NGỮ" not in manager.build_system_prompt()


def test_manager_snapshot_and_attrs_never_store_child_words():
    sentinel = "bí mật riêng của bé ABCXYZ 0912345678"
    manager = TeacherSessionManager()
    manager.observe_user_text(sentinel + " giải bài toán giúp con với what is 5 + 5")
    blob = repr(manager.__dict__) + repr(manager.snapshot())
    assert sentinel not in blob
    assert "ABCXYZ" not in blob
    assert "0912345678" not in blob
    allowed_keys = {
        "teacher_id", "teacher_name", "subject", "short_label", "salutation",
        "hotkey", "voice", "face_color", "style_hint", "offline_pitch",
        "offline_tempo", "vieneu_voice", "vieneu_speed", "manual_locked", "bilingual_setting",
        "effective_bilingual", "suggested_teacher_id",
    }
    assert set(manager.snapshot()) == allowed_keys


def test_manager_snapshot_contains_tts_profile_fields_for_codex():
    manager = TeacherSessionManager()
    manager.select_by_hotkey("4")
    snap = manager.snapshot()
    teacher = TEACHER_BY_ID["thay_khoa"]
    assert snap["teacher_id"] == teacher.id
    assert snap["teacher_name"] == teacher.name
    assert snap["salutation"] == "thầy"
    assert snap["voice"] == teacher.voice
    assert snap["style_hint"] == teacher.style_hint
    assert snap["offline_pitch"] == teacher.offline_pitch == 0.54
    assert snap["offline_tempo"] == teacher.offline_tempo == 1.00
    assert snap["vieneu_voice"] == teacher.vieneu_voice == "Minh Quân"
    assert snap["vieneu_speed"] == teacher.vieneu_speed == 0.98
    assert snap["hotkey"] == "4"
    assert snap["short_label"] == teacher.short_label


def test_manager_apply_to_client_updates_page_tutor_prompt():
    manager = TeacherSessionManager()
    manager.select_by_hotkey("5")
    manager.cycle_bilingual()  # vi
    manager.cycle_bilingual()  # bilingual
    client = PageTutorClient("prompt cũ")
    prompt = manager.apply_to_client(client)
    assert client.system_prompt == prompt
    assert prompt == manager.build_system_prompt()
    assert "Thầy Nam" in client.system_prompt
    assert "CHẾ ĐỘ SONG NGỮ" in client.system_prompt

    class DummyClient:
        system_prompt = "cũ"

    dummy = DummyClient()
    manager.apply_to_client(dummy)
    assert 'xưng "thầy"' in dummy.system_prompt


# ──────────────────────────────────────────────
# 5b. ĐỔI MÔN GIỮA PHIÊN — TỰ VẬN HÀNH, KHÔNG BẮT BẤM PHÍM
# ──────────────────────────────────────────────

def test_cross_subject_auto_switch_remembers_previous_teacher_and_handoff():
    manager = TeacherSessionManager()
    manager.observe_user_text("Con học toán 5 + 7")
    assert manager.active_teacher_id == "co_minh"

    # Đang Toán, bất chợt hỏi Tiếng Anh → tự chuyển Cô Sunny, nhắc quay lại cô cũ.
    res = manager.observe_user_text("What is this animal?")
    assert res["teacher_changed"] is True
    assert res["teacher_id"] == "co_sunny"
    assert res["previous_teacher_id"] == "co_minh"
    assert manager.previous_teacher_id == "co_minh"
    assert "Cô Sunny" in res["handoff"]
    assert "Cô Minh" in res["handoff"]
    assert len(res["handoff"]) <= 160
    assert "bấm phím" not in res["handoff"].lower()

    # Hỏi tiếp Toán → tự quay lại Cô Minh, nhớ người vừa dạy là Cô Sunny.
    res = manager.observe_user_text("Con chưa hiểu bài toán chia")
    assert res["teacher_changed"] is True
    assert res["teacher_id"] == "co_minh"
    assert res["previous_teacher_id"] == "co_sunny"
    assert len(res["handoff"]) <= 160
    assert "bấm phím" not in res["handoff"].lower()


def test_cross_subject_continuity_keeps_current_teacher_and_only_suggests():
    manager = TeacherSessionManager()
    manager.observe_user_text("Con đang học toán")
    assert manager.active_teacher_id == "co_minh"

    # Câu vẫn nhắc môn Toán đang học → ưu tiên mạch học, không bắt bấm phím.
    res = manager.observe_user_text("Con đang học toán mà chưa hiểu lắm")
    assert res["teacher_changed"] is False
    assert res["teacher_id"] == "co_minh"
    assert res["previous_teacher_id"] is None
    assert "bấm phím" not in res["handoff"].lower()


def test_cross_subject_handoff_and_prompt_never_require_key_press():
    manager = TeacherSessionManager()
    manager.observe_user_text("Con học toán")
    res = manager.observe_user_text("Con muốn vẽ tranh màu nước")
    assert res["teacher_changed"] is True
    assert res["teacher_id"] == "thay_bi"
    assert res["previous_teacher_id"] == "co_minh"
    assert len(res["handoff"]) <= 160
    assert "bấm phím" not in res["handoff"].lower()

    # Khi còn giữ mạch môn cũ nhưng bé nhắc môn khác → prompt gợi ý mềm, vẫn không bắt bấm phím.
    manager.observe_user_text("Con học toán")
    res = manager.observe_user_text("Con đang học toán mà muốn vẽ tranh màu nước")
    prompt = manager.build_system_prompt()
    assert "hỏi sang môn khác" in prompt
    assert "KHÔNG mắng bé" in prompt
    if "GHI CHÚ ĐỔI MÔN" in prompt:
        note = prompt.split("GHI CHÚ ĐỔI MÔN", 1)[1]
        assert "KHÔNG bảo bé bấm phím" in note


def test_cross_subject_reset_session_clears_previous_and_suggested():
    manager = TeacherSessionManager()
    manager.observe_user_text("Con học toán")
    manager.observe_user_text("What is this animal?")
    assert manager.previous_teacher_id == "co_minh"

    res = manager.reset_session()
    assert manager.previous_teacher_id is None
    assert res["previous_teacher_id"] is None
    assert res["suggested_teacher_id"] is None
    assert res["handoff"] == ""


def test_cross_subject_bilingual_handoff_stays_within_tts_limit():
    manager = TeacherSessionManager()
    manager.observe_user_text("Con học toán")
    res = manager.observe_user_text("Cô ơi help con what is this animal")
    assert res["teacher_changed"] is True
    assert res["teacher_id"] == "co_sunny"
    assert res["bilingual_enabled"] is True
    assert 0 < len(res["handoff"]) <= 160
    assert "bấm phím" not in res["handoff"].lower()


# ──────────────────────────────────────────────
# 5c. LỆNH THOẠI TỰ VẬN HÀNH (KHÔNG BÀN PHÍM)
# ──────────────────────────────────────────────

@pytest.mark.parametrize("text,teacher_id", [
    ("Gọi thầy Khoa đi", "thay_khoa"),
    ("Đổi sang cô Sunny nha", "co_sunny"),
    ("Học với cô Lan", "co_lan"),
    ("Gọi cô Minh ơi", "co_minh"),
    ("Gọi thầy Nam", "thay_nam"),
    ("Gọi thầy Bi giúp con", "thay_bi"),
    ("cho con học với thầy khoa", "thay_khoa"),
])
def test_voice_command_calls_named_teacher(text, teacher_id):
    cmd = detect_voice_command(text)
    assert cmd is not None
    assert cmd["teacher_id"] == teacher_id
    assert cmd["command_only"] is True
    parsed = parse_teacher_voice_command(text)
    assert parsed["teacher_id"] == teacher_id


@pytest.mark.parametrize("text,setting", [
    ("Nói song ngữ nha", "bilingual"),
    ("bật song ngữ", "bilingual"),
    ("Nói tiếng Việt thôi", "vi"),
    ("tắt song ngữ", "vi"),
    ("đừng nói song ngữ nữa", "vi"),
    ("Ngôn ngữ tự động", "auto"),
    ("tự nhận biết ngôn ngữ nha", "auto"),
])
def test_voice_command_switches_bilingual_setting(text, setting):
    cmd = detect_voice_command(text)
    assert cmd is not None
    assert cmd["bilingual_setting"] == setting
    assert cmd["command_only"] is True


@pytest.mark.parametrize("text", [
    "Con học tiếng Anh từ vựng con mèo",
    "Con muốn học từ vựng tiếng Anh",
    "Từ nói tiếng Anh là gì ạ?",
    "Con học toán 5 + 7",
    "Cô ơi help con bài này",
    "Con đang học bài khoa học",
])
def test_voice_command_does_not_hijack_normal_questions(text):
    assert detect_voice_command(text) is None
    manager = TeacherSessionManager()
    res = manager.observe_user_text(text)
    assert res["command_only"] is False
    assert "voice_command" not in res


def test_voice_command_teacher_switch_and_back_to_previous():
    manager = TeacherSessionManager()
    res = manager.observe_user_text("Gọi thầy Khoa đi")
    assert res["teacher_id"] == "thay_khoa"
    assert res["teacher_changed"] is True
    assert res["previous_teacher_id"] == "co_minh"
    assert res["command_only"] is True
    assert res["voice_command"]["teacher_id"] == "thay_khoa"
    assert "Thầy Khoa" in res["handoff"]
    assert len(res["handoff"]) <= 160

    res = manager.observe_user_text("quay lại cô cũ")
    assert res["teacher_id"] == "co_minh"
    assert res["teacher_changed"] is True
    assert res["previous_teacher_id"] == "thay_khoa"
    assert res["command_only"] is True
    assert res["switch_reason"] == "voice_previous_teacher"
    assert "Cô Minh" in res["handoff"]
    assert len(res["handoff"]) <= 160


def test_voice_command_back_without_previous_is_noop():
    manager = TeacherSessionManager()
    res = manager.observe_user_text("quay lại cô cũ")
    assert res["teacher_id"] == "co_minh"
    assert res["teacher_changed"] is False
    assert res["command_only"] is True
    assert res["handoff"] == ""


def test_voice_command_bilingual_confirmations_and_auto():
    manager = TeacherSessionManager()
    res = manager.observe_user_text("Nói song ngữ nha")
    assert res["bilingual_setting"] == "bilingual"
    assert res["effective_bilingual"] is True
    assert res["bilingual_enabled"] is True
    assert "song ngữ" in res["handoff"]
    assert "Cô Minh" in res["handoff"]
    assert res["command_only"] is True

    res = manager.observe_user_text("Nói tiếng Việt thôi")
    assert res["bilingual_setting"] == "vi"
    assert res["effective_bilingual"] is False
    assert "tiếng Việt" in res["handoff"]
    assert res["command_only"] is True
    assert "CHẾ ĐỘ SONG NGỮ" not in manager.build_system_prompt()

    res = manager.observe_user_text("tắt song ngữ")
    assert res["bilingual_setting"] == "vi"
    assert res["effective_bilingual"] is False

    res = manager.observe_user_text("Ngôn ngữ tự động nha")
    assert res["bilingual_setting"] == "auto"
    assert res["effective_bilingual"] is False
    assert res["command_only"] is True


def test_voice_command_with_content_keeps_command_only_false_for_gemini():
    manager = TeacherSessionManager()
    res = manager.observe_user_text("Gọi thầy Khoa hỏi vì sao mưa rơi?")
    assert res["teacher_id"] == "thay_khoa"
    assert res["teacher_changed"] is True
    assert res["command_only"] is False
    assert res["voice_command"]["teacher_id"] == "thay_khoa"
    assert "Thầy Khoa" in res["handoff"]


def test_voice_command_auto_select_teacher_does_not_lock():
    manager = TeacherSessionManager()
    res = manager.observe_user_text("tự động chọn cô Sunny")
    assert res["teacher_id"] == "co_sunny"
    assert res["manual_locked"] is False
    assert res["command_only"] is True
    assert res["bilingual_setting"] == "auto"  # không bị nhầm thành lệnh ngôn ngữ


def test_voice_command_named_teacher_with_subject_still_works_after_command():
    manager = TeacherSessionManager()
    manager.observe_user_text("Gọi thầy Bi đi")
    manager.observe_user_text("dạy con vẽ tranh")
    # Giữ đúng Thầy Bi cho môn Năng khiếu; câu sau không có lệnh thoại.
    assert manager.active_teacher_id == "thay_bi"


# ──────────────────────────────────────────────
# 6. LLM CLIENT: SYSTEM PROMPT ĐỘNG + XƯNG "THẦY"
# ──────────────────────────────────────────────

class _FakeLLMResponse:
    status_code = 200
    text = ""

    def __init__(self, answer="Con thử đếm lại xem sao nha!"):
        self._answer = answer

    def json(self):
        return {
            "candidates": [{"content": {"parts": [{"text": self._answer}]}}],
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20},
        }


def _make_offline_safe_client(monkeypatch, system_prompt="PROMPT_NEN"):
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return _FakeLLMResponse()

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    monkeypatch.setattr(llm_client, "_load_dotenv", lambda *a, **k: None)
    client = PageTutorClient(system_prompt, model="gemini-test-model")
    client.api_key = "test-key"
    return client, calls


def test_page_tutor_set_system_prompt_validation_and_update():
    client = PageTutorClient("PROMPT_CU")
    client.set_system_prompt("PROMPT_MOI")
    assert client.system_prompt == "PROMPT_MOI"
    for bad in ("", "   ", None, 123):
        with pytest.raises(ValueError):
            client.set_system_prompt(bad)
    assert client.system_prompt == "PROMPT_MOI"


def test_ask_followup_per_call_system_prompt_overrides_base(monkeypatch):
    client, calls = _make_offline_safe_client(monkeypatch)
    manager = TeacherSessionManager()
    manager.select_by_hotkey("2")
    prompt = manager.build_system_prompt()
    res = client.ask_followup("Con chưa hiểu chỗ này", system_prompt=prompt)
    assert res["status"] == "ok"
    assert len(calls) == 1
    system_text = calls[0]["json"]["systemInstruction"]["parts"][0]["text"]
    assert system_text.startswith(prompt)
    assert FOLLOWUP_INSTRUCTION in system_text
    assert "Cô Lan" in system_text
    assert client.system_prompt == "PROMPT_NEN"  # không bị đổi vĩnh viễn


def test_ask_page_base_prompt_backward_compat_and_persistence(monkeypatch):
    client, calls = _make_offline_safe_client(monkeypatch, "PROMPT_NEN")

    res = client.ask_page(b"\xff\xd8jpeg", "12 + 7 bằng mấy ạ?")
    assert res["status"] == "ok"
    system_text = calls[0]["json"]["systemInstruction"]["parts"][0]["text"]
    assert system_text.startswith("PROMPT_NEN")
    assert PAGE_INSTRUCTION in system_text  # mặc định 'cô' giữ nguyên y hệt trước đây

    client.set_system_prompt("PROMPT_MOI")
    res = client.ask_page(b"\xff\xd8jpeg", "Con làm tiếp bài này")
    system_text = calls[1]["json"]["systemInstruction"]["parts"][0]["text"]
    assert system_text.startswith("PROMPT_MOI")
    assert PAGE_INSTRUCTION in system_text


def test_ask_page_per_call_prompt_empty_falls_back_to_base(monkeypatch):
    client, calls = _make_offline_safe_client(monkeypatch, "PROMPT_NEN")
    for override in (None, "", "   "):
        res = client.ask_page(b"\xff\xd8jpeg", "câu hỏi", system_prompt=override)
        assert res["status"] == "ok"
    for call in calls:
        system_text = call["json"]["systemInstruction"]["parts"][0]["text"]
        assert system_text.startswith("PROMPT_NEN")


def test_thay_prompt_switches_instruction_salutation_to_thay(monkeypatch):
    client, calls = _make_offline_safe_client(monkeypatch)
    manager = TeacherSessionManager()
    manager.select_by_hotkey("4")  # Thầy Khoa
    prompt = manager.build_system_prompt()

    # Không truyền salutation: tự nhận từ system_prompt của thầy.
    res = client.ask_page(b"\xff\xd8jpeg", "Cây xanh hút khí gì?", system_prompt=prompt)
    assert res["status"] == "ok"
    system_text = calls[0]["json"]["systemInstruction"]["parts"][0]["text"]
    assert 'xưng "thầy"' in system_text
    assert "thầy giáo" in system_text
    assert "cô giáo" not in system_text
    assert 'xưng "cô"' not in system_text

    # Hỏi tiếp với thầy cũng dùng "thầy", nhờ đúng chỗ chụp lại.
    res = client.ask_followup("Con chưa hiểu", system_prompt=prompt)
    assert res["status"] == "ok"
    system_text = calls[1]["json"]["systemInstruction"]["parts"][0]["text"]
    assert "KHÔNG có ảnh mới" in system_text
    assert "bé không cần bấm gì" in system_text
    assert 'xưng "thầy"' in system_text
    assert "như thầy giáo gần gũi" in system_text
    assert "Có cần thầy đọc lại chậm hơn không?" in system_text


def test_explicit_salutation_overrides_detection(monkeypatch):
    client, calls = _make_offline_safe_client(monkeypatch)
    res = client.ask_followup("Con hỏi tiếp", system_prompt="GHI ĐÈ", salutation="thầy")
    assert res["status"] == "ok"
    system_text = calls[0]["json"]["systemInstruction"]["parts"][0]["text"]
    assert "thầy giáo" in system_text
    assert "cô giáo" not in system_text

    res = client.ask_followup("Con hỏi tiếp", system_prompt='Vẫn xưng "thầy"',
                              salutation="cô")
    assert res["status"] == "ok"
    system_text = calls[1]["json"]["systemInstruction"]["parts"][0]["text"]
    assert "cô giáo" in system_text


def test_legacy_default_page_and_followup_instructions_unchanged():
    # Không truyền gì mới → lời hướng dẫn cũ giữ nguyên 100%.
    assert 'Luôn xưng "cô"' in FOLLOWUP_INSTRUCTION
    assert 'luôn xưng "cô"' in PAGE_INSTRUCTION
    assert "bé không cần bấm gì" in FOLLOWUP_INSTRUCTION
    assert llm_client._instruction_for_salutation(PAGE_INSTRUCTION, "cô") == PAGE_INSTRUCTION
    assert llm_client._instruction_for_salutation(PAGE_INSTRUCTION, "thầy") == \
        PAGE_INSTRUCTION.replace("cô", "thầy")


# ──────────────────────────────────────────────
# 7. ĐỒNG BỘ VỚI TTS PROFILE (set_voice_profile + salutation)
# ──────────────────────────────────────────────

def test_manager_snapshot_can_feed_tts_set_voice_profile(monkeypatch):
    speaker = tts_speaker.VietnameseSpeaker.__new__(tts_speaker.VietnameseSpeaker)
    speaker._cloud_voice = "Sulafat"
    speaker._cloud_cache = {"old": b"x"}
    manager = TeacherSessionManager()
    manager.select_by_hotkey("5")  # Thầy Nam → Fenrir, thầy
    snap = manager.snapshot()

    changed = speaker.set_voice_profile(
        snap["voice"], snap["style_hint"], snap["effective_bilingual"], snap["salutation"],
        vieneu_voice=snap["vieneu_voice"], vieneu_speed=snap["vieneu_speed"],
        offline_pitch=snap["offline_pitch"], offline_tempo=snap["offline_tempo"])
    assert changed is True
    assert speaker._cloud_voice == "Fenrir"
    assert speaker._voice_salutation == "thầy"
    assert speaker._vieneu_voice == "Anh Khôi"
    assert speaker._vieneu_speed == pytest.approx(0.92)
    assert speaker._offline_pitch == pytest.approx(0.48)
    assert speaker._offline_tempo == pytest.approx(0.90)
    assert speaker._cloud_cache == {}

    # Gọi lại cùng hồ sơ → không đổi, giữ cache.
    speaker._cloud_cache = {"keep": b"y"}
    assert speaker.set_voice_profile(
        snap["voice"], snap["style_hint"], snap["effective_bilingual"],
        snap["salutation"], vieneu_voice=snap["vieneu_voice"],
        vieneu_speed=snap["vieneu_speed"],
        offline_pitch=snap["offline_pitch"],
        offline_tempo=snap["offline_tempo"]) is False
    assert speaker._cloud_cache == {"keep": b"y"}


def test_all_teacher_offline_pitch_tempo_profiles_accepted_by_tts_speaker_without_clamp():
    speaker = tts_speaker.VietnameseSpeaker.__new__(tts_speaker.VietnameseSpeaker)
    speaker._cloud_voice = "Sulafat"
    speaker._cloud_cache = {}
    for teacher in TEACHERS:
        assert speaker.set_voice_profile(
            teacher.voice, teacher.style_hint, teacher.id == "co_sunny",
            teacher.salutation, vieneu_voice=teacher.vieneu_voice,
            vieneu_speed=teacher.vieneu_speed,
            offline_pitch=teacher.offline_pitch,
            offline_tempo=teacher.offline_tempo) is True
        assert speaker._vieneu_voice == teacher.vieneu_voice
        assert speaker._vieneu_speed == pytest.approx(teacher.vieneu_speed)
        assert speaker._offline_pitch == pytest.approx(teacher.offline_pitch)
        assert speaker._offline_tempo == pytest.approx(teacher.offline_tempo)


def test_tts_speaker_accepts_vieneu_fields_and_rejects_empty_voice():
    speaker = tts_speaker.VietnameseSpeaker.__new__(tts_speaker.VietnameseSpeaker)
    speaker._cloud_voice = "Sulafat"
    speaker._cloud_cache = {}
    assert speaker.set_voice_profile(
        "Sulafat", "", False, "cô", vieneu_voice="Trúc Ly", vieneu_speed=0.96) is True
    assert speaker._vieneu_voice == "Trúc Ly"
    assert speaker._vieneu_speed == pytest.approx(0.96)
    # Giọng rỗng / ngoài miền speed quay về mặc định an toàn, không crash.
    assert speaker.set_voice_profile(
        "Sulafat", "", False, "cô", vieneu_voice="", vieneu_speed=9.9) is True
    assert speaker._vieneu_voice == "Trúc Ly"
    assert speaker._vieneu_speed == pytest.approx(1.0)


def test_moi_thay_co_hoi_hom_nay_hoc_gi_khi_be_chua_noi_bai():
    for teacher_id in TEACHER_ORDER:
        prompt = build_teacher_system_prompt(teacher_id)
        assert "Hôm nay con học gì nè?" in prompt
        assert "KHÔNG gợi ý hay liệt kê môn" in prompt
        assert "KHÔNG rủ chơi đố vui" in prompt
