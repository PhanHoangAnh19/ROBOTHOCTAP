"""Test chính sách nhắc nhở/khen (ai/feedback/nudge_policy.py) — thuần, không cần camera."""

import pytest

from ai.feedback.nudge_policy import (
    ACTION_SNOOZED,
    ACTION_VISUAL,
    ACTION_VOICE,
    NudgePolicy,
)


def make_policy(**kwargs):
    return NudgePolicy(**kwargs)


# ---------- Nhắc nhở cơ bản ----------

def test_lan_dau_tieng_noi_va_lan_hai_sau_khoang_lang_3_phut():
    policy = make_policy()
    assert policy.decide_nudge("posture", 100.0) == ACTION_VOICE
    # chưa hết khoảng lặng 180s → chỉ viền sáng
    assert policy.decide_nudge("posture", 279.0) == ACTION_VISUAL
    assert policy.decide_nudge("posture", 280.0) == ACTION_VOICE


def test_khoang_lang_mac_dinh_180_giay():
    policy = make_policy()
    assert policy.quiet_gap == 180.0
    assert policy.repeat_window == 1800.0
    assert policy.global_voice_window == 900.0
    assert policy.global_voice_limit == 3


def test_lan_thu_ba_cung_loai_trong_30_phut_chi_sang_den():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.decide_nudge("posture", 280.0)
    decision = policy.decide("posture", 460.0)
    assert decision.action == "visual"
    assert decision.reason == "repeat_limit"
    assert policy.decide_nudge("posture", 460.0) == ACTION_VISUAL


def test_qua_30_phut_thi_dem_lai_tu_dau():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.decide_nudge("posture", 280.0)
    assert policy.decide_nudge("posture", 460.0) == ACTION_VISUAL
    # tại 1961: mốc 100 đã ra khỏi cửa sổ 1800s, chỉ còn 280 trong cửa sổ
    assert policy.decide_nudge("posture", 1961.0) == ACTION_VOICE


def test_hai_loai_khac_nhau_van_bi_khoang_lang_chan():
    policy = make_policy()
    assert policy.decide_nudge("posture", 100.0) == ACTION_VOICE
    # khác loại nhưng chỉ 1s sau → chỉ viền sáng, không nói dội
    assert policy.decide_nudge("drowsy", 101.0) == ACTION_VISUAL


def test_sau_khoang_lang_thi_loai_khac_duoc_noi():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    assert policy.decide_nudge("drowsy", 281.0) == ACTION_VOICE


def test_co_khan_cap_bo_qua_khoang_lang():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    assert policy.decide_nudge("escalation", 101.0, critical=True) == ACTION_VOICE


# ---------- Snooze ----------

def test_toggle_snooze_bat_va_tat():
    policy = make_policy()
    assert policy.toggle_snooze(100.0) == pytest.approx(300.0)
    assert policy.snooze_remaining(130.0) == pytest.approx(270.0)
    assert policy.toggle_snooze(130.0) == 0.0
    assert policy.snooze_remaining(131.0) == 0.0


def test_snooze_chan_nhac_thuong_nhung_khong_chan_khan_cap():
    policy = make_policy()
    policy.toggle_snooze(100.0, duration=60.0)
    assert policy.decide_nudge("posture", 110.0) == ACTION_SNOOZED
    assert policy.decide_nudge("escalation", 110.0, critical=True) == ACTION_VOICE


def test_snooze_het_han_thi_noi_lai():
    policy = make_policy()
    policy.toggle_snooze(100.0, duration=60.0)
    assert policy.snooze_remaining(160.0) == 0.0
    assert policy.decide_nudge("posture", 161.0) == ACTION_VOICE


def test_snooze_duration_khong_hop_le_thi_tat():
    policy = make_policy()
    policy.toggle_snooze(100.0)
    assert policy.toggle_snooze(101.0, duration=0) == 0.0


# ---------- Khen khi bé tự chỉnh ----------

