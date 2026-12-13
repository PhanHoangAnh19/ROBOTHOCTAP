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
