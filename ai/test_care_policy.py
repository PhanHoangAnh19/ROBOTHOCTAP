"""Test lịch lời chăm sóc sức khỏe kiểu "người nhà" (ai/feedback/care_policy.py) — thuần, fake-clock."""

import math

import pytest

from ai.feedback.care_policy import (
    BREAK_TEXTS,
    DEFAULT_BREAK_MINUTES,
    DEFAULT_MIN_GAP_SECONDS,
    DEFAULT_WATER_MINUTES,
    EVENT_KINDS,
    EVENT_MOODS,
    GOODBYE_TEXTS,
    GREETING_TEXTS,
    WATER_TEXTS,
    CareSchedule,
)


def _assert_event_shape(ev, kind, mood):
    assert set(ev) == {"kind", "mood", "text"}
    assert ev["kind"] == kind
    assert ev["mood"] == mood
    assert kind in EVENT_KINDS and mood in EVENT_MOODS
    assert isinstance(ev["text"], str) and ev["text"].strip()


# ---------- Mặc định & cấu hình env ----------

def test_mac_dinh_dung_25p_nghi_30p_nuoc_va_min_gap():
    care = CareSchedule()
    assert care.break_seconds == DEFAULT_BREAK_MINUTES * 60.0 == 1500.0
    assert care.water_seconds == DEFAULT_WATER_MINUTES * 60.0 == 1800.0
    assert care.min_gap_seconds == DEFAULT_MIN_GAP_SECONDS == 600.0


def test_doc_cau_hinh_tu_env(monkeypatch):
    monkeypatch.setenv("AI_CARE_WATER_MINUTES", "12")
    monkeypatch.setenv("AI_CARE_BREAK_MINUTES", "20")
    care = CareSchedule()
    assert care.water_seconds == 720.0
    assert care.break_seconds == 1200.0


def test_env_rac_hoac_ngoai_khoang_thi_ve_mac_dinh(monkeypatch):
    monkeypatch.setenv("AI_CARE_WATER_MINUTES", "khong-phai-so")
    monkeypatch.setenv("AI_CARE_BREAK_MINUTES", "9999")
    care = CareSchedule()
    assert care.water_seconds == DEFAULT_WATER_MINUTES * 60.0
    assert care.break_seconds == DEFAULT_BREAK_MINUTES * 60.0


def test_tham_so_khoi_tao_khong_hop_le_bao_loi():
    for bad in (0, -5, float("nan"), float("inf"), True, "30", None):
        if bad is None:
            continue
        with pytest.raises(ValueError):
            CareSchedule(water_minutes=bad)
        with pytest.raises(ValueError):
            CareSchedule(break_minutes=bad)
    for bad_gap in (-1, float("nan"), float("inf"), True, "10"):
        with pytest.raises(ValueError):
            CareSchedule(min_gap_seconds=bad_gap)


# ---------- Chào mở phiên ----------

def test_lan_dau_ranh_tra_greeting_mood_care_va_chi_1_lan():
    care = CareSchedule()
    ev = care.update(100.0)
    _assert_event_shape(ev, "greeting", "care")
    assert ev["text"] in GREETING_TEXTS
    assert care.update(100.1) is None
    assert care.update(500.0) is None


def test_snooze_hoac_busy_luc_dau_thi_chua_chao_va_chua_tinh_gio():
    care = CareSchedule()
    assert care.update(0.0, snoozed=True) is None
    assert care.update(10.0, busy=True) is None
    ev = care.update(20.0)
    _assert_event_shape(ev, "greeting", "care")
    # Mốc 25p tính từ lúc bắt đầu chào (20s), không phải từ 0
    assert care.update(1519.0) is None
    ev_break = care.update(1520.0)
    _assert_event_shape(ev_break, "break", "break")


# ---------- Nhịp nghỉ 25 phút (gộp uống nước + vươn vai + nhìn xa) ----------

def test_den_25p_nghi_tra_break_du_3_y_va_chi_mot_cau():
    care = CareSchedule()
    care.update(0.0)
    assert care.update(1499.9) is None
    ev = care.update(1500.0)
    _assert_event_shape(ev, "break", "break")
    assert ev["text"] in BREAK_TEXTS
    assert "nước" in ev["text"]
    assert "vai" in ev["text"]
    assert "xa" in ev["text"]
    assert care.update(1500.1) is None
    ev2 = care.update(3000.0)
    _assert_event_shape(ev2, "break", "break")


