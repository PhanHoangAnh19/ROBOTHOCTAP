"""Test trò chơi Đố vui 3 phút giải lao kiểu "mẹ kể con nghe" (ai/prompts/brain_break.py)."""

import pytest

from ai.prompts.brain_break import (
    BRAIN_BREAK_LABEL,
    BRAIN_BREAK_SECONDS,
    DEFAULT_RIDDLES,
    MAX_ATTEMPTS,
    BrainBreakGame,
    Riddle,
    _normalize,
)


# ---------- Dữ liệu & mở câu ----------

def test_ngan_hang_it_nhat_15_cau_va_du_truong():
    assert len(DEFAULT_RIDDLES) >= 15
    assert BRAIN_BREAK_SECONDS == 180
    assert MAX_ATTEMPTS == 2
    answers = [r.answer for r in DEFAULT_RIDDLES]
    assert len(answers) == len(set(answers))
    for r in DEFAULT_RIDDLES:
        assert r.question.strip().endswith("?")
        assert r.answer.strip() and r.hint.strip() and r.explain.strip()
        assert r.accept and all(isinstance(k, str) and k.strip() for k in r.accept)
        # Gợi ý KHÔNG được lộ nguyên đáp án
        assert r.answer.lower() not in r.hint.lower()
        assert r.answer.lower() not in r.question.lower()


def test_mo_cau_tra_ve_nhan_giai_lao_va_khong_lo_dap_an():
    game = BrainBreakGame()
    info = game.start_round()
    assert info["index"] == 0
    assert info["label"] == BRAIN_BREAK_LABEL
    assert info["mood"] == "break"
    assert info["text"].startswith(BRAIN_BREAK_LABEL)
    assert info["question"] == DEFAULT_RIDDLES[0].question
    assert info["question"] in info["text"]
    assert set(info) == {"index", "label", "subject", "question", "text", "mood"}
    r = DEFAULT_RIDDLES[0]
    assert r.answer not in info["text"]
    assert r.hint not in info["text"]
    assert r.explain not in info["text"]
    assert game.round_open is True


def test_xoay_vong_het_ngan_hang_roi_quay_lai():
    game = BrainBreakGame()
    n = len(DEFAULT_RIDDLES)
    got = [game.start_round()["index"] for _ in range(n + 2)]
    assert got == list(range(n)) + [0, 1]


def test_index_khong_hop_le_bao_loi():
    game = BrainBreakGame()
    n = len(DEFAULT_RIDDLES)
    for bad in (n, n + 5, -1, True, "0", 1.5):
        with pytest.raises(IndexError):
            game.start_round(bad)
    with pytest.raises(ValueError):
        BrainBreakGame([])


def test_mo_cau_moi_reset_luot_doan():
    game = BrainBreakGame()
    game.start_round(0)
    assert game.handle_reply("sai bét")["done"] is False
    game.start_round(0)
    res = game.handle_reply("sai bét")
    assert res["done"] is False and res["reason"] == "hint"


# ---------- Trả lời đúng ----------

def test_tra_loi_dung_khen_va_giai_thich_ngan():
    game = BrainBreakGame()
    r = DEFAULT_RIDDLES[0]
    game.start_round(0)
    res = game.handle_reply("Là con GÀ TRỐNG ạ!")
    assert res["correct"] is True
    assert res["mood"] == "praise"
    assert res["done"] is True
    assert res["reason"] == "correct"
    assert r.answer in res["reply"]
    assert r.explain in res["reply"]
    assert "quay lại học" in res["reply"]
    assert game.round_open is False
    assert game.stats == {"rounds_started": 1, "correct": 1, "revealed": 0}


def test_moi_cau_deu_cham_duoc_dap_an_khong_dau_va_khong_can_tu_khoa_dai():
    for i, r in enumerate(DEFAULT_RIDDLES):
        game = BrainBreakGame()
        game.start_round(i)
        phrase = r.accept[0].upper()
        res = game.handle_reply(f"Mình đoán là {phrase} nha!")
        assert res["correct"] is True, (i, r.answer, phrase, res)


def test_go_khong_dau_van_nhan_duoc_va_khong_lan_sang_tu_khac():
    game = BrainBreakGame()
    game.start_round(0)
    assert game.handle_reply("con ga")["correct"] is True
    game.start_round(0)
    # "gạo" không được coi là "gà"
    res = game.handle_reply("con gạo")
    assert res["correct"] is False and res["reason"] == "hint"


# ---------- Sai lượt 1 → gợi ý; sai lượt 2 → bật mí ----------

def test_sai_luot_1_chi_goi_y_khong_lo_dap_an():
    game = BrainBreakGame()
    r = DEFAULT_RIDDLES[1]
    game.start_round(1)
    res = game.handle_reply("con cá")
    assert res["correct"] is False
    assert res["done"] is False
    assert res["reason"] == "hint"
    assert res["mood"] == "thinking"
    assert r.hint in res["reply"]
    assert r.answer not in res["reply"]
    assert r.explain not in res["reply"]
    assert game.round_open is True
    assert game.stats == {"rounds_started": 1, "correct": 0, "revealed": 0}


def test_sai_luot_2_bat_mi_dap_an_va_ket_thuc():
    game = BrainBreakGame()
    r = DEFAULT_RIDDLES[1]
    game.start_round(1)
    game.handle_reply("con cá")
    res = game.handle_reply("không biết nữa")
    assert res["correct"] is False
    assert res["done"] is True
    assert res["reason"] == "reveal"
    assert res["revealed"] is True
    assert res["mood"] == "break"
    assert r.answer in res["reply"]
    assert r.explain in res["reply"]
    assert game.round_open is False
    assert game.stats == {"rounds_started": 1, "correct": 0, "revealed": 1}


