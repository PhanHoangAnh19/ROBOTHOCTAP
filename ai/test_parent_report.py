"""Test báo cáo tình hình học tập & sức khỏe gửi Ba Mẹ (ai/feedback/parent_report.py) — thuần, fake-clock."""

import inspect
import json

import pytest

from ai.feedback.parent_report import (
    DEFAULT_COOLDOWN_SECONDS,
    DEFAULT_DISTRACTION_THRESHOLD,
    DEFAULT_DROWSY_THRESHOLD,
    DEFAULT_ESCALATION_COOLDOWN_SECONDS,
    DEFAULT_IDLE_SECONDS,
    DEFAULT_LONG_SIT_MINUTES,
    DEFAULT_PERIODIC_SECONDS,
    DEFAULT_POSTURE_THRESHOLD,
    DEFAULT_WINDOW_SECONDS,
    FLAG_DISTRACTION_REPEATED,
    FLAG_DROWSY_REPEATED,
    FLAG_ESCALATION,
    FLAG_LONG_SITTING,
    FLAG_POSTURE_REPEATED,
    HEALTH_FLAG_ORDER,
    POSTURE_LABELS,
    REPORT_KEYS,
    SUMMARY_MAX_CHARS,
    ParentReportTracker,
)

T0 = 1000.0


def _tracker(**kwargs):
    defaults = dict(
        window_seconds=1800.0,
        cooldown_seconds=900.0,
        escalation_cooldown_seconds=300.0,
        posture_threshold=3,
        drowsy_threshold=2,
        distraction_threshold=4,
        long_sit_minutes=45.0,
        idle_seconds=600.0,
    )
    defaults.update(kwargs)
    return ParentReportTracker(**defaults)


# ---------- Mặc định, env & kiểm tra tham số ----------


def test_mac_dinh_dung_hang_so_an_toan():
    tracker = ParentReportTracker()
    assert tracker.window_seconds == DEFAULT_WINDOW_SECONDS == 1800.0
    assert tracker.cooldown_seconds == DEFAULT_COOLDOWN_SECONDS == 900.0
    assert tracker.escalation_cooldown_seconds == DEFAULT_ESCALATION_COOLDOWN_SECONDS == 300.0
    assert tracker.posture_threshold == DEFAULT_POSTURE_THRESHOLD == 3
    assert tracker.drowsy_threshold == DEFAULT_DROWSY_THRESHOLD == 2
    assert tracker.distraction_threshold == DEFAULT_DISTRACTION_THRESHOLD == 4
    assert tracker.long_sit_minutes == DEFAULT_LONG_SIT_MINUTES == 45.0
    assert tracker.idle_seconds == DEFAULT_IDLE_SECONDS == 600.0
    assert DEFAULT_PERIODIC_SECONDS == 1800.0
    assert SUMMARY_MAX_CHARS == 400


def test_doc_cau_hinh_tu_env(monkeypatch):
    monkeypatch.setenv("AI_PARENT_ALERT_WINDOW_SECONDS", "900")
    monkeypatch.setenv("AI_PARENT_ALERT_COOLDOWN_SECONDS", "300")
    monkeypatch.setenv("AI_PARENT_ESCALATION_COOLDOWN_SECONDS", "60")
    monkeypatch.setenv("AI_PARENT_POSTURE_THRESHOLD", "5")
    monkeypatch.setenv("AI_PARENT_DROWSY_THRESHOLD", "4")
    monkeypatch.setenv("AI_PARENT_DISTRACTION_THRESHOLD", "7")
    monkeypatch.setenv("AI_PARENT_LONG_SIT_MINUTES", "60")
    monkeypatch.setenv("AI_PARENT_IDLE_SECONDS", "120")
    tracker = ParentReportTracker()
    assert tracker.window_seconds == 900.0
    assert tracker.cooldown_seconds == 300.0
    assert tracker.escalation_cooldown_seconds == 60.0
    assert tracker.posture_threshold == 5
    assert tracker.drowsy_threshold == 4
    assert tracker.distraction_threshold == 7
    assert tracker.long_sit_minutes == 60.0
    assert tracker.idle_seconds == 120.0


