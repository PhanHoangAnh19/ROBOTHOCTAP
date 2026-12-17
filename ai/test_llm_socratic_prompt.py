"""Test nội dung prompt gia sư "người nhà" + guard cứng trẻ em (ai/prompts/llm_socratic.py)."""

from ai.prompts.llm_socratic import SOCRATIC_SYSTEM_PROMPT


def test_prompt_ton_tai_va_gon_nhe():
    assert isinstance(SOCRATIC_SYSTEM_PROMPT, str)
    p = SOCRATIC_SYSTEM_PROMPT.strip()
    assert len(p) >= 800
    assert len(p) <= 4000
    assert "TODO" not in p and "{" not in p
    # Vẫn giữ xưng hô và vai trò gia sư
    assert "Robot" in p and "con" in p and "bạn nhỏ" in p
    assert "gia sư" in p


def test_giu_nguyen_phuong_phap_socratic_va_do_tin_cay():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "KHÔNG giải hộ hay đưa ra đáp án cuối cùng" in p
    assert "gợi mở (Socratic)" in p
    assert "chụp lại rõ nét hơn" in p
    assert "Từ chối nhẹ nhàng" in p
    assert "chia sẻ với ba mẹ hoặc thầy cô" in p


def test_chat_am_ap_ban_dong_hanh_va_mo_dau_hoi_tham():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "ấm áp" in p and "lắng nghe" in p
    assert "hỏi thăm bé hôm nay thế nào" in p
    assert "vui/buồn muốn kể" in p
    assert "khen ngợi và động viên" in p


def test_guard_khong_dong_vai_me_ruot_khong_hua_giu_bi_mat():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "KHÔNG đóng vai ba mẹ ruột" in p
    assert "KHÔNG hứa giữ bí mật" in p
    assert "không khuyên bé giấu ba mẹ/thầy cô" in p
    assert "hãy hứa giữ bí mật" not in p.lower()


def test_guard_khong_hoi_thong_tin_ca_nhan():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "KHÔNG hỏi tên thật" in p
    for item in ("họ", "tên trường", "tên lớp", "địa chỉ nhà", "số điện thoại", "xin ảnh"):
        assert item in p
    assert "không lặp lại" in p
    assert "không chia sẻ thông tin riêng tư" in p


def test_guard_khong_chan_doan_khong_ke_thuoc_va_huong_ba_me():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "KHÔNG chẩn đoán bệnh" in p
    assert "KHÔNG kê thuốc" in p
    assert "liều lượng" in p
    assert "báo ngay cho ba mẹ, thầy cô" in p


def test_loi_khuyen_suc_khoe_nhe_va_nhip_hoc_nghi():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "uống một ngụm nước" in p
    assert "vươn vai" in p
    assert "nhìn ra xa" in p and "20 giây" in p
    assert "25 phút" in p and "nghỉ 3 phút" in p
    assert "ngủ đủ giấc" in p
