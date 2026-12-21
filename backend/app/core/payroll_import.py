# ==============================================================================
# Tác giả / Phụ trách: Võ Hoàng Bảo
# Trang Frontend: Modal "Nhập bảng lương từ Excel" (PayrollImportDialog.tsx)
#   & nút "Nhập Excel" / "Khôi phục gốc" trên "Quản lý bảng lương" (PayrollPage.tsx)
# Tra cứu nhanh: Nhấn Ctrl+F gõ "Nhập bảng lương từ Excel", "Tải file mẫu (.xlsx)",
#   "Xác nhận nạp", "Khôi phục gốc" để nhảy tới hàm đọc & phân loại Excel.
# ==============================================================================
import io
import os
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
import openpyxl
from sqlalchemy import text


MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_ROWS = 500
FIRST_DATA_ROW = 4
META_SHEET_NAME = "_TZ_META"
EMPLOYEE_CODE_PATTERN = r"^TZ-([A-Z0-9]{2,}|\d{3,})$"

# Tiêu chuẩn v1 (17 cột) giữ nguyên để tương thích ngược với file mẫu cũ & unit tests
EXPECTED_HEADERS = [
    "Mã nhân viên (*)",
    "Họ và tên",
    "Cửa hàng",
    "Chức danh",
    "Lương hợp đồng",
    "Công chuẩn kỳ",
    "Công đang tính",
    "Công thực tế",
    "Phép có lương",
    "OT thường (giờ)",
    "OT Chủ nhật (giờ)",
    "OT Lễ Tết (giờ)",
    "Hoa hồng ngoài POS",
    "Thưởng bổ sung",
    "Phụ cấp đặc thù",
    "Khấu trừ vi phạm / bồi hoàn",
    "Ghi chú",
]

# Tiêu chuẩn v2 (18 cột): thêm cột chỉ đọc "Nghỉ Lễ có lương" cạnh "Phép có lương"
TEMPLATE_HEADERS_V2 = [
    "Mã nhân viên (*)",
    "Họ và tên",
    "Cửa hàng",
    "Chức danh",
    "Lương hợp đồng",
    "Công chuẩn kỳ",
    "Công đang tính",
    "Công thực tế",
    "Phép có lương",
    "Nghỉ Lễ có lương",
    "OT thường (giờ)",
    "OT Chủ nhật (giờ)",
    "OT Lễ Tết (giờ)",
    "Hoa hồng ngoài POS",
    "Thưởng bổ sung",
    "Phụ cấp đặc thù",
    "Khấu trừ vi phạm / bồi hoàn",
    "Ghi chú",
]

TOTAL_ROW_LABELS = {"TỔNG CỘNG", "TONG CONG", "TOTAL", "CỘNG", "CONG"}


# [Võ Hoàng Bảo | Helper] Chuẩn hóa tên tiêu đề cột Excel (bỏ khoảng trắng thừa, viết thường) để tự nhận diện cột khi "Nhập bảng lương từ Excel"
# Tham số trả về: str (chuỗi tiêu đề đã chuẩn hóa hoặc "" nếu None).
def _normalize_header(text_val: Any) -> str:
    if text_val is None:
        return ""
    s = str(text_val).strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


HEADER_ALIASES: Dict[str, set] = {
    "employee_code": {"mã nv", "mã nhân viên", "mã nhân viên (*)"},
    "actual_working_days": {"công thực tế"},
    "paid_leave_days": {"phép có lương"},
    "holiday_paid_days": {"nghỉ lễ có lương"},
    "ot_normal": {"ot thường (giờ)", "ot thường"},
    "ot_weekend": {"ot chủ nhật (giờ)", "ot chủ nhật"},
    "ot_holiday": {"ot lễ tết (giờ)", "ot lễ tết"},
    "extra_commission": {"hoa hồng ngoài pos"},
    "extra_bonus": {"thưởng bổ sung"},
    "extra_allowance": {"phụ cấp đặc thù", "pc đặc thù"},
    "extra_penalty": {"khấu trừ vi phạm / bồi hoàn", "khấu trừ vi phạm"},
    "note": {"ghi chú"},
}

EDITABLE_FIELD_KEYS = (
    "actual_working_days",
    "paid_leave_days",
    "extra_commission",
    "extra_bonus",
    "extra_allowance",
    "extra_penalty",
    "note",
)


# [Võ Hoàng Bảo | Helper] Ngoại lệ cấu trúc file Excel không hợp lệ trong Modal "Nhập bảng lương từ Excel" (PayrollImportDialog.tsx)
# Tham số trả về: Exception (bị bắt và chuyển thành HTTP 400 Bad Request).
class ImportFileError(Exception):
    """Lỗi định dạng cấu trúc file import (trả về 400 Bad Request)."""
    pass


