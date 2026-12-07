"""
create_false_alarm_excel.py — Tạo file Excel ghi nhật ký test báo oan (Việc 1 - Tuần 6).

Tạo ra: Khao_Sat_Bao_Oan_Truoc_Sau.xlsx (3 sheet: Trước chỉnh, Sau chỉnh, So sánh Trước - Sau).
File .xlsx nằm trong .gitignore (chỉ dùng nội bộ gửi Quốc và nộp báo cáo).
"""

import os
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

OUTPUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Khao_Sat_Bao_Oan_Truoc_Sau.xlsx")

BLUE_DARK = "1F4E79"
BLUE_MED = "2E75B6"
BLUE_LIGHT = "DDEBF7"
GREEN_DARK = "375623"
GREEN_LIGHT = "E2EFDA"
YELLOW_LIGHT = "FFF2CC"
GRAY = "F2F2F2"
WHITE = "FFFFFF"

THIN = Side(style="thin")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)


def fill(color: str) -> PatternFill:
    return PatternFill("solid", fgColor=color)


def style_range(ws, row: int, col_start: int, col_end: int, bg=None, bold=False, white=False, align=CENTER):
    for c in range(col_start, col_end + 1):
        cell = ws.cell(row, c)
        cell.border = BORDER
        cell.alignment = align
        cell.font = Font(bold=bold, color=WHITE if white else "000000", size=10)
        if bg:
            cell.fill = fill(bg)


