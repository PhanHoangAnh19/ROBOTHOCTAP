"""Test Lá Thư Yêu Thương từ Ba Mẹ (ai/utils/family_letter.py) — thuần, không mạng/không thư library."""

from pathlib import Path

import pytest

from ai.utils.family_letter import (
    DEFAULT_ENV_VAR,
    DEFAULT_MAX_CHARS,
    FamilyLetterBox,
    clean_letter,
)


# ---------- Làm sạch ----------

def test_lam_sach_giu_tieng_viet_va_dau_cau():
    assert clean_letter("  Cố lên con nhé!   Mẹ thương con.  ") == "Cố lên con nhé! Mẹ thương con."
    assert clean_letter("Con\nhọc\nvui\nnha!") == "Con học vui nha!"


def test_lam_sach_bo_url_va_domain():
    out = clean_letter("Xem thêm tại https://example.com/xin-chao và www.abc.vn nhé con!")
    assert "http" not in out.lower()
    assert "example" not in out.lower()
    assert "www" not in out.lower()
    assert "abc.vn" not in out.lower()
    assert "nhé con" in out
    assert clean_letter("Vào luck.vn xem nha") == "Vào xem nha"


def test_lam_sach_bo_emoji_ky_tu_la_va_zero_width():
    raw = "Yêu con 💖\u200b\u200d lắm!! \u0007 <3"
    out = clean_letter(raw)
    assert "💖" not in out
    assert "\u200b" not in out
    assert "\u0007" not in out
    assert "Yêu con" in out
    assert "<" not in out


def test_lam_sach_cat_gon_toi_da_240_ky_tu():
    raw = "a" * 400
    out = clean_letter(raw)
    assert len(out) == DEFAULT_MAX_CHARS
    assert out.endswith("…")
    out2 = clean_letter(raw, max_chars=20)
    assert len(out2) <= 20 and out2.endswith("…")
    assert clean_letter("", 10) == ""
    assert clean_letter(None) == ""
    assert clean_letter("  \n\t  ") == ""


def test_lam_sach_max_chars_khong_hop_le():
    with pytest.raises(ValueError):
        clean_letter("abc", max_chars=0)
    with pytest.raises(ValueError):
        clean_letter("abc", max_chars=True)
    assert clean_letter("abc", max_chars=1) == "…"


# ---------- Nguồn env / file ----------

def test_doc_tu_env_uu_tien_hon_file(tmp_path):
    f = tmp_path / "thu.txt"
    f.write_text("Thư trong file", encoding="utf-8")
    box = FamilyLetterBox(path=f, env={DEFAULT_ENV_VAR: "Thư trong env"})
    assert box.peek() == "Thư trong env"
    box.ack()
    # Sau khi ack env, nếu env vẫn còn nội dung đó thì KHÔNG đọc lặp, không rơi xuống file
    assert box.peek() is None


def test_env_rong_thi_doc_file(tmp_path):
    f = tmp_path / "thu.txt"
    f.write_text("Mẹ thương con nhiều lắm!", encoding="utf-8")
    box = FamilyLetterBox(path=f, env={DEFAULT_ENV_VAR: "   "})
    assert box.peek() == "Mẹ thương con nhiều lắm!"
    box.ack()
    assert box.peek() is None


def test_khong_co_file_va_env_thi_none(tmp_path):
    box = FamilyLetterBox(path=tmp_path / "khong-co.txt", env={})
    assert box.peek() is None
    assert box.ack() is False


def test_file_loi_doc_khong_crash(tmp_path):
    f = tmp_path / "fifo"
    f.mkdir()  # đường dẫn là thư mục → OSError, phải trả None
    box = FamilyLetterBox(path=f, env={})
    assert box.peek() is None


def test_thu_dai_bi_cat_va_bien_doi_khong_lap(tmp_path):
    f = tmp_path / "thu.txt"
    f.write_text("Ôi " + "ngoan " * 100, encoding="utf-8")
    box = FamilyLetterBox(path=f, env={}, max_chars=40)
    text = box.peek()
    assert text is not None and len(text) <= 40
    box.ack()
    assert box.peek() is None


# ---------- One-shot + retry + đổi thư ----------

def test_peek_khong_ack_thi_tra_lai_cung_thu(tmp_path):
    box = FamilyLetterBox(path=tmp_path / "x.txt", env={DEFAULT_ENV_VAR: "Cố lên con nhé!"})
    first = box.peek()
    second = box.peek()
    assert first == second == "Cố lên con nhé!"
    assert box.pending == "Cố lên con nhé!"
    assert box.ack() is True
    assert box.pending is None
    assert box.peek() is None
    assert box.ack() is False


