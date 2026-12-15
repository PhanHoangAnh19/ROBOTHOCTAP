import os
import threading
import time
import requests

from .llm_client import AI_DIR, _load_dotenv

# Token robot tự nhận được lưu ở đây (đã nằm trong .gitignore) để lần bật sau dùng lại, không phải ghép lại.
TOKEN_FILE = os.path.join(AI_DIR, ".robot_token")
CLAIM_INTERVAL_SECONDS = 5.0
HEARTBEAT_SECONDS = 60.0


class BackendEventPublisher:
    """
    Client bắn tín hiệu sự kiện & đồng bộ ngưỡng cấu hình từ AI Edge sang Backend FastAPI.
    - Endpoint sự kiện: POST <BACKEND_BASE_URL>/sensor-event
    - Endpoint cấu hình: GET  <BACKEND_BASE_URL>/api/v1/settings
    - Có token robot thì gửi sự kiện / log LLM qua /api/v1/... kèm "Authorization: Bearer <token>":
      backend gắn sự kiện với bé đã ghép robot này, phụ huynh và giáo viên của bé mới xem được.
    - Token lấy theo thứ tự: biến ROBOT_API_TOKEN (admin cấp tay) -> file ai/.robot_token (đã tự nhận trước đó)
      -> TỰ NHẬN: nếu có ROBOT_PAIR_CODE (mã ghép in trên tem QR của robot), robot hỏi backend mỗi 5 giây
      (POST /api/v1/devices/claim); khi phụ huynh quét QR và ghép con xong, backend trả token một lần,
      robot lưu vào ai/.robot_token. Phụ huynh không phải nhập key nào.
    - Tự phục hồi: nhịp tim 60 giây bị từ chối (admin Thu hồi token) -> robot tự nhận token mới bằng mã ghép,
      không ai phải vào máy xóa file token. Đổi bé dùng robot: phụ huynh bỏ ghép / ghép lại trên web, token giữ nguyên.
    Biến môi trường hoặc ai/.env: BACKEND_BASE_URL (mặc định http://127.0.0.1:8000; Raspberry Pi đặt IP máy chạy
    backend, vd http://192.168.1.10:8000), ROBOT_PAIR_CODE, ROBOT_API_TOKEN.
    Tuân thủ Luật bảo vệ dữ liệu trẻ em 2026 (Q11): 0 byte ảnh gửi qua sensor-event.
    """

    def __init__(
        self,
        backend_url: str | None = None,
        settings_url: str | None = None,
        llm_log_url: str | None = None,
        send_cooldown: float = 3.0,
        robot_token: str | None = None,
        base_url: str | None = None,
        auto_claim: bool = True,
    ):
        _load_dotenv()
        self.base_url = (base_url or os.environ.get("BACKEND_BASE_URL") or "http://127.0.0.1:8000").rstrip("/")
        self.robot_token = robot_token if robot_token is not None else (
            os.environ.get("ROBOT_API_TOKEN", "") or self._read_saved_token())
        self._backend_url = backend_url
        self._llm_log_url = llm_log_url
        self.settings_url = settings_url or f"{self.base_url}/api/v1/settings"
        self.send_cooldown = send_cooldown
        # Tách bộ đếm thời gian gửi theo từng khóa sự kiện riêng để Tư thế & Tập trung không chặn nhau
        self.last_sent_by_key: dict[str, float] = {}
        self.pair_code = os.environ.get("ROBOT_PAIR_CODE", "").strip()
        if auto_claim and not self.robot_token and self.pair_code:
            threading.Thread(target=self._claim_loop, name="robot-claim", daemon=True).start()

    # URL đổi theo việc đã có token hay chưa (robot có thể nhận token giữa chừng khi đang chạy).
    @property
    def _prefix(self) -> str:
        return f"{self.base_url}/api/v1" if self.robot_token else self.base_url

    @property
    def backend_url(self) -> str:
        return self._backend_url or f"{self._prefix}/sensor-event"

    @property
    def llm_log_url(self) -> str:
        return self._llm_log_url or f"{self._prefix}/llm-log"

    @staticmethod
    def _read_saved_token() -> str:
        try:
            with open(TOKEN_FILE, encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""

    def claim_once(self) -> str:
        """Hỏi backend một lần. Trả "ok" (đã nhận + lưu token), "waiting" (chưa ai ghép) hoặc lý do lỗi."""
        try:
            res = requests.post(f"{self.base_url}/api/v1/devices/claim", json={"pair_code": self.pair_code}, timeout=3)
        except Exception:
            return "offline"
        if res.status_code == 200:
            body = res.json()
            body = body.get("data", body)
            if body.get("status") == "ok" and body.get("token"):
                with open(TOKEN_FILE, "w", encoding="utf-8") as f:
                    f.write(body["token"])
                try:
                    os.chmod(TOKEN_FILE, 0o600)  # chỉ tài khoản chạy robot đọc được (Raspberry Pi / Linux)
                except OSError:
                    pass
                self.robot_token = body["token"]
                return "ok"
            return "waiting"
        return {404: "not_found", 409: "already_claimed"}.get(res.status_code, f"http_{res.status_code}")

    def check_connection(self) -> str:
        """Gửi nhịp tim một lần và TỰ PHỤC HỒI khi token bị từ chối (admin thu hồi / cấp lại token):
        robot thật không cần ai vào xóa file token.
        Trả "ok", "offline", "no_token", "recovered" (đã đổi sang token mới) hoặc "rejected" (chưa phục hồi được)."""
        if not self.robot_token:
            return "no_token"
        try:
            res = requests.post(f"{self.base_url}/api/v1/devices/heartbeat", headers=self._device_headers(), timeout=3)
        except Exception:
            return "offline"
        if res.status_code != 401:
            return "ok"
        # 1) Token trong file khác token đang dùng (vd biến ROBOT_API_TOKEN cũ đè lên token đã tự nhận) -> thử nó
        saved = self._read_saved_token()
        if saved and saved != self.robot_token:
            try:
                if requests.post(f"{self.base_url}/api/v1/devices/heartbeat",
                                 headers={"Authorization": f"Bearer {saved}"}, timeout=3).status_code != 401:
                    self.robot_token = saved
                    return "recovered"
            except Exception:
                return "offline"
        # 2) Hỏi lại token mới bằng mã ghép (backend chỉ cấp khi robot đã được ghép với bé và chưa có token)
        if self.pair_code and self.claim_once() == "ok":
            return "recovered"
        return "rejected"

    def start_heartbeat(self):
        """Luồng nền: mỗi 60 giây báo backend "robot đang chạy" (chỉ token, không dữ liệu) để trang Quản trị → Robot
        tô sáng robot đang dùng. Token bị thu hồi -> tự nhận token mới bằng mã ghép (thử lại mỗi 10 giây)."""
        def loop():
            warned = False
            while True:
                state = self.check_connection()
                if state == "recovered":
                    print("🔑 Token cũ đã bị thu hồi — robot đã tự nhận token mới, cảnh báo tiếp tục gửi về bé đã ghép.")
                    warned = False
                elif state == "rejected" and not warned:
                    print("⚠️ Token robot bị từ chối. Robot sẽ tự nhận token mới khi admin Thu hồi token "
                          + (f"(mã ghép {self.pair_code})." if self.pair_code else "— cần đặt ROBOT_PAIR_CODE để tự nhận."))
                    warned = True
                time.sleep(10.0 if state == "rejected" else HEARTBEAT_SECONDS)
        threading.Thread(target=loop, name="robot-heartbeat", daemon=True).start()

    def _claim_loop(self):
        print(f"📱 Robot chưa ghép. Phụ huynh quét mã QR trên robot (mã ghép {self.pair_code}) để ghép với con.")
        while not self.robot_token:
            state = self.claim_once()
            if state == "ok":
                print("✅ Đã ghép với bé: robot nhận token và lưu lại, từ giờ cảnh báo gửi về đúng trang của bé.")
                return
            if state in ("not_found", "already_claimed"):
                print("⚠️ Không tự nhận được token "
                      + ("(sai mã ghép)" if state == "not_found" else "(robot đã nhận token trước đó)")
                      + ". Admin kiểm tra ở trang Quản trị → Robot (Thu hồi token để robot nhận lại).")
                return
            time.sleep(CLAIM_INTERVAL_SECONDS)

    def fetch_settings(
        self,
        default_bad_threshold: float = 10.0,
        default_cooldown: float = 120.0,
        default_debounce: float = 3.0,
    ) -> dict:
        """
        Đọc ngưỡng cảnh báo động từ API /api/v1/settings của nhóm BE (Long).
        Nếu Backend đang offline hoặc chưa cấp token thì dùng giá trị mặc định an toàn.
        """
        defaults = {
            "posture_bad_threshold_seconds": float(default_bad_threshold),
            "reminder_cooldown_seconds": float(default_cooldown),
            "debounce_seconds": float(default_debounce),
            "source": "default_fallback",
        }
        headers = {}
        token = os.environ.get("BACKEND_ACCESS_TOKEN") or self.robot_token
        if token:
            headers["Authorization"] = f"Bearer {token}"

        try:
            res = requests.get(self.settings_url, headers=headers, timeout=0.8)
            if res.status_code == 200:
                body = res.json()
                data = body.get("data", body) if isinstance(body, dict) else {}
                return {
                    "posture_bad_threshold_seconds": float(
                        data.get("posture_bad_threshold_seconds", default_bad_threshold)
                    ),
                    "reminder_cooldown_seconds": float(
                        data.get("reminder_cooldown_seconds", default_cooldown)
                    ),
                    "debounce_seconds": float(
                        data.get("debounce_seconds", default_debounce)
                    ),
                    "source": "backend_api",
                }
        except Exception:
            pass

        return defaults

    def _device_headers(self) -> dict:
        return {"Authorization": f"Bearer {self.robot_token}"} if self.robot_token else {}

    def _post_event(self, event_type: str, detail_msg: str, cooldown_key: str = None) -> bool:
        """Gửi 1 sự kiện đơn lẻ sang Backend với bộ chống lặp riêng theo từng loại lỗi."""
        key = cooldown_key or event_type
        now = time.time()
        last_t = self.last_sent_by_key.get(key, 0.0)
        if now - last_t < self.send_cooldown:
            return False

        payload = {
            "event_type": event_type,
            "detail": detail_msg,
        }
        try:
            res = requests.post(self.backend_url, json=payload, headers=self._device_headers(), timeout=0.5)
            if res.status_code == 200:
                self.last_sent_by_key[key] = now
                return True
        except Exception:
            pass
        return False

    def send_posture_alert(self, reasons: list, bad_duration: float, angles: dict) -> bool:
        """
        Gửi riêng từng loại lỗi tư thế phát hiện được trong lần cảnh báo đó:
          - TU_THE_CO       : Gập cổ > 25°
          - TU_THE_VAI      : Lệch vai > 10°
          - KHOANG_CACH_MAT : Cúi sát bàn < 25cm
        Giúp Dashboard đếm đầy đủ từng lỗi thay vì chỉ ghi đè 1 lỗi.
        """
        neck_angle = angles.get("neck", 0.0)
        shoulder_angle = angles.get("shoulder", 0.0)

        events_to_send = []
        for r in reasons:
            r_lower = r.lower()
            if "gap co" in r_lower or "gập cổ" in r_lower:
                events_to_send.append((
                    "TU_THE_CO",
                    f"[MediaPipe AI] {r} liên tục {bad_duration:.1f}s (Cổ: {neck_angle:.1f}°, Vai: {shoulder_angle:.1f}°)"
                ))
            elif "lech vai" in r_lower or "lệch vai" in r_lower:
                events_to_send.append((
                    "TU_THE_VAI",
                    f"[MediaPipe AI] {r} liên tục {bad_duration:.1f}s (Vai: {shoulder_angle:.1f}°, Cổ: {neck_angle:.1f}°)"
                ))
            elif "cui" in r_lower or "cúi" in r_lower or "sat ban" in r_lower:
                events_to_send.append((
                    "KHOANG_CACH_MAT",
                    f"[MediaPipe AI] {r} liên tục {bad_duration:.1f}s (Khoảng cách mắt - bàn < 25cm)"
                ))

        # Fallback nếu danh sách lý do tùy chỉnh không khớp từ khóa trên
        if not events_to_send and reasons:
            events_to_send.append((
                "TU_THE_CO",
                f"[MediaPipe AI] {', '.join(reasons)} liên tục {bad_duration:.1f}s (Cổ: {neck_angle:.1f}°, Vai: {shoulder_angle:.1f}°)"
            ))

        any_sent = False
        for ev_type, detail_msg in events_to_send:
            if self._post_event(ev_type, detail_msg, cooldown_key=f"POSTURE:{ev_type}"):
                any_sent = True
        return any_sent

    def send_privacy_block(self, status_code: str, reason: str) -> bool:
        """C3: ghi log lý do Cổng riêng tư chặn ảnh — chỉ văn bản, KHÔNG kèm ảnh."""
        return self._post_event(
            event_type="CONG_RIENG_TU",
            detail_msg=f"[Privacy Gate] {status_code}: {reason}",
            cooldown_key=f"GATE:{status_code}",
        )

    def send_llm_log(self, mode: str, question: str, llm_result: dict, latency_ms: int | None) -> bool:
        """
        D4/Q8: báo về backend 1 lượt hỏi LLM (câu hỏi, câu trả lời, token, độ trễ chụp→phản hồi).
        Chỉ chữ và số — ảnh trang đã gửi thẳng lên LLM và không bao giờ tới backend.
        """
        payload = {
            "mode": mode,
            "question": question[:2000],
            "answer": llm_result.get("answer", "")[:4000],
            "status": llm_result.get("status", "error"),
            "provider": llm_result.get("provider"),
            "model": llm_result.get("model"),
            "input_tokens": int(llm_result.get("input_tokens", 0)),
            "output_tokens": int(llm_result.get("output_tokens", 0)),
            "image_tokens": int(llm_result.get("image_tokens", 0)),
            "latency_ms": latency_ms,
        }
        try:
            return requests.post(self.llm_log_url, json=payload, headers=self._device_headers(),
                                 timeout=2.0).status_code == 200
        except Exception:
            return False

    def send_attention_alert(self, state: str, detail_msg: str) -> bool:
        """
        Gửi cảnh báo mất tập trung (DROWSY / DISTRACTED) với khóa cooldown riêng biệt,
        không bị xung đột với cảnh báo tư thế ngồi.
        """
        return self._post_event(
            event_type="MAT_TAP_TRUNG",
            detail_msg=f"[MediaPipe AI] [{state}] {detail_msg}",
            cooldown_key=f"ATTENTION:{state}",
        )
