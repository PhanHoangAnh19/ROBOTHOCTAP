# ai/ — Nhóm Training AI

**Thành viên:** Phan Hà Minh Phúc · **Nguyễn Văn Quốc**  
**Nhánh Git:** `ai`

---

## 🏗️ Cấu trúc thư mục module AI

```
ai/
├── models/                     # Chứa các file trọng số mô hình nhẹ cho AI biên
│   ├── pose_landmarker_lite.task   # Google Tasks Pose Model (khung xương tư thế)
│   └── face_landmarker.task        # Google Tasks Face Mesh Model (mắt, miệng, đầu)
│
├── detectors/                  # Module trích xuất đặc trưng & thị giác máy tính
│   ├── posture_math.py         # Tính góc gập cổ (Neck tilt), nghiêng vai và khoảng cách đầu-bàn
│   ├── face_attention.py       # Tính EAR (nhắm mắt ngủ gật) và Yaw/Pitch (quay đầu)
│   ├── page_deskew.py          # Tìm 4 góc và duỗi phẳng (Deskew) trang sách/vở (Quốc)
│   └── page_stability.py       # Kiểm tra trang vở đứng yên, không rung, không tay che (Quốc)
│
├── analyzers/                  # Logic phân tích hành vi & lọc nhiễu thời gian
│   └── posture_tracker.py      # State Machine: Debounce 10s + Cooldown 2 phút chuẩn Q2
│
├── utils/                      # Tiện ích tiền xử lý ảnh & nén dữ liệu
│   └── image_optimizer.py      # Tối ưu kích thước & độ tương phản giảm chi phí token (Phúc)
│
├── clients/                    # Kết nối ngoại vi và truyền dữ liệu
│   └── backend_client.py       # Bắn sự kiện JSON sang Backend FastAPI (POST /sensor-event)
│
├── prompts/                    # Kỹ nghệ Prompt cho trợ lý học tập AI
│   └── llm_socratic.py         # Prompt Socratic hướng dẫn sư phạm tiểu học & 10 kịch bản test
│
├── main_monitor.py             # Ứng dụng chính: Camera HUD realtime giám sát tư thế (Demo M1)
├── test_page_deskew.py         # Script test cắt & duỗi phẳng trang vở qua webcam (Quốc)
├── test_attention.py           # Script test đo nhắm mắt ngủ gật & quay đầu
├── test_image_optimizer.py     # Script test nén ảnh & so sánh token tiêu thụ (Phúc)
├── create_survey_excel.py      # Script tổng hợp bảng số liệu khảo sát góc ngồi (Phúc)
├── requirements.txt            # Danh sách thư viện cần thiết (mediapipe, opencv-python, requests)
├── test_cam_laptop.py          # Script test camera baseline ban đầu
└── test_opencv.py              # Script kiểm tra cài đặt OpenCV
```

---

## 🚀 Hướng dẫn chạy thử nghiệm

### 1. Kích hoạt môi trường ảo
```bash
source venv/bin/activate
# Hoặc cài đặt thư viện cần thiết:
pip install mediapipe opencv-python numpy requests
```

### 2. Chạy ứng dụng Giám sát tư thế (Demo M1)
```bash
# Chạy từ thư mục gốc:
python3 ai/main_monitor.py

# Hoặc vào thư mục ai:
cd ai && python3 main_monitor.py
```
- **Chỉ số trên màn hình:**
  - `FPS`: Tốc độ xử lý khung hình (đã áp dụng bộ lọc mượt mà EMA).
  - `Neck Tilt`: Góc cúi đầu ($> 25^\circ \rightarrow$ cảnh báo gập cổ).
  - `Shoulder Tilt`: Độ lệch trục vai ($> 10^\circ \rightarrow$ cảnh báo vẹo cột sống).
  - `State`: Đếm thời gian ngồi sai liên tục đủ 10 giây sẽ kích hoạt cảnh báo đỏ `CANH BAO: NGOI THANG LUNG!` và bắn sự kiện sang Dashboard.
- Nhấn phím **`q`** để dừng camera.