def test_moi_cau_break_deu_du_nuoc_vuon_vai_nhin_xa():
    assert len(BREAK_TEXTS) >= 3
    for text in BREAK_TEXTS:
        assert "nước" in text
        assert "vai" in text
        assert "xa" in text
        assert "giây" in text


# ---------- Nhắc nước trước giờ nghỉ khi cấu hình nước ngắn hơn ----------

def test_nuoc_ngan_hon_nghi_thi_ra_water_va_xoay_vong_cau():
    care = CareSchedule(water_minutes=10, break_minutes=60)
    care.update(0.0)
    seen = []
    for minute in (10, 20, 30, 40):
        ev = care.update(minute * 60.0)
        _assert_event_shape(ev, "water", "water")
        assert "nước" in ev["text"]
        seen.append(ev["text"])
    assert seen[:3] == list(WATER_TEXTS)
    assert seen[3] == WATER_TEXTS[0]


def test_trung_lich_nuoc_va_nghi_thi_gop_thanh_mot_cau_break():
    care = CareSchedule(water_minutes=25, break_minutes=25)
    care.update(0.0)
    ev = care.update(1500.0)
    _assert_event_shape(ev, "break", "break")
    # Không xả thêm 1 câu water ngay sau đó
    assert care.update(1500.1) is None
    # Cả 2 mốc đã dời lại đồng bộ → đúng 25p sau mới có 1 câu break nữa
    assert care.update(2999.0) is None
    ev2 = care.update(3000.0)
    _assert_event_shape(ev2, "break", "break")


def test_water_den_han_nhung_chua_du_gian_cach_thi_hoan_lai_roi_moi_noi():
    care = CareSchedule()  # water 30p, break 25p, gap 10p
    care.update(0.0)
    ev_break = care.update(1500.0)
    _assert_event_shape(ev_break, "break", "break")
    # Water 30p đến hạn nhưng mới 5p sau break (<10p) → hoãn, không mất lịch
    assert care.update(1800.0) is None
    assert care.update(2099.9) is None
    ev_water = care.update(2100.0)
    _assert_event_shape(ev_water, "water", "water")
    # Đã nói nước xong thì không nói liền nhau; tới mốc break kế (3000s) mới nói tiếp
    assert care.update(2100.1) is None
    assert care.update(2999.0) is None
    ev_break2 = care.update(3000.0)
    _assert_event_shape(ev_break2, "break", "break")
    assert care.update(3000.1) is None
    # Water kế = 2100 + 1800 = 3900 (15 phút sau break → đủ giãn cách nên được nói)
    assert care.update(3899.0) is None
    ev_water2 = care.update(3900.0)
    _assert_event_shape(ev_water2, "water", "water")


# ---------- Busy / Snooze / trôi giờ ----------

def test_busy_khi_da_den_han_thi_khong_noi_va_khi_ranh_chi_gop_1_cau():
    care = CareSchedule()
    care.update(0.0)
    assert care.update(1500.0, busy=True) is None
    assert care.update(3000.0, busy=True) is None
    assert care.update(5000.0, busy=True) is None
    ev = care.update(5000.1)
    _assert_event_shape(ev, "break", "break")
    # Không xả bù 2-3 câu cũ
    assert care.update(5000.2) is None
    assert care.update(6500.0) is None
    ev2 = care.update(6501.0)
    _assert_event_shape(ev2, "break", "break")


def test_snooze_chan_ca_loi_nhac_va_khong_xa_backlog():
    care = CareSchedule()
    care.update(0.0)
    for t in (1500.0, 2000.0, 4000.0, 5000.0):
        assert care.update(t, snoozed=True) is None
    ev = care.update(5001.0)
    _assert_event_shape(ev, "break", "break")
    assert care.update(5002.0) is None


def test_dong_ho_nhay_lui_thi_neo_lai_moc_khong_kẹt_vinh_vien():
    care = CareSchedule()
    care.update(100.0)
    ev = care.update(1600.0)  # 100 + 1500 → break
    _assert_event_shape(ev, "break", "break")
    # Nhảy lùi thời gian (máy sleep/reset)
    assert care.update(1000.0) is None
    snap = care.snapshot(1000.0)
    assert snap["break_remaining"] == 1500.0
    assert snap["water_remaining"] == 1800.0
    assert care.update(2499.0) is None
    ev2 = care.update(2500.0)
    _assert_event_shape(ev2, "break", "break")