def test_khen_khi_tu_ngoi_thang_sau_canh_bao():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    assert policy.on_posture_update(False, 100.5) is None
    praise = policy.on_posture_update(True, 102.0)
    assert praise and "ngồi thẳng" in praise.lower()


def test_khen_ngay_ca_khi_be_tu_chinh_rat_nhanh():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.on_posture_update(False, 100.1)
    # bé nghe nhắc xong ngồi thẳng lại trong 1 giây → vẫn phải được khen
    praise = policy.on_posture_update(True, 101.0)
    assert praise and "ngồi thẳng" in praise.lower()


def test_khong_khen_khi_chua_co_canh_bao_nao():
    policy = make_policy()
    policy.on_posture_update(False, 100.0)
    assert policy.on_posture_update(True, 105.0) is None


def test_khen_toi_da_mot_lan_moi_2_phut():
    policy = make_policy()
    # Cảnh báo tư thế đầu tiên chỉ hiện hình (vì đang trong khoảng lặng của "drowsy")
    assert policy.decide_nudge("drowsy", 100.0) == ACTION_VOICE
    assert policy.decide_nudge("posture", 101.0) == ACTION_VISUAL
    policy.on_posture_update(False, 101.2)
    assert policy.on_posture_update(True, 102.0) is not None

    # Cảnh báo tư thế mới (chỉ viền sáng) ngay sau đó → bé chỉnh nhanh vẫn chưa được khen
    assert policy.decide_nudge("posture", 110.0) == ACTION_VISUAL
    policy.on_posture_update(False, 110.2)
    assert policy.on_posture_update(True, 111.0) is None  # mới 9s sau lần khen trước

    # Sau 2 phút kể từ lần khen trước thì được khen lại
    assert policy.decide_nudge("posture", 300.0) == ACTION_VOICE
    policy.on_posture_update(False, 300.2)
    assert policy.on_posture_update(True, 301.0) is not None


def test_khen_khong_lam_dai_cooldown_nhac():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.on_posture_update(False, 100.5)
    policy.on_posture_update(True, 102.0)
    # lời khen không được tính là "đã nhắc" trong cửa sổ lặp
    assert policy.snapshot(103.0)["spoken_in_window"] == 1


def test_khen_sau_canh_bao_qua_cu_thi_khong_khen():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.on_posture_update(False, 100.5)
    assert policy.on_posture_update(True, 400.0) is None


# ---------- Báo nhầm ----------

def test_lat_qua_nhanh_bi_coi_la_nghi_bao_nham():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    info = policy.check_false_alarm_recovery("posture", 100.3)
    assert info["false_alarm"] is True
    assert info["reason"] == "instant_flip"
    assert info["count"] == 1
    assert info["reply"]


def test_be_thuc_su_doi_tu_the_la_phuc_hoi_nhanh():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    info = policy.check_false_alarm_recovery("posture", 101.0, moved=True)
    assert info["false_alarm"] is False
    assert info["reason"] == "fast_recovery"
    assert policy.false_alarm_count == 0


def test_khong_di_chuyen_ma_phan_quyet_lat_la_bao_nham():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    info = policy.check_false_alarm_recovery("posture", 101.0, moved=False)
    assert info["false_alarm"] is True
    assert info["reason"] == "flip_without_motion"


def test_kiem_tra_qua_muon_thi_khong_ket_luan():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    info = policy.check_false_alarm_recovery("posture", 110.0, moved=False)
    assert info["false_alarm"] is False
    assert info["reason"] == "too_late"


def test_chua_co_canh_bao_thi_khong_co_gi():
    policy = make_policy()
    info = policy.check_false_alarm_recovery("no_face", 100.0)
    assert info["reason"] == "no_alert"
    assert info["count"] == 0


def test_no_face_co_nguong_2_giay_va_chua_du_bang_chung_thi_suspect():
    policy = make_policy()
    policy.decide_nudge("no_face", 100.0)
    info = policy.check_false_alarm_recovery("no_face", 101.8)
    assert info["false_alarm"] is False
    assert info["reason"] == "unlabeled"


