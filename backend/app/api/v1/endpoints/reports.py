# ==============================================================================
# Tác giả / Phụ trách: Huỳnh Viễn Thông
# Trang Frontend: "Trung tâm báo cáo & thống kê" (ReportsPage.tsx,
#   PeriodPayrollReport.tsx, ReportsPrintModal.tsx) & "Tổng quan vận hành" (DashboardPage.tsx)
# Tra cứu nhanh: Nhấn Ctrl+F gõ đúng tiêu đề trên giao diện Frontend
#   (VD: "Xu hướng biến động quân số", "Cơ cấu trình độ học vấn",
#    "Phân khúc mức lương thỏa thuận theo HĐ", "Thâm niên gắn bó với TechZone",
#    "So sánh lương theo kỳ", ...) để nhảy thẳng tới hàm & câu truy vấn.
# ==============================================================================
import io
import csv
import calendar
from datetime import date, datetime
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from app.core.company import get_company_profile
from app.core.database import get_db
from app.core.attendance import local_now
from app.api.deps import require_roles, require_strict_roles, get_current_user
from app.core.excel_exporter import create_styled_excel, create_multisheet_excel

router = APIRouter()


# [Huỳnh Viễn Thông | Helper SQL] Điều kiện chốt quân số lịch sử (Point-in-time)
# Dùng cho: "Tổng biên chế kỳ", "Xu hướng biến động quân số", "Cơ cấu nhân sự cuối kỳ"
def _headcount_at(period_end: str) -> str:
    return f"""e.join_date <= {period_end}
        AND (e.resignation_date > {period_end} OR (
            e.resignation_date IS NULL AND e.employment_status IN ('ACTIVE', 'PROBATION', 'ON_LEAVE')
        ))"""


# [Huỳnh Viễn Thông | Helper] Chuẩn hóa "Kỳ thống kê" (YYYY-MM) sang ngày đầu tháng
def _report_month_start(period: str) -> date:
    try:
        return date.fromisoformat(f"{period}-01")
    except ValueError as exc:
        raise HTTPException(422, "Kỳ báo cáo phải có định dạng YYYY-MM.") from exc


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Trang "Tổng quan vận hành" (DashboardPage.tsx)
# - Thẻ KPI: "Tổng nhân sự", "Chấm công hôm nay", "Nghỉ phép & Vắng mặt"
# - Bảng: "Điểm danh & Ca làm việc hôm nay"
# ==============================================================================
async def _dashboard_kpis(db: AsyncSession, current_user: dict, today: date, *, branch_only: bool = False) -> dict:
    """Four workforce cards are independent of payroll and sales availability."""
    roles = set(current_user.get("roles", []))
    manager_scope = branch_only or ("STORE_MANAGER" in roles and not roles.intersection({"HR_MANAGER", "DIRECTOR"}))
    store_id = current_user.get("store_id") if manager_scope else None
    if manager_scope and not store_id:
        raise HTTPException(403, "Tài khoản chưa được gán cửa hàng.")
    params = {"today": today}
    employee_filter = ""
    if store_id:
        params["store_id"] = store_id
        employee_filter = " AND e.store_id = :store_id"

    # [Huỳnh Viễn Thông | UI] "Tổng nhân sự" (Đang làm việc / Thử việc)
    active = (await db.execute(text("""SELECT count(*) FROM employees e
        WHERE e.employment_status IN ('ACTIVE','PROBATION')""" + employee_filter), params)).scalar() or 0
    # [Huỳnh Viễn Thông | UI] "Nghỉ phép & Vắng mặt" (Đơn nghỉ phép chờ duyệt)
    pending_filter = "lr.status = 'PENDING'" if manager_scope else "lr.status IN ('PENDING','STORE_APPROVED')"
    if manager_scope:
        params["manager_employee_id"] = current_user.get("employee_id")
    pending = (await db.execute(text("""SELECT count(*) FROM leave_requests lr
        JOIN employees e ON e.employee_id = lr.employee_id WHERE """ + pending_filter
        + employee_filter + (" AND lr.employee_id IS DISTINCT FROM :manager_employee_id" if manager_scope else "")), params)).scalar() or 0
    # [Huỳnh Viễn Thông | UI] "Chấm công hôm nay" / "Điểm danh & Ca làm việc hôm nay"
    attendance = (await db.execute(text("""SELECT
        COUNT(DISTINCT a.employee_id) FILTER (WHERE a.check_in_time IS NOT NULL) AS checked_in,
        COUNT(DISTINCT a.employee_id) FILTER (WHERE a.late_minutes > 15) AS late,
        COUNT(DISTINCT a.employee_id) FILTER (WHERE a.check_in_time IS NOT NULL AND a.check_out_time IS NULL) AS working
        FROM attendances a JOIN employees e ON e.employee_id = a.employee_id
        WHERE a.work_date = :today""" + employee_filter), params)).one()
    return {"active_employees": active, "pending_leaves": pending,
            "attendance_today": {"checked_in": attendance[0] or 0,
                                 "late": attendance[1] or 0, "working": attendance[2] or 0}}


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Nút "In / PDF (A4)" / "In báo cáo tháng"
# Lấy thông tin pháp nhân TechZone in header/footer biểu mẫu A4 (ReportsPrintModal.tsx)
# ==============================================================================
@router.get("/company-profile", summary="Thông tin pháp nhân in trên các biểu mẫu")
async def read_company_profile(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await get_company_profile(db)


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Trang "Tổng quan vận hành" (DashboardPage.tsx)
# - 4 chỉ số nhân sự: "Tổng nhân sự", "Chấm công hôm nay", "Nghỉ phép & Vắng mặt"
# ==============================================================================
@router.get("/dashboard-kpis", summary="Bốn chỉ số nhân sự Dashboard, không phụ thuộc Payroll/Sales")
async def get_dashboard_kpis(
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db),
):
    return await _dashboard_kpis(db, current_user, local_now().date())

