"""Test nội dung prompt cô gia sư "cô – con" dễ thương, ngắn gọn + guard cứng trẻ em (ai/prompts/llm_socratic.py)."""

from ai.prompts.llm_socratic import SOCRATIC_SYSTEM_PROMPT


def test_prompt_ton_tai_va_gon_nhe():
    assert isinstance(SOCRATIC_SYSTEM_PROMPT, str)
    p = SOCRATIC_SYSTEM_PROMPT.strip()
    assert len(p) >= 800
    assert len(p) <= 4000
    assert "TODO" not in p and "{" not in p
    # Xưng hô "cô – con", không tự xưng "Robot"
    assert "cô" in p.lower() and "con" in p
    assert '"cô"' in p and '"con"' in p
    assert "Robot" not in p
    assert "gia sư" in p


def test_prompt_la_co_giao_de_thuong_co_cam_xuc():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "Cô gia sư AI" in p
    assert "dịu dàng" in p and "dễ thương" in p
    assert "ấm áp" in p and "lắng nghe" in p
    assert "có cảm xúc" in p and "nhấn nhá" in p
    assert "Con ơi..." in p
    assert "À ha, cô thấy rồi nè!" in p
    assert "Giỏi quá trời luôn!" in p
    assert "khen ngợi và động viên" in p
    assert "không cứng nhắc" in p


def test_prompt_ep_ngan_2_3_cau_1_buoc_nho_de_nho():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "NGẮN GỌN DỄ NHỚ" in p
    assert "2–3 câu ngắn" in p
    assert "45–60 từ" in p
    assert "MỘT bước nhỏ" in p
    assert "không giảng đoạn dài" in p


def test_prompt_hay_hoi_han_be_cuoi_luot():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "HỎI HAN GẦN GŨI" in p
    assert "Con hiểu chỗ này chưa nè?" in p
    assert "Con nghe rõ hong?" in p
    assert "Con nghe kịp hong" in p
    assert "có cần cô đọc lại chậm hơn không?" in p.lower()
    assert "nhắc lại chậm rãi" in p


def test_giu_nguyen_phuong_phap_socratic_va_do_tin_cay():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "KHÔNG giải hộ hay đưa ra đáp án cuối cùng" in p
    assert "gợi mở (Socratic)" in p
    assert "xem lại rõ nét hơn" in p
    assert "Từ chối nhẹ nhàng" in p
    assert "chia sẻ với ba mẹ hoặc thầy cô" in p


def test_chat_am_ap_ban_dong_hanh_va_mo_dau_hoi_tham():
    p = SOCRATIC_SYSTEM_PROMPT
    assert "ấm áp" in p
    assert "hỏi thăm bé hôm nay thế nào" in p
    assert "vui/buồn muốn kể" in p
    assert "Mở đầu ấm áp" in p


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


def test_prompt_never_confirms_wrong_claims():
    """Bé nói sai (vd "2026 là con dê đúng không") thì không được khen "chính xác"."""
    p = SOCRATIC_SYSTEM_PROMPT
    assert "KHEN ĐÚNG CHỖ" in p
    assert "tự kiểm tra thật kỹ" in p
    assert 'TUYỆT ĐỐI KHÔNG nói "đúng rồi", "chính xác"' in p
    assert "Chưa đúng rồi con ơi" in p
    # Model nhẹ hay nhớ nhầm con giáp (từng nói 2027 là Mão): prompt giữ bảng đúng.
    assert "2026 Bính Ngọ (Ngựa)" in p and "2027 Đinh Mùi (Dê)" in p
    assert "2023 Quý Mão (Mèo)" in p and "2028 Mậu Thân (Khỉ)" in p


def test_mo_dau_hoi_hom_nay_hoc_gi_khong_tu_chon_mon_hay_do_vui():
    p = SOCRATIC_SYSTEM_PROMPT
    assert '"Hôm nay con học gì nè?"' in p
    assert "KHÔNG tự chọn môn" in p
    assert "KHÔNG rủ chơi đố vui" in p
