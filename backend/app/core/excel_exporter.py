# ==============================================================================
# Tác giả / Phụ trách: Huỳnh Viễn Thông
# Vai trò: Động cơ xuất file Excel (.xlsx) 1 trang & đa trang chuẩn TechZone + sheet ẩn _TZ_META
# Liên kết UI: "Xuất Excel", "Tải bảng lương Excel", "Xuất Excel Chấm công & Phép", "Excel báo cáo tháng"
# ==============================================================================
import io
from typing import List, Dict, Any, Optional

# Lazy import of openpyxl moved inside functions to avoid import errors during test collection

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Động cơ xuất Excel 1 sheet chuẩn TechZone (+ sheet ẩn _TZ_META)
# Dùng cho: Nút "Xuất Excel" bảng lương tháng/năm (payrolls.py) & "Cơ cấu nhân sự cuối kỳ" (reports.py)
# ==============================================================================
def create_styled_excel(
    title: str,
    subtitle: str,
    columns: List[Dict[str, Any]],  # [{"key": "emp_code", "title": "Mã NV", "width": 12, "format": "text"}, ...]
    data: List[Dict[str, Any]],
    include_totals: bool = False,
    total_keys: Optional[List[str]] = None,
    freeze_cell: Optional[str] = None,
    company_name: Optional[str] = None,
    sheet_name: Optional[str] = None,
    editable_keys: Optional[List[str]] = None,
    protect_readonly: bool = False,
    meta_kv: Optional[Dict[str, Any]] = None,
    meta_table_headers: Optional[List[str]] = None,
    meta_table_rows: Optional[List[List[Any]]] = None,
) -> io.BytesIO:
    """
    Generate professional styled Excel file with TechZone branding.
    Includes freeze panes, auto-fit column widths, zebra striping, safe padding,
    optional editable column highlights, optional read-only sheet protection,
    and optional veryHidden _TZ_META sheet.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side, Protection
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = (sheet_name or "Báo cáo")[:31]
    ws.views.sheetView[0].showGridLines = True

    # Style constants
    HEADER_FILL = PatternFill(start_color="FFE2E8F0", end_color="FFE2E8F0", fill_type="solid")  # Slate Gray Header
    HEADER_FONT = Font(name="Segoe UI", size=10, bold=True, color="FF000000")  # Black Header Text
    EDITABLE_HEADER_FILL = PatternFill(start_color="FFDBEAFE", end_color="FFDBEAFE", fill_type="solid")  # Soft Blue for editable cols
    EDITABLE_HEADER_FONT = Font(name="Segoe UI", size=10, bold=True, color="FF1E3A8A")
    TITLE_FONT = Font(name="Segoe UI", size=15, bold=True, color="FF1E3A8A")
    SUBTITLE_FONT = Font(name="Segoe UI", size=10, italic=True, color="FF475569")
    BOLD_FONT = Font(name="Segoe UI", size=10, bold=True, color="FF000000")
    REGULAR_FONT = Font(name="Segoe UI", size=10, color="FF000000")
    TOTAL_FILL = PatternFill(start_color="FFE2E8F0", end_color="FFE2E8F0", fill_type="solid")
    ZEBRA_FILL = PatternFill(start_color="FFF8FAFC", end_color="FFF8FAFC", fill_type="solid")
    WHITE_FILL = PatternFill(start_color="FFFFFFFF", end_color="FFFFFFFF", fill_type="solid")
    editable_set = set(editable_keys or [])

    THIN_BORDER = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )
    DOUBLE_BOTTOM_BORDER = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='double', color='0F172A')
    )

    num_cols = len(columns)
    last_col_letter = get_column_letter(max(num_cols, 1))

    # 1. Company Name Header
    ws.merge_cells(f"A1:{last_col_letter}1")
    ws["A1"] = f"TECHZONE - {company_name}" if company_name else "TECHZONE"
    ws["A1"].font = Font(name="Segoe UI", size=11, bold=True, color="FF1E3A8A")
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 20

    # 2. Report Title
    ws.merge_cells(f"A2:{last_col_letter}2")
    ws["A2"] = title.upper()
    ws["A2"].font = TITLE_FONT
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[2].height = 26

    # 3. Subtitle / Timestamp
    ws.merge_cells(f"A3:{last_col_letter}3")
    ws["A3"] = subtitle
    ws["A3"].font = SUBTITLE_FONT
    ws["A3"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[3].height = 18

    # Blank buffer row
    ws.row_dimensions[4].height = 10

    row_idx = 5

    # 4. Table Headers (Height 36 so 2-line titles are never cut off)
    ws.row_dimensions[row_idx].height = 36
    for col_idx, col in enumerate(columns, start=1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.value = col.get("title", col.get("key"))
        if col.get("key") in editable_set:
            cell.fill = EDITABLE_HEADER_FILL
            cell.font = EDITABLE_HEADER_FONT
        else:
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER

    row_idx += 1

    # 5. Data Rows with Alternating Zebra Striping
    for idx, item in enumerate(data):
        ws.row_dimensions[row_idx].height = 23
        row_fill = ZEBRA_FILL if idx % 2 == 1 else WHITE_FILL

        for col_idx, col in enumerate(columns, start=1):
            cell = ws.cell(row=row_idx, column=col_idx)
            val = item.get(col["key"])
            fmt = col.get("format", "text")
            is_editable_col = col.get("key") in editable_set

            if val is None:
                cell.value = None if protect_readonly else ""
                if fmt == "currency":
                    cell.number_format = '#,##0 "đ"'
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif fmt == "number":
                    cell.number_format = '#,##0.0'
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="center" if col.get("align") == "center" else "left", vertical="center")
            elif fmt == "currency":
                cell.value = float(val)
                cell.number_format = '#,##0 "đ"'
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif fmt == "number":
                cell.value = float(val) if isinstance(val, (int, float)) else val
                cell.number_format = '#,##0.0' if isinstance(cell.value, float) and not cell.value.is_integer() else '#,##0'
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif fmt == "percentage":
                cell.value = float(val) / 100.0 if float(val) > 1 else float(val)
                cell.number_format = '0.0%'
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.value = str(val)
                cell.alignment = Alignment(horizontal="center" if col.get("align") == "center" else "left", vertical="center")

            cell.font = REGULAR_FONT
            cell.fill = WHITE_FILL if (protect_readonly and is_editable_col) else row_fill
            cell.border = THIN_BORDER
            if protect_readonly:
                cell.protection = Protection(locked=not is_editable_col)
        row_idx += 1

    # 6. Totals Row
    if include_totals and total_keys:
        ws.row_dimensions[row_idx].height = 26
        first_total_col = True
        for col_idx, col in enumerate(columns, start=1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.fill = TOTAL_FILL
            cell.font = BOLD_FONT
            cell.border = DOUBLE_BOTTOM_BORDER

            if col["key"] in total_keys:
                total_val = sum(float(item.get(col["key"]) or 0) for item in data)
                cell.value = total_val
                if col.get("format") == "currency":
                    cell.number_format = '#,##0 "đ"'
                elif col.get("format") == "number":
                    cell.number_format = '#,##0.0' if not float(total_val).is_integer() else '#,##0'
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif first_total_col:
                cell.value = "TỔNG CỘNG"
                cell.alignment = Alignment(horizontal="left", vertical="center")
                first_total_col = False

    # 7. Freeze Panes (Row 5 header + first frozen columns so scrolling never loses context)
    if freeze_cell:
        ws.freeze_panes = freeze_cell
    elif num_cols >= 4:
        if columns and columns[0].get("key") in ["salary_period_label", "period", "salary_period"]:
            ws.freeze_panes = "B6"
        else:
            ws.freeze_panes = "C6"
    else:
        ws.freeze_panes = "A6"

    # 8. Set Dynamic Safe Column Widths
    for col_idx, col in enumerate(columns, start=1):
        col_letter = get_column_letter(col_idx)
        header_title = str(col.get("title", col.get("key", "")))

        # Longest word in header (to prevent word wrap overflow)
        words = header_title.replace("/", " ").replace("(", " ").replace(")", " ").split()
        max_word_len = max([len(w) for w in words] + [0])

        # Check data length in this column
        data_lens = []
        for r in range(6, row_idx):
            v = ws.cell(row=r, column=col_idx).value
            if v is not None:
                data_lens.append(len(str(v)))
        max_data_len = max(data_lens + [0])

        # Currency format adds ~4-5 characters (commas, spaces, đ)
        if col.get("format") == "currency":
            max_data_len += 5

        base_width = col.get("width", 14)
        # Generous margin so headers and currency numbers never show ### or get clipped
        optimal_width = max(base_width, max_word_len + 4, max_data_len + 3, len(header_title) if len(header_title) < 18 else 14)
        ws.column_dimensions[col_letter].width = min(max(optimal_width, 13), 48)

    if protect_readonly:
        ws.protection.sheet = True

    # 9. Optional veryHidden metadata & baseline sheet (_TZ_META)
    if meta_kv or meta_table_rows:
        ws_meta = wb.create_sheet(title="_TZ_META")
        ws_meta.sheet_state = "veryHidden"
        r_meta = 1
        for k, v in (meta_kv or {}).items():
            ws_meta.cell(row=r_meta, column=1, value=str(k))
            ws_meta.cell(row=r_meta, column=2, value="" if v is None else str(v))
            r_meta += 1
        if meta_table_headers:
            table_start = max(10, r_meta + 1)
            for c_idx, h in enumerate(meta_table_headers, start=1):
                ws_meta.cell(row=table_start, column=c_idx, value=str(h))
            for r_offset, row_vals in enumerate(meta_table_rows or [], start=1):
                for c_idx, val in enumerate(row_vals, start=1):
                    ws_meta.cell(row=table_start + r_offset, column=c_idx, value=val)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Động cơ xuất Excel đa trang (Workbook nhiều Sheet) chuẩn TechZone
# Dùng cho: Nút "Xuất Excel" / "Excel báo cáo tháng" / "Tải bảng lương Excel" / "Xuất Excel Chấm công & Phép" (reports.py)
# ==============================================================================
def create_multisheet_excel(sheets: List[Dict[str, Any]], company_name: Optional[str] = None) -> io.BytesIO:
    """
    Generate professional multi-sheet Excel file with TechZone branding.
    Includes freeze panes, auto-fit column widths, zebra striping, and safe padding.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    default_sheet = wb.active

    HEADER_FILL = PatternFill(start_color="FFE2E8F0", end_color="FFE2E8F0", fill_type="solid")  # Slate Gray Header
    HEADER_FONT = Font(name="Segoe UI", size=10, bold=True, color="FF000000")  # Black Header Text
    TITLE_FONT = Font(name="Segoe UI", size=15, bold=True, color="FF1E3A8A")
    SUBTITLE_FONT = Font(name="Segoe UI", size=10, italic=True, color="FF475569")
    BOLD_FONT = Font(name="Segoe UI", size=10, bold=True, color="FF000000")
    REGULAR_FONT = Font(name="Segoe UI", size=10, color="FF000000")
    TOTAL_FILL = PatternFill(start_color="FFE2E8F0", end_color="FFE2E8F0", fill_type="solid")
    ZEBRA_FILL = PatternFill(start_color="FFF8FAFC", end_color="FFF8FAFC", fill_type="solid")
    WHITE_FILL = PatternFill(start_color="FFFFFFFF", end_color="FFFFFFFF", fill_type="solid")

    THIN_BORDER = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )
    DOUBLE_BOTTOM_BORDER = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='double', color='0F172A')
    )

    for idx, s in enumerate(sheets):
        sheet_title = s.get("sheet_name", f"Sheet {idx + 1}")[:30]
        ws = wb.create_sheet(title=sheet_title)
        ws.views.sheetView[0].showGridLines = True

        title = s.get("title", "")
        subtitle = s.get("subtitle", "")
        columns = s.get("columns", [])
        data = s.get("data", [])
        include_totals = s.get("include_totals", False)
        total_keys = s.get("total_keys", [])

        num_cols = len(columns)
        last_col_letter = get_column_letter(max(num_cols, 1))

        # 1. Company Name Header
        ws.merge_cells(f"A1:{last_col_letter}1")
        ws["A1"] = f"TECHZONE - {company_name}" if company_name else "TECHZONE"
        ws["A1"].font = Font(name="Segoe UI", size=11, bold=True, color="FF1E3A8A")
        ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[1].height = 20

        # 2. Report Title
        ws.merge_cells(f"A2:{last_col_letter}2")
        ws["A2"] = title.upper()
        ws["A2"].font = TITLE_FONT
        ws["A2"].alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[2].height = 26

        # 3. Subtitle / Timestamp
        ws.merge_cells(f"A3:{last_col_letter}3")
        ws["A3"] = subtitle
        ws["A3"].font = SUBTITLE_FONT
        ws["A3"].alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[3].height = 18

        ws.row_dimensions[4].height = 10
        row_idx = 5

        # 4. Table Headers
        ws.row_dimensions[row_idx].height = 36
        for col_idx, col in enumerate(columns, start=1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.value = col.get("title", col.get("key"))
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = THIN_BORDER

        row_idx += 1

        # 5. Data Rows
        for d_idx, item in enumerate(data):
            ws.row_dimensions[row_idx].height = 23
            row_fill = ZEBRA_FILL if d_idx % 2 == 1 else WHITE_FILL

            for col_idx, col in enumerate(columns, start=1):
                cell = ws.cell(row=row_idx, column=col_idx)
                val = item.get(col["key"])
                fmt = col.get("format", "text")

                if val is None:
                    cell.value = ""
                elif fmt == "currency":
                    cell.value = float(val)
                    cell.number_format = '#,##0 "đ"'
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif fmt == "number":
                    cell.value = float(val) if isinstance(val, (int, float)) else val
                    cell.number_format = '#,##0.0' if isinstance(cell.value, float) and not cell.value.is_integer() else '#,##0'
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif fmt == "percentage":
                    cell.value = float(val) / 100.0 if float(val) > 1 else float(val)
                    cell.number_format = '0.0%'
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.value = str(val)
                    cell.alignment = Alignment(horizontal="center" if col.get("align") == "center" else "left", vertical="center")

                cell.font = REGULAR_FONT
                cell.fill = row_fill
                cell.border = THIN_BORDER
            row_idx += 1

        # 6. Totals Row
        if include_totals and total_keys:
            ws.row_dimensions[row_idx].height = 26
            first_total_col = True
            for col_idx, col in enumerate(columns, start=1):
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.fill = TOTAL_FILL
                cell.font = BOLD_FONT
                cell.border = DOUBLE_BOTTOM_BORDER

                if col["key"] in total_keys:
                    total_val = sum(float(item.get(col["key"]) or 0) for item in data)
                    cell.value = total_val
                    if col.get("format") == "currency":
                        cell.number_format = '#,##0 "đ"'
                    elif col.get("format") == "number":
                        cell.number_format = '#,##0.0' if not float(total_val).is_integer() else '#,##0'
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif first_total_col:
                    cell.value = "TỔNG CỘNG"
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                    first_total_col = False

        # 7. Freeze Panes
        freeze_cell = s.get("freeze_cell")
        if freeze_cell:
            ws.freeze_panes = freeze_cell
        elif num_cols >= 4:
            if columns and columns[0].get("key") in ["salary_period_label", "period", "salary_period"]:
                ws.freeze_panes = "B6"
            else:
                ws.freeze_panes = "C6"
        else:
            ws.freeze_panes = "A6"

        # 8. Set Column Widths
        for col_idx, col in enumerate(columns, start=1):
            col_letter = get_column_letter(col_idx)
            header_title = str(col.get("title", col.get("key", "")))

            words = header_title.replace("/", " ").replace("(", " ").replace(")", " ").split()
            max_word_len = max([len(w) for w in words] + [0])

            data_lens = []
            for r in range(6, row_idx):
                v = ws.cell(row=r, column=col_idx).value
                if v is not None:
                    data_lens.append(len(str(v)))
            max_data_len = max(data_lens + [0])

            if col.get("format") == "currency":
                max_data_len += 5

            base_width = col.get("width", 14)
            optimal_width = max(base_width, max_word_len + 4, max_data_len + 3, len(header_title) if len(header_title) < 18 else 14)
            ws.column_dimensions[col_letter].width = min(max(optimal_width, 13), 48)

    # Remove the initial blank sheet
    if default_sheet in wb.worksheets:
        wb.remove(default_sheet)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output
