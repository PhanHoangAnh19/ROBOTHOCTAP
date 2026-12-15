-- Tầng dữ liệu: khai báo bảng PostgreSQL; không có cột lưu ảnh hoặc video.
CREATE TABLE IF NOT EXISTS learning_events (
    event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    event_kind TEXT NOT NULL,
    category_label TEXT NOT NULL,
    event_detail TEXT NOT NULL,
    duration_minutes INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS admin_accounts (
    account_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    login_name TEXT NOT NULL CONSTRAINT idx_admin_accounts_login_name UNIQUE,
    hashed_password TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);
-- Vai trò tài khoản (E5). Tài khoản đã có trước khi thêm cột tự nhận 'admin' nên không ai mất quyền.
ALTER TABLE admin_accounts ADD COLUMN IF NOT EXISTS account_role TEXT NOT NULL DEFAULT 'admin';
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_admin_accounts_role') THEN
        ALTER TABLE admin_accounts ADD CONSTRAINT chk_admin_accounts_role
            CHECK (account_role IN ('admin', 'giao_vien', 'phu_huynh'));
    END IF;
END $$;
CREATE TABLE IF NOT EXISTS admin_login_sessions (
    session_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id BIGINT NOT NULL CONSTRAINT fk_admin_login_sessions_admin_accounts
        REFERENCES admin_accounts(account_id) ON DELETE CASCADE,
    refresh_token_digest TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    is_revoked BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS robots (
    robot_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    robot_name TEXT NOT NULL,
    robot_description TEXT NOT NULL DEFAULT '',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    access_token_digest TEXT CONSTRAINT idx_robots_access_token_digest UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS ai_service_configs (
    service_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    service_name TEXT NOT NULL,
    endpoint_url TEXT NOT NULL,
    model_name TEXT NOT NULL,
    encrypted_api_key TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    service_config JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_service_configs_is_active
    ON ai_service_configs (is_active) WHERE is_active;
CREATE TABLE IF NOT EXISTS lesson_prompts (
    prompt_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    learning_mode TEXT NOT NULL CONSTRAINT idx_lesson_prompts_learning_mode UNIQUE,
    category_label TEXT NOT NULL,
    instruction_text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_settings (
    app_setting_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    setting_key TEXT NOT NULL CONSTRAINT idx_app_settings_setting_key UNIQUE,
    setting_value JSONB NOT NULL
);
-- Log mỗi lượt gọi LLM (D4, Q8): chỉ văn bản và số; ảnh trang không bao giờ tới server.
-- call_source: 'server' = backend gọi LLM văn bản qua /ask-ai; 'edge' = robot gọi LLM vision rồi báo về.
CREATE TABLE IF NOT EXISTS llm_call_logs (
    llm_log_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    call_source TEXT NOT NULL CONSTRAINT chk_llm_call_logs_source CHECK (call_source IN ('server', 'edge')),
    learning_mode TEXT NOT NULL,
    question_text TEXT NOT NULL,
    answer_text TEXT NOT NULL,
    call_status TEXT NOT NULL CONSTRAINT chk_llm_call_logs_status CHECK (call_status IN ('ok', 'offline', 'error')),
    provider_name TEXT,
    model_name TEXT,
    input_tokens INTEGER NOT NULL DEFAULT 0 CONSTRAINT chk_llm_call_logs_input CHECK (input_tokens >= 0),
    output_tokens INTEGER NOT NULL DEFAULT 0 CONSTRAINT chk_llm_call_logs_output CHECK (output_tokens >= 0),
    image_tokens INTEGER NOT NULL DEFAULT 0 CONSTRAINT chk_llm_call_logs_image CHECK (image_tokens >= 0),
    latency_ms INTEGER CONSTRAINT chk_llm_call_logs_latency CHECK (latency_ms >= 0),
    cost_usd NUMERIC(12, 6) CONSTRAINT chk_llm_call_logs_cost CHECK (cost_usd >= 0)
);
INSERT INTO app_settings (setting_key, setting_value) VALUES ('posture_bad_threshold_seconds', '10'::jsonb) ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO app_settings (setting_key, setting_value) VALUES ('reminder_cooldown_seconds', '120'::jsonb) ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO app_settings (setting_key, setting_value) VALUES ('debounce_seconds', '2'::jsonb) ON CONFLICT (setting_key) DO NOTHING;

-- ── Phụ huynh – con – robot – lớp (E5 mở rộng) ─────────────────────────────
-- Hồ sơ con chỉ có BIỆT DANH và khối lớp (không tên thật, không ảnh: nguyên tắc riêng tư dữ liệu trẻ em).
-- Mã ghép robot: admin đưa cho phụ huynh để ghép robot với con (không dùng token bí mật của robot).
ALTER TABLE robots ADD COLUMN IF NOT EXISTS pair_code TEXT;
UPDATE robots SET pair_code = upper(substr(md5(random()::text || robot_id::text), 1, 8)) WHERE pair_code IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_robots_pair_code ON robots (pair_code);
CREATE TABLE IF NOT EXISTS students (
    student_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nickname TEXT NOT NULL CONSTRAINT chk_students_nickname CHECK (char_length(nickname) BETWEEN 1 AND 30),
    grade SMALLINT NOT NULL CONSTRAINT chk_students_grade CHECK (grade BETWEEN 1 AND 5),
    parent_account_id BIGINT NOT NULL CONSTRAINT fk_students_parent
        REFERENCES admin_accounts(account_id) ON DELETE CASCADE,
    robot_id BIGINT CONSTRAINT fk_students_robot REFERENCES robots(robot_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- Một robot chỉ gắn với một bé tại một thời điểm.
CREATE UNIQUE INDEX IF NOT EXISTS idx_students_robot ON students (robot_id) WHERE robot_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS classes (
    class_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    class_name TEXT NOT NULL CONSTRAINT chk_classes_name CHECK (char_length(class_name) BETWEEN 1 AND 40),
    teacher_account_id BIGINT NOT NULL CONSTRAINT fk_classes_teacher
        REFERENCES admin_accounts(account_id) ON DELETE CASCADE,
    join_code TEXT NOT NULL CONSTRAINT idx_classes_join_code UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS class_students (
    class_id BIGINT NOT NULL CONSTRAINT fk_class_students_class REFERENCES classes(class_id) ON DELETE CASCADE,
    student_id BIGINT NOT NULL CONSTRAINT fk_class_students_student REFERENCES students(student_id) ON DELETE CASCADE,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (class_id, student_id)
);
-- Sự kiện ghi nhận robot nào và bé nào (bé được xác định lúc ghi, nên đổi robot sau này không làm sai lịch sử).
ALTER TABLE learning_events ADD COLUMN IF NOT EXISTS robot_id BIGINT;
ALTER TABLE learning_events ADD COLUMN IF NOT EXISTS student_id BIGINT;
CREATE INDEX IF NOT EXISTS idx_learning_events_student ON learning_events (student_id, event_id) WHERE student_id IS NOT NULL;
-- Bài tập: giáo viên giao cho cả lớp; phụ huynh đánh dấu con đã làm xong.
CREATE TABLE IF NOT EXISTS homework (
    homework_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    class_id BIGINT NOT NULL CONSTRAINT fk_homework_class REFERENCES classes(class_id) ON DELETE CASCADE,
    title TEXT NOT NULL CONSTRAINT chk_homework_title CHECK (char_length(title) BETWEEN 1 AND 80),
    description TEXT NOT NULL DEFAULT '' CONSTRAINT chk_homework_description CHECK (char_length(description) <= 1000),
    due_date DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_homework_class ON homework (class_id, homework_id);
CREATE TABLE IF NOT EXISTS homework_done (
    homework_id BIGINT NOT NULL CONSTRAINT fk_homework_done_homework REFERENCES homework(homework_id) ON DELETE CASCADE,
    student_id BIGINT NOT NULL CONSTRAINT fk_homework_done_student REFERENCES students(student_id) ON DELETE CASCADE,
    done_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (homework_id, student_id)
);
-- Nộp bài bằng CHỮ (brief: dashboard không nhận ảnh, không lưu ảnh): phụ huynh gõ bài làm của con,
-- giáo viên nhận xét. Giáo viên có thể kèm link tài liệu cho đề bài.
ALTER TABLE homework ADD COLUMN IF NOT EXISTS resource_url TEXT;
ALTER TABLE homework_done ADD COLUMN IF NOT EXISTS answer_text TEXT;
ALTER TABLE homework_done ADD COLUMN IF NOT EXISTS teacher_feedback TEXT;
ALTER TABLE homework_done ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;
