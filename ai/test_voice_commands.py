"""
test_voice_commands.py — Kiểm thử Bước 3: nhận diện lệnh thoại điều khiển robot
(ai/prompts/voice_commands.py) phục vụ Pi 5 không bàn phím.

Phủ:
    - Đủ 10 hành động: page_capture, read_letter, start_quiz, start_teach_back,
      private_chat_on, private_chat_off, care_break, snooze, new_session, repeat_last.
    - Tiếng Việt có dấu, không dấu (Whisper), hoa/thường, dấu câu, từ đệm xã giao,
      vài biến thể nghe nhầm nhẹ.
    - Hợp đồng trả về đúng {"action", "question", "ack_hint"}; question rỗng với
      lệnh trần, giữ nguyên câu gốc khi đi kèm nội dung hỏi bài (page_capture).
    - KHÔNG hijack câu hỏi bài tập/định nghĩa/so sánh bình thường.
    - KHÔNG đè lên lệnh đổi thầy/cô/song ngữ của teacher_personas.py.
    - Thuần Python, không I/O, không lưu trạng thái, không crash với input lạ.
"""

import inspect
import time

import pytest

from ai.prompts import voice_commands as vc
from ai.prompts.teacher_personas import detect_voice_command as teacher_detect
from ai.prompts.voice_commands import (
    ACK_HINTS,
    ACTION_CARE_BREAK,
    ACTION_NEW_SESSION,
    ACTION_ORDER,
    ACTION_PAGE_CAPTURE,
    ACTION_PRIVATE_CHAT_OFF,
    ACTION_PRIVATE_CHAT_ON,
    ACTION_READ_LETTER,
    ACTION_REPEAT_LAST,
    ACTION_SNOOZE,
    ACTION_START_QUIZ,
    ACTION_START_TEACH_BACK,
    MAX_COMMAND_CHARS,
    parse_robot_voice_command,
)

