# Đặc Tả API Bàn Giao Đội Backend (`be/`) & Web Dashboard (`web-service/`)
## Hạng mục: Cầu Nối Phụ Huynh ↔ Robot AI 2 Chiều (Parent Bridge · E4 & Báo Cáo Tình Hình Bé)

> **Phạm vi**: Đội AI (`ai/`) đã hoàn thiện sẵn toàn bộ phía Robot (thu thập chỉ số an toàn trong RAM, đọc thư ba mẹ 100% offline bằng `VieNeu-TTS`, gửi sự kiện tương thích ngay với `POST /sensor-event` hiện tại và sẵn sàng gọi 3 API mới dưới đây khi bật `ROBOT_PARENT_API=1`).  
> **Đối chiếu mã nguồn `be/` hiện tại**: `be/app/api/router.py` (prefix `/api/v1`), `be/app/middleware/device_auth.py` (`Depends(get_current_device)` dùng `Authorization: Bearer <device_token>`), `be/app/middleware/admin_auth.py` (`Depends(get_current_admin)`), `be/app/schemas/events.py` (`extra="forbid"`, `TextNoImage`).

---

## 1. Quy Tắc An Toàn & Riêng Tư Bắt Buộc (G1 / G2 / G5 / Q11)
1. **0 byte ảnh / video / audio** đi qua Backend (mọi trường văn bản bắt buộc dùng kiểu `TextNoImage` như `be/app/schemas/events.py`).
2. **Không lưu hồ sơ định danh trẻ (G2)**: chỉ gắn theo `device_id` (đã ghép đôi QR).
3. **Không truyền nguyên văn tâm sự (`t`) hay lời nói nhạy cảm (`D6`)**: báo cáo chỉ chứa **chỉ số tổng hợp** (thời lượng học, số lần nhắc tư thế/mỏi mắt, số lượt uống nước/nghỉ mắt, danh sách môn học, cờ cảnh báo sức khỏe lặp, và cờ `needs_parent_attention: true` trung tính khi có D6).
4. **Lời nhắn ba mẹ (`E4`) chỉ đọc offline trên Robot** (không gửi ra Cloud TTS/LLM).

---

## 2. Chiều 1 — Ba Mẹ Nhắn Nhủ Tới Robot (`E4`: Parent → BE → Robot Pi 5)

### Luồng hoạt động
1. Ba mẹ mở Web Dashboard (`web-service/`), chọn thiết bị Robot của bé, gõ lời nhắn ngắn (`<= 240` ký tự, ví dụ: *"Con cố lên nha, làm xong bài Toán tối mẹ thưởng kem!"*) và bấm **Gửi tới Robot**.
2. Dashboard gọi **API 1.1** lưu lời nhắn vào DB với trạng thái `PENDING`.
3. Robot Pi 5 (tự vận hành 0 bàn phím) định kỳ 20–30 giây gọi **API 1.2** để lấy lời nhắn `PENDING`.
4. Khi thấy lời nhắn mới, màn hình 10cm sáng biểu tượng **Phong thư trái tim**; lúc bé rảnh (hoặc khi bé nói *"Đọc thư ba mẹ"* / bấm `l`), Robot đọc dịu dàng bằng loa offline `VieNeu-TTS` rồi gọi **API 1.3** xác nhận `DELIVERED` để Dashboard báo *"Bé đã nghe rồi ✓"*.

### Bảng DB đề xuất (`parent_messages`)
```sql
CREATE TABLE parent_messages (
    id           BIGSERIAL PRIMARY KEY,
    device_id    VARCHAR(64)  NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    sender_label VARCHAR(40)  NOT NULL DEFAULT 'Ba mẹ',
    content      VARCHAR(240) NOT NULL,
    status       VARCHAR(16)  NOT NULL DEFAULT 'PENDING', -- PENDING | DELIVERED | EXPIRED
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    delivered_at TIMESTAMPTZ  NULL
);
CREATE INDEX idx_parent_messages_device_status ON parent_messages(device_id, status, created_at);
```

### 3 API cần đội BE bổ sung

| # | Method & Path | Auth | Mô tả |
|---|---|---|---|
| **1.1** | `POST /api/v1/devices/{device_id}/parent-messages` | `get_current_admin` (Phụ huynh trên Web) | Ba mẹ tạo lời nhắn mới cho robot (`content`: 1..240 ký tự, `TextNoImage`) |
| **1.2** | `GET /api/v1/parent-messages/pending` | `get_current_device` (Robot Pi 5 `Bearer <device_token>`) | Robot lấy tối đa 5 lời nhắn đang `PENDING` theo đúng `device_id` từ token |
| **1.3** | `POST /api/v1/parent-messages/{message_id}/ack` | `get_current_device` (Robot Pi 5 `Bearer <device_token>`) | Robot xác nhận đã đọc cho bé nghe → BE đổi `status = 'DELIVERED'`, ghi `delivered_at = NOW()` |

#### Ví dụ JSON chuẩn
- **Request 1.1** (`POST /api/v1/devices/{device_id}/parent-messages`):
```json
{
  "sender_label": "Mẹ",
  "content": "Học xong bài Toán nhớ uống nước và nghỉ mắt con nhé!"
}
```
- **Response 1.2** (`GET /api/v1/parent-messages/pending`):
```json
{
  "items": [
    {
      "id": "1042",
      "sender_label": "Mẹ",
      "content": "Học xong bài Toán nhớ uống nước và nghỉ mắt con nhé!",
      "created_at": "2026-12-19T14:30:00+07:00"
    }
  ]
}
```
- **Response 1.3** (`POST /api/v1/parent-messages/1042/ack`):
```json
{
  "status": "ok",
  "id": "1042",
  "delivered_at": "2026-12-19T14:31:12+07:00"
}
```

