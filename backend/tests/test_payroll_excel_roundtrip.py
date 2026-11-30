import io
import unittest
from decimal import Decimal
import openpyxl

from app.core.excel_exporter import create_styled_excel
from app.core.payroll_import import (
    classify_import_rows,
    parse_import_workbook_detailed,
)


def _build_export_excel(rows_data, period="2026-11", stamp="none", include_meta=True, baseline_rows=None) -> bytes:
    columns = [
        {"key": "employee_code", "title": "Mã NV", "width": 12, "align": "center"},
        {"key": "employee_name", "title": "Họ và Tên", "width": 24},
        {"key": "standard_working_days", "title": "Công chuẩn", "width": 13, "format": "number"},
        {"key": "actual_working_days", "title": "Công thực tế", "width": 13, "format": "number"},
        {"key": "paid_leave_days", "title": "Phép có lương", "width": 14, "format": "number"},
        {"key": "holiday_paid_days", "title": "Nghỉ Lễ có lương", "width": 16, "format": "number"},
        {"key": "extra_allowance_amount", "title": "PC đặc thù", "width": 16, "format": "currency"},
        {"key": "commission_amount", "title": "Hoa hồng POS", "width": 16, "format": "currency"},
        {"key": "extra_commission_amount", "title": "Hoa hồng ngoài POS", "width": 18, "format": "currency"},
        {"key": "system_bonus_amount", "title": "Thưởng KPI & Sự kiện", "width": 18, "format": "currency"},
        {"key": "extra_bonus_amount", "title": "Thưởng bổ sung", "width": 16, "format": "currency"},
        {"key": "extra_penalty_amount", "title": "Khấu trừ vi phạm", "width": 18, "format": "currency"},
        {"key": "net_salary", "title": "THỰC LĨNH (NET)", "width": 22, "format": "currency"},
        {"key": "import_note", "title": "Ghi chú", "width": 28},
    ]
    meta_kv = (
        {
            "schema_version": "2",
            "source_type": "PAYROLL_EXPORT",
            "salary_period": period,
            "template_stamp": stamp,
            "standard_working_days": "25.0",
        }
        if include_meta
        else None
    )
    meta_headers = (
        ["employee_code", "base_actual_days", "base_paid_leave", "base_holiday_paid", "has_existing_override"]
        if include_meta
        else None
    )
    stream = create_styled_excel(
        title=f"BẢNG LƯƠNG NHÂN SỰ TOÀN CHUỖI - KỲ {period}",
        subtitle="Test export",
        columns=columns,
        data=rows_data,
        include_totals=True,
        total_keys=["net_salary", "extra_bonus_amount"],
        sheet_name=f"Bang_Luong_{period}",
        editable_keys=[
            "actual_working_days",
            "paid_leave_days",
            "extra_allowance_amount",
            "extra_commission_amount",
            "extra_bonus_amount",
            "extra_penalty_amount",
            "import_note",
        ],
        meta_kv=meta_kv,
        meta_table_headers=meta_headers,
        meta_table_rows=baseline_rows if include_meta else None,
    )
    return stream.getvalue()


class _FakeResult:
    def __init__(self, value=None):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def fetchall(self):
        return self._value if isinstance(self._value, list) else []


class _FakeDb:
    def __init__(self, std="25.0", employees=None, holidays=None, payrolls=None, overrides=None):
        self.std = std
        self.employees = employees or [
            (1, "TZ-001", "Nguyễn Văn An", "ACTIVE"),
            (2, "TZ-DIR", "Trần Giám Đốc", "ACTIVE"),
        ]
        self.holidays = holidays or [(1, Decimal("1.00")), (2, Decimal("1.00"))]
        self.payrolls = payrolls or [
            (1, Decimal("22.00"), Decimal("1.00"), Decimal("1.00")),
            (2, Decimal("24.00"), Decimal("0.00"), Decimal("1.00")),
        ]
        self.overrides = overrides or []

    async def execute(self, statement, params=None):
        sql = str(statement)
        if "fn_payroll_standard_days" in sql:
            return _FakeResult(self.std)
        if "fn_employee_holiday_paid_days" in sql:
            return _FakeResult(self.holidays)
        if "FROM employees" in sql:
            return _FakeResult(self.employees)
        if "FROM public.payroll_import_overrides" in sql:
            return _FakeResult(self.overrides)
        if "FROM payrolls" in sql and "actual_working_days" in sql:
            return _FakeResult(self.payrolls)
        return _FakeResult([])