def test_env_rac_hoac_ngoai_khoang_ve_mac_dinh(monkeypatch):
    monkeypatch.setenv("AI_PARENT_ALERT_WINDOW_SECONDS", "khong-phai-so")
    monkeypatch.setenv("AI_PARENT_POSTURE_THRESHOLD", "9999")
    monkeypatch.setenv("AI_PARENT_ALERT_COOLDOWN_SECONDS", "-5")
    monkeypatch.setenv("AI_PARENT_LONG_SIT_MINUTES", "1")
    tracker = ParentReportTracker()
    assert tracker.window_seconds == DEFAULT_WINDOW_SECONDS
    assert tracker.cooldown_seconds == DEFAULT_COOLDOWN_SECONDS
    assert tracker.long_sit_minutes == DEFAULT_LONG_SIT_MINUTES
    assert tracker.posture_threshold == DEFAULT_POSTURE_THRESHOLD


def test_tham_so_khoi_tao_khong_hop_le_bao_loi():
    for bad in (0, -5, float("nan"), float("inf"), True, "30"):
        with pytest.raises(ValueError):
            _tracker(window_seconds=bad)
        with pytest.raises(ValueError):
            _tracker(long_sit_minutes=bad)
        with pytest.raises(ValueError):
            _tracker(idle_seconds=bad)
    for bad in (-1, float("nan"), float("inf"), True, "10"):
        with pytest.raises(ValueError):
            _tracker(cooldown_seconds=bad)
        with pytest.raises(ValueError):
            _tracker(escalation_cooldown_seconds=bad)
    for bad in (0, -1, 1.5, True, "3"):
        with pytest.raises(ValueError):
            _tracker(posture_threshold=bad)
        with pytest.raises(ValueError):
            _tracker(drowsy_threshold=bad)
        with pytest.raises(ValueError):
            _tracker(distraction_threshold=bad)


# ---------- Ghi nhận sự kiện & báo cáo cơ bản ----------


def test_bao_cao_rong_dung_12_truong_va_an_toan():
    tracker = _tracker()
    report = tracker.build_report(T0)
    assert tuple(report.keys()) == REPORT_KEYS
    assert report["duration_minutes"] == 0.0
    assert report["posture_alerts"] == 0
    assert report["drowsy_alerts"] == 0
    assert report["distracted_alerts"] == 0
    assert report["water_breaks"] == 0
    assert report["eye_breaks"] == 0
    assert report["study_turns"] == 0
    assert report["pages_read"] == 0
    assert report["subjects_studied"] == []
    assert report["health_flags"] == []
    assert report["needs_parent_attention"] is False
    assert isinstance(report["summary_text"], str)
    assert 0 < len(report["summary_text"]) <= SUMMARY_MAX_CHARS
    assert tracker.has_activity() is False
    json.dumps(report, ensure_ascii=False)  # gửi BE được ngay


def test_ghi_nhan_du_cac_su_kien_va_build_report_khong_doi_trang_thai():
    tracker = _tracker()
    tracker.record_posture("Gập cổ > 25°", now=T0)
    tracker.record_posture("Lệch vai > 10°", now=T0 + 5)
    tracker.record_posture("Cúi sát bàn < 25cm", now=T0 + 10)
    tracker.record_attention("DROWSY", now=T0 + 15)
    tracker.record_attention("DISTRACTED", now=T0 + 16)
    tracker.record_attention("NO_FACE", now=T0 + 17)
    tracker.record_water(now=T0 + 20)
    tracker.record_break(now=T0 + 30)
    tracker.record_study_turn("co_minh", "Toán", had_page=True, now=T0 + 40)
    tracker.record_study_turn("co_lan", "Tiếng Việt", had_page=False, now=T0 + 50)
    tracker.record_study_turn("co_minh", "toán", had_page=True, now=T0 + 60)

    report = tracker.build_report(T0 + 120)
    assert report["duration_minutes"] == 2.0
    assert report["posture_alerts"] == 3
    assert report["drowsy_alerts"] == 1
    assert report["distracted_alerts"] == 2  # DISTRACTED + NO_FACE
    assert report["water_breaks"] == 1
    assert report["eye_breaks"] == 1
    assert report["study_turns"] == 3
    assert report["pages_read"] == 2
    assert report["subjects_studied"] == ["Toán", "Tiếng Việt"]
    assert report["health_flags"] == [FLAG_POSTURE_REPEATED]
    assert report["needs_parent_attention"] is True
    assert "3 lần" in report["summary_text"]
    assert "gập cổ" in report["summary_text"]  # 2/3 lỗi là gập cổ
    assert "uống nước 1 lần" in report["summary_text"]
    # build_report lần 2 không reset/không đổi số liệu
    assert tracker.build_report(T0 + 120) == report