def test_bat_mi_het_luot_khong_bi_goi_y_lan_3():
    game = BrainBreakGame()
    game.start_round(2)
    game.handle_reply("sai 1")
    game.handle_reply("sai 2")
    res = game.handle_reply(DEFAULT_RIDDLES[2].accept[0])
    assert res["correct"] is False and res["reason"] == "no_round"


# ---------- Bỏ cuộc & chưa mở câu ----------

def test_give_up_bat_mi_ngay_va_khong_luu_gido():
    game = BrainBreakGame()
    r = DEFAULT_RIDDLES[3]
    game.start_round(3)
    res = game.give_up()
    assert res["correct"] is False
    assert res["done"] is True
    assert res["reason"] == "give_up"
    assert res["revealed"] is True
    assert r.answer in res["reply"] and r.explain in res["reply"]
    assert game.round_open is False
    assert game.stats == {"rounds_started": 1, "correct": 0, "revealed": 1}
    res2 = game.give_up()
    assert res2["reason"] == "no_round" and res2["done"] is True


def test_chua_mo_cau_thi_tra_loi_va_bo_cuoc_deu_an_toan():
    game = BrainBreakGame()
    res = game.handle_reply("con mèo")
    assert res["correct"] is False and res["done"] is True and res["reason"] == "no_round"
    assert game.give_up()["reason"] == "no_round"
    assert game.stats == {"rounds_started": 0, "correct": 0, "revealed": 0}


def test_end_round_dong_cau_dang_mo():
    game = BrainBreakGame()
    game.start_round(0)
    game.handle_reply("sai")
    assert game.round_open is True
    game.end_round()
    assert game.round_open is False
    assert game.handle_reply("con gà trống")["reason"] == "no_round"


# ---------- Phủ định / câu chịu / đầu vào rác ----------

def test_phu_dinh_va_cau_chiu_khong_tinh_la_tra_loi_dung():
    game = BrainBreakGame()
    for phrase in (
        "không phải con gà trống",
        "đâu phải con gà trống",
        "con không biết",
        "chịu",
        "thua rồi",
    ):
        game.start_round(0)
        res = game.handle_reply(phrase)
        assert res["correct"] is False
        assert res["reason"] == "hint"


def test_dau_vao_khong_phai_chuoi_khong_crash():
    game = BrainBreakGame()
    for bad in (None, 123, "", "   ", [], {}):
        game.start_round(0)
        res = game.handle_reply(bad)
        assert res["correct"] is False and res["reason"] == "hint"
    assert _normalize(None) == ""


# ---------- G5: 0 lưu / 0 echo lời bé ----------

def test_khong_luu_khong_echo_loi_be():
    marker = "BIMAT-BE-NOI-98765"
    game = BrainBreakGame()
    r = DEFAULT_RIDDLES[5]
    game.start_round(5)
    hint_res = game.handle_reply(marker + " sai")
    reveal_res = game.handle_reply(marker + " vẫn sai")
    assert marker not in hint_res["reply"]
    assert marker not in reveal_res["reply"]
    assert marker not in repr(vars(game))
    assert marker not in repr(game.stats)
    # Đúng đáp án vẫn không echo lời bé
    game.start_round(5)
    ok_res = game.handle_reply(r.accept[0] + " " + marker)
    assert ok_res["correct"] is True
    assert marker not in ok_res["reply"]
    assert marker not in repr(vars(game))


def test_cau_đo_tuy_chinh_hoat_dong():
    custom = (
        Riddle(
            subject="custom",
            question="Một cộng một bằng mấy?",
            answer="hai",
            accept=("hai", "2"),
            hint="Đếm một ngón tay rồi đếm thêm một ngón nữa nha!",
            explain="Một với một là hai.",
        ),
    )
    game = BrainBreakGame(custom)
    info = game.start_round()
    assert "Một cộng một" in info["text"]
    res = game.handle_reply("2")
    assert res["correct"] is True
    assert "hai" in res["reply"]


def test_moi_loi_thoai_deu_xung_co_con_khong_xung_robot_va_hoi_han():
    """Sếp yêu cầu xưng 'cô – con' dễ thương, không xưng 'Robot' trong lời thoại."""
    game = BrainBreakGame()
    info = game.start_round(0)
    assert "Robot" not in info["text"] and "cô" in info["text"].lower()
    assert "con" in info["text"].lower()

    hint = game.handle_reply("con không biết")
    assert "Robot" not in hint["reply"] and "cô" in hint["reply"].lower()
    assert hint["reply"].rstrip().endswith("?")  # hỏi han bé nghe rõ không

    reveal = game.handle_reply("sai nữa nè")
    assert reveal["reason"] == "reveal"
    assert "Robot" not in reveal["reply"] and "cô" in reveal["reply"].lower()

    game2 = BrainBreakGame()
    assert "Robot" not in game2.handle_reply("con mèo")["reply"]
    assert "Robot" not in game2.give_up()["reply"]
    game2.start_round(0)
    right = game2.handle_reply("con gà trống")
    assert right["correct"] is True
    assert "Robot" not in right["reply"] and "cô" in right["reply"].lower()
    assert "con" in right["reply"].lower()
