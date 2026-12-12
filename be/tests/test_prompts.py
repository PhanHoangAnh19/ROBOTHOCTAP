# Tầng kiểm thử: prompt mặc định của robot (dùng khi bảng lesson_prompts chưa có prompt riêng).
from app.services import prompt_service


def test_default_prompt_is_robot_socratic():
    for mode in ("GIAI_TOAN", "DAY_HOC", "THAC_MAC"):
        label, prompt = prompt_service.DEFAULT_PROMPTS[mode]
        assert label
        assert 'xưng là "Robot"' in prompt and "không giải hộ" in prompt
        assert "Robot nhìn chưa rõ chỗ này" in prompt
        assert "giải chi tiết từng bước" not in prompt


def test_unknown_mode_falls_back_to_robot_prompt(db):
    label, prompt = prompt_service.resolve(db, "MODE_CHUA_CO_TRONG_DB")
    assert label == "Giải Đáp Kiến Thức"
    assert prompt == prompt_service.ROBOT_TUTOR_PROMPT


def test_prompt_saved_in_db_still_wins(db):
    created = prompt_service.create(db, {"mode": "TEST_PROMPT_MODE", "category_name": "Thử",
                                         "system_prompt": "Prompt riêng của giáo viên"})
    assert prompt_service.resolve(db, "TEST_PROMPT_MODE") == ("Thử", "Prompt riêng của giáo viên")
    assert created["id"]