---

## 3. Chiều 2 — Robot AI Báo Cáo Tình Hình Sức Khỏe & Học Tập Về Ba Mẹ (Robot → BE → Dashboard)

### A. Tương thích NGAY với BE hiện tại (chỉ cần thêm 2 dòng nhãn trong `be/app/services/event_service.py`)
Phía AI đã gửi sẵn báo cáo tóm tắt thuần văn bản qua `POST /sensor-event` (hoặc `/api/v1/sensor-event`) với 2 `event_type` mới:
- `"BAO_CAO_HOC_TAP"`: `"Báo Cáo Tình Hình Học Tập"` (gửi định kỳ 30 phút hoặc cuối phiên học)
- `"CANH_BAO_SUC_KHOE"`: `"Cảnh Báo Sức Khỏe Lặp Lại"` (gửi ngay khi bé cúi đầu/lệch vai `>= 3` lần hoặc buồn ngủ/mỏi mắt `>= 2` lần trong 30 phút)

Chỉ cần thêm 2 dòng vào `CATEGORIES` trong `be/app/services/event_service.py`:
```python
"BAO_CAO_HOC_TAP": "Báo Cáo Tình Hình Học Tập",
"CANH_BAO_SUC_KHOE": "Cảnh Báo Sức Khỏe Lặp Lại",
```

### B. API Báo Cáo Có Cấu Trúc (cho Dashboard hiển thị biểu đồ đẹp cho Ba Mẹ)

#### Bảng DB đề xuất (`parent_reports`)
```sql
CREATE TABLE parent_reports (
    id                     BIGSERIAL PRIMARY KEY,
    device_id              VARCHAR(64) NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    session_id             VARCHAR(64) NULL,
    report_type            VARCHAR(24) NOT NULL DEFAULT 'PERIODIC', -- PERIODIC | HEALTH_ALERT | SESSION_END
    duration_minutes       INT         NOT NULL DEFAULT 0,
    posture_alerts         INT         NOT NULL DEFAULT 0,
    drowsy_alerts          INT         NOT NULL DEFAULT 0,
    distracted_alerts      INT         NOT NULL DEFAULT 0,
    water_breaks           INT         NOT NULL DEFAULT 0,
    eye_breaks             INT         NOT NULL DEFAULT 0,
    study_turns            INT         NOT NULL DEFAULT 0,
    pages_read             INT         NOT NULL DEFAULT 0,
    subjects_studied       JSONB       NOT NULL DEFAULT '[]'::jsonb,
    health_flags           JSONB       NOT NULL DEFAULT '[]'::jsonb,
    needs_parent_attention BOOLEAN     NOT NULL DEFAULT FALSE,
    summary_text           VARCHAR(500) NOT NULL,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

#### 2 API cần đội BE bổ sung

| # | Method & Path | Auth | Mô tả |
|---|---|---|---|
| **2.1** | `POST /api/v1/parent-reports` | `get_current_device` (Robot Pi 5) | Robot đẩy báo cáo tình hình định kỳ / cảnh báo sức khỏe / tổng kết cuối phiên |
| **2.2** | `GET /api/v1/devices/{device_id}/parent-reports?limit=20` | `get_current_admin` (Phụ huynh trên Web) | Dashboard đọc danh sách báo cáo tình hình của bé để vẽ thẻ sức khỏe & học tập |

#### Ví dụ Request 2.1 (`POST /api/v1/parent-reports`)
```json
{
  "session_id": "sess_20261219_2000_a1b2c3",
  "report_type": "PERIODIC",
  "duration_minutes": 30,
  "posture_alerts": 3,
  "drowsy_alerts": 1,
  "distracted_alerts": 2,
  "water_breaks": 1,
  "eye_breaks": 1,
  "study_turns": 6,
  "pages_read": 2,
  "subjects_studied": ["Toán", "Tiếng Anh"],
  "health_flags": ["posture_repeated"],
  "needs_parent_attention": false,
  "summary_text": "Phiên 30p: bé học Toán, Tiếng Anh (2 trang vở, 6 lượt hỏi); nhắc tư thế 3 lần, mỏi mắt 1 lần; đã nghỉ mắt & uống nước 1 lần. Gợi ý ba mẹ nhắc bé giữ khoảng cách mắt-bàn."
}
```

---

## 4. Phần Việc Đề Xuất Cho Đội Web Dashboard (`web-service/`)
1. **Khối "Gửi lời nhắn cho bé"**: Ô nhập `<= 240` ký tự + tên người gửi (`Mẹ` / `Ba` / `Ông bà`) + nút **Gửi tới Robot** (`POST /api/v1/devices/{device_id}/parent-messages`) + trạng thái `Chờ bé nghe` / `Bé đã nghe ✓`.
2. **Khối "Báo cáo tình hình của bé"**: Thẻ tổng quan hôm nay từ `GET /api/v1/devices/{device_id}/parent-reports` (thời gian học, môn đã học, số lần cúi đầu/mỏi mắt, badge đỏ dịu nếu `health_flags` không rỗng hoặc `needs_parent_attention == true`).
3. **Cảnh báo tức thì (Realtime/Polling)**: Nổi bật sự kiện `ESCALATION` và `CANH_BAO_SUC_KHOE` lên đầu trang Dashboard (hoặc gửi thông báo trình duyệt / Telegram / Email phụ huynh nếu BE mở rộng thêm).