def test_bao_nham_chi_dem_mot_lan():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.check_false_alarm_recovery("posture", 100.2)
    second = policy.check_false_alarm_recovery("posture", 100.3)
    assert second["reason"] == "no_alert"
    assert policy.false_alarm_count == 1


def test_recovery_summary_co_du_cac_nhom():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.check_false_alarm_recovery("posture", 101.0, moved=True)
    policy.decide_nudge("posture", 200.0)
    policy.check_false_alarm_recovery("posture", 200.2)
    summary = policy.recovery_summary()
    assert summary["fast_recovery"] == 1
    assert summary["suspect"] == 1
    assert summary["false_alarm_count"] == 1


# ---------- Đồng hồ / reset / validate ----------

def test_dong_ho_nhay_lui_thi_xoa_moc_cu():
    policy = make_policy()
    policy.decide_nudge("posture", 1000.0)
    # máy sleep/reset làm monotonic nhỏ đi → phải nói lại được, không im vĩnh viễn
    assert policy.decide_nudge("posture", 10.0) == ACTION_VOICE


def test_reset_xoa_sach_trang_thai():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.toggle_snooze(100.0)
    policy.reset()
    assert policy.snooze_remaining(101.0) == 0.0
    assert policy.false_alarm_count == 0
    assert policy.decide_nudge("posture", 102.0) == ACTION_VOICE


def test_tham_so_khong_hop_le_thi_bao_loi():
    with pytest.raises(ValueError):
        NudgePolicy(quiet_gap_seconds=-1)
    with pytest.raises(ValueError):
        NudgePolicy(repeat_limit=0)
    with pytest.raises(ValueError):
        NudgePolicy(global_voice_limit=0)
    with pytest.raises(ValueError):
        NudgePolicy(global_voice_window_seconds=-1)


def test_preview_khong_ghi_nhan_cho_den_khi_commit():
    policy = make_policy()
    preview = policy.decide_nudge("posture", 100.0, commit=False)
    assert preview == ACTION_VOICE
    assert policy.snapshot(100.0)["spoken_in_window"] == 0
    # vì TTS lỗi/đầy hàng đợi nên chưa commit → lần sau vẫn được nói
    assert policy.decide_nudge("posture", 100.0, commit=False) == ACTION_VOICE
    assert policy.decide_nudge("posture", 100.0, commit=True) == ACTION_VOICE
    assert policy.snapshot(100.0)["spoken_in_window"] == 1


def test_preview_khi_bi_khoang_lang_khong_doi_trang_thai():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    assert policy.decide_nudge("drowsy", 101.0, commit=False) == ACTION_VISUAL
    assert policy.decide_nudge("drowsy", 281.0, commit=True) == ACTION_VOICE


def test_preview_loi_khen_khong_xoay_vong_cau():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    pre = policy.decide("posture", 102.0, is_self_correction=True, commit=False)
    real = policy.decide("posture", 102.0, is_self_correction=True, commit=True)
    assert pre.speaks() and real.speaks()
    assert pre.text == real.text
    # và lần khen này đã tính vào hạn mức
    assert policy.decide("posture", 103.0, is_self_correction=True).action != "speak"


def test_snapshot_du_truong_cho_hud():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    snap = policy.snapshot(101.0)
    assert snap["voice_gap_remaining"] == pytest.approx(179.0)
    assert snap["spoken_in_window"] == 1
    assert snap["spoken_global_window"] == 1
    assert snap["global_voice_remaining"] == 2
    assert "posture" in snap["alert_types"]


# ---------- Giới hạn tổng 3 lần nói / 15 phút ----------

def test_gioi_han_3_lan_noi_moi_loai_khac_nhau_trong_15_phut():
    policy = make_policy()
    assert policy.decide_nudge("posture", 100.0) == ACTION_VOICE
    assert policy.decide_nudge("drowsy", 280.0) == ACTION_VOICE
    assert policy.decide_nudge("focus", 460.0) == ACTION_VOICE
    # lần thứ 4 (đủ khoảng lặng 180s, khác loại) → chỉ viền sáng vì chạm trần 3/15 phút
    decision = policy.decide("no_face", 640.0)
    assert decision.action == "visual"
    assert decision.reason == "global_limit"
    assert policy.decide_nudge("no_face", 640.0) == ACTION_VISUAL
    assert policy.snapshot(640.0)["spoken_global_window"] == 3
    assert policy.snapshot(640.0)["global_voice_remaining"] == 0