def test_phan_loai_tu_the_va_khong_luu_chuoi_goc():
    sentinel = "Ở lớp con bị bạn đánh và con rất buồn"
    tracker = _tracker(posture_threshold=100)
    tracker.record_posture("Gập cổ > 25°", now=T0)
    tracker.record_posture("gap co nhieu", now=T0)
    tracker.record_posture("Lệch vai > 10°", now=T0)
    tracker.record_posture("cúi sát bàn", now=T0)
    tracker.record_posture(sentinel, now=T0)
    tracker.record_posture(None, now=T0)
    tracker.record_posture("kiểu lỗi lạ khác", now=T0)

    report = tracker.build_report(T0 + 60)
    assert report["posture_alerts"] == 7
    blob = json.dumps(report, ensure_ascii=False) + json.dumps(tracker.lifetime_snapshot(), ensure_ascii=False)
    assert sentinel not in blob
    assert "bị bạn đánh" not in blob
    # Lý do lạ bị quy về 'other' -> dominant là 'other' (2/2 gập cổ, 1 lệch, 1 cúi, 3 khác)
    assert "tư thế chưa chuẩn" in report["summary_text"]


def test_record_attention_chuẩn_hoa_va_bo_qua_gia_tri_la():
    tracker = _tracker()
    tracker.record_attention("drowsy", now=T0)
    tracker.record_attention("buồn ngủ", now=T0)
    tracker.record_attention("DISTRACTED", now=T0)
    tracker.record_attention("away", now=T0)
    tracker.record_attention("no_face", now=T0)
    tracker.record_attention("không hợp lệ", now=T0)
    tracker.record_attention(None, now=T0)
    report = tracker.build_report(T0 + 1)
    assert report["drowsy_alerts"] == 2
    assert report["distracted_alerts"] == 3
    assert tracker.has_activity() is True


def test_mon_hoc_duoc_lam_sach_gioi_han_va_dedupe():
    tracker = _tracker()
    long_subject = "Toán " + "x" * 80 + "!!@#"
    tracker.record_study_turn("co_minh", "  Toán  6  ", now=T0)
    tracker.record_study_turn("co_minh", "toán 6", now=T0)
    tracker.record_study_turn("co_lan", long_subject, now=T0)
    tracker.record_study_turn("co_lan", None, now=T0)
    tracker.record_study_turn("co_lan", "", now=T0)
    report = tracker.build_report(T0 + 10)
    assert report["study_turns"] == 5
    assert report["subjects_studied"][0] == "Toán 6"
    assert len(report["subjects_studied"]) == 2
    assert len(report["subjects_studied"][1]) <= 40
    assert "!!@#" not in report["subjects_studied"][1]
    assert report["pages_read"] == 0


def test_record_escalation_khong_nhan_loi_be():
    params = list(inspect.signature(ParentReportTracker.record_escalation).parameters)
    assert params == ["self", "now"]
    tracker = _tracker()
    with pytest.raises(TypeError):
        tracker.record_escalation("Ở lớp con bị bạn đánh", T0)  # type: ignore[call-arg]
    tracker.record_escalation(now=T0)
    report = tracker.build_report(T0 + 5)
    assert report["health_flags"][0] == FLAG_ESCALATION
    assert report["needs_parent_attention"] is True
    assert "không lưu lời con nói" in report["summary_text"]
    assert "bị bạn đánh" not in json.dumps(report, ensure_ascii=False)