# [Võ Hoàng Bảo | Helper] Làm sạch tên file .xlsx tải lên trước khi lưu vào bảng lịch sử payroll_import_batches
# Tham số trả về: str (tên file an toàn tối đa 255 ký tự, mặc định "import.xlsx").
def sanitize_file_name(name: Optional[str]) -> str:
    if not name:
        return "import.xlsx"
    base = os.path.basename(name.replace("\\", "/"))
    cleaned = "".join(ch for ch in base if ord(ch) >= 32 and ord(ch) != 0x7F)
    cleaned = cleaned.strip()[:255]
    return cleaned if cleaned else "import.xlsx"


# [Võ Hoàng Bảo | Helper] Đọc sheet ẩn _TZ_META lấy template_stamp, source_type và baseline_map hỗ trợ Round-Trip Export -> Import
# Tham số trả về: Tuple[Dict[str, str], Dict[str, Dict[str, Any]]] — (meta_kv, baseline_map).
def _read_meta_sheet(wb_data) -> Tuple[Dict[str, str], Dict[str, Dict[str, Any]]]:
    """Đọc sheet ẩn _TZ_META (nếu có). Trả về (meta_kv, baseline_map)."""
    if META_SHEET_NAME not in wb_data.sheetnames:
        return {}, {}

    ws_meta = wb_data[META_SHEET_NAME]
    meta_kv: Dict[str, str] = {}
    baseline_map: Dict[str, Dict[str, Any]] = {}
    table_headers: Optional[List[str]] = None

    for row in ws_meta.iter_rows(min_row=1, max_row=MAX_ROWS + 30, max_col=8, values_only=True):
        if not row or all(c is None or str(c).strip() == "" for c in row):
            continue
        first_cell = str(row[0]).strip() if row[0] is not None else ""
        if table_headers is None:
            if first_cell == "employee_code":
                table_headers = [str(c).strip() if c is not None else "" for c in row]
            elif first_cell:
                val = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
                meta_kv[first_cell] = val
        else:
            code = first_cell.upper()
            if not code:
                continue
            rec: Dict[str, Any] = {}
            for idx, h in enumerate(table_headers):
                if not h or idx >= len(row):
                    continue
                rec[h] = row[idx]
            baseline_map[code] = rec

    return meta_kv, baseline_map


# [Võ Hoàng Bảo | Helper] Quét dòng 1..10 tìm dòng tiêu đề chứa cột Mã NV và ánh xạ vị trí từng cột trong file Excel
# Tham số trả về: Tuple[Optional[int], Dict[str, int]] — (số thứ tự dòng header hoặc None, map tên_trường -> chỉ_số_cột).
def _detect_header_row(preview_rows: List[Tuple[Any, ...]]) -> Tuple[Optional[int], Dict[str, int]]:
    """Quét dòng 1..10 tìm dòng tiêu đề chứa cột Mã NV và ánh xạ các cột theo tên chuẩn hóa."""
    for offset, row in enumerate(preview_rows):
        row_num = offset + 1
        col_map: Dict[str, int] = {}
        for col_idx, cell_val in enumerate(row):
            norm = _normalize_header(cell_val)
            if not norm:
                continue
            for field_key, aliases in HEADER_ALIASES.items():
                if norm in aliases and field_key not in col_map:
                    col_map[field_key] = col_idx
                    break
        if "employee_code" in col_map:
            return row_num, col_map
    return None, {}


# [Võ Hoàng Bảo | Helper] Ép giá trị ô Excel sang số thực float an toàn
# Tham số trả về: Optional[float] (giá trị float hoặc None nếu ô rỗng/không hợp lệ).
def _to_float_or_none(val: Any) -> Optional[float]:
    if val is None or str(val).strip() == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


# [Võ Hoàng Bảo | Helper] Chuyển giá trị ô Excel sang boolean ("true", "1", "yes")
# Tham số trả về: bool.
def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    return str(val).strip().lower() in ("true", "1", "yes")


# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Nhập bảng lương từ Excel" — Đọc & kiểm tra file .xlsx khi xem trước (POST /payrolls/import/preview) (PayrollImportDialog.tsx)
# Tham số trả về: Dict[str, Any] gồm: template_stamp, source_type, baseline_map, rows, errors, warnings.
# ==============================================================================
def parse_import_workbook_detailed(content: bytes, period: str) -> Dict[str, Any]:
    """
    Parse đa định dạng file Excel import bảng lương:
      - File Xuất bảng lương mới (có _TZ_META, source_type='PAYROLL_EXPORT')
      - File Mẫu Nhập mới/cũ (có hoặc không có _TZ_META, source_type='IMPORT_TEMPLATE')
      - File Xuất bảng lương cũ (không có _TZ_META, source_type='PAYROLL_EXPORT_LEGACY')
    Trả về dict: {template_stamp, source_type, baseline_map, rows, errors, warnings}.
    Nếu lỗi cấu trúc file -> raise ImportFileError.
    """
    try:
        wb_data = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        raise ImportFileError("File không phải .xlsx hợp lệ")

    try:
        wb_formula = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=False)
    except Exception:
        wb_data.close()
        raise ImportFileError("File không phải .xlsx hợp lệ")

    try:
        data_sheet_name = next((n for n in wb_data.sheetnames if n != META_SHEET_NAME), None)
        if not data_sheet_name:
            raise ImportFileError("File Excel không có trang dữ liệu hợp lệ")
        ws_data = wb_data[data_sheet_name]
        ws_formula = wb_formula[data_sheet_name]

        meta_kv, baseline_map = _read_meta_sheet(wb_data)
        parse_warnings: List[Dict[str, Any]] = []

        # Đọc tối đa 10 dòng đầu (tối đa 40 cột) để nhận diện tiêu đề & metadata fallback
        top_rows_data = list(ws_data.iter_rows(min_row=1, max_row=10, max_col=40, values_only=True))
        if len(top_rows_data) < 3:
            raise ImportFileError("File không đúng mẫu, thiếu thông tin tiêu đề")

        source_type: str = "IMPORT_TEMPLATE"
        template_stamp: Optional[str] = None

        # 1. Xác định nguồn file, kỳ lương và mốc dữ liệu (template_stamp)
        if meta_kv:
            source_type = meta_kv.get("source_type") or "IMPORT_TEMPLATE"
            meta_period = meta_kv.get("salary_period", "").strip()
            if meta_period != period:
                raise ImportFileError(
                    f"Kỳ lương trong file (Kỳ lương: {meta_period or 'trống'}) không khớp với kỳ đang thao tác (Kỳ lương: {period})"
                )
            template_stamp = meta_kv.get("template_stamp", "").strip() or None
            if not template_stamp:
                raise ImportFileError("File thiếu thông tin mốc dữ liệu trong metadata")
        else:
            row1 = top_rows_data[0]
            b1_val = str(row1[1]).strip() if len(row1) > 1 and row1[1] is not None else ""
            c1_val = str(row1[2]).strip() if len(row1) > 2 and row1[2] is not None else ""

            # Kiểm tra file Xuất Excel cũ (không có _TZ_META): tiêu đề chứa "KỲ YYYY-MM" ở dòng 1..3
            legacy_period: Optional[str] = None
            for r_top in top_rows_data[:3]:
                for cell in r_top:
                    if cell is None:
                        continue
                    m = re.search(r"KỲ\s+(\d{4}-\d{2})", str(cell), flags=re.IGNORECASE)
                    if m:
                        legacy_period = m.group(1)
                        break
                if legacy_period:
                    break

            if legacy_period and not b1_val.startswith("Kỳ lương:"):
                if legacy_period != period:
                    raise ImportFileError(
                        f"Kỳ lương trong file (Kỳ {legacy_period}) không khớp với kỳ đang thao tác (Kỳ lương: {period})"
                    )
                source_type = "PAYROLL_EXPORT_LEGACY"
                template_stamp = None
                parse_warnings.append({
                    "employee_code": "",
                    "type": "NO_STAMP_VERIFICATION",
                    "message": "File Xuất Excel thuộc định dạng cũ không có mốc kiểm tra đồng bộ (_TZ_META). Hệ thống vẫn đọc được nhưng khuyến nghị xuất lại file mới nhất."
                })
            else:
                # Nhánh Template v1 truyền thống: bắt buộc B1 và C1
                expected_b1 = f"Kỳ lương: {period}"
                if b1_val != expected_b1:
                    raise ImportFileError(
                        f"Kỳ lương trong file ({b1_val or 'trống'}) không khớp với kỳ đang thao tác ({expected_b1})"
                    )
                stamp_prefix = "Mốc dữ liệu:"
                if not c1_val.startswith(stamp_prefix):
                    raise ImportFileError("File không đúng mẫu, thiếu ô mốc dữ liệu C1")
                template_stamp = c1_val[len(stamp_prefix):].strip()
                if not template_stamp:
                    raise ImportFileError("File không đúng mẫu, mốc dữ liệu C1 trống")
                source_type = "IMPORT_TEMPLATE"

        # 2. Dò dòng header động và ánh xạ cột theo tên chuẩn hóa
        header_row_idx, col_map = _detect_header_row(top_rows_data)
        if header_row_idx is None:
            raise ImportFileError("File không đúng mẫu, không tìm thấy dòng tiêu đề chứa cột Mã NV / Mã nhân viên")

        # Kiểm tra có đủ ít nhất một cột nhập liệu hợp lệ
        present_editable = [k for k in EDITABLE_FIELD_KEYS if k in col_map]
        if not present_editable:
            raise ImportFileError("File không đúng mẫu, thiếu các cột dữ liệu công hoặc khoản bổ sung, hãy tải mẫu mới")

        # Với file Mẫu nhập (IMPORT_TEMPLATE), yêu cầu tối thiểu có các cột nhập chính
        if source_type == "IMPORT_TEMPLATE":
            required_template_fields = ("actual_working_days", "paid_leave_days", "extra_commission", "extra_bonus", "extra_allowance", "extra_penalty")
            missing = [f for f in required_template_fields if f not in col_map]
            if missing:
                raise ImportFileError("File không đúng mẫu, thiếu cột nhập liệu bắt buộc, hãy tải mẫu mới")

        max_needed_col = max(col_map.values()) + 1
        data_start_row = header_row_idx + 1
        # Đọc dư 5 dòng để trừ dòng TỔNG CỘNG / dòng trống cuối mà vẫn bắt chuẩn giới hạn 500 NV
        read_max_row = data_start_row + MAX_ROWS + 5

        data_rows = list(ws_data.iter_rows(min_row=data_start_row, max_row=read_max_row, max_col=max_needed_col, values_only=True))
        formula_rows = list(ws_formula.iter_rows(min_row=data_start_row, max_row=read_max_row, max_col=max_needed_col, values_only=True))

        rows: List[Dict[str, Any]] = []
        errors: List[Dict[str, Any]] = []
        seen_employee_codes: set = set()
        non_empty_row_count = 0

        emp_col = col_map["employee_code"]

        def cell_at(row_tuple: Tuple[Any, ...], key: str) -> Any:
            idx = col_map.get(key)
            if idx is None or idx >= len(row_tuple):
                return None
            return row_tuple[idx]

        for idx, (r_data, r_form) in enumerate(zip(data_rows, formula_rows)):
            row_idx = data_start_row + idx

            a_val = r_data[emp_col] if emp_col < len(r_data) else None
            a_str = str(a_val).strip() if a_val is not None else ""

            # Bỏ qua dòng tổng kết (TỔNG CỘNG / TOTAL) của file Xuất Excel
            if a_str.upper() in TOTAL_ROW_LABELS:
                continue

            input_cells = [cell_at(r_data, k) for k in present_editable]
            has_input_data = any(c is not None and str(c).strip() != "" for c in input_cells)
            has_emp_code = a_str != ""

            if not has_emp_code and not has_input_data:
                continue

            non_empty_row_count += 1
            if non_empty_row_count > MAX_ROWS:
                raise ImportFileError("File chứa quá 500 dòng dữ liệu nhân viên")

            if not has_emp_code and has_input_data:
                errors.append({
                    "row_index": row_idx,
                    "employee_code": "",
                    "field": "employee_code",
                    "reason": "Thiếu mã nhân viên"
                })
                continue

            emp_code = a_str.upper()
            if not re.match(EMPLOYEE_CODE_PATTERN, emp_code):
                errors.append({
                    "row_index": row_idx,
                    "employee_code": emp_code,
                    "field": "employee_code",
                    "reason": f"Mã nhân viên '{emp_code}' không đúng định dạng (TZ-xxx hoặc TZ-DIR)"
                })
                continue

            if emp_code in seen_employee_codes:
                errors.append({
                    "row_index": row_idx,
                    "employee_code": emp_code,
                    "field": "employee_code",
                    "reason": f"Mã nhân viên {emp_code} bị lặp lại trong file"
                })
                continue
            seen_employee_codes.add(emp_code)

            row_has_error = False

            def parse_number_cell(key: str, field_name: str) -> Tuple[Optional[float], bool]:
                nonlocal row_has_error
                if key not in col_map:
                    return None, True
                val_data = cell_at(r_data, key)
                val_form = cell_at(r_form, key)

                if val_data is None and isinstance(val_form, str) and val_form.strip().startswith("="):
                    errors.append({
                        "row_index": row_idx,
                        "employee_code": emp_code,
                        "field": field_name,
                        "reason": "Ô chứa công thức chưa được Excel tính — mở file bằng Excel, bấm Lưu rồi tải lên lại"
                    })
                    row_has_error = True
                    return None, False

                if val_data is None or str(val_data).strip() == "":
                    return None, True

                if isinstance(val_data, bool):
                    errors.append({
                        "row_index": row_idx,
                        "employee_code": emp_code,
                        "field": field_name,
                        "reason": "Ô phải là số"
                    })
                    row_has_error = True
                    return None, False

                if isinstance(val_data, (int, float)):
                    return float(val_data), True

                try:
                    cleaned = str(val_data).strip().replace("đ", "").replace("Đ", "").replace(",", "").strip()
                    num = float(cleaned)
                    return num, True
                except ValueError:
                    errors.append({
                        "row_index": row_idx,
                        "employee_code": emp_code,
                        "field": field_name,
                        "reason": "Ô phải là số"
                    })
                    row_has_error = True
                    return None, False

            actual_days, _ = parse_number_cell("actual_working_days", "actual_working_days")
            paid_leave, _ = parse_number_cell("paid_leave_days", "paid_leave_days")

            ot_norm, _ = parse_number_cell("ot_normal", "ot_normal")
            ot_wknd, _ = parse_number_cell("ot_weekend", "ot_weekend")
            ot_holi, _ = parse_number_cell("ot_holiday", "ot_holiday")

            extra_comm, _ = parse_number_cell("extra_commission", "extra_commission")
            extra_bonus, _ = parse_number_cell("extra_bonus", "extra_bonus")
            extra_allowance, _ = parse_number_cell("extra_allowance", "extra_allowance")
            extra_penalty, _ = parse_number_cell("extra_penalty", "extra_penalty")

            q_val = cell_at(r_data, "note") if "note" in col_map else None
            note = str(q_val).strip()[:255] if q_val is not None and str(q_val).strip() != "" else None

            if not row_has_error:
                rows.append({
                    "row_index": row_idx,
                    "employee_code": emp_code,
                    "actual_working_days": actual_days,
                    "paid_leave_days": paid_leave,
                    "extra_commission": extra_comm if extra_comm is not None else 0.0,
                    "extra_bonus": extra_bonus if extra_bonus is not None else 0.0,
                    "extra_allowance": extra_allowance if extra_allowance is not None else 0.0,
                    "extra_penalty": extra_penalty if extra_penalty is not None else 0.0,
                    "note": note,
                    "ot_file": (ot_norm, ot_wknd, ot_holi),
                })

        return {
            "template_stamp": template_stamp,
            "source_type": source_type,
            "baseline_map": baseline_map,
            "rows": rows,
            "errors": errors,
            "warnings": parse_warnings,
        }

    finally:
        wb_data.close()
        wb_formula.close()