def build_log_sheet(wb: Workbook, title: str, subtitle: str, include_true_positive: bool = False):
    ws = wb.active if title == "Nhat Ky - Truoc Chinh" else wb.create_sheet(title)
    ws.title = title

    ws.merge_cells("A1:G1")
    ws["A1"] = subtitle
    ws["A1"].font = Font(bold=True, color=WHITE, size=12)
    ws["A1"].fill = fill(BLUE_DARK)
    ws["A1"].alignment = CENTER
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:G2")
    ws["A2"] = "Hướng dẫn: Mỗi người lớn/SV ngồi học bình thường 30 phút (KHÔNG quay trẻ em). Chỉ cần điền 'Có' vào cột F khi Robot báo oan."
    ws["A2"].font = Font(italic=True, size=10)
    ws["A2"].fill = fill(YELLOW_LIGHT)
    ws["A2"].alignment = LEFT
    ws.row_dimensions[2].height = 20

    ws.append([])
    headers = [
        "STT",
        "Người test\n(Người 1 / 2 / 3)",
        "Phút thứ mấy\n(VD: 08:30)",
        "Lỗi Robot báo\n(Cổ / Vai / Cúi sát / Mắt / Quay đầu)",
        "Lúc đó đang làm gì?\n(VD: cúi viết bài, lấy bút...)",
        "Báo oan?\n(Có / Không)",
        "Ghi chú",
    ]
    ws.append(headers)
    ws.row_dimensions[4].height = 34
    style_range(ws, 4, 1, 7, bg=BLUE_MED, bold=True, white=True)

    # 30 dòng nhật ký (mỗi người 10 dòng mặc định, có thể sửa cột B tùy ý)
    start_row = 5
    for idx in range(30):
        person = f"Người {idx // 10 + 1}"
        ws.append([idx + 1, person, "", "", "", "", ""])
        r = start_row + idx
        bg = BLUE_LIGHT if (idx // 10) % 2 == 0 else WHITE
        style_range(ws, r, 1, 7, bg=bg)
        ws.cell(r, 5).alignment = LEFT
        ws.cell(r, 7).alignment = LEFT
    end_row = start_row + 29

    ws.append([])
    sum_title_row = end_row + 2
    ws.merge_cells(f"A{sum_title_row}:E{sum_title_row}")
    ws[f"A{sum_title_row}"] = "TỔNG HỢP TỰ ĐỘNG (Mục tiêu: ≤ 1.0 lần báo oan / 10 phút)"
    ws[f"A{sum_title_row}"].font = Font(bold=True, color=WHITE, size=11)
    ws[f"A{sum_title_row}"].fill = fill(GREEN_DARK)
    ws[f"A{sum_title_row}"].alignment = CENTER
    ws.row_dimensions[sum_title_row].height = 24

    hdr_row = sum_title_row + 1
    ws.append(["Người test", "Thời lượng (phút)", "Tổng lần báo oan", "TB (lần / 10 phút)", "Đạt chuẩn (≤ 1)?"])
    style_range(ws, hdr_row, 1, 5, bg="538135", bold=True, white=True)

    first_p_row = hdr_row + 1
    for i in range(1, 4):
        r = first_p_row + i - 1
        ws.append([
            f"Người {i}",
            30,
            f'=COUNTIFS(B{start_row}:B{end_row}, A{r}, F{start_row}:F{end_row}, "Có")',
            f"=IF(B{r}>0, ROUND(C{r}/(B{r}/10), 2), 0)",
            f'=IF(D{r}<=1, "ĐẠT", "CẦN CHỈNH")',
        ])
        style_range(ws, r, 1, 5, bg=GREEN_LIGHT)

    avg_row = first_p_row + 3
    ws.append([
        "TRUNG BÌNH 3 NGƯỜI",
        f"=SUM(B{first_p_row}:B{first_p_row + 2})",
        f"=SUM(C{first_p_row}:C{first_p_row + 2})",
        f"=ROUND(AVERAGE(D{first_p_row}:D{first_p_row + 2}), 2)",
        f'=IF(D{avg_row}<=1, "ĐẠT", "CẦN CHỈNH")',
    ])
    style_range(ws, avg_row, 1, 5, bg=YELLOW_LIGHT, bold=True)

    if include_true_positive:
        ws.append([])
        tp_title = avg_row + 2
        ws.merge_cells(f"A{tp_title}:E{tp_title}")
        ws[f"A{tp_title}"] = "KIỂM TRA NHẮC THẬT (Cố tình ngồi sai / gục mặt xem Robot có còn biết nhắc không)"
        ws[f"A{tp_title}"].font = Font(bold=True, color=WHITE, size=10)
        ws[f"A{tp_title}"].fill = fill(BLUE_DARK)
        ws[f"A{tp_title}"].alignment = CENTER

        tp_hdr = tp_title + 1
        ws.append(["STT", "Tình huống cố tình thử", "Robot có nhắc? (Có/Không)", "Thời gian phản hồi (giây)", "Ghi chú"])
        style_range(ws, tp_hdr, 1, 5, bg=BLUE_MED, bold=True, white=True)

        cases = [
            "Cố tình cúi sát mặt bàn (< 25cm) > 10 giây",
            "Cố tình gập cổ sâu > 25° > 10 giây",
            "Cố tình nghiêng vai lệch > 10° > 10 giây",
            "Cố tình nhắm mắt ngủ gật > 3 giây",
        ]
        for idx, case in enumerate(cases, 1):
            ws.append([idx, case, "", "", ""])
            r = tp_hdr + idx
            style_range(ws, r, 1, 5, bg=GRAY if idx % 2 else WHITE)
            ws.cell(r, 2).alignment = LEFT

    widths = [8, 18, 16, 26, 32, 16, 22]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    return first_p_row, avg_row


def build_compare_sheet(wb: Workbook, before_rows: tuple[int, int], after_rows: tuple[int, int]):
    ws = wb.create_sheet("So Sanh Truoc - Sau")
    ws.merge_cells("A1:F1")
    ws["A1"] = "BẢNG SO SÁNH BÁO OAN TRƯỚC & SAU KHI CHỈNH ĐỘ NHẠY — GỬI QUỐC"
    ws["A1"].font = Font(bold=True, color=WHITE, size=12)
    ws["A1"].fill = fill(BLUE_DARK)
    ws["A1"].alignment = CENTER
    ws.row_dimensions[1].height = 28

    ws.append([])
    ws.append([
        "Người test",
        "Trước chỉnh\n(lần / 10 phút)",
        "Sau chỉnh\n(lần / 10 phút)",
        "Mức giảm\n(lần / 10 phút)",
        "Đạt chuẩn sau chỉnh\n(≤ 1 lần / 10 phút)",
        "Ghi chú",
    ])
    ws.row_dimensions[3].height = 32
    style_range(ws, 3, 1, 6, bg=BLUE_MED, bold=True, white=True)

    b_start, b_avg = before_rows
    a_start, a_avg = after_rows

    for i in range(3):
        r = 4 + i
        ws.append([
            f"Người {i + 1}",
            f"='Nhat Ky - Truoc Chinh'!D{b_start + i}",
            f"='Nhat Ky - Sau Chinh'!D{a_start + i}",
            f"=ROUND(B{r}-C{r}, 2)",
            f'=IF(C{r}<=1, "ĐẠT", "CHƯA ĐẠT")',
            "",
        ])
        style_range(ws, r, 1, 6, bg=BLUE_LIGHT if i % 2 == 0 else WHITE)

    ws.append([
        "TRUNG BÌNH CHUNG",
        f"='Nhat Ky - Truoc Chinh'!D{b_avg}",
        f"='Nhat Ky - Sau Chinh'!D{a_avg}",
        "=ROUND(B7-C7, 2)",
        '=IF(C7<=1, "ĐẠT", "CHƯA ĐẠT")',
        "",
    ])
    style_range(ws, 7, 1, 6, bg=YELLOW_LIGHT, bold=True)

    for i, w in enumerate([22, 18, 18, 18, 22, 28], 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def main():
    wb = Workbook()
    before_rows = build_log_sheet(
        wb,
        "Nhat Ky - Truoc Chinh",
        "NHẬT KÝ TEST BÁO OAN — LẦN 1 (TRƯỚC KHI CHỈNH ĐỘ NHẠY)",
        include_true_positive=False,
    )
    after_rows = build_log_sheet(
        wb,
        "Nhat Ky - Sau Chinh",
        "NHẬT KÝ TEST BÁO OAN — LẦN 2 (SAU KHI CHỈNH ĐỘ NHẠY)",
        include_true_positive=True,
    )
    build_compare_sheet(wb, before_rows, after_rows)

    wb.save(OUTPUT_FILE)
    print(f"✅ Đã tạo file Excel: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