### 2b. Hỏi AI về trang vở (Mốc M2 — luồng Chụp trang → Cổng riêng tư → LLM)
1. Sao chép `ai/.env.example` thành `ai/.env` rồi điền khóa (file `.env` đã nằm trong `.gitignore`, **không commit**):
   ```
   GEMINI_API_KEY=<khóa của nhóm>
   GEMINI_MODEL=gemini-3.5-flash-lite
   ```
   Không có khóa thì robot vẫn chạy, câu trả lời ở chế độ offline. Nếu Google khai tử model
   đang cấu hình (HTTP 404), robot tự thử model dự phòng và ghi model thực tế vào log/HUD.
   Kiểm tra nhanh không cần camera: `python3 check_llm.py --vision` (gửi 1 câu chữ + 1 ảnh
   trang tổng hợp tạo trong RAM; không in khóa, không ghi ảnh ra đĩa).
2. Chạy `python main_monitor.py` (có thể thêm `--question "Bài 3 con chưa hiểu"`), đưa trang vở vào khung, nhấn **`c`**.
3. Ảnh qua cổng → tối ưu (Phúc) → gửi **thẳng** lên Gemini trong luồng nền (camera không đứng hình).
   Câu trả lời in ra console; HUD hiện `AI: ok (3.1s)`. Robot chỉ gửi về backend **chữ và số**
   (`POST /llm-log`: câu hỏi, câu trả lời, token, độ trễ chụp→phản hồi) — dashboard trang **AI & chi phí** hiển thị.
4. Ảnh bị cổng chặn → không gửi đi đâu cả; robot ghi lý do chặn (sự kiện `CONG_RIENG_TU`, không kèm ảnh).

Kiểm thử không cần khóa/mạng (giả lập Gemini và backend): `python test_llm_e2e.py`

### 3. Chạy thử nghiệm Prompt Socratic cho bài học
```bash
python3 ai/prompts/llm_socratic.py
```

### Tuần 6 — Chụp lại và lời nhắc tiếng Việt

Piper có thể chạy offline nếu đã cài CLI và có model tiếng Việt. Truyền đường dẫn
tới CLI và model khi mở robot từ thư mục gốc, ví dụ:

```bash
ROBOT_PIPER_BIN="$HOME/tts_lab/.venv/bin/piper" \
ROBOT_PIPER_MODEL="$HOME/tts_lab/models/vi_VN-vais1000-medium.onnx" \
python3 ai/main_monitor.py --all
```

Cần một trình phát như `pw-play`, `paplay` hoặc `aplay`. Piper và eSpeak tạo WAV
trong RAM. Khi Piper gặp lỗi tạo giọng, robot thử eSpeak nếu đã cài.


- Bấm `c` để chụp trang vở. Ảnh mờ, tối, chói hoặc bị cổng riêng tư chặn sẽ không gửi Gemini. Robot chờ khung trang mới ổn định để chụp lại tối đa ba lần. Dùng `--capture-retries 0` nếu muốn chỉ chụp một lần. Khi hết lượt hoặc chờ trang quá lâu, robot báo “Chưa đọc được” và gửi mã lý do dạng chữ tới backend.
- Lời nhắc offline dùng `espeak-ng` của hệ điều hành. Trên Debian/Raspberry Pi OS, cài bằng `sudo apt install espeak-ng`. Âm thanh chạy tuần tự ở luồng nền. Nếu thiếu engine hoặc dùng `--no-tts`, lời nhắc trên console vẫn hoạt động.
- Bản demo kiểm tra câu hỏi văn bản từ `--question` khi bấm `c`. Luồng này chưa có nhận dạng giọng nói theo thời gian thực. Khi câu hỏi có dấu hiệu cần người lớn hỗ trợ theo bộ nhận diện của nhóm, robot phát lời nhắc hỗ trợ và gửi cờ `ESCALATION` với mô tả chung. Câu gốc và ảnh của yêu cầu đó không đi vào luồng Gemini hoặc log LLM.

Có thể xuất các biến môi trường trước khi chạy để hiệu chỉnh tại chỗ:

| Biến | Mặc định | Ý nghĩa |
| --- | ---: | --- |
| `AI_MIN_BLUR_SCORE` | 60 | Điểm Laplacian tối thiểu (đo trên ảnh đã chuẩn hoá rộng 640) |
| `AI_MIN_LUMINANCE` | 45 | Độ sáng trung bình tối thiểu (0–255) |
| `AI_MAX_CLIPPED_FRACTION` | 0.06 | Tổng tỷ lệ pixel có mức xám ≥250 trên trang đã cắt |
| `AI_MAX_GLARE_BLOB_FRACTION` | 0.03 | Tỷ lệ diện tích của vùng cháy sáng liền nhau lớn nhất trên trang đã cắt |
| `AI_POSE_MIN_VISIBILITY` | 0.50 | Độ tin cậy tối thiểu của mũi, hai vai và ít nhất một tai |
| `AI_POSE_MAX_NECK_ANGLE` | 25 | Ngưỡng gập cổ, độ |
| `AI_POSE_MAX_SHOULDER_ANGLE` | 10 | Ngưỡng lệch vai, độ |
| `AI_ATTENTION_MIN_EAR` | 0.20 | Ngưỡng EAR để bắt đầu trạng thái nhắm mắt; ngưỡng mở lại cao hơn 0,05 (tối đa 1) |

Nếu thiếu `espeak-ng`, monitor thử dùng `espeak`. Khi thử nhắm mắt, nhìn thẳng và để mắt không bị tay che. Mất mốc dưới 0,8 giây giữ bộ đếm, nhưng chỉ kích hoạt cảnh báo buồn ngủ khi có lại mẫu mặt. Nếu camera không thấy mặt liên tục 10 giây, HUD nhắc nhìn về camera và không gửi cảnh báo buồn ngủ từ các khung mất mốc. Giữ các ngưỡng tư thế và EAR mặc định cho đến khi có phép đo Q4 sau chỉnh trên máy đích.

### Bộ nhớ hội thoại theo phiên (issue #21)

Robot giữ **5 lượt hỏi–đáp gần nhất** bằng chữ trong RAM và tự mở phiên mới khi bé đổi bài.
Ảnh trang cũ **không** được giữ lại (Q10), lượt lỗi/offline không vào bộ nhớ.

- **Phím `n`:** bắt đầu phiên học mới (xoá ngữ cảnh bài cũ).
- **Đổi trang vở:** khi ảnh trang vừa chụp khác trang trước (đối chiếu đặc trưng ORB + homography RANSAC trong RAM, bền với rung tay/xoay nhẹ/đổi sáng) robot tự mở phiên mới.
- **Hỏi tiếp không cần chụp lại:** gõ câu hỏi vào terminal rồi Enter. Câu có dấu hiệu cần người lớn hỗ trợ vẫn bị chặn trước, không gửi lên Gemini.
- **Nghỉ quá 10 phút:** phiên tự cắt (`AI_SESSION_IDLE_SECONDS`, mặc định `600`).
- Console in `[SESSION] sess_… · N lượt`, HUD hiện `Phien: sess_… (N luot)`.

`session_id` chỉ được gửi kèm `POST /llm-log` khi bật `ROBOT_SESSION_LOG=1`
(mặc định **tắt** vì schema backend đặt `extra="forbid"` và chưa có trường này — gửi sớm sẽ bị 422).
Khi backend đã nhận `session_id`, bật biến này để dashboard nhóm các lượt cùng phiên.

Kiểm thử không cần mạng: `python3 ai/test_session_memory.py`.


### Robot Người Nhà

Chạy `python3 ai/main_monitor.py --all` trong terminal tương tác, rồi chọn cửa sổ robot trước khi bấm phím.

- `f` mở mặt robot, `z` bật/tắt 5 phút yên lặng.
- `l` nghe thư đã lưu trên máy robot. Tạo `ai/family_letter.txt` bằng UTF-8 trên máy cần chạy. Tệp này được Git bỏ qua.
- `r` nghỉ 3 phút, `v` đố vui, `t` tâm sự bằng chữ trong terminal.
- Dùng `--no-tts` để chạy tắt loa. Chế độ tâm sự và trò chơi nhận chữ gõ trong terminal.