# [Võ Hoàng Bảo | Helper] Wrapper tương thích ngược gọi parse_import_workbook_detailed
# Tham số trả về: Tuple[Optional[str], List[Dict[str, Any]], List[Dict[str, Any]]] — (template_stamp, rows, errors).
def parse_import_workbook(content: bytes, period: str) -> Tuple[Optional[str], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Wrapper tương thích ngược trả về (template_stamp, rows, errors)."""
    parsed = parse_import_workbook_detailed(content, period)
    return parsed["template_stamp"], parsed["rows"], parsed["errors"]


# [Võ Hoàng Bảo | Helper] Truy vấn tổng giờ OT đã duyệt chia 3 mức (ngày thường, Chủ nhật, ngày Lễ) theo employee_id để đối soát khi "Tải file mẫu (.xlsx)" & "Nhập bảng lương từ Excel"
# Tham số trả về: Dict[int, Tuple[float, float, float]] — {employee_id: (ot_normal_hours, ot_weekend_hours, ot_holiday_hours)}.
async def get_approved_ot_hours(db, period: str) -> Dict[int, Tuple[float, float, float]]:
    """Đọc số giờ OT đã duyệt chia 3 mức (thường, chủ nhật, lễ) theo employee_id."""
    res = await db.execute(text("""
        SELECT
            a.employee_id,
            SUM(CASE
                WHEN h.holiday_date IS NOT NULL THEN 0
                WHEN EXTRACT(DOW FROM a.work_date) = 0 THEN 0
                ELSE COALESCE(ota.approved_hours, 0)
            END) AS ot_normal_hours,
            SUM(CASE
                WHEN h.holiday_date IS NOT NULL THEN 0
                WHEN EXTRACT(DOW FROM a.work_date) = 0 THEN COALESCE(ota.approved_hours, 0)
                ELSE 0
            END) AS ot_weekend_hours,
            SUM(CASE
                WHEN h.holiday_date IS NOT NULL THEN COALESCE(ota.approved_hours, 0)
                ELSE 0
            END) AS ot_holiday_hours
        FROM attendances a
        JOIN attendance_overtime_approvals ota ON a.attendance_id = ota.attendance_id AND ota.decision = 'APPROVED'
        LEFT JOIN public.public_holidays h ON a.work_date = h.holiday_date
        WHERE TO_CHAR(a.work_date, 'YYYY-MM') = :period
        GROUP BY a.employee_id
    """), {"period": period})

    ot_map = {}
    for r in res.fetchall():
        ot_map[r[0]] = (float(r[1] or 0), float(r[2] or 0), float(r[3] or 0))
    return ot_map


# [Võ Hoàng Bảo | Helper] Chuẩn hóa bản ghi override thành Tuple để so sánh phát hiện thay đổi giữa file Excel và dữ liệu DB/baseline
# Tham số trả về: Tuple gồm các giá trị ngày nghỉ, hoa hồng, thưởng, phụ cấp, khấu trừ và ghi chú đã chuẩn hóa.
def _norm(rec: Dict[str, Any]) -> Tuple:
    """Chuẩn hóa dữ liệu override để so sánh chính xác giữa DB và File."""
    d2 = lambda v: None if v is None else Decimal(str(v)).quantize(Decimal("0.01"))
    return (
        d2(rec.get("unpaid_leave_days")),
        d2(rec.get("paid_leave_days")),
        int(round(float(rec.get("extra_commission") or 0))),
        int(round(float(rec.get("extra_bonus") or 0))),
        int(round(float(rec.get("extra_allowance") or 0))),
        int(round(float(rec.get("extra_penalty") or 0))),
        (str(rec.get("note")).strip() if rec.get("note") and str(rec.get("note")).strip() else None)
    )


# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Nhập bảng lương từ Excel" — Phân loại dòng thành CREATE / UPDATE / DELETE / UNCHANGED & phát hiện lỗi trước khi bấm "Xác nhận nạp" (PayrollImportDialog.tsx)
# Tham số trả về: Dict[str, Any] gồm: standard_working_days, actions, invalid_records, warnings.
# ==============================================================================
async def classify_import_rows(
    db,
    period: str,
    rows: List[Dict[str, Any]],
    source_type: str = "IMPORT_TEMPLATE",
    baseline_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Kiểm tra nghiệp vụ và phân loại từng dòng thành CREATE, UPDATE, DELETE, UNCHANGED.
    Trả về: {standard_working_days, actions, invalid_records, warnings}
    """
    # 1. Đọc ngày công chuẩn
    std_res = await db.execute(text("SELECT public.fn_payroll_standard_days(:period)"), {"period": period})
    raw_std = std_res.scalar_one_or_none()
    std = Decimal(str(raw_std or 26.0))

    # 2. Đọc danh sách nhân viên hợp lệ cho kỳ lương (ACTIVE/PROBATION hoặc đủ điều kiện tính lương kỳ này / đã có trong bảng lương kỳ này)
    emp_res = await db.execute(text("""
        SELECT employee_id, employee_code, full_name, employment_status
        FROM employees
        WHERE employment_status IN ('ACTIVE', 'PROBATION')
           OR employee_id IN (SELECT employee_id FROM payrolls WHERE salary_period = :period)
           OR public.fn_payroll_employee_eligible(
               employee_id,
               TO_DATE(:period || '-01', 'YYYY-MM-DD'),
               (TO_DATE(:period || '-01', 'YYYY-MM-DD') + INTERVAL '1 month - 1 day')::DATE
           )
    """), {"period": period})
    emp_map = {r[1]: {"employee_id": r[0], "full_name": r[2]} for r in emp_res.fetchall()}

    # 3. Đọc override hiện có trong DB
    ov_res = await db.execute(text("""
        SELECT salary_period, employee_id, batch_id, unpaid_leave_days, paid_leave_days,
               extra_commission, extra_bonus, extra_allowance, extra_penalty, note
        FROM public.payroll_import_overrides
        WHERE salary_period = :period
    """), {"period": period})
    db_overrides = {r[1]: dict(r._mapping) for r in ov_res.fetchall()}

    # 4. Đọc OT đã duyệt
    approved_ot = await get_approved_ot_hours(db, period)

    # 5. Đọc điều chỉnh tay hiện có
    adj_res = await db.execute(text("""
        SELECT p.employee_id, a.addition_amount, a.deduction_amount
        FROM payrolls p
        JOIN payroll_manual_adjustments a USING (payroll_id)
        WHERE p.salary_period = :period
    """), {"period": period})
    adj_map = {r[0]: (float(r[1] or 0), float(r[2] or 0)) for r in adj_res.fetchall()}

    # 6. Đọc dữ liệu bảng lương hiện tại & ngày nghỉ Lễ có lương (cho diff baseline & công thức chuẩn)
    pr_res = await db.execute(text("""
        SELECT employee_id, actual_working_days, paid_leave_days, holiday_paid_days
        FROM payrolls
        WHERE salary_period = :period
    """), {"period": period})
    payroll_base_map: Dict[int, Dict[str, float]] = {}
    for pr_row in pr_res.fetchall():
        payroll_base_map[pr_row[0]] = {
            "actual_working_days": float(pr_row[1] or 0),
            "paid_leave_days": float(pr_row[2] or 0),
            "holiday_paid_days": float(pr_row[3] or 0),
        }

    hol_res = await db.execute(text("""
        SELECT emp_hol.employee_id, public.fn_employee_holiday_paid_days(emp_hol.employee_id, :period) AS holiday_paid_days
        FROM public.employees emp_hol
        WHERE emp_hol.employment_status IN ('ACTIVE', 'PROBATION')
           OR emp_hol.employee_id IN (SELECT employee_id FROM payrolls WHERE salary_period = :period)
           OR public.fn_payroll_employee_eligible(
               emp_hol.employee_id,
               TO_DATE(:period || '-01', 'YYYY-MM-DD'),
               (TO_DATE(:period || '-01', 'YYYY-MM-DD') + INTERVAL '1 month - 1 day')::DATE
           )
    """), {"period": period})
    holiday_map: Dict[int, Decimal] = {}
    for h_row in hol_res.fetchall():
        if len(h_row) >= 2 and isinstance(h_row[1], (int, float, Decimal)):
            holiday_map[h_row[0]] = Decimal(str(h_row[1])).quantize(Decimal("0.01"))

    is_export_source = source_type in ("PAYROLL_EXPORT", "PAYROLL_EXPORT_LEGACY")
    baseline_lookup = baseline_map or {}

    invalid_records: List[Dict[str, Any]] = []
    actions: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    for r in rows:
        row_idx = r.get("row_index")
        code = r["employee_code"]

        if code not in emp_map:
            invalid_records.append({
                "row_index": row_idx,
                "employee_code": code,
                "field": "employee_code",
                "reason": f"Nhân viên '{code}' không tồn tại hoặc đã nghỉ việc"
            })
            continue

        emp_info = emp_map[code]
        emp_id = emp_info["employee_id"]
        full_name = emp_info["full_name"]
        db_rec = db_overrides.get(emp_id)

        actual_days_raw = r.get("actual_working_days")
        paid_leave_raw = r.get("paid_leave_days")

        has_actual = actual_days_raw is not None
        has_paid = paid_leave_raw is not None

        if has_actual != has_paid:
            invalid_records.append({
                "row_index": row_idx,
                "employee_code": code,
                "field": "actual_working_days",
                "reason": "Nhập Công thực tế thì phải nhập Phép có lương (ghi 0 nếu không có) và ngược lại"
            })
            continue

        # Với file Xuất bảng lương (PAYROLL_EXPORT / LEGACY):
        # Chỉ xem là ghi đè công nếu nhân viên đã có override công sẵn HOẶC HR thực sự sửa khác baseline.
        override_attendance = has_actual and has_paid
        if is_export_source and override_attendance:
            meta_base = baseline_lookup.get(code)
            pr_base = payroll_base_map.get(emp_id)
            if meta_base:
                base_actual = _to_float_or_none(meta_base.get("base_actual_days"))
                base_paid = _to_float_or_none(meta_base.get("base_paid_leave"))
                has_existing_att_ov = _to_bool(meta_base.get("has_existing_override"))
            elif pr_base:
                base_actual = pr_base["actual_working_days"]
                base_paid = pr_base["paid_leave_days"]
                has_existing_att_ov = bool(
                    db_rec is not None and (db_rec.get("unpaid_leave_days") is not None or db_rec.get("paid_leave_days") is not None)
                )
            else:
                base_actual = None
                base_paid = None
                has_existing_att_ov = bool(
                    db_rec is not None and (db_rec.get("unpaid_leave_days") is not None or db_rec.get("paid_leave_days") is not None)
                )

            same_as_base = (
                base_actual is not None
                and base_paid is not None
                and abs(float(actual_days_raw) - base_actual) < 1e-4
                and abs(float(paid_leave_raw) - base_paid) < 1e-4
            )
            if not has_existing_att_ov and same_as_base:
                override_attendance = False

        hol_dec = holiday_map.get(
            emp_id,
            Decimal(str(payroll_base_map.get(emp_id, {}).get("holiday_paid_days", 0.0))).quantize(Decimal("0.01")),
        )

        row_error = False
        cong_dec: Optional[Decimal] = None
        phep_dec: Optional[Decimal] = None
        unpaid_dec: Optional[Decimal] = None

        if override_attendance:
            if abs(actual_days_raw - round(actual_days_raw, 2)) > 1e-6:
                invalid_records.append({
                    "row_index": row_idx,
                    "employee_code": code,
                    "field": "actual_working_days",
                    "reason": f"Công thực tế ({actual_days_raw}) có nhiều hơn 2 chữ số thập phân"
                })
                row_error = True

            if abs(paid_leave_raw - round(paid_leave_raw, 2)) > 1e-6:
                invalid_records.append({
                    "row_index": row_idx,
                    "employee_code": code,
                    "field": "paid_leave_days",
                    "reason": f"Phép có lương ({paid_leave_raw}) có nhiều hơn 2 chữ số thập phân"
                })
                row_error = True

            cong_round = round(actual_days_raw, 2)
            phep_round = round(paid_leave_raw, 2)

            if not (0 <= cong_round <= float(std)):
                invalid_records.append({
                    "row_index": row_idx,
                    "employee_code": code,
                    "field": "actual_working_days",
                    "reason": f"Công thực tế ({cong_round}) vượt công chuẩn ({std}). Giờ làm thêm phải được duyệt ở màn Phê duyệt OT."
                })
                row_error = True

            if phep_round < 0:
                invalid_records.append({
                    "row_index": row_idx,
                    "employee_code": code,
                    "field": "paid_leave_days",
                    "reason": f"Phép có lương ({phep_round}) không thể nhỏ hơn 0"
                })
                row_error = True

            if not row_error:
                cong_dec = Decimal(str(cong_round)).quantize(Decimal("0.01"))
                phep_dec = Decimal(str(phep_round)).quantize(Decimal("0.01"))
                total_paid_days = (cong_dec + phep_dec + hol_dec).quantize(Decimal("0.01"))
                if total_paid_days > std:
                    invalid_records.append({
                        "row_index": row_idx,
                        "employee_code": code,
                        "field": "paid_leave_days",
                        "reason": (
                            f"Tổng công hưởng lương (Thực tế {cong_dec} + Phép {phep_dec}"
                            + (f" + Nghỉ Lễ {hol_dec}" if hol_dec > 0 else "")
                            + f" = {total_paid_days}) vượt công chuẩn ({std})"
                        )
                    })
                    row_error = True
                else:
                    unpaid_dec = (std - total_paid_days).quantize(Decimal("0.01"))

        money_fields = [
            ("extra_commission", "Hoa hồng ngoài POS"),
            ("extra_bonus", "Thưởng bổ sung"),
            ("extra_allowance", "Phụ cấp đặc thù"),
            ("extra_penalty", "Khấu trừ vi phạm / bồi hoàn"),
        ]

        parsed_money: Dict[str, int] = {}
        for key, label in money_fields:
            m_val = r.get(key, 0.0) or 0.0
            if abs(m_val - round(m_val)) > 1e-6:
                invalid_records.append({
                    "row_index": row_idx,
                    "employee_code": code,
                    "field": key,
                    "reason": f"{label} phải là số nguyên, không được có phần thập phân lẻ"
                })
                row_error = True
            m_int = int(round(m_val))
            if m_int < 0 or m_int > 100_000_000:
                invalid_records.append({
                    "row_index": row_idx,
                    "employee_code": code,
                    "field": key,
                    "reason": f"{label} ({m_int:,} đ) phải nằm trong khoảng từ 0 đến 100,000,000 đ"
                })
                row_error = True
            parsed_money[key] = m_int

        if row_error:
            continue

        note_val = r.get("note")
        note_str = str(note_val).strip() if note_val and str(note_val).strip() else None

        is_empty_row = (cong_dec is None) and all(v == 0 for v in parsed_money.values())
        if is_empty_row and note_str:
            warnings.append({
                "employee_code": code,
                "type": "NOTE_IGNORED",
                "message": f"Dòng nhân viên {code} không có công ghi đè hay khoản bổ sung nào, ghi chú sẽ bị bỏ qua"
            })

        file_rec = {
            "unpaid_leave_days": unpaid_dec,
            "paid_leave_days": phep_dec,
            "extra_commission": parsed_money["extra_commission"],
            "extra_bonus": parsed_money["extra_bonus"],
            "extra_allowance": parsed_money["extra_allowance"],
            "extra_penalty": parsed_money["extra_penalty"],
            "note": note_str if not is_empty_row else None
        }

        action = "UNCHANGED"
        if is_empty_row:
            action = "DELETE" if db_rec is not None else "UNCHANGED"
        else:
            if db_rec is None:
                action = "CREATE"
            else:
                action = "UNCHANGED" if _norm(file_rec) == _norm(db_rec) else "UPDATE"

        if action in ("CREATE", "UPDATE") and emp_id in adj_map:
            add_amt, ded_amt = adj_map[emp_id]
            warnings.append({
                "employee_code": code,
                "type": "MANUAL_ADJUSTMENT_EXISTING",
                "message": f"Nhân viên {code} đã có điều chỉnh thủ công (+{add_amt:,.0f} đ, -{ded_amt:,.0f} đ). Bản ghi import sẽ áp dụng đồng thời với điều chỉnh thủ công."
            })

        ot_file = r.get("ot_file")
        if ot_file and emp_id in approved_ot:
            app_norm, app_wknd, app_holi = approved_ot[emp_id]
            f_norm, f_wknd, f_holi = ot_file
            diffs = []
            if f_norm is not None and abs(f_norm - app_norm) > 0.01:
                diffs.append(f"OT thường: file {f_norm}h vs duyệt {app_norm}h")
            if f_wknd is not None and abs(f_wknd - app_wknd) > 0.01:
                diffs.append(f"OT Chủ nhật: file {f_wknd}h vs duyệt {app_wknd}h")
            if f_holi is not None and abs(f_holi - app_holi) > 0.01:
                diffs.append(f"OT Lễ Tết: file {f_holi}h vs duyệt {app_holi}h")
            if diffs:
                warnings.append({
                    "employee_code": code,
                    "type": "OVERTIME_READONLY_DIFF",
                    "message": f"Nhân viên {code} có giờ OT trên file khác giờ đã duyệt ({'; '.join(diffs)}). Giờ OT trên file chỉ để xem và sẽ không được áp dụng."
                })

        actions.append({
            "row_index": row_idx,
            "employee_id": emp_id,
            "employee_code": code,
            "full_name": full_name,
            "action": action,
            "override_attendance": cong_dec is not None,
            "actual_working_days": float(cong_dec) if cong_dec is not None else None,
            "paid_leave_days": float(phep_dec) if phep_dec is not None else None,
            "holiday_paid_days": float(hol_dec),
            "unpaid_leave_days": float(unpaid_dec) if unpaid_dec is not None else None,
            "extra_commission": parsed_money["extra_commission"],
            "extra_bonus": parsed_money["extra_bonus"],
            "extra_allowance": parsed_money["extra_allowance"],
            "extra_penalty": parsed_money["extra_penalty"],
            "note": note_str if not is_empty_row else None
        })

    return {
        "standard_working_days": float(std),
        "actions": actions,
        "invalid_records": invalid_records,
        "warnings": warnings,
    }
