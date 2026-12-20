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

### Tuần 7 — Chuẩn bị Pi 5 và đo nghiệm thu

[Issue #20](https://github.com/PhanHoangAnh19/ROBOTHOCTAP/issues/20) giao Quốc máy Pi 5. [Issue #18](https://github.com/PhanHoangAnh19/ROBOTHOCTAP/issues/18) và [#19](https://github.com/PhanHoangAnh19/ROBOTHOCTAP/issues/19) giao chung Quốc và Phúc.

| Người | Việc chính | Bàn giao |
| --- | --- | --- |
| Quốc | Cài môi trường Pi OS 64-bit, nối Pi Camera 3 và cấu hình backend. Đo Q1, Q8 và chạy soak Q12/Q10. Tham gia một phiên Q4 với vai trò người học hoặc người quan sát. | Bảng FPS mỗi phút, trung vị độ trễ từ ≥30 lần chụp thành công, nhiệt cao nhất và kết quả 2 giờ không crash, bằng chứng kiểm 0 ảnh mới. |
| Phúc | Kiểm luồng ESCALATION của #18 từ robot tới dashboard cùng Long. Tổ chức Q4 theo #19 và tổng hợp Excel trước/sau. | Nhãn đúng trên dashboard, payload mô tả chung, báo cáo ≥3 người lớn × 30 phút kèm số báo nhầm theo người và trung bình. |

**Chạy trên Pi.** Cài các gói trong `ai/requirements.txt` trong môi trường có quyền truy cập Picamera2 của Pi OS. Ghi phiên bản Python, Picamera2, model camera, tản nhiệt và commit mã nguồn. Nếu backend chạy cùng máy, bỏ dòng `export`. Nếu backend chạy trên laptop, thay địa chỉ bằng IP thật của laptop cùng mạng.

```bash
export BACKEND_URL=http://192.168.1.50:8000
python3 ai/main_monitor.py --camera picamera2 --pose --log-metrics
python3 ai/main_monitor.py --camera picamera2 --all --log-metrics
```

Chạy từng lệnh riêng. Thoát bằng `q` giữa các lần chạy. Chế độ webcam vẫn là mặc định. Pi Camera dùng khung BGR nằm trong RAM theo [tài liệu Picamera2](https://pip-assets.raspberrypi.com/categories/652-raspberry-pi-camera-module-2/documents/RP-008156-DS-7-picamera2-manual.pdf#page=21).

- **Q1:** Lấy 10 dòng `[METRICS]` cho mỗi chế độ `--pose` và `--all`. Dùng cột `pose_fps` để so với 5 FPS; `fps` là tốc độ toàn monitor.
- **Q8:** Cấu hình Gemini, dùng vở mẫu và lấy ≥30 lượt thành công. Tính trung vị `latency_ms` ở AI & Chi phí, đối chiếu ≤8 giây.
- **Q12/Q10:** Chạy `--all --log-metrics` liên tục 2 giờ. Ghi nhiệt cao nhất từ `cpu_c`, kiểm <80°C và mọi lần camera ngắt/treo. Nếu `cpu_c=NA`, đo nhiệt từng phút bằng `vcgencmd measure_temp`. Giữ chế độ mặc định (không thêm `--save-samples`), theo dõi file ảnh mới trong thư mục dự án suốt phiên, ghi số đo Q10.
- **Q4:** Mỗi người lớn học bình thường 30 phút. Người quan sát ghi loại cảnh báo, đúng/nhầm và thời điểm, đối chiếu dashboard. Chia số lần nhầm cho 3 để quy đổi về 10 phút. Dùng mã P1–P3, chỉ ghi số liệu và điều kiện đo.
- **#18:** Dùng câu mẫu qua `--question` rồi bấm `c`. Đối chiếu lời nhắc tại robot và nhãn **Cần Người Lớn Hỗ Trợ** tại dashboard. Kiểm nội dung sự kiện là mô tả chung. Luồng hiện tại trả lời hỗ trợ tại robot bằng lời nhắc tiếng Việt, còn câu gốc và ảnh không được chuyển sang Gemini trong nhánh này.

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

---

### Chế độ tự vận hành 100% trên Raspberry Pi 5 (`--pi-auto`) & Bộ kiểm thử nhanh

Khi triển khai lên phần cứng thật (**Raspberry Pi 5 + Pi Camera Module 3 + Mic + Loa + Màn hình cảm xúc 10cm**, không gắn bàn phím/chuột), bật một cờ duy nhất `--pi-auto` (hoặc `--robot-auto`):

```bash
# 1. Cài môi trường Pi 5 (Bookworm 64-bit, Python 3.11) — 1 lệnh duy nhất:
bash deploy/pi_setup.sh

# 2. Chạy tự vận hành 100% không bàn phím (tự mở mặt 10cm, tự lấy nét A2 AfWindows,
#    tự chụp vở khi đứng yên, tự nghe mic + 10 lệnh thoại, tự đọc lời nhắn ba mẹ,
#    tự gửi báo cáo sức khỏe & học tập về BE — toàn bộ phím tắt test vẫn giữ nguyên):
.venv-pi5/bin/python ai/main_monitor.py --pi-auto --camera picamera2 --log-metrics

# 3. Chạy nền tự khởi động cùng Pi 5 (systemd user service):
mkdir -p ~/.config/systemd/user
cp deploy/robothoctap.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now robothoctap.service
```

**Bộ kiểm thử & demo trên laptop trước khi đổ sang Pi 5:**
```bash
# Kiểm tra tổng toàn hệ thống A -> Z (unit tests + D6 + E2E + privacy):
python3 ai/run_full_test.py --skip-live

# Nghe thử đủ 6 Thầy Cô (3 Cô + 3 Thầy giọng người thật VieNeu-TTS v3nano, 0 Piper):
python3 ai/run_full_test.py --test-teachers

# Test nói chuyện trực tiếp qua micro (Faster-Whisper offline + 10 lệnh thoại + VieNeu):
python3 ai/run_full_test.py --test-mic

# Chạy thử chế độ tự vận hành --pi-auto ngay trên laptop (vẫn giữ nguyên phím tắt test):
python3 ai/run_full_test.py --launch --pi-auto --skip-live
```

**10 lệnh điều khiển bằng giọng nói (không cần bàn phím):**
- `"chụp vở"` / `"xem vở giúp con bài 2"` → lấy nét & chụp vở đọc bài
- `"đọc thư ba mẹ"` → đọc lời nhắn ba mẹ (offline G5)
- `"đố vui"` / `"bé làm thầy"` → trò chơi giải lao & phản biện
- `"tâm sự"` / `"thoát tâm sự"` → trò chuyện riêng tư offline (G5)
- `"uống nước"` / `"nghỉ một chút"` → lời nhắc nghỉ ngơi
- `"yên lặng"` → tạm yên lặng (Snooze)
- `"sang bài mới"` → mở phiên học mới
- `"đọc lại"` → đọc lại câu gần nhất chậm hơn
- `"gọi thầy Khoa"` / `"đổi sang cô Sunny"` / `"bật song ngữ"` → đổi 6 Thầy Cô & chế độ song ngữ Việt–Anh

**Tài liệu bàn giao API cầu nối Ba Mẹ ↔ AI cho nhóm Backend:** xem [BE_HANDOFF_PARENT_BRIDGE.md](BE_HANDOFF_PARENT_BRIDGE.md).