def test_thoi_luong_phien_do_tu_su_kien_dau_tien():
    tracker = _tracker()
    tracker.record_study_turn(None, "Toán", now=T0)
    assert tracker.build_report(T0 + 90)["duration_minutes"] == 1.5
    assert tracker.build_report(T0 + 120)["duration_minutes"] == 2.0
    # Gọi now trước rồi record không truyền now: neo theo mốc gần nhất
    tracker2 = _tracker()
    tracker2.health_warning_needed(T0)
    tracker2.record_study_turn(None, "Toán")
    assert tracker2.build_report(T0 + 60)["duration_minutes"] == 1.0


def test_su_kien_truoc_khi_co_dong_ho_van_duoc_neo_dung():
    tracker = _tracker()
    tracker.record_study_turn(None, "Toán")
    tracker.record_posture("Gập cổ")
    report = tracker.build_report(T0)
    assert report["duration_minutes"] == 0.0
    assert report["study_turns"] == 1
    assert report["posture_alerts"] == 1
    assert tracker.build_report(T0 + 600)["duration_minutes"] == 10.0


def test_dong_ho_nhay_lui_khong_am_va_khong_crash():
    tracker = _tracker()
    tracker.record_study_turn(None, "Toán", now=T0 + 100)
    report = tracker.build_report(T0 + 200)
    assert report["duration_minutes"] == 1.7
    report_back = tracker.build_report(T0 + 60)  # đồng hồ lùi
    assert report_back["duration_minutes"] == 0.0
    tracker.record_study_turn(None, "Toán", now=T0 + 60)
    assert tracker.build_report(T0 + 120)["duration_minutes"] == 1.0
    assert tracker.build_report(T0 + 120)["study_turns"] == 2


def test_now_khong_hop_le_bao_loi():
    tracker = _tracker()
    for bad in (float("nan"), float("inf"), True, "100", None):
        with pytest.raises(ValueError):
            tracker.build_report(bad)
        with pytest.raises(ValueError):
            tracker.health_warning_needed(bad)
        with pytest.raises(ValueError):
            tracker.should_emit_periodic(bad)
        with pytest.raises(ValueError):
            tracker.should_emit_session_end(bad)
        with pytest.raises(ValueError):
            tracker.end_session(bad)


# ---------- Cảnh báo sức khỏe (ngưỡng, cooldown, cửa sổ 30 phút) ----------


def test_chua_co_gi_thi_khong_canh_bao():
    tracker = _tracker()
    assert tracker.health_warning_needed(T0) is None
    tracker.record_water(now=T0)
    tracker.record_break(now=T0)
    assert tracker.has_activity() is False
    assert tracker.health_warning_needed(T0 + 1) is None


def test_duoi_nguong_khong_canh_bao():
    tracker = _tracker()
    tracker.record_posture("Gập cổ", now=T0)
    tracker.record_posture("Gập cổ", now=T0 + 1)
    tracker.record_attention("DROWSY", now=T0 + 2)
    assert tracker.health_warning_needed(T0 + 3) is None
    tracker.record_attention("DISTRACTED", now=T0 + 4)
    tracker.record_attention("DISTRACTED", now=T0 + 5)
    assert tracker.health_warning_needed(T0 + 6) is None


def test_tu_the_3_lan_trong_30p_tra_canh_bao_va_cooldown():
    tracker = _tracker()
    for i in range(3):
        tracker.record_posture("Gập cổ > 25°", now=T0 + i)
    warning = tracker.health_warning_needed(T0 + 10)
    assert isinstance(warning, str) and warning.strip()
    assert len(warning) <= SUMMARY_MAX_CHARS
    assert "3 lần" in warning and "gập cổ" in warning and "30 phút" in warning
    # Vừa cảnh báo xong: không lặp lại dù vẫn trong cửa sổ
    for i in range(5):
        tracker.record_posture("Gập cổ", now=T0 + 20 + i)
    assert tracker.health_warning_needed(T0 + 100) is None  # đang cooldown 900s
    assert tracker.health_warning_needed(T0 + 10 + 899) is None
    # Hết cooldown 900s: các lần nhắc mới dồn lại đủ ngưỡng -> cảnh báo lại (5 lần)
    warning2 = tracker.health_warning_needed(T0 + 10 + 900)
    assert warning2 is not None and "5 lần" in warning2
    # Bộ đếm cửa sổ đã reset sau cảnh báo: phải đủ 3 lần trong cửa sổ mới mới báo tiếp
    tracker.record_posture("Lệch vai", now=T0 + 1810)
    tracker.record_posture("Lệch vai", now=T0 + 1811)
    assert tracker.health_warning_needed(T0 + 1812, commit=False) is None
    tracker.record_posture("Lệch vai", now=T0 + 1813)
    warning3 = tracker.health_warning_needed(T0 + 1814)
    assert warning3 is not None and "lệch vai" in warning3


