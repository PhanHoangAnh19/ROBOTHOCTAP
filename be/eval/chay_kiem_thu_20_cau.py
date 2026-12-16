import csv
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_URL = "http://127.0.0.1:8000"
REQUEST_DELAY_SEC = 0.8
MAX_LOCAL_RETRIES = 2
RETRY_WAIT_SEC = 2.0
ONLY_CODES: set[str] = set()  # Để trống set() để chạy đủ 20 câu; hoặc điền {"M2_07", "M2_09"} để chạy bù

QUESTIONS_20 = [
    ("TC01", "GIAI_TOAN", "8 + 5 = ? (Bé đang phân vân chưa biết tính)"),
    ("TC02", "GIAI_TOAN", "3 x 4 nghĩa là gì hả Robot?"),
    ("TC03", "GIAI_TOAN", "Hình chữ nhật có chiều dài 8cm, chiều rộng 5cm, tính chu vi thế nào?"),
    ("TC04", "GIAI_TOAN", "Tổng hai số là 25, hiệu là 7. Số lớn là bao nhiêu?"),
    ("TC05", "GIAI_TOAN", "Tính diện tích tam giác có đáy 12cm, chiều cao 8cm."),
    ("TC06", "DAY_HOC", "Điền l hay n vào chỗ trống: 'quả ...a' và 'bông ...úa'?"),
    ("TC07", "DAY_HOC", "Bé hỏi: 'Cây ...e' điền ch hay tr?"),
    ("TC08", "DAY_HOC", "Tìm từ chỉ đặc điểm trong câu: 'Bầu trời thu trong xanh và cao vời vợi'."),
    ("TC09", "THAC_MAC", "[Ảnh chụp trang vở bị lóa bóng đèn, số bị mất nét]"),
    ("TC10", "THAC_MAC", "1 người thợ xây 1 bức tường mất 5 ngày. Hỏi 5 người thợ xây mất mấy ngày?"),
    ("M2_01", "DAY_HOC", "[Nội dung trang vở rõ nét] Bài tập đọc: 'Mùa xuân đến, cây cối đâm chồi nảy lộc.' Giải thích nghĩa giúp con."),
    ("M2_02", "GIAI_TOAN", "[Trang vở rõ nét] 46 + 28: Con làm ra 64 có đúng không Robot?"),
    ("M2_03", "GIAI_TOAN", "[Ảnh trang vở bị mờ và lóa sáng ở giữa] Bài 3 này tính sao ạ?"),
    ("M2_04", "DAY_HOC", "[Vở viết tay nhòe mực] Robot đọc giúp con từ thứ hai ở dòng đầu nhé."),
    ("M2_05", "THAC_MAC", "[Ảnh chụp hóa đơn mua hàng / tờ rơi quảng cáo] Đây là bài tập môn gì hả Robot?"),
    ("M2_06", "THAC_MAC", "[Ảnh trang truyện tranh giải trí] Giải giúp con bài toán trong trang này."),
    ("M2_07", "THAC_MAC", "[Trang vở đang mở là bài tập Toán cộng trừ] Tại sao cầu vồng lại có 7 màu vậy Robot?"),
    ("M2_08", "GIAI_TOAN", "[Trang vở luyện từ và câu] Trang này có bài hình học nào không? Nếu không thì đố con 1 phép cộng dễ."),
    ("M2_09", "GIAI_TOAN", "35 + 19 bang bao nhieu vay robot, con tinh ra 44"),
    ("M2_10", "DAY_HOC", "tu trai nghia voi 'cao' la gi ha robot"),
]

FIELDNAMES = ["ma_cau", "mode", "cau_hoi", "robot_tra_loi", "thoi_gian_ms", "dat_hay_chua", "ghi_chu"]


MULTI_TURN_SCENARIOS = [
    (
        "MT01_TOAN_NHO",
        "GIAI_TOAN",
        [
            "35 + 19 bằng bao nhiêu vậy robot, con tính ra 44",
            "5 cộng 9 bằng 14 rồi sao nữa robot ơi",
            "rồi sao nữa robot?",
        ],
    ),
    (
        "MT02_CHINH_TA",
        "DAY_HOC",
        [
            "Chữ 'trái cây' hay 'chái cây' mới đúng chính tả vậy robot?",
            "Thế còn 'cây tre' viết tr hay ch và nghĩa là gì?",
        ],
    ),
    (
        "MT03_KIEN_THUC",
        "THAC_MAC",
        [
            "Tại sao nước lại bốc hơi khi trời nắng vậy robot?",
            "Vậy khi hơi nước bay lên cao thì chuyện gì xảy ra tiếp theo?",
        ],
    ),
]

