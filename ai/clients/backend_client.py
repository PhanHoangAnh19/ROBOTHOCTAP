import json
import math
import os
import re
import secrets
import threading
import time
import socket
from urllib.parse import quote, urlparse

import requests

from .llm_client import AI_DIR, _load_dotenv

# Token robot tự nhận được lưu ở đây (đã nằm trong .gitignore) để lần bật sau dùng lại, không phải ghép lại.
# ROBOT_TOKEN_FILE / ROBOT_IDENTITY_FILE: đổi chỗ lưu (vd chạy thử nhiều robot trên một máy).
TOKEN_FILE = os.environ.get("ROBOT_TOKEN_FILE") or os.path.join(AI_DIR, ".robot_token")
# Bí mật riêng robot tự sinh lần đầu bật máy (đã .gitignore): chứng minh "đúng robot này" khi nhận token.
IDENTITY_FILE = os.environ.get("ROBOT_IDENTITY_FILE") or os.path.join(AI_DIR, ".robot_identity")
CLAIM_INTERVAL_SECONDS = 5.0
HEARTBEAT_SECONDS = 60.0


def _lan_ip() -> str:
    """IP của máy trong mạng Wi-Fi (không gửi gói tin nào, chỉ hỏi hệ điều hành tuyến đường)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return ""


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
    - Không đặt ROBOT_PAIR_CODE: robot TỰ ĐĂNG KÝ (POST /api/v1/devices/register bằng bí mật tự sinh lưu ở
      ai/.robot_identity), nhận mã ghép riêng và HIỆN MÃ QR trên màn hình (pairing_screen). Mọi robot cài cùng
      một thẻ nhớ, không cần admin tạo trước hay in tem. Chỉ robot giữ bí mật mới nhận được token.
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
        parent_messages_url: str | None = None,
        parent_report_url: str | None = None,
    ):
        _load_dotenv()
        self.base_url = (
            base_url
            or os.environ.get("BACKEND_URL")
            or os.environ.get("BACKEND_BASE_URL")
            or "http://127.0.0.1:8000"
        ).rstrip("/")
        self.robot_token = robot_token if robot_token is not None else (
            os.environ.get("ROBOT_API_TOKEN", "") or self._read_saved_token())
        self._backend_url = backend_url
        self._llm_log_url = llm_log_url
        self.settings_url = settings_url or f"{self.base_url}/api/v1/settings"
        parent_api_enabled = os.getenv("ROBOT_PARENT_API", "0") == "1"
        self.parent_messages_url = (
            parent_messages_url or os.getenv("ROBOT_PARENT_MESSAGES_URL")
            or (f"{self.base_url}/api/v1/parent-messages/pending" if parent_api_enabled else None)
        )
        self.parent_report_url = (
            parent_report_url or os.getenv("ROBOT_PARENT_REPORT_URL")
            or (f"{self.base_url}/api/v1/parent-reports" if parent_api_enabled else None)
        )
        self.send_cooldown = send_cooldown
        # Tách bộ đếm thời gian gửi theo từng khóa sự kiện riêng để Tư thế & Tập trung không chặn nhau
        self.last_sent_by_key: dict[str, float] = {}
        self.pair_code = os.environ.get("ROBOT_PAIR_CODE", "").strip()
        self.pair_url: str | None = None
        self.device_secret = self._read_identity()
        # Không đặt ROBOT_PAIR_CODE -> robot tự đăng ký với backend và hiện mã QR ghép trên màn hình
        self.self_register = os.environ.get("ROBOT_SELF_REGISTER", "1") != "0"
        if auto_claim and not self.robot_token and not os.getenv("PYTEST_CURRENT_TEST"):
            if self.pair_code:
                threading.Thread(target=self._claim_loop, name="robot-claim", daemon=True).start()
            elif self.self_register:
                threading.Thread(target=self._register_loop, name="robot-register", daemon=True).start()

    @property
    def pairing_screen(self) -> dict | None:
        """Đang chờ phụ huynh ghép -> {"code", "url"} để hiện mã QR trên màn hình robot; đã có token -> None."""
        if self.robot_token or not self.pair_code:
            return None
        return {"code": self.pair_code, "url": self.pair_url or self._default_pair_url()}

    def _default_pair_url(self) -> str:
        """Link trong mã QR. Ưu tiên PUBLIC_WEB_URL của backend, rồi WEB_BASE_URL; mặc định dashboard cùng máy
        backend, cổng 5173 — địa chỉ 127.0.0.1/localhost đổi sang IP Wi-Fi để điện thoại mở được."""
        web = os.environ.get("WEB_BASE_URL", "").rstrip("/")
        if not web:
            host = urlparse(self.base_url).hostname or "127.0.0.1"
            if host in ("127.0.0.1", "localhost"):
                host = _lan_ip() or host
            web = f"http://{host}:5173"
        return f"{web}/ghep-robot?ma={self.pair_code}"

    @staticmethod
    def _read_identity() -> str:
        try:
            with open(IDENTITY_FILE, encoding="utf-8") as f:
                return json.load(f).get("device_secret", "")
        except (OSError, ValueError):
            return ""

    def _ensure_identity(self) -> str:
        if not self.device_secret:
            self.device_secret = secrets.token_urlsafe(32)
            with open(IDENTITY_FILE, "w", encoding="utf-8") as f:
                json.dump({"device_secret": self.device_secret}, f)
            try:
                os.chmod(IDENTITY_FILE, 0o600)
            except OSError:
                pass
        return self.device_secret

    @staticmethod
    def _hardware_label() -> str:
        """Nhãn dễ nhận ra trên trang Quản trị: ROBOT_LABEL, hoặc 4 số cuối serial Raspberry Pi."""
        label = os.environ.get("ROBOT_LABEL", "").strip()
        if label:
            return label[:40]
        try:
            with open("/proc/cpuinfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("Serial"):
                        return "Pi-" + line.split(":")[1].strip()[-4:].upper()
        except OSError:
            pass
        return ""

    def register_once(self) -> str:
        """Tự đăng ký (gọi lại khi khởi động vẫn ra đúng robot cũ). Trả "ok", "offline", "forbidden" hoặc "http_.."."""
        headers = {}
        if os.environ.get("ROBOT_PROVISION_KEY"):
            headers["X-Provision-Key"] = os.environ["ROBOT_PROVISION_KEY"]
        try:
            res = requests.post(f"{self.base_url}/api/v1/devices/register", headers=headers, timeout=3,
                                json={"device_secret": self._ensure_identity(), "label": self._hardware_label()})
        except Exception:
            return "offline"
        if res.status_code != 200:
            return "forbidden" if res.status_code == 403 else f"http_{res.status_code}"
        body = res.json()
        body = body.get("data", body)
        self.pair_code, self.pair_url = body["pair_code"], body.get("pair_url")
        return "ok"

    def _register_loop(self):
        """Robot chưa có token, không cài sẵn mã ghép: tự đăng ký -> hiện QR -> chờ phụ huynh ghép -> nhận token."""
        while not self.robot_token:
            state = self.register_once()
            if state == "ok":
                break
            if state == "forbidden":
                print("⚠️ Backend không cho robot tự đăng ký (sai ROBOT_PROVISION_KEY hoặc robot đã bị tắt).")
            time.sleep(CLAIM_INTERVAL_SECONDS if state == "offline" else 30.0)
        if self.robot_token:
            return
        print(f"📱 Phụ huynh quét mã QR trên màn hình robot (mã ghép {self.pair_code}) để ghép với con.")
        while not self.robot_token:
            state = self.claim_once()
            if state == "ok":
                print("✅ Đã ghép với bé: robot nhận token và lưu lại, từ giờ cảnh báo gửi về đúng trang của bé.")
                return
            if state == "not_found":  # admin xóa robot -> đăng ký lại, ra mã ghép mới
                self.register_once()
            time.sleep(CLAIM_INTERVAL_SECONDS)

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
            payload = {"pair_code": self.pair_code}
            if self.device_secret:
                payload["device_secret"] = self.device_secret
            res = requests.post(f"{self.base_url}/api/v1/devices/claim", json=payload, timeout=3)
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
        # 2) Hỏi lại token mới bằng mã ghép (backend chỉ cấp khi robot đã được ghép với bé và chưa có token).
        #    Robot tự đăng ký không cài sẵn mã ghép -> hỏi lại mã của mình bằng bí mật riêng.
        if not self.pair_code and self.device_secret and self.self_register:
            self.register_once()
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
        token = (
            os.environ.get("BACKEND_ACCESS_TOKEN")
            or self.robot_token
            or os.getenv("ROBOT_DEVICE_TOKEN")
            or os.getenv("ROBOT_API_TOKEN")
        )
        headers = {"Authorization": f"Bearer {token}"} if token else {}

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
        token = (
            self.robot_token
            or os.getenv("ROBOT_DEVICE_TOKEN")
            or os.getenv("ROBOT_API_TOKEN")
            or os.getenv("BACKEND_ACCESS_TOKEN")
        )
        return {"Authorization": f"Bearer {token}"} if token else {}

    @staticmethod
    def _unwrap_items(body):
        """Accept direct lists and the common `{items:}` / `{data:}` envelopes."""
        value = body
        for _ in range(2):
            if isinstance(value, dict):
                if isinstance(value.get("items"), list):
                    return value["items"]
                value = value.get("data")
            else:
                break
        return value if isinstance(value, list) else []

    def fetch_pending_parent_messages(self) -> list[dict]:
        """Fetch parent notes using the robot bearer token; missing opt-in/routes are harmless."""
        url = self.parent_messages_url
        headers = self._device_headers()
        if not url or not headers:
            return []
        try:
            response = requests.get(url, headers=headers, timeout=2.0)
            if response.status_code != 200:
                return []
            items = self._unwrap_items(response.json())
        except Exception:
            return []
        return [
            {key: item.get(key) for key in ("id", "sender_label", "content", "created_at") if key in item}
            for item in items if isinstance(item, dict) and item.get("id") is not None
        ]

    def ack_parent_message(self, message_id) -> bool:
        """Mark a parent message delivered after it has been spoken successfully."""
        url = self.parent_messages_url
        headers = self._device_headers()
        if not url or not headers or message_id is None or str(message_id).strip() == "":
            return False
        pending_suffix = "/pending"
        if url.endswith(pending_suffix):
            ack_url = f"{url[:-len(pending_suffix)]}/{quote(str(message_id), safe='')}/ack"
        else:
            ack_url = f"{url.rstrip('/')}/{quote(str(message_id), safe='')}/ack"
        try:
            response = requests.post(ack_url, headers=headers, timeout=2.0)
            return 200 <= response.status_code < 300
        except Exception:
            return False

    @staticmethod
    def _safe_parent_report(report: dict, summary_text: str) -> dict:
        """Build an allowlisted aggregate payload; raw child text/images are never copied."""
        try:
            from ai.utils.family_letter import clean_letter
        except ImportError:
            from utils.family_letter import clean_letter

        count_fields = (
            "duration_minutes", "posture_alerts", "drowsy_alerts", "distracted_alerts",
            "water_breaks", "eye_breaks", "study_turns", "pages_read",
        )
        safe = {}
        for field in count_fields:
            try:
                value = float(report.get(field, 0) or 0)
                if not math.isfinite(value):
                    raise ValueError("non-finite")
                if field == "duration_minutes":
                    safe[field] = float(max(0.0, min(100000.0, round(value, 1))))
                else:
                    safe[field] = int(max(0, min(100000, int(value))))
            except (TypeError, ValueError, OverflowError):
                safe[field] = 0.0 if field == "duration_minutes" else 0
        safe["subjects_studied"] = [
            text for value in (report.get("subjects_studied") or [])[:12]
            if isinstance(value, str) and (text := clean_letter(value, 48))
        ] if isinstance(report.get("subjects_studied") or [], (list, tuple)) else []
        safe["health_flags"] = [
            text for value in (report.get("health_flags") or [])[:12]
            if isinstance(value, str) and (text := re.sub(r"[^a-zA-Z0-9_-]", "", value)[:48])
        ] if isinstance(report.get("health_flags") or [], (list, tuple)) else []
        safe["needs_parent_attention"] = bool(report.get("needs_parent_attention"))
        raw_sid = report.get("session_id")
        if isinstance(raw_sid, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", raw_sid.strip()):
            safe["session_id"] = raw_sid.strip()
        else:
            safe["session_id"] = None
        raw_rtype = str(report.get("report_type") or "").strip().upper()
        if raw_rtype in ("PERIODIC", "HEALTH_ALERT", "SESSION_END"):
            safe["report_type"] = raw_rtype
        else:
            safe["report_type"] = (
                "HEALTH_ALERT"
                if (safe["needs_parent_attention"] or safe["health_flags"])
                else "PERIODIC"
            )
        safe["summary_text"] = clean_letter(summary_text, 400)
        return safe

    def send_parent_report(self, report_dict: dict, summary_text: str) -> bool:
        """Send a short text-only summary to current BE; optionally also post structured data."""
        report = report_dict if isinstance(report_dict, dict) else {}
        safe = self._safe_parent_report(report, summary_text)
        summary = safe["summary_text"]
        if not summary:
            summary = (
                f"Báo cáo học tập: {safe['study_turns']} lượt học, "
                f"{safe['pages_read']} trang vở trong {safe['duration_minutes']} phút."
            )
            safe["summary_text"] = summary
        event_type = "CANH_BAO_SUC_KHOE" if (
            safe["needs_parent_attention"] or safe["health_flags"]
            or safe["posture_alerts"] or safe["drowsy_alerts"]
        ) else "BAO_CAO_HOC_TAP"
        headers = self._device_headers()
        event_ok = False
        try:
            req_kwargs = {"json": {"event_type": event_type, "detail": summary[:400]}, "timeout": 2.0}
            if headers:
                req_kwargs["headers"] = headers
            response = requests.post(self.backend_url, **req_kwargs)
            event_ok = 200 <= response.status_code < 300
        except Exception:
            pass

        structured_ok = False
        if self.parent_report_url and headers:
            try:
                response = requests.post(
                    self.parent_report_url, json=safe, headers=headers, timeout=2.0,
                )
                structured_ok = 200 <= response.status_code < 300
            except Exception:
                pass
        return event_ok or structured_ok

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
            headers = self._device_headers()
            req_kwargs = {"json": payload, "timeout": 0.5}
            if headers:
                req_kwargs["headers"] = headers
            res = requests.post(self.backend_url, **req_kwargs)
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

    def send_llm_log(self, mode: str, question: str, llm_result: dict, latency_ms: int | None,
                     session_id: str | None = None) -> bool:
        """
        D4/Q8: báo về backend 1 lượt hỏi LLM (câu hỏi, câu trả lời, token, độ trễ chụp→phản hồi).
        Chỉ chữ và số — ảnh trang đã gửi thẳng lên LLM và không bao giờ tới backend.

        Issue #21: `session_id` chỉ được gửi khi bật `ROBOT_SESSION_LOG=1`, vì schema BE hiện
        đặt `extra="forbid"` và chưa có trường này — gửi sớm sẽ bị 422 và mất log im lặng.
        Nếu BE vẫn trả 422 thì tự gửi lại 1 lần KHÔNG kèm `session_id` để không mất lượt.
        """
        payload = {
            "mode": mode,
            "question": str(question or "")[:2000],
            "answer": str(llm_result.get("answer") or "")[:4000],
            "status": llm_result.get("status", "error"),
            "provider": llm_result.get("provider"),
            "model": llm_result.get("model"),
            "input_tokens": int(llm_result.get("input_tokens") or 0),
            "output_tokens": int(llm_result.get("output_tokens") or 0),
            "image_tokens": int(llm_result.get("image_tokens") or 0),
            "latency_ms": latency_ms,
        }
        session_enabled = os.getenv("ROBOT_SESSION_LOG", "0") == "1"
        if session_id and session_enabled:
            payload["session_id"] = session_id
        try:
            headers = self._device_headers()
            req_kwargs = {"json": payload, "timeout": 2.0}
            if headers:
                req_kwargs["headers"] = headers
            status = requests.post(self.llm_log_url, **req_kwargs).status_code
            if status == 422 and "session_id" in payload:
                payload.pop("session_id", None)
                status = requests.post(self.llm_log_url, **req_kwargs).status_code
            return status == 200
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

    def send_escalation(self) -> bool:
        """
        Báo ngầm về Backend khi phát hiện bé có dấu hiệu buồn/áp lực nặng cần người lớn hỗ trợ.
        Tuyệt đối không gửi nguyên văn câu nói của bé để bảo vệ quyền riêng tư.
        """
        return self._post_event(
            event_type="ESCALATION",
            detail_msg="Cần phụ huynh/giáo viên quan tâm hỗ trợ",
            cooldown_key="ESCALATION",
        )