class PayrollExcelRoundTripTests(unittest.IsolatedAsyncioTestCase):
    async def test_export_untouched_roundtrip_is_all_unchanged_and_supports_tz_dir(self):
        export_rows = [
            {
                "employee_code": "TZ-001",
                "employee_name": "Nguyễn Văn An",
                "standard_working_days": 25.0,
                "actual_working_days": 22.0,
                "paid_leave_days": 1.0,
                "holiday_paid_days": 1.0,
                "extra_allowance_amount": 0,
                "commission_amount": 500000,
                "extra_commission_amount": 0,
                "system_bonus_amount": 1000000,
                "extra_bonus_amount": 0,
                "extra_penalty_amount": 0,
                "net_salary": 15000000,
                "import_note": "",
            },
            {
                "employee_code": "TZ-DIR",
                "employee_name": "Trần Giám Đốc",
                "standard_working_days": 25.0,
                "actual_working_days": 24.0,
                "paid_leave_days": 0.0,
                "holiday_paid_days": 1.0,
                "extra_allowance_amount": 0,
                "commission_amount": 0,
                "extra_commission_amount": 0,
                "system_bonus_amount": 0,
                "extra_bonus_amount": 0,
                "extra_penalty_amount": 0,
                "net_salary": 45000000,
                "import_note": "",
            },
        ]
        baseline = [
            ["TZ-001", 22.0, 1.0, 1.0, "false"],
            ["TZ-DIR", 24.0, 0.0, 1.0, "false"],
        ]
        content = _build_export_excel(export_rows, period="2026-11", stamp="none", baseline_rows=baseline)
        parsed = parse_import_workbook_detailed(content, "2026-11")

        self.assertEqual(parsed["source_type"], "PAYROLL_EXPORT")
        self.assertEqual(parsed["template_stamp"], "none")
        self.assertEqual(parsed["errors"], [])
        self.assertEqual([r["employee_code"] for r in parsed["rows"]], ["TZ-001", "TZ-DIR"])

        db = _FakeDb()
        res = await classify_import_rows(
            db, "2026-11", parsed["rows"], source_type=parsed["source_type"], baseline_map=parsed["baseline_map"]
        )
        self.assertEqual(res["invalid_records"], [])
        for act in res["actions"]:
            self.assertEqual(act["action"], "UNCHANGED")
            self.assertFalse(act["override_attendance"])

    async def test_edit_bonus_only_does_not_lock_attendance(self):
        export_rows = [
            {
                "employee_code": "TZ-001",
                "employee_name": "Nguyễn Văn An",
                "standard_working_days": 25.0,
                "actual_working_days": 22.0,
                "paid_leave_days": 1.0,
                "holiday_paid_days": 1.0,
                "extra_allowance_amount": 0,
                "commission_amount": 500000,
                "extra_commission_amount": 0,
                "system_bonus_amount": 1000000,
                "extra_bonus_amount": 500000,  # HR edited only extra bonus!
                "extra_penalty_amount": 0,
                "net_salary": 15000000,
                "import_note": "Thưởng dự án sớm",
            },
            {
                "employee_code": "TZ-DIR",
                "employee_name": "Trần Giám Đốc",
                "standard_working_days": 25.0,
                "actual_working_days": 24.0,
                "paid_leave_days": 0.0,
                "holiday_paid_days": 1.0,
                "extra_allowance_amount": 0,
                "commission_amount": 0,
                "extra_commission_amount": 0,
                "system_bonus_amount": 0,
                "extra_bonus_amount": 0,
                "extra_penalty_amount": 0,
                "net_salary": 45000000,
                "import_note": "",
            },
        ]
        baseline = [
            ["TZ-001", 22.0, 1.0, 1.0, "false"],
            ["TZ-DIR", 24.0, 0.0, 1.0, "false"],
        ]
        content = _build_export_excel(export_rows, period="2026-11", stamp="none", baseline_rows=baseline)
        parsed = parse_import_workbook_detailed(content, "2026-11")
        db = _FakeDb()
        res = await classify_import_rows(
            db, "2026-11", parsed["rows"], source_type=parsed["source_type"], baseline_map=parsed["baseline_map"]
        )
        by_code = {a["employee_code"]: a for a in res["actions"]}
        self.assertEqual(by_code["TZ-001"]["action"], "CREATE")
        self.assertFalse(by_code["TZ-001"]["override_attendance"])
        self.assertIsNone(by_code["TZ-001"]["actual_working_days"])
        self.assertIsNone(by_code["TZ-001"]["unpaid_leave_days"])
        self.assertEqual(by_code["TZ-001"]["extra_bonus"], 500000)
        self.assertEqual(by_code["TZ-001"]["note"], "Thưởng dự án sớm")
        self.assertEqual(by_code["TZ-DIR"]["action"], "UNCHANGED")

    async def test_edit_attendance_preserves_holiday_paid_days_in_unpaid_formula(self):
        # std=25, holiday=1, HR sets actual=20, paid=1 -> unpaid must be 25 - (20 + 1 + 1) = 3.0!
        export_rows = [
            {
                "employee_code": "TZ-001",
                "employee_name": "Nguyễn Văn An",
                "standard_working_days": 25.0,
                "actual_working_days": 20.0,
                "paid_leave_days": 1.0,
                "holiday_paid_days": 1.0,
                "extra_allowance_amount": 0,
                "commission_amount": 0,
                "extra_commission_amount": 0,
                "system_bonus_amount": 0,
                "extra_bonus_amount": 0,
                "extra_penalty_amount": 0,
                "net_salary": 15000000,
                "import_note": "",
            },
        ]
        baseline = [["TZ-001", 22.0, 1.0, 1.0, "false"]]
        content = _build_export_excel(export_rows, period="2026-11", stamp="none", baseline_rows=baseline)
        parsed = parse_import_workbook_detailed(content, "2026-11")
        db = _FakeDb()
        res = await classify_import_rows(
            db, "2026-11", parsed["rows"], source_type=parsed["source_type"], baseline_map=parsed["baseline_map"]
        )
        self.assertEqual(res["invalid_records"], [])
        act = res["actions"][0]
        self.assertEqual(act["action"], "CREATE")
        self.assertTrue(act["override_attendance"])
        self.assertEqual(act["actual_working_days"], 20.0)
        self.assertEqual(act["paid_leave_days"], 1.0)
        self.assertEqual(act["holiday_paid_days"], 1.0)
        self.assertEqual(act["unpaid_leave_days"], 3.0)
        # Check invariant: actual + paid + holiday + unpaid == std
        self.assertEqual(
            act["actual_working_days"] + act["paid_leave_days"] + act["holiday_paid_days"] + act["unpaid_leave_days"],
            25.0,
        )

    async def test_legacy_export_without_meta_parses_with_warning(self):
        export_rows = [
            {
                "employee_code": "TZ-001",
                "employee_name": "Nguyễn Văn An",
                "standard_working_days": 25.0,
                "actual_working_days": 22.0,
                "paid_leave_days": 1.0,
                "holiday_paid_days": 1.0,
                "extra_allowance_amount": 0,
                "commission_amount": 0,
                "extra_commission_amount": 0,
                "system_bonus_amount": 0,
                "extra_bonus_amount": 250000,
                "extra_penalty_amount": 0,
                "net_salary": 15000000,
                "import_note": "",
            },
        ]
        content = _build_export_excel(export_rows, period="2026-11", include_meta=False)
        parsed = parse_import_workbook_detailed(content, "2026-11")
        self.assertEqual(parsed["source_type"], "PAYROLL_EXPORT_LEGACY")
        self.assertIsNone(parsed["template_stamp"])
        self.assertTrue(any(w["type"] == "NO_STAMP_VERIFICATION" for w in parsed["warnings"]))

    async def test_styled_template_matches_export_design_and_locks_readonly_cols(self):
        columns = [
            {"key": "employee_code", "title": "Mã nhân viên (*)", "width": 14, "align": "center"},
            {"key": "actual_working_days", "title": "Công thực tế", "width": 14, "format": "number"},
            {"key": "paid_leave_days", "title": "Phép có lương", "width": 14, "format": "number"},
            {"key": "extra_commission", "title": "Hoa hồng ngoài POS", "width": 18, "format": "currency"},
            {"key": "extra_bonus", "title": "Thưởng bổ sung", "width": 16, "format": "currency"},
            {"key": "extra_allowance", "title": "Phụ cấp đặc thù", "width": 16, "format": "currency"},
            {"key": "extra_penalty", "title": "Khấu trừ vi phạm / bồi hoàn", "width": 22, "format": "currency"},
            {"key": "note", "title": "Ghi chú", "width": 28},
        ]
        editable = [
            "actual_working_days", "paid_leave_days", "extra_commission",
            "extra_bonus", "extra_allowance", "extra_penalty", "note",
        ]
        stream = create_styled_excel(
            title="MẪU NHẬP CÔNG & KHOẢN BỔ SUNG BẢNG LƯƠNG - KỲ 2026-11",
            subtitle="Test template",
            columns=columns,
            data=[{
                "employee_code": "TZ-001", "actual_working_days": None, "paid_leave_days": None,
                "extra_commission": None, "extra_bonus": None, "extra_allowance": None,
                "extra_penalty": None, "note": None,
            }],
            sheet_name="Mau_Nhap_2026-11",
            editable_keys=editable,
            protect_readonly=True,
            meta_kv={"schema_version": "2", "source_type": "IMPORT_TEMPLATE", "salary_period": "2026-11", "template_stamp": "none"},
        )
        wb = openpyxl.load_workbook(io.BytesIO(stream.getvalue()))
        ws = wb["Mau_Nhap_2026-11"]
        self.assertTrue(ws.protection.sheet)
        self.assertEqual(ws.freeze_panes, "C6")
        self.assertEqual(ws.cell(5, 1).fill.start_color.rgb, "FFE2E8F0")
        self.assertEqual(ws.cell(5, 2).fill.start_color.rgb, "FFDBEAFE")
        self.assertTrue(ws.cell(6, 1).protection.locked)
        self.assertFalse(ws.cell(6, 2).protection.locked)
        self.assertIsNone(ws.cell(6, 2).value)
        wb.close()

        parsed = parse_import_workbook_detailed(stream.getvalue(), "2026-11")
        self.assertEqual(parsed["source_type"], "IMPORT_TEMPLATE")
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(len(parsed["rows"]), 1)
        self.assertIsNone(parsed["rows"][0]["actual_working_days"])


if __name__ == "__main__":
    unittest.main()