def test_preview_commit_false_khong_tieu_cooldown():
    tracker = _tracker()
    for i in range(3):
        tracker.record_posture("Cúi sát bàn", now=T0 + i)
    preview = tracker.health_warning_needed(T0 + 5, commit=False)
    preview2 = tracker.health_warning_needed(T0 + 6, commit=False)
    assert preview and preview == preview2
    real = tracker.health_warning_needed(T0 + 7)
    assert real == preview
    assert tracker.health_warning_needed(T0 + 8) is None


def test_buon_ngu_2_lan_tra_canh_bao_rieng():
    tracker = _tracker()
    tracker.record_attention("DROWSY", now=T0)
    tracker.record_attention("DROWSY", now=T0 + 5)
    warning = tracker.health_warning_needed(T0 + 10)
    assert warning is not None and "2 lần" in warning and "buồn ngủ" in warning
    assert tracker.health_warning_needed(T0 + 11) is None


def test_canh_bao_gop_khi_nhieu_loai_cung_den_han():
    tracker = _tracker()
    for i in range(3):
        tracker.record_posture("Gập cổ", now=T0 + i)
    for i in range(2):
        tracker.record_attention("DROWSY", now=T0 + 10 + i)
    warning = tracker.health_warning_needed(T0 + 20)
    assert warning is not None
    assert "buồn ngủ" in warning and "tư thế" in warning
    assert len(warning) <= SUMMARY_MAX_CHARS


def test_canh_bao_tu_the_khong_lam_mat_bo_dem_buon_ngu():
    tracker = _tracker()
    tracker.record_attention("DROWSY", now=T0)
    for i in range(3):
        tracker.record_posture("Gập cổ", now=T0 + i)
    assert tracker.health_warning_needed(T0 + 10) is not None  # chỉ tư thế đủ ngưỡng
    tracker.record_attention("DROWSY", now=T0 + 20)
    warning = tracker.health_warning_needed(T0 + 21)
    assert warning is not None and "buồn ngủ" in warning
    assert "tư thế" not in warning


def test_d6_canh_bao_khan_va_cooldown_rieng():
    tracker = _tracker()
    tracker.record_escalation(now=T0)
    warning = tracker.health_warning_needed(T0 + 1)
    assert warning is not None and "người lớn" in warning
    assert tracker.health_warning_needed(T0 + 2) is None
    # Bộ đếm D6 reset sau cảnh báo; trong cooldown 300s chưa báo lại dù có thêm cờ
    tracker.record_escalation(now=T0 + 10)
    assert tracker.health_warning_needed(T0 + 200) is None
    # Hết cooldown nhưng cờ mới đã bị reset? Không reset khi chưa commit -> sau 300s báo lại
    warning2 = tracker.health_warning_needed(T0 + 301)
    assert warning2 is not None and "người lớn" in warning2
    assert tracker.build_report(T0 + 302)["health_flags"][0] == FLAG_ESCALATION


def test_cua_so_30_phut_tu_roll_khi_qua_han():
    tracker = _tracker()
    tracker.record_posture("Gập cổ", now=T0)
    tracker.record_posture("Gập cổ", now=T0 + 10)
    tracker.record_posture("Gập cổ", now=T0 + 1799)
    assert tracker.health_warning_needed(T0 + 1799) is not None
    # Phiên mới sau khi hết cửa sổ: 2 lần nữa vẫn chưa đủ (bộ đếm cửa sổ đã roll)
    tracker2 = _tracker()
    tracker2.record_posture("Gập cổ", now=T0)
    tracker2.record_posture("Gập cổ", now=T0 + 10)
    tracker2.record_posture("Gập cổ", now=T0 + 1801)  # sang cửa sổ mới
    assert tracker2.health_warning_needed(T0 + 1802) is None
    tracker2.record_posture("Gập cổ", now=T0 + 1803)
    tracker2.record_posture("Gập cổ", now=T0 + 1804)
    warning = tracker2.health_warning_needed(T0 + 1805)
    assert warning is not None and "3 lần" in warning