def test_gioi_han_toan_cuc_het_han_sau_15_phut():
    policy = make_policy()
    assert policy.decide_nudge("posture", 100.0) == ACTION_VOICE
    assert policy.decide_nudge("drowsy", 280.0) == ACTION_VOICE
    assert policy.decide_nudge("focus", 460.0) == ACTION_VOICE
    assert policy.decide_nudge("no_face", 640.0) == ACTION_VISUAL
    # tại 1001: mốc 100 đã ra khỏi cửa sổ 900s, còn 2 lần nói → được nói lại
    assert policy.decide_nudge("no_face", 1001.0) == ACTION_VOICE


def test_gioi_han_toan_cuc_khong_chan_khan_cap_D6():
    policy = make_policy()
    assert policy.decide_nudge("posture", 100.0) == ACTION_VOICE
    assert policy.decide_nudge("drowsy", 280.0) == ACTION_VOICE
    assert policy.decide_nudge("focus", 460.0) == ACTION_VOICE
    assert policy.decide_nudge("no_face", 640.0) == ACTION_VISUAL
    assert policy.decide_nudge("escalation", 641.0, critical=True) == ACTION_VOICE


def test_canh_bao_bi_gioi_han_van_ghi_nhan_de_xin_loi_bao_nham():
    policy = make_policy()
    assert policy.decide_nudge("posture", 100.0) == ACTION_VOICE
    assert policy.decide_nudge("drowsy", 280.0) == ACTION_VOICE
    assert policy.decide_nudge("focus", 460.0) == ACTION_VOICE
    assert policy.decide_nudge("no_face", 640.0) == ACTION_VISUAL
    info = policy.check_false_alarm_recovery("no_face", 640.2)
    assert info["false_alarm"] is True
    assert info["reason"] == "instant_flip"


def test_preview_bien_gioi_han_toan_cuc_khong_tieu_quota():
    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.decide_nudge("drowsy", 280.0)
    policy.decide_nudge("focus", 460.0)
    assert policy.decide_nudge("no_face", 640.0, commit=False) == ACTION_VISUAL
    assert policy.snapshot(640.0)["spoken_global_window"] == 3
    # không commit thì không ghi cảnh báo → chưa có gì để kiểm tra báo nhầm
    assert policy.check_false_alarm_recovery("no_face", 640.2)["reason"] == "no_alert"


def test_nhan_tieng_viet_cho_ly_do_gioi_han_toan_cuc():
    policy = make_policy()
    decision = policy.decide("focus", 100.0, critical=True)
    assert policy.label(decision) == "cờ khẩn cấp"
    assert policy.label(policy.decide("drowsy", 101.0, commit=True)) == "chưa hết khoảng lặng"


def test_loi_khen_va_xin_loi_deu_xung_co_con_khong_xung_robot():
    from ai.feedback.nudge_policy import APOLOGY_TEXTS, PRAISE_TEXTS

    for text in PRAISE_TEXTS + APOLOGY_TEXTS:
        assert "Robot" not in text
        assert "cô" in text.lower() and "con" in text.lower(), text

    policy = make_policy()
    policy.decide_nudge("posture", 100.0)
    policy.on_posture_update(False, 100.5)
    praise = policy.on_posture_update(True, 102.0)
    assert "Robot" not in praise and "cô" in praise.lower()

    policy2 = make_policy()
    policy2.decide_nudge("posture", 100.0)
    info = policy2.check_false_alarm_recovery("posture", 100.2)
    assert info["false_alarm"] is True
    assert "Robot" not in info["reply"] and "cô" in info["reply"].lower()