def test_env_doi_sang_thu_moi_thi_doc_tiep(tmp_path):
    env = {DEFAULT_ENV_VAR: "Thư một"}
    box = FamilyLetterBox(path=tmp_path / "x.txt", env=env)
    assert box.peek() == "Thư một"
    box.ack()
    assert box.peek() is None
    env[DEFAULT_ENV_VAR] = "Thư hai"
    assert box.peek() == "Thư hai"
    box.ack()
    assert box.peek() is None


def test_file_doi_sang_thu_moi_thi_doc_tiep(tmp_path):
    f = tmp_path / "thu.txt"
    f.write_text("Lá thư đầu", encoding="utf-8")
    box = FamilyLetterBox(path=f, env={})
    assert box.peek() == "Lá thư đầu"
    box.ack()
    f.write_text("Lá thư thứ hai", encoding="utf-8")
    assert box.peek() == "Lá thư thứ hai"
    box.ack()
    assert box.peek() is None


def test_reset_cho_phep_doc_lai_nhung_khong_tu_dong_lap():
    env = {DEFAULT_ENV_VAR: "Thư demo"}
    box = FamilyLetterBox(env=env, path=Path("/tmp/khong-co-thu.txt"))
    assert box.peek() == "Thư demo"
    box.ack()
    assert box.peek() is None
    box.reset()
    assert box.peek() == "Thư demo"


# ---------- Hàng đợi từ Backend/UI ----------

def test_push_tu_backend_uu_tien_hon_env_va_ack_tung_thu():
    env = {DEFAULT_ENV_VAR: "Thư env"}
    box = FamilyLetterBox(env=env, path=Path("/tmp/khong-co-thu.txt"))
    assert box.push("  Ba mẹ nhớ con!\n") is True
    assert box.push("Chúc con học giỏi!") is True
    assert box.peek() == "Ba mẹ nhớ con!"
    box.ack()
    assert box.peek() == "Chúc con học giỏi!"
    box.ack()
    # hết hàng đợi mới rơi về env
    assert box.peek() == "Thư env"


def test_push_lam_sach_va_tu_choi_rong():
    box = FamilyLetterBox(env={}, path=Path("/tmp/khong-co-thu.txt"))
    assert box.push("   ") is False
    assert box.push("💖💖") is False
    assert box.push(None) is False
    assert box.push("Xem https://abc.com nha con!") is True
    assert box.peek() == "Xem nha con!"


def test_push_khong_bi_reset_khi_reset_mac_dinh():
    box = FamilyLetterBox(env={}, path=Path("/tmp/khong-co-thu.txt"))
    box.push("Thư hàng đợi")
    assert box.peek() == "Thư hàng đợi"
    box.reset(clear_queue=False)
    assert box.peek() == "Thư hàng đợi"
    box.reset(clear_queue=True)
    assert box.peek() is None


def test_pending_is_remote_chi_true_voi_thu_ba_me_gui_that(tmp_path):
    # Thư demo từ env / file local KHÔNG bao giờ đủ điều kiện auto-read.
    env_box = FamilyLetterBox(path=tmp_path / "missing.txt", env={DEFAULT_ENV_VAR: "Thư env demo"})
    assert env_box.pending_is_remote is False
    assert env_box.pending_source is None
    assert env_box.peek() == "Thư env demo"
    assert env_box.pending_source == "env"
    assert env_box.pending_is_remote is False
    assert env_box.ack() is True
    assert env_box.pending_is_remote is False

    letter_file = tmp_path / "thu.txt"
    letter_file.write_text("Thư file demo", encoding="utf-8")
    file_box = FamilyLetterBox(path=letter_file, env={})
    assert file_box.peek() == "Thư file demo"
    assert file_box.pending_source == "file"
    assert file_box.pending_is_remote is False
    file_box.ack()

    # push không kèm message_id (demo UI) cũng không phải thư ba mẹ gửi thật.
    demo_box = FamilyLetterBox(path=tmp_path / "missing.txt", env={})
    assert demo_box.push("Thư demo tay") is True
    assert demo_box.peek() == "Thư demo tay"
    assert demo_box.pending_source == "queue"
    assert demo_box.pending_is_remote is False
    demo_box.ack()

    # Chỉ thư Ba mẹ gửi từ BE/UI (có message_id) mới là remote → được auto báo/đọc.
    remote_box = FamilyLetterBox(path=tmp_path / "missing.txt", env={})
    assert remote_box.ingest_remote_message("msg-42", "Mẹ thương con lắm!", "Mẹ") is True
    assert remote_box.peek() == "Mẹ nhắn con: Mẹ thương con lắm!"
    assert remote_box.pending_source == "queue"
    assert remote_box.pending_is_remote is True
    assert remote_box.pending_message_id == "msg-42"
    assert remote_box.ack() is True
    assert remote_box.pending_is_remote is False
    assert remote_box.pending_source is None


def test_tham_so_khoi_tao_khong_hop_le():
    with pytest.raises(ValueError):
        FamilyLetterBox(env_var="")
    with pytest.raises(ValueError):
        FamilyLetterBox(max_chars=0)
