# ==============================================================================
# Tác giả / Phụ trách: Võ Hoàng Bảo
# Trang Frontend: "Quản lý bảng lương" (PayrollPage.tsx),
#   "Thu nhập & hợp đồng của tôi" / "Lương & Hợp đồng" (MyPayslipPage.tsx),
#   "Quy Chế Tính Lương & Tham Số Doanh Nghiệp" (PayrollRegulationDialog.tsx),
#   "Nhập bảng lương từ Excel" (PayrollImportDialog.tsx),
#   "Điều chỉnh lương" (PayrollAdjustmentDialog.tsx),
#   "Mở lại kỳ lương?" (PayrollReopenDialog.tsx),
#   "Hoàn tác duyệt phiếu?" (PayrollUnconfirmDialog.tsx),
#   "Quản lý dự án" / "Dự án của tôi" (ProjectsPage.tsx),
#   "Doanh số & Hoa hồng" (SalesCommissionPage.tsx),
#   "Giờ OT thực tế & được duyệt" (PayrollOvertimePanel.tsx)
#   & Mobile (mobile/src/app/(staff)/payroll.tsx)
# Tra cứu nhanh: Nhấn Ctrl+F gõ đúng tiêu đề / nút / modal trên giao diện Frontend
#   (VD: "Tính lương nháp", "Chưa thể duyệt lương", "Duyệt", "Chi trả",
#    "Mở lại kỳ lương?", "Hoàn tác duyệt phiếu?", "Điều chỉnh lương",
#    "Nhập bảng lương từ Excel", "Khôi phục gốc", "In Phiếu Lương (PDF)",
#    "Bảng lương năm", "Quy Chế Tính Lương & Tham Số Doanh Nghiệp",
#    "Chỉnh Sửa Dự Án", "Tạo Dự Án Mới", "Thêm Nhân Sự Vào Dự Án",
#    "Cấu Hình Định Mức Phụ Cấp Vai Trò", "Doanh số & Hoa hồng", ...)
#   để nhảy thẳng tới hàm & câu truy vấn.
# ==============================================================================
import io
import csv
import calendar
import json
import math
import re
from datetime import date, datetime, timedelta
from typing import Optional, List, Annotated, Tuple, Dict, Any
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, Body, status
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side, Protection

from app.core.payroll_import import (
    ImportFileError, MAX_FILE_BYTES, MAX_ROWS, FIRST_DATA_ROW, EXPECTED_HEADERS,
    TEMPLATE_HEADERS_V2, EMPLOYEE_CODE_PATTERN, META_SHEET_NAME,
    sanitize_file_name, parse_import_workbook, parse_import_workbook_detailed,
    classify_import_rows, get_approved_ot_hours,
)

from app.core.database import get_db
from app.core.config import settings
from app.core.ot_registration_policy import (
    LEGACY_OT_LOCK_MESSAGE, legacy_decision_locked, period_overlaps_policy,
)
from app.api.deps import get_current_user, require_roles, client_ip_var
from app.core.vietnamese_number import currency_to_vietnamese_words
from app.core.company import get_company_profile
from app.core.excel_exporter import create_styled_excel
from app.core.leave_days import count_leave_days
from app.core.attendance_calendar import monthly_attendance_review_counts
import logging
from app.schemas.schemas import (
    PayrollOut, PayrollDetailOut, CalculatePayrollRequest,
    SalesRecordCreate, SalesRecordOut, SalesRecordUpdate,
    CommissionOut, PayrollStatusUpdate, BatchPayrollStatusRequest,
    ProjectCreate, ProjectUpdate, ProjectMemberCreate, ProjectMemberUpdate,
    ProjectOut, ProjectMemberOut, PayrollPeriodReopenRequest,
    ProjectRoleOut, ProjectRoleCreate,
    ProjectRoleAllowanceCreate, ProjectRoleAllowanceOut,
    PayrollPolicySettingOut, PayrollPolicySettingUpdate,
    PayrollPeriodBonusCreate, PayrollPeriodBonusUpdate, PayrollPeriodBonusOut,
    PublicHolidayCreate, PublicHolidayUpdate, PublicHolidayOut,
    PayrollPeriodOverrideCreate, PayrollPeriodWorkingDaysOut,
    PositionAllowanceOut, PositionAllowanceUpdate
)

logger = logging.getLogger("techzone_hrm.payrolls")
router = APIRouter()

# [Võ Hoàng Bảo | Helper] Khóa advisory transaction theo kỳ lương chống race condition khi "Tính lương nháp" / "Nhập bảng lương từ Excel"
# Tham số trả về: None.
async def lock_payroll_period(db, period):
    # Serialize calculation and approval, including periods with no rows yet.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"payroll:{period}"})


# [Võ Hoàng Bảo | Helper] Đọc mã nguồn SQL của Stored Procedure sp_generate_monthly_payroll từ pg_proc để kiểm tra phiên bản
# Tham số trả về: str (nội dung Stored Procedure viết thường đã chuẩn hóa khoảng trắng).
async def _payroll_procedure_code(db) -> str:
    body = (await db.execute(text("""SELECT pg_get_functiondef(p.oid) FROM pg_proc p
        WHERE p.proname='sp_generate_monthly_payroll' AND p.prokind='p' AND p.pronargs=3
          AND pg_function_is_visible(p.oid) LIMIT 1"""))).scalar_one_or_none() or ""
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    body = re.sub(r"--[^\n]*", "", body)
    return re.sub(r"\s+", " ", body.lower())


# [Võ Hoàng Bảo | Helper] Kiểm tra sp_generate_monthly_payroll đã áp dụng quy tắc chỉ tính giờ OT đã được HR duyệt
# Tham số trả về: None (ném HTTPException 409 nếu procedure chưa cập nhật).
async def ensure_payroll_ot_procedure_is_approval_gated(db):
    """Fail closed before payroll writes if the installed procedure pays raw attendance OT."""
    code = await _payroll_procedure_code(db)
    if ("attendance_overtime_approvals" not in code
            or not re.search(r"\bdecision\s*=\s*'approved'", code)
            or "overtime_requests" in code):
        raise HTTPException(
            status_code=409,
            detail=(
                "Chưa thể tính kỳ lương: cấu hình Payroll chưa xác nhận chỉ tính giờ OT đã được HR duyệt. "
                "Hãy cài procedure Payroll đã rà soát và xác nhận quy chế OT trước khi mở tính kỳ mới. "
                "Không có dữ liệu lương nào được thay đổi."
            ),
        )


# [Võ Hoàng Bảo | Helper] Kiểm tra sp_generate_monthly_payroll đã hỗ trợ đọc bảng payroll_import_overrides
# Tham số trả về: None (ném HTTPException 409 nếu CSDL chưa chạy migration import).
async def ensure_payroll_procedure_supports_import(db):
    if "payroll_import_overrides" not in await _payroll_procedure_code(db):
        raise HTTPException(409, "Chưa thể Import: CSDL chưa chạy migration 20261103_payroll_excel_import.sql.")


# [Võ Hoàng Bảo | Helper] Chặn sửa hoặc tính lại nếu kỳ lương đã có phiếu CONFIRMED hoặc PAID
# Tham số trả về: None (ném HTTPException 409 nếu kỳ lương đã duyệt/chi trả).
async def ensure_period_not_finalized(db, period: str):
    finalized = (await db.execute(text("SELECT 1 FROM payrolls WHERE salary_period=:period AND payment_status IN ('CONFIRMED','PAID') LIMIT 1"), {"period": period})).first()
    if finalized:
        raise HTTPException(409, "Kỳ lương đã duyệt/chi trả. Không được tính lại; cần quy trình điều chỉnh có phê duyệt riêng.")


# [Võ Hoàng Bảo | Helper] Trích xuất cặp (user_id, employee_id) của người thực hiện thao tác trên bảng lương
# Tham số trả về: Tuple[int, int] — (user_id, employee_id).
def payroll_actor(current_user: dict) -> Tuple[int, int]:
    return current_user["user_id"], current_user.get("employee_id") or 2

# [Võ Hoàng Bảo | Helper] Gắn cờ NEEDS_RECALCULATION cho phiếu DRAFT trong kỳ khi thay đổi quy chế, ngày lễ hoặc công chuẩn
# Tham số trả về: None.
async def mark_draft_payrolls_need_recalc(db: AsyncSession, period: str) -> None:
    await db.execute(text("""
        UPDATE payrolls
        SET payment_status = 'NEEDS_RECALCULATION', updated_at = clock_timestamp()
        WHERE salary_period = :period AND payment_status = 'DRAFT'
    """), {"period": period})


# [Võ Hoàng Bảo | Helper] Tự động tính lại total_days của đơn nghỉ phép giao với ngày Lễ mới thêm/sửa trong "Lịch Lễ, Tết & Công chuẩn"
# Tham số trả về: Tuple[int, Optional[str]] — (số đơn nghỉ đã điều chỉnh, chuỗi cảnh báo nếu có chấm công ngày lễ hoặc None).
async def reconcile_leaves_for_added_holiday(
    db: AsyncSession,
    h_date: date,
    h_name: str,
    actor_user_id: int,
) -> Tuple[int, Optional[str]]:
    """Hướng A: Khi thêm/đổi ngày Lễ (kể cả ngày đã qua trong kỳ chưa chốt),
    tự động tính lại total_days của đơn nghỉ trùng (trừ THAI_SAN) để hoàn lại số dư phép năm,
    xóa dòng attendances nghỉ phép không có check-in, và cảnh báo nếu đã có chấm công thực tế."""
    overlap_rows = (await db.execute(text("""
        SELECT lr.request_id, lr.employee_id, lr.start_date, lr.end_date, lr.total_days,
               lr.status, lt.type_code
        FROM leave_requests lr
        JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        WHERE lr.status IN ('PENDING', 'STORE_APPROVED', 'HR_APPROVED')
          AND lt.type_code <> 'THAI_SAN'
          AND lr.start_date <= :hdate
          AND lr.end_date >= :hdate
        FOR UPDATE OF lr
    """), {"hdate": h_date})).mappings().all()

    adjusted_count = 0
    for lr in overlap_rows:
        rid = lr["request_id"]
        old_days = float(lr["total_days"] or 0)
        new_days = float(await count_leave_days(db, lr["start_date"], lr["end_date"], lr["type_code"]))
        if new_days <= 0:
            await db.execute(text("""
                UPDATE leave_requests
                SET total_days = 0, status = 'CANCELLED', updated_at = CURRENT_TIMESTAMP
                WHERE request_id = :rid
            """), {"rid": rid})
            await db.execute(text("""
                INSERT INTO audit_logs (user_id, action, entity_name, entity_id, old_values, new_values, ip_address)
                VALUES (:uid, 'AUTO_CANCEL_LEAVE_HOLIDAY_OVERLAP', 'leave_requests', :eid,
                        CAST(:old AS jsonb), CAST(:new AS jsonb), :client_ip)
            """).bindparams(client_ip=client_ip_var.get()), {
                "uid": actor_user_id,
                "eid": str(rid),
                "old": json.dumps({"status": lr["status"], "total_days": old_days}),
                "new": json.dumps({
                    "status": "CANCELLED",
                    "total_days": 0,
                    "reason": f"Trùng ngày nghỉ Lễ '{h_name}' ({h_date.strftime('%d/%m/%Y')}) mới khai báo",
                }),
            })
            adjusted_count += 1
        elif abs(old_days - new_days) > 1e-6:
            await db.execute(text("""
                UPDATE leave_requests
                SET total_days = :new_days, updated_at = CURRENT_TIMESTAMP
                WHERE request_id = :rid
            """), {"rid": rid, "new_days": new_days})
            await db.execute(text("""
                INSERT INTO audit_logs (user_id, action, entity_name, entity_id, old_values, new_values, ip_address)
                VALUES (:uid, 'AUTO_RECALC_LEAVE_HOLIDAY_OVERLAP', 'leave_requests', :eid,
                        CAST(:old AS jsonb), CAST(:new AS jsonb), :client_ip)
            """).bindparams(client_ip=client_ip_var.get()), {
                "uid": actor_user_id,
                "eid": str(rid),
                "old": json.dumps({"total_days": old_days}),
                "new": json.dumps({
                    "total_days": new_days,
                    "reason": f"Hoàn ngày nghỉ trùng ngày Lễ '{h_name}' ({h_date.strftime('%d/%m/%Y')})",
                }),
            })
            adjusted_count += 1

        # Dọn dòng attendances do đơn nghỉ sinh ra trên đúng ngày Lễ (không đụng phiên check-in thật)
        await db.execute(text("""
            DELETE FROM attendances
            WHERE employee_id = :eid
              AND work_date = :hdate
              AND check_in_time IS NULL
              AND notes LIKE :note_pat
        """), {"eid": lr["employee_id"], "hdate": h_date, "note_pat": f"Đơn nghỉ phép #{rid} (%"})

    checked_in_count = (await db.execute(text("""
        SELECT COUNT(DISTINCT employee_id)
        FROM attendances
        WHERE work_date = :hdate AND check_in_time IS NOT NULL
    """), {"hdate": h_date})).scalar() or 0

    warnings: List[str] = []
    if adjusted_count > 0:
        warnings.append(
            f"Đã tự động tính lại số ngày nghỉ cho {adjusted_count} đơn trùng ngày {h_date.strftime('%d/%m/%Y')} để hoàn lại số dư phép năm."
        )
    if checked_in_count > 0:
        warnings.append(
            f"Cảnh báo: Đã có {checked_in_count} nhân sự chấm công thực tế vào ngày {h_date.strftime('%d/%m/%Y')}. "
            "Giờ làm ngày Lễ không tính vào công thường; vui lòng rà soát nếu cần."
        )
    return adjusted_count, (" ".join(warnings) if warnings else None)


# [Võ Hoàng Bảo | Helper] Kiểm tra kỳ lương nháp đã tính mới nhất (không còn NEEDS_RECALCULATION, khớp ngày công chuẩn, khớp OT) trước khi bấm "Duyệt"
# Tham số trả về: None (ném HTTPException 409 nếu bảng lương cần tính lại).
async def ensure_fresh_payroll(db, period):
    await ensure_ot_period_policy(db, period)
    run = (await db.execute(text('SELECT calculated_at FROM payroll_calculation_runs WHERE salary_period=:period'), {'period': period})).scalar_one_or_none()
    if not run:
        raise HTTPException(409, 'Kỳ lương nháp cần được tính lại theo giờ OT đã duyệt trước khi chốt')
    changed = (await db.execute(text('''SELECT 1 FROM attendance_overtime_approvals ota
        JOIN attendances a USING(attendance_id) WHERE to_char(a.work_date,'YYYY-MM')=:period
        AND ota.updated_at>:calculated LIMIT 1'''), {'period': period, 'calculated': run})).first()
    if changed:
        raise HTTPException(409, 'Quyết định OT thay đổi sau lần tính lương; vui lòng tính lại trước khi duyệt')
    needs_recalc = (await db.execute(text(
        "SELECT 1 FROM payrolls WHERE salary_period=:period AND payment_status='NEEDS_RECALCULATION' LIMIT 1"
    ), {'period': period})).first()
    if needs_recalc:
        raise HTTPException(409, "Còn phiếu lương 'Cần tính lại' trong kỳ. Vui lòng tính lại toàn kỳ trước khi duyệt.")
    std_mismatch = (await db.execute(text('''
        SELECT 1
        FROM public.payrolls p
        JOIN public.v_payroll_period_working_days v ON v.salary_period = p.salary_period
        WHERE p.salary_period = :period
          AND p.payment_status = 'DRAFT'
          AND p.standard_working_days <> v.applied_standard_days
        LIMIT 1
    '''), {'period': period})).first()
    if std_mismatch:
        raise HTTPException(409, 'Ngày công chuẩn của phiếu lương nháp không khớp quy chế hiện hành; vui lòng tính lại toàn kỳ trước khi duyệt.')


# [Võ Hoàng Bảo | Helper] Kiểm tra kỳ lương có vướng chính sách OT mới cần đối soát trước khi "Tính lương nháp" hoặc "Duyệt"
# Tham số trả về: None (ném HTTPException 409 nếu kỳ bị giữ hoặc còn OT chưa đối soát).
async def ensure_ot_period_policy(db, period):
    """Hold unsafe new-period payroll before any calculation or DRAFT confirmation."""
    if not period_overlaps_policy(period):
        return
    if settings.OT_REGISTRATION_POLICY_MODE == "NEW_PERIOD_HOLD":
        raise HTTPException(409, {"code": "OT_PAYROLL_PERIOD_ON_HOLD",
            "message": "Kỳ lương chồng ngày áp dụng quy chế OT mới đang được giữ để đối chiếu. Không tính lại hoặc chốt kỳ này cho đến khi quy trình OT mới được phê duyệt."})
    unresolved = (await db.execute(text("""SELECT 1 FROM attendances a
        LEFT JOIN attendance_overtime_approvals ota USING(attendance_id)
        WHERE to_char(a.work_date,'YYYY-MM')=:period AND a.work_date>=:cutoff
          AND ((a.check_out_time IS NOT NULL AND a.overtime_hours>0)
               OR (ota.decision='APPROVED' AND ota.approved_hours>0)) LIMIT 1"""),
        {"period": period, "cutoff": settings.OT_REGISTRATION_POLICY_EFFECTIVE_FROM})).first()
    if unresolved:
        raise HTTPException(409, {"code": "OT_PAYROLL_REVIEW_REQUIRED",
            "message": "Kỳ lương có giờ ngoài ca từ ngày áp dụng quy chế OT mới. Chưa có đường đối chiếu OT được phép với giờ thực tế; vui lòng rà soát trước khi tính lại hoặc chốt lương."})

# [Võ Hoàng Bảo | Helper] Dựng chuỗi giải trình công thức "Lương cơ bản thực nhận" cho tooltip (PayslipHoverItem.tsx) & Phiếu lương A4
# Tham số trả về: str (chuỗi công thức giải trình chi tiết).
def _build_actual_base_salary_formula(
    contract_sal: float,
    std_days: float,
    act_days: float,
    paid_days: float,
    hol_days: float,
    time_ded: float,
    ded_form: Optional[str] = None,
) -> str:
    daily_price = round(contract_sal / std_days, 0) if std_days > 0 else 0
    parts = [f"{act_days:g} ngày làm"]
    if paid_days > 0:
        parts.append(f"{paid_days:g} phép")
    if hol_days > 0:
        parts.append(f"{hol_days:g} lễ")
    work_summary = " + ".join(parts)
    if time_ded > 0:
        ded_str = ded_form or f"-{time_ded:,.0f} đ"
        return f"Lương HĐ: {contract_sal:,.0f} đ (Đơn giá {daily_price:,.0f} đ/ngày) | Hưởng lương: {work_summary} / {std_days:g} ngày | {ded_str}"
    return f"Lương HĐ: {contract_sal:,.0f} đ ÷ {std_days:g} ngày chuẩn × ({work_summary})"


# [Võ Hoàng Bảo | Helper] Bóc tách các dòng payroll_details thành từng trường cấu phần phẳng trên Subform "Quản lý bảng lương" & "Thu nhập & hợp đồng của tôi"
# Tham số trả về: dict (pr_dict đã điền đầy đủ actual_base_salary, overtime_salary, các phụ cấp/thưởng/hoa hồng, bảo hiểm & details).
def populate_payroll_breakdown_from_details(pr_dict: dict, details_list: list):
    """Bottom-Up architecture helper: derives granular breakdown fields from payroll_details."""
    det_map = {d["item_code"]: float(d["amount"] or 0) for d in details_list}
    time_ded = det_map.get("BASE_SALARY_DEDUCTION", 0.0)
    contract_sal = float(pr_dict.get("contract_salary") or 0.0)
    pr_dict["time_deduction_amount"] = time_ded
    pr_dict["actual_base_salary"] = max(0.0, contract_sal - time_ded)
    std_days = float(pr_dict.get("standard_working_days") or 26.0)
    act_days = float(pr_dict.get("actual_working_days") or 0.0)
    paid_days = float(pr_dict.get("paid_leave_days") or 0.0)
    hol_days = float(pr_dict.get("holiday_paid_days") or 0.0)
    pr_dict["holiday_paid_days"] = hol_days
    base_deduct_obj = next((d for d in details_list if d.get("item_code") == "BASE_SALARY_DEDUCTION"), None)
    ded_form = base_deduct_obj.get("calculation_formula") if base_deduct_obj else None
    pr_dict["actual_base_salary_formula"] = _build_actual_base_salary_formula(
        contract_sal, std_days, act_days, paid_days, hol_days, time_ded, ded_form
    )
    pr_dict["overtime_salary"] = det_map.get("OVERTIME", 0.0)
    pr_dict["position_allowance"] = det_map.get("POSITION_ALLOWANCE", 0.0)
    pr_dict["seniority_allowance"] = det_map.get("SENIORITY_ALLOWANCE", 0.0)
    pr_dict["project_allowance"] = det_map.get("PROJECT_ALLOWANCE", 0.0)
    pr_dict["meal_transport_allowance"] = det_map.get("MEAL_ALLOWANCE", 0.0)
    pr_dict["commission_amount"] = det_map.get("COMMISSION", 0.0)
    pr_dict["extra_commission_amount"] = det_map.get("EXTRA_COMMISSION", 0.0)
    pr_dict["extra_bonus_amount"] = det_map.get("EXTRA_BONUS", 0.0)
    non_holiday_bonus_codes = {"PRODUCTIVITY_BONUS", "COMMISSION", "EXTRA_COMMISSION", "EXTRA_BONUS"}
    holiday_bonus_items = [
        d for d in details_list
        if d.get("item_type") == "BONUS" and d.get("item_code") not in non_holiday_bonus_codes
    ]
    pr_dict["holiday_bonus"] = (
        sum(float(d.get("amount") or 0) for d in holiday_bonus_items)
        if holiday_bonus_items
        else det_map.get("HOLIDAY_BONUS", det_map.get("TET_BONUS", 0.0))
    )
    pr_dict["productivity_bonus"] = det_map.get("PRODUCTIVITY_BONUS", 0.0)
    # Tổng hợp toàn bộ các khoản bonus (kể cả TET_BONUS, HOLIDAY_BONUS, KPI, EXTRA_BONUS, COMMISSION...)
    total_bonus_val = sum(float(d.get("amount") or 0) for d in details_list if d.get("item_type") == "BONUS")
    pr_dict["bonus_amount"] = total_bonus_val
    # Tách riêng Thưởng hệ thống (KPI / Lễ Tết / Sự kiện) không gồm Hoa hồng POS, Hoa hồng ngoài POS, Thưởng bổ sung
    pr_dict["system_bonus_amount"] = max(
        0.0,
        total_bonus_val
        - pr_dict["commission_amount"]
        - pr_dict["extra_commission_amount"]
        - pr_dict["extra_bonus_amount"],
    )
    pr_dict["penalty_deduction"] = det_map.get("PENALTY", 0.0)
    pr_dict["absent_penalty_deduction"] = det_map.get("ABSENT_PENALTY", 0.0)
    pr_dict["extra_allowance_amount"] = det_map.get("EXTRA_ALLOWANCE", 0.0)
    pr_dict["extra_penalty_amount"] = det_map.get("EXTRA_PENALTY", 0.0)
    pr_dict["personal_income_tax"] = det_map.get("PIT", 0.0)
    pr_dict["maternity_bhxh_monthly"] = det_map.get("MATERNITY_BHXH_MONTHLY", 0.0)
    pr_dict["maternity_bhxh_lump_sum"] = det_map.get("MATERNITY_BHXH_LUMP_SUM", 0.0)
    pr_dict["maternity_bhxh_recovery"] = det_map.get("MATERNITY_BHXH_RECOVERY", 0.0)
    pr_dict["maternity_company_support"] = det_map.get("MATERNITY_COMPANY_SUPPORT", 0.0)
    pr_dict["maternity_bhxh_benefit"] = float(
        pr_dict.get("maternity_bhxh_benefit")
        if pr_dict.get("maternity_bhxh_benefit") is not None
        else sum(float(d.get("amount") or 0) for d in details_list if d.get("item_type") == "BHXH_BENEFIT")
    )
    pr_dict["maternity_leave_days"] = float(pr_dict.get("maternity_leave_days") or 0.0)
    pr_dict["maternity_calendar_days"] = float(pr_dict.get("maternity_calendar_days") or 0.0)
    pr_dict["bhxh_payout_mode"] = pr_dict.get("bhxh_payout_mode") or "COMPANY_ADVANCE"
    pr_dict["is_insurance_exempt"] = bool(pr_dict.get("is_insurance_exempt"))
    
    # Bóc tách chính xác các khoản bảo hiểm
    tot_ins = float(pr_dict.get("total_insurance") or 0.0)
    bhxh_val = det_map.get("BHXH")
    bhyt_val = det_map.get("BHYT")
    bhtn_val = det_map.get("BHTN")
    
    if bhxh_val is not None or bhyt_val is not None or bhtn_val is not None:
        pr_dict["bhxh_amount"] = bhxh_val if bhxh_val is not None else 0.0
        pr_dict["bhyt_amount"] = bhyt_val if bhyt_val is not None else 0.0
        pr_dict["bhtn_amount"] = bhtn_val if bhtn_val is not None else 0.0
    else:
        # Fallback tỷ lệ chuẩn
        pr_dict["bhxh_amount"] = round(tot_ins * 8.0 / 10.5, 2) if tot_ins > 0 else 0.0
        pr_dict["bhyt_amount"] = round(tot_ins * 1.5 / 10.5, 2) if tot_ins > 0 else 0.0
        pr_dict["bhtn_amount"] = round(tot_ins * 1.0 / 10.5, 2) if tot_ins > 0 else 0.0

    pr_dict["total_deductions"] = float(pr_dict.get("total_deductions") or 0.0)
    pr_dict["total_deduction"] = pr_dict["total_deductions"]
    return pr_dict


# [Võ Hoàng Bảo | Helper] Nạp hàng loạt payroll_details và project_allowance_items cho danh sách phiếu lương (tránh N+1 query)
# Tham số trả về: list[dict] (danh sách phiếu lương đã gắn đầy đủ cấu phần chi tiết).
async def attach_payroll_details_batch(db: AsyncSession, payroll_rows: list) -> list[dict]:
    """Fetch all payroll_details for a list of payrolls in a single query (eliminates N+1 round-trips)."""
    if not payroll_rows:
        return []
    result = [dict(pr) for pr in payroll_rows]
    pids = [pr["payroll_id"] for pr in result]
    det_res = await db.execute(
        text("""
            SELECT payroll_id, detail_id, item_code, item_name, item_type, calculation_formula, amount, notes
            FROM payroll_details
            WHERE payroll_id = ANY(:pids)
            ORDER BY payroll_id ASC, detail_id ASC
        """),
        {"pids": pids},
    )
    details_by_pid: Dict[int, list] = {}
    for d in det_res.mappings().all():
        d_dict = dict(d)
        pid = d_dict.pop("payroll_id")
        details_by_pid.setdefault(pid, []).append(d_dict)

    for pr_dict in result:
        details_list = details_by_pid.get(pr_dict["payroll_id"], [])
        pr_dict["details"] = details_list
        populate_payroll_breakdown_from_details(pr_dict, details_list)

    await attach_project_allowance_items_batch(db, result)
    await attach_absent_breakdown_batch(db, result)

    return result