ALL_ACTIONS = (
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

RETURN_KEYS = {"action", "question", "ack_hint"}


# ──────────────────────────────────────────────
# 1. HỢP ĐỒNG MODULE & KIỂU TRẢ VỀ
# ──────────────────────────────────────────────

def test_hang_so_10_hanh_dong_va_ack_hint_du():
    assert len(ALL_ACTIONS) == 10
    assert len(set(ALL_ACTIONS)) == 10
    assert set(ACTION_ORDER) == set(ALL_ACTIONS)
    assert len(ACTION_ORDER) == 10
    for action in ALL_ACTIONS:
        assert action in ACK_HINTS
        hint = ACK_HINTS[action]
        assert isinstance(hint, str) and hint.strip()
        # Không lộ ký tự lạ, không lưu gì ngoài câu nói ngắn gửi bé.
        assert "\n" not in hint


def test_shape_tra_ve_dung_3_key_va_kieu_du():
    result = parse_robot_voice_command("chụp vở")
    assert isinstance(result, dict)
    assert set(result.keys()) == RETURN_KEYS
    assert result["action"] == ACTION_PAGE_CAPTURE
    assert result["question"] == ""
    assert isinstance(result["ack_hint"], str)
    assert result["ack_hint"] == ACK_HINTS[ACTION_PAGE_CAPTURE]


def test_signature_khong_co_tham_so_an_khac():
    sig = inspect.signature(parse_robot_voice_command)
    params = list(sig.parameters.values())
    assert len(params) == 1
    assert params[0].name == "text"
    # Hàm không mở file, không gọi mạng — chỉ regex thuần.
    src = inspect.getsource(vc)
    for forbidden in ("open(", "Path(", "requests.", "urllib", "socket", "time.time", "datetime"):
        assert forbidden not in src, f"Module thuần không được dùng: {forbidden}"


# ──────────────────────────────────────────────
# 2. 10 LỆNH — CÓ DẤU, KHÔNG DẤU, TỪ ĐỆM
# ──────────────────────────────────────────────

MAIN_COMMANDS = [
    # page_capture
    ("chụp vở", ACTION_PAGE_CAPTURE),
    ("chup vo", ACTION_PAGE_CAPTURE),
    ("chụp vở đi", ACTION_PAGE_CAPTURE),
    ("chụp ảnh vở", ACTION_PAGE_CAPTURE),
    ("xem bài này", ACTION_PAGE_CAPTURE),
    ("xem bai nay di", ACTION_PAGE_CAPTURE),
    ("đọc bài trên vở", ACTION_PAGE_CAPTURE),
    ("doc bai tren vo", ACTION_PAGE_CAPTURE),
    ("nhìn vở giúp con", ACTION_PAGE_CAPTURE),
    ("xem vở giúp con", ACTION_PAGE_CAPTURE),
    ("cô ơi xem vở giúp con", ACTION_PAGE_CAPTURE),
    ("cô ơi chụp vở nha", ACTION_PAGE_CAPTURE),
    ("xem trang này", ACTION_PAGE_CAPTURE),
    # read_letter
    ("đọc thư", ACTION_READ_LETTER),
    ("doc thu", ACTION_READ_LETTER),
    ("thư ba mẹ", ACTION_READ_LETTER),
    ("thu ba me", ACTION_READ_LETTER),
    ("thư của ba mẹ", ACTION_READ_LETTER),
    ("có thư không", ACTION_READ_LETTER),
    ("co thu khong", ACTION_READ_LETTER),
    ("có thư của ba mẹ không", ACTION_READ_LETTER),
    ("mở thư ba mẹ", ACTION_READ_LETTER),
    ("mo thu ba me di", ACTION_READ_LETTER),
    ("cô ơi đọc thư cho con nha", ACTION_READ_LETTER),
    # start_quiz
    ("đố vui", ACTION_START_QUIZ),
    ("do vui", ACTION_START_QUIZ),
    ("chơi đố vui", ACTION_START_QUIZ),
    ("choi do vui di", ACTION_START_QUIZ),
    ("hỏi đố đi", ACTION_START_QUIZ),
    ("hoi do di", ACTION_START_QUIZ),
    ("đố vui nha cô", ACTION_START_QUIZ),
    ("đố dzui", ACTION_START_QUIZ),
    ("đọc câu đố", ACTION_START_QUIZ),
    ("đọc đố vui", ACTION_START_QUIZ),
    # start_teach_back
    ("bé làm thầy", ACTION_START_TEACH_BACK),
    ("be lam thay", ACTION_START_TEACH_BACK),
    ("chơi bắt lỗi", ACTION_START_TEACH_BACK),
    ("choi bat loi", ACTION_START_TEACH_BACK),
    ("đổi vai làm thầy", ACTION_START_TEACH_BACK),
    ("doi vai lam thay nha", ACTION_START_TEACH_BACK),
    ("đổi vai", ACTION_START_TEACH_BACK),
    ("chơi làm thầy đi", ACTION_START_TEACH_BACK),
    # private_chat_on
    ("tâm sự", ACTION_PRIVATE_CHAT_ON),
    ("tam su", ACTION_PRIVATE_CHAT_ON),
    ("con muốn tâm sự", ACTION_PRIVATE_CHAT_ON),
    ("con muon tam xu", ACTION_PRIVATE_CHAT_ON),
    ("chế độ tâm sự", ACTION_PRIVATE_CHAT_ON),
    ("che do tam su", ACTION_PRIVATE_CHAT_ON),
    ("cô ơi con muốn tâm sự", ACTION_PRIVATE_CHAT_ON),
    # private_chat_off
    ("thoát tâm sự", ACTION_PRIVATE_CHAT_OFF),
    ("thoat tam su", ACTION_PRIVATE_CHAT_OFF),
    ("dừng tâm sự", ACTION_PRIVATE_CHAT_OFF),
    ("dung tam su", ACTION_PRIVATE_CHAT_OFF),
    ("học tiếp thôi", ACTION_PRIVATE_CHAT_OFF),
    ("hoc tiep thoi", ACTION_PRIVATE_CHAT_OFF),
    ("thoát chế độ tâm sự", ACTION_PRIVATE_CHAT_OFF),
    ("thôi không tâm sự nữa", ACTION_PRIVATE_CHAT_OFF),
    ("mình học tiếp nha", ACTION_PRIVATE_CHAT_OFF),
    # care_break
    ("nghỉ một chút", ACTION_CARE_BREAK),
    ("nghi mot chut", ACTION_CARE_BREAK),
    ("uống nước", ACTION_CARE_BREAK),
    ("uong nuoc", ACTION_CARE_BREAK),
    ("nghỉ mắt", ACTION_CARE_BREAK),
    ("nghi mat", ACTION_CARE_BREAK),
    ("cho con nghỉ", ACTION_CARE_BREAK),
    ("cho con nghi mot lat", ACTION_CARE_BREAK),
    ("con muốn nghỉ ngơi", ACTION_CARE_BREAK),
    ("uống nước đi cô", ACTION_CARE_BREAK),
    # snooze
    ("yên lặng", ACTION_SNOOZE),
    ("yen lang", ACTION_SNOOZE),
    ("im lặng chút", ACTION_SNOOZE),
    ("im lang chut", ACTION_SNOOZE),
    ("tạm yên lặng", ACTION_SNOOZE),
    ("tam yen lang", ACTION_SNOOZE),
    ("tạm im lặng chút nha", ACTION_SNOOZE),
    # new_session
    ("sang bài mới", ACTION_NEW_SESSION),
    ("sang bai moi", ACTION_NEW_SESSION),
    ("bài mới đi", ACTION_NEW_SESSION),
    ("bai moi di", ACTION_NEW_SESSION),
    ("học bài khác", ACTION_NEW_SESSION),
    ("hoc bai khac", ACTION_NEW_SESSION),
    ("chuyển sang bài mới", ACTION_NEW_SESSION),
    ("mở bài mới nha", ACTION_NEW_SESSION),
    # repeat_last
    ("đọc lại", ACTION_REPEAT_LAST),
    ("doc lai", ACTION_REPEAT_LAST),
    ("nói lại đi", ACTION_REPEAT_LAST),
    ("noi lai di", ACTION_REPEAT_LAST),
    ("nghe lại", ACTION_REPEAT_LAST),
    ("nghe lai", ACTION_REPEAT_LAST),
    ("cô đọc lại chậm hơn", ACTION_REPEAT_LAST),
    ("co doc lai cham hon", ACTION_REPEAT_LAST),
    ("cô ơi đọc lại chậm hơn", ACTION_REPEAT_LAST),
    ("nói chậm hơn", ACTION_REPEAT_LAST),
]


@pytest.mark.parametrize("text,expected_action", MAIN_COMMANDS)
def test_nhan_dien_dung_hanh_dong(text, expected_action):
    result = parse_robot_voice_command(text)
    assert result is not None, f"Không nhận diện được lệnh: {text!r}"
    assert set(result.keys()) == RETURN_KEYS
    assert result["action"] == expected_action
    assert result["question"] == ""


# Whisper nghe nhầm giọng trẻ em / âm vùng miền (đã có phiên âm lệch dấu/nghẹn âm).
MISHEARD_COMMANDS = [
    ("chụp vợ", ACTION_PAGE_CAPTURE),
    ("chụp vỡ giúp con", ACTION_PAGE_CAPTURE),
    ("chục vở", ACTION_PAGE_CAPTURE),
    ("chục vở đi con", ACTION_PAGE_CAPTURE),
    ("chộp vở", ACTION_PAGE_CAPTURE),
    ("chộp vợ giúp con", ACTION_PAGE_CAPTURE),
    ("đọc thứ", ACTION_READ_LETTER),
    ("đọc thứ ba mẹ", ACTION_READ_LETTER),
    ("đồ vui", ACTION_START_QUIZ),
    ("chơi đồ vui đi", ACTION_START_QUIZ),
    ("yên lặn", ACTION_SNOOZE),
    ("im lặn", ACTION_SNOOZE),
    ("tạm yên lặn chút nha", ACTION_SNOOZE),
    ("tạm im lặn", ACTION_SNOOZE),
    ("đọc lai", ACTION_REPEAT_LAST),
    ("đọc lai chậm hơn", ACTION_REPEAT_LAST),
    ("nói lai đi", ACTION_REPEAT_LAST),
]


@pytest.mark.parametrize("text,expected_action", MISHEARD_COMMANDS)
def test_chiu_loi_phien_am_whisper_giong_tre_em_vung_mien(text, expected_action):
    result = parse_robot_voice_command(text)
    assert result is not None, f"Không nhận diện được lệnh nghe nhầm: {text!r}"
    assert set(result.keys()) == RETURN_KEYS
    assert result["action"] == expected_action
    assert result["question"] == ""
    assert result["ack_hint"] == ACK_HINTS[expected_action]


@pytest.mark.parametrize("action", ALL_ACTIONS)
def test_moi_hanh_dong_deu_co_it_nhat_mot_cau_khop(action):
    assert any(expected == action for _, expected in MAIN_COMMANDS)


def test_chu_hoa_dau_cau_khoang_trang_thua_khong_anh_huong():
    for text, expected in (
        ("  CHỤP   VỞ!!!  ", ACTION_PAGE_CAPTURE),
        ("Uống Nước?", ACTION_CARE_BREAK),
        ("Đọc lại...", ACTION_REPEAT_LAST),
        ("cô ơi,   tâm sự  nha!", ACTION_PRIVATE_CHAT_ON),
        ("BÀI MỚI ĐI", ACTION_NEW_SESSION),
    ):
        result = parse_robot_voice_command(text)
        assert result is not None and result["action"] == expected


# ──────────────────────────────────────────────
# 3. PAGE_CAPTURE GIỮ CÂU HỎI ĐI KÈM ĐÚNG CÁCH
# ──────────────────────────────────────────────

def test_page_capture_chi_noi_lenh_tran_thi_question_rong():
    for text in (
        "chụp vở",
        "chụp vở đi",
        "chụp vở nha cô",
        "xem vở giúp con",
        "nhìn vở giúp con",
        "đọc bài trên vở giúp con",
        "xem bài này đi",
        "cô ơi chụp vở chút nha",
        "chụp vở được không",
    ):
        result = parse_robot_voice_command(text)
        assert result is not None
        assert result["action"] == ACTION_PAGE_CAPTURE
        assert result["question"] == "", f"Lệnh trần không nên giữ câu: {text!r}"


def test_page_capture_co_noi_dung_hoi_bai_thi_giu_nguyen_question():
    for text in (
        "xem vở giúp con bài 2",
        "xem vở giúp con bài 2 làm sao ạ",
        "xem vở giúp con bài 2",
        "cô ơi xem vở giúp con bài 2 đi",
        "chụp vở trang 15 câu 3",
        "đọc bài trên vở giúp con câu số 4",
        "chụp vở làm giúp con câu 3",
        "xem bài này có đúng không",
        "xem vở giúp con phép tính này đúng không?",
        "chụp vở đi, bài 2 con chưa hiểu",
    ):
        result = parse_robot_voice_command(text)
        assert result is not None, f"Không nhận diện được: {text!r}"
        assert result["action"] == ACTION_PAGE_CAPTURE
        assert result["question"] == " ".join(text.strip().split())
        assert result["ack_hint"] == ACK_HINTS[ACTION_PAGE_CAPTURE]


# ──────────────────────────────────────────────
# 4. KHÔNG HIJACK CÂU HỎI BÀI TẬP / CHUYỆN BÌNH THƯỜNG
# ──────────────────────────────────────────────

NORMAL_QUESTIONS = [
    # Đúng các câu tránh hijack theo yêu cầu
    "viết lá thư cho bạn",
    "câu đố toán lớp 3",
    "uống nước sôi có sao không",
    "từ yên lặng nghĩa là gì",
    # Biến thể thiếu dấu / Whisper
    "viet la thu cho ban",
    "cau do toan lop 3",
    "uong nuoc soi co sao khong",
    "tu yen lang nghia la gi",
    # Hỏi nghĩa / giải thích / tại sao
    "bài mới nghĩa là gì",
    "nghỉ hè là gì",
    "đọc lại bài thơ giúp con",
    "đọc lại câu 2",
    "đọc lại cho con nghe bài 1",
    "bài 2 làm sao ạ?",
    "cô ơi 12 + 7 bằng mấy",
    "phép tính này làm thế nào",
    "vì sao 5 nhân 3 bằng 15",
    "thư viện có gì",
    "tâm sự là gì hả cô",
    "yên lặng tiếng anh là gì",
    "đố vui tiếng anh viết thế nào",
    "bài này giải thích giúp con",
    "con muốn kể chuyện cho cô nghe",
    "hôm nay trời đẹp quá",
    "con thích con mèo",
    "xin chào cô",
    "cảm ơn cô",
    "bài tập về nhà môn toán",
    "học bài khác nghĩa là sao",
    # Không được hijack nhầm vì nới lỗi phiên âm Whisper:
    "chúc vở diễn thành công nha",
    "chúc mừng sinh nhật con",
    "con vợ",
    "đọc thử bài này xem sao",
    "yên lặng quá",
    "đồ chơi vui quá",
    "viết đoạn văn tả cái vợ",
    "bài đọc thư gửi mẹ",
    # Không được nhầm "đó/đồ" (folded: do) thành "vở" (folded: vo):
    "xem cái đó",
    "đọc cái đó",
    "xem đó",
    "đọc đó",
    "nhìn đồ",
    "xem đồ",
    "xem bài đó",
    "xem bài đó giúp con",
    # Câu hỏi hội thoại bình thường có chữ "bài"/"vấn đề" không kèm lệnh chụp vở:
    "cô ơi giải bài này 25 cộng 17",
    "vấn đề này sao cô",
]


@pytest.mark.parametrize("text", NORMAL_QUESTIONS)
def test_khong_hijack_cau_hoi_binh_thuong(text):
    assert parse_robot_voice_command(text) is None, f"Bị hijack nhầm: {text!r}"


# ──────────────────────────────────────────────
# 5. KHÔNG ĐÈ LÊN LỆNH ĐỔI THẦY/CÔ/SONG NGỮ
# ──────────────────────────────────────────────

TEACHER_OR_LANGUAGE_COMMANDS = [
    "Gọi thầy Khoa",
    "Đổi sang cô Sunny nha",
    "Cô Minh ơi",
    "Mời thầy Nam",
    "gọi thầy khoa",
    "Nói song ngữ nha",
    "Bật song ngữ",
    "Tắt song ngữ",
    "Nói tiếng Việt thôi",
    "Tự nhận biết ngôn ngữ nha",
    "Chế độ tự động",
]


@pytest.mark.parametrize("text", TEACHER_OR_LANGUAGE_COMMANDS)
def test_nhuong_lenh_doi_thay_co_song_ngu_cho_teacher_personas(text):
    # teacher_personas.detect_voice_command nhận diện được → parser robot phải trả None.
    assert teacher_detect(text) is not None, (
        f"Ca kiểm thử cần cập nhật: teacher_personas không nhận {text!r}")
    assert parse_robot_voice_command(text) is None


# ──────────────────────────────────────────────
# 6. INPUT LẠ / BIÊN / THUẦN KHIẾT
# ──────────────────────────────────────────────

@pytest.mark.parametrize("bad", [None, "", "   ", "\n\t", 123, ["chụp vở"], {"text": "chụp vở"}])
def test_input_khong_hop_le_tra_none_khong_crash(bad):
    assert parse_robot_voice_command(bad) is None


def test_khong_co_tac_dung_phu_thu_thu_tu_goi_va_khong_luu_trang_thai():
    first = parse_robot_voice_command("xem vở giúp con bài 2")
    second = parse_robot_voice_command("xem vở giúp con bài 2")
    assert first == second
    between = parse_robot_voice_command("uống nước")
    third = parse_robot_voice_command("xem vở giúp con bài 2")
    assert first == third
    assert between["action"] == ACTION_CARE_BREAK
    # Không mutate dict dùng chung (ACK_HINTS): sửa bản trả về không ảnh hưởng lần sau.
    first["ack_hint"] = "đã đổi"
    first["question"] = "x"
    again = parse_robot_voice_command("xem vở giúp con bài 2")
    assert again["ack_hint"] == ACK_HINTS[ACTION_PAGE_CAPTURE]
    assert again["question"] == "xem vở giúp con bài 2"


def test_cau_rat_dai_khong_bao_gio_treo_redos():
    # Chống hồi quy ReDoS: regex từng lồng lặp làm treo >120s với câu lặp từ đệm.
    t0 = time.perf_counter()
    for text in (
        "co oi " * 400 + "chup vo",
        "nha " * 500,
        "con muon " * 300 + "tam su",
        "doc thu " * 300,
        "a " * 1000 + "x",
        "♫" * 500,
        "co oi " * 60 + "x",
    ):
        parse_robot_voice_command(text)
    assert time.perf_counter() - t0 < 0.5

    # Quá độ dài tối đa (whisper nhiễu) → bỏ qua an toàn, không cố đoán lệnh.
    assert MAX_COMMAND_CHARS == 400
    long_valid = "cô ơi " * 100 + "chụp vở"
    assert len(long_valid) > MAX_COMMAND_CHARS
    assert parse_robot_voice_command(long_valid) is None


def test_cau_dai_whisper_chen_tu_dem_van_nhan_dung():
    cases = [
        ("Dạ cô ơi, con muốn uống nước ạ", ACTION_CARE_BREAK),
        ("Cô ơi cho con nghỉ một chút nha", ACTION_CARE_BREAK),
        ("Dạ cô ơi đọc lại chậm hơn giúp con", ACTION_REPEAT_LAST),
        ("Thầy ơi, mình chơi đố vui đi", ACTION_START_QUIZ),
        ("Con muốn tâm sự với cô", ACTION_PRIVATE_CHAT_ON),
    ]
    for text, expected in cases:
        result = parse_robot_voice_command(text)
        assert result is not None, f"Không khớp: {text!r}"
        assert result["action"] == expected, f"{text!r} -> {result}"