def test_nguong_tuy_chinh_hoat_dong():
    tracker = _tracker(
        window_seconds=600.0, posture_threshold=2, drowsy_threshold=1,
        cooldown_seconds=60.0, escalation_cooldown_seconds=30.0,
    )
    tracker.record_attention("DROWSY", now=T0)
    warning = tracker.health_warning_needed(T0 + 1)
    assert warning is not None and "10 phút" in warning
    assert tracker.health_warning_needed(T0 + 60) is None
    tracker.record_attention("DROWSY", now=T0 + 61)
    assert tracker.health_warning_needed(T0 + 61) is not None


# ---------- Lịch gửi báo cáo định kỳ / kết thúc phiên ----------


def test_should_emit_periodic_can_hoat_dong_va_dung_moc():
    tracker = _tracker()
    # Chỉ nhắc nước/nghỉ: không tính hoạt động
    tracker.record_water(now=T0)
    assert tracker.should_emit_periodic(T0 + 3600) is False
    tracker2 = _tracker()
    tracker2.record_study_turn(None, "Toán", now=T0)
    assert tracker2.should_emit_periodic(T0 + 1799) is False
    assert tracker2.should_emit_periodic(T0 + 1800) is True
    assert tracker2.should_emit_periodic(T0 + 1801) is False  # đã commit mốc mới
    assert tracker2.should_emit_periodic(T0 + 3599) is False
    assert tracker2.should_emit_periodic(T0 + 3600) is True
    assert tracker2.should_emit_periodic(T0 + 3600, interval_seconds=60) is False
    assert tracker2.should_emit_periodic(T0 + 3660, interval_seconds=60) is True


def test_should_emit_periodic_kiem_tra_interval_khong_hop_le():
    tracker = _tracker()
    tracker.record_study_turn(None, "Toán", now=T0)
    for bad in (0, -10, float("nan"), float("inf"), True, "60"):
        with pytest.raises(ValueError):
            tracker.should_emit_periodic(T0 + 10, interval_seconds=bad)


def test_should_emit_session_end_theo_thoi_gian_im():
    tracker = _tracker()
    assert tracker.should_emit_session_end(T0) is False
    tracker.record_water(now=T0)
    assert tracker.should_emit_session_end(T0 + 10000) is False  # không có hoạt động học
    tracker2 = _tracker()
    tracker2.record_study_turn(None, "Toán", now=T0)
    assert tracker2.should_emit_session_end(T0 + 50, idle_seconds=60) is False
    assert tracker2.should_emit_session_end(T0 + 60, idle_seconds=60) is True
    assert tracker2.should_emit_session_end(T0 + 599) is False
    assert tracker2.should_emit_session_end(T0 + 600) is True


def test_end_session_khong_co_hoat_dong_tra_none_va_reset():
    tracker = _tracker()
    tracker.record_water(now=T0)
    assert tracker.end_session(T0 + 10) is None
    assert tracker.build_report(T0 + 11)["water_breaks"] == 0
    assert tracker.lifetime_snapshot()["sessions"] == 0


