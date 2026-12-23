"""Test trò chơi Đổi vai: Bé làm thầy — Bắt lỗi Robot (ai/prompts/teach_back.py)."""

import pytest

from ai.prompts.teach_back import DEFAULT_EXERCISES, TEACH_BACK_LABEL, TeachBackGame


def test_bat_dau_van_co_nhan_va_khong_lo_dap_an():
    game = TeachBackGame()
    info = game.start_round()
    assert info["label"] == TEACH_BACK_LABEL
    assert TEACH_BACK_LABEL in info["text"]
    assert info["index"] == 0
    assert "44" in info["text"]
    assert "54" not in info["text"]
    assert DEFAULT_EXERCISES[0].rule not in info["text"]
    assert info["wrong_answer"] == "44"


def test_xoay_vong_du_4_bai_mau():
    game = TeachBackGame()
    assert [game.start_round()["index"] for _ in range(4)] == [0, 1, 2, 3]
    assert game.start_round()["index"] == 0
    assert len(DEFAULT_EXERCISES) == 4


def test_chi_muc_khong_hop_le_bao_loi():
    game = TeachBackGame()
    with pytest.raises(IndexError):
        game.start_round(4)
    with pytest.raises(IndexError):
        game.start_round(-1)
    with pytest.raises(ValueError):
        TeachBackGame([])


def test_tra_loi_khi_chua_mo_van():
    game = TeachBackGame()
    res = game.handle_reply("sai rồi")
    assert res["done"] is True
    assert res["caught"] is False
    assert res["reason"] == "no_round"


def test_be_bat_loi_dung_thi_duoc_khen_va_chot_quy_tac():
    game = TeachBackGame()
    game.start_round(0)
    res = game.handle_reply("Sai rồi thầy ơi, phải nhớ 1 chứ!")
    assert res == {**res, "caught": True, "mood": "blush", "done": True, "reason": "caught"}
    assert DEFAULT_EXERCISES[0].rule in res["reply"]
    assert "54" in res["reply"]
    assert game.stats == {"rounds_started": 1, "caught": 1, "revealed": 0}


def test_be_doc_dap_an_dung_cung_la_bat_loi():
    game = TeachBackGame()
    game.start_round(0)
    res = game.handle_reply("54 ạ!")
    assert res["caught"] is True
    assert res["done"] is True


def test_khong_co_dau_van_khop_tu_khoa():
    game = TeachBackGame()
    game.start_round(0)
    assert game.handle_reply("sai roi thay oi")["caught"] is True

    game.start_round(1)
    assert game.handle_reply("QUEN BOT ROI")["caught"] is True


def test_noi_khong_sai_thi_khong_tinh_la_bat_loi():
    game = TeachBackGame()
    game.start_round(0)
    res = game.handle_reply("Không sai đâu ạ, đúng rồi")
    assert res["caught"] is False
    assert res["reason"] == "hint"
    assert res["done"] is False


def test_be_noi_44_dung_roi_thi_chua_bat_loi():
    game = TeachBackGame()
    game.start_round(0)
    res = game.handle_reply("44 đúng rồi mà thầy")
    assert res["caught"] is False
    assert res["done"] is False


def test_luot_1_chua_thay_chi_goi_y_chua_lo_dap_an():
    game = TeachBackGame()
    game.start_round(0)
    res = game.handle_reply("Con không biết")
    assert res["reason"] == "hint"
    assert res["mood"] == "thinking"
    assert res["done"] is False
    assert "54" not in res["reply"]
    assert DEFAULT_EXERCISES[0].rule not in res["reply"]


def test_luot_2_van_chua_thay_thi_cong_khai_loi_va_chot_quy_tac():
    game = TeachBackGame()
    game.start_round(0)
    game.handle_reply("con chiu thua")
    res = game.handle_reply("con chịu thua luôn á")
    assert res["reason"] == "reveal"
    assert res["caught"] is False
    assert res["done"] is True
    assert "54" in res["reply"]
    assert DEFAULT_EXERCISES[0].rule in res["reply"]
    assert game.stats == {"rounds_started": 1, "caught": 0, "revealed": 1}


def test_du_lieu_rong_hoac_la_thi_ve_goi_y():
    game = TeachBackGame()
    game.start_round(0)
    for bad in (None, "", "   ", 12345):
        game.end_round()
        game.start_round(0)
        res = game.handle_reply(bad)
        assert res["caught"] is False
        assert res["reason"] == "hint"


def test_sau_khi_van_dong_thi_tra_loi_moi_bao_chua_mo_van():
    game = TeachBackGame()
    game.start_round(0)
    assert game.handle_reply("sai rồi")["done"] is True
    assert game.round_open is False
    assert game.handle_reply("sai nữa nè")["reason"] == "no_round"


def test_vong_sau_tiep_tuc_bai_ke_tiep():
    game = TeachBackGame()
    assert game.start_round()["index"] == 0
    game.end_round()
    assert game.start_round()["index"] == 1


def test_cac_bai_khac_nhau_deu_bat_duoc_loi_dung_tu_khoa():
    game = TeachBackGame()
    answers = {0: "54", 1: "25", 2: "72", 3: "chữ n chứ"}
    for idx, answer in answers.items():
        game.start_round(idx)
        res = game.handle_reply(answer)
        assert res["caught"] is True, f"bài {idx} không bắt được lỗi"
        assert DEFAULT_EXERCISES[idx].rule in res["reply"]


def test_khong_luu_loi_cua_be_G5():
    game = TeachBackGame()
    game.start_round(0)
    secret = "mat khau bi mat 98765"
    res = game.handle_reply(secret)
    # Không echo, không lưu trong state, không có trong thống kê
    assert secret not in res["reply"]
    assert "98765" not in res["reply"]
    assert secret not in repr(vars(game))
    assert secret not in str(game.stats)


def test_ket_thuc_van_thu_cong():
    game = TeachBackGame()
    game.start_round(0)
    game.end_round()
    assert game.round_open is False
    assert game.handle_reply("sai rồi")["reason"] == "no_round"


def test_moi_loi_thoai_deu_xung_co_con_khong_xung_robot():
    """Sếp yêu cầu xưng 'cô – con' dễ thương, không xưng 'Robot' trong lời thoại."""
    for ex in DEFAULT_EXERCISES:
        for text in (ex.prompt, ex.robot_attempt, ex.hint, ex.reveal, ex.rule):
            assert "Robot" not in text, text
        assert "cô" in ex.robot_attempt.lower()
        assert "con" in ex.robot_attempt.lower()

    game = TeachBackGame()
    info = game.start_round(0)
    assert "Robot" not in info["text"] and "cô" in info["text"].lower()
    hint = game.handle_reply("con không biết")
    assert "Robot" not in hint["reply"] and "cô" in hint["reply"].lower()
    caught = game.handle_reply("Sai rồi cô ơi, phải nhớ 1 chứ!")
    assert caught["caught"] is True
    assert "Robot" not in caught["reply"]
    assert "cô" in caught["reply"].lower()
    assert "chưa nè" in caught["reply"] or "hong" in caught["reply"].lower()

    game2 = TeachBackGame()
    assert "Robot" not in game2.handle_reply("con chưa biết")["reply"]
    game2.start_round(1)
    game2.handle_reply("con chịu thua rồi")
    reveal = game2.handle_reply("con chịu thua luôn á")
    assert reveal["reason"] == "reveal"
    assert "Robot" not in reveal["reply"] and "cô" in reveal["reply"].lower()