# ---------- Tạm biệt & reset ----------

def test_tam_biet_1_lan_ton_trong_busy_snooze_va_dung_han_gio():
    care = CareSchedule()
    care.update(0.0)
    assert care.goodbye(100.0, busy=True) is None
    assert care.goodbye(100.0, snoozed=True) is None
    ev = care.goodbye(120.0)
    _assert_event_shape(ev, "goodbye", "care")
    assert ev["text"] in GOODBYE_TEXTS
    assert "ngủ" in ev["text"]
    assert care.goodbye(130.0) is None
    assert care.update(5000.0) is None
    assert care.update(5000.0, busy=True) is None


def test_reset_bat_dau_phien_moi_va_chao_lai():
    care = CareSchedule()
    care.update(0.0)
    care.goodbye(100.0)
    assert care.update(200.0) is None
    care.reset()
    ev = care.update(300.0)
    _assert_event_shape(ev, "greeting", "care")
    assert care.snapshot(300.0)["started"] is True
    assert care.snapshot(300.0)["finished"] is False


# ---------- Snapshot & kiểm tra đầu vào ----------

def test_snapshot_phut_con_lai_va_kep_khong_am():
    care = CareSchedule()
    snap0 = care.snapshot(0.0)
    assert snap0 == {
        "started": False,
        "finished": False,
        "water_remaining": None,
        "break_remaining": None,
    }
    care.update(0.0)
    snap1 = care.snapshot(300.0)
    assert snap1["started"] is True
    assert snap1["break_remaining"] == 1200.0
    assert snap1["water_remaining"] == 1500.0
    # Đến hạn mà chưa xử lý thì clamp về 0, không âm
    snap2 = care.snapshot(99999.0)
    assert snap2["break_remaining"] == 0.0
    assert snap2["water_remaining"] == 0.0


def test_now_khong_hop_le_bao_loi():
    care = CareSchedule()
    for bad in (float("nan"), float("inf"), float("-inf"), True, "10", None):
        with pytest.raises(ValueError):
            care.update(bad)
        with pytest.raises(ValueError):
            care.goodbye(bad)
        with pytest.raises(ValueError):
            care.snapshot(bad)


def test_moi_cau_cham_soc_la_loi_thuong_khong_chan_doan_y_khoa():
    all_texts = GREETING_TEXTS + WATER_TEXTS + BREAK_TEXTS + GOODBYE_TEXTS
    assert len(GREETING_TEXTS) >= 2 and len(WATER_TEXTS) >= 3 and len(GOODBYE_TEXTS) >= 2
    for text in all_texts:
        assert isinstance(text, str) and text.strip()
        assert len(text) <= 240
        low = text.lower()
        for banned in ("uống thuốc", "uống kháng sinh", "paracetamol", "chẩn đoán", "bệnh"):
            assert banned not in low
    assert math.isfinite(CareSchedule().min_gap_seconds)


def test_cac_cau_deu_xung_co_con_khong_xung_robot_va_hoi_han_be():
    all_texts = GREETING_TEXTS + WATER_TEXTS + BREAK_TEXTS + GOODBYE_TEXTS
    for text in all_texts:
        low = text.lower()
        assert "Robot" not in text
        assert "cô" in low and "con" in low, text
        assert len(text) <= 160, f"mẫu cần ngắn để cache cloud: {len(text)}"
    for text in GREETING_TEXTS + WATER_TEXTS + BREAK_TEXTS:
        low = text.lower()
        assert any(q in low for q in ("hong", "nè", "chưa", "không")), text
    for text in GREETING_TEXTS:
        assert "hôm nay con" in text.lower() or "con yêu" in text.lower()


def test_cau_chao_hoi_hom_nay_hoc_gi_khong_nhac_mon_hay_do_vui():
    for text in GREETING_TEXTS:
        low = text.lower()
        assert "hôm nay con" in low and "học" in low, text
        for banned in ("toán", "đố vui", "câu đố", "tiếng anh"):
            assert banned not in low, text