def test_end_session_tra_bao_cao_reset_va_tich_luy_lifetime():
    tracker = _tracker()
    tracker.record_study_turn("co_minh", "Toán", had_page=True, now=T0)
    tracker.record_posture("Gập cổ", now=T0 + 10)
    tracker.record_escalation(now=T0 + 20)
    final = tracker.end_session(T0 + 600)
    assert final is not None
    assert tuple(final.keys()) == REPORT_KEYS
    assert final["duration_minutes"] == 10.0
    assert final["study_turns"] == 1
    assert final["pages_read"] == 1
    assert final["posture_alerts"] == 1
    assert final["health_flags"][0] == FLAG_ESCALATION

    # Sau end_session: phiên mới sạch hoàn toàn
    clean = tracker.build_report(T0 + 601)
    assert clean["duration_minutes"] == 0.0
    assert clean["study_turns"] == 0
    assert clean["posture_alerts"] == 0
    assert clean["health_flags"] == []
    assert tracker.has_activity() is False

    # Phiên 2 độc lập + tích luỹ lifetime
    tracker.record_study_turn(None, "Tiếng Việt", now=T0 + 700)
    tracker.record_attention("DROWSY", now=T0 + 710)
    final2 = tracker.end_session(T0 + 1000)
    assert final2["study_turns"] == 1
    assert final2["drowsy_alerts"] == 1
    assert final2["posture_alerts"] == 0

    lt = tracker.lifetime_snapshot()
    assert lt["sessions"] == 2
    assert lt["duration_minutes"] == 15.0
    assert lt["study_turns"] == 2
    assert lt["pages_read"] == 1
    assert lt["posture_alerts"] == 1
    assert lt["drowsy_alerts"] == 1
    assert lt["escalation_count"] == 1

    # lifetime_snapshot trả bản sao, không làm đổi nội bộ
    lt["sessions"] = 999
    assert tracker.lifetime_snapshot()["sessions"] == 2


def test_cooldown_canh_bao_duoc_giu_giua_2_phien_ngan():
    tracker = _tracker()
    tracker.record_escalation(now=T0)
    assert tracker.health_warning_needed(T0 + 1) is not None
    assert tracker.end_session(T0 + 5) is not None
    tracker.record_escalation(now=T0 + 10)
    # Trong 300s cooldown D6 vẫn chưa báo lại dù phiên mới
    assert tracker.health_warning_needed(T0 + 150) is None
    assert tracker.health_warning_needed(T0 + 302) is not None


# ---------- Cờ sức khỏe, needs_parent_attention & summary_text ----------


def test_co_suc_khoe_theo_nguong_va_thu_tu_co_dinh():
    tracker = _tracker()
    for _ in range(3):
        tracker.record_posture("Gập cổ", now=T0)
    assert tracker.build_report(T0 + 1)["health_flags"] == [FLAG_POSTURE_REPEATED]

    tracker.record_attention("DROWSY", now=T0 + 2)
    tracker.record_attention("DROWSY", now=T0 + 3)
    tracker.record_attention("DISTRACTED", now=T0 + 4)
    tracker.record_attention("DISTRACTED", now=T0 + 5)
    tracker.record_attention("DISTRACTED", now=T0 + 6)
    tracker.record_attention("DISTRACTED", now=T0 + 7)
    tracker.record_escalation(now=T0 + 8)
    report = tracker.build_report(T0 + 10)
    assert report["health_flags"] == [
        FLAG_ESCALATION,
        FLAG_POSTURE_REPEATED,
        FLAG_DROWSY_REPEATED,
        FLAG_DISTRACTION_REPEATED,
    ]
    assert report["needs_parent_attention"] is True
    assert set(report["health_flags"]).issubset(set(HEALTH_FLAG_ORDER))


def test_ngoi_lau_khong_nghi_tao_co_long_sitting_va_nghi_break_thi_reset():
    tracker = _tracker()
    tracker.record_study_turn(None, "Toán", now=T0)
    assert FLAG_LONG_SITTING not in tracker.build_report(T0 + 44 * 60)["health_flags"]
    assert FLAG_LONG_SITTING in tracker.build_report(T0 + 45 * 60)["health_flags"]
    # Nghỉ mắt lúc phút 40 -> đồng hồ ngồi liên tục tính lại từ mốc nghỉ
    tracker2 = _tracker()
    tracker2.record_study_turn(None, "Toán", now=T0)
    tracker2.record_break(now=T0 + 40 * 60)
    assert FLAG_LONG_SITTING not in tracker2.build_report(T0 + 45 * 60)["health_flags"]
    assert FLAG_LONG_SITTING in tracker2.build_report(T0 + 85 * 60)["health_flags"]