# ===================================================================================
# 1. DASHBOARD STATS (THẺ CHỈ SỐ TỔNG QUAN)
# ===================================================================================

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Trang "Tổng quan vận hành" & Thanh lọc "Kỳ thống kê" / "Cơ sở áp dụng"
# - Thẻ KPI: "Tổng nhân sự", "Quỹ lương tháng này", "Tình trạng nhân sự hệ thống",
#            "Phân bổ chi phí & Quỹ lương", "Tổng biên chế kỳ", "Quỹ thực chi Net"
# ==============================================================================
@router.get("/dashboard-stats", summary="Số liệu tổng quan hiển thị trên thẻ Dashboard (Executive KPI Cards)")
async def get_dashboard_stats(
    period: Optional[str] = Query(None, description="Kỳ thống kê (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    return await _dashboard_stats(period, store_id, current_user, db)


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Trang "Tổng quan vận hành" (Phạm vi chi nhánh — Store Manager)
# - Thẻ KPI: "Tổng nhân sự", "Chấm công hôm nay", "Quỹ lương tháng này", "Nghỉ phép & Vắng mặt"
# ==============================================================================
@router.get("/branch-dashboard-stats", summary="Số liệu tổng quan của chi nhánh đang quản lý")
async def get_branch_dashboard_stats(
    period: Optional[str] = Query(None, description="Kỳ thống kê (YYYY-MM)"),
    current_user: dict = Depends(require_strict_roles(["STORE_MANAGER"])),
    db: AsyncSession = Depends(get_db),
):
    return await _dashboard_stats(period, None, current_user, db, branch_only=True)


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Hàm lõi "Tổng quan vận hành" & Thanh lọc "Kỳ thống kê" / "Cơ sở áp dụng"
# Tính: "Tổng biên chế kỳ", "Tổng nhân sự", "Quỹ thực chi Net", "Quỹ lương tháng này"
# ==============================================================================
async def _dashboard_stats(period, store_id, current_user, db, *, branch_only=False):
    """
    Số liệu KPI tổng hợp cho trang chủ Quản trị & Quản lý chi nhánh:
    - Tổng nhân sự đang làm việc tính theo mốc kỳ thống kê (Point-in-time headcount)
    - Số nhân sự thôi việc hoặc tuyển mới trong kỳ
    - Quỹ lương Net của kỳ
    - Tình hình chấm công
    """
    roles = current_user.get("roles", [])
    today = local_now().date()
    period = period or today.strftime('%Y-%m')
    params = {"period": period}

    filter_store_id = store_id
    store_manager_scope = branch_only or ("STORE_MANAGER" in roles and "HR_MANAGER" not in roles and "DIRECTOR" not in roles)
    if store_manager_scope:
        user_store_id = current_user.get("store_id")
        if not user_store_id:
            raise HTTPException(403, 'Tài khoản chưa được gán cửa hàng.')
        filter_store_id = user_store_id

    emp_store_filter = ""
    sales_store_filter = ""
    if filter_store_id is not None:
        if filter_store_id == 0:
            emp_store_filter = " AND e.store_id IS NULL"
            sales_store_filter = " AND store_id IS NULL"
        else:
            params["store_id"] = filter_store_id
            emp_store_filter = " AND e.store_id = :store_id"
            sales_store_filter = " AND store_id = :store_id"

    # Tính toán mốc thời gian của kỳ period (YYYY-MM) để chốt quân số lịch sử chính xác
    try:
        y, m = map(int, period.split("-"))
        _, last_day = calendar.monthrange(y, m)
        period_start = date(y, m, 1)
        period_end = date(y, m, last_day)
    except Exception:
        period_start = today.replace(day=1)
        period_end = today

    params["m_start"] = period_start
    params["m_end"] = period_end

    # [Huỳnh Viễn Thông | UI] "Tổng biên chế kỳ" / "Tổng nhân sự" (mốc cuối kỳ)
    # 1. Tổng biên chế hồ sơ nhân sự tính đến cuối kỳ (bao gồm cả đang làm, nghỉ phép và đã thôi việc)
    total_emp_query = f"""
        SELECT COUNT(*) FROM employees e
        WHERE e.join_date <= :m_end
          {emp_store_filter}
    """
    total_headcount_employees = (await db.execute(text(total_emp_query), params)).scalar() or 0

    # [Huỳnh Viễn Thông | UI] "Tình trạng nhân sự hệ thống" — Nhân sự đang công tác cuối kỳ
    # 2. Số nhân sự thực tế đang công tác tại kỳ đó (Đã gia nhập và chưa thôi việc tính đến cuối kỳ)
    active_emp_query = f"""
        SELECT COUNT(*) FROM employees e
        WHERE e.join_date <= :m_end 
          AND (e.resignation_date IS NULL OR e.resignation_date > :m_end)
          AND e.employment_status NOT IN ('RESIGNED', 'TERMINATED')
          {emp_store_filter}
    """
    period_active_employees = (await db.execute(text(active_emp_query), params)).scalar() or 0

    # [Huỳnh Viễn Thông | UI] "Tuyển mới trong kỳ"
    # 3. Tuyển mới trong kỳ
    hires_query = f"""
        SELECT COUNT(*) FROM employees e
        WHERE e.join_date BETWEEN :m_start AND :m_end {emp_store_filter}
    """
    new_hires = (await db.execute(text(hires_query), params)).scalar() or 0

    # [Huỳnh Viễn Thông | UI] "Nghỉ việc / Thôi việc" (trong kỳ & lũy kế)
    # 4. Thôi việc trong kỳ và tổng thôi việc luỹ kế đến kỳ
    resigned_in_period_query = f"""
        SELECT COUNT(*) FROM employees e
        WHERE e.resignation_date BETWEEN :m_start AND :m_end {emp_store_filter}
    """
    resigned_in_period = (await db.execute(text(resigned_in_period_query), params)).scalar() or 0

    total_resigned_query = f"""
        SELECT COUNT(*) FROM employees e
        WHERE e.join_date <= :m_end
          AND (
              (e.resignation_date IS NOT NULL AND e.resignation_date <= :m_end)
              OR (e.employment_status IN ('RESIGNED', 'TERMINATED') AND (e.resignation_date IS NULL OR e.resignation_date <= :m_end))
          )
          {emp_store_filter}
    """
    resigned_employees = (await db.execute(text(total_resigned_query), params)).scalar() or 0

    # 5. Cửa hàng đang hoạt động
    store_count_filter = " AND store_id = :store_id" if branch_only else ""
    total_stores = (await db.execute(text(
        "SELECT count(*) FROM stores WHERE is_active = TRUE" + store_count_filter
    ), params)).scalar() or 0

    # [Huỳnh Viễn Thông | UI] "Quỹ thực chi Net" / "Quỹ lương tháng này" / "Phân bổ chi phí & Quỹ lương"
    # 6. Quỹ lương kỳ
    pr_query = f"""
        SELECT COALESCE(SUM(p.net_salary), 0), COALESCE(SUM(p.gross_income), 0)
        FROM payrolls p 
        JOIN employees e ON p.employee_id = e.employee_id 
        WHERE p.salary_period = :period {emp_store_filter}
    """
    pr_res = (await db.execute(text(pr_query), params)).first()
    monthly_net_fund = float(pr_res[0] or 0)
    monthly_gross_fund = float(pr_res[1] or 0)

    # 7. Doanh số toàn chuỗi trong kỳ
    sales_query = f"SELECT COALESCE(SUM(total_revenue), 0) FROM employee_sales WHERE salary_period = :period {sales_store_filter}"
    total_sales = float((await db.execute(text(sales_query), params)).scalar() or 0)

    # Chỉ số chấm công / nghỉ phép
    kpis = await _dashboard_kpis(db, current_user, today, branch_only=branch_only)

    return {
        **kpis,
        "total_employees": total_headcount_employees,
        "active_employees": period_active_employees,
        "new_hires": new_hires,
        "resigned_employees": resigned_employees,
        "resigned_in_period": resigned_in_period,
        "total_stores": total_stores,
        "monthly_net_payroll_fund": monthly_net_fund,
        "monthly_gross_payroll_fund": monthly_gross_fund,
        "total_retail_revenue": total_sales,
        "system_status": "ONLINE",
        "current_period": period
    }


# ===================================================================================
# 2. RUBRIC III.3.1.4: BÁO CÁO BIẾN ĐỘNG NHÂN SỰ THEO THÁNG
# ===================================================================================

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Tab "Biến động & cơ cấu nhân sự" (ReportsPage.tsx)
# - Thẻ KPI 1: "Tổng biên chế kỳ" / "Nhân sự cơ sở đã chọn"
# - Khối 4 ô: "Tình hình nhân sự" / Nút "Xem toàn bộ nhân sự kỳ này":
#     + "Đang đi làm" | "Nghỉ phép trong tháng" | "Nghỉ việc / Thôi việc" | "Tuyển mới trong kỳ"
# - Bảng: "Chi tiết phân bổ nhân lực & quỹ lương HĐ theo Chi nhánh / Phòng ban"
# - Dùng chung cho nút: "In / PDF (A4)" (ReportsPrintModal.tsx)
# ==============================================================================
@router.get("/monthly-status", summary="Báo cáo tình hình nhân sự tháng: Đang làm, Nghỉ phép, Thôi việc")
async def get_monthly_status_report(
    period: Optional[str] = Query(None, description="Kỳ thống kê (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Truy vấn Báo cáo tình hình nhân sự theo kỳ thống kê:
    - total_active_employees (Đang làm việc: Chính thức + Thử việc + Tuyển mới đang đi làm)
    - total_on_leave_employees (Đang nghỉ phép trong kỳ: ON_LEAVE hoặc có đơn HR_APPROVED trong kỳ)
    - total_resigned_employees (Nghỉ việc / Thôi việc: bao gồm nghỉ trong kỳ và đã nghỉ việc trước đó)
    - total_headcount (Tổng hồ sơ nhân sự tính đến cuối kỳ = Đang làm + Nghỉ phép + Nghỉ việc)
    - by_store: Phân bổ nhân sự theo từng cơ sở (Cửa hàng / Phòng ban) khớp 100% tổng ngang & dọc
    - details: Danh sách chi tiết từng nhân sự kèm trạng thái, học vấn, mức lương, thâm niên.
    """
    roles = current_user.get("roles", [])
    today = local_now().date()
    period_str = period or today.strftime('%Y-%m')

    try:
        y, m = map(int, period_str.split("-"))
        _, last_day = calendar.monthrange(y, m)
        period_start = date(y, m, 1)
        period_end = date(y, m, last_day)
    except Exception:
        period_start = today.replace(day=1)
        period_end = today
        period_str = today.strftime('%Y-%m')

    filter_store_id = store_id
    store_manager_scope = "STORE_MANAGER" in roles and "ADMIN" not in roles and "HR_MANAGER" not in roles and "DIRECTOR" not in roles
    if store_manager_scope:
        user_store_id = current_user.get("store_id")
        if not user_store_id:
            raise HTTPException(403, 'Tài khoản chưa được gán cửa hàng.')
        filter_store_id = user_store_id

    emp_store_filter = ""
    params = {"p_start": period_start, "p_end": period_end}
    if filter_store_id is not None:
        if filter_store_id == 0:
            emp_store_filter = " AND e.store_id IS NULL"
        else:
            params["store_id"] = filter_store_id
            emp_store_filter = " AND e.store_id = :store_id"

    # [Huỳnh Viễn Thông | UI] "Nghỉ phép trong tháng" — Truy vấn đơn nghỉ phép HR_APPROVED trong kỳ
    # 1. Map đơn nghỉ phép được duyệt trong kỳ (hỗ trợ nhiều đơn trong cùng kỳ cho 1 nhân viên)
    leave_sql = f"""
        SELECT lr.employee_id, lt.type_name, lr.start_date, lr.end_date, lr.total_days
        FROM leave_requests lr
        JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        JOIN employees e ON lr.employee_id = e.employee_id
        WHERE lr.status = 'HR_APPROVED'
          AND lr.start_date <= :p_end AND lr.end_date >= :p_start
          {emp_store_filter}
        ORDER BY lr.start_date ASC
    """
    leave_res = await db.execute(text(leave_sql), params)
    leave_list_map: Dict[int, List[str]] = {}
    leave_days_map: Dict[int, float] = {}
    for r in leave_res.mappings().all():
        eid = r['employee_id']
        s_date = r['start_date'].strftime('%d/%m') if hasattr(r['start_date'], 'strftime') else str(r['start_date'])
        e_date = r['end_date'].strftime('%d/%m') if hasattr(r['end_date'], 'strftime') else str(r['end_date'])
        days_val = float(r.get('total_days') or 1)
        date_range = f"{s_date} - {e_date}" if s_date != e_date else s_date
        leave_list_map.setdefault(eid, []).append(f"{r['type_name']} ({date_range}, {days_val:g} ngày)")
        leave_days_map[eid] = leave_days_map.get(eid, 0.0) + days_val

    leave_map = {eid: "; ".join(items) for eid, items in leave_list_map.items()}

    # [Huỳnh Viễn Thông | UI] "Nghỉ việc / Thôi việc" — Truy vấn đơn xin thôi việc APPROVED/PENDING
    # 1b. Map thông tin đơn xin thôi việc (lí do thôi việc hoặc đơn đang chờ duyệt)
    resign_req_sql = f"""
        SELECT rr.employee_id, rr.reason, rr.status, rr.requested_last_working_date
        FROM resignation_requests rr
        JOIN employees e ON rr.employee_id = e.employee_id
        WHERE rr.status IN ('APPROVED', 'PENDING')
          {emp_store_filter}
        ORDER BY rr.submitted_date DESC
    """
    resign_req_res = await db.execute(text(resign_req_sql), params)
    resign_reason_map: Dict[int, str] = {}
    pending_resign_map: Dict[int, str] = {}
    for rr in resign_req_res.mappings().all():
        eid = rr['employee_id']
        if rr['status'] == 'APPROVED' and eid not in resign_reason_map and rr.get('reason'):
            resign_reason_map[eid] = rr['reason']
        elif rr['status'] == 'PENDING' and eid not in pending_resign_map:
            req_d = rr['requested_last_working_date'].strftime('%d/%m/%Y') if rr.get('requested_last_working_date') else ''
            pending_resign_map[eid] = f"Chờ duyệt đơn thôi việc (dự kiến {req_d})" if req_d else "Đang chờ duyệt đơn thôi việc"

    # [Huỳnh Viễn Thông | UI] "Tình hình nhân sự" / "Tổng biên chế kỳ" / "Xem toàn bộ nhân sự kỳ này"
    # Phân loại 4 ô: "Đang đi làm", "Nghỉ phép trong tháng", "Nghỉ việc / Thôi việc", "Tuyển mới trong kỳ"
    # 2. Chi tiết toàn bộ nhân viên tính đến kỳ báo cáo (bao gồm cả Đang làm, Nghỉ phép, Nghỉ việc)
    leave_ids_str = ','.join(map(str, leave_map.keys())) if leave_map else '0'
    details_sql = f"""
        SELECT 
            e.employee_id, e.employee_code, e.full_name, e.gender,
            e.join_date, e.resignation_date, e.employment_status,
            ({_headcount_at(':p_end')}) IS TRUE AS is_in_end_headcount,
            COALESCE(e.store_id, 0) as store_id,
            COALESCE(s.store_name, 'Văn phòng chính') as store_name,
            COALESCE(d.department_name, 'Khối Vận Hành') as department_name,
            COALESCE(pos.position_name, 'Nhân viên') as position_name,
            COALESCE(edu.level_name, 'Đại học') as education_level,
            c.basic_salary,
            c.contract_status,
            c.termination_reason,
            terminated.contract_id AS terminated_contract_id,
            approved_resignation.resignation_id AS approved_resignation_id,
            CASE 
                WHEN c.basic_salary IS NULL THEN 'Chưa có hợp đồng'
                WHEN c.basic_salary < 7000000 THEN 'Dưới 7 triệu'
                WHEN c.basic_salary BETWEEN 7000000 AND 12000000 THEN 'Từ 7 - 12 triệu'
                WHEN c.basic_salary BETWEEN 12000001 AND 20000000 THEN 'Từ 12 - 20 triệu'
                ELSE 'Trên 20 triệu'
            END AS salary_bracket,
            EXTRACT(YEAR FROM age(COALESCE(e.resignation_date, CURRENT_DATE), e.join_date))::int as seniority_years,
            EXTRACT(MONTH FROM age(COALESCE(e.resignation_date, CURRENT_DATE), e.join_date))::int as seniority_months,
            CASE 
                WHEN EXTRACT(YEAR FROM age(COALESCE(e.resignation_date, CURRENT_DATE), e.join_date)) < 1 THEN 'Dưới 1 năm'
                WHEN EXTRACT(YEAR FROM age(COALESCE(e.resignation_date, CURRENT_DATE), e.join_date)) BETWEEN 1 AND 3 THEN 'Từ 1 - 3 năm'
                WHEN EXTRACT(YEAR FROM age(COALESCE(e.resignation_date, CURRENT_DATE), e.join_date)) BETWEEN 4 AND 5 THEN 'Từ 3 - 5 năm'
                ELSE 'Trên 5 năm'
            END AS seniority_group,
            CASE
                WHEN e.resignation_date BETWEEN :p_start AND :p_end THEN 'RESIGNED_IN_PERIOD'
                WHEN (e.resignation_date IS NOT NULL AND e.resignation_date < :p_start)
                     OR (e.employment_status IN ('RESIGNED', 'TERMINATED') AND (e.resignation_date IS NULL OR e.resignation_date <= :p_end)) THEN 'RESIGNED'
                WHEN e.employment_status = 'ON_LEAVE' OR e.employee_id IN ({leave_ids_str}) THEN 'ON_LEAVE'
                WHEN e.employment_status = 'PROBATION' THEN 'PROBATION'
                WHEN e.join_date BETWEEN :p_start AND :p_end THEN 'NEW_HIRE'
                ELSE 'ACTIVE'
            END as status_category
        FROM employees e
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN departments d ON e.department_id = d.department_id
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        LEFT JOIN education_levels edu ON e.education_level_id = edu.education_level_id
        LEFT JOIN LATERAL (
            SELECT basic_salary, status as contract_status, termination_reason
            FROM contracts c_sub
            WHERE c_sub.employee_id = e.employee_id
            ORDER BY CASE WHEN c_sub.status = 'ACTIVE' THEN 0 WHEN c_sub.status = 'TERMINATED' THEN 1 ELSE 2 END,
                     c_sub.start_date DESC
            LIMIT 1
        ) c ON TRUE
        LEFT JOIN LATERAL (
            SELECT contract_id
            FROM contracts
            WHERE employee_id = e.employee_id
              AND status = 'TERMINATED'
              AND termination_date <= :p_end
              AND (e.resignation_date IS NULL OR termination_date = e.resignation_date)
            ORDER BY termination_date DESC, contract_id DESC
            LIMIT 1
        ) terminated ON TRUE
        LEFT JOIN LATERAL (
            SELECT rr.resignation_id
            FROM resignation_requests rr
            WHERE rr.employee_id = e.employee_id
              AND rr.status = 'APPROVED'
              AND (
                  rr.contract_id = terminated.contract_id
                  OR (terminated.contract_id IS NULL
                      AND COALESCE(rr.approved_last_working_date, rr.requested_last_working_date) = e.resignation_date)
              )
            ORDER BY rr.submitted_date DESC, rr.resignation_id DESC
            LIMIT 1
        ) approved_resignation ON TRUE
        WHERE e.join_date <= :p_end
          {emp_store_filter}
        ORDER BY 
            CASE 
                WHEN e.resignation_date BETWEEN :p_start AND :p_end THEN 1
                WHEN (e.resignation_date IS NOT NULL AND e.resignation_date < :p_start)
                     OR e.employment_status IN ('RESIGNED', 'TERMINATED') THEN 2
                WHEN e.employment_status = 'ON_LEAVE' OR e.employee_id IN ({leave_ids_str}) THEN 3
                WHEN e.join_date BETWEEN :p_start AND :p_end THEN 4
                WHEN e.employment_status = 'PROBATION' THEN 5
                ELSE 6
            END, e.employee_id ASC
    """

    rows = (await db.execute(text(details_sql), params)).mappings().all()
    details = []
    for r in rows:
        item = dict(r)
        eid = item["employee_id"]
        cat = item.get("status_category")
        raw_join = item.get("join_date")
        raw_res = item.get("resignation_date")
        res_d = raw_res.strftime('%d/%m/%Y') if raw_res and hasattr(raw_res, 'strftime') else ''
        join_d = raw_join.strftime('%d/%m/%Y') if raw_join and hasattr(raw_join, 'strftime') else ''

        is_new_hire = bool(raw_join and period_start <= raw_join <= period_end)
        is_resigned_in_period = bool(raw_res and period_start <= raw_res <= period_end)
        item["is_new_hire"] = is_new_hire
        item["is_resigned_in_period"] = is_resigned_in_period

        yr = int(item.get("seniority_years") or 0)
        mo = int(item.get("seniority_months") or 0)
        if yr > 0 and mo > 0:
            item["seniority_label"] = f"{yr} năm {mo} tháng"
        elif yr > 0:
            item["seniority_label"] = f"{yr} năm"
        elif mo > 0:
            item["seniority_label"] = f"Dưới 1 năm ({mo} tháng)"
        else:
            item["seniority_label"] = "Mới vào (< 1 tháng)"

        reason_str = item.get("termination_reason") or resign_reason_map.get(eid) or ""

        if cat == 'RESIGNED_IN_PERIOD':
            item['status_label'] = 'Nghỉ việc trong kỳ'
            item['status_note'] = f"Nghỉ ngày {res_d}" + (f" • {reason_str}" if reason_str else "") if res_d else "Nghỉ việc trong kỳ"
        elif cat == 'RESIGNED':
            item['status_label'] = 'Đã nghỉ việc'
            item['status_note'] = f"Nghỉ từ {res_d}" + (f" • {reason_str}" if reason_str else "") if res_d else "Đã nghỉ việc"
        elif cat == 'ON_LEAVE':
            item['status_label'] = 'Đang nghỉ phép'
            item['status_note'] = leave_map.get(eid, 'Nghỉ chế độ / Thai sản dài hạn')
        elif cat == 'PROBATION':
            item['status_label'] = 'Đang thử việc'
            item['status_note'] = f"Tuyển mới • Vào ngày {join_d}" if is_new_hire and join_d else (f"Thử việc từ {join_d}" if join_d else "Hợp đồng thử việc")
        elif cat == 'NEW_HIRE':
            item['status_label'] = 'Tuyển mới trong kỳ'
            item['status_note'] = f"Gia nhập ngày {join_d}" if join_d else 'Mới gia nhập'
        else:
            item['status_label'] = 'Đang làm việc'
            pending_note = pending_resign_map.get(eid)
            item['status_note'] = pending_note if pending_note else (f"Chính thức (từ {join_d})" if join_d else 'Nhân viên chính thức')

        if cat in ('RESIGNED_IN_PERIOD', 'RESIGNED') and item.get('employment_status') == 'TERMINATED':
            item['status_label'] = 'Hợp đồng đã chấm dứt'

        item['leave_info'] = leave_map.get(eid)
        item['leave_days_in_period'] = leave_days_map.get(eid, 0.0)
        if item.get('join_date') and hasattr(item['join_date'], 'isoformat'):
            item['join_date'] = item['join_date'].isoformat()
        if item.get('resignation_date') and hasattr(item['resignation_date'], 'isoformat'):
            item['resignation_date'] = item['resignation_date'].isoformat()
        if item.get('basic_salary') is not None:
            item['basic_salary'] = float(item['basic_salary'])
        details.append(item)

    total_headcount = len(details)
    active_count = sum(1 for d in details if d["status_category"] in ("ACTIVE", "PROBATION", "NEW_HIRE"))
    official_active_count = sum(1 for d in details if d["status_category"] in ("ACTIVE", "NEW_HIRE"))
    probation_count = sum(1 for d in details if d["status_category"] == "PROBATION")
    on_leave_count = sum(1 for d in details if d["status_category"] == "ON_LEAVE")
    resigned_count = sum(1 for d in details if d["status_category"] in ("RESIGNED_IN_PERIOD", "RESIGNED"))
    resigned_in_period_count = sum(1 for d in details if d["status_category"] == "RESIGNED_IN_PERIOD")
    new_hires_count = sum(1 for d in details if d.get("is_new_hire"))
    working_headcount = total_headcount - resigned_count

    total_div = max(total_headcount, 1)

    # [Huỳnh Viễn Thông | UI] Bảng "Chi tiết phân bổ nhân lực & quỹ lương HĐ theo Chi nhánh / Phòng ban"
    # Thống kê phân bổ nhân sự theo từng cơ sở (Đảm bảo: Tổng = Chính thức + Thử việc + Nghỉ phép + Nghỉ việc)
    store_map = {}
    for d in details:
        sid = d.get("store_id") or 0
        sname = d.get("store_name") or "Văn phòng chính"
        if sid not in store_map:
            store_map[sid] = {
                "store_id": sid,
                "store_name": sname,
                "total_staff": 0,
                "working_staff": 0,
                "active_staff": 0,
                "probation_staff": 0,
                "on_leave_staff": 0,
                "resigned_staff": 0,
                "new_hire_staff": 0,
                "total_contract_salary": 0.0,
            }
        store_map[sid]["total_staff"] += 1
        if d.get("is_new_hire"):
            store_map[sid]["new_hire_staff"] += 1

        if d["status_category"] in ("ACTIVE", "NEW_HIRE"):
            store_map[sid]["active_staff"] += 1
            store_map[sid]["working_staff"] += 1
            if d.get("basic_salary"):
                store_map[sid]["total_contract_salary"] += float(d["basic_salary"])
        elif d["status_category"] == "PROBATION":
            store_map[sid]["probation_staff"] += 1
            store_map[sid]["working_staff"] += 1
            if d.get("basic_salary"):
                store_map[sid]["total_contract_salary"] += float(d["basic_salary"])
        elif d["status_category"] == "ON_LEAVE":
            store_map[sid]["on_leave_staff"] += 1
            store_map[sid]["working_staff"] += 1
            if d.get("basic_salary"):
                store_map[sid]["total_contract_salary"] += float(d["basic_salary"])
        elif d["status_category"] in ("RESIGNED_IN_PERIOD", "RESIGNED"):
            store_map[sid]["resigned_staff"] += 1

    by_store = list(store_map.values())
    by_store.sort(key=lambda s: s["store_name"])

    # Thống kê biến động 6 tháng gần nhất (Monthly Trends)
    trend_res = await db.execute(text("""
        SELECT 
            TO_CHAR(join_date, 'YYYY-MM') as month,
            COUNT(*) as new_hires
        FROM employees
        WHERE join_date >= (CURRENT_DATE - INTERVAL '6 months')
        GROUP BY TO_CHAR(join_date, 'YYYY-MM')
        ORDER BY month ASC
    """))
    recent_join_trends = [dict(t) for t in trend_res.mappings().all()]

    return {
        "report_period": period_str,
        "total_headcount": total_headcount,
        "working_headcount": working_headcount,
        "total_active_employees": active_count,
        "total_official_employees": official_active_count,
        "total_probation_employees": probation_count,
        "total_on_leave_employees": on_leave_count,
        "total_resigned_employees": resigned_count,
        "resigned_in_period_employees": resigned_in_period_count,
        "total_new_hires": new_hires_count,
        "active_percent": round((active_count / total_div) * 100, 1),
        "on_leave_percent": round((on_leave_count / total_div) * 100, 1),
        "resigned_percent": round((resigned_count / total_div) * 100, 1),
        "recent_join_trends": recent_join_trends,
        "by_store": by_store,
        "details": details
    }



# ===================================================================================
# 3. RUBRIC III.3.1.5: BÁO CÁO CƠ CẤU TRÌNH ĐỘ HỌC VẤN, MỨC LƯƠNG & THÂM NIÊN
# ===================================================================================

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Tab "Biến động & cơ cấu nhân sự" (ReportsPage.tsx)
# - Thanh tổng hợp: "Cơ cấu nhân sự cuối kỳ" / Nút "Xem bảng tổng hợp nhân sự"
# - Biểu đồ 2: "Cơ cấu trình độ học vấn"
# - Biểu đồ 3: "Phân khúc mức lương thỏa thuận theo HĐ"
# - Biểu đồ 4: "Thâm niên gắn bó với TechZone"
# ==============================================================================
@router.get("/demographics", summary="Báo cáo học vấn, thâm niên và khung bậc lương toàn chuỗi")
async def get_demographics_report(
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    include_resigned: bool = Query(False, description="Bao gồm cả nhân sự đã thôi việc"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db),
    period: Optional[str] = Query(None, description="Kỳ thống kê (YYYY-MM)")
):
    """
    Truy vấn thông tin cơ cấu nhân sự đa chiều phục vụ biểu đồ và bảng đối soát:
    1. Trình độ học vấn (education_distribution): Đại học, Cao đẳng, Trung cấp, THPT
    2. Nhóm thâm niên (seniority_distribution): Dưới 1 năm, Từ 1 - 3 năm, Từ 3 - 5 năm, Trên 5 năm
    3. Phân khúc mức lương (salary_distribution): Chưa có hợp đồng, Dưới 7 triệu, Từ 7 - 12 triệu, Từ 12 - 20 triệu, Trên 20 triệu
    4. Chi tiết từng nhân sự (details) kèm chỉ số tổng hợp (summary)
    """
    filter_store_id = store_id if isinstance(store_id, int) else None
    is_include_resigned = include_resigned if isinstance(include_resigned, bool) else False
    where_conditions = []
    params = {}
    seniority_end = "COALESCE(e.resignation_date, CURRENT_DATE)"
    contract_period_filter = ""
    contract_order = "CASE WHEN c_sub.status = 'ACTIVE' THEN 0 WHEN c_sub.status = 'TERMINATED' THEN 1 ELSE 2 END, c_sub.start_date DESC"
    if isinstance(period, str):
        month = _report_month_start(period)
        params["as_of"] = month.replace(day=calendar.monthrange(month.year, month.month)[1])
        seniority_end = "LEAST(COALESCE(e.resignation_date, :as_of), :as_of)"
        contract_period_filter = """
            AND c_sub.start_date <= :as_of
            AND (c_sub.end_date IS NULL OR c_sub.end_date >= :as_of)
            AND (c_sub.termination_date IS NULL OR c_sub.termination_date > :as_of)
            AND c_sub.status IN ('ACTIVE', 'EXPIRED', 'TERMINATED')
        """
        contract_order = "c_sub.start_date DESC, c_sub.contract_id DESC"
        where_conditions.append("e.join_date <= :as_of" if is_include_resigned else _headcount_at(":as_of"))

    if filter_store_id is not None:
        if filter_store_id == 0:
            where_conditions.append("e.store_id IS NULL")
        else:
            where_conditions.append("e.store_id = :sid")
            params["sid"] = filter_store_id

    if not isinstance(period, str) and not is_include_resigned:
        where_conditions.append("e.employment_status IN ('ACTIVE', 'PROBATION', 'ON_LEAVE')")

    where_clause = f" WHERE {' AND '.join(where_conditions)}" if where_conditions else ""

    # [Huỳnh Viễn Thông | UI] "Cơ cấu nhân sự cuối kỳ" / "Xem bảng tổng hợp nhân sự"
    # Truy vấn gốc cho: "Cơ cấu trình độ học vấn", "Phân khúc mức lương thỏa thuận theo HĐ", "Thâm niên gắn bó với TechZone"
    # 1. Danh sách chi tiết nhân viên (chuẩn hóa store_name, salary_bracket, seniority_label)
    details_query = f"""
        SELECT 
            e.employee_id,
            e.employee_code,
            e.full_name,
            COALESCE(e.store_id, 0) as store_id,
            COALESCE(s.store_name, 'Văn phòng chính') as store_name,
            COALESCE(d.department_name, 'Khối Vận Hành') as department_name,
            COALESCE(p.position_name, 'Nhân viên') as position_name,
            COALESCE(edu.level_name, 'Đại học') as education_level,
            c.basic_salary,
            CASE 
                WHEN c.basic_salary IS NULL THEN 'Chưa có hợp đồng'
                WHEN c.basic_salary < 7000000 THEN 'Dưới 7 triệu'
                WHEN c.basic_salary BETWEEN 7000000 AND 12000000 THEN 'Từ 7 - 12 triệu'
                WHEN c.basic_salary BETWEEN 12000001 AND 20000000 THEN 'Từ 12 - 20 triệu'
                ELSE 'Trên 20 triệu'
            END AS salary_bracket,
            EXTRACT(YEAR FROM age({seniority_end}, e.join_date))::int AS seniority_years,
            EXTRACT(MONTH FROM age({seniority_end}, e.join_date))::int AS seniority_months,
            CASE 
                WHEN EXTRACT(YEAR FROM age({seniority_end}, e.join_date)) < 1 THEN 'Dưới 1 năm'
                WHEN EXTRACT(YEAR FROM age({seniority_end}, e.join_date)) BETWEEN 1 AND 3 THEN 'Từ 1 - 3 năm'
                WHEN EXTRACT(YEAR FROM age({seniority_end}, e.join_date)) BETWEEN 4 AND 5 THEN 'Từ 3 - 5 năm'
                ELSE 'Trên 5 năm'
            END AS seniority_group,
            e.employment_status,
            e.join_date,
            e.resignation_date
        FROM employees e
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN departments d ON e.department_id = d.department_id
        LEFT JOIN positions p ON e.position_id = p.position_id
        LEFT JOIN education_levels edu ON e.education_level_id = edu.education_level_id
        LEFT JOIN LATERAL (
            SELECT basic_salary
            FROM contracts c_sub
            WHERE c_sub.employee_id = e.employee_id {contract_period_filter}
            ORDER BY {contract_order}
            LIMIT 1
        ) c ON TRUE
        {where_clause}
        ORDER BY e.employee_id ASC
    """
    raw_rows = (await db.execute(text(details_query), params)).mappings().all()
    rows = []
    for r in raw_rows:
        item = dict(r)
        yr = int(item.get("seniority_years") or 0)
        mo = int(item.get("seniority_months") or 0)
        if yr > 0 and mo > 0:
            item["seniority_label"] = f"{yr} năm {mo} tháng"
        elif yr > 0:
            item["seniority_label"] = f"{yr} năm"
        elif mo > 0:
            item["seniority_label"] = f"Dưới 1 năm ({mo} tháng)"
        else:
            item["seniority_label"] = "Mới vào (< 1 tháng)"

        if item.get("basic_salary") is not None:
            item["basic_salary"] = float(item["basic_salary"])
        if item.get("join_date") and hasattr(item["join_date"], "isoformat"):
            item["join_date"] = item["join_date"].isoformat()
        if item.get("resignation_date") and hasattr(item["resignation_date"], "isoformat"):
            item["resignation_date"] = item["resignation_date"].isoformat()
        rows.append(item)

    # 2. Phân bổ học vấn (tính trực tiếp từ rows để đồng bộ 100% với details)
    edu_counts: Dict[str, int] = {}
    salary_counts: Dict[str, int] = {}
    seniority_counts: Dict[str, int] = {}
    salaries_list: List[float] = []
    seniority_exact_list: List[float] = []

    for d in rows:
        el = d.get("education_level") or "Khác"
        edu_counts[el] = edu_counts.get(el, 0) + 1

        sb = d.get("salary_bracket") or "Chưa có hợp đồng"
        salary_counts[sb] = salary_counts.get(sb, 0) + 1

        sg = d.get("seniority_group") or "Dưới 1 năm"
        seniority_counts[sg] = seniority_counts.get(sg, 0) + 1

        if d.get("basic_salary") is not None:
            salaries_list.append(float(d["basic_salary"]))
        yr = float(d.get("seniority_years") or 0)
        mo = float(d.get("seniority_months") or 0)
        seniority_exact_list.append(yr + (mo / 12.0))

    total_emp = max(len(rows), 1)

    # [Huỳnh Viễn Thông | UI] Biểu đồ "Cơ cấu trình độ học vấn" — Tổng hợp phân bổ theo bằng cấp
    formatted_edu = [
        {
            "education_level": k,
            "level_name": k,
            "total": v,
            "count": v,
            "percent": round((v / total_emp) * 100, 1)
        }
        for k, v in sorted(edu_counts.items(), key=lambda x: x[1], reverse=True)
    ]

    # [Huỳnh Viễn Thông | UI] Biểu đồ "Phân khúc mức lương thỏa thuận theo HĐ" — Tổng hợp khung lương cơ bản
    salary_order = ["Chưa có hợp đồng", "Dưới 7 triệu", "Từ 7 - 12 triệu", "Từ 12 - 20 triệu", "Trên 20 triệu"]
    formatted_salary = [
        {
            "salary_range": k,
            "salary_bracket": k,
            "total": salary_counts[k],
            "count": salary_counts[k],
            "percent": round((salary_counts[k] / total_emp) * 100, 1)
        }
        for k in salary_order if k in salary_counts
    ]

    # [Huỳnh Viễn Thông | UI] Biểu đồ "Thâm niên gắn bó với TechZone" — Tổng hợp số năm làm việc
    seniority_order = ["Dưới 1 năm", "Từ 1 - 3 năm", "Từ 3 - 5 năm", "Trên 5 năm"]
    formatted_seniority = [
        {
            "seniority_group": k,
            "total": seniority_counts[k],
            "count": seniority_counts[k],
            "percent": round((seniority_counts[k] / total_emp) * 100, 1)
        }
        for k in seniority_order if k in seniority_counts
    ]

    summary = {
        "total_employees": len(rows),
        "avg_basic_salary": round(sum(salaries_list) / len(salaries_list), 0) if salaries_list else 0,
        "min_basic_salary": min(salaries_list) if salaries_list else 0,
        "max_basic_salary": max(salaries_list) if salaries_list else 0,
        "avg_seniority_years": round(sum(seniority_exact_list) / len(seniority_exact_list), 1) if seniority_exact_list else 0.0,
        "top_education": formatted_edu[0]["education_level"] if formatted_edu else "—",
        "top_salary_bracket": max(formatted_salary, key=lambda x: x["count"])["salary_bracket"] if formatted_salary else "—",
        "top_seniority_group": max(formatted_seniority, key=lambda x: x["count"])["seniority_group"] if formatted_seniority else "—",
    }

    return {
        "store_id": filter_store_id,
        "total_employees": len(rows),
        "summary": summary,
        "education": formatted_edu,
        "education_distribution": formatted_edu,
        "salary_range": formatted_salary,
        "salary_distribution": formatted_salary,
        "seniority": formatted_seniority,
        "seniority_distribution": formatted_seniority,
        "details": rows
    }


# ===================================================================================
# 4. BÁO CÁO QUỸ LƯƠNG & CHI PHÍ THEO CHI NHÁNH CỬA HÀNG
# ===================================================================================
# 4. BÁO CÁO QUỸ LƯƠNG & CHI PHÍ THEO CHI NHÁNH CỬA HÀNG (TCOW)
# ===================================================================================

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Tab "Báo cáo lương tháng" (ReportsPage.tsx)
# - Thẻ KPI 2: "Quỹ thực chi Net" (Tổng Gross / Thực chi Net)
# - Biểu đồ 2: "Cơ cấu thu nhập Gross" / "Cơ cấu thu nhập Gross tháng"
#     ("Lương theo ngày công", "Phụ cấp", "Hoa hồng doanh số", "Thưởng KPI & hiệu suất", "Tăng ca (OT)")
# - Bảng: "Bảng tổng hợp & đối soát quỹ lương theo đơn vị"
# - Dùng chung cho nút: "In / PDF (A4)" (ReportsPrintModal.tsx)
# ==============================================================================
@router.get("/payroll-fund", summary="Báo cáo tổng hợp chi phí tiền lương theo chi nhánh & phòng ban (TCOW)")
async def get_payroll_fund_summary(
    period: Optional[str] = Query("2026-09", description="Kỳ lương (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    budget_cap: Optional[float] = Query(1250000000.0, description="Hạn mức ngân sách dự toán (Budget Cap)"),
    current_user: dict = Depends(require_roles(["DIRECTOR", "HR_MANAGER", "STORE_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Báo cáo Quản trị Chi phí Lao động Toàn phần (TCOW - Total Cost of Workforce):
    1. Tổng thu nhập gộp (Gross Pay = Lương CB + Phụ cấp + OT + Thưởng + Hoa hồng)
    2. Chi phí DN đóng 23.5% (BHXH 17.5% + BHYT 3.0% + BHTN 1.0% + KPCĐ 2.0%)
    3. Tổng Giảm trừ NLĐ (Bảo hiểm 10.5% + Thuế TNCN + Phạt)
    4. Quỹ thực nhận (Net Pay - Tiền thực chuyển khoản)
    5. Tổng Chi Phí Nhân Sự (TCOW = Gross + 23.5% DN đóng)
    6. Ngân sách dự toán (Budget Cap) vs Thực tế phát sinh (Accrued TCOW)
    7. Phân bổ theo Cost Center (đã gộp các đơn vị trùng lặp) và chi tiết từng nhân sự.
    """
    period_str = period if isinstance(period, str) and period else local_now().date().strftime('%Y-%m')
    user_roles = current_user.get("roles", []) if current_user else []

    # Store manager scoping
    if "STORE_MANAGER" in user_roles and not any(r in ("DIRECTOR", "HR_MANAGER") for r in user_roles):
        user_store_id = current_user.get("store_id")
        if not user_store_id:
            raise HTTPException(status_code=403, detail="Tài khoản cửa hàng trưởng chưa được gán cửa hàng.")
        store_id = user_store_id

    scope_params = {"period": period_str}
    scope_sql = ""
    if store_id is not None and isinstance(store_id, int):
        if store_id == 0:
            scope_sql = " AND e.store_id IS NULL"
        else:
            scope_params["store_id"] = store_id
            scope_sql = " AND e.store_id = :store_id"

    # [Huỳnh Viễn Thông | UI] "Quỹ thực chi Net" & "Cơ cấu thu nhập Gross" — Truy vấn chi tiết bảng lương & 5 cấu phần thu nhập
    # Truy vấn chi tiết toàn bộ nhân sự có bảng lương trong kỳ
    payroll_rows = (await db.execute(text(f"""
        SELECT 
            p.payroll_id, p.employee_id, e.employee_code, e.full_name as employee_name,
            pos.position_name, s.store_id, s.store_name, d.department_id, d.department_name,
            p.salary_period, p.payment_status,
            COALESCE(p.contract_salary, 8000000) as contract_salary,
            COALESCE(p.actual_working_days, 0) as actual_working_days,
            COALESCE(p.standard_working_days, 26) as standard_working_days,
            COALESCE(p.total_earnings, p.gross_income) as total_earnings,
            COALESCE(p.total_allowances, 0) as total_allowances,
            COALESCE(ot.amount, 0) as total_overtime,
            COALESCE(comm.amount, 0) as total_commissions,
            COALESCE(p.total_bonuses - COALESCE(comm.amount, 0), 0) as total_bonuses,
            COALESCE(p.gross_income, 0) as total_gross,
            COALESCE(p.total_insurance, 0) as total_insurance,
            COALESCE(pen.amount, 0) as total_penalties,
            COALESCE(tax.amount, 0) as total_tax,
            COALESCE(p.net_salary, 0) as total_net,
            COALESCE(p.maternity_leave_days, 0) as maternity_leave_days,
            COALESCE(p.maternity_bhxh_benefit, 0) as maternity_bhxh_benefit,
            COALESCE(p.bhxh_payout_mode, 'COMPANY_ADVANCE') as bhxh_payout_mode,
            COALESCE(p.is_insurance_exempt, FALSE) as is_insurance_exempt,
            COALESCE(c.insurance_salary, c.basic_salary, 5000000) as insurance_base
        FROM payrolls p
        JOIN employees e ON p.employee_id = e.employee_id
        LEFT JOIN contracts c ON e.employee_id = c.employee_id AND c.status = 'ACTIVE'
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN departments d ON e.department_id = d.department_id
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        LEFT JOIN (
            SELECT payroll_id, SUM(amount) as amount FROM payroll_details 
            WHERE item_code = 'OVERTIME' GROUP BY payroll_id
        ) ot ON ot.payroll_id = p.payroll_id
        LEFT JOIN (
            SELECT payroll_id, SUM(amount) as amount FROM payroll_details 
            WHERE item_code = 'COMMISSION' GROUP BY payroll_id
        ) comm ON comm.payroll_id = p.payroll_id
        LEFT JOIN (
            SELECT payroll_id, SUM(amount) as amount FROM payroll_details 
            WHERE item_code IN ('PENALTY', 'ABSENT_PENALTY') GROUP BY payroll_id
        ) pen ON pen.payroll_id = p.payroll_id
        LEFT JOIN (
            SELECT payroll_id, SUM(amount) as amount FROM payroll_details 
            WHERE item_code IN ('PIT', 'TAX') GROUP BY payroll_id
        ) tax ON tax.payroll_id = p.payroll_id
        WHERE p.salary_period = :period {scope_sql}
        ORDER BY e.employee_id ASC
    """), scope_params)).mappings().all()

    def normalize_cost_center(store_name: Optional[str], dept_name: Optional[str]) -> str:
        raw = store_name or dept_name or "Khác"
        cleaned = " ".join(raw.strip().split())
        if cleaned.lower() in ("ban giám đốc", "ban giám đoc", "ban giam doc"):
            return "Ban Giám Đốc"
        return cleaned

    by_unit_map: Dict[str, Dict[str, Any]] = {}

    for r in payroll_rows:
        unit_name = normalize_cost_center(r["store_name"], r["department_name"])
        base_sal = float(r["total_earnings"] or 0) - float(r["total_overtime"] or 0)
        allowance = float(r["total_allowances"] or 0)
        fixed_inc = round(base_sal + allowance, 2)
        ot = float(r["total_overtime"] or 0)
        comm = float(r["total_commissions"] or 0)
        bonus = float(r["total_bonuses"] or 0)
        var_inc = round(ot + comm + bonus, 2)
        gross = float(r["total_gross"] or 0)
        ins_ee = float(r["total_insurance"] or 0)
        tax_val = float(r["total_tax"] or 0)
        pen_val = float(r["total_penalties"] or 0)
        deductions = round(ins_ee + tax_val + pen_val, 2)
        net_val = float(r["total_net"] or 0)

        # Căn cứ trích nộp bảo hiểm của DN (23.5% = 17.5% BHXH + 3% BHYT + 1% BHTN + 2% KPCĐ)
        # Miễn đóng theo Điều 33 Luật BHXH 2024 & Luật BHYT 51/2024/QH15 khi nghỉ thai sản >= 14 ngày làm việc/tháng
        is_ins_exempt = bool(r["is_insurance_exempt"])
        mat_benefit = float(r["maternity_bhxh_benefit"] or 0)
        bhxh_mode = r["bhxh_payout_mode"] or "COMPANY_ADVANCE"
        bhxh_advance = round(mat_benefit if bhxh_mode == "COMPANY_ADVANCE" else 0.0, 2)
        ins_base = float(r["insurance_base"] or 0)
        if ins_base <= 0 and not is_ins_exempt:
            ins_base = round(ins_ee / 0.105, 2) if ins_ee > 0 else 5000000.0
        emp_burden = 0.0 if is_ins_exempt else round(ins_base * 0.235, 2)
        # TCOW = chỉ chi phí nhân sự thực của doanh nghiệp (KHÔNG cộng khoản chi hộ/tạm ứng BHXH phải thu)
        tcow = round(gross + emp_burden, 2)

        emp_data = {
            "payroll_id": r["payroll_id"],
            "employee_id": r["employee_id"],
            "employee_code": r["employee_code"],
            "employee_name": r["employee_name"],
            "position_name": r["position_name"] or "Nhân viên",
            "cost_center": unit_name,
            "contract_salary": float(r["contract_salary"] or 0),
            "actual_working_days": float(r["actual_working_days"] or 0),
            "standard_working_days": float(r["standard_working_days"] or 26),
            "maternity_leave_days": float(r["maternity_leave_days"] or 0),
            "maternity_bhxh_benefit": mat_benefit,
            "bhxh_payout_mode": bhxh_mode,
            "bhxh_advance": bhxh_advance,
            "is_insurance_exempt": is_ins_exempt,
            "fixed_income": fixed_inc,
            "base_salary": base_sal,
            "allowances": allowance,
            "variable_income": var_inc,
            "overtime": ot,
            "commissions": comm,
            "bonuses": bonus,
            "gross_income": gross,
            "employee_insurance": ins_ee,
            "tax": tax_val,
            "penalties": pen_val,
            "deductions": deductions,
            "net_salary": net_val,
            "insurance_base": ins_base,
            "employer_burden": emp_burden,
            "tcow": tcow,
            "payment_status": r["payment_status"] or "DRAFT"
        }

        if unit_name not in by_unit_map:
            by_unit_map[unit_name] = {
                "unit_name": unit_name,
                "employee_count": 0,
                "fixed_income": 0.0,
                "total_base_salary": 0.0,
                "total_allowances": 0.0,
                "variable_income": 0.0,
                "total_overtime": 0.0,
                "total_commissions": 0.0,
                "total_bonuses": 0.0,
                "total_gross": 0.0,
                "total_insurance": 0.0,
                "total_tax": 0.0,
                "total_penalties": 0.0,
                "total_deductions": 0.0,
                "total_bhxh_advance": 0.0,
                "total_net": 0.0,
                "employer_burden": 0.0,
                "tcow": 0.0,
                "payment_status": r["payment_status"] or "DRAFT",
                "employees": []
            }

        u = by_unit_map[unit_name]
        u["employee_count"] += 1
        u["fixed_income"] = round(u["fixed_income"] + fixed_inc, 2)
        u["total_base_salary"] = round(u["total_base_salary"] + base_sal, 2)
        u["total_allowances"] = round(u["total_allowances"] + allowance, 2)
        u["variable_income"] = round(u["variable_income"] + var_inc, 2)
        u["total_overtime"] = round(u["total_overtime"] + ot, 2)
        u["total_commissions"] = round(u["total_commissions"] + comm, 2)
        u["total_bonuses"] = round(u["total_bonuses"] + bonus, 2)
        u["total_gross"] = round(u["total_gross"] + gross, 2)
        u["total_insurance"] = round(u["total_insurance"] + ins_ee, 2)
        u["total_tax"] = round(u["total_tax"] + tax_val, 2)
        u["total_penalties"] = round(u["total_penalties"] + pen_val, 2)
        u["total_deductions"] = round(u["total_deductions"] + deductions, 2)
        u["total_bhxh_advance"] = round(u["total_bhxh_advance"] + bhxh_advance, 2)
        u["total_net"] = round(u["total_net"] + net_val, 2)
        u["employer_burden"] = round(u["employer_burden"] + emp_burden, 2)
        u["tcow"] = round(u["tcow"] + tcow, 2)
        if r["payment_status"] == "DRAFT":
            u["payment_status"] = "DRAFT"
        elif u["payment_status"] != "DRAFT" and r["payment_status"] == "CONFIRMED":
            u["payment_status"] = "CONFIRMED"
        u["employees"].append(emp_data)

    # [Huỳnh Viễn Thông | UI] "Bảng tổng hợp & đối soát quỹ lương theo đơn vị" — Đối soát Net = Gross + Tạm ứng BHXH - BHXH - Thuế TNCN - Giảm trừ khác
    by_unit_list = sorted(list(by_unit_map.values()), key=lambda x: x["tcow"], reverse=True)
    for u in by_unit_list:
        u["other_deductions"] = round(max(0.0, u["total_gross"] + u["total_bhxh_advance"] - u["total_net"] - u["total_insurance"] - u["total_tax"]), 2)

    # Tổng cộng toàn doanh nghiệp
    total_headcount = len(payroll_rows)
    total_fixed = round(sum(u["fixed_income"] for u in by_unit_list), 2)
    total_variable = round(sum(u["variable_income"] for u in by_unit_list), 2)
    total_base = round(sum(u["total_base_salary"] for u in by_unit_list), 2)
    total_allowance = round(sum(u["total_allowances"] for u in by_unit_list), 2)
    total_overtime = round(sum(u["total_overtime"] for u in by_unit_list), 2)
    total_commission = round(sum(u["total_commissions"] for u in by_unit_list), 2)
    total_bonus = round(sum(u["total_bonuses"] for u in by_unit_list), 2)
    total_gross = round(sum(u["total_gross"] for u in by_unit_list), 2)
    total_insurance = round(sum(u["total_insurance"] for u in by_unit_list), 2)
    total_tax = round(sum(u["total_tax"] for u in by_unit_list), 2)
    total_penalties = round(sum(u["total_penalties"] for u in by_unit_list), 2)
    total_bhxh_advance = round(sum(u["total_bhxh_advance"] for u in by_unit_list), 2)
    total_other_deductions = round(max(0.0, total_gross + total_bhxh_advance - sum(u["total_net"] for u in by_unit_list) - total_insurance - total_tax), 2)
    total_deductions = round(sum(u["total_deductions"] for u in by_unit_list), 2)
    total_net = round(sum(u["total_net"] for u in by_unit_list), 2)
    total_burden = round(sum(u["employer_burden"] for u in by_unit_list), 2)
    total_tcow = round(sum(u["tcow"] for u in by_unit_list), 2)

    budget_cap_val = float(budget_cap or 1250000000.0)
    budget_used_percent = round((total_tcow / budget_cap_val) * 100.0, 2) if budget_cap_val > 0 else 0.0
    is_budget_warning = budget_used_percent >= 95.0

    company_totals = {
        "total_headcount": total_headcount,
        "total_fixed_income": total_fixed,
        "total_variable_income": total_variable,
        "total_base_salary": total_base,
        "total_allowance_fund": total_allowance,
        "total_overtime_fund": total_overtime,
        "total_commission_fund": total_commission,
        "total_bonus_fund": total_bonus,
        "total_gross_fund": total_gross,
        "total_insurance_fund": total_insurance,
        "total_tax_fund": total_tax,
        "total_penalties_fund": total_penalties,
        "total_other_deductions_fund": total_other_deductions,
        "total_deductions_fund": total_deductions,
        "total_bhxh_advance": total_bhxh_advance,
        "total_net_fund": total_net,
        "total_employer_burden": total_burden,
        "total_tcow": total_tcow,
        "total_cash_disbursement": total_net,
        "budget_cap": budget_cap_val,
        "budget_used_percent": budget_used_percent,
        "is_budget_warning": is_budget_warning
    }

    flat_details = [
        {
            **emp,
            "store_name": emp["cost_center"],
            "salary_period": period_str,
            "total_allowances": emp["allowances"],
            "bonus_amount": emp["bonuses"],
            "commission_amount": emp["commissions"],
            "total_insurance": emp["employee_insurance"],
        }
        for u in by_unit_list
        for emp in u["employees"]
    ]

    return {
        "salary_period": period_str,
        "company_totals": company_totals,
        "by_unit": by_unit_list,
        "details": flat_details,
        "total_net_salary": total_net,
        "total_gross_income": total_gross,
        "total_insurance_deducted": total_insurance,
        "total_commission_fund": total_commission,
        "total_allowances": total_allowance,
        "total_bonuses": total_bonus,
        "total_overtime": total_overtime,
        "total_tax_deducted": total_tax,
        "total_penalties_deducted": total_penalties,
        "total_other_deductions": total_other_deductions,
        "total_employer_burden": total_burden,
        "total_tcow": total_tcow,
        "budget_cap": budget_cap_val,
        "budget_used_percent": budget_used_percent,
        "is_budget_warning": is_budget_warning
    }


# ===================================================================================
# 5. BÁO CÁO HIỆU SUẤT BÁN LẺ & TỶ LỆ ĐẠT KPI DOANH SỐ
# ===================================================================================

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Đối chiếu "Hoa hồng doanh số" & Hiệu suất bán lẻ 3 ngành hàng
# Tab: "Báo cáo lương tháng" — Biểu đồ "Cơ cấu thu nhập Gross" (ReportsPage.tsx)
# ==============================================================================
@router.get("/sales-performance", summary="Báo cáo hiệu suất bán lẻ 3 ngành hàng và tỷ lệ hoàn thành KPI")
async def get_sales_performance_report(
    period: Optional[str] = Query("2026-09", description="Kỳ doanh số (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Báo cáo phân tích doanh thu 3 nhóm sản phẩm: Điện thoại, Laptop, Phụ kiện,
    tỷ lệ đạt chỉ tiêu KPI và tiền thưởng nóng KPI của từng nhân viên và cửa hàng.
    """
    period_str = period if isinstance(period, str) and period else local_now().date().strftime('%Y-%m')
    filter_store_id = store_id if isinstance(store_id, int) else None
    params = {"period": period_str}
    where_extra = ""

    if filter_store_id:
        where_extra = " AND es.store_id = :sid"
        params["sid"] = filter_store_id

    # 1. Chi tiết theo từng nhân viên
    emp_res = (await db.execute(text(f"""
        SELECT 
            es.sale_record_id, es.employee_id, e.employee_code, e.full_name as employee_name,
            s.store_name, es.salary_period,
            es.phone_revenue, es.laptop_revenue, es.accessory_revenue, es.total_revenue,
            es.target_kpi, es.kpi_achievement_rate,
            COALESCE(c.commission_amount, 0) as commission_amount,
            COALESCE(c.kpi_bonus_amount, 0) as kpi_bonus_amount
        FROM employee_sales es
        JOIN employees e ON es.employee_id = e.employee_id
        LEFT JOIN stores s ON es.store_id = s.store_id
        LEFT JOIN commissions c ON es.sale_record_id = c.sale_record_id
        WHERE es.salary_period = :period {where_extra}
        ORDER BY es.total_revenue DESC
    """), params)).mappings().all()

    # 2. Tổng hợp theo 3 nhóm ngành hàng
    totals_res = (await db.execute(text(f"""
        SELECT 
            COALESCE(SUM(phone_revenue), 0) as total_phone_revenue,
            COALESCE(SUM(laptop_revenue), 0) as total_laptop_revenue,
            COALESCE(SUM(accessory_revenue), 0) as total_accessory_revenue,
            COALESCE(SUM(total_revenue), 0) as grand_total_revenue,
            COALESCE(SUM(target_kpi), 0) as total_target_kpi
        FROM employee_sales es
        WHERE es.salary_period = :period {where_extra}
    """), params)).mappings().first()

    tot_dict = dict(totals_res) if totals_res else {}
    grand_total = float(tot_dict.get("grand_total_revenue", 0) or 0)
    target_total = float(tot_dict.get("total_target_kpi", 0) or 0)
    avg_kpi_rate = round((grand_total / target_total * 100), 1) if target_total > 0 else 0.0

    records_list = [
        {
            **dict(r),
            "phone_revenue": float(r.get("phone_revenue", 0) or 0),
            "laptop_revenue": float(r.get("laptop_revenue", 0) or 0),
            "accessory_revenue": float(r.get("accessory_revenue", 0) or 0),
            "total_revenue": float(r.get("total_revenue", 0) or 0),
            "target_kpi": float(r.get("target_kpi", 0) or 0),
            "kpi_completion_rate": float(r.get("kpi_achievement_rate", 0) or 0),
            "commission_amount": float(r.get("commission_amount", 0) or 0),
            "kpi_bonus_amount": float(r.get("kpi_bonus_amount", 0) or 0),
        }
        for r in emp_res
    ]

    summary_obj = {
        **tot_dict,
        "grand_total_revenue": grand_total,
        "total_target_kpi": target_total,
        "avg_kpi_completion_rate": avg_kpi_rate,
        "total_sales_employees": len(records_list),
        "total_commission_paid": sum(float(r.get("commission_amount", 0) or 0) for r in records_list)
    }

    return {
        "salary_period": period_str,
        "revenue_breakdown": tot_dict,
        "sales_staff_details": [dict(r) for r in emp_res],
        "summary": summary_obj,
        "records": records_list
    }


# ===================================================================================
# 7. XUẤT DỮ LIỆU BÁO CÁO RA FILE EXCEL & CSV (SPEC 9.5 & RUBRIC SGU)
# ===================================================================================

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Xuất Excel "Cơ cấu nhân sự cuối kỳ" & "Cơ cấu trình độ học vấn"
# ==============================================================================
@router.get("/export/demographics/excel", summary="Xuất báo cáo nhân sự & học vấn ra file Excel (.xlsx) chuẩn TechZone (Rubric III.3.1.5)")
async def export_demographics_excel(
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Xuất dữ liệu báo cáo nhân sự, bằng cấp học vấn, thâm niên và mức lương hợp đồng ra file Excel (.xlsx).
    """
    data = await get_demographics_report(store_id=store_id, current_user=current_user, db=db)
    details = data.get("details", [])
    if not details:
        raise HTTPException(status_code=404, detail="Không có dữ liệu nhân sự để xuất báo cáo")

    columns = [
        {"key": "employee_code", "title": "Mã NV", "width": 12, "align": "center"},
        {"key": "full_name", "title": "Họ và Tên", "width": 24},
        {"key": "store_name", "title": "Cửa hàng Chi nhánh", "width": 22},
        {"key": "department_name", "title": "Phòng ban", "width": 20},
        {"key": "position_name", "title": "Chức vụ", "width": 18},
        {"key": "education_level", "title": "Trình độ học vấn", "width": 18, "align": "center"},
        {"key": "basic_salary", "title": "Lương HĐ", "width": 16, "format": "currency"},
        {"key": "salary_bracket", "title": "Khung bậc lương", "width": 18},
        {"key": "seniority_years", "title": "Thâm niên (năm)", "width": 16, "format": "number"},
        {"key": "seniority_group", "title": "Nhóm thâm niên", "width": 16},
        {"key": "employment_status", "title": "Trạng thái", "width": 14, "align": "center"}
    ]

    file_stream = create_styled_excel(
        company_name=(await get_company_profile(db)).get("name"),
        title="BÁO CÁO CƠ CẤU NHÂN SỰ & HỌC VẤN TOÀN CHUỖI",
        subtitle=f"Ngày xuất: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')} - Tổng số nhân sự: {len(details)} người",
        columns=columns,
        data=[dict(d) for d in details],
        include_totals=False
    )

    filename = f"Bao_Cao_Nhan_Su_TechZone_{datetime.now().strftime('%Y%m%d')}.xlsx"
    return StreamingResponse(
        file_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Xuất CSV "Cơ cấu nhân sự cuối kỳ" (UTF-8 BOM)
# ==============================================================================
@router.get("/export/demographics/csv", summary="Xuất báo cáo nhân sự ra file CSV (UTF-8 BOM)")
async def export_demographics_csv(
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    data = await get_demographics_report(store_id=store_id, current_user=current_user, db=db)
    details = data.get("details", [])
    if not details:
        raise HTTPException(status_code=404, detail="Không có dữ liệu nhân sự để xuất báo cáo")

    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output)
    writer.writerow([
        "Mã NV", "Họ và Tên", "Cửa hàng", "Phòng ban", "Chức vụ",
        "Trình độ học vấn", "Lương HĐ", "Khung lương", "Thâm niên (năm)",
        "Nhóm thâm niên", "Trạng thái"
    ])

    for d in details:
        writer.writerow([
            d.get("employee_code"), d.get("full_name"), d.get("store_name"),
            d.get("department_name"), d.get("position_name"), d.get("education_level"),
            d.get("basic_salary"), d.get("salary_bracket"), d.get("seniority_years"),
            d.get("seniority_group"), d.get("employment_status")
        ])

    csv_bytes = output.getvalue().encode('utf-8')
    filename = f"Bao_Cao_Nhan_Su_{datetime.now().strftime('%Y%m%d')}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Nút "Tải bảng lương Excel"
# Tab: "Báo cáo lương tháng" — Xuất "Bảng tổng hợp & đối soát quỹ lương theo đơn vị" (.xlsx) (ReportsPage.tsx)
# ==============================================================================
@router.get("/export/payroll-summary/excel", summary="Xuất báo cáo quỹ lương theo chi nhánh ra file Excel (.xlsx)")
async def export_payroll_fund_excel(
    period: Optional[str] = Query("2026-09", description="Kỳ lương (YYYY-MM)"),
    current_user: dict = Depends(require_roles(["DIRECTOR", "HR_MANAGER", "STORE_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    fund_data = await get_payroll_fund_summary(period=period, store_id=None, budget_cap=None, current_user=current_user, db=db)
    by_unit = fund_data.get("by_unit", [])
    if not by_unit:
        raise HTTPException(status_code=404, detail=f"Không có dữ liệu quỹ lương trong kỳ {period}")

    columns = [
        {"key": "unit_name", "title": "Đơn vị (Cost Center)", "width": 26},
        {"key": "employee_count", "title": "Số lượng NS", "width": 14, "format": "number"},
        {"key": "fixed_income", "title": "Lương CB & Phụ cấp (Cố định)", "width": 22, "format": "currency"},
        {"key": "variable_income", "title": "Thu nhập biến đổi (OT+HH+Thưởng)", "width": 24, "format": "currency"},
        {"key": "total_gross", "title": "Tổng Lương Gộp (Gross)", "width": 22, "format": "currency"},
        {"key": "total_deductions", "title": "Khấu trừ theo báo cáo hiện tại", "width": 28, "format": "currency"},
        {"key": "total_net", "title": "Thực nhận (Net)", "width": 22, "format": "currency"},
        {"key": "employer_burden", "title": "Chi phí DN đóng (23.5%)", "width": 22, "format": "currency"},
        {"key": "tcow", "title": "Tổng Chi Phí (TCOW)", "width": 24, "format": "currency"},
        {"key": "payment_status", "title": "Trạng thái", "width": 14}
    ]

    total_keys = [
        "employee_count", "fixed_income", "variable_income",
        "total_gross", "total_deductions", "total_net",
        "employer_burden", "tcow"
    ]

    detail_columns = [
        {"key": "employee_code", "title": "Mã nhân viên", "width": 16},
        {"key": "employee_name", "title": "Họ và tên", "width": 26},
        {"key": "cost_center", "title": "Đơn vị (Cost Center)", "width": 24},
        {"key": "position_name", "title": "Chức vụ", "width": 20},
        {"key": "actual_working_days", "title": "Ngày công thực tế", "width": 18, "format": "number"},
        {"key": "standard_working_days", "title": "Ngày công chuẩn", "width": 18, "format": "number"},
        {"key": "contract_salary", "title": "Lương hợp đồng hiển thị", "width": 24, "format": "currency"},
        {"key": "base_salary", "title": "Lương cơ bản theo báo cáo", "width": 26, "format": "currency"},
        {"key": "allowances", "title": "Phụ cấp", "width": 18, "format": "currency"},
        {"key": "overtime", "title": "OT trong phiếu lương", "width": 22, "format": "currency"},
        {"key": "commissions", "title": "Hoa hồng", "width": 18, "format": "currency"},
        {"key": "bonuses", "title": "Thưởng", "width": 18, "format": "currency"},
        {"key": "gross_income", "title": "Tổng thu nhập (Gross)", "width": 24, "format": "currency"},
        {"key": "employee_insurance", "title": "Bảo hiểm NLĐ", "width": 20, "format": "currency"},
        {"key": "tax", "title": "Thuế theo báo cáo", "width": 20, "format": "currency"},
        {"key": "penalties", "title": "Phạt được endpoint tổng hợp", "width": 28, "format": "currency"},
        {"key": "deductions", "title": "Khấu trừ theo báo cáo hiện tại", "width": 30, "format": "currency"},
        {"key": "net_salary", "title": "Net trên phiếu lương", "width": 24, "format": "currency"},
        {"key": "insurance_base", "title": "Cơ sở bảo hiểm báo cáo", "width": 26, "format": "currency"},
        {"key": "employer_burden", "title": "Chi phí DN theo báo cáo", "width": 26, "format": "currency"},
        {"key": "tcow", "title": "TCOW cá nhân theo báo cáo", "width": 28, "format": "currency"},
        {"key": "payment_status", "title": "Trạng thái phiếu lương", "width": 24},
    ]
    detail_rows = []
    for unit in by_unit:
        for employee in unit.get("employees", []):
            detail = dict(employee)
            detail["cost_center"] = unit.get("unit_name")
            detail_rows.append(detail)

    exported_at = datetime.now().strftime('%d/%m/%Y %H:%M:%S')
    company_name = (await get_company_profile(db)).get("name")
    report_title = f"BÁO CÁO QUẢN TRỊ CHI PHÍ NHÂN SỰ TOÀN PHẦN (TCOW) - KỲ {period}"
    file_stream = create_multisheet_excel(
        company_name=company_name,
        sheets=[
            {
                "sheet_name": "Tổng hợp TCOW",
                "title": report_title,
                "subtitle": f"Ngày xuất: {exported_at} - Chuỗi bán lẻ TechZone",
                "columns": columns,
                "data": [dict(unit) for unit in by_unit],
                "include_totals": True,
                "total_keys": total_keys,
            },
            {
                "sheet_name": "Chi tiết nhân sự",
                "title": f"CHI TIẾT QUỸ LƯƠNG THEO NHÂN SỰ - KỲ {period}",
                "subtitle": f"Giá trị lấy nguyên trạng từ response Quỹ lương; ngày xuất: {exported_at}",
                "columns": detail_columns,
                "data": detail_rows,
                "include_totals": False,
                "freeze_cell": "E6",
            },
        ],
    )

    filename = f"Bao_Cao_TCOW_TechZone_{period}.xlsx"
    return StreamingResponse(
        file_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# ===================================================================================
# 8. CÁC ENDPOINT XU HƯỚNG PHỤC VỤ BIỂU ĐỒ RECHARTS (DASHBOARD CHARTS)
# ===================================================================================

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Biểu đồ 1: "Xu hướng biến động quân số"
# Tab: "Biến động & cơ cấu nhân sự" — AreaChart 6 tháng (ReportsPage.tsx)
# ==============================================================================
@router.get("/headcount-trend", summary="Xu hướng biến động quân số và tuyển dụng theo tháng")
async def get_headcount_trend(
    months: int = Query(6, ge=3, le=24, description="Số tháng thống kê gần nhất"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db),
    period: Optional[str] = Query(None, description="Tháng kết thúc (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng")
):
    """
    Thống kê xu hướng biến động nhân sự:
    - Tuyển mới (hired / new_hires)
    - Nghỉ việc (resigned)
    - Tổng nhân sự cuối kỳ (active_total / active_count)
    """
    num_months = months if isinstance(months, int) else 6
    end_month = _report_month_start(period) if isinstance(period, str) else local_now().date().replace(day=1)
    params = {"months": num_months, "end_month": end_month}
    store_join = "TRUE"
    if isinstance(store_id, int):
        store_join = "e.store_id IS NOT DISTINCT FROM NULLIF(:store_id, 0)"
        params["store_id"] = store_id
    rows = (await db.execute(text(f"""
        WITH bounds AS (
            SELECT CAST(:end_month AS date) AS end_month
        ), months AS (
            SELECT month::date AS month_start,
                   (month + interval '1 month')::date AS next_month
            FROM bounds CROSS JOIN LATERAL generate_series(
                end_month - (:months - 1) * interval '1 month',
                end_month, interval '1 month'
            ) AS month
        )
        SELECT to_char(month_start, 'YYYY-MM') AS period,
               count(*) FILTER (WHERE join_date >= month_start AND join_date < next_month) AS hired,
               count(*) FILTER (WHERE resignation_date >= month_start AND resignation_date < next_month) AS resigned,
               count(*) FILTER (WHERE {_headcount_at('(next_month - 1)')}) AS active
        FROM months LEFT JOIN employees e ON {store_join}
        GROUP BY month_start
        ORDER BY month_start
    """), params)).mappings().all()

    result = []
    for row in rows:
        period = row["period"]
        new_hires = row["hired"]
        final_active = row["active"]
        result.append({
            "period": period,
            "month": period,
            "new_hires": new_hires,
            "hired": new_hires,
            "resigned": row["resigned"],
            "active_count": final_active,
            "active_total": final_active
        })

    return result


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Biểu đồ 1: "Biến động quỹ chi trả tiền lương qua các kỳ" / "Xu hướng tổng quỹ lương"
# Tab: "Báo cáo lương tháng" — ComposedChart 6 kỳ (ReportsPage.tsx)
# ==============================================================================
@router.get("/payroll-trend", summary="Xu hướng tổng quỹ lương các kỳ gần nhất")
async def get_payroll_trend(
    limit: int = Query(6, ge=2, le=12, description="Số kỳ lương gần nhất"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db),
    period: Optional[str] = Query(None, description="Tháng kết thúc (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng")
):
    """
    Thống kê biến động quỹ lương:
    - Tổng lương gộp (Gross)
    - Tổng lương thực nhận (Net)
    - Tổng trích nộp bảo hiểm (Insurance)
    - Số lượng nhân sự nhận lương
    """
    num_limit = limit if isinstance(limit, int) else 6
    params = {"limit": num_limit}
    filters = []
    if isinstance(period, str):
        params["period"] = _report_month_start(period).strftime("%Y-%m")
        filters.append("p.salary_period <= :period")
    if isinstance(store_id, int):
        params["store_id"] = store_id
        filters.append("e.store_id IS NOT DISTINCT FROM NULLIF(:store_id, 0)")
    where_clause = " WHERE " + " AND ".join(filters) if filters else ""
    query = text(f"""
        SELECT 
            salary_period,
            COUNT(payroll_id) as employee_count,
            COALESCE(SUM(gross_income), 0) as total_gross,
            COALESCE(SUM(net_salary), 0) as total_net,
            COALESCE(SUM(total_insurance), 0) as total_insurance,
            COALESCE(SUM(total_allowances), 0) as total_allowances,
            COALESCE(SUM(total_bonuses), 0) as total_bonuses
        FROM payrolls p
        JOIN employees e ON e.employee_id = p.employee_id
        {where_clause}
        GROUP BY salary_period
        ORDER BY salary_period DESC
        LIMIT :limit
    """)
    res = await db.execute(query, params)
    rows = res.mappings().all()
    # Sắp xếp theo chiều thời gian tăng dần để vẽ biểu đồ
    sorted_rows = sorted(rows, key=lambda x: x["salary_period"])
    return [
        {
            "salary_period": r["salary_period"],
            "period": r["salary_period"],
            "employee_count": int(r["employee_count"] or 0),
            "total_gross": float(r["total_gross"] or 0),
            "gross_total": float(r["total_gross"] or 0),
            "total_net": float(r["total_net"] or 0),
            "net_total": float(r["total_net"] or 0),
            "total_insurance": float(r["total_insurance"] or 0),
            "insurance_total": float(r["total_insurance"] or 0),
            "total_allowances": float(r["total_allowances"] or 0),
            "total_bonuses": float(r["total_bonuses"] or 0),
            "bonus_total": float(r["total_bonuses"] or 0),
        }
        for r in sorted_rows
    ]


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Tab "Chấm công & nghỉ phép" (ReportsPage.tsx)
# - Thẻ KPI 3: "Tỷ lệ chuyên cần đúng giờ" (Tổng giờ làm & Tăng ca OT)
# - Biểu đồ 1: "Tỷ lệ trạng thái chấm công tháng" / "Tỷ lệ chuyên cần & trạng thái chấm công"
# - Bảng: "Chi tiết chuyên cần & nghỉ phép theo điểm bán"
# ==============================================================================
@router.get("/attendance-summary", summary="Thống kê chuyên cần và làm thêm giờ trong kỳ")
async def get_attendance_summary(
    period: Optional[str] = Query(None, description="Kỳ thống kê (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Thống kê tình hình chấm công trong tháng:
    - Tỷ lệ các trạng thái (Đúng giờ, Đi muộn, Về sớm, Nghỉ phép)
    - Tổng giờ làm việc thực tế và OT
    - Tỷ lệ đúng giờ (On-time Rate)
    """
    today = local_now().date()
    period_str = period if isinstance(period, str) and period else today.strftime('%Y-%m')
    params = {"period": period_str}
    store_join_att = " JOIN employees e ON a.employee_id = e.employee_id"
    details_store_filter = ""
    if store_id is not None and isinstance(store_id, int):
        if store_id == 0:
            details_store_filter = " AND e.store_id IS NULL"
        else:
            params["sid"] = store_id
            details_store_filter = " AND (a.store_id = :sid OR e.store_id = :sid)"

    # [Huỳnh Viễn Thông | UI] Biểu đồ "Tỷ lệ trạng thái chấm công tháng" / "Tỷ lệ chuyên cần & trạng thái chấm công"
    # 1. Phân bổ theo trạng thái chấm công
    status_query = text(f"""
        SELECT 
            a.status,
            COUNT(*) as count
        FROM attendances a
        {store_join_att}
        WHERE TO_CHAR(a.work_date, 'YYYY-MM') = :period {details_store_filter}
        GROUP BY a.status
    """)
    status_rows = (await db.execute(status_query, params)).mappings().all()

    # [Huỳnh Viễn Thông | UI] Thẻ KPI "Tỷ lệ chuyên cần đúng giờ" — Tổng lượt công, giờ làm thực tế & giờ tăng ca (OT)
    # 2. Tổng giờ làm, giờ OT và số lượt chấm công
    totals_query = text(f"""
        SELECT 
            COUNT(*) as total_records,
            COALESCE(SUM(a.actual_work_hours), 0) as total_working_hours,
            COALESCE(SUM(a.overtime_hours), 0) as total_ot_hours,
            COALESCE(SUM(a.late_minutes), 0) as total_late_minutes,
            COUNT(*) FILTER (WHERE a.status = 'NORMAL') as on_time_count,
            COUNT(*) FILTER (WHERE a.status IN ('LATE', 'LATE_AND_EARLY')) as late_count
        FROM attendances a
        {store_join_att}
        WHERE TO_CHAR(a.work_date, 'YYYY-MM') = :period {details_store_filter}
    """)
    totals = (await db.execute(totals_query, params)).mappings().first()

    total_records = totals["total_records"] if totals else 0
    on_time_count = totals["on_time_count"] if totals else 0
    ontime_rate = round((on_time_count / total_records * 100), 1) if total_records > 0 else 100.0

    status_label_map = {
        "NORMAL": "Đúng giờ",
        "LATE": "Đi muộn",
        "EARLY": "Về sớm",
        "LATE_AND_EARLY": "Đi muộn & Về sớm",
        "ABSENT": "Vắng mặt",
        "ON_LEAVE": "Nghỉ phép",
        "ANNUAL_LEAVE": "Nghỉ phép năm",
        "MATERNITY_LEAVE": "Nghỉ thai sản",
        "SICK_LEAVE": "Nghỉ ốm đau",
        "UNPAID_LEAVE": "Nghỉ không lương"
    }
    by_status = [
        {
            "status": r["status"],
            "label": status_label_map.get(r["status"], r["status"]),
            "count": int(r["count"]),
            "rate": round((r["count"] / max(total_records, 1)) * 100, 1)
        }
        for r in status_rows
    ]

    # 3. Giờ OT theo từng ngày trong kỳ (Top ngày có OT)
    ot_daily_query = text(f"""
        SELECT 
            TO_CHAR(a.work_date, 'DD/MM') as day,
            COALESCE(SUM(a.overtime_hours), 0) as ot_hours
        FROM attendances a
        {store_join_att}
        WHERE TO_CHAR(a.work_date, 'YYYY-MM') = :period AND a.overtime_hours > 0 {details_store_filter}
        GROUP BY a.work_date
        ORDER BY a.work_date ASC
        LIMIT 15
    """)
    daily_ot = (await db.execute(ot_daily_query, params)).mappings().all()

    # 4. Chi tiết các lượt chấm công trong kỳ phục vụ drill-down
    att_details_query = text(f"""
        SELECT 
            a.attendance_id,
            a.employee_id,
            e.employee_code,
            e.full_name as employee_name,
            COALESCE(e.store_id, 0) as store_id,
            COALESCE(s.store_name, 'Văn phòng chính') as store_name,
            TO_CHAR(a.work_date, 'DD/MM/YYYY') as work_date,
            TO_CHAR(a.work_date, 'YYYY-MM-DD') as work_date_iso,
            TO_CHAR(a.check_in_time, 'HH24:MI') as check_in_time,
            TO_CHAR(a.check_out_time, 'HH24:MI') as check_out_time,
            COALESCE(a.actual_work_hours, 0) as actual_work_hours,
            COALESCE(a.overtime_hours, 0) as overtime_hours,
            COALESCE(a.late_minutes, 0) as late_minutes,
            a.status,
            CASE 
                WHEN a.status = 'NORMAL' THEN 'Đúng giờ'
                WHEN a.status = 'LATE' THEN 'Đi muộn'
                WHEN a.status = 'EARLY' THEN 'Về sớm'
                WHEN a.status = 'LATE_AND_EARLY' THEN 'Đi muộn & Về sớm'
                WHEN a.status = 'ABSENT' THEN 'Vắng mặt'
                WHEN a.status = 'ON_LEAVE' THEN 'Nghỉ phép'
                WHEN a.status = 'ANNUAL_LEAVE' THEN 'Nghỉ phép năm'
                WHEN a.status = 'MATERNITY_LEAVE' THEN 'Nghỉ thai sản'
                WHEN a.status = 'SICK_LEAVE' THEN 'Nghỉ ốm đau'
                WHEN a.status = 'UNPAID_LEAVE' THEN 'Nghỉ không lương'
                ELSE a.status
            END as status_label
        FROM attendances a
        JOIN employees e ON a.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        WHERE TO_CHAR(a.work_date, 'YYYY-MM') = :period {details_store_filter}
        ORDER BY a.work_date DESC, a.check_in_time ASC
    """)
    att_details = (await db.execute(att_details_query, params)).mappings().all()

    # [Huỳnh Viễn Thông | UI] Bảng "Chi tiết chuyên cần & nghỉ phép theo điểm bán" — Thống kê theo từng cơ sở
    # 5. Thống kê theo từng cơ sở phục vụ bảng chuyên cần chi tiết
    store_stats_query = text(f"""
        SELECT 
            COALESCE(e.store_id, 0) as store_id,
            COALESCE(s.store_name, 'Văn phòng chính') as store_name,
            COUNT(a.attendance_id) as total_records,
            COALESCE(SUM(a.actual_work_hours), 0) as total_working_hours,
            COALESCE(SUM(a.overtime_hours), 0) as total_ot_hours,
            COUNT(a.attendance_id) FILTER (WHERE a.status = 'NORMAL') as on_time_count
        FROM attendances a
        JOIN employees e ON a.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        WHERE TO_CHAR(a.work_date, 'YYYY-MM') = :period {details_store_filter}
        GROUP BY e.store_id, s.store_name
    """)
    store_stats_rows = (await db.execute(store_stats_query, params)).mappings().all()
    by_store = []
    for r in store_stats_rows:
        tot = int(r["total_records"])
        ontime = int(r["on_time_count"])
        rate = round((ontime / tot * 100), 1) if tot > 0 else 100.0
        by_store.append({
            "store_id": int(r["store_id"]),
            "store_name": r["store_name"],
            "total_records": tot,
            "on_time_count": ontime,
            "on_time_rate": rate,
            "total_working_hours": round(float(r["total_working_hours"]), 2),
            "total_ot_hours": round(float(r["total_ot_hours"]), 2),
        })

    return {
        "period": period_str,
        "total_records": total_records,
        "total_working_hours": float(totals["total_working_hours"]) if totals else 0.0,
        "total_ot_hours": float(totals["total_ot_hours"]) if totals else 0.0,
        "total_late_minutes": int(totals["total_late_minutes"]) if totals else 0,
        "on_time_rate": ontime_rate,
        "ontime_rate": ontime_rate,
        "on_time_count": on_time_count,
        "late_count": totals["late_count"] if totals else 0,
        "by_status": by_status,
        "status_distribution": [dict(r) for r in status_rows],
        "daily_ot": [dict(r) for r in daily_ot],
        "by_store": by_store,
        "details": [dict(r) for r in att_details]
    }


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Tab "Chấm công & nghỉ phép" (ReportsPage.tsx)
# - Biểu đồ 2: "Cơ cấu loại nghỉ phép (Số ngày nghỉ)" / "Cơ cấu đơn nghỉ phép"
# - Bảng: "Chi tiết chuyên cần & nghỉ phép theo điểm bán" (cột Đơn nghỉ phép)
# ==============================================================================
@router.get("/leave-summary", summary="Thống kê cơ cấu đơn nghỉ phép và tỷ lệ phê duyệt")
async def get_leave_summary(
    period: Optional[str] = Query(None, description="Kỳ thống kê (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Thống kê cơ cấu đơn xin nghỉ phép:
    - Số đơn theo loại nghỉ phép (Phép năm, Ốm đau, Thai sản, Việc riêng, Không lương)
    - Tình hình xử lý (Chờ duyệt, Đã duyệt, Từ chối)
    """
    today = local_now().date()
    period_str = period if isinstance(period, str) and period else today.strftime('%Y-%m')
    params = {"period": period_str}
    store_join = ""
    store_filter = ""
    if store_id is not None and isinstance(store_id, int):
        store_join = " JOIN employees e ON lr.employee_id = e.employee_id"
        if store_id == 0:
            store_filter = " AND e.store_id IS NULL"
        else:
            params["sid"] = store_id
            store_filter = " AND e.store_id = :sid"

    # [Huỳnh Viễn Thông | UI] Biểu đồ "Cơ cấu loại nghỉ phép (Số ngày nghỉ)" / "Cơ cấu đơn nghỉ phép"
    # 1. Phân bổ theo loại đơn nghỉ
    types_query = text(f"""
        SELECT 
            COALESCE(lt.type_name, 'Khác') as type_name,
            COUNT(lr.request_id) as count,
            COALESCE(SUM(lr.total_days), 0) as total_days
        FROM leave_requests lr
        {store_join}
        LEFT JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        WHERE TO_CHAR(lr.start_date, 'YYYY-MM') = :period {store_filter}
        GROUP BY lt.type_name
        ORDER BY count DESC
    """)
    type_rows = (await db.execute(types_query, params)).mappings().all()

    # 2. Phân bổ theo trạng thái phê duyệt
    status_query = text(f"""
        SELECT 
            lr.status,
            COUNT(*) as count
        FROM leave_requests lr
        {store_join}
        WHERE TO_CHAR(lr.start_date, 'YYYY-MM') = :period {store_filter}
        GROUP BY lr.status
    """)
    status_rows = (await db.execute(status_query, params)).mappings().all()

    total_requests = sum(r["count"] for r in status_rows)
    approved_count = sum(r["count"] for r in status_rows if r["status"] == "HR_APPROVED")
    pending_count = sum(r["count"] for r in status_rows if r["status"] in ("PENDING", "STORE_APPROVED"))

    status_label_map = {
        "PENDING": "Chờ duyệt",
        "STORE_APPROVED": "Cửa hàng đã duyệt",
        "HR_APPROVED": "Đã duyệt",
        "REJECTED": "Từ chối",
        "CANCELLED": "Đã hủy"
    }
    by_status = [
        {
            "status": r["status"],
            "label": status_label_map.get(r["status"], r["status"]),
            "count": int(r["count"])
        }
        for r in status_rows
    ]

    by_type = [
        {
            "type_name": r["type_name"],
            "count": int(r["count"]),
            "days": float(r["total_days"]),
            "total_days": float(r["total_days"])
        }
        for r in type_rows
    ]

    # 3. Danh sách chi tiết các đơn xin nghỉ trong kỳ phục vụ drill-down
    leave_details_query = text(f"""
        SELECT 
            lr.request_id,
            lr.employee_id,
            e.employee_code,
            e.full_name as employee_name,
            COALESCE(e.store_id, 0) as store_id,
            COALESCE(s.store_name, 'Văn phòng chính') as store_name,
            COALESCE(lt.type_name, 'Khác') as type_name,
            TO_CHAR(lr.start_date, 'DD/MM/YYYY') as start_date,
            TO_CHAR(lr.end_date, 'DD/MM/YYYY') as end_date,
            TO_CHAR(lr.start_date, 'YYYY-MM') as start_period,
            lr.total_days,
            lr.reason,
            lr.status,
            CASE 
                WHEN lr.status = 'HR_APPROVED' THEN 'Đã duyệt'
                WHEN lr.status = 'STORE_APPROVED' THEN 'Cửa hàng đã duyệt'
                WHEN lr.status = 'PENDING' THEN 'Chờ duyệt'
                WHEN lr.status = 'REJECTED' THEN 'Từ chối'
                WHEN lr.status = 'CANCELLED' THEN 'Đã hủy'
                ELSE lr.status
            END as status_label
        FROM leave_requests lr
        JOIN employees e ON lr.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        WHERE TO_CHAR(lr.start_date, 'YYYY-MM') = :period {store_filter}
        ORDER BY lr.start_date DESC
    """)
    leave_details = (await db.execute(leave_details_query, params)).mappings().all()

    # [Huỳnh Viễn Thông | UI] Bảng "Chi tiết chuyên cần & nghỉ phép theo điểm bán" — Đơn nghỉ phép theo từng cơ sở
    # 4. Thống kê đơn nghỉ phép theo từng cơ sở
    leave_store_query = text(f"""
        SELECT 
            COALESCE(e.store_id, 0) as store_id,
            COALESCE(s.store_name, 'Văn phòng chính') as store_name,
            COUNT(lr.request_id) as total_requests
        FROM leave_requests lr
        JOIN employees e ON lr.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        WHERE TO_CHAR(lr.start_date, 'YYYY-MM') = :period {store_filter}
        GROUP BY e.store_id, s.store_name
    """)
    leave_store_rows = (await db.execute(leave_store_query, params)).mappings().all()
    leave_by_store = [
        {
            "store_id": int(r["store_id"]),
            "store_name": r["store_name"],
            "total_requests": int(r["total_requests"])
        }
        for r in leave_store_rows
    ]

    return {
        "period": period_str,
        "total_requests": total_requests,
        "approved_count": approved_count,
        "pending_count": pending_count,
        "by_type": by_type,
        "by_status": by_status,
        "by_store": leave_by_store,
        "details": [dict(r) for r in leave_details]
    }


# ===================================================================================
# 9. XUẤT BÁO CÁO TỔNG QUAN ĐA SHEET EXCEL (MULTI-SHEET WORKBOOK)
# ===================================================================================

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Nút "Xuất Excel" / "Excel báo cáo tháng" / "Xuất Excel Chấm công & Phép"
# Trang: "Trung tâm báo cáo & thống kê" — Xuất Workbook 4 Sheet (ReportsPage.tsx)
# ==============================================================================
@router.get("/export/overview/excel", summary="Xuất báo cáo tổng quan đa trang (Workbook) chuẩn TechZone")
async def export_overview_excel(
    period: Optional[str] = Query(None, description="Kỳ báo cáo (YYYY-MM)"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_roles(["DIRECTOR", "HR_MANAGER", "STORE_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Xuất file Excel tích hợp 4 Sheet dữ liệu quản trị chuẩn:
    - Sheet 1: Cơ cấu nhân sự & Học vấn
    - Sheet 2: Tổng hợp chi phí quỹ lương
    - Sheet 3: Bảng kê chấm công & Chuyên cần
    - Sheet 4: Sổ theo dõi đơn nghỉ phép
    """
    roles = current_user.get("roles", [])
    if "STORE_MANAGER" in roles and not set(roles).intersection({"HR_MANAGER", "DIRECTOR"}):
        user_store_id = current_user.get("store_id")
        if not user_store_id:
            raise HTTPException(403, "Tài khoản chưa được gán cửa hàng.")
        store_id = user_store_id

    today = local_now().date()
    period_str = period if isinstance(period, str) and period else today.strftime('%Y-%m')

    # 1. Dữ liệu Cơ cấu nhân sự
    demo_data = await get_demographics_report(store_id=store_id, current_user=current_user, db=db, period=period_str)
    demo_rows = [dict(d) for d in demo_data.get("details", [])]

    demo_columns = [
        {"key": "employee_code", "title": "Mã NV", "width": 12, "align": "center"},
        {"key": "full_name", "title": "Họ và Tên", "width": 24},
        {"key": "store_name", "title": "Cửa hàng Chi nhánh", "width": 22},
        {"key": "department_name", "title": "Phòng ban", "width": 20},
        {"key": "position_name", "title": "Chức vụ", "width": 18},
        {"key": "education_level", "title": "Trình độ học vấn", "width": 18, "align": "center"},
        {"key": "basic_salary", "title": "Lương HĐ", "width": 16, "format": "currency"},
        {"key": "salary_bracket", "title": "Khung bậc lương", "width": 18},
        {"key": "seniority_years", "title": "Thâm niên (năm)", "width": 16, "format": "number"},
        {"key": "seniority_group", "title": "Nhóm thâm niên", "width": 16},
        {"key": "employment_status", "title": "Trạng thái", "width": 14, "align": "center"}
    ]

    # 2. Dữ liệu Quỹ lương
    fund_data = await get_payroll_fund_summary(period=period_str, store_id=store_id, budget_cap=None, current_user=current_user, db=db)
    fund_rows = [dict(u) for u in fund_data.get("by_unit", [])]

    fund_columns = [
        {"key": "unit_name", "title": "Chi nhánh / Phòng ban", "width": 26},
        {"key": "employee_count", "title": "Số lượng NV", "width": 14, "format": "number"},
        {"key": "total_base_salary", "title": "Tổng lương CB", "width": 18, "format": "currency"},
        {"key": "total_overtime", "title": "Tổng tăng ca OT", "width": 16, "format": "currency"},
        {"key": "total_allowances", "title": "Tổng phụ cấp", "width": 16, "format": "currency"},
        {"key": "total_commissions", "title": "Tổng hoa hồng", "width": 16, "format": "currency"},
        {"key": "total_bonuses", "title": "Tổng tiền thưởng", "width": 16, "format": "currency"},
        {"key": "total_gross", "title": "Tổng chi phí Gross", "width": 20, "format": "currency"},
        {"key": "total_insurance", "title": "Trích nộp BHXH", "width": 16, "format": "currency"},
        {"key": "total_net", "title": "Tổng thực lĩnh (Net)", "width": 20, "format": "currency"}
    ]

    # 3. Dữ liệu Chấm công chi tiết
    att_data = await get_attendance_summary(period=period_str, store_id=store_id, current_user=current_user, db=db)
    att_rows = [dict(a) for a in att_data.get("details", [])]
    att_columns = [
        {"key": "employee_code", "title": "Mã NV", "width": 12, "align": "center"},
        {"key": "employee_name", "title": "Họ và Tên", "width": 24},
        {"key": "store_name", "title": "Cơ sở / Chi nhánh", "width": 24},
        {"key": "work_date", "title": "Ngày làm việc", "width": 14, "align": "center"},
        {"key": "check_in_time", "title": "Giờ vào", "width": 12, "align": "center"},
        {"key": "check_out_time", "title": "Giờ ra", "width": 12, "align": "center"},
        {"key": "actual_work_hours", "title": "Giờ làm thực", "width": 14, "format": "number"},
        {"key": "overtime_hours", "title": "Tăng ca (OT)", "width": 14, "format": "number"},
        {"key": "late_minutes", "title": "Đi muộn (phút)", "width": 15, "format": "number"},
        {"key": "status_label", "title": "Trạng thái chuyên cần", "width": 22, "align": "center"}
    ]

    # 4. Dữ liệu Nghỉ phép chi tiết
    leave_data = await get_leave_summary(period=period_str, store_id=store_id, current_user=current_user, db=db)
    leave_rows = [dict(l) for l in leave_data.get("details", [])]
    leave_columns = [
        {"key": "employee_code", "title": "Mã NV", "width": 12, "align": "center"},
        {"key": "employee_name", "title": "Họ và Tên", "width": 24},
        {"key": "store_name", "title": "Chi nhánh", "width": 22},
        {"key": "type_name", "title": "Loại hình nghỉ phép", "width": 28},
        {"key": "start_date", "title": "Từ ngày", "width": 14, "align": "center"},
        {"key": "end_date", "title": "Đến ngày", "width": 14, "align": "center"},
        {"key": "total_days", "title": "Số ngày nghỉ", "width": 14, "format": "number"},
        {"key": "reason", "title": "Lý do xin nghỉ", "width": 36},
        {"key": "status_label", "title": "Trạng thái phê duyệt", "width": 20, "align": "center"}
    ]

    sheets = [
        {
            "sheet_name": "CƠ CẤU NHÂN SỰ",
            "title": "BÁO CÁO CƠ CẤU NHÂN SỰ TOÀN CHUỖI TECHZONE",
            "subtitle": f"Ngày xuất: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')} - Tổng cộng: {len(demo_rows)} nhân sự",
            "columns": demo_columns,
            "data": demo_rows,
            "include_totals": False
        },
        {
            "sheet_name": "QUỸ LƯƠNG ĐƠN VỊ",
            "title": f"BÁO CÁO TỔNG HỢP QUỸ LƯƠNG THEO ĐƠN VỊ - KỲ {period_str}",
            "subtitle": f"Ngày xuất: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')} - Chuỗi bán lẻ TechZone",
            "columns": fund_columns,
            "data": fund_rows,
            "include_totals": True,
            "total_keys": [
                "employee_count", "total_base_salary", "total_overtime",
                "total_allowances", "total_commissions", "total_bonuses",
                "total_gross", "total_insurance", "total_net"
            ]
        },
        {
            "sheet_name": "CHẤM CÔNG CHUYÊN CẦN",
            "title": f"BẢNG KÊ CHẤM CÔNG VÀ CHUYÊN CẦN CHI TIẾT - KỲ {period_str}",
            "subtitle": f"Ngày xuất: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')} - Tổng cộng: {len(att_rows)} lượt ca",
            "columns": att_columns,
            "data": att_rows,
            "include_totals": True,
            "total_keys": ["actual_work_hours", "overtime_hours", "late_minutes"]
        },
        {
            "sheet_name": "THEO DÕI NGHỈ PHÉP",
            "title": f"SỔ THEO DÕI ĐƠN NGHỈ PHÉP TOÀN HỆ THỐNG - KỲ {period_str}",
            "subtitle": f"Ngày xuất: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')} - Tổng cộng: {len(leave_rows)} đơn nghỉ phép",
            "columns": leave_columns,
            "data": leave_rows,
            "include_totals": True,
            "total_keys": ["total_days"]
        }
    ]

    file_stream = create_multisheet_excel(sheets, (await get_company_profile(db)).get("name"))
    filename = f"Bao_Cao_Tong_Hop_TechZone_{period_str}.xlsx"
    return Response(
        content=file_stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        }
    )


# ===================================================================================
# 6. BÁO CÁO MA TRẬN ĐA CHIỀU (CROSS-TAB MATRIX REPORTS THEO QUÝ / NĂM / ĐỐI TƯỢNG)
# Phục vụ thiết kế Main-Subform: Bảng ma trận Master -> Click hiển thị Subform Detail
# ===================================================================================

# ==============================================================================
# [Huỳnh Viễn Thông | UI] Tab 4: "So sánh lương theo kỳ" — Xem theo "Khoản mục chi phí lương"
# Biểu đồ: "Cơ cấu quỹ lương theo kỳ" | Bảng Pivot 4 Quý (PeriodPayrollReport.tsx)
# ==============================================================================
@router.get("/matrix/quarterly-payroll", summary="Thống kê ma trận chi phí lương và quỹ thưởng theo Quý & Năm")
async def get_quarterly_payroll_matrix(
    year: int = Query(2026, description="Năm thống kê"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Thống kê ma trận chi phí theo chuẩn kế toán doanh nghiệp TechZone:
    - 4 Quý (Q1, Q2, Q3, Q4) và Tổng năm (Cả năm)
    - Chỉ số: Tổng Gross, Lương HĐ cơ bản, Thưởng & Phụ cấp, Giảm trừ BHXH/BHYT, Thuế TNCN, Thực lĩnh Net
    - Kèm danh sách chi tiết N chứng từ theo từng quý phục vụ Subform
    """
    roles = current_user.get("roles", [])
    if "STORE_MANAGER" in roles and not set(roles).intersection({"HR_MANAGER", "DIRECTOR"}):
        user_store_id = current_user.get("store_id")
        if not user_store_id:
            raise HTTPException(403, "Tài khoản chưa được gán cửa hàng.")
        store_id = user_store_id

    quarter_months = {
        "Q1": [f"{year}-01", f"{year}-02", f"{year}-03"],
        "Q2": [f"{year}-04", f"{year}-05", f"{year}-06"],
        "Q3": [f"{year}-07", f"{year}-08", f"{year}-09"],
        "Q4": [f"{year}-10", f"{year}-11", f"{year}-12"],
    }

    params = {"year": str(year)}
    store_filter = ""
    if store_id is not None:
        if store_id == 0:
            store_filter = " AND e.store_id IS NULL"
        else:
            params["store_id"] = store_id
            store_filter = " AND e.store_id = :store_id"

    # Lấy toàn bộ bản ghi bảng lương trong năm
    query = text(f"""
        SELECT p.payroll_id, p.employee_id, e.employee_code, e.full_name as employee_name,
               e.store_id, COALESCE(s.store_name, 'Văn phòng chính') as store_name,
               pos.position_name, p.salary_period,
               COALESCE(p.contract_salary, 0) as contract_salary,
               COALESCE(p.total_allowances, 0) as total_allowances,
               COALESCE(p.total_bonuses, 0) as total_bonuses,
               COALESCE(p.total_insurance, 0) as total_insurance,
               COALESCE(p.total_deductions, 0) as total_deductions,
               COALESCE(p.gross_income, 0) as gross_income,
               COALESCE(p.net_salary, 0) as net_salary,
               p.payment_status, p.payment_date,
               p.actual_working_days
        FROM payrolls p
        JOIN employees e ON p.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        WHERE p.salary_period LIKE :year || '-%' {store_filter}
        ORDER BY p.salary_period ASC, e.employee_id ASC;
    """)

    res = await db.execute(query, params)
    all_payrolls = [dict(r) for r in res.mappings().all()]

    # Phân nhóm theo Quý
    quarter_data = {"Q1": [], "Q2": [], "Q3": [], "Q4": []}
    for pr in all_payrolls:
        sp = pr.get("salary_period", "")
        for q, months in quarter_months.items():
            if sp in months:
                pr_copy = dict(pr)
                pr_copy["quarter"] = q
                quarter_data[q].append(pr_copy)
                break

    def calc_metrics(rows):
        total_gross = round(sum(float(r["gross_income"] or 0) for r in rows), 2)
        allowances = round(sum(float(r["total_allowances"] or 0) for r in rows), 2)
        bonuses = round(sum(float(r["total_bonuses"] or 0) for r in rows), 2)
        work_base_salary = round(max(0.0, total_gross - allowances - bonuses), 2)
        insurance = round(sum(float(r["total_insurance"] or 0) for r in rows), 2)
        net_salary = round(sum(float(r["net_salary"] or 0) for r in rows), 2)
        other_deductions = round(max(0.0, total_gross - net_salary - insurance), 2)
        unique_emps = len(set(r["employee_id"] for r in rows))
        return {
            "record_count": len(rows),
            "employee_count": unique_emps,
            "total_gross": total_gross,
            "basic_salary": work_base_salary,
            "allowances": allowances,
            "bonuses": bonuses,
            "insurance": insurance,
            "deductions": other_deductions,
            "net_salary": net_salary
        }

    q1_metrics = calc_metrics(quarter_data["Q1"])
    q2_metrics = calc_metrics(quarter_data["Q2"])
    q3_metrics = calc_metrics(quarter_data["Q3"])
    q4_metrics = calc_metrics(quarter_data["Q4"])
    year_metrics = calc_metrics(all_payrolls)

    # Cấu trúc Bảng ma trận tài chính (Matrix Table) - đảm bảo cộng dọc khớp 100%
    indicators = [
        {
            "code": "gross",
            "name": "1. Tổng thu nhập trước khấu trừ (Gross)",
            "is_header": True,
            "q1": q1_metrics["total_gross"],
            "q2": q2_metrics["total_gross"],
            "q3": q3_metrics["total_gross"],
            "q4": q4_metrics["total_gross"],
            "total": year_metrics["total_gross"]
        },
        {
            "code": "basic_salary",
            "name": "   • Lương ngày công thực tế & tăng ca",
            "is_sub": True,
            "q1": q1_metrics["basic_salary"],
            "q2": q2_metrics["basic_salary"],
            "q3": q3_metrics["basic_salary"],
            "q4": q4_metrics["basic_salary"],
            "total": year_metrics["basic_salary"]
        },
        {
            "code": "bonuses",
            "name": "   • Tiền thưởng & hoa hồng doanh số",
            "is_sub": True,
            "q1": q1_metrics["bonuses"],
            "q2": q2_metrics["bonuses"],
            "q3": q3_metrics["bonuses"],
            "q4": q4_metrics["bonuses"],
            "total": year_metrics["bonuses"]
        },
        {
            "code": "allowances",
            "name": "   • Phụ cấp trách nhiệm / ăn trưa / đi lại",
            "is_sub": True,
            "q1": q1_metrics["allowances"],
            "q2": q2_metrics["allowances"],
            "q3": q3_metrics["allowances"],
            "q4": q4_metrics["allowances"],
            "total": year_metrics["allowances"]
        },
        {
            "code": "insurance",
            "name": "2. Trích nộp bảo hiểm NLĐ (BHXH, BHYT, BHTN)",
            "is_header": False,
            "q1": q1_metrics["insurance"],
            "q2": q2_metrics["insurance"],
            "q3": q3_metrics["insurance"],
            "q4": q4_metrics["insurance"],
            "total": year_metrics["insurance"]
        },
        {
            "code": "deductions",
            "name": "3. Thuế TNCN & các khoản giảm trừ khác",
            "is_header": False,
            "q1": q1_metrics["deductions"],
            "q2": q2_metrics["deductions"],
            "q3": q3_metrics["deductions"],
            "q4": q4_metrics["deductions"],
            "total": year_metrics["deductions"]
        },
        {
            "code": "net",
            "name": "4. TỔNG THỰC LĨNH CHI TRẢ (NET = 1 − 2 − 3)",
            "is_highlight": True,
            "q1": q1_metrics["net_salary"],
            "q2": q2_metrics["net_salary"],
            "q3": q3_metrics["net_salary"],
            "q4": q4_metrics["net_salary"],
            "total": year_metrics["net_salary"]
        },
        {
            "code": "employee_count",
            "name": "5. Số nhân sự có phát sinh bảng lương",
            "is_count": True,
            "q1": q1_metrics["employee_count"],
            "q2": q2_metrics["employee_count"],
            "q3": q3_metrics["employee_count"],
            "q4": q4_metrics["employee_count"],
            "total": year_metrics["employee_count"]
        }
    ]

    return {
        "year": year,
        "store_id": store_id,
        "indicators": indicators,
        "quarter_details": {
            "Q1": quarter_data["Q1"],
            "Q2": quarter_data["Q2"],
            "Q3": quarter_data["Q3"],
            "Q4": quarter_data["Q4"],
            "ALL": all_payrolls
        }
    }


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Tab 4: "So sánh lương theo kỳ" — Xem theo "Chi nhánh / Cơ sở"
# Biểu đồ: "Top 5 chi nhánh theo kỳ" | Bảng Pivot "Top 10 chi nhánh" ("Thực lĩnh (Net)" / "Tổng Gross") (PeriodPayrollReport.tsx)
# ==============================================================================
@router.get("/matrix/by-store", summary="Thống kê ma trận chi phí lương theo Chi nhánh và 4 Quý")
async def get_payroll_matrix_by_store(
    year: int = Query(2026, description="Năm thống kê"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Ma trận chi phí quỹ lương theo Chi nhánh cửa hàng x 4 Quý trong năm
    Bấm vào từng chi nhánh hoặc ô số liệu để hiển thị Subform nhân sự của chi nhánh đó
    """
    quarter_months = {
        "Q1": [f"{year}-01", f"{year}-02", f"{year}-03"],
        "Q2": [f"{year}-04", f"{year}-05", f"{year}-06"],
        "Q3": [f"{year}-07", f"{year}-08", f"{year}-09"],
        "Q4": [f"{year}-10", f"{year}-11", f"{year}-12"],
    }

    # Lấy danh sách cửa hàng
    stores_res = await db.execute(text("SELECT store_id, store_name, store_code FROM stores ORDER BY store_id ASC;"))
    stores_list = [dict(s) for s in stores_res.mappings().all()]

    # Lấy dữ liệu payroll trong năm
    payroll_res = await db.execute(text("""
        SELECT p.payroll_id, p.employee_id, e.employee_code, e.full_name as employee_name,
               COALESCE(e.store_id, 0) as store_id,
               COALESCE(s.store_name, 'Văn phòng chính') as store_name,
               p.salary_period,
               COALESCE(p.contract_salary, 0) as contract_salary,
               COALESCE(p.gross_income, 0) as gross_income,
               COALESCE(p.net_salary, 0) as net_salary,
               p.payment_status, p.actual_working_days
        FROM payrolls p
        JOIN employees e ON p.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        WHERE p.salary_period LIKE :year || '-%'
    """), {"year": str(year)})
    payrolls = [dict(r) for r in payroll_res.mappings().all()]

    # Map payroll theo store_id và quarter
    store_map = {}
    for st in stores_list:
        sid = st["store_id"]
        store_map[sid] = {
            "store_id": sid,
            "store_name": st["store_name"],
            "store_code": st.get("store_code", ""),
            "q1_net": 0, "q2_net": 0, "q3_net": 0, "q4_net": 0, "total_net": 0,
            "q1_gross": 0, "q2_gross": 0, "q3_gross": 0, "q4_gross": 0, "total_gross": 0,
            "employee_count": set(),
            "details": []
        }

    # Thêm văn phòng chính nếu có nhân viên không thuộc store nào
    store_map[0] = {
        "store_id": 0,
        "store_name": "Văn phòng chính",
        "store_code": "HQ",
        "q1_net": 0, "q2_net": 0, "q3_net": 0, "q4_net": 0, "total_net": 0,
        "q1_gross": 0, "q2_gross": 0, "q3_gross": 0, "q4_gross": 0, "total_gross": 0,
        "employee_count": set(),
        "details": []
    }

    for pr in payrolls:
        sid = pr.get("store_id") or 0
        if sid not in store_map:
            store_map[sid] = {
                "store_id": sid,
                "store_name": pr.get("store_name", "Khác"),
                "store_code": "",
                "q1_net": 0, "q2_net": 0, "q3_net": 0, "q4_net": 0, "total_net": 0,
                "q1_gross": 0, "q2_gross": 0, "q3_gross": 0, "q4_gross": 0, "total_gross": 0,
                "employee_count": set(),
                "details": []
            }
        
        sp = pr.get("salary_period", "")
        net = float(pr.get("net_salary") or 0)
        gross = float(pr.get("gross_income") or 0)
        store_map[sid]["employee_count"].add(pr["employee_id"])
        store_map[sid]["total_net"] += net
        store_map[sid]["total_gross"] += gross
        store_map[sid]["details"].append(pr)

        if sp in quarter_months["Q1"]:
            store_map[sid]["q1_net"] += net
            store_map[sid]["q1_gross"] += gross
        elif sp in quarter_months["Q2"]:
            store_map[sid]["q2_net"] += net
            store_map[sid]["q2_gross"] += gross
        elif sp in quarter_months["Q3"]:
            store_map[sid]["q3_net"] += net
            store_map[sid]["q3_gross"] += gross
        elif sp in quarter_months["Q4"]:
            store_map[sid]["q4_net"] += net
            store_map[sid]["q4_gross"] += gross

    rows = []
    for sid, data in store_map.items():
        if data["total_gross"] > 0 or sid != 0:
            rows.append({
                "store_id": sid,
                "store_name": data["store_name"],
                "store_code": data["store_code"],
                "q1_net": data["q1_net"],
                "q2_net": data["q2_net"],
                "q3_net": data["q3_net"],
                "q4_net": data["q4_net"],
                "total_net": data["total_net"],
                "q1_gross": data["q1_gross"],
                "q2_gross": data["q2_gross"],
                "q3_gross": data["q3_gross"],
                "q4_gross": data["q4_gross"],
                "total_gross": data["total_gross"],
                "employee_count": len(data["employee_count"]),
                "details": data["details"]
            })

    rows.sort(key=lambda x: x["total_net"], reverse=True)

    totals = {
        "q1_net": sum(r["q1_net"] for r in rows),
        "q2_net": sum(r["q2_net"] for r in rows),
        "q3_net": sum(r["q3_net"] for r in rows),
        "q4_net": sum(r["q4_net"] for r in rows),
        "total_net": sum(r["total_net"] for r in rows),
        "q1_gross": sum(r["q1_gross"] for r in rows),
        "q2_gross": sum(r["q2_gross"] for r in rows),
        "q3_gross": sum(r["q3_gross"] for r in rows),
        "q4_gross": sum(r["q4_gross"] for r in rows),
        "total_gross": sum(r["total_gross"] for r in rows),
        "employee_count": sum(r["employee_count"] for r in rows),
    }

    return {
        "year": year,
        "rows": rows,
        "totals": totals
    }


# ==============================================================================
# [Huỳnh Viễn Thông | UI] Tab 4: "So sánh lương theo kỳ" — Xem theo "Nhân viên"
# Biểu đồ: "Top 5 nhân viên theo kỳ" | Bảng Pivot "Top 10 nhân viên" ("Thực lĩnh (Net)" / "Tổng Gross") (PeriodPayrollReport.tsx)
# ==============================================================================
@router.get("/matrix/by-employee", summary="Thống kê ma trận thu nhập theo từng Nhân viên và 4 Quý")
async def get_payroll_matrix_by_employee(
    year: int = Query(2026, description="Năm thống kê"),
    store_id: Optional[int] = Query(None, description="Lọc theo cửa hàng"),
    current_user: dict = Depends(require_strict_roles(["DIRECTOR", "HR_MANAGER"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Ma trận thu nhập theo từng Nhân viên x 4 Quý trong năm
    Bấm vào từng nhân sự để xem lịch sử phiếu lương ở Subform bên cạnh
    """
    quarter_months = {
        "Q1": [f"{year}-01", f"{year}-02", f"{year}-03"],
        "Q2": [f"{year}-04", f"{year}-05", f"{year}-06"],
        "Q3": [f"{year}-07", f"{year}-08", f"{year}-09"],
        "Q4": [f"{year}-10", f"{year}-11", f"{year}-12"],
    }

    params = {"year": str(year)}
    store_filter = ""
    if store_id is not None:
        if store_id == 0:
            store_filter = " AND e.store_id IS NULL"
        else:
            params["store_id"] = store_id
            store_filter = " AND e.store_id = :store_id"

    res = await db.execute(text(f"""
        SELECT p.payroll_id, p.employee_id, e.employee_code, e.full_name as employee_name,
               COALESCE(s.store_name, 'Văn phòng chính') as store_name,
               COALESCE(pos.position_name, 'Nhân viên') as position_name,
               p.salary_period,
               COALESCE(p.contract_salary, 0) as contract_salary,
               COALESCE(p.gross_income, 0) as gross_income,
               COALESCE(p.net_salary, 0) as net_salary,
               p.payment_status, p.payment_date, p.actual_working_days
        FROM payrolls p
        JOIN employees e ON p.employee_id = e.employee_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        WHERE p.salary_period LIKE :year || '-%' {store_filter}
        ORDER BY e.employee_id ASC, p.salary_period ASC;
    """), params)

    payrolls = [dict(r) for r in res.mappings().all()]
    emp_map = {}

    for pr in payrolls:
        eid = pr["employee_id"]
        if eid not in emp_map:
            emp_map[eid] = {
                "employee_id": eid,
                "employee_code": pr["employee_code"],
                "employee_name": pr["employee_name"],
                "store_name": pr["store_name"],
                "position_name": pr["position_name"],
                "q1_net": 0, "q2_net": 0, "q3_net": 0, "q4_net": 0, "total_net": 0,
                "q1_gross": 0, "q2_gross": 0, "q3_gross": 0, "q4_gross": 0, "total_gross": 0,
                "paid_months": 0,
                "payrolls": []
            }
        
        sp = pr.get("salary_period", "")
        net = float(pr.get("net_salary") or 0)
        gross = float(pr.get("gross_income") or 0)
        emp_map[eid]["total_net"] += net
        emp_map[eid]["total_gross"] += gross
        emp_map[eid]["paid_months"] += 1
        emp_map[eid]["payrolls"].append(pr)

        if sp in quarter_months["Q1"]:
            emp_map[eid]["q1_net"] += net
            emp_map[eid]["q1_gross"] += gross
        elif sp in quarter_months["Q2"]:
            emp_map[eid]["q2_net"] += net
            emp_map[eid]["q2_gross"] += gross
        elif sp in quarter_months["Q3"]:
            emp_map[eid]["q3_net"] += net
            emp_map[eid]["q3_gross"] += gross
        elif sp in quarter_months["Q4"]:
            emp_map[eid]["q4_net"] += net
            emp_map[eid]["q4_gross"] += gross

    emp_list = list(emp_map.values())
    emp_list.sort(key=lambda x: x["total_net"], reverse=True)

    totals = {
        "q1_net": sum(e["q1_net"] for e in emp_list),
        "q2_net": sum(e["q2_net"] for e in emp_list),
        "q3_net": sum(e["q3_net"] for e in emp_list),
        "q4_net": sum(e["q4_net"] for e in emp_list),
        "total_net": sum(e["total_net"] for e in emp_list),
        "q1_gross": sum(e["q1_gross"] for e in emp_list),
        "q2_gross": sum(e["q2_gross"] for e in emp_list),
        "q3_gross": sum(e["q3_gross"] for e in emp_list),
        "q4_gross": sum(e["q4_gross"] for e in emp_list),
        "total_gross": sum(e["total_gross"] for e in emp_list),
        "employee_count": len(emp_list)
    }

    return {
        "year": year,
        "rows": emp_list,
        "totals": totals
    }


