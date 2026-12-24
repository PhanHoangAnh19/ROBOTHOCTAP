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
ALTER TABLE llm_call_logs ADD COLUMN IF NOT EXISTS session_id TEXT;
CREATE INDEX IF NOT EXISTS idx_llm_call_logs_session ON llm_call_logs (session_id, llm_log_id);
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
-- Thông báo (chỉ chữ, không ảnh): giáo viên gửi cho một lớp của mình -> phụ huynh các bé trong lớp nhận;
-- admin gửi cho tất cả / riêng giáo viên / riêng phụ huynh / một lớp bất kỳ;
-- phụ huynh gửi đơn xin nghỉ học / tin nhắn cho giáo viên của lớp con đang học (audience 'giao_vien_lop'),
-- giáo viên trả lời ngay trên tin đó. Ghi nhận ai đã đọc để hiện số "chưa đọc".
CREATE TABLE IF NOT EXISTS announcements (
    announcement_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    author_account_id BIGINT NOT NULL CONSTRAINT fk_announcements_author
        REFERENCES admin_accounts(account_id) ON DELETE CASCADE,
    audience TEXT NOT NULL CONSTRAINT chk_announcements_audience
        CHECK (audience IN ('lop', 'tat_ca', 'giao_vien', 'phu_huynh', 'giao_vien_lop', 'rieng')),
    class_id BIGINT CONSTRAINT fk_announcements_class REFERENCES classes(class_id) ON DELETE CASCADE,
    student_id BIGINT CONSTRAINT fk_announcements_student REFERENCES students(student_id) ON DELETE CASCADE,
    category TEXT NOT NULL CONSTRAINT chk_announcements_category
        CHECK (category IN ('nghi_hoc', 'day_bu', 'hoc_online', 'bai_tap', 'khac', 'xin_nghi')),
    title TEXT NOT NULL CONSTRAINT chk_announcements_title CHECK (char_length(title) BETWEEN 1 AND 120),
    body TEXT NOT NULL DEFAULT '' CONSTRAINT chk_announcements_body CHECK (char_length(body) <= 2000),
    absent_date DATE,
    reply_text TEXT CONSTRAINT chk_announcements_reply CHECK (char_length(reply_text) <= 1000),
    replied_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_announcements_class CHECK ((audience IN ('lop', 'giao_vien_lop')) = (class_id IS NOT NULL)),
    CONSTRAINT chk_announcements_student CHECK ((audience IN ('giao_vien_lop', 'rieng')) = (student_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_announcements_class ON announcements (class_id) WHERE class_id IS NOT NULL;
-- Nâng cấp bảng đã tạo trước khi có tin nhắn phụ huynh -> giáo viên / tin gửi riêng 'rieng' (giữ nguyên thông báo cũ).
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS student_id BIGINT
    CONSTRAINT fk_announcements_student REFERENCES students(student_id) ON DELETE CASCADE;
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS absent_date DATE;
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS reply_text TEXT;
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS replied_at TIMESTAMPTZ;
ALTER TABLE announcements DROP CONSTRAINT IF EXISTS chk_announcements_audience;
ALTER TABLE announcements ADD CONSTRAINT chk_announcements_audience
    CHECK (audience IN ('lop', 'tat_ca', 'giao_vien', 'phu_huynh', 'giao_vien_lop', 'rieng'));
ALTER TABLE announcements DROP CONSTRAINT IF EXISTS chk_announcements_category;
ALTER TABLE announcements ADD CONSTRAINT chk_announcements_category
    CHECK (category IN ('nghi_hoc', 'day_bu', 'hoc_online', 'bai_tap', 'khac', 'xin_nghi'));
ALTER TABLE announcements DROP CONSTRAINT IF EXISTS chk_announcements_class;
ALTER TABLE announcements ADD CONSTRAINT chk_announcements_class
    CHECK ((audience IN ('lop', 'giao_vien_lop')) = (class_id IS NOT NULL));
ALTER TABLE announcements DROP CONSTRAINT IF EXISTS chk_announcements_student;
ALTER TABLE announcements ADD CONSTRAINT chk_announcements_student
    CHECK ((audience IN ('giao_vien_lop', 'rieng')) = (student_id IS NOT NULL));
ALTER TABLE announcements DROP CONSTRAINT IF EXISTS chk_announcements_reply;
ALTER TABLE announcements ADD CONSTRAINT chk_announcements_reply CHECK (char_length(reply_text) <= 1000);
CREATE TABLE IF NOT EXISTS announcement_reads (
    announcement_id BIGINT NOT NULL CONSTRAINT fk_announcement_reads_announcement
        REFERENCES announcements(announcement_id) ON DELETE CASCADE,
    account_id BIGINT NOT NULL CONSTRAINT fk_announcement_reads_account
        REFERENCES admin_accounts(account_id) ON DELETE CASCADE,
    read_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (announcement_id, account_id)
);
-- Mã mời giáo viên: admin tạo link mời (có hạn, dùng một lần); giáo viên mở link tự đặt tên + mật khẩu.
-- Chỉ lưu bản băm của mã (giống token robot), mã rõ chỉ hiện một lần lúc tạo.
CREATE TABLE IF NOT EXISTS teacher_invites (
    invite_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code_digest TEXT NOT NULL CONSTRAINT idx_teacher_invites_code UNIQUE,
    note TEXT NOT NULL DEFAULT '' CONSTRAINT chk_teacher_invites_note CHECK (char_length(note) <= 60),
    created_by BIGINT CONSTRAINT fk_teacher_invites_creator REFERENCES admin_accounts(account_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL,
    used_by BIGINT CONSTRAINT fk_teacher_invites_user REFERENCES admin_accounts(account_id) ON DELETE SET NULL,
    used_at TIMESTAMPTZ
);
-- Ngày tạo tài khoản: tài khoản tạo SAU một thông báo thì không nhận thông báo cũ đó.
-- Tài khoản có từ trước khi thêm cột để trống (NULL) = vẫn thấy mọi thông báo như trước.
ALTER TABLE admin_accounts ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ;
ALTER TABLE admin_accounts ALTER COLUMN created_at SET DEFAULT CURRENT_TIMESTAMP;
-- Lần cuối robot gọi API bằng token (cảnh báo, log câu hỏi, nhịp tim 60 giây): trang Quản trị tô sáng robot đang chạy.
ALTER TABLE robots ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ;
-- Robot tự đăng ký: robot tự sinh bí mật lần đầu bật máy, backend chỉ lưu bản băm. Chỉ robot giữ bí mật này mới
-- nhận được token (người khác nhìn thấy mã ghép trên màn hình robot cũng không lấy token được).
ALTER TABLE robots ADD COLUMN IF NOT EXISTS register_digest TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_robots_register_digest ON robots (register_digest) WHERE register_digest IS NOT NULL;
-- Câu hỏi bé hỏi robot (chụp trang vở / sau này hỏi bằng giọng nói) gắn với robot và bé để phụ huynh xem lại.
ALTER TABLE llm_call_logs ADD COLUMN IF NOT EXISTS robot_id BIGINT;
ALTER TABLE llm_call_logs ADD COLUMN IF NOT EXISTS student_id BIGINT;
CREATE INDEX IF NOT EXISTS idx_llm_call_logs_student ON llm_call_logs (student_id, llm_log_id) WHERE student_id IS NOT NULL;
-- Bầu chọn ban cán sự lớp: giáo viên tạo cuộc bầu chọn cho lớp mình với các chức danh tự đặt
-- (lớp trưởng, lớp phó...), thêm / xóa chức danh tùy ý. Ứng viên là các bé trong lớp (biệt danh).
-- Phụ huynh bỏ phiếu thay con: mỗi bé một phiếu cho mỗi chức danh, đổi được khi còn mở.
-- Phiếu kín: giáo viên chỉ thấy số phiếu, không thấy ai bầu ai; phụ huynh thấy kết quả khi đã đóng.
CREATE TABLE IF NOT EXISTS elections (
    election_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    class_id BIGINT NOT NULL CONSTRAINT fk_elections_class REFERENCES classes(class_id) ON DELETE CASCADE,
    title TEXT NOT NULL CONSTRAINT chk_elections_title CHECK (char_length(title) BETWEEN 1 AND 80),
    status TEXT NOT NULL DEFAULT 'open' CONSTRAINT chk_elections_status CHECK (status IN ('open', 'closed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    closed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_elections_class ON elections (class_id, election_id);
CREATE TABLE IF NOT EXISTS election_positions (
    position_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    election_id BIGINT NOT NULL CONSTRAINT fk_election_positions_election
        REFERENCES elections(election_id) ON DELETE CASCADE,
    name TEXT NOT NULL CONSTRAINT chk_election_positions_name CHECK (char_length(name) BETWEEN 1 AND 40),
    sort_order INT NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_election_positions_name ON election_positions (election_id, lower(name));
CREATE TABLE IF NOT EXISTS election_votes (
    position_id BIGINT NOT NULL CONSTRAINT fk_election_votes_position
        REFERENCES election_positions(position_id) ON DELETE CASCADE,
    voter_student_id BIGINT NOT NULL CONSTRAINT fk_election_votes_voter
        REFERENCES students(student_id) ON DELETE CASCADE,
    candidate_student_id BIGINT NOT NULL CONSTRAINT fk_election_votes_candidate
        REFERENCES students(student_id) ON DELETE CASCADE,
    voted_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (position_id, voter_student_id)
);

-- Cầu nối Ba Mẹ: lời nhắn và báo cáo tổng hợp gắn với robot.
CREATE TABLE IF NOT EXISTS parent_messages (
    message_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    robot_id BIGINT NOT NULL CONSTRAINT fk_parent_messages_robot
        REFERENCES robots(robot_id) ON DELETE CASCADE,
    sender_label TEXT NOT NULL DEFAULT 'Ba mẹ' CONSTRAINT chk_parent_messages_sender_label
        CHECK (char_length(sender_label) <= 40),
    content TEXT NOT NULL CONSTRAINT chk_parent_messages_content
        CHECK (char_length(content) BETWEEN 1 AND 240),
    status TEXT NOT NULL DEFAULT 'PENDING' CONSTRAINT chk_parent_messages_status
        CHECK (status IN ('PENDING', 'DELIVERED', 'EXPIRED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    delivered_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_parent_messages_robot_status ON parent_messages (robot_id, status, created_at);

CREATE TABLE IF NOT EXISTS parent_reports (
    report_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    robot_id BIGINT NOT NULL CONSTRAINT fk_parent_reports_robot
        REFERENCES robots(robot_id) ON DELETE CASCADE,
    session_id TEXT CONSTRAINT chk_parent_reports_session_id CHECK (char_length(session_id) <= 64),
    report_type TEXT NOT NULL DEFAULT 'PERIODIC' CONSTRAINT chk_parent_reports_type
        CHECK (report_type IN ('PERIODIC', 'HEALTH_ALERT', 'SESSION_END')),
    duration_minutes INTEGER NOT NULL DEFAULT 0,
    posture_alerts INTEGER NOT NULL DEFAULT 0,
    drowsy_alerts INTEGER NOT NULL DEFAULT 0,
    distracted_alerts INTEGER NOT NULL DEFAULT 0,
    water_breaks INTEGER NOT NULL DEFAULT 0,
    eye_breaks INTEGER NOT NULL DEFAULT 0,
    study_turns INTEGER NOT NULL DEFAULT 0,
    pages_read INTEGER NOT NULL DEFAULT 0,
    subjects_studied JSONB NOT NULL DEFAULT '[]'::jsonb CONSTRAINT chk_parent_reports_subjects_array
        CHECK (jsonb_typeof(subjects_studied) = 'array'),
    health_flags JSONB NOT NULL DEFAULT '[]'::jsonb CONSTRAINT chk_parent_reports_flags_array
        CHECK (jsonb_typeof(health_flags) = 'array'),
    needs_parent_attention BOOLEAN NOT NULL DEFAULT FALSE,
    summary_text TEXT NOT NULL CONSTRAINT chk_parent_reports_summary_text CHECK (char_length(summary_text) <= 500),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_parent_reports_counters CHECK (
        duration_minutes >= 0 AND posture_alerts >= 0 AND drowsy_alerts >= 0 AND distracted_alerts >= 0
        AND water_breaks >= 0 AND eye_breaks >= 0 AND study_turns >= 0 AND pages_read >= 0
    )
);
CREATE INDEX IF NOT EXISTS idx_parent_reports_robot_created ON parent_reports (robot_id, created_at);