def test_summary_text_ngan_gon_duoi_400_va_khong_lo_du_lieu_nhay_cam():
    sentinel = "CON BI MAT KHONG DUOC LO"
    tracker = _tracker()
    tracker.record_posture(sentinel, now=T0)
    tracker.record_posture(sentinel, now=T0 + 1)
    tracker.record_posture(sentinel, now=T0 + 2)
    tracker.record_attention("DROWSY", now=T0 + 3)
    tracker.record_attention("DROWSY", now=T0 + 4)
    tracker.record_attention("DISTRACTED", now=T0 + 5)
    for _ in range(4):
        tracker.record_attention("DISTRACTED", now=T0 + 6)
    tracker.record_water(now=T0 + 7)
    tracker.record_break(now=T0 + 8)
    for index in range(30):
        tracker.record_study_turn(
            "co_minh", f"Môn học rất dài số {index} " + "a" * 30,
            had_page=True, now=T0 + 9 + index,
        )
    tracker.record_escalation(now=T0 + 50)
    warning = tracker.health_warning_needed(T0 + 51)
    report = tracker.build_report(T0 + 51)
    assert warning is not None
    assert len(warning) <= SUMMARY_MAX_CHARS
    assert isinstance(report["summary_text"], str)
    assert 0 < len(report["summary_text"]) <= SUMMARY_MAX_CHARS
    blob = json.dumps(report, ensure_ascii=False)
    assert sentinel not in blob
    assert "CON BI MAT" not in blob
    assert report["needs_parent_attention"] is True
    assert report["summary_text"].endswith("…") or len(report["summary_text"]) <= SUMMARY_MAX_CHARS


def test_summary_phien_binh_thuong_than_thien_va_khong_canh_bao():
    tracker = _tracker()
    tracker.record_study_turn("co_minh", "Toán", had_page=True, now=T0)
    tracker.record_water(now=T0 + 5)
    tracker.record_break(now=T0 + 6)
    report = tracker.build_report(T0 + 300)
    summary = report["summary_text"]
    assert "5 phút" in summary
    assert "Toán" in summary and "1 trang vở" in summary
    assert "uống nước 1 lần" in summary and "nghỉ mắt 1 lần" in summary
    assert "yên tâm" in summary
    assert report["needs_parent_attention"] is False


def test_thong_bao_khong_gui_anh_am_thanh_hay_nguyen_van():
    tracker = _tracker()
    tracker.record_study_turn("co_minh", "Toán", had_page=True, now=T0)
    tracker.record_posture("Lệch vai", now=T0 + 1)
    tracker.record_attention("DROWSY", now=T0 + 2)
    tracker.record_water(now=T0 + 3)
    tracker.record_break(now=T0 + 4)
    report = tracker.build_report(T0 + 60)
    text = json.dumps(report, ensure_ascii=False).lower()
    for forbidden in ("base64", "image", "audio", "jpeg", "png", "câu hỏi", "câu trả lời"):
        assert forbidden not in text


def test_has_activity_va_cac_loai_su_kien_kich_hoat():
    cases = [
        lambda t: t.record_posture("Gập cổ"),
        lambda t: t.record_attention("DROWSY"),
        lambda t: t.record_attention("DISTRACTED"),
        lambda t: t.record_study_turn(None, "Toán"),
        lambda t: t.record_study_turn(None, "Toán", had_page=True),
        lambda t: t.record_escalation(),
    ]
    for action in cases:
        tracker = _tracker()
        action(tracker)
        assert tracker.has_activity() is True
    for action in (lambda t: t.record_water(), lambda t: t.record_break()):
        tracker = _tracker()
        action(tracker)
        assert tracker.has_activity() is False


def test_nhan_nhan_posture_luoi_nhe_va_khong_bao_gio_crash():
    tracker = _tracker(posture_threshold=1)
    for weird in (None, 123, "", "???", "gập cổ rất mạnh", "LỆCH VAI"):
        tracker.record_posture(weird, now=T0)
    assert tracker.build_report(T0 + 1)["posture_alerts"] == 6


def test_posture_labels_day_du():
    assert set(POSTURE_LABELS) == {"neck", "shoulder", "close", "other"}
    assert all(isinstance(v, str) and v for v in POSTURE_LABELS.values())