# [Võ Hoàng Bảo | Helper] Phân rã ngày vắng không phép thực tế (ABSENT) so với ngày chưa vào làm / sau nghỉ việc
# Tham số trả về: None (cập nhật trực tiếp resignation_date, confirmed_absent_days, confirmed_absent_dates, pre_join_days, post_resign_days).
async def attach_absent_breakdown_batch(db: AsyncSession, payroll_dicts: list[dict]) -> None:
    if not payroll_dicts:
        return
    emp_ids = sorted({int(pr["employee_id"]) for pr in payroll_dicts if pr.get("employee_id") is not None})
    periods = sorted({str(pr["salary_period"]).strip() for pr in payroll_dicts if pr.get("salary_period")})
    if not emp_ids or not periods:
        for pr_dict in payroll_dicts:
            pr_dict.setdefault("resignation_date", None)
            pr_dict["confirmed_absent_days"] = 0
            pr_dict["confirmed_absent_dates"] = []
            pr_dict["pre_join_days"] = 0
            pr_dict["post_resign_days"] = 0
        return

    emp_rows = (await db.execute(
        text("SELECT employee_id, join_date, resignation_date FROM employees WHERE employee_id = ANY(:eids)"),
        {"eids": emp_ids},
    )).mappings().all()
    emp_map = {int(r["employee_id"]): r for r in emp_rows}

    abs_rows = (await db.execute(
        text("""
            SELECT DISTINCT a.employee_id, TO_CHAR(a.work_date, 'YYYY-MM') AS period, a.work_date
            FROM attendances a
            JOIN employees e ON e.employee_id = a.employee_id
            WHERE a.employee_id = ANY(:eids)
              AND TO_CHAR(a.work_date, 'YYYY-MM') = ANY(:periods)
              AND a.status = 'ABSENT'
              AND a.work_date >= e.join_date
              AND (e.resignation_date IS NULL OR a.work_date <= e.resignation_date)
            ORDER BY a.work_date ASC
        """),
        {"eids": emp_ids, "periods": periods},
    )).mappings().all()
    abs_map: Dict[Tuple[int, str], list[str]] = {}
    for r in abs_rows:
        key = (int(r["employee_id"]), str(r["period"]))
        abs_map.setdefault(key, []).append(r["work_date"].isoformat())

    hol_rows = (await db.execute(
        text("SELECT holiday_date FROM public_holidays WHERE TO_CHAR(holiday_date, 'YYYY-MM') = ANY(:periods)"),
        {"periods": periods},
    )).all()
    holiday_set = {r[0] for r in hol_rows if r[0] is not None}

    for pr_dict in payroll_dicts:
        eid = pr_dict.get("employee_id")
        period = str(pr_dict.get("salary_period") or "").strip()
        emp_info = emp_map.get(int(eid)) if eid is not None else None
        join_dt: Optional[date] = emp_info["join_date"] if emp_info else pr_dict.get("join_date")
        resign_dt: Optional[date] = emp_info["resignation_date"] if emp_info else pr_dict.get("resignation_date")
        if pr_dict.get("join_date") is None and join_dt is not None:
            pr_dict["join_date"] = join_dt
        pr_dict["resignation_date"] = resign_dt

        dates_list = abs_map.get((int(eid), period), []) if eid is not None else []
        pr_dict["confirmed_absent_dates"] = dates_list
        pr_dict["confirmed_absent_days"] = len(dates_list)

        pre_join_days = 0
        post_resign_days = 0
        m_iso = re.match(r"^(\d{4})-(\d{1,2})$", period)
        if m_iso:
            yr, mo = int(m_iso.group(1)), int(m_iso.group(2))
            if 1 <= mo <= 12:
                last_day = calendar.monthrange(yr, mo)[1]
                p_start = date(yr, mo, 1)
                p_end = date(yr, mo, last_day)
                if join_dt is not None and p_start < join_dt <= p_end:
                    cur = p_start
                    while cur < join_dt:
                        if cur.weekday() != 6 and cur not in holiday_set:
                            pre_join_days += 1
                        cur += timedelta(days=1)
                if resign_dt is not None and p_start <= resign_dt < p_end:
                    cur = resign_dt + timedelta(days=1)
                    while cur <= p_end:
                        if cur.weekday() != 6 and cur not in holiday_set:
                            post_resign_days += 1
                        cur += timedelta(days=1)
        pr_dict["pre_join_days"] = pre_join_days
        pr_dict["post_resign_days"] = post_resign_days


# [Võ Hoàng Bảo | Helper] Gắn chi tiết phụ cấp từng dự án (project_allowance_items) phục vụ tooltip "Phụ cấp dự án" & deep-link sang "Quản lý dự án" (PayslipHoverItem.tsx)
# Tham số trả về: None (cập nhật trực tiếp key project_allowance_items trong từng dict của payroll_dicts).
async def attach_project_allowance_items_batch(db: AsyncSession, payroll_dicts: list[dict]) -> None:
    """Attach per-project allowance breakdown matching sp_generate_monthly_payroll tier rules."""
    if not payroll_dicts:
        return
    for pr_dict in payroll_dicts:
        pr_dict["project_allowance_items"] = []

    pids: list[int] = []
    eids: list[int] = []
    pstarts: list[date] = []
    for pr_dict in payroll_dicts:
        pid = pr_dict.get("payroll_id")
        eid = pr_dict.get("employee_id")
        period = str(pr_dict.get("salary_period") or "").strip()
        if not pid or not eid or float(pr_dict.get("project_allowance") or 0) <= 0:
            continue
        pstart: Optional[date] = None
        m_iso = re.match(r"^(\d{4})-(\d{1,2})$", period)
        if m_iso:
            yr, mo = int(m_iso.group(1)), int(m_iso.group(2))
            if 1 <= mo <= 12:
                pstart = date(yr, mo, 1)
        else:
            m_vn = re.match(r"^(\d{1,2})-(\d{4})$", period)
            if m_vn:
                mo, yr = int(m_vn.group(1)), int(m_vn.group(2))
                if 1 <= mo <= 12:
                    pstart = date(yr, mo, 1)
        if pstart is None:
            continue
        pids.append(int(pid))
        eids.append(int(eid))
        pstarts.append(pstart)

    if not pids:
        return

    res = await db.execute(
        text("""
            SELECT
                t.payroll_id,
                prj.project_id,
                prj.project_code,
                prj.project_name,
                pm.project_role,
                COALESCE(pr_role.role_name, pm.project_role) AS project_role_name,
                prj.status AS project_status,
                calc.eff_start,
                calc.eff_end,
                calc.active_days,
                calc.month_days,
                CASE
                    WHEN calc.active_days = calc.month_days THEN 100
                    WHEN calc.active_days * 2 >= calc.month_days THEN 50
                    ELSE 0
                END AS tier_pct,
                calc.monthly_allowance,
                CASE
                    WHEN calc.active_days = calc.month_days THEN calc.monthly_allowance
                    WHEN calc.active_days * 2 >= calc.month_days THEN ROUND(calc.monthly_allowance * 0.5, 0)
                    ELSE 0
                END AS earned_amount
            FROM UNNEST(
                CAST(:pids AS int[]),
                CAST(:eids AS int[]),
                CAST(:pstarts AS date[])
            ) AS t(payroll_id, employee_id, period_start)
            CROSS JOIN LATERAL (
                SELECT
                    t.period_start::date AS period_start,
                    (DATE_TRUNC('month', t.period_start) + INTERVAL '1 month - 1 day')::date AS period_end
            ) AS p
            JOIN project_members pm
                ON pm.employee_id = t.employee_id
               AND (pm.is_active = TRUE OR pm.left_date IS NOT NULL)
            JOIN projects prj
                ON prj.project_id = pm.project_id
               AND prj.status IN ('IN_PROGRESS', 'ACTIVE', 'COMPLETED')
            LEFT JOIN project_role_allowances pra
                ON pra.project_id = pm.project_id
               AND pra.role_code = pm.project_role
            LEFT JOIN project_roles pr_role
                ON pr_role.role_code = pm.project_role
            CROSS JOIN LATERAL (
                SELECT
                    GREATEST(p.period_start, COALESCE(prj.start_date, p.period_start), COALESCE(pm.joined_date, p.period_start)) AS eff_start,
                    LEAST(p.period_end, COALESCE(prj.end_date, p.period_end), COALESCE(pm.left_date, p.period_end)) AS eff_end,
                    ((LEAST(p.period_end, COALESCE(prj.end_date, p.period_end), COALESCE(pm.left_date, p.period_end))
                      - GREATEST(p.period_start, COALESCE(prj.start_date, p.period_start), COALESCE(pm.joined_date, p.period_start))) + 1)::int AS active_days,
                    ((p.period_end - p.period_start) + 1)::int AS month_days,
                    COALESCE(NULLIF(pm.project_allowance, 0), pra.allowance_amount, 0)::numeric AS monthly_allowance
            ) AS calc
            WHERE calc.eff_end >= calc.eff_start
              AND (
                  CASE
                      WHEN calc.active_days = calc.month_days THEN calc.monthly_allowance
                      WHEN calc.active_days * 2 >= calc.month_days THEN ROUND(calc.monthly_allowance * 0.5, 0)
                      ELSE 0
                  END
              ) > 0
            ORDER BY t.payroll_id ASC, earned_amount DESC, prj.project_id ASC
        """),
        {"pids": pids, "eids": eids, "pstarts": pstarts},
    )

    items_by_pid: Dict[int, list] = {}
    for row in res.mappings().all():
        item = dict(row)
        pid = item.pop("payroll_id")
        item["monthly_allowance"] = float(item.get("monthly_allowance") or 0)
        item["earned_amount"] = float(item.get("earned_amount") or 0)
        items_by_pid.setdefault(pid, []).append(item)

    for pr_dict in payroll_dicts:
        pr_dict["project_allowance_items"] = items_by_pid.get(pr_dict["payroll_id"], [])

# [Võ Hoàng Bảo | Helper] Áp lại các khoản "Điều chỉnh lương" thủ công (manual_addition, manual_deduction) sau khi chạy lại SP tính lương
# Tham số trả về: None.
async def reapply_payroll_adjustments(db, period, adjustments):
    """Carry audited draft adjustments across recalculation, keyed by employee."""
    for adjustment in adjustments:
        new_id = (await db.execute(text('''SELECT payroll_id FROM payrolls
            WHERE salary_period=:period AND employee_id=:employee_id FOR UPDATE'''),
            {'period':period,'employee_id':adjustment['employee_id']})).scalar_one_or_none()
        if new_id is None:
            continue
        addition=float(adjustment['addition_amount'] or 0)
        deduction=float(adjustment['deduction_amount'] or 0)
        await db.execute(text('''UPDATE payrolls SET gross_income=COALESCE(gross_income,0)+:addition,
            total_deductions=COALESCE(total_deductions,0)+:deduction,
            net_salary=COALESCE(net_salary,0)+:addition-:deduction,updated_at=clock_timestamp()
            WHERE payroll_id=:id'''),{'id':new_id,'addition':addition,'deduction':deduction})
        await db.execute(text('''INSERT INTO payroll_manual_adjustments(payroll_id,addition_amount,deduction_amount,reason,edited_by)
            VALUES(:id,:addition,:deduction,:reason,:edited_by)'''),
            {'id':new_id,'addition':addition,'deduction':deduction,'reason':adjustment['reason'],'edited_by':adjustment['edited_by']})

class OvertimeDecision(BaseModel):
    approved_hours: float = Field(ge=0,allow_inf_nan=False)
    decision: str = Field(pattern='^(APPROVED|REJECTED)$')
    reason: str = Field(min_length=3,max_length=500)

class PayrollAdjustmentRequest(BaseModel):
    addition_amount: float = Field(ge=0,le=100000000)
    deduction_amount: float = Field(ge=0,le=100000000)
    reason: str = Field(min_length=5,max_length=500)

class PayrollUnconfirmRequest(BaseModel):
    reason: str = Field(min_length=5,max_length=500)

# ==============================================================================
# [Võ Hoàng Bảo | UI] Panel "Giờ OT thực tế & được duyệt" & "Xem lịch sử quyết định OT cũ" / "Đăng ký & đối soát OT" (PayrollOvertimePanel.tsx)
# Tham số trả về: List[dict] gồm: attendance_id, employee_id, employee_code, full_name, store_id, work_date, actual_overtime_hours, approved_hours, decision, reason, reviewer_user_id, updated_at, legacy_decision_locked, legacy_decision_message, actual_overtime_label.
# ==============================================================================
@router.get('/overtime-approvals')
async def list_overtime_approvals(period:str=Query(...,pattern=r'^\d{4}-(0[1-9]|1[0-2])$'),
    current_user:dict=Depends(require_roles(['STORE_MANAGER', 'HR_MANAGER', 'DIRECTOR'])),db:AsyncSession=Depends(get_db)):
    roles = current_user.get("roles", [])
    query = '''SELECT a.attendance_id,a.employee_id,e.employee_code,e.full_name,e.store_id,
        a.work_date,a.overtime_hours AS actual_overtime_hours,ota.approved_hours,ota.decision,ota.reason,
        ota.reviewer_user_id,ota.updated_at FROM attendances a JOIN employees e USING(employee_id)
        LEFT JOIN attendance_overtime_approvals ota USING(attendance_id)
        WHERE to_char(a.work_date,'YYYY-MM')=:period AND a.overtime_hours>0 AND a.check_out_time IS NOT NULL'''
    params = {'period': period}
    if 'STORE_MANAGER' in roles and not any(r in roles for r in ('HR_MANAGER', 'DIRECTOR')):
        user_store_id = current_user.get('store_id')
        if not user_store_id:
            raise HTTPException(403, 'Tài khoản chưa được gán cửa hàng.')
        query += ' AND e.store_id = :store_id'
        params['store_id'] = user_store_id
    query += ' ORDER BY a.work_date,e.full_name,a.attendance_id'
    rows = [dict(r) for r in (await db.execute(text('''SELECT a.attendance_id,a.employee_id,e.employee_code,e.full_name,
        e.store_id,a.work_date,a.overtime_hours AS actual_overtime_hours,ota.approved_hours,ota.decision,ota.reason,
        ota.reviewer_user_id,ota.updated_at FROM attendances a JOIN employees e USING(employee_id)
        LEFT JOIN attendance_overtime_approvals ota USING(attendance_id)
        WHERE to_char(a.work_date,'YYYY-MM')=:period AND a.overtime_hours>0 AND a.check_out_time IS NOT NULL
        ORDER BY a.work_date,e.full_name,a.attendance_id'''),params)).mappings().all()]
    for row in rows:
        locked = legacy_decision_locked(row['work_date'])
        row['legacy_decision_locked'] = locked
        row['legacy_decision_message'] = LEGACY_OT_LOCK_MESSAGE if locked else None
        row['actual_overtime_label'] = ('Giờ ngoài ca ghi nhận — có quyết định HR lịch sử'
            if row['decision'] == 'APPROVED' else 'Giờ ngoài ca ghi nhận — chưa xác nhận OT được phép')
    return rows

# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Duyệt" / "Từ chối" trong Panel "Giờ OT thực tế & được duyệt" (PayrollOvertimePanel.tsx)
# Tham số trả về: dict gồm: attendance_id, approved_hours, decision.
# ==============================================================================
@router.put('/overtime-approvals/{attendance_id}')
async def decide_overtime(attendance_id:int,req:OvertimeDecision,
    current_user:dict=Depends(require_roles(['STORE_MANAGER', 'HR_MANAGER', 'DIRECTOR'])),db:AsyncSession=Depends(get_db)):
    row=(await db.execute(text('''SELECT a.attendance_id,a.employee_id,e.store_id,a.work_date,a.overtime_hours,a.check_out_time,
        ota.approved_hours AS old_hours,ota.decision AS old_decision
        FROM attendances a
        JOIN employees e USING(employee_id)
        LEFT JOIN attendance_overtime_approvals ota USING(attendance_id)
        WHERE a.attendance_id=:id FOR UPDATE OF a'''),{'id':attendance_id})).mappings().first()
    if not row: raise HTTPException(404,'Không tìm thấy phiên chấm công')
    # No self-approval: không được tự duyệt OT của chính mình
    if current_user.get('employee_id') and row['employee_id'] == current_user['employee_id']:
        raise HTTPException(403, 'Không được tự phê duyệt hoặc từ chối tăng ca của chính mình.')

    roles = current_user.get('roles', [])
    if 'STORE_MANAGER' in roles and not any(r in roles for r in ('HR_MANAGER', 'DIRECTOR')):
        user_store_id = current_user.get('store_id')
        if not user_store_id or row['store_id'] != user_store_id:
            raise HTTPException(403, 'Chỉ được duyệt OT cho nhân viên thuộc cửa hàng được phân công.')

    if legacy_decision_locked(row['work_date']):
        raise HTTPException(409, {"code": "OT_LEGACY_APPROVAL_CLOSED", "message": LEGACY_OT_LOCK_MESSAGE})
    if not row['check_out_time'] or not row['overtime_hours'] or row['overtime_hours']<=0:
        raise HTTPException(409,'Chỉ duyệt OT cho phiên đã check-out và có giờ OT thực tế')
    if len(req.reason.strip())<3 or round(req.approved_hours,2)!=req.approved_hours:
        raise HTTPException(422,'Lý do ít nhất 3 ký tự và giờ OT có tối đa 2 chữ số thập phân')
    if req.approved_hours>float(row['overtime_hours']) or (req.decision=='REJECTED' and req.approved_hours!=0):
        raise HTTPException(422,'Giờ OT duyệt phải từ 0 đến số giờ thực tế; từ chối thì bằng 0')
    period=row['work_date'].strftime('%Y-%m')
    await lock_payroll_period(db,period)
    if (await db.execute(text("SELECT 1 FROM payrolls WHERE salary_period=:period AND payment_status IN ('CONFIRMED','PAID') LIMIT 1"),{'period':period})).first():
        raise HTTPException(409,'Kỳ lương đã duyệt; điều chỉnh OT cần quy trình phê duyệt hồi tố riêng')
    await db.execute(text('''INSERT INTO attendance_overtime_approvals(attendance_id,approved_hours,decision,reviewer_user_id,reason)
        VALUES(:id,:hours,:decision,:reviewer,:reason) ON CONFLICT(attendance_id) DO UPDATE SET
        approved_hours=EXCLUDED.approved_hours,decision=EXCLUDED.decision,reviewer_user_id=EXCLUDED.reviewer_user_id,
        reason=EXCLUDED.reason,updated_at=clock_timestamp()'''),{'id':attendance_id,'hours':req.approved_hours,
        'decision':req.decision,'reviewer':current_user['user_id'],'reason':req.reason.strip()})
    import json
    await db.execute(text('''INSERT INTO audit_logs(user_id,action,entity_name,entity_id,old_values,new_values, ip_address)
        VALUES(:user,'DECIDE_OVERTIME','attendance_overtime_approvals',:id,CAST(:old AS jsonb),CAST(:new AS jsonb), :client_ip)''').bindparams(client_ip=client_ip_var.get()),
        {'user':current_user['user_id'],'id':str(attendance_id),
         'old':json.dumps({'approved_hours':float(row['old_hours']) if row['old_hours'] is not None else None,'decision':row['old_decision']}),
         'new':req.model_dump_json()})
    await db.commit()
    return {'attendance_id':attendance_id,'approved_hours':req.approved_hours,'decision':req.decision}