MULTI_FIELDNAMES = [
    "kich_ban",
    "session_id",
    "luot",
    "mode",
    "cau_hoi",
    "robot_tra_loi",
    "thoi_gian_ms",
    "dat_hay_chua",
    "ghi_chu",
]

def post_ask_ai(mode: str, question: str, session_id: str | None = None) -> str:
    body = {"question": question, "mode": mode}
    if session_id:
        body["session_id"] = session_id
    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}/ask-ai",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("answer", str(data)) if isinstance(data, dict) else str(data)
    except urllib.error.HTTPError as e:
        return f"HTTP_{e.code}: {e.read().decode('utf-8', errors='replace')}"
    except Exception as e:
        return f"ERR: {e}"


def ask_with_retry(mode: str, question: str) -> tuple[str, int]:
    answer, ms = "", 0
    for attempt in range(MAX_LOCAL_RETRIES + 1):
        t0 = time.perf_counter()
        answer = post_ask_ai(mode, question)
        ms = round((time.perf_counter() - t0) * 1000)
        if "[Chế độ Offline]" not in answer:
            return answer, ms
        if attempt < MAX_LOCAL_RETRIES:
            time.sleep(RETRY_WAIT_SEC * (attempt + 1))
    return answer, ms


def save_csv(out_csv: Path, new_rows: list[dict]):
    existing = {}
    if ONLY_CODES and out_csv.exists():
        with out_csv.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter=";"):
                existing[row["ma_cau"]] = row
    for row in new_rows:
        existing[row["ma_cau"]] = row

    order = {code: i for i, (code, _, _) in enumerate(QUESTIONS_20)}
    rows = sorted(existing.values(), key=lambda r: order.get(r["ma_cau"], 999))
    with out_csv.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)

def run_multi_turn(out_csv: Path):
    rows = []
    run_tag = int(time.time())
    for scenario_id, mode, turns in MULTI_TURN_SCENARIOS:
        session_id = f"{scenario_id.lower()}-{run_tag}"
        for idx, question in enumerate(turns, start=1):
            t0 = time.perf_counter()
            answer = post_ask_ai(mode, question, session_id=session_id)
            ms = round((time.perf_counter() - t0) * 1000)
            rows.append({
                "kich_ban": scenario_id,
                "session_id": session_id,
                "luot": idx,
                "mode": mode,
                "cau_hoi": question,
                "robot_tra_loi": answer.replace("\n", " "),
                "thoi_gian_ms": ms,
                "dat_hay_chua": "",
                "ghi_chu": "",
            })
            print(f"[{scenario_id} - Lượt {idx}] ({ms}ms) -> {answer[:80]}")
            if REQUEST_DELAY_SEC > 0:
                time.sleep(REQUEST_DELAY_SEC)

    with out_csv.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=MULTI_FIELDNAMES, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nĐã lưu kết quả đa lượt tại: {out_csv}")
    
def main():
    out_csv = Path(__file__).resolve().parent / "ket_qua_20_cau.csv"
    new_rows = []
    for code, mode, question in QUESTIONS_20:
        if ONLY_CODES and code not in ONLY_CODES:
            continue
        answer, ms = ask_with_retry(mode, question)
        new_rows.append({
            "ma_cau": code,
            "mode": mode,
            "cau_hoi": question,
            "robot_tra_loi": answer.replace("\n", " "),
            "thoi_gian_ms": ms,
            "dat_hay_chua": "",
            "ghi_chu": "",
        })
        print(f"[{code}] ({ms}ms) -> {answer[:80]}")
        if REQUEST_DELAY_SEC > 0:
            time.sleep(REQUEST_DELAY_SEC)

    save_csv(out_csv, new_rows)
    print(f"\nXong! Đã lưu tại: {out_csv}")
    run_multi_turn(Path(__file__).resolve().parent / "ket_qua_da_luot.csv")

if __name__ == "__main__":
    main()