# ===================================================================================
# 1. PAYROLL LIST (PHÂN HỆ 8 - QUẢN LÝ TIỀN LƯƠNG & CHỐT LƯƠNG)
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" — Tab "Bảng lương tháng" (PayrollPage.tsx, PayrollSettlementsPage.tsx, ReportsPage.tsx, DashboardPage.tsx)
# - 4 Thẻ KPI: "Tổng quỹ lương GROSS", "Tổng thực chi NET", "Tiến độ duyệt & chi trả"
# - Bộ lọc: "Kỳ tính lương", "Lọc theo cửa hàng", "Lọc theo chức vụ", "Lọc theo trạng thái phiếu lương"
# - Bảng danh sách bảng lương tháng & Subform chi tiết 12+ dòng cấu phần
# Tham số trả về: List[PayrollOut] gồm: payroll_id, employee_id, employee_code, employee_name, store_name, position_name, join_date, salary_period, ngày công/nghỉ phép (standard_working_days, actual_working_days, paid_leave_days, holiday_paid_days, unpaid_leave_days, absent_days, unworked_hours), các khoản thu nhập/phụ cấp/thưởng/hoa hồng/OT (contract_salary, actual_base_salary, actual_base_salary_formula, overtime_salary, position_allowance, seniority_allowance, project_allowance, meal_transport_allowance, commission_amount, extra_commission_amount, bonus_amount, holiday_bonus, productivity_bonus, gross_income), bảo hiểm & khấu trừ (bhxh_amount, bhyt_amount, bhtn_amount, total_insurance, personal_income_tax, penalty_deduction, total_deduction), net_salary, manual_addition, manual_deduction, adjustment_reason, payment_status, payment_date, details (List[PayrollDetailOut]), project_allowance_items.
# ==============================================================================
@router.get("", response_model=List[PayrollOut], summary="Danh sách bảng lương theo kỳ tháng (Rubric III.3.1.7)")
async def list_payrolls(
    period: Optional[str] = Query("2026-09", description="Kỳ lương (YYYY-MM)"),
    employee_id: Optional[int] = Query(None, description="Lọc theo mã nhân viên"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    payment_status: Optional[str] = Query(None, description="Lọc theo trạng thái: DRAFT, CONFIRMED, PAID"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Lấy danh sách bảng lương theo kỳ.
    - HR_MANAGER, DIRECTOR: Xem toàn chuỗi, lọc linh hoạt theo store, employee, status.
    - STORE_MANAGER: Tự động giới hạn theo cửa hàng do mình phụ trách.
    - EMPLOYEE: Chỉ xem bảng lương của chính mình (Rubric III.3.2.3).
    """
    query = """
        SELECT p.payroll_id, p.employee_id, e.employee_code, e.full_name as employee_name,
               s.store_name, pos.position_name, e.join_date, p.salary_period,
               p.standard_working_days, p.actual_working_days, p.paid_leave_days,
               COALESCE(p.holiday_paid_days, 0) AS holiday_paid_days, p.unpaid_leave_days,
               COALESCE(p.maternity_leave_days, 0) AS maternity_leave_days,
               COALESCE(p.maternity_calendar_days, 0) AS maternity_calendar_days,
               COALESCE(p.maternity_bhxh_benefit, 0) AS maternity_bhxh_benefit,
               COALESCE(p.maternity_company_support, 0) AS maternity_company_support,
               COALESCE(p.bhxh_payout_mode, 'COMPANY_ADVANCE') AS bhxh_payout_mode,
               COALESCE(p.is_insurance_exempt, FALSE) AS is_insurance_exempt,
               p.absent_days, COALESCE(p.daily_standard_hours, 8.00) AS daily_standard_hours,
               p.unworked_hours,
               p.contract_salary,
               COALESCE(p.total_earnings, p.gross_income) AS total_earnings,
               COALESCE(p.total_allowances, 0) AS total_allowances,
               COALESCE(p.total_bonuses, 0) AS total_bonuses,
               COALESCE(p.total_insurance, 0) AS total_insurance,
               COALESCE(p.total_deductions, 0) AS total_deductions,
               p.gross_income, p.net_salary, p.payment_status, p.payment_date,
               COALESCE(att.attendance_actual_days,0) AS attendance_actual_days,
               COALESCE(att.attendance_hours,0) AS attendance_hours,
               COALESCE(att.attendance_late_minutes,0) AS attendance_late_minutes,
               COALESCE(att.attendance_early_minutes,0) AS attendance_early_minutes,
               COALESCE(att.attendance_actual_overtime_hours,0) AS attendance_actual_overtime_hours,
               COALESCE(att.attendance_approved_overtime_hours,0) AS attendance_approved_overtime_hours,
               COALESCE(adj.addition_amount,0) AS manual_addition,
               COALESCE(adj.deduction_amount,0) AS manual_deduction,adj.reason AS adjustment_reason
        FROM payrolls p
        JOIN employees e ON p.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        JOIN positions pos ON e.position_id = pos.position_id
        LEFT JOIN (
            SELECT a.employee_id,
                COUNT(DISTINCT a.work_date) FILTER (WHERE a.check_in_time IS NOT NULL) AS attendance_actual_days,
                COALESCE(SUM(a.actual_work_hours),0) AS attendance_hours,
                COALESCE(SUM(CASE WHEN a.late_minutes > 15 THEN a.late_minutes ELSE 0 END),0) AS attendance_late_minutes,
                COALESCE(SUM(a.early_minutes),0) AS attendance_early_minutes,
                COALESCE(SUM(a.overtime_hours),0) AS attendance_actual_overtime_hours,
                COALESCE(SUM(CASE WHEN ota.decision='APPROVED' THEN ota.approved_hours ELSE 0 END),0) AS attendance_approved_overtime_hours
            FROM attendances a
            LEFT JOIN attendance_overtime_approvals ota USING(attendance_id)
            WHERE to_char(a.work_date,'YYYY-MM') = :period
            GROUP BY a.employee_id
        ) att ON att.employee_id = p.employee_id
        LEFT JOIN payroll_manual_adjustments adj USING(payroll_id)
        WHERE p.salary_period = :period
    """
    params = {"period": period}
    roles = current_user.get("roles", [])

    if "HR_MANAGER" in roles or "DIRECTOR" in roles:
        if store_id == 0:
            query += " AND e.store_id IS NULL"
        elif store_id is not None:
            query += " AND e.store_id = :store_id"
            params["store_id"] = store_id
        if employee_id:
            query += " AND p.employee_id = :emp_id"
            params["emp_id"] = employee_id
    elif "STORE_MANAGER" in roles:
        user_store_id = current_user.get("store_id")
        if not user_store_id or (store_id is not None and store_id != user_store_id):
            raise HTTPException(403, "Bạn chỉ được xem lương của cửa hàng được quản lý")
        if user_store_id:
            query += " AND e.store_id = :mgr_store_id"
            params["mgr_store_id"] = user_store_id
        if employee_id:
            query += " AND p.employee_id = :emp_id"
            params["emp_id"] = employee_id
        query += " AND p.payment_status IN ('CONFIRMED','PAID')"
    else:
        user_emp_id = current_user.get("employee_id")
        query += " AND p.employee_id = :self_emp_id"
        params["self_emp_id"] = user_emp_id
        query += " AND p.payment_status IN ('CONFIRMED','PAID')"

    if payment_status:
        query += " AND p.payment_status = :status"
        params["status"] = payment_status

    query += " ORDER BY p.employee_id ASC, p.payroll_id ASC"
    res = await db.execute(text(query), params)
    payrolls = res.mappings().all()

    return await attach_payroll_details_batch(db, payrolls)


# ===================================================================================
# 2. PAYROLL CALCULATION ENGINE & BATCH WORKFLOW
# ===================================================================================

# [Võ Hoàng Bảo | Helper] Thực thi Stored Procedure sp_generate_monthly_payroll toàn kỳ hoặc 1 nhân viên, áp lại điều chỉnh thủ công và ghi mốc payroll_calculation_runs
# Tham số trả về: dict gồm: skipped_employees (danh sách nhân viên bị bỏ qua do chưa có hợp đồng hiệu lực).
async def execute_payroll_calculation(db, period: str, hr_id: int, employee_id: int | None = None) -> dict:
    await lock_payroll_period(db, period)
    await ensure_period_not_finalized(db, period)
    await ensure_payroll_ot_procedure_is_approval_gated(db)
    await ensure_ot_period_policy(db, period)

    bounds = {"p_start": date.fromisoformat(f"{period}-01")}
    eligible_no_contract = """
        FROM employees e
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        WHERE public.fn_payroll_employee_eligible(e.employee_id, CAST(:p_start AS date),
                  CAST(CAST(:p_start AS date) + INTERVAL '1 month - 1 day' AS date))
          AND NOT EXISTS (SELECT 1 FROM public.fn_payroll_contract(e.employee_id, CAST(:p_start AS date),
                  CAST(CAST(:p_start AS date) + INTERVAL '1 month - 1 day' AS date)))"""

    if employee_id is None:
        # Hoa hồng chỉ chạy khi tính toàn chuỗi (proc tính cả kỳ)
        await db.execute(text("CALL sp_calculate_monthly_commission(:period)"), {"period": period})
        skipped = [dict(r) for r in (await db.execute(text(f"""
            SELECT e.employee_id, e.employee_code, e.full_name AS employee_name, pos.position_name,
                   CASE WHEN EXISTS (SELECT 1 FROM contracts c WHERE c.employee_id=e.employee_id AND c.status='DRAFT')
                          THEN 'Hợp đồng đang ở trạng thái DRAFT, chưa kích hoạt'
                        WHEN EXISTS (SELECT 1 FROM contracts c WHERE c.employee_id=e.employee_id AND c.status='EXPIRED')
                          THEN 'Hợp đồng đã hết hạn trước kỳ lương'
                        ELSE 'Chưa có hợp đồng lao động' END AS error_reason
            {eligible_no_contract} ORDER BY e.employee_code"""), bounds)).mappings().all()]
    else:
        missing = (await db.execute(text(f"SELECT 1 {eligible_no_contract} AND e.employee_id=:eid"),
                                    {**bounds, "eid": employee_id})).first()
        if missing:
            raise HTTPException(400, "Nhân viên chưa có hợp đồng hiệu lực trong kỳ, không thể tính lương.")
        skipped = []

    saved_adjustments = (await db.execute(text('''SELECT p.employee_id,a.addition_amount,a.deduction_amount,a.reason,a.edited_by
        FROM payrolls p JOIN payroll_manual_adjustments a USING(payroll_id)
        WHERE p.salary_period=:period AND (CAST(:eid AS int) IS NULL OR p.employee_id=:eid)
        ORDER BY p.employee_id'''), {'period': period, 'eid': employee_id})).mappings().all()

    # SP tự xóa DRAFT/NEEDS_RECALCULATION trong phạm vi (toàn chuỗi hoặc theo employee_id)
    await db.execute(text("CALL sp_generate_monthly_payroll(:period, :hr_id, :eid)"),
                     {"period": period, "hr_id": hr_id, "eid": employee_id})

    if employee_id is not None and not (await db.execute(text(
            "SELECT 1 FROM payrolls WHERE employee_id=:eid AND salary_period=:period"),
            {"eid": employee_id, "period": period})).first():
        # SP đã xóa phiếu cũ nhưng NV không còn eligible -> raise để rollback
        raise HTTPException(409, "Nhân viên không còn đủ điều kiện tính lương trong kỳ (đã nghỉ/không thuộc kỳ).")

    await reapply_payroll_adjustments(db, period, saved_adjustments)

    if employee_id is None:
        # Chỉ lần tính toàn chuỗi mới được làm mốc cho ensure_fresh_payroll
        await db.execute(text('''INSERT INTO payroll_calculation_runs(salary_period,calculated_at)
            VALUES(:period,clock_timestamp()) ON CONFLICT(salary_period) DO UPDATE
            SET calculated_at=EXCLUDED.calculated_at'''), {'period': period})

    return {"skipped_employees": skipped}


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" — Nút "Tính lương nháp" ("Tính bảng lương nháp theo dữ liệu chấm công và OT") (PayrollPage.tsx)
# Tham số trả về: dict gồm: message, salary_period, total_employees_calculated, total_gross_income, total_net_salary, skipped_employees, calculated_at.
# ==============================================================================
@router.post("/calculate", summary="Chốt công và tự động tính bảng lương toàn chuỗi (Rubric III.3.1.7)")
async def calculate_payroll(
    req: CalculatePayrollRequest,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    _, hr_id = payroll_actor(current_user)
    period = req.salary_period

    result = await execute_payroll_calculation(db, period, hr_id)
    await db.commit()

    count_res = await db.execute(text("SELECT count(*), COALESCE(SUM(gross_income), 0), COALESCE(SUM(net_salary), 0) FROM payrolls WHERE salary_period = :period"), {"period": period})
    total_count, total_gross, total_net = count_res.first()

    calculated_at = (await db.execute(text('SELECT calculated_at FROM payroll_calculation_runs WHERE salary_period=:p'), {'p': period})).scalar()
    skipped = result.get("skipped_employees", [])

    return {
        "message": f"Đã tính lương cho {total_count} nhân sự" + (f"; bỏ qua {len(skipped)} nhân sự chưa có hợp đồng hiệu lực" if skipped else "") + ".",
        "salary_period": period,
        "total_employees_calculated": total_count,
        "total_gross_income": float(total_gross),
        "total_net_salary": float(total_net),
        "skipped_employees": skipped,
        "calculated_at": calculated_at,
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Subform chi tiết phiếu lương — Nút "Tính lại bảng lương cho nhân viên này" (PayrollPage.tsx)
# Tham số trả về: dict gồm: message, salary_period, employee_id, payroll_id.
# ==============================================================================
@router.post("/{payroll_id}/recalculate", summary="Tính lại lương cho một nhân viên")
async def recalculate_single_payroll(
    payroll_id: int,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    pr = (await db.execute(text("SELECT p.employee_id, p.salary_period, p.payment_status, e.full_name "
        "FROM payrolls p JOIN employees e USING(employee_id) WHERE p.payroll_id=:id"), {"id": payroll_id})).mappings().first()
    if not pr:
        raise HTTPException(404, "Không tìm thấy phiếu lương")
    if pr["payment_status"] not in ("DRAFT", "NEEDS_RECALCULATION"):
        raise HTTPException(409, "Phiếu đã duyệt/chi trả, cần mở lại kỳ trước khi tính lại.")
    _, hr_id = payroll_actor(current_user)
    await execute_payroll_calculation(db, pr["salary_period"], hr_id, pr["employee_id"])
    new_payroll_id = (await db.execute(
        text("SELECT payroll_id FROM payrolls WHERE employee_id=:eid AND salary_period=:period"),
        {"eid": pr["employee_id"], "period": pr["salary_period"]},
    )).scalar_one_or_none()
    await db.commit()
    return {
        "message": f"Đã tính lại lương cho {pr['full_name']}.",
        "salary_period": pr["salary_period"],
        "employee_id": pr["employee_id"],
        "payroll_id": new_payroll_id,
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Alias lấy danh sách "Bảng lương tháng" theo kỳ YYYY-MM (PayrollPage.tsx)
# Tham số trả về: List[PayrollOut] (trả về kết quả của list_payrolls).
# ==============================================================================
@router.get("/generate/{month}", summary="Lấy danh sách bảng lương tháng (Alias workflow GET)")
async def get_generate_payroll_month(
    month: str,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    """Alias nhanh cho việc lấy danh sách bảng lương tháng"""
    return await list_payrolls(period=month, employee_id=None, store_id=None, payment_status=None, current_user=current_user, db=db)


# ==============================================================================
# [Võ Hoàng Bảo | UI] Chốt và tính toàn bộ "Bảng lương tháng" theo kỳ YYYY-MM rồi trả về danh sách mới (PayrollPage.tsx)
# Tham số trả về: List[PayrollOut] (danh sách phiếu lương tháng sau khi tính).
# ==============================================================================
@router.post("/generate/{month}", summary="Chốt và tự động tính bảng lương tháng (Week 3.2)")
async def generate_payroll_month(
    month: str,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    """Alias nhanh cho quy trình tính bảng lương tháng và trả về danh sách kết quả"""
    await calculate_payroll(req=CalculatePayrollRequest(salary_period=month), current_user=current_user, db=db)
    return await list_payrolls(period=month, employee_id=None, store_id=None, payment_status=None, current_user=current_user, db=db)


# [Võ Hoàng Bảo | Helper] Đếm số ca nghi vắng và phiên chấm công cần đối soát trước khi bấm nút "Duyệt" trên "Quản lý bảng lương"
# Tham số trả về: dict gồm: salary_period, shift_count, employee_count, review_session_count, review_employee_count, blocking (từ monthly_attendance_review_counts).
async def payroll_attendance_review(db, period: str):
    from app.api.v1.endpoints.operations import prepare_attendance_calendar_session

    try:
        start = date.fromisoformat(f"{period}-01")
    except ValueError as exc:
        raise HTTPException(422, "Kỳ lương phải có định dạng YYYY-MM.") from exc
    return {"salary_period": period, **await monthly_attendance_review_counts(
        db, start, prepare_attendance_calendar_session
    )}


# ==============================================================================
# [Võ Hoàng Bảo | UI] Kiểm tra đối soát trước khi duyệt -> Dialog cảnh báo "Chưa thể duyệt lương" ("ca nghi vắng", "phiên cần kiểm tra", "Xem ca nghi vắng", "Xem ca cần kiểm tra") (PayrollPage.tsx)
# Tham số trả về: dict gồm: salary_period, shift_count, employee_count, review_session_count, review_employee_count, blocking.
# ==============================================================================
@router.get("/attendance-review", summary="Đếm ca công cần đối soát trước khi duyệt lương")
async def get_payroll_attendance_review(
    period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db),
):
    return await payroll_attendance_review(db, period)


# [Võ Hoàng Bảo | Helper] Cổng chặn duyệt bảng lương nếu kỳ vẫn còn ca nghi vắng hoặc phiên chấm công cần kiểm tra
# Tham số trả về: None (ném HTTPException 409 kèm detail là dict từ payroll_attendance_review).
async def ensure_payroll_attendance_review_complete(db, period: str):
    review = await payroll_attendance_review(db, period)
    problems = []
    if review["shift_count"]:
        problems.append(f"{review['shift_count']} ca nghi vắng của {review['employee_count']} nhân viên")
    if review["review_session_count"]:
        problems.append(f"{review['review_session_count']} phiên cần kiểm tra của {review['review_employee_count']} nhân viên")
    if problems:
        raise HTTPException(
            409,
            f"Kỳ {period} còn {' và '.join(problems)}. "
            "Vui lòng đối soát chấm công trước khi duyệt lương.",
        )


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" & "Quỹ lương" — Nút "Duyệt" ("Kiểm tra và duyệt bảng lương") chuyển toàn kỳ DRAFT -> CONFIRMED (PayrollPage.tsx, PayrollFundPage.tsx)
# Tham số trả về: dict gồm: message, confirmed_count, salary_period.
# ==============================================================================
@router.post("/confirm-all", summary="Duyệt chốt toàn bộ bảng lương trong kỳ (DRAFT -> CONFIRMED)")
async def confirm_all_payrolls(
    req: BatchPayrollStatusRequest,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    await lock_payroll_period(db, req.salary_period)
    await ensure_fresh_payroll(db, req.salary_period)
    if (await db.execute(text("SELECT 1 FROM payrolls WHERE salary_period=:p AND payment_status='NEEDS_RECALCULATION' LIMIT 1"),
                         {"p": req.salary_period})).first():
        raise HTTPException(409, "Còn phiếu lương 'Cần tính lại' trong kỳ. Hãy tính lại trước khi duyệt.")
    await ensure_payroll_attendance_review_complete(db, req.salary_period)
    res = await db.execute(text("""
        UPDATE payrolls
        SET payment_status = 'CONFIRMED', updated_at = CURRENT_TIMESTAMP
        WHERE salary_period = :period AND payment_status = 'DRAFT'
        RETURNING payroll_id
    """), {"period": req.salary_period})
    updated_ids = [r[0] for r in res.all()]
    await db.commit()
    return {
        "message": f"Đã duyệt chính thức {len(updated_ids)} phiếu lương kỳ {req.salary_period}!",
        "confirmed_count": len(updated_ids),
        "salary_period": req.salary_period
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" — Nút "Chi trả" ("Xác nhận đã chi trả chuyển khoản") chuyển toàn kỳ CONFIRMED -> PAID (PayrollPage.tsx)
# Tham số trả về: dict gồm: message, paid_count, payment_date.
# ==============================================================================
@router.post("/pay-all", summary="Xác nhận chi trả toàn bộ bảng lương trong kỳ (CONFIRMED -> PAID)")
async def pay_all_payrolls(
    req: BatchPayrollStatusRequest,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    pay_date = req.payment_date or date.today()
    await lock_payroll_period(db, req.salary_period)
    res = await db.execute(text("""
        UPDATE payrolls
        SET payment_status = 'PAID', payment_date = :p_date, updated_at = CURRENT_TIMESTAMP
        WHERE salary_period = :period AND payment_status = 'CONFIRMED'
        RETURNING payroll_id
    """), {"period": req.salary_period, "p_date": pay_date})
    updated_ids = [r[0] for r in res.all()]
    if not updated_ids:
        raise HTTPException(409, "Kỳ lương không có phiếu đã duyệt chờ chi trả.")
    await db.commit()
    return {
        "message": f"Đã hoàn tất thanh toán chuyển khoản cho {len(updated_ids)} nhân viên kỳ {req.salary_period}!",
        "paid_count": len(updated_ids),
        "payment_date": str(pay_date)
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Mở lại kỳ lương" -> Modal "Mở lại kỳ lương?" -> Nút "Mở lại toàn kỳ" (PayrollPage.tsx, PayrollReopenDialog.tsx)
# Tham số trả về: dict gồm: salary_period, reopened_count, payment_status ("NEEDS_RECALCULATION"), message.
# ==============================================================================
@router.post("/reopen-period", summary="Mở lại kỳ lương để rà soát Attendance và tính lại toàn kỳ")
async def reopen_payroll_period(
    req: PayrollPeriodReopenRequest,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db),
):
    """Mark every finalized payslip in a period as requiring recalculation; audit the batch."""
    period = req.salary_period
    reason = req.reason.strip()
    if len(reason) < 5:
        raise HTTPException(422, "Lý do mở lại kỳ lương cần ít nhất 5 ký tự")
    await lock_payroll_period(db, period)
    rows = (await db.execute(text("""SELECT payroll_id,employee_id,payment_status,payment_date FROM payrolls
        WHERE salary_period=:period AND payment_status IN ('CONFIRMED','PAID')
        ORDER BY payroll_id FOR UPDATE"""), {"period":period})).mappings().all()
    if not rows:
        raise HTTPException(409, "Kỳ lương không có phiếu CONFIRMED/PAID cần mở lại")
    await db.execute(text("""UPDATE payrolls SET payment_status='NEEDS_RECALCULATION',payment_date=NULL,
        updated_at=clock_timestamp() WHERE salary_period=:period AND payment_status IN ('CONFIRMED','PAID')"""),
        {"period":period})
    import json
    await db.execute(text("""INSERT INTO audit_logs(user_id,action,entity_name,entity_id,old_values,new_values, ip_address)
        VALUES(:user,'REOPEN_PAYROLL_PERIOD','payroll_periods',:period,CAST(:old AS jsonb),CAST(:new AS jsonb), :client_ip)""").bindparams(client_ip=client_ip_var.get()),
        {"user":current_user['user_id'],"period":period,
         "old":json.dumps({"payrolls":[dict(row) for row in rows]},default=str),
         "new":json.dumps({"payment_status":"NEEDS_RECALCULATION","reason":reason,"reopened_count":len(rows)})})
    await db.commit()
    return {"salary_period":period,"reopened_count":len(rows),"payment_status":"NEEDS_RECALCULATION",
        "message":f"Đã mở lại {len(rows)} phiếu của kỳ {period}; HR rà soát Attendance rồi tính lại toàn kỳ. Lý do đã được ghi audit."}


# ==============================================================================
# [Võ Hoàng Bảo | UI] Subform phiếu CONFIRMED — Nút "Hoàn tác" ("Hoàn tác duyệt phiếu về DRAFT") -> Modal "Hoàn tác duyệt phiếu?" -> Nút "Hoàn tác về bản nháp" (PayrollPage.tsx, PayrollUnconfirmDialog.tsx)
# Tham số trả về: dict gồm: payroll_id, payment_status ("DRAFT"), message.
# ==============================================================================
@router.post("/{payroll_id}/unconfirm", summary="Hoàn tác duyệt một phiếu CONFIRMED về DRAFT")
async def unconfirm_payroll(
    payroll_id: int,
    req: PayrollUnconfirmRequest,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db),
):
    """Undo a mistaken approval for one unpaid payslip, with a required audit reason."""
    reason = req.reason.strip()
    if len(reason) < 5:
        raise HTTPException(422, "Lý do hoàn tác duyệt cần ít nhất 5 ký tự")
    period = (await db.execute(text("SELECT salary_period FROM payrolls WHERE payroll_id=:pid"),
        {"pid": payroll_id})).scalar_one_or_none()
    if period is None:
        raise HTTPException(404, "Không tìm thấy phiếu lương")
    await lock_payroll_period(db, period)
    row = (await db.execute(text("""SELECT payroll_id,employee_id,salary_period,payment_status,payment_date
        FROM payrolls WHERE payroll_id=:pid FOR UPDATE"""), {"pid": payroll_id})).mappings().first()
    if not row:
        raise HTTPException(404, "Không tìm thấy phiếu lương")
    if row["payment_status"] == "PAID":
        raise HTTPException(409, "Phiếu đã chi trả; hãy dùng Mở lại kỳ lương và đối soát với kế toán")
    if row["payment_status"] != "CONFIRMED":
        raise HTTPException(409, "Chỉ có thể hoàn tác phiếu đang ở trạng thái CONFIRMED")
    await db.execute(text("""UPDATE payrolls SET payment_status='DRAFT',payment_date=NULL,
        updated_at=clock_timestamp() WHERE payroll_id=:pid"""), {"pid": payroll_id})
    import json
    await db.execute(text("""INSERT INTO audit_logs(user_id,action,entity_name,entity_id,old_values,new_values, ip_address)
        VALUES(:user,'UNCONFIRM_PAYROLL','payrolls',:id,CAST(:old AS jsonb),CAST(:new AS jsonb), :client_ip)""").bindparams(client_ip=client_ip_var.get()),
        {"user": current_user["user_id"], "id": str(payroll_id),
         "old": json.dumps(dict(row), default=str),
         "new": json.dumps({"payment_status": "DRAFT", "reason": reason})})
    await db.commit()
    return {"payroll_id": payroll_id, "payment_status": "DRAFT",
        "message": f"Đã hoàn tác duyệt phiếu lương #{payroll_id} về bản nháp. Lý do đã được ghi audit."}


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Bảng lương năm" trên "Quản lý bảng lương" (PayrollPage.tsx), "Thu nhập & hợp đồng của tôi" (MyPayslipPage.tsx) & Mobile (payroll.tsx)
# - 4 Thẻ KPI: "Tổng GROSS cả năm", "Tổng thực lĩnh cả năm (NET)", "Thu nhập trung bình / tháng", "Bảo hiểm trích nộp cả năm"
# - Bảng tổng hợp 12 tháng & Nút "In Bảng Lương Năm (PDF)"
# Tham số trả về: dict gồm: employee_id, employee_code, full_name, salary_year, total_paid_months, các tổng cả năm (total_contract_salary_year, total_time_deducted_year, total_base_salary_year, total_position_allowance_year, total_seniority_allowance_year, total_project_allowance_year, total_commission_year, total_holiday_bonus_year, total_productivity_bonus_year, total_bonus_year, total_overtime_year, total_gross_income_year, total_insurance_deducted_year, total_tax_deducted_year, total_net_salary_year), net_salary_in_words, employee, company, monthly_records (hoặc dict rỗng kèm message nếu chưa có dữ liệu năm).
# ==============================================================================
@router.get("/employee/{employee_id}/annual", summary="Bảng in tổng hợp thu nhập năm của nhân sự (Workflow Week 3.2)")
@router.get("/annual-summary/{employee_id}", summary="Bảng in tổng hợp thu nhập năm của nhân sự (Rubric III.3.2.5)")
async def get_annual_salary(
    employee_id: int,
    year: Optional[str] = Query("2026", description="Năm thống kê (YYYY)"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Truy vấn tổng hợp thu nhập 12 tháng phục vụ quyết toán thuế TNCN và in bảng lương năm A4.
    Hỗ trợ cả URL chuẩn workflow /api/payrolls/employee/{id}/annual và /api/payrolls/annual-summary/{id}.
    """
    roles = current_user.get("roles", [])
    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if employee_id != current_user.get("employee_id"):
            if "STORE_MANAGER" not in roles or not current_user.get('store_id'):
                raise HTTPException(status_code=403, detail="Bạn chỉ có thể xem báo cáo thu nhập năm của chính mình")
            target_store=(await db.execute(text('SELECT store_id FROM employees WHERE employee_id=:id'),{'id':employee_id})).scalar_one_or_none()
            if target_store != current_user['store_id']:
                raise HTTPException(403,'Bạn không thể xem thu nhập ngoài cửa hàng quản lý')

    # Lấy thông tin nhân viên
    emp_res = await db.execute(text("""
        SELECT e.employee_id, e.employee_code, e.full_name, e.tax_code,
               e.bank_account_number, e.bank_name, e.identity_card, e.join_date,
               s.store_name, d.department_name, pos.position_name
        FROM employees e
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN departments d ON e.department_id = d.department_id
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        WHERE e.employee_id = :eid
    """), {"eid": employee_id})
    emp_info = emp_res.mappings().first()
    if not emp_info:
        raise HTTPException(status_code=404, detail="Không tìm thấy thông tin nhân viên")

    # Lấy danh sách phiếu lương từng tháng trong năm (chỉ tính kỳ đã chốt/chi trả cho mọi vai trò)
    monthly_res = await db.execute(text("""
        SELECT p.payroll_id, p.employee_id, p.salary_period,
               p.standard_working_days, p.actual_working_days, p.paid_leave_days,
               COALESCE(p.holiday_paid_days, 0) AS holiday_paid_days, p.unpaid_leave_days,
               COALESCE(p.maternity_leave_days, 0) AS maternity_leave_days,
               COALESCE(p.maternity_calendar_days, 0) AS maternity_calendar_days,
               COALESCE(p.maternity_bhxh_benefit, 0) AS maternity_bhxh_benefit,
               COALESCE(p.maternity_company_support, 0) AS maternity_company_support,
               COALESCE(p.bhxh_payout_mode, 'COMPANY_ADVANCE') AS bhxh_payout_mode,
               COALESCE(p.is_insurance_exempt, FALSE) AS is_insurance_exempt,
               p.absent_days, COALESCE(p.daily_standard_hours, 8.00) AS daily_standard_hours,
               p.unworked_hours,
               p.contract_salary,
               COALESCE(p.total_earnings, p.gross_income) AS total_earnings,
               COALESCE(p.total_allowances, 0) AS total_allowances,
               COALESCE(p.total_bonuses, 0) AS total_bonuses,
               COALESCE(p.total_insurance, 0) AS total_insurance,
               COALESCE(p.total_deductions, 0) AS total_deductions,
               p.gross_income, p.net_salary, p.payment_status, p.payment_date,
               COALESCE(att.attendance_hours, 0) AS attendance_hours,
               COALESCE(att.attendance_approved_overtime_hours, 0) AS attendance_approved_overtime_hours,
               COALESCE(adj.addition_amount, 0) AS manual_addition,
               COALESCE(adj.deduction_amount, 0) AS manual_deduction,
               adj.reason AS adjustment_reason
        FROM payrolls p
        LEFT JOIN (
            SELECT to_char(a.work_date, 'YYYY-MM') AS att_period,
                   COALESCE(SUM(a.actual_work_hours), 0) AS attendance_hours,
                   COALESCE(SUM(CASE WHEN ota.decision = 'APPROVED' THEN ota.approved_hours ELSE 0 END), 0) AS attendance_approved_overtime_hours
            FROM attendances a
            LEFT JOIN attendance_overtime_approvals ota USING(attendance_id)
            WHERE a.employee_id = :eid AND to_char(a.work_date, 'YYYY-MM') LIKE :year_prefix
            GROUP BY to_char(a.work_date, 'YYYY-MM')
        ) att ON att.att_period = p.salary_period
        LEFT JOIN payroll_manual_adjustments adj USING(payroll_id)
        WHERE p.employee_id = :eid AND p.salary_period LIKE :year_prefix
          AND p.payment_status IN ('CONFIRMED','PAID')
        ORDER BY p.salary_period ASC
    """), {"eid": employee_id, "year_prefix": f"{year}-%"})
    monthly_rows = monthly_res.mappings().all()
    monthly_list = await attach_payroll_details_batch(db, monthly_rows)
    for m in monthly_list:
        m.setdefault("employee_code", emp_info["employee_code"])
        m.setdefault("employee_name", emp_info["full_name"])
        m.setdefault("position_name", emp_info["position_name"])
        m.setdefault("store_name", emp_info["store_name"])
        m.setdefault("join_date", emp_info["join_date"])

    if not monthly_list:
        return {
            "message": "Chưa có dữ liệu bảng lương trong năm này",
            "employee_id": employee_id,
            "salary_year": year,
            "employee": dict(emp_info),
            "monthly_records": []
        }

    # Luôn tổng hợp trực tiếp từ danh sách phiếu lương CONFIRMED/PAID đã bóc tách chi tiết
    row_dict = {
        "employee_id": employee_id,
        "employee_code": emp_info["employee_code"],
        "full_name": emp_info["full_name"],
        "salary_year": year,
        "total_paid_months": len(monthly_list),
        "total_contract_salary_year": sum(float(m.get("contract_salary") or 0) for m in monthly_list),
        "total_time_deducted_year": sum(float(m.get("time_deduction_amount") or 0) for m in monthly_list),
        "total_base_salary_year": sum(float(m.get("actual_base_salary") or 0) for m in monthly_list),
        "total_position_allowance_year": sum(float(m.get("position_allowance") or 0) for m in monthly_list),
        "total_seniority_allowance_year": sum(float(m.get("seniority_allowance") or 0) for m in monthly_list),
        "total_project_allowance_year": sum(float(m.get("project_allowance") or 0) for m in monthly_list),
        "total_commission_year": sum(float(m.get("commission_amount") or 0) for m in monthly_list),
        "total_holiday_bonus_year": sum(float(m.get("holiday_bonus") or 0) for m in monthly_list),
        "total_productivity_bonus_year": sum(float(m.get("productivity_bonus") or 0) for m in monthly_list),
        "total_bonus_year": sum(float(m.get("bonus_amount") or 0) for m in monthly_list),
        "total_overtime_year": sum(float(m.get("overtime_salary") or 0) for m in monthly_list),
        "total_gross_income_year": sum(float(m.get("gross_income") or 0) for m in monthly_list),
        "total_insurance_deducted_year": sum(float(m.get("total_insurance") or 0) for m in monthly_list),
        "total_tax_deducted_year": sum(float(m.get("personal_income_tax") or 0) for m in monthly_list),
        "total_net_salary_year": sum(float(m.get("net_salary") or 0) for m in monthly_list)
    }

    net_total = float(row_dict.get("total_net_salary_year") or 0)
    row_dict["net_salary_in_words"] = currency_to_vietnamese_words(net_total)
    row_dict["employee"] = dict(emp_info)
    row_dict["company"] = await get_company_profile(db)
    row_dict["monthly_records"] = monthly_list
    return row_dict


# ===================================================================================
# 3. SALES RECORDS & COMMISSIONS (PHÂN HỆ 6 - DOANH SỐ & HOA HỒNG BÁN LẺ)
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Tra cứu doanh số cá nhân của nhân viên đang đăng nhập (Employee Self-Service, api.ts)
# Tham số trả về: dict bản ghi doanh số cá nhân trong kỳ (employee_id, salary_period, phone_revenue, laptop_revenue, accessory_revenue, total_revenue, target_kpi, kpi_achievement_rate, ...; hoặc dict mặc định 0 kèm message).
# ==============================================================================
@router.get("/sales-records/me", summary="Doanh số cá nhân của nhân viên đang đăng nhập (Employee Self-Service)")
async def get_my_sales_record(
    period: Optional[str] = Query("2026-09", description="Kỳ doanh số (YYYY-MM)"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    emp_id = current_user.get("employee_id")
    if not emp_id:
        raise HTTPException(status_code=400, detail="Tài khoản chưa được liên kết với hồ sơ nhân viên")

    res = await db.execute(text("""
        SELECT es.*, e.full_name as employee_name, e.employee_code, s.store_name
        FROM employee_sales es
        JOIN employees e ON es.employee_id = e.employee_id
        LEFT JOIN stores s ON es.store_id = s.store_id
        WHERE es.salary_period = :period AND es.employee_id = :emp_id
    """), {"period": period, "emp_id": emp_id})
    row = res.mappings().first()
    if not row:
        return {
            "message": "Chưa có dữ liệu doanh số trong kỳ này",
            "employee_id": emp_id,
            "salary_period": period,
            "total_revenue": 0,
            "kpi_achievement_rate": 0
        }
    return row


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Doanh số & Hoa hồng" — Bộ chọn "Kỳ thống kê" & Bảng cột "Nhân viên", "Cửa hàng", "Doanh số", "Chỉ tiêu", "Hoàn thành" (SalesCommissionPage.tsx)
# Tham số trả về: List[SalesRecordOut] gồm: sale_record_id, employee_id, employee_code, employee_name, store_name, salary_period, phone_revenue, laptop_revenue, accessory_revenue, total_revenue, target_kpi, kpi_achievement_rate, notes.
# ==============================================================================
@router.get("/sales-records", response_model=List[SalesRecordOut], summary="Danh sách doanh số bán lẻ theo kỳ tháng")
async def list_sales_records(
    period: Optional[str] = Query("2026-09", description="Kỳ doanh số (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    employee_id: Optional[int] = Query(None, description="Lọc theo nhân viên"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    query = """
        SELECT es.*, e.full_name as employee_name, e.employee_code, s.store_name
        FROM employee_sales es
        JOIN employees e ON es.employee_id = e.employee_id
        LEFT JOIN stores s ON es.store_id = s.store_id
        WHERE es.salary_period = :period
    """
    params = {"period": period}
    roles = current_user.get("roles", [])

    if "HR_MANAGER" in roles or "DIRECTOR" in roles:
        if store_id:
            query += " AND es.store_id = :store_id"
            params["store_id"] = store_id
        if employee_id:
            query += " AND es.employee_id = :emp_id"
            params["emp_id"] = employee_id
    elif "STORE_MANAGER" in roles:
        user_store_id = current_user.get("store_id")
        if not user_store_id:
            raise HTTPException(status_code=403, detail="Tài khoản chưa được gán cửa hàng")
        query += " AND es.store_id = :mgr_store_id"
        params["mgr_store_id"] = user_store_id
        if employee_id:
            query += " AND es.employee_id = :emp_id"
            params["emp_id"] = employee_id
    else:
        query += " AND es.employee_id = :self_emp_id"
        params["self_emp_id"] = current_user.get("employee_id")

    query += " ORDER BY es.total_revenue DESC"
    res = await db.execute(text(query), params)
    return res.mappings().all()


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Doanh số & Hoa hồng" — Ghi nhận / cập nhật doanh số 3 ngành hàng & chỉ tiêu KPI (SalesCommissionPage.tsx, api.ts)
# Tham số trả về: SalesRecordOut gồm: sale_record_id, total_revenue, kpi_achievement_rate, employee_name.
# ==============================================================================
@router.post("/sales-records", response_model=SalesRecordOut, summary="Ghi nhận doanh số bán lẻ thiết bị công nghệ (Week 3.1)")
async def record_sales(
    req: SalesRecordCreate,
    current_user: dict = Depends(require_roles(["STORE_MANAGER", "HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Ghi nhận doanh số bán lẻ 3 ngành hàng (Điện thoại, Laptop, Phụ kiện) kèm KPI mục tiêu.
    Hệ thống tự động kích hoạt Stored Procedure tính hoa hồng.
    """
    roles = current_user.get("roles", [])
    if "STORE_MANAGER" in roles and not any(role in roles for role in ("HR_MANAGER", "DIRECTOR")):
        if not current_user.get("store_id") or req.store_id != current_user["store_id"]:
            raise HTTPException(status_code=403, detail="Chỉ được ghi doanh số cửa hàng được giao")
    await ensure_period_not_finalized(db, req.salary_period)
    employee_store = (await db.execute(
        text("SELECT store_id FROM employees WHERE employee_id = :employee_id"),
        {"employee_id": req.employee_id},
    )).scalar_one_or_none()
    if employee_store is None or employee_store != req.store_id:
        raise HTTPException(status_code=400, detail="Nhân viên không thuộc cửa hàng ghi doanh số")
    res = await db.execute(text("""
        INSERT INTO employee_sales (
            employee_id, store_id, salary_period,
            phone_revenue, laptop_revenue, accessory_revenue, target_kpi
        ) VALUES (
            :emp_id, :store_id, :period,
            :phone, :laptop, :acc, :kpi
        )
        ON CONFLICT (employee_id, salary_period)
        DO UPDATE SET store_id = EXCLUDED.store_id,
                      phone_revenue = EXCLUDED.phone_revenue,
                      laptop_revenue = EXCLUDED.laptop_revenue,
                      accessory_revenue = EXCLUDED.accessory_revenue,
                      target_kpi = EXCLUDED.target_kpi
        RETURNING sale_record_id, employee_id, store_id, salary_period,
                  phone_revenue, laptop_revenue, accessory_revenue,
                  total_revenue, target_kpi, kpi_achievement_rate;
    """), {
        "emp_id": req.employee_id, "store_id": req.store_id,
        "period": req.salary_period, "phone": req.phone_revenue,
        "laptop": req.laptop_revenue, "acc": req.accessory_revenue,
        "kpi": req.target_kpi
    })
    row = res.mappings().first()

    # Tự động cập nhật hoa hồng cho kỳ này
    await db.execute(text("CALL sp_calculate_monthly_commission(:period)"), {"period": req.salary_period})
    await db.commit()

    emp_name = (await db.execute(text("SELECT full_name FROM employees WHERE employee_id = :eid"), {"eid": req.employee_id})).scalar()

    record_dict = dict(row)
    record_dict["employee_name"] = emp_name
    return record_dict


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tra cứu hoa hồng cá nhân của nhân viên đang đăng nhập (Employee Self-Service, api.ts)
# Tham số trả về: dict bản ghi hoa hồng cá nhân (employee_id, commission_amount, kpi_bonus_amount, commission_rate, ...; hoặc dict mặc định 0 kèm message).
# ==============================================================================
@router.get("/commissions/me", summary="Hoa hồng của tôi trong kỳ (Employee Self-Service)")
async def get_my_commission(
    period: Optional[str] = Query("2026-09", description="Kỳ hoa hồng (YYYY-MM)"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    emp_id = current_user.get("employee_id")
    if not emp_id:
        raise HTTPException(status_code=400, detail="Tài khoản chưa được liên kết với hồ sơ nhân viên")

    res = await db.execute(text("""
        SELECT c.*, e.full_name as employee_name, e.employee_code,
               es.phone_revenue, es.laptop_revenue, es.accessory_revenue, es.total_revenue, es.kpi_achievement_rate
        FROM commissions c
        JOIN employees e ON c.employee_id = e.employee_id
        JOIN employee_sales es ON c.sale_record_id = es.sale_record_id
        WHERE c.salary_period = :period AND c.employee_id = :emp_id
    """), {"period": period, "emp_id": emp_id})
    row = res.mappings().first()
    if not row:
        return {"message": "Chưa có hoa hồng trong kỳ này", "employee_id": emp_id, "commission_amount": 0}
    return row


# ==============================================================================
# [Võ Hoàng Bảo | UI] Chạy tính hoa hồng bán lẻ toàn chuỗi theo tháng (sp_calculate_monthly_commission)
# Tham số trả về: List[CommissionOut] (danh sách hoa hồng sau khi chạy tính toán).
# ==============================================================================
@router.post("/commissions/calculate/{month}", response_model=List[CommissionOut], summary="Chạy tính hoa hồng và trả về kết quả theo tháng (Week 3.1)")
async def calculate_commissions_endpoint(
    month: str,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    await ensure_period_not_finalized(db, month)
    await db.execute(text("CALL sp_calculate_monthly_commission(:period)"), {"period": month})
    await db.commit()
    return await list_commissions(period=month, store_id=None, employee_id=None, current_user=current_user, db=db)


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Doanh số & Hoa hồng" — Cột "Hoa hồng" theo kỳ (SalesCommissionPage.tsx)
# Tham số trả về: List[CommissionOut] gồm: commission_id, sale_record_id, employee_id, employee_code, employee_name, salary_period, commission_rate, commission_amount, kpi_bonus_amount, notes, phone_revenue, laptop_revenue, accessory_revenue, total_revenue, kpi_achievement_rate, created_at.
# ==============================================================================
@router.get("/commissions", response_model=List[CommissionOut], summary="Danh sách hoa hồng bán lẻ toàn chuỗi theo tháng")
async def list_commissions(
    period: Optional[str] = Query("2026-09", description="Kỳ hoa hồng (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    employee_id: Optional[int] = Query(None, description="Lọc theo nhân viên"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    query = """
        SELECT c.*, e.full_name as employee_name, e.employee_code,
               es.phone_revenue, es.laptop_revenue, es.accessory_revenue, es.total_revenue, es.kpi_achievement_rate
        FROM commissions c
        JOIN employees e ON c.employee_id = e.employee_id
        JOIN employee_sales es ON c.sale_record_id = es.sale_record_id
        WHERE c.salary_period = :period
    """
    params = {"period": period}
    roles = current_user.get("roles", [])

    if "HR_MANAGER" in roles or "DIRECTOR" in roles:
        if store_id:
            query += " AND es.store_id = :store_id"
            params["store_id"] = store_id
        if employee_id:
            query += " AND c.employee_id = :emp_id"
            params["emp_id"] = employee_id
    elif "STORE_MANAGER" in roles:
        user_store_id = current_user.get("store_id")
        if not user_store_id:
            raise HTTPException(status_code=403, detail="Tài khoản chưa được gán cửa hàng")
        query += " AND es.store_id = :mgr_store_id"
        params["mgr_store_id"] = user_store_id
    else:
        query += " AND c.employee_id = :self_emp_id"
        params["self_emp_id"] = current_user.get("employee_id")

    query += " ORDER BY c.commission_amount DESC"
    res = await db.execute(text(query), params)
    return res.mappings().all()


# ===================================================================================
# 4. PROJECTS & PROJECT ALLOWANCES (PHÂN HỆ 7 - DỰ ÁN & PHỤ CẤP DỰ ÁN)
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý dự án" / "Dự án của tôi" (ProjectsPage.tsx)
# - 4 Thẻ KPI: "Dự án hoạt động", "Nhân sự dự án", "Quỹ phụ cấp tháng", "Tổng ngân sách" / "Dự án đang tham gia", "Phụ cấp dự án / tháng", "Vai trò trong dự án", "Trạng thái ghi nhận"
# - "Danh sách thành viên & phụ cấp" & "Định Mức Phụ Cấp Theo Vai Trò Nội Bộ"
# Tham số trả về: List[ProjectOut] gồm: project_id, project_code, project_name, description, start_date, end_date, status, budget, role_allowances, members.
# ==============================================================================
@router.get("/projects/list", response_model=List[ProjectOut], summary="Danh sách dự án và phụ cấp thành viên (Week 3.2 & Rubric III.3.1.7)")
async def list_projects_with_allowances(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Lấy danh sách tất cả các dự án kèm danh sách nhân viên tham gia và mức phụ cấp dự án project_allowance.
    """
    roles = current_user.get("roles", [])
    params = {}
    project_filter = ""
    member_filter = ""
    if not any(role in roles for role in ("HR_MANAGER", "DIRECTOR")):
        if "STORE_MANAGER" in roles:
            store_id = current_user.get("store_id")
            if not store_id:
                raise HTTPException(status_code=403, detail="Tài khoản chưa được gán cửa hàng")
            params["store_id"] = store_id
            project_filter = "WHERE EXISTS (SELECT 1 FROM project_members pm JOIN employees e ON e.employee_id = pm.employee_id WHERE pm.project_id = projects.project_id AND e.store_id = :store_id)"
            member_filter = "AND e.store_id = :store_id"
        else:
            employee_id = current_user.get("employee_id")
            if not employee_id:
                raise HTTPException(status_code=403, detail="Tài khoản chưa liên kết nhân viên")
            params["employee_id"] = employee_id
            project_filter = "WHERE EXISTS (SELECT 1 FROM project_members pm WHERE pm.project_id = projects.project_id AND pm.employee_id = :employee_id)"
            member_filter = "AND pm.employee_id = :employee_id"
    res_proj = await db.execute(text(f"SELECT * FROM projects {project_filter} ORDER BY project_id ASC"), params)
    projects = res_proj.mappings().all()
    result = []
    for p in projects:
        p_dict = dict(p)
        if not any(role in roles for role in ("HR_MANAGER", "DIRECTOR")):
            p_dict["budget"] = None
        # Lấy định mức phụ cấp vai trò của dự án
        res_roles = await db.execute(text("""
            SELECT pra.id, pra.project_id, pra.role_code, pr.role_name, pra.allowance_amount, pra.notes, pra.created_at, pra.updated_at
            FROM project_role_allowances pra
            JOIN project_roles pr ON pra.role_code = pr.role_code
            WHERE pra.project_id = :pid
            ORDER BY pr.display_order ASC, pra.id ASC
        """), {"pid": p["project_id"]})
        p_dict["role_allowances"] = res_roles.mappings().all()

        res_mem = await db.execute(text("""
            SELECT pm.project_member_id, pm.project_id, pm.employee_id, pm.project_role,
                   pm.project_allowance, pm.joined_date, pm.left_date, pm.is_active,
                   e.employee_code, e.full_name as employee_name, pos.position_name
            FROM project_members pm
            JOIN employees e ON pm.employee_id = e.employee_id
            JOIN positions pos ON e.position_id = pos.position_id
            WHERE pm.project_id = :pid
            """ + member_filter + """
            ORDER BY pm.project_member_id ASC
        """), {"pid": p["project_id"], **params})
        p_dict["members"] = res_mem.mappings().all()
        result.append(p_dict)
    return result


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý dự án" — Nút "Danh mục vai trò" -> Modal "Danh Mục Vai Trò Nội Bộ Dự Án" (ProjectsPage.tsx)
# Tham số trả về: List[ProjectRoleOut] gồm: role_code, role_name, description, display_order, is_active, created_at.
# ==============================================================================
@router.get("/projects/roles", response_model=List[ProjectRoleOut], summary="Danh mục các vai trò nội bộ dự án")
async def list_project_roles(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    res = await db.execute(text("SELECT role_code, role_name, description, display_order, is_active, created_at FROM project_roles WHERE is_active = TRUE ORDER BY display_order ASC, role_code ASC"))
    return res.mappings().all()


# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Danh Mục Vai Trò Nội Bộ Dự Án" — Nút "+ Thêm" (ProjectsPage.tsx)
# Tham số trả về: ProjectRoleOut gồm: role_code, role_name, description, display_order, is_active, created_at.
# ==============================================================================
@router.post("/projects/roles", response_model=ProjectRoleOut, summary="Tạo vai trò dự án mới (Admin / HR / Director)")
async def create_project_role(
    req: ProjectRoleCreate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    try:
        res = await db.execute(text("""
            INSERT INTO project_roles (role_code, role_name, description, display_order)
            VALUES (:code, :name, :desc, :disp)
            RETURNING role_code, role_name, description, display_order, is_active, created_at
        """), {"code": req.role_code.upper().strip(), "name": req.role_name.strip(), "desc": req.description, "disp": req.display_order or 1})
        row = res.mappings().first()
        await db.commit()
        return dict(row)
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=f"Lỗi tạo vai trò dự án: {str(e)}")


# ==============================================================================
# [Võ Hoàng Bảo | UI] Bảng "Định Mức Phụ Cấp Theo Vai Trò Nội Bộ" & Modal "Cấu Hình Định Mức Phụ Cấp Vai Trò" (ProjectsPage.tsx)
# Tham số trả về: List[ProjectRoleAllowanceOut] gồm: id, project_id, role_code, role_name, allowance_amount, notes, created_at, updated_at.
# ==============================================================================
@router.get("/projects/{project_id}/role-allowances", response_model=List[ProjectRoleAllowanceOut], summary="Xem định mức phụ cấp vai trò của dự án")
async def get_project_role_allowances(
    project_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    res = await db.execute(text("""
        SELECT pra.id, pra.project_id, pra.role_code, pr.role_name, pra.allowance_amount, pra.notes, pra.created_at, pra.updated_at
        FROM project_role_allowances pra
        JOIN project_roles pr ON pra.role_code = pr.role_code
        WHERE pra.project_id = :pid
        ORDER BY pr.display_order ASC, pra.id ASC
    """), {"pid": project_id})
    return res.mappings().all()


# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Thiết lập định mức" / "Chỉnh sửa định mức" -> Modal "Cấu Hình Định Mức Phụ Cấp Vai Trò" -> Nút "Lưu định mức" (ProjectsPage.tsx)
# Tham số trả về: ProjectRoleAllowanceOut gồm: id, project_id, role_code, role_name, allowance_amount, notes, created_at, updated_at.
# ==============================================================================
@router.post("/projects/{project_id}/role-allowances", response_model=ProjectRoleAllowanceOut, summary="Thiết lập/cập nhật định mức phụ cấp vai trò trong dự án")
async def set_project_role_allowance(
    project_id: int,
    req: ProjectRoleAllowanceCreate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    try:
        res = await db.execute(text("""
            INSERT INTO project_role_allowances (project_id, role_code, allowance_amount, notes, updated_at)
            VALUES (:pid, :role, :amount, :notes, CURRENT_TIMESTAMP)
            ON CONFLICT (project_id, role_code) DO UPDATE SET
                allowance_amount = EXCLUDED.allowance_amount,
                notes = EXCLUDED.notes,
                updated_at = CURRENT_TIMESTAMP
            RETURNING id, project_id, role_code, allowance_amount, notes, created_at, updated_at
        """), {"pid": project_id, "role": req.role_code, "amount": req.allowance_amount, "notes": req.notes})
        row = res.mappings().first()
        await db.commit()
        
        role_res = await db.execute(text("SELECT role_name FROM project_roles WHERE role_code = :rc"), {"rc": req.role_code})
        r_name = role_res.scalar()
        res_dict = dict(row)
        res_dict["role_name"] = r_name
        return res_dict
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=f"Lỗi thiết lập định mức vai trò: {str(e)}")


# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Tạo dự án mới" -> Modal "Tạo Dự Án Mới" -> Nút "Tạo dự án" (ProjectsPage.tsx)
# Tham số trả về: dict gồm: message, project (dict thông tin dự án vừa tạo).
# ==============================================================================
@router.post("/projects", summary="Tạo dự án mới (Admin / HR / Director)")
async def create_project(
    req: ProjectCreate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    try:
        res = await db.execute(text("""
            INSERT INTO projects (project_code, project_name, description, start_date, end_date, status, budget)
            VALUES (:code, :name, :desc, :s_date, :e_date, :status, :budget)
            RETURNING *
        """), {
            "code": req.project_code, "name": req.project_name, "desc": req.description,
            "s_date": req.start_date, "e_date": req.end_date, "status": req.status or "IN_PROGRESS",
            "budget": req.budget or 0
        })
        row = res.mappings().first()
        await db.commit()
        return {"message": "Tạo dự án thành công!", "project": dict(row)}
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=f"Lỗi tạo dự án: {str(e)}")


# ==============================================================================
# [Võ Hoàng Bảo | UI] Menu "Tùy chọn thao tác" -> "Chỉnh sửa thành viên" -> Modal "Chỉnh Sửa Thành Viên Dự Án" -> Nút "Lưu thay đổi" & thao tác "Kết thúc tham gia" (ProjectsPage.tsx)
# Tham số trả về: dict gồm: message, member (dict thông tin thành viên dự án sau cập nhật).
# ==============================================================================
@router.put("/projects/members/{member_id}", summary="Cập nhật phụ cấp, vai trò hoặc thời gian tham gia thành viên dự án")
async def update_project_member(
    member_id: int,
    req: ProjectMemberUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    cur_res = await db.execute(
        text("SELECT project_member_id, joined_date, left_date FROM project_members WHERE project_member_id = :mid"),
        {"mid": member_id},
    )
    existing = cur_res.mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Không tìm thấy thành viên dự án")

    eff_joined = req.joined_date if req.joined_date is not None else existing["joined_date"]
    eff_left = None if req.clear_left_date else (req.left_date if req.left_date is not None else existing["left_date"])
    if eff_left is not None and eff_joined is not None and eff_left < eff_joined:
        raise HTTPException(status_code=400, detail="Ngày rời dự án không được nhỏ hơn ngày tham gia")

    if req.project_allowance is not None and req.project_allowance < 0:
        raise HTTPException(status_code=400, detail="Mức phụ cấp dự án không được nhỏ hơn 0")

    updates = []
    params: Dict[str, Any] = {"mid": member_id}
    if req.project_role is not None:
        updates.append("project_role = :role")
        params["role"] = req.project_role
    if req.project_allowance is not None:
        updates.append("project_allowance = :allowance")
        params["allowance"] = req.project_allowance
    if req.joined_date is not None:
        updates.append("joined_date = :j_date")
        params["j_date"] = req.joined_date
    if req.clear_left_date:
        updates.append("left_date = NULL")
    elif req.left_date is not None:
        updates.append("left_date = :l_date")
        params["l_date"] = req.left_date
    if req.is_active is not None:
        updates.append("is_active = :active")
        params["active"] = req.is_active

    if not updates:
        raise HTTPException(status_code=400, detail="Không có thông tin cần cập nhật")

    query = f"UPDATE project_members SET {', '.join(updates)} WHERE project_member_id = :mid RETURNING *"
    res = await db.execute(text(query), params)
    row = res.mappings().first()
    await db.commit()
    return {"message": "Cập nhật thành viên dự án thành công!", "member": dict(row)}


# ==============================================================================
# [Võ Hoàng Bảo | UI] Menu "Tùy chọn thao tác" -> "Gỡ khỏi dự án" (ProjectsPage.tsx)
# Tham số trả về: dict gồm: message.
# ==============================================================================
@router.delete("/projects/members/{member_id}", summary="Xóa thành viên khỏi dự án")
async def remove_project_member(
    member_id: int,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    res = await db.execute(text("DELETE FROM project_members WHERE project_member_id = :mid RETURNING project_member_id"), {"mid": member_id})
    row = res.first()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi")
    await db.commit()
    return {"message": f"Đã xóa thành viên #{member_id} khỏi dự án!"}


# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Chỉnh sửa dự án" ("Chỉnh sửa tên, thời gian, ngân sách và trạng thái dự án") -> Modal "Chỉnh Sửa Dự Án" -> Nút "Lưu thay đổi" (ProjectsPage.tsx)
# Tham số trả về: dict gồm: message, project (dict bản ghi dự án sau cập nhật: project_id, project_code, project_name, description, start_date, end_date, status, budget, ...).
# ==============================================================================
@router.put("/projects/{project_id}", summary="Cập nhật thông tin dự án (Admin / HR / Director)")
async def update_project(
    project_id: int,
    req: ProjectUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    cur_res = await db.execute(
        text("SELECT project_id, start_date, end_date FROM projects WHERE project_id = :pid"),
        {"pid": project_id},
    )
    existing = cur_res.mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án")

    eff_start = req.start_date if req.start_date is not None else existing["start_date"]
    eff_end = None if req.clear_end_date else (req.end_date if req.end_date is not None else existing["end_date"])
    if eff_end is not None and eff_start is not None and eff_end < eff_start:
        raise HTTPException(status_code=400, detail="Ngày kết thúc dự án không được nhỏ hơn ngày bắt đầu")

    allowed_statuses = {"PLANNING", "IN_PROGRESS", "ACTIVE", "COMPLETED", "CANCELLED"}
    if req.status is not None and req.status not in allowed_statuses:
        raise HTTPException(status_code=400, detail=f"Trạng thái dự án không hợp lệ: {req.status}")

    updates = []
    params: Dict[str, Any] = {"pid": project_id}
    if req.project_name is not None:
        updates.append("project_name = :p_name")
        params["p_name"] = req.project_name.strip()
    if req.description is not None:
        updates.append("description = :p_desc")
        params["p_desc"] = req.description
    if req.start_date is not None:
        updates.append("start_date = :s_date")
        params["s_date"] = req.start_date
    if req.clear_end_date:
        updates.append("end_date = NULL")
    elif req.end_date is not None:
        updates.append("end_date = :e_date")
        params["e_date"] = req.end_date
    if req.status is not None:
        updates.append("status = :status")
        params["status"] = req.status
    if req.budget is not None:
        if req.budget < 0:
            raise HTTPException(status_code=400, detail="Ngân sách dự án không được nhỏ hơn 0")
        updates.append("budget = :budget")
        params["budget"] = req.budget

    if not updates:
        raise HTTPException(status_code=400, detail="Không có thông tin cần cập nhật")

    query = f"UPDATE projects SET {', '.join(updates)} WHERE project_id = :pid RETURNING *"
    res = await db.execute(text(query), params)
    row = res.mappings().first()
    await db.commit()
    return {"message": "Cập nhật dự án thành công!", "project": dict(row)}


# ==============================================================================
# [Võ Hoàng Bảo | UI] Xóa dự án trên trang "Quản lý dự án" (ProjectsPage.tsx)
# Tham số trả về: dict gồm: message.
# ==============================================================================
@router.delete("/projects/{project_id}", summary="Xóa dự án (Admin / Director)")
async def delete_project(
    project_id: int,
    current_user: dict = Depends(require_roles(["DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    res = await db.execute(text("DELETE FROM projects WHERE project_id = :pid RETURNING project_id"), {"pid": project_id})
    row = res.first()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án")
    await db.commit()
    return {"message": f"Đã xóa dự án #{project_id} thành công!"}


# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Thêm thành viên" -> Modal "Thêm Nhân Sự Vào Dự Án" ("Chọn nhân sự tham gia", "Ngày bắt đầu tham gia") -> Nút "Xác nhận thêm" (ProjectsPage.tsx)
# Tham số trả về: dict gồm: message, member (dict thông tin thành viên vừa gán vào dự án).
# ==============================================================================
@router.post("/projects/{project_id}/members", summary="Gán nhân viên vào dự án kèm phụ cấp dự án hàng tháng")
async def add_project_member(
    project_id: int,
    req: ProjectMemberCreate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Thêm nhân viên vào dự án. Nếu project_allowance không truyền (hoặc <= 0),
    hệ thống tự động tra cứu mức phụ cấp định mức từ project_role_allowances theo vai trò.
    """
    try:
        final_allowance = req.project_allowance
        if final_allowance is None or final_allowance <= 0:
            allowance_query = await db.execute(text("""
                SELECT allowance_amount FROM project_role_allowances
                WHERE project_id = :pid AND role_code = :role
            """), {"pid": project_id, "role": req.project_role or "MEMBER"})
            role_amount = allowance_query.scalar()
            if role_amount is not None:
                final_allowance = float(role_amount)
            else:
                final_allowance = 0.0

        res = await db.execute(text("""
            INSERT INTO project_members (project_id, employee_id, project_role, project_allowance, joined_date, left_date, is_active)
            VALUES (:pid, :eid, :role, :allowance, :j_date, :l_date, :active)
            ON CONFLICT (project_id, employee_id)
            DO UPDATE SET project_role = EXCLUDED.project_role,
                          project_allowance = EXCLUDED.project_allowance,
                          is_active = EXCLUDED.is_active,
                          left_date = EXCLUDED.left_date
            RETURNING *
        """), {
            "pid": project_id, "eid": req.employee_id, "role": req.project_role or "MEMBER",
            "allowance": final_allowance, "j_date": req.joined_date,
            "l_date": req.left_date, "active": req.is_active if req.is_active is not None else True
        })
        row = res.mappings().first()
        await db.commit()
        return {"message": "Gán thành viên vào dự án thành công!", "member": dict(row)}
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=f"Lỗi gán thành viên dự án: {str(e)}")


# ===================================================================================
# 4.1. SALARY POLICY SETTINGS & PERIOD BONUSES (QUẢN TRỊ QUY CHẾ LƯƠNG & THƯỞNG LỄ/TẾT)
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Quy chế & Cài đặt lương" / "Quy chế lương" -> Modal "Quy Chế Tính Lương & Tham Số Doanh Nghiệp" — Tab "Tham số quy chế" (PayrollRegulationDialog.tsx)
# - Bộ lọc: "Tất cả", "Phụ cấp & Thâm niên", "Bảo hiểm", "Công & Ca", "Giảm trừ & Phạt"
# Tham số trả về: List[PayrollPolicySettingOut] gồm: setting_id, setting_key, setting_name, setting_group, numeric_value, unit, description, is_active, updated_at.
# ==============================================================================
@router.get("/policies/settings", response_model=List[PayrollPolicySettingOut], summary="Danh sách cấu hình quy chế lương doanh nghiệp")
async def list_payroll_policy_settings(
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    res = await db.execute(text("""
        SELECT setting_id, setting_key, setting_name, setting_group, numeric_value, unit, description, is_active, updated_at
        FROM payroll_policy_settings
        ORDER BY setting_group ASC, setting_id ASC
    """))
    return res.mappings().all()


# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Quy Chế Tính Lương & Tham Số Doanh Nghiệp" — Lưu chỉnh sửa tham số trong Tab "Tham số quy chế" (PayrollRegulationDialog.tsx)
# Tham số trả về: PayrollPolicySettingOut gồm: setting_id, setting_key, setting_name, setting_group, numeric_value, unit, description, is_active, updated_at.
# ==============================================================================
@router.put("/policies/settings/{setting_key}", response_model=PayrollPolicySettingOut, summary="Cập nhật tham số quy chế lương (Phạt trễ, cơm xe, ngày công...)")
async def update_payroll_policy_setting(
    setting_key: str,
    req: PayrollPolicySettingUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    setting_res = await db.execute(text("SELECT * FROM payroll_policy_settings WHERE setting_key = :key"), {"key": setting_key})
    current_setting = setting_res.mappings().first()
    if not current_setting:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy tham số cài đặt '{setting_key}'")

    old_val = float(current_setting["numeric_value"])
    desc_to_set = req.description if req.description is not None else current_setting["description"]

    val_to_set = float(req.numeric_value)
    if not math.isfinite(val_to_set) or val_to_set < 0:
        raise HTTPException(
            status_code=422,
            detail="Giá trị tham số phải là số không âm hợp lệ.",
        )

    if current_setting["unit"] == "TY_LE":
        if val_to_set > 1.0:
            raise HTTPException(
                status_code=422,
                detail="Tỷ lệ phần trăm phải nằm trong khoảng từ 0% đến 100% (giá trị hệ số từ 0 đến 1).",
            )
        val_to_set = round(val_to_set, 4)
    elif current_setting["setting_key"] == "MATERNITY_DEFAULT_PAYOUT_MODE":
        if int(val_to_set) not in (1, 2):
            raise HTTPException(
                status_code=422,
                detail="Hình thức chi trả thai sản mặc định chỉ nhận giá trị 1 (Công ty tạm ứng/chi hộ) hoặc 2 (BHXH chi trả trực tiếp).",
            )
        val_to_set = float(int(val_to_set))
    elif current_setting["setting_key"] == "MATERNITY_COMPANY_TOPUP_MODE":
        if int(val_to_set) not in (0, 1, 2, 3):
            raise HTTPException(
                status_code=422,
                detail="Chế độ hỗ trợ thêm thai sản chỉ nhận giá trị 0 (Không), 1 (GAP_FILL), 2 (% Lương HĐ), hoặc 3 (Số tiền cố định).",
            )
        val_to_set = float(int(val_to_set))
    elif current_setting["setting_key"] == "INSURANCE_EXEMPT_WORKING_DAYS":
        if val_to_set < 1 or val_to_set > 31:
            raise HTTPException(
                status_code=422,
                detail="Ngưỡng ngày nghỉ miễn đóng BHXH phải nằm trong khoảng từ 1 đến 31 ngày.",
            )

    res = await db.execute(text("""
        UPDATE payroll_policy_settings
        SET numeric_value = :val, description = :desc, updated_at = CURRENT_TIMESTAMP, updated_by = :uid
        WHERE setting_key = :key
        RETURNING setting_id, setting_key, setting_name, setting_group, numeric_value, unit, description, is_active, updated_at
    """), {"val": val_to_set, "desc": desc_to_set, "uid": current_user["user_id"], "key": setting_key})
    row = res.mappings().first()

    import json
    await db.execute(text("""
        INSERT INTO audit_logs (user_id, action, entity_name, entity_id, old_values, new_values, ip_address)
        VALUES (:uid, 'UPDATE_PAYROLL_POLICY', 'payroll_policy_settings', :eid, CAST(:old AS jsonb), CAST(:new AS jsonb), :client_ip)
    """).bindparams(client_ip=client_ip_var.get()), {
        "uid": current_user["user_id"],
        "eid": setting_key,
        "old": json.dumps({"numeric_value": old_val, "description": current_setting["description"]}),
        "new": json.dumps({"numeric_value": val_to_set, "description": desc_to_set})
    })

    # Tự động tính lại các kỳ lương nháp để phiếu lương nháp lập tức cập nhật chỉ số mới
    draft_periods_res = await db.execute(text("""
        SELECT DISTINCT salary_period FROM payrolls WHERE payment_status IN ('DRAFT', 'NEEDS_RECALCULATION')
    """))
    draft_periods = [r[0] for r in draft_periods_res.fetchall()]
    _, hr_id = payroll_actor(current_user)
    for dp in draft_periods:
        try:
            async with db.begin_nested():
                await execute_payroll_calculation(db, dp, hr_id)
        except Exception as e:
            logger.warning("Bỏ qua tự tính lại kỳ %s: %s", dp, getattr(e, "detail", e))

    await db.commit()
    return dict(row)




# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Quy Chế Tính Lương & Tham Số Doanh Nghiệp" — Mục "Định Mức Phụ Cấp Chức Vụ & Hệ Số Chức Vụ Theo Vị Trí Công Việc" / Nhóm "Phụ cấp chức vụ" (PayrollRegulationDialog.tsx)
# Tham số trả về: List[PositionAllowanceOut] gồm: position_id, position_name, position_allowance, position_coefficient.
# ==============================================================================
@router.get("/policies/position-allowances", response_model=List[PositionAllowanceOut], summary="Danh sách định mức phụ cấp chức vụ theo vị trí công việc")
async def list_position_allowances(
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    res = await db.execute(text("""
        SELECT position_id, position_name, position_allowance, position_coefficient
        FROM positions
        ORDER BY position_id ASC
    """))
    return res.mappings().all()


# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Quy Chế Tính Lương & Tham Số Doanh Nghiệp" — Lưu chỉnh sửa "Định Mức Phụ Cấp Chức Vụ & Hệ Số Chức Vụ Theo Vị Trí Công Việc" (PayrollRegulationDialog.tsx)
# Tham số trả về: PositionAllowanceOut gồm: position_id, position_name, position_allowance, position_coefficient.
# ==============================================================================
@router.put("/policies/position-allowances/{position_id}", response_model=PositionAllowanceOut, summary="Cập nhật định mức phụ cấp chức vụ")
async def update_position_allowance(
    position_id: int,
    req: PositionAllowanceUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    pos_res = await db.execute(text("SELECT * FROM positions WHERE position_id = :pid"), {"pid": position_id})
    current_pos = pos_res.mappings().first()
    if not current_pos:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy chức vụ ID {position_id}")

    old_allowance = float(current_pos["position_allowance"] or 0)
    old_coef = float(current_pos["position_coefficient"] or 1.0)
    new_coef = req.position_coefficient if req.position_coefficient is not None else old_coef

    res = await db.execute(text("""
        UPDATE positions
        SET position_allowance = :allowance, position_coefficient = :coef
        WHERE position_id = :pid
        RETURNING position_id, position_name, position_allowance, position_coefficient
    """), {"allowance": req.position_allowance, "coef": new_coef, "pid": position_id})
    updated_row = res.mappings().first()

    import json
    await db.execute(text("""
        INSERT INTO audit_logs (user_id, action, entity_name, entity_id, old_values, new_values, ip_address)
        VALUES (:uid, 'UPDATE_POSITION_ALLOWANCE', 'positions', :eid, CAST(:old AS jsonb), CAST(:new AS jsonb), :client_ip)
    """).bindparams(client_ip=client_ip_var.get()), {
        "uid": current_user["user_id"],
        "eid": str(position_id),
        "old": json.dumps({"position_allowance": old_allowance, "position_coefficient": old_coef}),
        "new": json.dumps({"position_allowance": req.position_allowance, "position_coefficient": new_coef})
    })

    # Tự động tính toán lại các kỳ lương nháp để phiếu lương nháp lập tức cập nhật phụ cấp chức vụ mới
    draft_periods_res = await db.execute(text("""
        SELECT DISTINCT salary_period FROM payrolls WHERE payment_status IN ('DRAFT', 'NEEDS_RECALCULATION')
    """))
    draft_periods = [r[0] for r in draft_periods_res.fetchall()]
    _, hr_id = payroll_actor(current_user)
    for dp in draft_periods:
        try:
            async with db.begin_nested():
                await execute_payroll_calculation(db, dp, hr_id)
        except Exception as e:
            logger.warning("Bỏ qua tự tính lại kỳ %s: %s", dp, getattr(e, "detail", e))

    await db.commit()
    return dict(updated_row)

# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Quy Chế Tính Lương & Tham Số Doanh Nghiệp" — Tab "Thưởng theo kỳ" (PayrollRegulationDialog.tsx)
# Tham số trả về: List[PayrollPeriodBonusOut] gồm: bonus_id, salary_period, bonus_code, bonus_name, calculation_type, base_amount, applies_to, is_recurring, is_active, created_at, updated_at.
# ==============================================================================
@router.get("/policies/period-bonuses", response_model=List[PayrollPeriodBonusOut], summary="Danh sách các khoản thưởng Lễ, Tết & Sự kiện theo kỳ")
async def list_payroll_period_bonuses(
    period: Optional[str] = Query(None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    filter_sql = "WHERE salary_period = :period" if period else ""
    params = {"period": period} if period else {}
    res = await db.execute(text(f"""
        SELECT bonus_id, salary_period, bonus_code, bonus_name, calculation_type, base_amount, applies_to, is_recurring, is_active, created_at, updated_at
        FROM payroll_period_bonuses
        {filter_sql}
        ORDER BY salary_period DESC, bonus_id ASC
    """), params)
    return res.mappings().all()


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Thưởng theo kỳ" — Nút "Thêm khoản thưởng kỳ" -> Modal "Thiết Lập Thưởng Kỳ Mới" (PayrollRegulationDialog.tsx)
# Tham số trả về: PayrollPeriodBonusOut (khoản thưởng kỳ vừa tạo).
# ==============================================================================
@router.post("/policies/period-bonuses", response_model=PayrollPeriodBonusOut, summary="Thiết lập khoản thưởng Tết / Lễ cho kỳ lương")
async def create_payroll_period_bonus(
    req: PayrollPeriodBonusCreate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    try:
        res = await db.execute(text("""
            INSERT INTO payroll_period_bonuses (salary_period, bonus_code, bonus_name, calculation_type, base_amount, applies_to, is_recurring, created_by)
            VALUES (:period, :code, :name, :ctype, :base, :applies, :recurring, :uid)
            ON CONFLICT (salary_period, bonus_code) DO UPDATE SET
                bonus_name = EXCLUDED.bonus_name,
                calculation_type = EXCLUDED.calculation_type,
                base_amount = EXCLUDED.base_amount,
                applies_to = EXCLUDED.applies_to,
                is_recurring = EXCLUDED.is_recurring,
                is_active = TRUE,
                updated_at = CURRENT_TIMESTAMP
            RETURNING bonus_id, salary_period, bonus_code, bonus_name, calculation_type, base_amount, applies_to, is_recurring, is_active, created_at, updated_at
        """), {
            "period": req.salary_period, "code": req.bonus_code.upper().strip(), "name": req.bonus_name.strip(),
            "ctype": req.calculation_type, "base": req.base_amount, "applies": req.applies_to or "ALL",
            "recurring": req.is_recurring or False,
            "uid": current_user["user_id"]
        })
        row = res.mappings().first()
        await db.commit()
        return dict(row)
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=f"Lỗi tạo khoản thưởng kỳ: {str(e)}")


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Thưởng theo kỳ" -> Modal "Chỉnh Sửa Khoản Thưởng Kỳ" (PayrollRegulationDialog.tsx)
# Tham số trả về: PayrollPeriodBonusOut (khoản thưởng kỳ sau cập nhật).
# ==============================================================================
@router.put("/policies/period-bonuses/{bonus_id}", response_model=PayrollPeriodBonusOut, summary="Cập nhật khoản thưởng kỳ")
async def update_payroll_period_bonus(
    bonus_id: int,
    req: PayrollPeriodBonusUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    updates = []
    params = {"bid": bonus_id}
    if req.bonus_name is not None:
        updates.append("bonus_name = :b_name")
        params["b_name"] = req.bonus_name.strip()
    if req.calculation_type is not None:
        updates.append("calculation_type = :ctype")
        params["ctype"] = req.calculation_type
    if req.base_amount is not None:
        updates.append("base_amount = :base")
        params["base"] = req.base_amount
    if req.applies_to is not None:
        updates.append("applies_to = :applies")
        params["applies"] = req.applies_to
    if req.is_recurring is not None:
        updates.append("is_recurring = :recurring")
        params["recurring"] = req.is_recurring
    if req.is_active is not None:
        updates.append("is_active = :active")
        params["active"] = req.is_active

    if not updates:
        raise HTTPException(status_code=400, detail="Không có thông tin cần cập nhật")

    updates.append("updated_at = CURRENT_TIMESTAMP")
    res = await db.execute(text(f"""
        UPDATE payroll_period_bonuses SET {', '.join(updates)}
        WHERE bonus_id = :bid
        RETURNING bonus_id, salary_period, bonus_code, bonus_name, calculation_type, base_amount, applies_to, is_recurring, is_active, created_at, updated_at
    """), params)
    row = res.mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy khoản thưởng kỳ")
    await db.commit()
    return dict(row)


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Thưởng theo kỳ" — Xóa khoản thưởng kỳ (PayrollRegulationDialog.tsx)
# Tham số trả về: dict gồm: message.
# ==============================================================================
@router.delete("/policies/period-bonuses/{bonus_id}", summary="Xóa khoản thưởng kỳ")
async def delete_payroll_period_bonus(
    bonus_id: int,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    res = await db.execute(text("DELETE FROM payroll_period_bonuses WHERE bonus_id = :bid RETURNING bonus_id"), {"bid": bonus_id})
    row = res.first()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi")
    await db.commit()
    return {"message": f"Đã xóa khoản thưởng #{bonus_id} thành công!"}



# ===================================================================================
# 4.2. PUBLIC HOLIDAYS & FLEXIBLE STANDARD WORKING DAYS
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" (hiển thị công chuẩn kỳ) & Modal "Quy Chế Tính Lương & Tham Số Doanh Nghiệp" — Tab "Lịch Lễ, Tết & Công chuẩn" (PayrollPage.tsx, PayrollRegulationDialog.tsx)
# Tham số trả về: PayrollPeriodWorkingDaysOut gồm: salary_period, calendar_days, sundays_count, holidays_count, auto_standard_days, manual_standard_days, locked_standard_days, applied_standard_days, is_manual_override, is_locked, reason, updated_at, is_sync_needed, draft_standard_days.
# ==============================================================================
@router.get("/working-days/{period}", response_model=PayrollPeriodWorkingDaysOut, summary="Lấy chi tiết ngày công chuẩn của kỳ lương")
async def get_payroll_period_working_days(
    period: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    if not re.match(r"^[0-9]{4}-(0[1-9]|1[0-2])$", period):
        raise HTTPException(status_code=400, detail="Định dạng kỳ lương không hợp lệ (yêu cầu YYYY-MM)")

    query = text("""
        SELECT 
            v.salary_period,
            v.calendar_days,
            v.sundays_count,
            v.holidays_count,
            v.auto_standard_days,
            v.manual_standard_days,
            v.locked_standard_days,
            v.applied_standard_days,
            v.is_manual_override,
            v.is_locked,
            v.reason,
            v.updated_at,
            p_stat.draft_standard_days,
            (p_stat.draft_standard_days IS NOT NULL AND p_stat.draft_standard_days <> v.applied_standard_days) AS is_sync_needed
        FROM public.v_payroll_period_working_days v
        LEFT JOIN (
            SELECT salary_period, MIN(standard_working_days) AS draft_standard_days
            FROM public.payrolls
            WHERE payment_status IN ('DRAFT', 'NEEDS_RECALCULATION')
            GROUP BY salary_period
        ) p_stat ON v.salary_period = p_stat.salary_period
        WHERE v.salary_period = :period;
    """)
    res = await db.execute(query, {"period": period})
    row = res.mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy dữ liệu ngày công cho kỳ lương {period}")
    return dict(row)


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Lịch Lễ, Tết & Công chuẩn" — Nút "Lưu công chuẩn kỳ này" (PayrollRegulationDialog.tsx)
# Tham số trả về: PayrollPeriodWorkingDaysOut (trạng thái ngày công chuẩn sau khi ghi đè thủ công).
# ==============================================================================
@router.post("/working-days/{period}", response_model=PayrollPeriodWorkingDaysOut, summary="Ghi đè ngày công chuẩn thủ công cho kỳ lương")
async def override_payroll_period_working_days(
    period: str,
    req: PayrollPeriodOverrideCreate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    if not re.match(r"^[0-9]{4}-(0[1-9]|1[0-2])$", period):
        raise HTTPException(status_code=400, detail="Định dạng kỳ lương không hợp lệ (yêu cầu YYYY-MM)")

    await lock_payroll_period(db, period)
    # 1. Kiểm tra khóa kỳ lương
    closed = (await db.execute(text("""
        SELECT 1 FROM public.payrolls 
        WHERE salary_period = :period AND payment_status IN ('CONFIRMED', 'PAID')
        LIMIT 1
    """), {"period": period})).first()
    if closed:
        raise HTTPException(status_code=409, detail=f"Kỳ lương {period} đã chốt hoặc thanh toán. Không thể can thiệp ghi đè ngày công chuẩn vào kỳ này!")

    # 2. Lưu vào payroll_period_overrides
    await db.execute(text("""
        INSERT INTO public.payroll_period_overrides (salary_period, override_working_days, reason, updated_by, updated_at)
        VALUES (:period, :days, :reason, :uid, CURRENT_TIMESTAMP)
        ON CONFLICT (salary_period) DO UPDATE SET
            override_working_days = EXCLUDED.override_working_days,
            reason = EXCLUDED.reason,
            updated_by = EXCLUDED.updated_by,
            updated_at = CURRENT_TIMESTAMP;
    """), {
        "period": period,
        "days": req.override_working_days,
        "reason": req.reason,
        "uid": current_user["user_id"]
    })

    # 3. Đánh dấu phiếu DRAFT của kỳ cần tính lại & ghi audit log
    await mark_draft_payrolls_need_recalc(db, period)
    await db.execute(text("""
        INSERT INTO public.audit_logs (user_id, action, entity_name, entity_id, new_values)
        VALUES (:uid, 'OVERRIDE_STANDARD_WORKING_DAYS', 'payroll_period_overrides', :eid, CAST(:new AS jsonb))
    """), {
        "uid": current_user["user_id"],
        "eid": period,
        "new": json.dumps({"override_working_days": req.override_working_days, "reason": req.reason})
    })

    await db.commit()
    return await get_payroll_period_working_days(period=period, current_user=current_user, db=db)


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Lịch Lễ, Tết & Công chuẩn" — Nút "Đặt lại tự động" (PayrollRegulationDialog.tsx)
# Tham số trả về: PayrollPeriodWorkingDaysOut (trạng thái ngày công chuẩn sau khi đưa về tự động theo lịch).
# ==============================================================================
@router.delete("/working-days/{period}", response_model=PayrollPeriodWorkingDaysOut, summary="Hủy ghi đè thủ công, đưa về tự động tính theo lịch")
async def reset_payroll_period_working_days(
    period: str,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    if not re.match(r"^[0-9]{4}-(0[1-9]|1[0-2])$", period):
        raise HTTPException(status_code=400, detail="Định dạng kỳ lương không hợp lệ (yêu cầu YYYY-MM)")

    await lock_payroll_period(db, period)
    # 1. Kiểm tra khóa kỳ lương
    closed = (await db.execute(text("""
        SELECT 1 FROM public.payrolls 
        WHERE salary_period = :period AND payment_status IN ('CONFIRMED', 'PAID')
        LIMIT 1
    """), {"period": period})).first()
    if closed:
        raise HTTPException(status_code=409, detail=f"Kỳ lương {period} đã chốt hoặc thanh toán. Không thể sửa hoặc xóa ghi đè công chuẩn!")

    # 2. Xóa khỏi payroll_period_overrides
    await db.execute(text("DELETE FROM public.payroll_period_overrides WHERE salary_period = :period"), {"period": period})

    # 3. Đánh dấu phiếu DRAFT của kỳ cần tính lại & ghi audit log
    await mark_draft_payrolls_need_recalc(db, period)
    await db.execute(text("""
        INSERT INTO public.audit_logs (user_id, action, entity_name, entity_id, new_values)
        VALUES (:uid, 'RESET_STANDARD_WORKING_DAYS', 'payroll_period_overrides', :eid, CAST(:new AS jsonb))
    """), {
        "uid": current_user["user_id"],
        "eid": period,
        "new": json.dumps({"action": "reset_to_auto"})
    })

    await db.commit()
    return await get_payroll_period_working_days(period=period, current_user=current_user, db=db)


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Lịch Lễ, Tết & Công chuẩn" (PayrollRegulationDialog.tsx), tooltip ngày Lễ trên "Quản lý bảng lương" (PayrollPage.tsx), "Thu nhập & hợp đồng của tôi" (MyPayslipPage.tsx) & "Quản lý nghỉ phép" (LeaveRequestsPage.tsx)
# Tham số trả về: List[PublicHolidayOut] gồm: holiday_id, holiday_date, holiday_name, notes, created_by, created_at.
# ==============================================================================
@router.get("/holidays", response_model=List[PublicHolidayOut], summary="Danh sách ngày nghỉ Lễ, Tết & Nghỉ bù theo năm")
async def list_public_holidays(
    year: Optional[int] = Query(None, ge=2020, le=2040, description="Năm cần lấy danh sách ngày lễ"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    filter_sql = "WHERE EXTRACT(YEAR FROM holiday_date) = :year" if year else ""
    params = {"year": year} if year else {}
    res = await db.execute(text(f"""
        SELECT holiday_id, holiday_date, holiday_name, notes, created_by, created_at
        FROM public.public_holidays
        {filter_sql}
        ORDER BY holiday_date ASC
    """), params)
    return res.mappings().all()


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Lịch Lễ, Tết & Công chuẩn" — Nút "Thêm ngày nghỉ" -> Modal "Thêm Ngày Nghỉ Lễ/Tết Mới" (PayrollRegulationDialog.tsx)
# Tham số trả về: PublicHolidayOut (kèm warning và adjusted_leaves_count nếu có đơn nghỉ giao cắt được tự điều chỉnh).
# ==============================================================================
@router.post("/holidays", response_model=PublicHolidayOut, summary="Thêm mới ngày nghỉ Lễ, Tết / Nghỉ bù")
async def create_public_holiday(
    req: PublicHolidayCreate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    h_period = req.holiday_date.strftime("%Y-%m")
    await lock_payroll_period(db, h_period)
    closed = (await db.execute(text("""
        SELECT 1 FROM public.payrolls 
        WHERE salary_period = :period AND payment_status IN ('CONFIRMED', 'PAID')
        LIMIT 1
    """), {"period": h_period})).first()
    if closed:
        raise HTTPException(status_code=409, detail=f"Kỳ lương {h_period} đã chốt hoặc thanh toán. Không thể thêm hoặc chuyển ngày lễ vào kỳ này!")

    # Check duplicate
    existing = (await db.execute(text("SELECT holiday_id FROM public.public_holidays WHERE holiday_date = :hdate"), {"hdate": req.holiday_date})).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Ngày {req.holiday_date.strftime('%d/%m/%Y')} đã tồn tại trong danh mục ngày lễ!")

    res = await db.execute(text("""
        INSERT INTO public.public_holidays (holiday_date, holiday_name, notes, created_by)
        VALUES (:hdate, :hname, :notes, :uid)
        RETURNING holiday_id, holiday_date, holiday_name, notes, created_by, created_at
    """), {
        "hdate": req.holiday_date,
        "hname": req.holiday_name.strip(),
        "notes": req.notes.strip() if req.notes else None,
        "uid": current_user["user_id"]
    })
    row = dict(res.mappings().first())

    # Hướng A: hoàn lại số dư phép cho đơn trùng + dọn dòng attendances nghỉ phép + gắn cờ tính lại lương
    adjusted_leaves, warning_msg = await reconcile_leaves_for_added_holiday(
        db, req.holiday_date, req.holiday_name.strip(), current_user["user_id"]
    )
    await mark_draft_payrolls_need_recalc(db, h_period)

    await db.execute(text("""
        INSERT INTO public.audit_logs (user_id, action, entity_name, entity_id, new_values)
        VALUES (:uid, 'CREATE_PUBLIC_HOLIDAY', 'public_holidays', :eid, CAST(:new AS jsonb))
    """), {
        "uid": current_user["user_id"],
        "eid": str(row["holiday_id"]),
        "new": json.dumps({"holiday_date": str(req.holiday_date), "holiday_name": req.holiday_name})
    })

    await db.commit()
    row["warning"] = warning_msg
    row["adjusted_leaves_count"] = adjusted_leaves
    return row


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Lịch Lễ, Tết & Công chuẩn" -> Modal "Chỉnh Sửa Ngày Nghỉ Lễ/Tết" (PayrollRegulationDialog.tsx)
# Tham số trả về: PublicHolidayOut (kèm warning và adjusted_leaves_count).
# ==============================================================================
@router.put("/holidays/{holiday_id}", response_model=PublicHolidayOut, summary="Cập nhật ngày nghỉ Lễ, Tết (Kiểm tra kép Dual-Period Check)")
async def update_public_holiday(
    holiday_id: int,
    req: PublicHolidayUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    current = (await db.execute(text("""
        SELECT holiday_id, holiday_date, holiday_name, notes, created_by, created_at
        FROM public.public_holidays
        WHERE holiday_id = :hid
    """), {"hid": holiday_id})).mappings().first()
    if not current:
        raise HTTPException(status_code=404, detail="Không tìm thấy ngày lễ")

    old_date = current["holiday_date"]
    old_period = old_date.strftime("%Y-%m")
    new_date = req.holiday_date or old_date
    new_period = new_date.strftime("%Y-%m")

    for lock_p in sorted({old_period, new_period}):
        await lock_payroll_period(db, lock_p)

    # DUAL-PERIOD CHECK
    # 1. Kiểm tra kỳ cũ
    old_closed = (await db.execute(text("""
        SELECT 1 FROM public.payrolls 
        WHERE salary_period = :period AND payment_status IN ('CONFIRMED', 'PAID')
        LIMIT 1
    """), {"period": old_period})).first()
    if old_closed:
        raise HTTPException(status_code=409, detail=f"Kỳ lương {old_period} đã chốt hoặc thanh toán. Không thể sửa hoặc xóa ngày lễ thuộc kỳ này!")

    # 2. Kiểm tra kỳ mới nếu thay đổi ngày sang kỳ khác
    if new_period != old_period:
        new_closed = (await db.execute(text("""
            SELECT 1 FROM public.payrolls 
            WHERE salary_period = :period AND payment_status IN ('CONFIRMED', 'PAID')
            LIMIT 1
        """), {"period": new_period})).first()
        if new_closed:
            raise HTTPException(status_code=409, detail=f"Kỳ lương {new_period} đã chốt hoặc thanh toán. Không thể thêm hoặc chuyển ngày lễ vào kỳ này!")

    # Kiểm tra trùng lặp ngày nếu đổi ngày
    if req.holiday_date and req.holiday_date != old_date:
        dup = (await db.execute(text("SELECT holiday_id FROM public.public_holidays WHERE holiday_date = :hdate AND holiday_id <> :hid"), {"hdate": req.holiday_date, "hid": holiday_id})).first()
        if dup:
            raise HTTPException(status_code=400, detail=f"Ngày {req.holiday_date.strftime('%d/%m/%Y')} đã tồn tại trong danh mục ngày lễ!")

    name_to_set = req.holiday_name.strip() if req.holiday_name is not None else current["holiday_name"]
    notes_to_set = req.notes.strip() if req.notes is not None else current["notes"]

    res = await db.execute(text("""
        UPDATE public.public_holidays
        SET holiday_date = :hdate, holiday_name = :hname, notes = :notes
        WHERE holiday_id = :hid
        RETURNING holiday_id, holiday_date, holiday_name, notes, created_by, created_at
    """), {
        "hdate": new_date,
        "hname": name_to_set,
        "notes": notes_to_set,
        "hid": holiday_id
    })
    row = dict(res.mappings().first())

    warnings: List[str] = []
    adjusted_leaves = 0
    if new_date != old_date:
        adjusted_leaves, add_warn = await reconcile_leaves_for_added_holiday(
            db, new_date, name_to_set, current_user["user_id"]
        )
        if add_warn:
            warnings.append(add_warn)
        # Không tự trừ ngược phép trên ngày cũ; chỉ cảnh báo nếu có đơn cũ vắt qua
        old_overlap = (await db.execute(text("""
            SELECT COUNT(*)
            FROM leave_requests lr
            JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
            WHERE lr.status IN ('PENDING', 'STORE_APPROVED', 'HR_APPROVED')
              AND lt.type_code <> 'THAI_SAN'
              AND lr.start_date <= :odate AND lr.end_date >= :odate
        """), {"odate": old_date})).scalar() or 0
        if old_overlap > 0:
            warnings.append(
                f"Lưu ý: Có {old_overlap} đơn nghỉ phép vắt qua ngày lễ cũ ({old_date.strftime('%d/%m/%Y')}); "
                "hệ thống không tự động trừ ngược ngày phép năm."
            )

    await mark_draft_payrolls_need_recalc(db, old_period)
    if new_period != old_period:
        await mark_draft_payrolls_need_recalc(db, new_period)

    await db.execute(text("""
        INSERT INTO public.audit_logs (user_id, action, entity_name, entity_id, old_values, new_values)
        VALUES (:uid, 'UPDATE_PUBLIC_HOLIDAY', 'public_holidays', :eid, CAST(:old AS jsonb), CAST(:new AS jsonb))
    """), {
        "uid": current_user["user_id"],
        "eid": str(holiday_id),
        "old": json.dumps({"holiday_date": str(old_date), "holiday_name": current["holiday_name"]}),
        "new": json.dumps({"holiday_date": str(new_date), "holiday_name": name_to_set})
    })

    await db.commit()
    row["warning"] = " ".join(warnings) if warnings else None
    row["adjusted_leaves_count"] = adjusted_leaves
    return row


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Lịch Lễ, Tết & Công chuẩn" — Xóa ngày nghỉ Lễ/Tết (PayrollRegulationDialog.tsx)
# Tham số trả về: dict gồm: message, warning, overlapping_leaves_count.
# ==============================================================================
@router.delete("/holidays/{holiday_id}", summary="Xóa ngày nghỉ Lễ, Tết")
async def delete_public_holiday(
    holiday_id: int,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    current = (await db.execute(text("""
        SELECT holiday_id, holiday_date, holiday_name
        FROM public.public_holidays
        WHERE holiday_id = :hid
    """), {"hid": holiday_id})).mappings().first()
    if not current:
        raise HTTPException(status_code=404, detail="Không tìm thấy ngày lễ")

    h_date = current["holiday_date"]
    h_period = h_date.strftime("%Y-%m")
    await lock_payroll_period(db, h_period)
    closed = (await db.execute(text("""
        SELECT 1 FROM public.payrolls 
        WHERE salary_period = :period AND payment_status IN ('CONFIRMED', 'PAID')
        LIMIT 1
    """), {"period": h_period})).first()
    if closed:
        raise HTTPException(status_code=409, detail=f"Kỳ lương {h_period} đã chốt hoặc thanh toán. Không thể sửa hoặc xóa ngày lễ thuộc kỳ này!")

    # Không chặn xóa ngày Lễ đã qua, không trừ ngược phép năm; chỉ cảnh báo nếu có đơn nghỉ vắt qua hoặc ngày đã qua
    overlap_leave_count = (await db.execute(text("""
        SELECT COUNT(*)
        FROM leave_requests lr
        JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        WHERE lr.status IN ('PENDING', 'STORE_APPROVED', 'HR_APPROVED')
          AND lt.type_code <> 'THAI_SAN'
          AND lr.start_date <= :hdate AND lr.end_date >= :hdate
    """), {"hdate": h_date})).scalar() or 0

    await db.execute(text("DELETE FROM public.public_holidays WHERE holiday_id = :hid"), {"hid": holiday_id})
    await mark_draft_payrolls_need_recalc(db, h_period)

    await db.execute(text("""
        INSERT INTO public.audit_logs (user_id, action, entity_name, entity_id, old_values)
        VALUES (:uid, 'DELETE_PUBLIC_HOLIDAY', 'public_holidays', :eid, CAST(:old AS jsonb))
    """), {
        "uid": current_user["user_id"],
        "eid": str(holiday_id),
        "old": json.dumps({"holiday_date": str(h_date), "holiday_name": current["holiday_name"]})
    })

    await db.commit()
    warnings: List[str] = []
    if h_date < date.today():
        warnings.append("Xóa ngày Lễ đã qua sẽ làm toàn bộ nhân viên không chấm công ngày này bị trừ 1 ngày công khi tính lại lương.")
    if overlap_leave_count > 0:
        warnings.append(
            f"Lưu ý: Có {overlap_leave_count} đơn nghỉ phép vắt qua ngày lễ vừa xóa; "
            "hệ thống không tự động trừ ngược ngày phép năm — vui lòng rà soát nếu cần."
        )
    return {
        "message": f"Đã xóa ngày lễ '{current['holiday_name']}' thành công!",
        "warning": " ".join(warnings) if warnings else None,
        "overlapping_leaves_count": int(overlap_leave_count),
    }


# ===================================================================================
# 5. EXPORT PAYROLL DATA (XUẤT EXCEL & CSV BẢNG LƯƠNG)
# ===================================================================================


# =========================================================================
# EXCEL PAYROLL IMPORT SUPPORT (Rubric III.3.1.7 & Kế hoạch 20261103)
# =========================================================================

Money = Annotated[float, Field(ge=0, le=100_000_000, allow_inf_nan=False)]
Days = Annotated[float, Field(ge=0, le=31, allow_inf_nan=False)]

class PayrollImportRecord(BaseModel):
    row_index: Optional[int] = Field(None, ge=1)
    employee_code: str = Field(pattern=EMPLOYEE_CODE_PATTERN)
    actual_working_days: Optional[Days] = None
    paid_leave_days: Optional[Days] = None
    extra_commission: Money = 0
    extra_bonus: Money = 0
    extra_allowance: Money = 0
    extra_penalty: Money = 0
    note: Optional[str] = Field(None, max_length=255)

class PayrollImportConfirm(BaseModel):
    salary_period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    file_name: str = Field(max_length=255)
    template_stamp: str = Field(max_length=64)
    records: List[PayrollImportRecord] = Field(min_length=1, max_length=500)

class PayrollImportRevertRequest(BaseModel):
    salary_period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


# [Võ Hoàng Bảo | Helper] Lấy dấu thời gian phiên bản import của kỳ lương để chặn nạp file mẫu cũ
# Tham số trả về: str (chuỗi ISO timestamp lần import/revert gần nhất hoặc "none").
async def get_import_stamp(db, period: str) -> str:
    ts = (await db.execute(text("""
        SELECT MAX(GREATEST(imported_at, COALESCE(reverted_at, imported_at)))
        FROM public.payroll_import_batches WHERE salary_period=:period
    """), {"period": period})).scalar_one_or_none()
    return ts.isoformat() if ts else "none"


# [Võ Hoàng Bảo | Helper] Kiểm tra template_stamp của file Excel tải lên còn khớp với trạng thái hiện tại của kỳ lương
# Tham số trả về: None (ném HTTPException 409 nếu file mẫu đã cũ).
async def ensure_import_stamp_current(db, period: str, stamp: str):
    current = await get_import_stamp(db, period)
    if stamp != current:
        raise HTTPException(
            status_code=409,
            detail="Dữ liệu import của kỳ đã thay đổi sau khi bạn tải file mẫu (có người vừa nạp hoặc khôi phục). Hãy tải file mẫu mới rồi nhập lại."
        )


# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Nhập bảng lương từ Excel" — Nút "Tải file mẫu (.xlsx)" / "Tải file mẫu mới" (PayrollImportDialog.tsx)
# Tham số trả về: StreamingResponse (file nhị phân .xlsx chứa bảng dữ liệu mẫu & sheet ẩn _TZ_META gồm template_stamp, baseline_map).
# ==============================================================================
@router.get("/import/template", summary="Tải file mẫu Excel nhập công và khoản bổ sung")
async def download_payroll_import_template(
    period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    await ensure_payroll_procedure_supports_import(db)

    emp_res = await db.execute(text("""
        WITH p_bounds AS (
            SELECT TO_DATE(:period || '-01', 'YYYY-MM-DD') AS p_start,
                   (TO_DATE(:period || '-01', 'YYYY-MM-DD') + INTERVAL '1 month - 1 day')::DATE AS p_end
        )
        SELECT e.employee_id, e.employee_code, e.full_name,
               s.store_name, pos.position_name,
               COALESCE(c.basic_salary, 8000000) AS contract_salary,
               public.fn_employee_holiday_paid_days(e.employee_id, :period) AS holiday_paid_days
        FROM employees e
        CROSS JOIN p_bounds pb
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN positions pos ON pos.position_id = public.fn_payroll_position_at(e.employee_id, pb.p_end)
        LEFT JOIN LATERAL public.fn_payroll_contract(e.employee_id, pb.p_start, pb.p_end) c ON TRUE
        WHERE e.employment_status IN ('ACTIVE', 'PROBATION')
           OR e.employee_id IN (SELECT employee_id FROM payrolls WHERE salary_period = :period)
           OR public.fn_payroll_employee_eligible(e.employee_id, pb.p_start, pb.p_end)
        ORDER BY e.employee_code ASC
    """), {"period": period})
    employees = emp_res.mappings().all()
    if len(employees) > 500:
        raise HTTPException(409, "Quá 500 nhân viên, cần tách file theo cửa hàng")

    std_val = (await db.execute(text("SELECT public.fn_payroll_standard_days(:period)"), {"period": period})).scalar_one_or_none()
    std = float(std_val or 26.0)

    ot_map = await get_approved_ot_hours(db, period)

    pr_res = await db.execute(text("""
        SELECT employee_id, actual_working_days
        FROM payrolls
        WHERE salary_period = :period
    """), {"period": period})
    pr_map = {r[0]: float(r[1]) if r[1] is not None else None for r in pr_res.fetchall()}

    ov_res = await db.execute(text("""
        SELECT employee_id, unpaid_leave_days, paid_leave_days,
               extra_commission, extra_bonus, extra_allowance, extra_penalty, note
        FROM public.payroll_import_overrides
        WHERE salary_period = :period
    """), {"period": period})
    ov_map = {r[0]: dict(r._mapping) for r in ov_res.fetchall()}

    stamp = await get_import_stamp(db, period)

    columns = [
        {"key": "employee_code", "title": "Mã nhân viên (*)", "width": 14, "align": "center"},
        {"key": "full_name", "title": "Họ và tên", "width": 24},
        {"key": "store_name", "title": "Cửa hàng", "width": 22},
        {"key": "position_name", "title": "Chức danh", "width": 18},
        {"key": "contract_salary", "title": "Lương hợp đồng", "width": 18, "format": "currency"},
        {"key": "standard_working_days", "title": "Công chuẩn kỳ", "width": 14, "format": "number"},
        {"key": "current_actual_days", "title": "Công đang tính", "width": 14, "format": "number"},
        {"key": "actual_working_days", "title": "Công thực tế", "width": 14, "format": "number"},
        {"key": "paid_leave_days", "title": "Phép có lương", "width": 14, "format": "number"},
        {"key": "holiday_paid_days", "title": "Nghỉ Lễ có lương", "width": 16, "format": "number"},
        {"key": "ot_normal", "title": "OT thường (giờ)", "width": 15, "format": "number"},
        {"key": "ot_weekend", "title": "OT Chủ nhật (giờ)", "width": 16, "format": "number"},
        {"key": "ot_holiday", "title": "OT Lễ Tết (giờ)", "width": 15, "format": "number"},
        {"key": "extra_commission", "title": "Hoa hồng ngoài POS", "width": 18, "format": "currency"},
        {"key": "extra_bonus", "title": "Thưởng bổ sung", "width": 16, "format": "currency"},
        {"key": "extra_allowance", "title": "Phụ cấp đặc thù", "width": 16, "format": "currency"},
        {"key": "extra_penalty", "title": "Khấu trừ vi phạm / bồi hoàn", "width": 22, "format": "currency"},
        {"key": "note", "title": "Ghi chú", "width": 28},
    ]

    editable_keys = [
        "actual_working_days",
        "paid_leave_days",
        "extra_commission",
        "extra_bonus",
        "extra_allowance",
        "extra_penalty",
        "note",
    ]

    template_rows = []
    for emp in employees:
        eid = emp["employee_id"]
        pr_actual = pr_map.get(eid)
        ov = ov_map.get(eid)
        ot_info = ot_map.get(eid, (0.0, 0.0, 0.0))

        hol_val = float(emp["holiday_paid_days"] or 0)
        phep_ov = float(ov["paid_leave_days"]) if (ov and ov.get("paid_leave_days") is not None) else None
        cong_ov = (
            max(0.0, round(std - float(ov["unpaid_leave_days"]) - (phep_ov or 0.0) - hol_val, 2))
            if (ov and ov.get("unpaid_leave_days") is not None)
            else None
        )

        template_rows.append({
            "employee_code": emp["employee_code"],
            "full_name": emp["full_name"],
            "store_name": emp["store_name"] or "Trụ sở",
            "position_name": emp["position_name"] or "",
            "contract_salary": float(emp["contract_salary"] or 0),
            "standard_working_days": std,
            "current_actual_days": pr_actual,
            "actual_working_days": cong_ov,
            "paid_leave_days": phep_ov,
            "holiday_paid_days": hol_val,
            "ot_normal": ot_info[0] if ot_info[0] > 0 else 0.0,
            "ot_weekend": ot_info[1] if ot_info[1] > 0 else 0.0,
            "ot_holiday": ot_info[2] if ot_info[2] > 0 else 0.0,
            "extra_commission": float(ov["extra_commission"]) if (ov and float(ov.get("extra_commission") or 0) > 0) else None,
            "extra_bonus": float(ov["extra_bonus"]) if (ov and float(ov.get("extra_bonus") or 0) > 0) else None,
            "extra_allowance": float(ov["extra_allowance"]) if (ov and float(ov.get("extra_allowance") or 0) > 0) else None,
            "extra_penalty": float(ov["extra_penalty"]) if (ov and float(ov.get("extra_penalty") or 0) > 0) else None,
            "note": ov.get("note") if (ov and ov.get("note")) else None,
        })

    meta_kv = {
        "schema_version": "2",
        "source_type": "IMPORT_TEMPLATE",
        "salary_period": period,
        "template_stamp": stamp,
        "standard_working_days": str(std),
        "exported_at": datetime.now().isoformat(),
    }

    buf = create_styled_excel(
        company_name=(await get_company_profile(db)).get("name"),
        title=f"MẪU NHẬP CÔNG & KHOẢN BỔ SUNG BẢNG LƯƠNG - KỲ {period}",
        subtitle=(
            f"Thời điểm tạo mẫu: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')} | Công chuẩn: {std:g} ngày | "
            f"Chỉ chỉnh sửa các cột tô xanh dương (để trống Công & Phép = tính theo chấm công máy; Công + Phép + Lễ ≤ Công chuẩn)"
        ),
        columns=columns,
        data=template_rows,
        include_totals=False,
        sheet_name=f"Mau_Nhap_{period}",
        editable_keys=editable_keys,
        protect_readonly=True,
        meta_kv=meta_kv,
    )

    filename = f"Mau_Nhap_Luong_TechZone_{period}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Nhập bảng lương từ Excel" — Chọn/kéo thả file .xlsx để xem trước đối chiếu dữ liệu (PayrollImportDialog.tsx)
# Tham số trả về: dict gồm: salary_period, file_name, source_type, standard_working_days, template_stamp, counts (create, update, delete, unchanged, invalid), records, invalid_records, warnings, import_summary, period_summary_before, period_summary.
# ==============================================================================
@router.post("/import/preview", summary="Xem trước kết quả nhập Excel bảng lương")
async def preview_payroll_import(
    period: str = Form(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    file: UploadFile = File(...),
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    user_id, hr_id = payroll_actor(current_user)
    await lock_payroll_period(db, period)
    await ensure_period_not_finalized(db, period)
    await ensure_payroll_procedure_supports_import(db)

    content = await file.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, "Dung lượng file vượt quá giới hạn cho phép (10 MB)")

    try:
        parsed = parse_import_workbook_detailed(content, period)
    except ImportFileError as e:
        raise HTTPException(400, str(e))

    template_stamp = parsed["template_stamp"]
    source_type = parsed["source_type"]
    baseline_map = parsed["baseline_map"]
    rows = parsed["rows"]
    parser_errors = parsed["errors"]
    parser_warnings = parsed["warnings"]

    if source_type == "PAYROLL_EXPORT_LEGACY" and not template_stamp:
        template_stamp = await get_import_stamp(db, period)
    else:
        await ensure_import_stamp_current(db, period, template_stamp)

    classify_res = await classify_import_rows(
        db, period, rows, source_type=source_type, baseline_map=baseline_map
    )
    all_invalid = parser_errors + classify_res["invalid_records"]
    actions = classify_res["actions"]
    warnings = parser_warnings + classify_res["warnings"]

    affected_actions = [a for a in actions if a["action"] in ("CREATE", "UPDATE", "DELETE")]
    affected_emp_ids = [a["employee_id"] for a in affected_actions]

    before_map: Dict[int, Dict[str, Optional[float]]] = {}
    if affected_emp_ids:
        cur_pr_res = await db.execute(text("""
            SELECT employee_id, net_salary, gross_income, actual_working_days, paid_leave_days
            FROM payrolls
            WHERE salary_period = :period AND employee_id = ANY(:ids)
        """), {"period": period, "ids": affected_emp_ids})
        for r in cur_pr_res.fetchall():
            before_map[r[0]] = {
                "net": float(r[1] or 0),
                "gross": float(r[2] or 0),
                "actual_days": float(r[3]) if r[3] is not None else None,
                "paid_days": float(r[4]) if r[4] is not None else None,
            }

    period_summary_before = {"employees": 0, "total_gross": 0.0, "total_insurance": 0.0, "total_net": 0.0}
    tot_before_res = await db.execute(text("""
        SELECT count(*), COALESCE(SUM(gross_income), 0), COALESCE(SUM(total_insurance), 0), COALESCE(SUM(net_salary), 0)
        FROM payrolls WHERE salary_period = :period
    """), {"period": period})
    tot_b_row = tot_before_res.first()
    if tot_b_row:
        period_summary_before["employees"] = tot_b_row[0]
        period_summary_before["total_gross"] = float(tot_b_row[1])
        period_summary_before["total_insurance"] = float(tot_b_row[2])
        period_summary_before["total_net"] = float(tot_b_row[3])

    after_map: Dict[int, Dict[str, Optional[float]]] = {}
    import_summary = {"employees": len(affected_emp_ids), "total_gross": 0.0, "total_insurance": 0.0, "total_net": 0.0}
    period_summary = {"employees": 0, "total_gross": 0.0, "total_insurance": 0.0, "total_net": 0.0}

    try:
        if affected_actions:
            for a in affected_actions:
                eid = a["employee_id"]
                if a["action"] in ("CREATE", "UPDATE"):
                    await db.execute(text("""
                        INSERT INTO public.payroll_import_overrides (
                            salary_period, employee_id, batch_id, unpaid_leave_days, paid_leave_days,
                            extra_commission, extra_bonus, extra_allowance, extra_penalty, note,
                            imported_by, imported_at
                        ) VALUES (
                            :period, :eid, NULL, :unpaid, :paid,
                            :extra_comm, :extra_bon, :extra_allow, :extra_pen, :note,
                            :user_id, clock_timestamp()
                        )
                        ON CONFLICT (salary_period, employee_id) DO UPDATE SET
                            batch_id = NULL,
                            unpaid_leave_days = EXCLUDED.unpaid_leave_days,
                            paid_leave_days = EXCLUDED.paid_leave_days,
                            extra_commission = EXCLUDED.extra_commission,
                            extra_bonus = EXCLUDED.extra_bonus,
                            extra_allowance = EXCLUDED.extra_allowance,
                            extra_penalty = EXCLUDED.extra_penalty,
                            note = EXCLUDED.note,
                            imported_by = EXCLUDED.imported_by,
                            imported_at = EXCLUDED.imported_at
                    """), {
                        "period": period, "eid": eid,
                        "unpaid": a["unpaid_leave_days"], "paid": a["paid_leave_days"],
                        "extra_comm": a["extra_commission"], "extra_bon": a["extra_bonus"],
                        "extra_allow": a["extra_allowance"], "extra_pen": a["extra_penalty"],
                        "note": a["note"], "user_id": user_id
                    })
                elif a["action"] == "DELETE":
                    await db.execute(text("""
                        DELETE FROM public.payroll_import_overrides
                        WHERE salary_period = :period AND employee_id = :eid
                    """), {"period": period, "eid": eid})

            await execute_payroll_calculation(db, period, hr_id)

            after_pr_res = await db.execute(text("""
                SELECT employee_id, net_salary, gross_income, total_insurance, actual_working_days, paid_leave_days
                FROM payrolls
                WHERE salary_period = :period AND employee_id = ANY(:ids)
            """), {"period": period, "ids": affected_emp_ids})
            for r in after_pr_res.fetchall():
                after_map[r[0]] = {
                    "net": float(r[1] or 0),
                    "gross": float(r[2] or 0),
                    "actual_days": float(r[4]) if r[4] is not None else None,
                    "paid_days": float(r[5]) if r[5] is not None else None,
                }
                import_summary["total_net"] += float(r[1] or 0)
                import_summary["total_gross"] += float(r[2] or 0)
                import_summary["total_insurance"] += float(r[3] or 0)

        tot_res = await db.execute(text("""
            SELECT count(*), COALESCE(SUM(gross_income), 0), COALESCE(SUM(total_insurance), 0), COALESCE(SUM(net_salary), 0)
            FROM payrolls WHERE salary_period = :period
        """), {"period": period})
        tot_row = tot_res.first()
        if tot_row:
            period_summary["employees"] = tot_row[0]
            period_summary["total_gross"] = float(tot_row[1])
            period_summary["total_insurance"] = float(tot_row[2])
            period_summary["total_net"] = float(tot_row[3])
    finally:
        await db.rollback()

    records_output = []
    counts = {
        "create": 0, "update": 0, "delete": 0, "unchanged": 0,
        "invalid": len(all_invalid), "warnings": len(warnings)
    }
    for a in actions:
        act = a["action"]
        if act == "CREATE":
            counts["create"] += 1
        elif act == "UPDATE":
            counts["update"] += 1
        elif act == "DELETE":
            counts["delete"] += 1
        elif act == "UNCHANGED":
            counts["unchanged"] += 1

        eid = a["employee_id"]
        b_info = before_map.get(eid) or {}
        a_info = after_map.get(eid) or {}
        records_output.append({
            "row_index": a["row_index"],
            "employee_code": a["employee_code"],
            "full_name": a["full_name"],
            "action": act,
            "override_attendance": bool(a.get("override_attendance")),
            "actual_working_days": a["actual_working_days"],
            "paid_leave_days": a["paid_leave_days"],
            "actual_working_days_before": b_info.get("actual_days"),
            "paid_leave_days_before": b_info.get("paid_days"),
            "actual_working_days_after": a_info.get("actual_days") if act in ("CREATE", "UPDATE", "DELETE") else b_info.get("actual_days"),
            "paid_leave_days_after": a_info.get("paid_days") if act in ("CREATE", "UPDATE", "DELETE") else b_info.get("paid_days"),
            "holiday_paid_days": a.get("holiday_paid_days", 0.0),
            "extra_commission": a["extra_commission"],
            "extra_bonus": a["extra_bonus"],
            "extra_allowance": a["extra_allowance"],
            "extra_penalty": a["extra_penalty"],
            "note": a["note"],
            "net_before": b_info.get("net"),
            "net_after": a_info.get("net") if act in ("CREATE", "UPDATE", "DELETE") else b_info.get("net"),
            "gross_before": b_info.get("gross"),
            "gross_after": a_info.get("gross") if act in ("CREATE", "UPDATE", "DELETE") else b_info.get("gross"),
        })

    return {
        "salary_period": period,
        "file_name": sanitize_file_name(file.filename),
        "source_type": source_type,
        "standard_working_days": classify_res["standard_working_days"],
        "template_stamp": template_stamp,
        "counts": counts,
        "records": records_output,
        "invalid_records": all_invalid,
        "warnings": warnings,
        "import_summary": import_summary,
        "period_summary_before": period_summary_before,
        "period_summary": period_summary,
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Modal "Nhập bảng lương từ Excel" — Nút "Xác nhận nạp" ("Xác nhận ghi đè và tính lại bảng lương") (PayrollImportDialog.tsx)
# Tham số trả về: dict gồm: message, batch_id, counts (create, update, delete), totals (gross, net, insurance), skipped_employees.
# ==============================================================================
@router.post("/import/confirm", summary="Xác nhận nạp dữ liệu import vào bảng lương")
async def confirm_payroll_import(
    body: PayrollImportConfirm,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    user_id, hr_id = payroll_actor(current_user)
    period = body.salary_period
    file_name = sanitize_file_name(body.file_name)

    await lock_payroll_period(db, period)
    await ensure_period_not_finalized(db, period)
    await ensure_payroll_procedure_supports_import(db)
    await ensure_import_stamp_current(db, period, body.template_stamp)

    parsed_rows = [r.model_dump() for r in body.records]
    classify_res = await classify_import_rows(db, period, parsed_rows)
    if classify_res["invalid_records"]:
        raise HTTPException(
            status_code=422,
            detail={"message": "Dữ liệu vẫn còn bản ghi không hợp lệ", "invalid_records": classify_res["invalid_records"]}
        )

    actions = classify_res["actions"]
    affected_actions = [a for a in actions if a["action"] in ("CREATE", "UPDATE", "DELETE")]
    if not affected_actions:
        raise HTTPException(409, "File không có thay đổi so với dữ liệu hiện tại.")

    created_count = sum(1 for a in affected_actions if a["action"] == "CREATE")
    updated_count = sum(1 for a in affected_actions if a["action"] == "UPDATE")
    deleted_count = sum(1 for a in affected_actions if a["action"] == "DELETE")

    affected_emp_ids = [a["employee_id"] for a in affected_actions]

    old_ov_res = await db.execute(text("""
        SELECT employee_id, unpaid_leave_days, paid_leave_days,
               extra_commission, extra_bonus, extra_allowance, extra_penalty, note
        FROM public.payroll_import_overrides
        WHERE salary_period = :period AND employee_id = ANY(:ids)
    """), {"period": period, "ids": affected_emp_ids})
    old_overrides = [dict(r._mapping) for r in old_ov_res.fetchall()]

    batch_res = await db.execute(text("""
        INSERT INTO public.payroll_import_batches (
            salary_period, file_name, imported_by, created_count, updated_count, deleted_count, status
        ) VALUES (
            :period, :file_name, :user_id, :c_cnt, :u_cnt, :d_cnt, 'ACTIVE'
        ) RETURNING batch_id
    """), {
        "period": period, "file_name": file_name, "user_id": user_id,
        "c_cnt": created_count, "u_cnt": updated_count, "d_cnt": deleted_count
    })
    batch_id = batch_res.scalar_one()

    for a in affected_actions:
        eid = a["employee_id"]
        if a["action"] in ("CREATE", "UPDATE"):
            await db.execute(text("""
                INSERT INTO public.payroll_import_overrides (
                    salary_period, employee_id, batch_id, unpaid_leave_days, paid_leave_days,
                    extra_commission, extra_bonus, extra_allowance, extra_penalty, note,
                    imported_by, imported_at
                ) VALUES (
                    :period, :eid, :batch_id, :unpaid, :paid,
                    :extra_comm, :extra_bon, :extra_allow, :extra_pen, :note,
                    :user_id, clock_timestamp()
                )
                ON CONFLICT (salary_period, employee_id) DO UPDATE SET
                    batch_id = EXCLUDED.batch_id,
                    unpaid_leave_days = EXCLUDED.unpaid_leave_days,
                    paid_leave_days = EXCLUDED.paid_leave_days,
                    extra_commission = EXCLUDED.extra_commission,
                    extra_bonus = EXCLUDED.extra_bonus,
                    extra_allowance = EXCLUDED.extra_allowance,
                    extra_penalty = EXCLUDED.extra_penalty,
                    note = EXCLUDED.note,
                    imported_by = EXCLUDED.imported_by,
                    imported_at = EXCLUDED.imported_at
            """), {
                "period": period, "eid": eid, "batch_id": batch_id,
                "unpaid": a["unpaid_leave_days"], "paid": a["paid_leave_days"],
                "extra_comm": a["extra_commission"], "extra_bon": a["extra_bonus"],
                "extra_allow": a["extra_allowance"], "extra_pen": a["extra_penalty"],
                "note": a["note"], "user_id": user_id
            })
        elif a["action"] == "DELETE":
            await db.execute(text("""
                DELETE FROM public.payroll_import_overrides
                WHERE salary_period = :period AND employee_id = :eid
            """), {"period": period, "eid": eid})

    calc_res = await execute_payroll_calculation(db, period, hr_id)

    totals_res = await db.execute(text("""
        SELECT COALESCE(SUM(gross_income), 0), COALESCE(SUM(net_salary), 0), COALESCE(SUM(total_insurance), 0)
        FROM payrolls
        WHERE salary_period = :period AND employee_id = ANY(:ids)
    """), {"period": period, "ids": affected_emp_ids})
    tot_row = totals_res.first()
    t_gross, t_net, t_ins = float(tot_row[0]), float(tot_row[1]), float(tot_row[2])

    await db.execute(text("""
        UPDATE public.payroll_import_batches
        SET total_gross = :tg, total_net = :tn, total_insurance = :ti
        WHERE batch_id = :bid
    """), {"tg": t_gross, "tn": t_net, "ti": t_ins, "bid": batch_id})

    await db.execute(text("""
        INSERT INTO audit_logs (user_id, action, entity_name, entity_id, old_values, new_values, ip_address)
        VALUES (:uid, 'IMPORT_PAYROLL_EXCEL', 'payroll_import_batches', :eid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb), :client_ip)
    """).bindparams(client_ip=client_ip_var.get()), {
        "uid": user_id,
        "eid": str(batch_id),
        "old_vals": json.dumps({"period": period, "overrides": old_overrides}, default=str),
        "new_vals": json.dumps({
            "period": period, "file_name": file_name,
            "actions": [{"employee_code": a["employee_code"], "action": a["action"]} for a in affected_actions],
            "totals": {"gross": t_gross, "net": t_net, "insurance": t_ins}
        }, default=str)
    })

    await db.commit()

    return {
        "message": f"Nạp thành công {len(affected_actions)} bản ghi vào kỳ lương {period}!",
        "batch_id": batch_id,
        "counts": {"create": created_count, "update": updated_count, "delete": deleted_count},
        "totals": {"gross": t_gross, "net": t_net, "insurance": t_ins},
        "skipped_employees": calc_res.get("skipped_employees", [])
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" — Nút "Khôi phục gốc" ("Hủy dữ liệu import và tính lại bảng lương theo chấm công máy") (PayrollPage.tsx)
# Tham số trả về: dict gồm: message, salary_period, reverted_count, skipped_employees.
# ==============================================================================
@router.post("/import/revert", summary="Khôi phục dữ liệu chấm công gốc (xóa toàn bộ override của kỳ)")
async def revert_payroll_import(
    body: PayrollImportRevertRequest,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    user_id, hr_id = payroll_actor(current_user)
    period = body.salary_period

    await lock_payroll_period(db, period)
    await ensure_period_not_finalized(db, period)
    await ensure_payroll_procedure_supports_import(db)

    cur_ov_res = await db.execute(text("""
        SELECT employee_id, unpaid_leave_days, paid_leave_days,
               extra_commission, extra_bonus, extra_allowance, extra_penalty, note
        FROM public.payroll_import_overrides
        WHERE salary_period = :period
    """), {"period": period})
    current_overrides = [dict(r._mapping) for r in cur_ov_res.fetchall()]
    if not current_overrides:
        raise HTTPException(409, "Kỳ không có dữ liệu import.")

    await db.execute(text("""
        UPDATE public.payroll_import_batches
        SET status = 'REVERTED', reverted_at = clock_timestamp(), reverted_by = :uid
        WHERE salary_period = :period AND status = 'ACTIVE'
    """), {"period": period, "uid": user_id})

    await db.execute(text("""
        DELETE FROM public.payroll_import_overrides WHERE salary_period = :period
    """), {"period": period})

    await execute_payroll_calculation(db, period, hr_id)

    await db.execute(text("""
        INSERT INTO audit_logs (user_id, action, entity_name, entity_id, old_values, new_values, ip_address)
        VALUES (:uid, 'REVERT_PAYROLL_IMPORT', 'payroll_import_overrides', :eid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb), :client_ip)
    """).bindparams(client_ip=client_ip_var.get()), {
        "uid": user_id,
        "eid": period,
        "old_vals": json.dumps({"overrides": current_overrides}, default=str),
        "new_vals": json.dumps({"removed_count": len(current_overrides)}, default=str)
    })

    await db.commit()

    return {
        "message": f"Đã khôi phục chấm công gốc kỳ {period} thành công! (Đã hủy {len(current_overrides)} bản ghi override)",
        "salary_period": period,
        "reverted_count": len(current_overrides)
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" — Nhãn "Đang áp dụng dữ liệu import" & điều kiện bật nút "Khôi phục gốc" (PayrollPage.tsx)
# Tham số trả về: dict gồm: override_count, latest_batch, batches (lịch sử các đợt import kỳ này).
# ==============================================================================
@router.get("/import/status", summary="Lấy trạng thái và lịch sử import bảng lương của kỳ")
async def get_payroll_import_status(
    period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    has_table = (await db.execute(text("SELECT to_regclass('public.payroll_import_overrides')"))).scalar_one_or_none()
    if not has_table:
        return {"override_count": 0, "latest_batch": None, "batches": []}

    ov_cnt = (await db.execute(text("SELECT count(*) FROM public.payroll_import_overrides WHERE salary_period = :period"), {"period": period})).scalar_one_or_none() or 0

    batches_res = await db.execute(text("""
        SELECT b.batch_id, b.salary_period, b.file_name, b.imported_at,
               COALESCE(e.full_name, u.username, 'Hệ thống') AS imported_by_name,
               b.created_count, b.updated_count, b.deleted_count,
               b.total_gross, b.total_net, b.total_insurance,
               b.status, b.reverted_at
        FROM public.payroll_import_batches b
        LEFT JOIN public.users u ON b.imported_by = u.user_id
        LEFT JOIN public.employees e ON u.employee_id = e.employee_id
        WHERE b.salary_period = :period
        ORDER BY b.batch_id DESC
        LIMIT 10
    """), {"period": period})

    batches = []
    for r in batches_res.fetchall():
        batches.append({
            "batch_id": r[0],
            "salary_period": r[1],
            "file_name": r[2],
            "imported_at": r[3].isoformat() if r[3] else None,
            "imported_by_name": r[4],
            "created_count": r[5],
            "updated_count": r[6],
            "deleted_count": r[7],
            "total_gross": float(r[8] or 0),
            "total_net": float(r[9] or 0),
            "total_insurance": float(r[10] or 0),
            "status": r[11],
            "reverted_at": r[12].isoformat() if r[12] else None
        })

    latest_batch = batches[0] if batches else None

    return {
        "override_count": ov_cnt,
        "latest_batch": latest_batch,
        "batches": batches
    }

# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" — Nút "Xuất file Excel" ("Xuất bảng lương tháng ra file Excel (.xlsx)") (PayrollPage.tsx)
# Tham số trả về: StreamingResponse (file .xlsx bảng lương tháng chuẩn TechZone kèm sheet ẩn _TZ_META phục vụ Round-Trip import).
# ==============================================================================
@router.get("/export/excel", summary="Xuất bảng lương tháng ra file Excel (.xlsx) chuẩn TechZone (Rubric III.3.1.7)")
async def export_payroll_excel(
    period: Optional[str] = Query("2026-09", description="Kỳ lương (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_roles(["DIRECTOR", "HR_MANAGER", "STORE_MANAGER", "EMPLOYEE"])),
    db: AsyncSession = Depends(get_db)
):
    payrolls = await list_payrolls(period=period, employee_id=None, store_id=store_id, payment_status=None, current_user=current_user, db=db)
    if not payrolls:
        raise HTTPException(status_code=404, detail=f"Không có dữ liệu bảng lương trong kỳ {period}")

    status_map = {"DRAFT": "Bản nháp", "CONFIRMED": "Đã duyệt", "PAID": "Đã chi trả"}
    columns = [
        {"key": "employee_code", "title": "Mã NV", "width": 12, "align": "center"},
        {"key": "employee_name", "title": "Họ và Tên", "width": 24},
        {"key": "store_name", "title": "Cửa hàng / Đơn vị", "width": 22},
        {"key": "position_name", "title": "Chức vụ", "width": 18},
        {"key": "standard_working_days", "title": "Công chuẩn", "width": 13, "format": "number"},
        {"key": "actual_working_days", "title": "Công thực tế", "width": 13, "format": "number"},
        {"key": "paid_leave_days", "title": "Phép có lương", "width": 14, "format": "number"},
        {"key": "holiday_paid_days", "title": "Nghỉ Lễ có lương", "width": 16, "format": "number"},
        {"key": "maternity_leave_days", "title": "Nghỉ thai sản (BHXH)", "width": 18, "format": "number"},
        {"key": "contract_salary", "title": "Lương Hợp đồng", "width": 18, "format": "currency"},
        {"key": "time_deduction_amount", "title": "Trừ thời gian", "width": 16, "format": "currency"},
        {"key": "actual_base_salary", "title": "Lương CB thực tế", "width": 18, "format": "currency"},
        {"key": "position_allowance", "title": "PC Chức vụ", "width": 15, "format": "currency"},
        {"key": "seniority_allowance", "title": "PC Thâm niên", "width": 15, "format": "currency"},
        {"key": "meal_transport_allowance", "title": "PC Cơm xe", "width": 15, "format": "currency"},
        {"key": "project_allowance", "title": "PC Dự án", "width": 15, "format": "currency"},
        {"key": "extra_allowance_amount", "title": "PC đặc thù", "width": 16, "format": "currency"},
        {"key": "commission_amount", "title": "Hoa hồng POS", "width": 16, "format": "currency"},
        {"key": "extra_commission_amount", "title": "Hoa hồng ngoài POS", "width": 18, "format": "currency"},
        {"key": "system_bonus_amount", "title": "Thưởng KPI & Sự kiện", "width": 18, "format": "currency"},
        {"key": "extra_bonus_amount", "title": "Thưởng bổ sung", "width": 16, "format": "currency"},
        {"key": "overtime_salary", "title": "Lương tăng ca (OT)", "width": 18, "format": "currency"},
        {"key": "gross_income", "title": "TỔNG GROSS", "width": 20, "format": "currency"},
        {"key": "total_insurance", "title": "Bảo hiểm (10.5%)", "width": 18, "format": "currency"},
        {"key": "penalty_deduction", "title": "Phạt trễ", "width": 14, "format": "currency"},
        {"key": "absent_penalty_deduction", "title": "Phạt vắng K.P", "width": 16, "format": "currency"},
        {"key": "extra_penalty_amount", "title": "Khấu trừ vi phạm", "width": 18, "format": "currency"},
        {"key": "total_deduction", "title": "Tổng giảm trừ", "width": 18, "format": "currency"},
        {"key": "maternity_bhxh_benefit", "title": "Trợ cấp BHXH (Miễn TNCN)", "width": 22, "format": "currency"},
        {"key": "net_salary", "title": "THỰC LĨNH (NET)", "width": 22, "format": "currency"},
        {"key": "payment_status_label", "title": "Trạng thái", "width": 14, "align": "center"},
        {"key": "import_note", "title": "Ghi chú", "width": 28},
    ]

    total_keys = [
        "contract_salary", "time_deduction_amount", "actual_base_salary",
        "position_allowance", "seniority_allowance", "meal_transport_allowance", "project_allowance", "extra_allowance_amount",
        "commission_amount", "extra_commission_amount", "system_bonus_amount", "extra_bonus_amount", "overtime_salary",
        "gross_income", "total_insurance", "penalty_deduction", "absent_penalty_deduction", "extra_penalty_amount", "total_deduction", "maternity_bhxh_benefit", "net_salary"
    ]

    editable_keys = [
        "actual_working_days",
        "paid_leave_days",
        "extra_allowance_amount",
        "extra_commission_amount",
        "extra_bonus_amount",
        "extra_penalty_amount",
        "import_note",
    ]

    # Đọc ghi chú & trạng thái override công từ payroll_import_overrides (nếu bảng tồn tại)
    ov_note_map: Dict[int, Optional[str]] = {}
    ov_att_flag_map: Dict[int, bool] = {}
    has_ov_tbl = (await db.execute(text("SELECT to_regclass('public.payroll_import_overrides')"))).scalar_one_or_none()
    if has_ov_tbl:
        ov_rows = await db.execute(text("""
            SELECT employee_id, unpaid_leave_days, paid_leave_days, note
            FROM public.payroll_import_overrides
            WHERE salary_period = :period
        """), {"period": period})
        for r_ov in ov_rows.fetchall():
            ov_note_map[r_ov[0]] = r_ov[3]
            ov_att_flag_map[r_ov[0]] = (r_ov[1] is not None or r_ov[2] is not None)

    template_stamp = await get_import_stamp(db, period)
    std_val = (await db.execute(text("SELECT public.fn_payroll_standard_days(:period)"), {"period": period})).scalar_one_or_none()

    excel_data = []
    meta_table_rows = []
    for p in payrolls:
        p_dict = dict(p if isinstance(p, dict) else p.model_dump())
        eid = p_dict.get("employee_id")
        p_dict["payment_status_label"] = status_map.get(p_dict.get("payment_status"), p_dict.get("payment_status"))
        p_dict["total_deduction"] = p_dict.get("total_deductions") or p_dict.get("total_deduction") or 0.0
        p_dict["extra_commission_amount"] = float(p_dict.get("extra_commission_amount") or 0.0)
        p_dict["extra_bonus_amount"] = float(p_dict.get("extra_bonus_amount") or 0.0)
        p_dict["system_bonus_amount"] = float(p_dict.get("system_bonus_amount") or 0.0)
        p_dict["import_note"] = ov_note_map.get(eid) or ""
        excel_data.append(p_dict)

        meta_table_rows.append([
            str(p_dict.get("employee_code") or "").strip().upper(),
            float(p_dict.get("actual_working_days") or 0.0),
            float(p_dict.get("paid_leave_days") or 0.0),
            float(p_dict.get("holiday_paid_days") or 0.0),
            "true" if ov_att_flag_map.get(eid, False) else "false",
        ])

    meta_kv = {
        "schema_version": "2",
        "source_type": "PAYROLL_EXPORT",
        "salary_period": period,
        "template_stamp": template_stamp,
        "standard_working_days": str(float(std_val or 26.0)),
        "exported_at": datetime.now().isoformat(),
    }

    file_stream = create_styled_excel(
        company_name=(await get_company_profile(db)).get("name"),
        title=f"BẢNG LƯƠNG NHÂN SỰ TOÀN CHUỖI - KỲ {period}",
        subtitle=f"Thời điểm xuất: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')} | Đơn vị: VNĐ | Có thể chỉnh sửa trực tiếp các cột tô xanh dương và nạp lại ở chức năng Nhập Excel",
        columns=columns,
        data=excel_data,
        include_totals=True,
        total_keys=total_keys,
        sheet_name=f"Bang_Luong_{period}",
        editable_keys=editable_keys,
        meta_kv=meta_kv,
        meta_table_headers=["employee_code", "base_actual_days", "base_paid_leave", "base_holiday_paid", "has_existing_override"],
        meta_table_rows=meta_table_rows,
    )

    filename = f"Bang_Luong_TechZone_{period}.xlsx"
    return StreamingResponse(
        file_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Bảng lương năm" — Nút "Xuất Excel" ("Xuất bảng tổng hợp thu nhập năm ra file Excel") trên "Quản lý bảng lương" (PayrollPage.tsx) & "Thu nhập & hợp đồng của tôi" (MyPayslipPage.tsx)
# Tham số trả về: StreamingResponse (file .xlsx bảng tổng hợp thu nhập năm 12 tháng của 1 nhân viên hoặc toàn chuỗi).
# ==============================================================================
@router.get("/export/annual/excel", summary="Xuất bảng lương năm ra file Excel (.xlsx) chuẩn TechZone")
async def export_annual_payroll_excel(
    year: Optional[str] = Query("2026", description="Năm thống kê (YYYY)"),
    employee_id: Optional[int] = Query(None, description="Mã nhân viên (nếu xuất riêng cho 1 nhân sự)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_roles(["DIRECTOR", "HR_MANAGER", "STORE_MANAGER", "EMPLOYEE"])),
    db: AsyncSession = Depends(get_db)
):
    roles = current_user.get("roles", [])
    status_map = {"DRAFT": "Bản nháp", "CONFIRMED": "Đã duyệt", "PAID": "Đã chi trả"}

    target_emp_id = employee_id
    if "EMPLOYEE" in roles and not any(r in roles for r in ["HR_MANAGER", "DIRECTOR", "STORE_MANAGER"]):
        target_emp_id = current_user.get("employee_id")

    # Chỉ HR/Giám đốc/Admin được xuất quyết toán nhiều người; CHT bị khóa vào cửa hàng của mình.
    if not any(r in roles for r in ["HR_MANAGER", "DIRECTOR"]):
        if "STORE_MANAGER" in roles:
            if not current_user.get("store_id") or (store_id is not None and store_id != current_user["store_id"]):
                raise HTTPException(status_code=403, detail="Bạn chỉ được xuất lương cửa hàng mình quản lý")
            store_id = current_user["store_id"]
        elif not target_emp_id:
            raise HTTPException(status_code=403, detail="Tài khoản chưa liên kết hồ sơ nhân viên")

    if target_emp_id:
        annual_data = await get_annual_salary(employee_id=target_emp_id, year=year, current_user=current_user, db=db)
        monthly_records = annual_data.get("monthly_records", [])
        emp_info = annual_data.get("employee", {})
        if not monthly_records:
            raise HTTPException(status_code=404, detail=f"Không có dữ liệu bảng lương năm {year} của nhân sự {emp_info.get('full_name', '')}")

        columns = [
            {"key": "salary_period_label", "title": "Kỳ lương", "width": 14, "align": "center"},
            {"key": "standard_working_days", "title": "Công chuẩn", "width": 13, "format": "number"},
            {"key": "actual_working_days", "title": "Công thực tế", "width": 13, "format": "number"},
            {"key": "paid_leave_days", "title": "Phép có lương", "width": 14, "format": "number"},
            {"key": "holiday_paid_days", "title": "Nghỉ Lễ có lương", "width": 16, "format": "number"},
            {"key": "contract_salary", "title": "Lương Hợp đồng", "width": 18, "format": "currency"},
            {"key": "time_deduction_amount", "title": "Trừ thời gian", "width": 16, "format": "currency"},
            {"key": "actual_base_salary", "title": "Lương CB thực tế", "width": 18, "format": "currency"},
            {"key": "position_allowance", "title": "PC Chức vụ", "width": 15, "format": "currency"},
            {"key": "seniority_allowance", "title": "PC Thâm niên", "width": 15, "format": "currency"},
            {"key": "meal_transport_allowance", "title": "PC Cơm xe", "width": 15, "format": "currency"},
            {"key": "project_allowance", "title": "PC Dự án", "width": 15, "format": "currency"},
            {"key": "commission_amount", "title": "Hoa hồng", "width": 16, "format": "currency"},
            {"key": "bonus_amount", "title": "Tiền thưởng", "width": 16, "format": "currency"},
            {"key": "overtime_salary", "title": "Lương tăng ca (OT)", "width": 18, "format": "currency"},
            {"key": "gross_income", "title": "TỔNG GROSS", "width": 20, "format": "currency"},
            {"key": "total_insurance", "title": "Bảo hiểm (10.5%)", "width": 18, "format": "currency"},
            {"key": "personal_income_tax", "title": "Thuế TNCN", "width": 16, "format": "currency"},
            {"key": "penalty_deduction", "title": "Phạt trễ", "width": 14, "format": "currency"},
            {"key": "absent_penalty_deduction", "title": "Phạt vắng K.P", "width": 16, "format": "currency"},
            {"key": "total_deduction", "title": "Tổng giảm trừ", "width": 18, "format": "currency"},
            {"key": "net_salary", "title": "THỰC LĨNH (NET)", "width": 22, "format": "currency"},
            {"key": "payment_status_label", "title": "Trạng thái", "width": 14, "align": "center"}
        ]

        total_keys = [
            "contract_salary", "time_deduction_amount", "actual_base_salary",
            "position_allowance", "seniority_allowance", "meal_transport_allowance", "project_allowance",
            "commission_amount", "bonus_amount", "overtime_salary",
            "gross_income", "total_insurance", "personal_income_tax", "penalty_deduction", "absent_penalty_deduction",
            "total_deduction", "net_salary"
        ]

        excel_data = []
        for r in monthly_records:
            r_copy = dict(r)
            r_copy["salary_period_label"] = f"Tháng {r_copy.get('salary_period', '')}"
            r_copy["payment_status_label"] = status_map.get(r_copy.get("payment_status"), r_copy.get("payment_status"))
            r_copy["total_deduction"] = r_copy.get("total_deductions") or r_copy.get("total_deduction") or 0.0
            excel_data.append(r_copy)

        emp_code = emp_info.get("employee_code", f"NV{target_emp_id}")
        emp_name = emp_info.get("full_name", "")
        file_stream = create_styled_excel(
            company_name=(await get_company_profile(db)).get("name"),
            title=f"BẢNG TỔNG HỢP THU NHẬP NĂM {year} - {emp_name} ({emp_code})",
            subtitle=f"Chức vụ: {emp_info.get('position_name', '-')} • Đơn vị: {emp_info.get('store_name', '-')} • MST: {emp_info.get('tax_code') or 'Chưa có'} • Thời điểm xuất: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}",
            columns=columns,
            data=excel_data,
            include_totals=True,
            total_keys=total_keys
        )
        filename = f"Bang_Luong_Nam_{year}_{emp_code}.xlsx"
        return StreamingResponse(
            file_stream,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )

    # Nếu không chọn nhân sự cụ thể (Quản lý xuất toàn chuỗi cả năm)
    query = """
        SELECT e.employee_id, e.employee_code, e.full_name as employee_name,
               s.store_name, pos.position_name,
               COUNT(p.payroll_id) as total_paid_months,
               COALESCE(SUM(p.contract_salary), 0) as total_contract_salary,
               COALESCE(SUM(p.gross_income), 0) as total_gross_income,
               COALESCE(SUM(p.net_salary), 0) as total_net_salary,
               COALESCE(SUM(p.total_insurance), 0) as total_insurance,
               COALESCE(SUM(p.total_deductions), 0) as total_deduction
        FROM employees e
        LEFT JOIN stores s ON e.store_id = s.store_id
        JOIN positions pos ON e.position_id = pos.position_id
        JOIN payrolls p ON e.employee_id = p.employee_id
        WHERE p.salary_period LIKE :year_prefix AND p.payment_status IN ('CONFIRMED', 'PAID')
    """
    params = {"year_prefix": f"{year}-%"}
    if store_id:
        query += " AND e.store_id = :store_id"
        params["store_id"] = store_id

    query += " GROUP BY e.employee_id, e.employee_code, e.full_name, s.store_name, pos.position_name ORDER BY s.store_name ASC, e.employee_code ASC"
    res = await db.execute(text(query), params)
    all_emp_rows = [dict(r) for r in res.mappings().all()]
    if not all_emp_rows:
        raise HTTPException(status_code=404, detail=f"Không có dữ liệu quyết toán lương năm {year}")

    columns = [
        {"key": "employee_code", "title": "Mã NV", "width": 12, "align": "center"},
        {"key": "employee_name", "title": "Họ và Tên", "width": 24},
        {"key": "store_name", "title": "Cửa hàng / Đơn vị", "width": 22},
        {"key": "position_name", "title": "Chức vụ", "width": 18},
        {"key": "total_paid_months", "title": "Số tháng chốt", "width": 15, "format": "number"},
        {"key": "total_contract_salary", "title": "Tổng Lương HĐ", "width": 18, "format": "currency"},
        {"key": "total_gross_income", "title": "TỔNG GROSS CẢ NĂM", "width": 22, "format": "currency"},
        {"key": "total_insurance", "title": "Trích nộp BHXH", "width": 18, "format": "currency"},
        {"key": "total_deduction", "title": "Tổng giảm trừ", "width": 18, "format": "currency"},
        {"key": "total_net_salary", "title": "TỔNG THỰC LĨNH (NET)", "width": 24, "format": "currency"}
    ]
    total_keys = [
        "total_paid_months", "total_contract_salary", "total_gross_income",
        "total_insurance", "total_deduction", "total_net_salary"
    ]

    file_stream = create_styled_excel(
        company_name=(await get_company_profile(db)).get("name"),
        title=f"BẢNG TỔNG HỢP THU NHẬP NĂM TOÀN CHUỖI TECHZONE - NĂM {year}",
        subtitle=f"Thời điểm xuất báo cáo: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')} - Đơn vị tiền tệ: VNĐ",
        columns=columns,
        data=all_emp_rows,
        include_totals=True,
        total_keys=total_keys
    )
    filename = f"Bang_Luong_Nam_Toan_Chuoi_{year}.xlsx"
    return StreamingResponse(
        file_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" — Nút "Xuất file CSV" ("Xuất bảng lương ra file CSV") (PayrollPage.tsx)
# Tham số trả về: Response (file .csv mã hóa UTF-8 BOM bảng lương tháng).
# ==============================================================================
@router.get("/export/csv", summary="Xuất bảng lương tháng ra file CSV (UTF-8 BOM)")
async def export_payroll_csv(
    period: Optional[str] = Query("2026-09", description="Kỳ lương (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_roles(["DIRECTOR", "HR_MANAGER", "STORE_MANAGER", "EMPLOYEE"])),
    db: AsyncSession = Depends(get_db)
):
    payrolls = await list_payrolls(period=period, employee_id=None, store_id=store_id, payment_status=None, current_user=current_user, db=db)
    if not payrolls:
        raise HTTPException(status_code=404, detail=f"Không có dữ liệu bảng lương trong kỳ {period}")

    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output)
    writer.writerow([
        "Mã NV", "Họ và Tên", "Cửa hàng", "Chức vụ", "Kỳ lương",
        "Công chuẩn", "Công thực tế", "Phép có lương", "Nghỉ Lễ có lương", "Nghỉ thai sản",
        "Lương HĐ", "Trừ thời gian", "Lương CB thực", "Phụ cấp CV",
        "Phụ cấp Thâm niên", "Phụ cấp Dự án", "PC đặc thù", "Phụ cấp Cơm xe", "Hoa hồng",
        "Tổng thưởng", "Lương Gross", "Bảo hiểm 10.5%", "Phạt trễ", "Phạt vắng K.P", "Khấu trừ vi phạm", "Tổng khấu trừ",
        "Trợ cấp BHXH", "Thực lĩnh Net", "Trạng thái"
    ])

    for p in payrolls:
        p_dict = p if isinstance(p, dict) else p.model_dump()
        writer.writerow([
            p_dict.get("employee_code"), p_dict.get("employee_name"), p_dict.get("store_name") or "Trụ sở",
            p_dict.get("position_name"), p_dict.get("salary_period"),
            p_dict.get("standard_working_days"), p_dict.get("actual_working_days"),
            p_dict.get("paid_leave_days"), p_dict.get("holiday_paid_days"), p_dict.get("maternity_leave_days"),
            p_dict.get("contract_salary"), p_dict.get("time_deduction_amount"), p_dict.get("actual_base_salary"),
            p_dict.get("position_allowance"), p_dict.get("seniority_allowance"), p_dict.get("project_allowance"), p_dict.get("extra_allowance_amount"),
            p_dict.get("meal_transport_allowance"), p_dict.get("commission_amount"), p_dict.get("bonus_amount"),
            p_dict.get("gross_income"), p_dict.get("total_insurance"), p_dict.get("penalty_deduction"), p_dict.get("absent_penalty_deduction"), p_dict.get("extra_penalty_amount"),
            p_dict.get("total_deduction"), p_dict.get("maternity_bhxh_benefit"), p_dict.get("net_salary"), p_dict.get("payment_status")
        ])

    csv_bytes = output.getvalue().encode('utf-8')
    filename = f"Bang_Luong_TechZone_{period}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý bảng lương" — Nhãn "Thời gian tính lương toàn kỳ gần nhất" (PayrollPage.tsx)
# Tham số trả về: dict gồm: salary_period, calculated_at (timestamp lần tính gần nhất hoặc None).
# ==============================================================================
@router.get("/calculation-runs/{period}", summary="Thời điểm tính lương toàn chuỗi gần nhất")
async def get_calculation_run(
    period: str,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    ts = (await db.execute(text('SELECT calculated_at FROM payroll_calculation_runs WHERE salary_period=:p'),
                           {"p": period})).scalar_one_or_none()
    return {"salary_period": period, "calculated_at": ts}


# ===================================================================================
# 6. PAYROLL BY ID (DYNAMIC PATH PARAMETER - MUST BE AT THE BOTTOM)
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "In Phiếu Lương (PDF)" / "In phiếu lương tháng này" -> Bản in A4 "PHIẾU THANH TOÁN TIỀN LƯƠNG" ("I. THÔNG TIN NHÂN SỰ THỤ HƯỞNG", "II. THỐNG KÊ NGÀY CÔNG & CHẾ ĐỘ NGHỈ PHÉP", "III. CHI TIẾT THU NHẬP & CÁC KHOẢN KHẤU TRỪ") (PayrollPage.tsx, MyPayslipPage.tsx, Mobile payroll.tsx)
# Tham số trả về: dict gồm: payroll_id, payroll_code, generated_date, created_at, company, payslip_title, salary_period, manual_adjustment, employee, attendance, attendance_summary, earnings, deductions, summary (contract_salary, time_deduction_amount, actual_base_salary, actual_base_salary_formula, gross_income, total_insurance, total_deduction, total_deductions, net_salary, net_salary_in_words, payment_status, payment_date).
# ==============================================================================
@router.get("/{payroll_id}/payslip", summary="Dữ liệu chuẩn in Phiếu lương tháng A4 có đọc số tiền bằng chữ tiếng Việt (Rubric III.3.2.4)")
async def get_printable_payslip(
    payroll_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Trả về bộ dữ liệu hoàn chỉnh để render bản in Phiếu lương A4 chuẩn hóa doanh nghiệp:
    Thông tin công ty, chi nhánh, thông tin nhân viên, tài khoản ngân hàng,
    bảng kê chi tiết thu nhập - giảm trừ, và số tiền thực lĩnh bằng chữ tiếng Việt.
    """
    res = await db.execute(text("""
        SELECT p.*, e.store_id, e.employee_code, e.full_name as employee_name, e.tax_code,
               e.bank_account_number, e.bank_name, e.identity_card, e.join_date,
               s.store_name, s.address as store_address, d.department_name, pos.position_name
        FROM payrolls p
        JOIN employees e ON p.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        JOIN departments d ON e.department_id = d.department_id
        JOIN positions pos ON e.position_id = pos.position_id
        WHERE p.payroll_id = :pid
    """), {"pid": payroll_id})
    row = res.mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy bảng lương")

    roles = current_user.get("roles", [])
    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        own_store = "STORE_MANAGER" in roles and current_user.get("store_id") is not None and row["store_id"] == current_user.get("store_id")
        if not own_store and row["employee_id"] != current_user.get("employee_id"):
            raise HTTPException(status_code=403, detail="Bạn chỉ có thể in phiếu lương của chính mình")

    if row["payment_status"] not in ("CONFIRMED", "PAID"):
        raise HTTPException(409, "Phiếu lương chưa được duyệt. Chỉ phát hành bản in sau khi duyệt chính thức.")

    det_res = await db.execute(text("""
        SELECT detail_id, item_code, item_name, item_type, calculation_formula, amount, notes
        FROM payroll_details WHERE payroll_id = :pid
        ORDER BY detail_id ASC
    """), {"pid": payroll_id})
    details = det_res.mappings().all()

    metrics=(await db.execute(text('''SELECT COALESCE(SUM(a.actual_work_hours),0) AS actual_work_hours,
        COALESCE(SUM(a.late_minutes),0) AS late_minutes,
        COALESCE(COUNT(CASE WHEN a.late_minutes > 0 THEN 1 END),0) AS late_count,
        COALESCE(COUNT(CASE WHEN a.late_minutes > 15 THEN 1 END),0) AS penalized_late_count,
        COALESCE(SUM(a.early_minutes),0) AS early_minutes,
        COALESCE(SUM(a.overtime_hours),0) AS actual_overtime_hours,
        COALESCE(SUM(CASE WHEN ota.decision='APPROVED' THEN ota.approved_hours ELSE 0 END),0) AS approved_overtime_hours
        FROM attendances a LEFT JOIN attendance_overtime_approvals ota USING(attendance_id)
        WHERE a.employee_id=:emp AND to_char(a.work_date,'YYYY-MM')=:period'''),
        {'emp':row['employee_id'],'period':row['salary_period']})).mappings().one()
    has_run=(await db.execute(text('SELECT 1 FROM payroll_calculation_runs WHERE salary_period=:period'),
        {'period':row['salary_period']})).first()
    absent_meta = dict(row)
    await attach_absent_breakdown_batch(db, [absent_meta])

    earnings = [d for d in details if d["item_type"] in ("EARNING", "ALLOWANCE", "BONUS")]
    deductions = [d for d in details if d["item_type"] == "DEDUCTION"]
    bhxh_benefits = [
        {**dict(d), "name": d["item_name"], "amount": float(d["amount"] or 0)}
        for d in details if d["item_type"] == "BHXH_BENEFIT"
    ]

    net_val = float(row["net_salary"] or 0)
    net_in_words = currency_to_vietnamese_words(net_val)

    # Chi tiết hóa các khoản giảm trừ nếu cần hiển thị chi tiết BHXH 8%, BHYT 1.5%, BHTN 1%
    final_deductions = []
    has_broken_insurance = any(d.get("item_code") in ("BHXH", "BHYT", "BHTN") for d in deductions)
    has_lumped_insurance = any(d.get("item_code") == "INSURANCE" for d in deductions)

    for d in deductions:
        if has_lumped_insurance and d.get("item_code") == "INSURANCE":
            continue
        d_dict = dict(d)
        d_dict["name"] = d["item_name"]
        d_dict["amount"] = float(d["amount"] or 0)
        final_deductions.append(d_dict)

    # Nếu có bảo hiểm và chưa được bóc tách riêng từng dòng
    tot_ins = float(row.get("total_insurance") or 0)
    if not has_broken_insurance and tot_ins > 0:
        bhyt_rate_val = 0.015
        bhxh_rate_val = 0.08
        bhtn_rate_val = 0.01
        try:
            rates_res = await db.execute(text("""
                SELECT setting_key, numeric_value FROM payroll_policy_settings 
                WHERE setting_key IN ('BHXH_EMPLOYEE_RATE', 'BHYT_EMPLOYEE_RATE', 'BHTN_EMPLOYEE_RATE') AND is_active = TRUE
            """))
            for rk in rates_res.fetchall():
                if rk[0] == 'BHYT_EMPLOYEE_RATE': bhyt_rate_val = float(rk[1])
                elif rk[0] == 'BHXH_EMPLOYEE_RATE': bhxh_rate_val = float(rk[1])
                elif rk[0] == 'BHTN_EMPLOYEE_RATE': bhtn_rate_val = float(rk[1])
        except Exception:
            pass
        tot_rate = bhxh_rate_val + bhyt_rate_val + bhtn_rate_val or 0.105
        bhxh = round(tot_ins * bhxh_rate_val / tot_rate, 2)
        bhyt = round(tot_ins * bhyt_rate_val / tot_rate, 2)
        bhtn = round(tot_ins * bhtn_rate_val / tot_rate, 2)
        if bhxh > 0:
            final_deductions.append({
                "item_code": "BHXH",
                "item_name": f"Bảo hiểm Xã hội (BHXH {bhxh_rate_val*100:.1f}%)",
                "name": f"Bảo hiểm Xã hội (BHXH {bhxh_rate_val*100:.1f}%)",
                "item_type": "DEDUCTION",
                "calculation_formula": f"{bhxh_rate_val*100:.1f}% lương đóng bảo hiểm bắt buộc",
                "amount": bhxh
            })
        if bhyt > 0:
            final_deductions.append({
                "item_code": "BHYT",
                "item_name": f"Bảo hiểm Y tế (BHYT {bhyt_rate_val*100:.1f}%)",
                "name": f"Bảo hiểm Y tế (BHYT {bhyt_rate_val*100:.1f}%)",
                "item_type": "DEDUCTION",
                "calculation_formula": f"{bhyt_rate_val*100:.1f}% lương đóng bảo hiểm bắt buộc",
                "amount": bhyt
            })
        if bhtn > 0:
            final_deductions.append({
                "item_code": "BHTN",
                "item_name": f"Bảo hiểm Thất nghiệp (BHTN {bhtn_rate_val*100:.1f}%)",
                "name": f"Bảo hiểm Thất nghiệp (BHTN {bhtn_rate_val*100:.1f}%)",
                "item_type": "DEDUCTION",
                "calculation_formula": f"{bhtn_rate_val*100:.1f}% lương đóng bảo hiểm bắt buộc",
                "amount": bhtn
            })

    # Thuế TNCN nếu có
    pit_amount = float(row.get("personal_income_tax") or 0)
    has_pit = any(d.get("item_code") == "PIT" for d in final_deductions)
    if not has_pit and pit_amount > 0:
        final_deductions.append({
            "item_code": "PIT",
            "item_name": "Thuế thu nhập cá nhân (TNCN)",
            "name": "Thuế thu nhập cá nhân (TNCN)",
            "item_type": "DEDUCTION",
            "calculation_formula": "Biểu lũy tiến từng phần Luật Thuế TNCN",
            "amount": pit_amount
        })

    final_earnings = []
    for e in earnings:
        e_dict = dict(e)
        e_dict["name"] = e["item_name"]
        e_dict["amount"] = float(e["amount"] or 0)
        final_earnings.append(e_dict)

    adjustment=(await db.execute(text('SELECT addition_amount,deduction_amount,reason FROM payroll_manual_adjustments WHERE payroll_id=:id'),{'id':payroll_id})).mappings().first()
    manual_add=float(adjustment['addition_amount']) if adjustment else 0
    manual_ded=float(adjustment['deduction_amount']) if adjustment else 0
    if manual_add:
        final_earnings.append({'item_code':'MANUAL_ADDITION','item_name':'Điều chỉnh cộng','name':'Điều chỉnh cộng',
            'item_type':'EARNING','calculation_formula':adjustment['reason'],'amount':manual_add})
    if manual_ded:
        final_deductions.append({'item_code':'MANUAL_DEDUCTION','item_name':'Điều chỉnh khấu trừ','name':'Điều chỉnh khấu trừ',
            'item_type':'DEDUCTION','calculation_formula':adjustment['reason'],'amount':manual_ded})

    # Tính toán chuẩn xác tổng thu nhập, tổng khấu trừ và thực lĩnh
    # A payslip is a presentation of the approved ledger, never a recalculation.
    calc_total_earnings = float(row["gross_income"] or 0)
    calc_total_deductions = float(row.get("total_deductions") or row.get("total_deduction") or 0)
    net_val = float(row["net_salary"] or 0)
    net_in_words = currency_to_vietnamese_words(net_val)

    period_str = str(row["salary_period"])
    period_parts = period_str.split('-')
    month_val = period_parts[1] if len(period_parts) > 1 else "09"
    year_val = period_parts[0] if len(period_parts) > 0 else "2026"

    current_time_str = datetime.now().strftime("%d/%m/%Y %H:%M")

    det_map = {d["item_code"]: float(d["amount"] or 0) for d in details}
    time_ded = det_map.get("BASE_SALARY_DEDUCTION", 0.0)
    contract_sal = float(row.get("contract_salary") or 0.0)
    actual_base = max(0.0, contract_sal - time_ded)

    return {
        "payroll_id": row["payroll_id"],
        "payroll_code": f"PL-{period_str}-{str(row['payroll_id']).zfill(4)}",
        "generated_date": current_time_str,
        "created_at": str(row.get("payment_date") or date.today().strftime("%d/%m/%Y")),
        "company": await get_company_profile(db),
        "payslip_title": f"PHIẾU LƯƠNG THÁNG {month_val}/{year_val}",
        "salary_period": row["salary_period"],
        "manual_adjustment": {"addition_amount":manual_add,"deduction_amount":manual_ded,
            "reason":adjustment['reason'] if adjustment else None},
        "employee": {
            "employee_id": row["employee_id"],
            "employee_code": row["employee_code"],
            "full_name": row["employee_name"],
            "department_name": row["department_name"],
            "position_name": row["position_name"],
            "position": row["position_name"],
            "store_name": row["store_name"] or "Chưa phân công",
            "bank_account": row["bank_account_number"] or "Chưa cập nhật",
            "bank_account_no": row["bank_account_number"] or "Chưa cập nhật",
            "bank_name": row["bank_name"] or "Chưa cập nhật",
            "tax_code": row["tax_code"] or "Chưa cập nhật"
        },
        "attendance": {
            "standard_working_days": float(row["standard_working_days"] if row["standard_working_days"] is not None else 26.0),
            "daily_standard_hours": float(row["daily_standard_hours"] if row.get("daily_standard_hours") is not None else 8.00),
            "actual_working_days": float(row["actual_working_days"] if row["actual_working_days"] is not None else 0),
            "paid_leave_days": float(row["paid_leave_days"] if row["paid_leave_days"] is not None else 0),
            "holiday_paid_days": float(row["holiday_paid_days"] if row.get("holiday_paid_days") is not None else 0),
            "maternity_leave_days": float(row["maternity_leave_days"] if row.get("maternity_leave_days") is not None else 0),
            "maternity_calendar_days": float(row["maternity_calendar_days"] if row.get("maternity_calendar_days") is not None else 0),
            "is_insurance_exempt": bool(row.get("is_insurance_exempt")),
            "unpaid_leave_days": float(row["unpaid_leave_days"] if row["unpaid_leave_days"] is not None else 0),
            "absent_days": float(row["absent_days"] if row.get("absent_days") is not None else 0),
            "confirmed_absent_days": int(absent_meta.get("confirmed_absent_days") or 0),
            "confirmed_absent_dates": absent_meta.get("confirmed_absent_dates") or [],
            "pre_join_days": int(absent_meta.get("pre_join_days") or 0),
            "post_resign_days": int(absent_meta.get("post_resign_days") or 0),
            "join_date": str(absent_meta["join_date"]) if absent_meta.get("join_date") else None,
            "resignation_date": str(absent_meta["resignation_date"]) if absent_meta.get("resignation_date") else None,
            "unworked_hours": float(row["unworked_hours"] if row["unworked_hours"] is not None else 0),
            "actual_work_hours": float(metrics['actual_work_hours']),
            "late_minutes": int(metrics['late_minutes']),
            "late_count": int(metrics['late_count']),
            "penalized_late_count": int(metrics['penalized_late_count']),
            "early_minutes": int(metrics['early_minutes']),
            "actual_overtime_hours": float(metrics['actual_overtime_hours']),
            "approved_overtime_hours": float(metrics['approved_overtime_hours']),
            "ot_source": "APPROVED" if has_run else "LEGACY_UNVERIFIED"
        },
        "attendance_summary": {
            "standard_working_days": float(row["standard_working_days"] if row["standard_working_days"] is not None else 26.0),
            "daily_standard_hours": float(row["daily_standard_hours"] if row.get("daily_standard_hours") is not None else 8.00),
            "actual_working_days": float(row["actual_working_days"] if row["actual_working_days"] is not None else 0),
            "paid_leave_days": float(row["paid_leave_days"] if row["paid_leave_days"] is not None else 0),
            "holiday_paid_days": float(row["holiday_paid_days"] if row.get("holiday_paid_days") is not None else 0),
            "maternity_leave_days": float(row["maternity_leave_days"] if row.get("maternity_leave_days") is not None else 0),
            "maternity_calendar_days": float(row["maternity_calendar_days"] if row.get("maternity_calendar_days") is not None else 0),
            "is_insurance_exempt": bool(row.get("is_insurance_exempt")),
            "unpaid_leave_days": float(row["unpaid_leave_days"] if row["unpaid_leave_days"] is not None else 0),
            "absent_days": float(row["absent_days"] if row.get("absent_days") is not None else 0),
            "confirmed_absent_days": int(absent_meta.get("confirmed_absent_days") or 0),
            "confirmed_absent_dates": absent_meta.get("confirmed_absent_dates") or [],
            "pre_join_days": int(absent_meta.get("pre_join_days") or 0),
            "post_resign_days": int(absent_meta.get("post_resign_days") or 0),
            "join_date": str(absent_meta["join_date"]) if absent_meta.get("join_date") else None,
            "resignation_date": str(absent_meta["resignation_date"]) if absent_meta.get("resignation_date") else None,
            "unworked_hours": float(row["unworked_hours"] if row["unworked_hours"] is not None else 0)
        },
        "earnings": final_earnings,
        "deductions": final_deductions,
        "bhxh_benefits": bhxh_benefits,
        "maternity_summary": {
            "maternity_leave_days": float(row.get("maternity_leave_days") or 0),
            "maternity_calendar_days": float(row.get("maternity_calendar_days") or 0),
            "maternity_bhxh_benefit": float(row.get("maternity_bhxh_benefit") or 0),
            "maternity_company_support": float(row.get("maternity_company_support") or 0),
            "bhxh_payout_mode": row.get("bhxh_payout_mode") or "COMPANY_ADVANCE",
            "is_insurance_exempt": bool(row.get("is_insurance_exempt")),
        },
        "summary": {
            "contract_salary": contract_sal,
            "time_deduction_amount": time_ded,
            "actual_base_salary": actual_base,
            "actual_base_salary_formula": _build_actual_base_salary_formula(
                contract_sal,
                float(row["standard_working_days"] if row["standard_working_days"] is not None else 26.0),
                float(row["actual_working_days"] if row["actual_working_days"] is not None else 0),
                float(row["paid_leave_days"] if row["paid_leave_days"] is not None else 0),
                float(row["holiday_paid_days"] if row.get("holiday_paid_days") is not None else 0),
                time_ded,
                next((d.get("calculation_formula") for d in details if d.get("item_code") == "BASE_SALARY_DEDUCTION"), None),
            ),
            "gross_income": float(calc_total_earnings),
            "total_insurance": float(row.get("total_insurance") or 0),
            "total_deduction": float(calc_total_deductions),
            "total_deductions": float(calc_total_deductions),
            "net_salary": float(net_val),
            "net_salary_in_words": net_in_words,
            "payment_status": row["payment_status"],
            "payment_date": str(row["payment_date"]) if row["payment_date"] else None
        }
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Xem chi tiết phiếu lương" / "Xem chi tiết cách tính lương" -> Subform chi tiết 12+ dòng cấu phần trên "Quản lý bảng lương" (PayrollPage.tsx) & "Thu nhập & hợp đồng của tôi" (MyPayslipPage.tsx)
# Tham số trả về: PayrollOut (chi tiết 1 phiếu lương kèm đầy đủ cấu phần details và project_allowance_items).
# ==============================================================================
@router.get("/{payroll_id}", response_model=PayrollOut, summary="Xem chi tiết phiếu lương tháng và giải trình công thức (Rubric III.3.2.3)")
async def get_payroll_detail(
    payroll_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    query = text("""
        SELECT p.payroll_id, p.employee_id, e.employee_code, e.full_name as employee_name,
               s.store_name, pos.position_name, e.join_date, p.salary_period,
               p.standard_working_days, p.actual_working_days, p.paid_leave_days,
               COALESCE(p.holiday_paid_days, 0) AS holiday_paid_days, p.unpaid_leave_days,
               COALESCE(p.maternity_leave_days, 0) AS maternity_leave_days,
               COALESCE(p.maternity_calendar_days, 0) AS maternity_calendar_days,
               COALESCE(p.maternity_bhxh_benefit, 0) AS maternity_bhxh_benefit,
               COALESCE(p.maternity_company_support, 0) AS maternity_company_support,
               COALESCE(p.bhxh_payout_mode, 'COMPANY_ADVANCE') AS bhxh_payout_mode,
               COALESCE(p.is_insurance_exempt, FALSE) AS is_insurance_exempt,
               p.absent_days, COALESCE(p.daily_standard_hours, 8.00) AS daily_standard_hours,
               p.unworked_hours,
               p.contract_salary,
               COALESCE(p.total_earnings, p.gross_income) AS total_earnings,
               COALESCE(p.total_allowances, 0) AS total_allowances,
               COALESCE(p.total_bonuses, 0) AS total_bonuses,
               COALESCE(p.total_insurance, 0) AS total_insurance,
               COALESCE(p.total_deductions, 0) AS total_deductions,
               p.gross_income, p.net_salary, p.payment_status, p.payment_date
        FROM payrolls p
        JOIN employees e ON p.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        JOIN positions pos ON e.position_id = pos.position_id
        WHERE p.payroll_id = :pid
    """)
    res = await db.execute(query, {"pid": payroll_id})
    pr = res.mappings().first()
    if not pr:
        raise HTTPException(status_code=404, detail="Không tìm thấy bảng lương")

    roles = current_user.get("roles", [])
    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if "STORE_MANAGER" in roles:
            emp_res = await db.execute(text("SELECT store_id FROM employees WHERE employee_id = :eid"), {"eid": pr["employee_id"]})
            emp_store = emp_res.scalar()
            if emp_store != current_user.get("store_id") and pr["employee_id"] != current_user.get("employee_id"):
                raise HTTPException(status_code=403, detail="Bạn không thể xem phiếu lương của nhân viên chi nhánh khác")
        else:
            if pr["employee_id"] != current_user.get("employee_id"):
                raise HTTPException(status_code=403, detail="Bạn chỉ có thể xem phiếu lương của chính mình")
        # Ngoài HR/Giám đốc, chỉ phiếu đã duyệt mới được xem (bản nháp có thể còn sai số).
        if pr['payment_status'] not in ('CONFIRMED', 'PAID'):
            raise HTTPException(403, 'Phiếu lương chưa được duyệt')

    pr_dict = dict(pr)
    attendance_summary=(await db.execute(text('''SELECT COUNT(DISTINCT a.work_date) FILTER (WHERE a.check_in_time IS NOT NULL) AS attendance_actual_days,
        COALESCE(SUM(a.actual_work_hours),0) AS attendance_hours,COALESCE(SUM(CASE WHEN a.late_minutes > 15 THEN a.late_minutes ELSE 0 END),0) AS attendance_late_minutes,
        COALESCE(SUM(a.early_minutes),0) AS attendance_early_minutes,COALESCE(SUM(a.overtime_hours),0) AS attendance_actual_overtime_hours,
        COALESCE(SUM(CASE WHEN ota.decision='APPROVED' THEN ota.approved_hours ELSE 0 END),0) AS attendance_approved_overtime_hours
        FROM attendances a LEFT JOIN attendance_overtime_approvals ota USING(attendance_id)
        WHERE a.employee_id=:employee AND to_char(a.work_date,'YYYY-MM')=:period'''),
        {'employee':pr['employee_id'],'period':pr['salary_period']})).mappings().one()
    pr_dict.update(dict(attendance_summary))
    adjustment=(await db.execute(text('SELECT addition_amount,deduction_amount,reason FROM payroll_manual_adjustments WHERE payroll_id=:id'),{'id':payroll_id})).mappings().first()
    pr_dict.update({'manual_addition':float(adjustment['addition_amount']) if adjustment else 0,
                    'manual_deduction':float(adjustment['deduction_amount']) if adjustment else 0,
                    'adjustment_reason':adjustment['reason'] if adjustment else None})
    det_res = await db.execute(text("""
        SELECT detail_id, item_code, item_name, item_type, calculation_formula, amount, notes
        FROM payroll_details WHERE payroll_id = :pid
        ORDER BY detail_id ASC
    """), {"pid": payroll_id})
    details_list = [dict(d) for d in det_res.mappings().all()]
    pr_dict["details"] = details_list
    populate_payroll_breakdown_from_details(pr_dict, details_list)
    await attach_project_allowance_items_batch(db, [pr_dict])
    await attach_absent_breakdown_batch(db, [pr_dict])

    return pr_dict


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tooltip giải trình giờ công, đi trễ/về sớm & khấu trừ thời gian trên Subform chi tiết phiếu lương (PayrollPage.tsx, MyPayslipPage.tsx, PayslipHoverItem.tsx)
# Tham số trả về: dict gồm: payroll_id, late_tolerance_minutes, holiday_paid_days, required_hours, payable_hours, present_hours, unworked_hours, in_shift_short_hours, sessions (danh sách chi tiết từng ca công).
# ==============================================================================
@router.get("/{payroll_id}/time-breakdown", summary="Giải trình giờ được tính lương theo từng ca (cùng quy tắc sp_generate_monthly_payroll)")
async def get_payroll_time_breakdown(
    payroll_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    from app.api.v1.endpoints.operations import enrich_session_record

    pr = await get_payroll_detail(payroll_id, current_user, db)  # kiểm tra quyền xem như phiếu lương
    tolerance = float((await db.execute(text(
        "SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key='LATE_TOLERANCE_MINUTES' AND is_active=TRUE"
    ))).scalar() or 15)
    # payable_hours lấy từ chính fn_attendance_payable_hours (tham số giống hệt SP) nên khớp bảng lương;
    # các thành phần (nghỉ giữa ca, ân hạn, OT, vượt ca) lấy từ enrich_session_record của bảng công.
    rows = [dict(r) for r in (await db.execute(text('''
        SELECT a.attendance_id, a.work_date, a.check_in_time, a.check_out_time, a.actual_work_hours,
               a.late_minutes, a.early_minutes, a.overtime_hours, a.status, a.attendance_context,
               COALESCE(sh.shift_name, a.attendance_context->'actual'->>'shift_name') AS shift_name,
               COALESCE(sh.start_time, NULLIF(a.attendance_context->'actual'->>'start_time','')::TIME) AS scheduled_start,
               COALESCE(sh.end_time, NULLIF(a.attendance_context->'actual'->>'end_time','')::TIME) AS scheduled_end,
               COALESCE(sh.work_hours, NULLIF(a.attendance_context->'actual'->>'work_hours','')::NUMERIC) AS scheduled_hours,
               COALESCE(NULLIF(a.attendance_context->'actual'->>'break_minutes','')::INTEGER, sh.break_minutes) AS break_minutes,
               COALESCE(ota.approved_hours, 0) AS approved_ot_hours,
               (h.holiday_date IS NOT NULL) AS is_holiday,
               h.holiday_name,
               public.fn_attendance_payable_hours(
                   a.attendance_context, a.actual_work_hours, a.check_in_time, a.check_out_time, a.late_minutes,
                   COALESCE(sh.work_hours, NULLIF(a.attendance_context->'actual'->>'work_hours','')::NUMERIC),
                   ota.approved_hours, :tol, a.work_date,
                   COALESCE(sh.start_time, NULLIF(a.attendance_context->'actual'->>'start_time','')::TIME),
                   COALESCE(sh.end_time, NULLIF(a.attendance_context->'actual'->>'end_time','')::TIME),
                   COALESCE(NULLIF(a.attendance_context->'actual'->>'break_minutes','')::INTEGER, sh.break_minutes)
               ) AS sql_payable_hours
        FROM attendances a
        LEFT JOIN work_shifts sh ON sh.shift_id = a.shift_id
        LEFT JOIN attendance_overtime_approvals ota ON ota.attendance_id = a.attendance_id AND ota.decision = 'APPROVED'
        LEFT JOIN public.public_holidays h ON h.holiday_date = a.work_date
        WHERE a.employee_id = :emp AND to_char(a.work_date, 'YYYY-MM') = :period
        ORDER BY a.work_date, a.check_in_time, a.attendance_id
    '''), {"emp": pr["employee_id"], "period": pr["salary_period"], "tol": tolerance})).mappings().all()]

    sessions = []
    for r in rows:
        enrich_session_record(r, int(tolerance))
        is_hol = bool(r.get("is_holiday"))
        payable = 0.0 if is_hol else float(r["sql_payable_hours"] or 0)
        shift_hours = float(r["scheduled_hours"]) if r.get("scheduled_hours") else None
        sessions.append({
            "attendance_id": r["attendance_id"],
            "work_date": str(r["work_date"]),
            "shift_name": r.get("shift_name"),
            "scheduled_start": str(r["scheduled_start"])[:5] if r.get("scheduled_start") else None,
            "scheduled_end": str(r["scheduled_end"])[:5] if r.get("scheduled_end") else None,
            "shift_hours": shift_hours,
            "break_minutes": int(r["break_minutes"] or 0),
            "check_in_time": r["check_in_time"].isoformat() if r.get("check_in_time") else None,
            "check_out_time": r["check_out_time"].isoformat() if r.get("check_out_time") else None,
            "late_minutes": int(r["late_minutes"] or 0),
            "early_minutes": int(r["early_minutes"] or 0),
            "present_hours": r.get("raw_work_hours"),
            "in_shift_hours": r.get("in_shift_hours"),
            "outside_schedule_hours": r["outside_schedule_hours"],
            "break_deducted_hours": r["break_deducted_hours"],
            "grace_credit_hours": r["grace_credit_hours"],
            "ot_paid_hours": r["ot_paid_hours"],
            "over_cap_hours": r["over_cap_hours"],
            "payable_hours": round(payable, 2),
            "short_hours": 0.0 if is_hol else (round(max(0.0, shift_hours - payable), 2) if shift_hours else 0.0),
            "is_excluded": r["is_excluded"],
            "payroll_hold": r["payroll_hold"],
            "is_holiday": is_hol,
            "holiday_name": r.get("holiday_name"),
        })

    daily = float(pr.get("daily_standard_hours") or 8)
    holiday_paid = float(pr.get("holiday_paid_days") or 0)
    required = round(
        max(0.0, float(pr.get("standard_working_days") or 0) - float(pr.get("paid_leave_days") or 0) - holiday_paid) * daily,
        2,
    )
    payable_total = round(sum(s["payable_hours"] for s in sessions), 2)
    return {
        "payroll_id": payroll_id,
        "late_tolerance_minutes": tolerance,
        "holiday_paid_days": holiday_paid,
        "required_hours": required,
        "payable_hours": payable_total,
        "present_hours": round(sum(float(s["present_hours"] or 0) for s in sessions), 2),
        "unworked_hours": float(pr.get("unworked_hours") or 0),
        "in_shift_short_hours": round(sum(s["short_hours"] for s in sessions if s["payable_hours"] > 0 and not s["is_holiday"]), 2),
        "sessions": sessions,
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Subform phiếu nháp — Nút "Điều chỉnh" ("Điều chỉnh lương nháp") -> Modal "Điều chỉnh lương" ("Khoản cộng thêm (VNĐ)", "Khoản khấu trừ thêm (VNĐ)", "Lý do / chứng từ tham chiếu") -> Nút "Lưu điều chỉnh" (PayrollPage.tsx, PayrollAdjustmentDialog.tsx)
# Tham số trả về: dict gồm: payroll_id, addition_amount, deduction_amount, reason, message.
# ==============================================================================
@router.put("/{payroll_id}/adjustments", summary="Điều chỉnh khoản cộng/trừ trên phiếu lương nháp có lý do và audit")
async def update_payroll_adjustments(
    payroll_id: int,
    req: PayrollAdjustmentRequest,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db),
):
    if len(req.reason.strip()) < 5:
        raise HTTPException(422, "Lý do điều chỉnh cần ít nhất 5 ký tự")
    period = (await db.execute(text('SELECT salary_period FROM payrolls WHERE payroll_id=:id'), {'id': payroll_id})).scalar_one_or_none()
    if not period:
        raise HTTPException(404, "Không tìm thấy phiếu lương")
    await lock_payroll_period(db, period)
    row = (await db.execute(text('''SELECT p.payroll_id,p.salary_period,p.payment_status,p.gross_income,p.total_deductions,p.net_salary,
        adj.addition_amount,adj.deduction_amount,adj.reason FROM payrolls p
        LEFT JOIN payroll_manual_adjustments adj USING(payroll_id)
        WHERE p.payroll_id=:id FOR UPDATE OF p'''), {'id': payroll_id})).mappings().first()
    if not row:
        raise HTTPException(404, "Không tìm thấy phiếu lương")
    if row['payment_status'] != 'DRAFT':
        raise HTTPException(409, "Chỉ được điều chỉnh phiếu lương nháp. Phiếu đã duyệt/chi trả cần quy trình điều chỉnh riêng.")
    old_add = float(row['addition_amount'] or 0)
    old_ded = float(row['deduction_amount'] or 0)
    delta_add = req.addition_amount - old_add
    delta_ded = req.deduction_amount - old_ded
    await db.execute(text('''UPDATE payrolls SET gross_income=COALESCE(gross_income,0)+:add_delta,
        total_deductions=COALESCE(total_deductions,0)+:ded_delta,
        net_salary=COALESCE(net_salary,0)+:add_delta-:ded_delta,updated_at=clock_timestamp()
        WHERE payroll_id=:id'''), {'id': payroll_id,'add_delta':delta_add,'ded_delta':delta_ded})
    await db.execute(text('''INSERT INTO payroll_manual_adjustments(payroll_id,addition_amount,deduction_amount,reason,edited_by)
        VALUES(:id,:addition,:deduction,:reason,:user) ON CONFLICT(payroll_id) DO UPDATE SET
        addition_amount=EXCLUDED.addition_amount,deduction_amount=EXCLUDED.deduction_amount,
        reason=EXCLUDED.reason,edited_by=EXCLUDED.edited_by,updated_at=clock_timestamp()'''),
        {'id':payroll_id,'addition':req.addition_amount,'deduction':req.deduction_amount,
         'reason':req.reason.strip(),'user':current_user['user_id']})
    import json
    await db.execute(text('''INSERT INTO audit_logs(user_id,action,entity_name,entity_id,old_values,new_values, ip_address)
        VALUES(:user,'ADJUST_DRAFT_PAYROLL','payrolls',:id,CAST(:old AS jsonb),CAST(:new AS jsonb), :client_ip)''').bindparams(client_ip=client_ip_var.get()),
        {'user':current_user['user_id'],'id':str(payroll_id),
         'old':json.dumps({'addition_amount':old_add,'deduction_amount':old_ded,'reason':row['reason']}),
         'new':req.model_dump_json()})
    await db.commit()
    return {'payroll_id':payroll_id,'addition_amount':req.addition_amount,
        'deduction_amount':req.deduction_amount,'reason':req.reason.strip(),
        'message':'Đã cập nhật điều chỉnh phiếu lương nháp và ghi audit'}


# ==============================================================================
# [Võ Hoàng Bảo | UI] Subform từng phiếu — Nút "Duyệt" ("Duyệt phiếu lương", DRAFT -> CONFIRMED) & Nút "Chi trả" ("Xác nhận chi trả", CONFIRMED -> PAID) (PayrollPage.tsx)
# Tham số trả về: dict gồm: message, payroll (dict bản ghi phiếu lương sau khi cập nhật trạng thái).
# ==============================================================================
@router.put("/{payroll_id}/status", summary="Cập nhật trạng thái phiếu lương (DRAFT -> CONFIRMED -> PAID)")
async def update_payroll_status(
    payroll_id: int,
    req: PayrollStatusUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    valid_statuses = ("DRAFT", "CONFIRMED", "PAID")
    status_val = req.payment_status.upper()
    if status_val not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Trạng thái không hợp lệ. Cho phép: {valid_statuses}")

    payment_date = req.payment_date or (date.today() if status_val == "PAID" else None)
    period = (await db.execute(text("SELECT salary_period FROM payrolls WHERE payroll_id=:pid"), {"pid": payroll_id})).scalar_one_or_none()
    if period is None:
        raise HTTPException(404, "Không tìm thấy bảng lương")
    await lock_payroll_period(db, period)
    old_status = (await db.execute(text("SELECT payment_status FROM payrolls WHERE payroll_id=:pid FOR UPDATE"), {"pid": payroll_id})).scalar_one_or_none()
    if (old_status, status_val) not in (("DRAFT", "CONFIRMED"), ("CONFIRMED", "PAID")):
        raise HTTPException(409, "Chỉ cho phép DRAFT → CONFIRMED → PAID. Không được mở lại phiếu lương đã duyệt.")
    if status_val == 'CONFIRMED':
        await ensure_fresh_payroll(db, period)
        await ensure_payroll_attendance_review_complete(db, period)
    res = await db.execute(text("""
        UPDATE payrolls 
        SET payment_status = :status, payment_date = :p_date, updated_at = CURRENT_TIMESTAMP
        WHERE payroll_id = :pid
        RETURNING payroll_id, employee_id, salary_period, payment_status, payment_date
    """), {"status": status_val, "p_date": payment_date, "pid": payroll_id})
    row = res.mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy bảng lương")

    await db.commit()
    return {
        "message": f"Cập nhật trạng thái phiếu lương #{payroll_id} sang {status_val} thành công!",
        "payroll": dict(row)
    }
