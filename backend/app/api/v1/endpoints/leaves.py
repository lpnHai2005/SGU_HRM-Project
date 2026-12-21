# ==============================================================================
# Tác giả / Phụ trách: Võ Hoàng Bảo
# Trang Frontend: "Quản lý nghỉ phép" / "Đơn nghỉ phép của tôi" (LeaveRequestsPage.tsx)
#   & Mobile (mobile/src/app/(staff)/requests.tsx, mobile/src/services/leaves.ts)
# Tra cứu nhanh: Nhấn Ctrl+F gõ đúng tiêu đề / nút / modal trên giao diện Frontend
#   (VD: "Phép năm còn lại", "Tạo đơn xin nghỉ phép", "Tạo đơn cho nhân viên",
#    "Lịch nghỉ phép", "Duyệt cấp 1 (CHT)", "Duyệt cấp 2 (HR)", "Phê duyệt (Giám đốc)",
#    "Từ chối đơn", "Hủy duyệt & Từ chối", "Hủy đơn xin nghỉ", "Chi Tiết Đơn Nghỉ Phép",
#    "In đơn (A4)", ...) để nhảy thẳng tới hàm & câu truy vấn.
# ==============================================================================
import io
import time
import hashlib
from uuid import uuid4
from typing import Optional, List, Dict, Any, Tuple
from datetime import date, datetime, timedelta
import httpx
from PIL import Image
from fastapi import APIRouter, Depends, HTTPException, Query, status, Request, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from app.core.attendance import local_now
from app.core.database import get_db
from app.core.config import settings
from app.core.employee_status import apply_status_rules
from app.core.leave_days import count_leave_days, leave_working_dates
from app.api.deps import get_current_user, require_roles, log_audit
from app.schemas.schemas import (
    LeaveTypeOut, LeaveRequestCreate, LeaveApproveRequest, LeaveRejectRequest,
    LeaveRequestOut, LeaveBalanceOut, MaternityCaseUpdate, MaternityClaimStatusUpdate
)

router = APIRouter()


# ===================================================================================
# 0. HELPER FUNCTIONS DÙNG CHUNG CHO HOÀN NGUYÊN & GẮN CỜ PAYROLL
# ===================================================================================

# [Võ Hoàng Bảo | Helper] Hoàn tác chấm công (attendances), phép năm và trạng thái nhân sự/hợp đồng khi thực hiện "Hủy duyệt & Từ chối" / "Thu Hồi Phê Duyệt & Từ Chối Đơn Nghỉ Phép" (LeaveRequestsPage.tsx)
# Tham số trả về: None (cập nhật trực tiếp DB trong transaction hiện tại).
async def revert_hr_approved_leave(db: AsyncSession, leave_req: Any, request_id: int) -> None:
    """(a1) Gỡ attendances theo note 'Đơn nghỉ phép #{request_id} (%', hoàn nguyên thôi việc (type 6). KHÔNG commit."""
    note_pattern = f"Đơn nghỉ phép #{request_id} (%"
    await db.execute(text("""
        DELETE FROM attendances
        WHERE employee_id = :eid AND notes LIKE :note AND check_in_time IS NULL
    """), {"eid": leave_req["employee_id"], "note": note_pattern})
    await db.execute(text("""
        UPDATE attendances
        SET status = 'NORMAL', notes = NULL, updated_at = CURRENT_TIMESTAMP,
            actual_work_hours = COALESCE(ROUND((EXTRACT(EPOCH FROM check_out_time - check_in_time) / 3600)::numeric, 2), 0)
        WHERE employee_id = :eid AND notes LIKE :note
    """), {"eid": leave_req["employee_id"], "note": note_pattern})
    if leave_req.get("type_code") == "THOI_VIEC" or leave_req.get("leave_type_id") == 6:
        await db.execute(text("""
            UPDATE employees 
            SET employment_status = 'ACTIVE', resignation_date = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE employee_id = :eid
        """), {"eid": leave_req["employee_id"]})
        await db.execute(text("""
            UPDATE users 
            SET is_active = TRUE, updated_at = CURRENT_TIMESTAMP
            WHERE employee_id = :eid
        """), {"eid": leave_req["employee_id"]})
        await db.execute(text("""
            UPDATE contracts
            SET status = 'ACTIVE', termination_date = NULL, termination_reason = NULL,
                terminated_by = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE employee_id = :eid AND termination_reason = :reason
        """), {
            "eid": leave_req["employee_id"],
            "reason": f"Nghỉ việc theo đơn xin thôi việc (Leave Request #{request_id})",
        })

# [Võ Hoàng Bảo | Helper] Đồng bộ lại trạng thái nhân viên (sync_employee_status) sau commit khi thu hồi đơn thai sản (THAI_SAN)
# Tham số trả về: None.
async def revert_maternity_after_commit(db: AsyncSession, leave_req: Any, user_id: int) -> None:
    """(a2) Hoàn nguyên thai sản, gọi SAU db.commit()."""
    if leave_req.get("type_code") == "THAI_SAN" or leave_req.get("leave_type_id") == 3:
        await apply_status_rules(db, local_now().date(), user_id, leave_req["employee_id"])

# [Võ Hoàng Bảo | Helper] Gắn cờ NEEDS_RECALCULATION cho phiếu lương DRAFT bị ảnh hưởng khi đơn nghỉ phép được duyệt hoặc thu hồi
# Tham số trả về: None.
async def flag_payroll_recalc(db: AsyncSession, employee_id: int, start: date, end: date) -> None:
    await db.execute(text("""
        UPDATE payrolls SET payment_status='NEEDS_RECALCULATION', updated_at=CURRENT_TIMESTAMP
        WHERE employee_id=:eid AND payment_status='DRAFT'
          AND salary_period BETWEEN to_char(CAST(:s AS date),'YYYY-MM') AND to_char(CAST(:e AS date),'YYYY-MM')
    """), {"eid": employee_id, "s": start, "e": end})

# [Võ Hoàng Bảo | Helper] Chặn thu hồi/hủy đơn nghỉ phép đã duyệt nếu kỳ lương liên quan đã chốt (CONFIRMED/PAID)
# Tham số trả về: None (ném HTTPException 409 nếu kỳ lương liên quan đã chốt).
async def ensure_leave_payroll_open(db: AsyncSession, employee_id: int, start: date, end: date) -> None:
    if (await db.execute(text("""SELECT 1 FROM payrolls WHERE employee_id=:eid
          AND payment_status IN ('CONFIRMED','PAID')
          AND salary_period BETWEEN to_char(CAST(:s AS date),'YYYY-MM') AND to_char(CAST(:e AS date),'YYYY-MM') LIMIT 1"""),
          {"eid": employee_id, "s": start, "e": end})).first():
        raise HTTPException(409, "Kỳ lương liên quan đã chốt. Cần mở lại kỳ lương trước khi thu hồi/hủy đơn đã duyệt.")


# ===================================================================================
# 1. DANH MỤC LOẠI ĐƠN NGHỈ PHÉP (LEAVE TYPES)
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Dropdown chọn loại nghỉ phép trong Modal "Tạo Đơn Xin Nghỉ Phép Mới" / "Tạo Đơn Nghỉ Phép Cho Nhân Viên" (LeaveRequestsPage.tsx, Mobile requests.tsx)
# Tham số trả về: List[LeaveTypeOut] gồm: leave_type_id, type_code, type_name, is_paid, max_days_allowed, requires_attachment.
# ==============================================================================
@router.get("/types", response_model=List[LeaveTypeOut], summary="Danh mục loại đơn nghỉ phép / thôi việc")
async def list_leave_types(db: AsyncSession = Depends(get_db)):
    """
    Truy vấn danh mục các loại nghỉ phép tại TechZone:
    1: PHEP_NAM (Phép năm - hưởng lương)
    2: NGHI_OM (Ốm đau - hưởng BHXH)
    3: THAI_SAN (Thai sản theo luật)
    4: VIEC_RIENG (Việc riêng có lương: hiếu hỉ, kết hôn)
    5: KHONG_LUONG (Nghỉ việc riêng không hưởng lương)
    6: THOI_VIEC (Đơn xin thôi việc / chấm dứt HĐLĐ)
    """
    query = text("""
        SELECT leave_type_id, type_code, type_name, is_paid, max_days_allowed, requires_attachment
        FROM leave_types
        ORDER BY leave_type_id ASC
    """)
    res = await db.execute(query)
    return res.mappings().all()


# ===================================================================================
# 2. THỐNG KÊ NHANH & LỊCH NGHỈ PHÉP (DASHBOARD & CALENDAR)
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý nghỉ phép" — Thẻ KPI (StatCard): "Chờ CHT duyệt", "Đơn đang chờ duyệt" & thống kê tổng quan theo vai trò (LeaveRequestsPage.tsx, Mobile dashboard.ts)
# Tham số trả về: dict gồm: total_requests, pending_store_approval, pending_hr_approval, approved, rejected, on_leave_today.
# ==============================================================================
@router.get("/summary/stats", summary="Thống kê tổng quan đơn nghỉ phép theo vai trò (Dashboard metrics)")
async def get_leave_stats(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Thống kê nhanh số lượng đơn theo từng trạng thái phục vụ hiển thị thẻ KPI:
    - Tổng số đơn
    - Đơn chờ Cửa hàng trưởng duyệt (Level 1 - PENDING)
    - Đơn chờ Phòng Nhân sự duyệt (Level 2 - STORE_APPROVED)
    - Đơn đã duyệt chính thức (HR_APPROVED)
    - Đơn bị từ chối (REJECTED)
    - Số nhân viên đang trong thời gian nghỉ hôm nay
    """
    roles = current_user.get("roles", [])
    emp_id = current_user.get("employee_id")
    store_id = current_user.get("store_id")

    where_clause = "WHERE 1=1"
    params: Dict[str, Any] = {}

    # Phân quyền: Nhân viên chỉ thấy thống kê cá nhân; Cửa hàng trưởng thấy chi nhánh; HR/Admin/Director thấy toàn chuỗi
    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if "STORE_MANAGER" in roles:
            where_clause += " AND (e.store_id = :store_id OR lr.employee_id = :emp_id)"
            params["store_id"] = store_id
            params["emp_id"] = emp_id
        else:
            where_clause += " AND lr.employee_id = :emp_id"
            params["emp_id"] = emp_id

    query = f"""
        SELECT
            COUNT(*) as total_requests,
            COUNT(*) FILTER (WHERE lr.status = 'PENDING') as pending_store_approval,
            COUNT(*) FILTER (WHERE lr.status = 'STORE_APPROVED') as pending_hr_approval,
            COUNT(*) FILTER (WHERE lr.status = 'HR_APPROVED') as approved,
            COUNT(*) FILTER (WHERE lr.status = 'REJECTED') as rejected,
            COUNT(*) FILTER (WHERE lr.status = 'HR_APPROVED' AND CURRENT_DATE BETWEEN lr.start_date AND lr.end_date) as on_leave_today
        FROM leave_requests lr
        JOIN employees e ON lr.employee_id = e.employee_id
        {where_clause}
    """
    res = await db.execute(text(query), params)
    row = res.mappings().first()
    return dict(row) if row else {
        "total_requests": 0,
        "pending_store_approval": 0,
        "pending_hr_approval": 0,
        "approved": 0,
        "rejected": 0,
        "on_leave_today": 0
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Tab "Lịch nghỉ phép" — Bộ chọn "Tháng xem lịch nghỉ", nút "Trở về tháng hiện tại", "Tháng trước", "Tháng sau" & popup xem danh sách nhân sự nghỉ trong ngày (LeaveRequestsPage.tsx)
# Tham số trả về: List[dict] danh sách đơn nghỉ phép & nhân sự thôi việc trong tháng (request_id, employee_id, employee_code, employee_name, store_name, department_name, position_name, leave_type_id, leave_type_code, leave_type_name, start_date, end_date, total_days, status, reason, attachment_url, ...).
# ==============================================================================
@router.get("/calendar", summary="Lịch nghỉ phép theo tháng (Calendar View)")
async def get_leave_calendar(
    month: Optional[str] = Query(None, description="Tháng cần xem theo định dạng YYYY-MM (mặc định tháng hiện tại)"),
    store_id: Optional[int] = Query(None, description="Lọc theo mã chi nhánh"),
    employee_id: Optional[int] = Query(None, description="Lọc lịch nghỉ của một nhân viên"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Trả về danh sách các đơn nghỉ phép đã được duyệt trong tháng phục vụ vẽ biểu đồ Lịch (Calendar View)
    giúp Cửa hàng trưởng và Nhân sự theo dõi nhân sự vắng mặt.
    """
    target_month = month or datetime.now().strftime("%Y-%m")
    roles = current_user.get("roles", [])

    query = """
        SELECT lr.request_id, lr.employee_id, e.employee_code, e.full_name as employee_name,
               e.store_id, s.store_name, d.department_name, pos.position_name,
               lr.leave_type_id, lt.type_code as leave_type_code, lt.type_name as leave_type_name,
               lt.is_paid, lr.start_date, lr.end_date, lr.total_days, lr.reason, lr.status,
               lr.attachment_url,
               lr.store_manager_id, sm.full_name as store_manager_name, lr.store_approved_at, lr.store_manager_note,
               lr.hr_approver_id, hr.full_name as hr_approver_name, lr.hr_approved_at,
               lr.director_approver_id, dir.full_name as director_approver_name, lr.director_approved_at,
               lr.rejection_reason, lr.rejected_by_id, rj.full_name as rejected_by_name, lr.rejected_at,
               CASE 
                   WHEN rj.employee_id = 1 THEN 'Ban Giám đốc / Admin'
                   WHEN rj_pos.position_code = 'HR_DIR' THEN 'Phòng Nhân sự'
                   WHEN rj_pos.position_code = 'STORE_MGR' THEN 'Cửa hàng trưởng'
                   WHEN lr.rejected_by_id = lr.store_manager_id THEN 'Cửa hàng trưởng'
                   WHEN lr.rejected_by_id = lr.hr_approver_id THEN 'Phòng Nhân sự'
                   WHEN rj_pos.is_store_role = FALSE THEN 'Phòng Nhân sự'
                   WHEN lr.rejected_by_id IS NOT NULL THEN 'Cửa hàng trưởng'
                   ELSE NULL
               END as rejected_by_role,
               CASE 
                   WHEN pos.position_code = 'STORE_MGR' THEN TRUE
                   WHEN EXISTS (
                       SELECT 1 FROM user_roles ur2 
                       JOIN roles r2 ON ur2.role_id = r2.role_id 
                       JOIN users u2 ON ur2.user_id = u2.user_id 
                       WHERE u2.employee_id = lr.employee_id AND r2.role_code = 'STORE_MANAGER'
                   ) THEN TRUE
                   ELSE FALSE 
               END as is_store_manager_request,
               CASE 
                   WHEN EXISTS (
                       SELECT 1 FROM user_roles ur2 
                       JOIN roles r2 ON ur2.role_id = r2.role_id 
                       JOIN users u2 ON ur2.user_id = u2.user_id 
                       WHERE u2.employee_id = lr.employee_id AND r2.role_code IN ('HR_MANAGER', 'ADMIN')
                   ) THEN TRUE
                   ELSE FALSE 
               END as is_hr_or_admin_request,
               lr.created_at, lr.updated_at,
               e.employment_status, e.resignation_date
        FROM leave_requests lr
        JOIN employees e ON lr.employee_id = e.employee_id
        JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN departments d ON e.department_id = d.department_id
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        LEFT JOIN employees sm ON lr.store_manager_id = sm.employee_id
        LEFT JOIN employees hr ON lr.hr_approver_id = hr.employee_id
        LEFT JOIN employees dir ON lr.director_approver_id = dir.employee_id
        LEFT JOIN employees rj ON lr.rejected_by_id = rj.employee_id
        LEFT JOIN positions rj_pos ON rj.position_id = rj_pos.position_id
        WHERE lr.status = 'HR_APPROVED'
          AND (to_char(lr.start_date, 'YYYY-MM') = :month OR to_char(lr.end_date, 'YYYY-MM') = :month)
    """
    params: Dict[str, Any] = {"month": target_month}

    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if "STORE_MANAGER" in roles:
            query += " AND e.store_id = :user_store_id"
            params["user_store_id"] = current_user.get("store_id")
        else:
            # Nhân viên chỉ thấy đơn của mình: lý do/minh chứng nghỉ là dữ liệu cá nhân nhạy cảm.
            query += " AND lr.employee_id = :user_emp_id"
            params["user_emp_id"] = current_user.get("employee_id")
    elif store_id:
        query += " AND e.store_id = :filter_store_id"
        params["filter_store_id"] = store_id

    if employee_id is not None:
        if not any(role in roles for role in ("HR_MANAGER", "DIRECTOR", "STORE_MANAGER")) and employee_id != current_user.get("employee_id"):
            raise HTTPException(status_code=403, detail="Không được xem lịch nghỉ của nhân viên khác")
        query += " AND lr.employee_id = :employee_id"
        params["employee_id"] = employee_id

    query += " ORDER BY lr.start_date ASC"
    res = await db.execute(text(query), params)
    leave_rows = [dict(r) for r in res.mappings().all()]

    # Also query employees who resigned in this month but might not have an approved THOI_VIEC leave_request
    resigned_query = """
        SELECT (-e.employee_id) as request_id, e.employee_id, e.employee_code, e.full_name as employee_name,
               e.store_id, s.store_name, d.department_name, pos.position_name,
               6 as leave_type_id, 'THOI_VIEC' as leave_type_code, 'Thôi việc / Chấm dứt HĐLĐ' as leave_type_name,
               false as is_paid, e.resignation_date as start_date, e.resignation_date as end_date, 0 as total_days,
               'Đã thôi việc' as reason, 'HR_APPROVED' as status,
               null as attachment_url,
               null as store_manager_id, null as store_manager_name, null as store_approved_at, null as store_manager_note,
               1 as hr_approver_id, 'Phòng Nhân sự' as hr_approver_name, e.resignation_date as hr_approved_at,
               null as rejection_reason, null as rejected_by_id, null as rejected_by_name, null as rejected_at,
               null as rejected_by_role,
               false as is_store_manager_request,
               e.resignation_date as created_at, e.resignation_date as updated_at,
               e.employment_status, e.resignation_date
        FROM employees e
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN departments d ON e.department_id = d.department_id
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        WHERE e.employment_status = 'RESIGNED'
          AND to_char(e.resignation_date, 'YYYY-MM') = :month
    """
    resigned_params: Dict[str, Any] = {"month": target_month}
    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if "STORE_MANAGER" in roles:
            resigned_query += " AND e.store_id = :user_store_id"
            resigned_params["user_store_id"] = current_user.get("store_id")
        else:
            resigned_query += " AND e.employee_id = :user_emp_id"
            resigned_params["user_emp_id"] = current_user.get("employee_id")
    elif store_id:
        resigned_query += " AND e.store_id = :filter_store_id"
        resigned_params["filter_store_id"] = store_id

    if employee_id is not None:
        resigned_query += " AND e.employee_id = :employee_id"
        resigned_params["employee_id"] = employee_id

    res_resigned = await db.execute(text(resigned_query), resigned_params)
    resigned_rows = [dict(r) for r in res_resigned.mappings().all()]

    existing_emp_ids = {r["employee_id"] for r in leave_rows if r.get("leave_type_code") == "THOI_VIEC" or r.get("leave_type_id") == 6}
    for r in resigned_rows:
        if r["employee_id"] not in existing_emp_ids:
            leave_rows.append(r)

    return leave_rows


# ===================================================================================
# 3. TRUY VẤN DANH SÁCH & CHI TIẾT ĐƠN NGHỈ PHÉP
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý nghỉ phép" / "Đơn nghỉ phép của tôi" (LeaveRequestsPage.tsx, Mobile requests.tsx)
# - Các Tab: "Tất cả đơn", "Chờ duyệt", "Quá hạn", "Chờ GĐ duyệt", "Đã duyệt", "Từ chối" & Bảng danh sách đơn
# Tham số trả về: List[LeaveRequestOut] gồm: request_id, employee_id, employee_code, employee_name, store_id, store_name, department_name, position_name, leave_type_id, leave_type_name, leave_type_code, start_date, end_date, total_days, reason, status, attachment_url, store_manager_*, hr_approver_*, director_approver_*, rejected_*, rejection_reason, is_store_manager_request, is_hr_or_admin_request, created_at, updated_at.
# ==============================================================================
@router.get("", response_model=List[LeaveRequestOut], summary="Danh sách đơn xin nghỉ phép (Phân quyền 4 vai trò)")
async def list_leaves(
    status: Optional[str] = Query(None, description="Lọc theo trạng thái: PENDING, STORE_APPROVED, HR_APPROVED, REJECTED, CANCELLED"),
    employee_id: Optional[int] = Query(None, description="Lọc theo nhân viên"),
    store_id: Optional[int] = Query(None, description="Lọc theo chi nhánh"),
    leave_type_id: Optional[int] = Query(None, description="Lọc theo loại nghỉ phép"),
    from_date: Optional[date] = Query(None, description="Lọc từ ngày bắt đầu"),
    to_date: Optional[date] = Query(None, description="Lọc đến ngày kết thúc"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Truy vấn danh sách đơn xin nghỉ phép với cơ chế phân quyền RBAC chặt chẽ:
    - **EMPLOYEE**: Chỉ xem được các đơn do chính mình gửi.
    - **STORE_MANAGER**: Xem được đơn của toàn bộ nhân viên thuộc chi nhánh mình quản lý + đơn của bản thân.
    - **HR_MANAGER & DIRECTOR**: Xem và quản lý toàn bộ đơn trên toàn chuỗi TechZone.
    Hiển thị rõ ràng thông tin người duyệt cấp 1, cấp 2 và người từ chối (kèm vai trò).
    """
    query = """
        SELECT lr.request_id, lr.employee_id, e.employee_code, e.full_name as employee_name,
               e.store_id, s.store_name, d.department_name, pos.position_name,
               lr.leave_type_id, lt.type_code as leave_type_code, lt.type_name as leave_type_name,
               lr.start_date, lr.end_date, lr.total_days, lr.reason, lr.status,
               lr.attachment_url, 
               lr.store_manager_id, sm.full_name as store_manager_name, lr.store_approved_at, lr.store_manager_note,
               lr.hr_approver_id, hr.full_name as hr_approver_name, lr.hr_approved_at,
               lr.director_approver_id, dir.full_name as director_approver_name, lr.director_approved_at,
               lr.rejection_reason, lr.rejected_by_id, rj.full_name as rejected_by_name, lr.rejected_at,
               CASE 
                   WHEN rj.employee_id = 1 THEN 'Ban Giám đốc / Admin'
                   WHEN rj_pos.position_code = 'HR_DIR' THEN 'Phòng Nhân sự'
                   WHEN rj_pos.position_code = 'STORE_MGR' THEN 'Cửa hàng trưởng'
                   WHEN lr.rejected_by_id = lr.store_manager_id THEN 'Cửa hàng trưởng'
                   WHEN lr.rejected_by_id = lr.hr_approver_id THEN 'Phòng Nhân sự'
                   WHEN rj_pos.is_store_role = FALSE THEN 'Phòng Nhân sự'
                   WHEN lr.rejected_by_id IS NOT NULL THEN 'Cửa hàng trưởng'
                   ELSE NULL
               END as rejected_by_role,
               CASE 
                   WHEN pos.position_code = 'STORE_MGR' THEN TRUE
                   WHEN EXISTS (
                       SELECT 1 FROM user_roles ur2 
                       JOIN roles r2 ON ur2.role_id = r2.role_id 
                       JOIN users u2 ON ur2.user_id = u2.user_id 
                       WHERE u2.employee_id = lr.employee_id AND r2.role_code = 'STORE_MANAGER'
                   ) THEN TRUE
                   ELSE FALSE 
               END as is_store_manager_request,
               CASE 
                   WHEN EXISTS (
                       SELECT 1 FROM user_roles ur2 
                       JOIN roles r2 ON ur2.role_id = r2.role_id 
                       JOIN users u2 ON ur2.user_id = u2.user_id 
                       WHERE u2.employee_id = lr.employee_id AND r2.role_code IN ('HR_MANAGER', 'ADMIN')
                   ) THEN TRUE
                   ELSE FALSE 
               END as is_hr_or_admin_request,
               lr.created_at, lr.updated_at
        FROM leave_requests lr
        JOIN employees e ON lr.employee_id = e.employee_id
        JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN departments d ON e.department_id = d.department_id
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        LEFT JOIN employees sm ON lr.store_manager_id = sm.employee_id
        LEFT JOIN employees hr ON lr.hr_approver_id = hr.employee_id
        LEFT JOIN employees dir ON lr.director_approver_id = dir.employee_id
        LEFT JOIN employees rj ON lr.rejected_by_id = rj.employee_id
        LEFT JOIN positions rj_pos ON rj.position_id = rj_pos.position_id
        WHERE 1=1
    """
    params: Dict[str, Any] = {}
    roles = current_user.get("roles", [])
    user_emp_id = current_user.get("employee_id")
    user_store_id = current_user.get("store_id")

    # Áp dụng RBAC
    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if "STORE_MANAGER" in roles:
            # Cửa hàng trưởng xem nhân viên chi nhánh mình + đơn của mình
            query += " AND (e.store_id = :user_store_id OR lr.employee_id = :user_emp_id)"
            params["user_store_id"] = user_store_id
            params["user_emp_id"] = user_emp_id
        else:
            # Nhân viên thông thường chỉ xem đơn của mình
            query += " AND lr.employee_id = :user_emp_id"
            params["user_emp_id"] = user_emp_id
    else:
        # HR/Admin có thể lọc theo store_id
        if store_id:
            query += " AND e.store_id = :store_id"
            params["store_id"] = store_id

    # Các bộ lọc tìm kiếm
    if employee_id:
        # Nhân viên thường không được xem đơn người khác
        if "HR_MANAGER" not in roles and "DIRECTOR" not in roles and "STORE_MANAGER" not in roles:
            if employee_id != user_emp_id:
                raise HTTPException(status_code=403, detail="Bạn không có quyền xem đơn nghỉ phép của nhân viên khác.")
        query += " AND lr.employee_id = :employee_id"
        params["employee_id"] = employee_id

    if status:
        query += " AND lr.status = :status"
        params["status"] = status

    if leave_type_id:
        query += " AND lr.leave_type_id = :leave_type_id"
        params["leave_type_id"] = leave_type_id

    if from_date:
        query += " AND lr.start_date >= :from_date"
        params["from_date"] = from_date

    if to_date:
        query += " AND lr.end_date <= :to_date"
        params["to_date"] = to_date

    query += " ORDER BY lr.request_id DESC"
    res = await db.execute(text(query), params)
    return res.mappings().all()


# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Xem chi tiết đơn" -> Modal "Chi Tiết Đơn Nghỉ Phép" & Nút "In đơn (A4)" / "In đơn nghỉ phép (PDF / A4)" -> Modal "Bản In Đơn Nghỉ Phép (Khổ A4 Chuẩn Thể Thức Hành Chính)" (LeaveRequestsPage.tsx)
# Tham số trả về: LeaveRequestOut (chi tiết 1 đơn nghỉ phép đầy đủ thông tin nhân viên, luồng duyệt 2 cấp/Giám đốc, lý do từ chối và attachment_url).
# ==============================================================================
@router.get("/{request_id}", response_model=LeaveRequestOut, summary="Chi tiết một đơn xin nghỉ phép")
async def get_leave_detail(
    request_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Xem chi tiết đơn nghỉ phép kèm thông tin người phê duyệt 2 cấp hoặc người từ chối"""
    query = text("""
        SELECT lr.request_id, lr.employee_id, e.employee_code, e.full_name as employee_name,
               e.store_id, s.store_name, d.department_name, pos.position_name,
               lr.leave_type_id, lt.type_code as leave_type_code, lt.type_name as leave_type_name,
               lr.start_date, lr.end_date, lr.total_days, lr.reason, lr.status,
               lr.attachment_url, 
               lr.store_manager_id, sm.full_name as store_manager_name, lr.store_approved_at, lr.store_manager_note,
               lr.hr_approver_id, hr.full_name as hr_approver_name, lr.hr_approved_at,
               lr.director_approver_id, dir.full_name as director_approver_name, lr.director_approved_at,
               lr.rejection_reason, lr.rejected_by_id, rj.full_name as rejected_by_name, lr.rejected_at,
               CASE 
                   WHEN rj.employee_id = 1 THEN 'Ban Giám đốc / Admin'
                   WHEN rj_pos.position_code = 'HR_DIR' THEN 'Phòng Nhân sự'
                   WHEN rj_pos.position_code = 'STORE_MGR' THEN 'Cửa hàng trưởng'
                   WHEN lr.rejected_by_id = lr.store_manager_id THEN 'Cửa hàng trưởng'
                   WHEN lr.rejected_by_id = lr.hr_approver_id THEN 'Phòng Nhân sự'
                   WHEN rj_pos.is_store_role = FALSE THEN 'Phòng Nhân sự'
                   WHEN lr.rejected_by_id IS NOT NULL THEN 'Cửa hàng trưởng'
                   ELSE NULL
               END as rejected_by_role,
               CASE 
                   WHEN pos.position_code = 'STORE_MGR' THEN TRUE
                   WHEN EXISTS (
                       SELECT 1 FROM user_roles ur2 
                       JOIN roles r2 ON ur2.role_id = r2.role_id 
                       JOIN users u2 ON ur2.user_id = u2.user_id 
                       WHERE u2.employee_id = lr.employee_id AND r2.role_code = 'STORE_MANAGER'
                   ) THEN TRUE
                   ELSE FALSE 
               END as is_store_manager_request,
               CASE 
                   WHEN EXISTS (
                       SELECT 1 FROM user_roles ur2 
                       JOIN roles r2 ON ur2.role_id = r2.role_id 
                       JOIN users u2 ON ur2.user_id = u2.user_id 
                       WHERE u2.employee_id = lr.employee_id AND r2.role_code IN ('HR_MANAGER', 'ADMIN')
                   ) THEN TRUE
                   ELSE FALSE 
               END as is_hr_or_admin_request,
               lr.created_at, lr.updated_at
        FROM leave_requests lr
        JOIN employees e ON lr.employee_id = e.employee_id
        JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        LEFT JOIN stores s ON e.store_id = s.store_id
        LEFT JOIN departments d ON e.department_id = d.department_id
        LEFT JOIN positions pos ON e.position_id = pos.position_id
        LEFT JOIN employees sm ON lr.store_manager_id = sm.employee_id
        LEFT JOIN employees hr ON lr.hr_approver_id = hr.employee_id
        LEFT JOIN employees dir ON lr.director_approver_id = dir.employee_id
        LEFT JOIN employees rj ON lr.rejected_by_id = rj.employee_id
        LEFT JOIN positions rj_pos ON rj.position_id = rj_pos.position_id
        WHERE lr.request_id = :id
    """)
    res = await db.execute(query, {"id": request_id})
    row = res.mappings().first()

    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn nghỉ phép")

    roles = current_user.get("roles", [])
    user_emp_id = current_user.get("employee_id")
    user_store_id = current_user.get("store_id")

    # Kiểm tra quyền xem chi tiết
    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if "STORE_MANAGER" in roles:
            if row["store_id"] != user_store_id and row["employee_id"] != user_emp_id:
                raise HTTPException(status_code=403, detail="Bạn không có quyền xem đơn của nhân sự chi nhánh khác")
        else:
            if row["employee_id"] != user_emp_id:
                raise HTTPException(status_code=403, detail="Bạn chỉ có thể xem đơn nghỉ phép của chính mình")

    return row


# [Võ Hoàng Bảo | Helper] Nén ảnh minh chứng (JPEG/PNG/WEBP) xuống <= 1MB trước khi tải lên Cloudinary trong Modal "Tạo Đơn Xin Nghỉ Phép Mới"
# Tham số trả về: Tuple[bytes, Optional[str]] — (dữ liệu nhị phân ảnh sau nén/nguyên gốc, 'image/jpeg' hoặc None nếu giữ nguyên).
def compress_image_if_needed(data: bytes, max_bytes: int = 1024 * 1024) -> Tuple[bytes, Optional[str]]:
    """
    Tự động nén ảnh (JPEG/PNG/WEBP) nếu dung lượng vượt quá max_bytes (1MB).
    Trả về (dữ_liệu_sau_xử_lý, mime_type)
    """
    if len(data) <= max_bytes:
        return data, None
    try:
        img = Image.open(io.BytesIO(data))
        format_to_save = "JPEG"
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        quality = 85
        output = io.BytesIO()
        img.save(output, format=format_to_save, quality=quality, optimize=True)
        while output.tell() > max_bytes and quality > 20:
            quality -= 15
            w, h = img.size
            if output.tell() > max_bytes * 1.4:
                img = img.resize((max(1, int(w * 0.8)), max(1, int(h * 0.8))), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            img.save(output, format=format_to_save, quality=quality, optimize=True)
        return output.getvalue(), "image/jpeg"
    except Exception:
        # Nếu không phải định dạng ảnh xử lý được bởi Pillow (ví dụ file PDF, text), trả về nguyên bản
        return data, None


# ==============================================================================
# [Võ Hoàng Bảo | UI] Khu vực tải lên tệp minh chứng (ảnh / PDF <= 1MB) trong Modal "Tạo Đơn Xin Nghỉ Phép Mới" / "Tạo Đơn Nghỉ Phép Cho Nhân Viên" (LeaveRequestsPage.tsx, AiChatbotWidget.tsx, Mobile leave-proof.ts)
# Tham số trả về: dict gồm: proof_url (URL Cloudinary HTTPS), filename, size_bytes, content_type.
# ==============================================================================
@router.post("/upload-proof", summary="Tải lên tệp minh chứng nghỉ phép lên Cloudinary (Nén <= 1MB)")
async def upload_leave_proof(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user)
):
    """
    Tải lên tệp minh chứng xin nghỉ phép:
    - Hỗ trợ định dạng hình ảnh (JPG, PNG, WEBP) và tài liệu văn bản (PDF).
    - Tự động nén ảnh vượt quá 1MB xuống dưới ngưỡng 1MB theo yêu cầu hệ thống.
    - Tài liệu văn bản (PDF) được kiểm tra dung lượng tối đa 1MB.
    - Tải trực tiếp lên Cloudinary và trả về đường dẫn an toàn (secure_url).
    """
    if not all([settings.CLOUDINARY_CLOUD_NAME, settings.CLOUDINARY_API_KEY, settings.CLOUDINARY_API_SECRET]):
        raise HTTPException(
            status_code=503,
            detail="Dịch vụ lưu trữ tệp Cloudinary chưa được cấu hình. Vui lòng liên hệ quản trị viên."
        )

    # Đọc dữ liệu tệp (giới hạn an toàn 10MB trước khi xử lý để chống cạn kiệt RAM)
    raw_data = await file.read(10 * 1024 * 1024 + 1)
    if len(raw_data) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=400,
            detail="Dung lượng tệp ban đầu quá lớn (vượt quá 10MB). Vui lòng chọn tệp nhỏ hơn."
        )

    # Tự động nén ảnh nếu vượt quá 1MB
    data, compressed_mime = compress_image_if_needed(raw_data, max_bytes=1024 * 1024)
    if len(data) > 1024 * 1024:
        raise HTTPException(
            status_code=400,
            detail=f"Tệp '{file.filename}' có dung lượng ({round(len(data) / (1024 * 1024), 2)}MB) vượt quá quy định 1MB sau khi nén."
        )

    content_type = compressed_mime or file.content_type or "application/octet-stream"
    original_filename = file.filename or "attachment"
    timestamp = int(time.time())
    nonce = str(uuid4())[:12]
    user_id = current_user.get("user_id") or "common"
    public_id = f"techzone-leaves/{user_id}/{nonce}"
    signature = hashlib.sha1(f"public_id={public_id}&timestamp={timestamp}{settings.CLOUDINARY_API_SECRET}".encode()).hexdigest()

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            res = await client.post(
                f"https://api.cloudinary.com/v1_1/{settings.CLOUDINARY_CLOUD_NAME}/auto/upload",
                data={
                    "api_key": settings.CLOUDINARY_API_KEY,
                    "timestamp": str(timestamp),
                    "public_id": public_id,
                    "signature": signature
                },
                files={"file": (original_filename, data, content_type)}
            )
            res.raise_for_status()
            res_data = res.json()
            url = res_data.get("secure_url") or res_data.get("url")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Không thể tải tệp lên Cloudinary: {str(exc)}")

    return {
        "proof_url": url,
        "filename": original_filename,
        "size_bytes": len(data),
        "content_type": content_type
    }


# ===================================================================================
# 4. TẠO ĐƠN & QUY TRÌNH PHÊ DUYỆT 2 CẤP (WORKFLOW & RUBRIC III.3.2.2 & III.3.1.3)
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Nút "Tạo đơn xin nghỉ phép" / "Tạo đơn cho nhân viên" / "Tạo đơn hộ nhân viên này" -> Modal "Tạo Đơn Xin Nghỉ Phép Mới" / "Tạo Đơn Nghỉ Phép Cho Nhân Viên" ("Nhân viên xin nghỉ", "Từ ngày", "Đến ngày") (LeaveRequestsPage.tsx, Mobile requests.tsx)
# Tham số trả về: dict gồm: message, request_id, status ("PENDING").
# ==============================================================================
@router.post("", summary="Nộp đơn xin nghỉ phép / nghỉ ốm / thôi việc (Workflow Submit)")
async def create_leave_request(
    req: LeaveRequestCreate,
    request: Request,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Nhân viên nộp đơn xin nghỉ phép trực tuyến hoặc cấp quản lý (Store Manager, HR, Admin) tạo đơn hộ:
    1. Xác định nhân viên được tạo đơn (chính chủ hoặc tạo hộ).
    2. Kiểm tra tính hợp lệ của ngày tháng và số ngày nghỉ > 0.
    3. Kiểm tra số dư phép năm còn lại hoặc hạn mức tối đa của loại phép.
    4. Kiểm tra không bị trùng lặp thời gian với các đơn đã nộp.
    5. Đơn tự động khởi tạo ở trạng thái 'PENDING'.
    """
    roles = current_user.get("roles", [])
    user_emp_id = current_user.get("employee_id")
    user_store_id = current_user.get("store_id")

    # Xác định nhân viên được nộp đơn:
    # Nếu chỉ định req.employee_id khác với user_emp_id -> cần quyền CHT hoặc HR
    target_emp_id = req.employee_id if req.employee_id is not None else user_emp_id
    if not target_emp_id:
        raise HTTPException(
            status_code=400,
            detail="Vui lòng chỉ định nhân viên cần tạo đơn nghỉ phép hoặc liên kết tài khoản với hồ sơ nhân viên."
        )

    # Lấy thông tin nhân viên được tạo đơn
    emp_query = text("""
        SELECT e.employee_id, e.full_name, e.store_id, e.employment_status, s.store_name
        FROM employees e
        LEFT JOIN stores s ON e.store_id = s.store_id
        WHERE e.employee_id = :id
    """)
    emp_res = await db.execute(emp_query, {"id": target_emp_id})
    target_emp = emp_res.mappings().first()
    if not target_emp:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên được chọn trong hệ thống.")

    # Phân quyền khi tạo đơn thay cho nhân viên khác
    if user_emp_id is None or target_emp_id != user_emp_id:
        is_hr = "HR_MANAGER" in roles
        is_store_mgr = "STORE_MANAGER" in roles

        if not (is_hr or is_store_mgr):
            raise HTTPException(
                status_code=403,
                detail="Bạn không có quyền tạo đơn nghỉ phép thay cho nhân viên khác."
            )

        # Cửa hàng trưởng chỉ được tạo đơn cho nhân viên thuộc chi nhánh mình
        if is_store_mgr and not is_hr:
            if target_emp["store_id"] != user_store_id:
                raise HTTPException(
                    status_code=403,
                    detail="Cửa hàng trưởng chỉ có thể tạo đơn cho nhân viên thuộc chi nhánh của mình."
                )

    if target_emp.get("employment_status") in ["RESIGNED", "TERMINATED"]:
        raise HTTPException(
            status_code=400,
            detail=f"Nhân viên {target_emp['full_name']} đã nghỉ việc, không thể tạo đơn nghỉ phép."
        )

    # 1. Kiểm tra tính hợp lệ của ngày tháng
    if req.start_date > req.end_date:
        raise HTTPException(status_code=400, detail="Ngày bắt đầu nghỉ không được lớn hơn ngày kết thúc.")

    # 2. Kiểm tra loại đơn nghỉ
    type_res = await db.execute(
        text("SELECT leave_type_id, type_code, type_name, max_days_allowed, requires_attachment FROM leave_types WHERE leave_type_id = :id"),
        {"id": req.leave_type_id}
    )
    leave_type = type_res.mappings().first()
    if not leave_type:
        raise HTTPException(status_code=404, detail="Loại đơn nghỉ phép không tồn tại.")

    if leave_type["requires_attachment"] and not (req.attachment_url or "").strip():
        raise HTTPException(status_code=400, detail=f"Loại đơn '{leave_type['type_name']}' bắt buộc phải có tệp minh chứng.")

    # Số ngày do server tính; giá trị client gửi lên chỉ để tương thích và không được tin.
    mat_det = req.maternity_details
    if leave_type["type_code"] == "THAI_SAN" and mat_det and mat_det.benefit_category in ("PATERNITY_MALE", "PRENATAL_CHECKUP"):
        total_days = float(len(await leave_working_dates(db, req.start_date, req.end_date)))
    else:
        total_days = await count_leave_days(db, req.start_date, req.end_date, leave_type["type_code"])
    if total_days <= 0:
        hol_rows = (await db.execute(
            text("SELECT holiday_date, holiday_name FROM public_holidays WHERE holiday_date BETWEEN :start AND :end ORDER BY holiday_date"),
            {"start": req.start_date, "end": req.end_date},
        )).mappings().all()
        hol_map = {r["holiday_date"]: r["holiday_name"] for r in hol_rows}
        off_labels: List[str] = []
        cur_day = req.start_date
        while cur_day <= req.end_date:
            d_str = cur_day.strftime("%d/%m/%Y")
            if cur_day in hol_map and cur_day.weekday() == 6:
                off_labels.append(f"Ngày lễ {hol_map[cur_day]} & Chủ nhật ({d_str})")
            elif cur_day in hol_map:
                off_labels.append(f"Ngày lễ {hol_map[cur_day]} ({d_str})")
            elif cur_day.weekday() == 6:
                off_labels.append(f"Chủ nhật ({d_str})")
            cur_day += timedelta(days=1)
        conflict_desc = f" (trùng với: {', '.join(off_labels)})" if off_labels else ""
        raise HTTPException(
            status_code=400,
            detail=f"Khoảng thời gian đã chọn trùng hoàn toàn với lịch nghỉ chung của công ty{conflict_desc}, không có ngày làm việc nào cần xin nghỉ phép.",
        )

    # 3. Kiểm tra hạn mức số ngày nghỉ tối đa theo loại đơn
    if leave_type["type_code"] == "PHEP_NAM":
        balance = await get_employee_leave_balance(target_emp_id, current_user, db)
        if total_days > balance.annual_leave_remaining:
            who = f"của nhân viên {target_emp['full_name']}" if (target_emp_id != user_emp_id) else "của bạn"
            raise HTTPException(
                status_code=400,
                detail=f"Số ngày phép yêu cầu ({total_days} ngày) vượt quá số dư phép năm còn lại {who} ({balance.annual_leave_remaining} ngày). Vui lòng điều chỉnh hoặc chọn loại nghỉ không lương."
            )
    elif leave_type["type_code"] == "THAI_SAN":
        # Hạn mức động theo Luật BHXH 2024 (Điều 51, 52, 53, 60)
        cat = mat_det.benefit_category if mat_det else "CHILDBIRTH_FEMALE"
        children = mat_det.children_count if mat_det else 1
        is_cesarean = mat_det.is_cesarean_or_preterm if mat_det else False
        if cat == "CHILDBIRTH_FEMALE":
            max_mat = 180 + max(0, children - 1) * 30
        elif cat == "PATERNITY_MALE":
            if children >= 2:
                max_mat = (14 if is_cesarean else 10) + max(0, children - 2) * 3
            else:
                max_mat = 7 if is_cesarean else 5
        elif cat == "PRENATAL_CHECKUP":
            max_mat = 10
        elif cat == "MISCARRIAGE_STILLBIRTH":
            max_mat = 50
        elif cat == "POSTPARTUM_RECOVERY":
            max_mat = 10 if children >= 2 else (7 if is_cesarean else 5)
        elif cat == "CONTRACEPTION":
            max_mat = 15
        else:
            max_mat = 180
        if total_days > float(max_mat):
            raise HTTPException(
                status_code=400,
                detail=f"Chế độ thai sản đã chọn ({cat}) chỉ được nghỉ tối đa {max_mat} ngày theo Luật BHXH 2024. Bạn đang đăng ký {total_days:g} ngày."
            )
    else:
        max_days = leave_type.get("max_days_allowed")
        if max_days and max_days > 0 and total_days > float(max_days):
            raise HTTPException(
                status_code=400,
                detail=f"Loại nghỉ '{leave_type['type_name']}' chỉ được nghỉ tối đa {max_days} ngày theo quy định. Bạn đang đăng ký {total_days} ngày. Vui lòng điều chỉnh lại thời gian."
            )

    # 4. Kiểm tra đơn trùng lặp thời gian
    overlap_res = await db.execute(text("""
        SELECT request_id, start_date, end_date, status
        FROM leave_requests
        WHERE employee_id = :emp_id
          AND status IN ('PENDING', 'STORE_APPROVED', 'HR_APPROVED')
          AND start_date <= :end_date AND end_date >= :start_date
        LIMIT 1
    """), {
        "emp_id": target_emp_id,
        "start_date": req.start_date,
        "end_date": req.end_date
    })
    overlap = overlap_res.mappings().first()
    if overlap:
        who = f"Nhân viên {target_emp['full_name']}" if (target_emp_id != user_emp_id) else "Bạn"
        raise HTTPException(
            status_code=400,
            detail=f"{who} đã có đơn nghỉ phép (Mã #{overlap['request_id']}) trong khoảng thời gian {overlap['start_date']} đến {overlap['end_date']} đang chờ duyệt hoặc đã được phê duyệt."
        )

    # 5. Lưu đơn vào CSDL
    insert_query = text("""
        INSERT INTO leave_requests (
            employee_id, leave_type_id, start_date, end_date, total_days, reason, attachment_url, status, created_at, updated_at
        ) VALUES (
            :employee_id, :leave_type_id, :start_date, :end_date, :total_days, :reason, :attachment_url, 'PENDING', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        ) RETURNING request_id;
    """)
    res = await db.execute(insert_query, {
        "employee_id": target_emp_id,
        "leave_type_id": req.leave_type_id,
        "start_date": req.start_date,
        "end_date": req.end_date,
        "total_days": total_days,
        "reason": req.reason,
        "attachment_url": req.attachment_url
    })
    req_id = res.scalar()

    # Tự động khởi tạo hồ sơ thai sản (maternity_cases) khi tạo đơn THAI_SAN
    if leave_type["type_code"] == "THAI_SAN":
        cat = mat_det.benefit_category if mat_det else "CHILDBIRTH_FEMALE"
        rule = mat_det.eligibility_rule if mat_det else "STD_6_IN_12"
        prior_m = mat_det.prior_bhxh_months_override if mat_det else 0
        delivery_d = (mat_det.delivery_date if mat_det and mat_det.delivery_date else req.start_date)
        children = mat_det.children_count if mat_det else 1
        is_cesarean = mat_det.is_cesarean_or_preterm if mat_det else False
        early_ret = mat_det.early_return_date if mat_det else None
        lump_period = (mat_det.lump_sum_period if mat_det and mat_det.lump_sum_period else delivery_d.strftime("%Y-%m"))
        default_mode_num = (await db.execute(text(
            "SELECT COALESCE((SELECT numeric_value FROM payroll_policy_settings WHERE setting_key='MATERNITY_DEFAULT_PAYOUT_MODE' AND is_active=TRUE), 1)"
        ))).scalar()
        payout_mode = (mat_det.payout_mode if mat_det else ("BHXH_DIRECT" if float(default_mode_num or 1) == 2 else "COMPANY_ADVANCE"))
        ref_level = float((await db.execute(text(
            "SELECT COALESCE((SELECT numeric_value FROM payroll_policy_settings WHERE setting_key='BHXH_REFERENCE_LEVEL' AND is_active=TRUE), 2530000)"
        ))).scalar() or 2530000)
        lump_mult = float((await db.execute(text(
            "SELECT COALESCE((SELECT numeric_value FROM payroll_policy_settings WHERE setting_key='MATERNITY_LUMP_SUM_MULTIPLIER' AND is_active=TRUE), 2)"
        ))).scalar() or 2)
        hist = (await db.execute(text(
            "SELECT * FROM public.fn_maternity_bhxh_history(:eid, :ref_d)"
        ), {"eid": target_emp_id, "ref_d": delivery_d})).mappings().first()
        m12 = int(hist["months_in_12m"] or 0) + prior_m if hist else prior_m
        m24 = int(hist["months_in_24m"] or 0) + prior_m if hist else prior_m
        m_tot = int(hist["total_months"] or 0) + prior_m if hist else prior_m
        if rule == "NO_MIN_MONTHS" or cat in ("PRENATAL_CHECKUP", "PATERNITY_MALE", "CONTRACEPTION", "MISCARRIAGE_STILLBIRTH", "POSTPARTUM_RECOVERY"):
            eligible = True
        elif rule == "MEDICAL_REST_3_IN_12":
            eligible = (m_tot >= 12 and m12 >= 3)
        elif rule == "INFERTILITY_6_IN_24":
            eligible = (m24 >= 6)
        else:
            eligible = (m12 >= 6)
        lump_amt = round(ref_level * lump_mult * children, 0) if (eligible and cat in ("CHILDBIRTH_FEMALE", "ADOPTION_UNDER_6M")) else 0.0
        import json as _json
        await db.execute(text("""
            INSERT INTO maternity_cases (
                leave_request_id, employee_id, benefit_category, eligibility_rule,
                prior_bhxh_months_override, bhxh_contributed_months, is_eligible_bhxh,
                avg_insurance_salary_6m, avg_salary_source, avg_salary_breakdown,
                delivery_date, children_count, is_cesarean_or_preterm, early_return_date,
                lump_sum_period, lump_sum_amount, payout_mode, bhxh_claim_status, notes
            ) VALUES (
                :req_id, :eid, :cat, :rule,
                :prior_m, :contrib_m, :eligible,
                :avg_sal, :sal_src, CAST(:breakdown AS jsonb),
                :delivery_d, :children, :is_ces, :early_ret,
                :lump_period, :lump_amt, :payout_mode, 'DRAFT', :notes
            )
        """), {
            "req_id": req_id,
            "eid": target_emp_id,
            "cat": cat,
            "rule": rule,
            "prior_m": prior_m,
            "contrib_m": m24 if rule == "INFERTILITY_6_IN_24" else m12,
            "eligible": eligible,
            "avg_sal": float(hist["avg_insurance_salary_6m"] or 0) if hist else 0.0,
            "sal_src": hist["salary_source"] if hist else "AUTO_CONTRACT_FALLBACK",
            "breakdown": _json.dumps(hist["breakdown"] if hist and hist["breakdown"] else [], ensure_ascii=False),
            "delivery_d": delivery_d,
            "children": children,
            "is_ces": is_cesarean,
            "early_ret": early_ret,
            "lump_period": lump_period,
            "lump_amt": lump_amt,
            "payout_mode": payout_mode,
            "notes": mat_det.notes if mat_det else None,
        })

    await db.commit()

    # 6. Ghi nhật ký thanh tra (Audit Log)
    client_ip = request.client.host if request.client else None
    await log_audit(
        db=db,
        user_id=current_user.get("user_id"),
        action="CREATE_LEAVE_REQUEST",
        entity_name="leave_requests",
        entity_id=str(req_id),
        new_values={
            "employee_id": target_emp_id,
            "employee_name": target_emp.get("full_name"),
            "created_by_user_id": current_user.get("user_id"),
            "created_on_behalf": target_emp_id != user_emp_id,
            "leave_type": leave_type["type_name"],
            "start_date": str(req.start_date),
            "end_date": str(req.end_date),
            "total_days": total_days,
            "reason": req.reason
        },
        ip_address=client_ip
    )

    if target_emp_id != user_emp_id:
        msg = f"Đã tạo đơn {leave_type['type_name']} thành công cho nhân viên {target_emp['full_name']}!"
    else:
        is_cht = "STORE_MANAGER" in roles
        is_hr_or_admin = "HR_MANAGER" in roles
        msg = f"Nộp đơn {leave_type['type_name']} thành công!"
        if is_cht:
            msg += " Đơn của Cửa hàng trưởng được chuyển đến Phòng Nhân sự và Giám đốc phê duyệt."
        elif is_hr_or_admin:
            msg += " Đơn của bạn sẽ được chuyển đến Giám đốc phê duyệt (nguyên tắc No Self-Approval)."
        else:
            msg += " Đơn đang chờ Cửa hàng trưởng phê duyệt."

    return {
        "message": msg,
        "request_id": req_id,
        "status": "PENDING"
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Menu "Tùy chọn thao tác" -> "Duyệt cấp 1 (CHT)" -> Modal "Phê Duyệt Đơn Nghỉ Phép" ("Ghi chú của Cửa hàng trưởng (sắp xếp nhân sự trực thay)") (LeaveRequestsPage.tsx, Mobile requests.tsx)
# Tham số trả về: dict gồm: message, request_id, status ("STORE_APPROVED").
# ==============================================================================
@router.post("/{request_id}/approve-store", summary="Cửa hàng trưởng duyệt sơ bộ Cấp 1 (Rubric III.3.1.3)")
@router.post("/{request_id}/approve-level1", summary="Cửa hàng trưởng duyệt sơ bộ Cấp 1 (Workflow alias)")
async def store_approve_leave(
    request_id: int,
    request: Request,
    body: Optional[LeaveApproveRequest] = None,
    current_user: dict = Depends(require_roles(["STORE_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Quy trình duyệt Cấp 1 (Cửa hàng trưởng):
    - Kiểm tra đơn tồn tại và đang ở trạng thái 'PENDING'.
    - Đảm bảo Cửa hàng trưởng không thể tự duyệt đơn của chính mình (chống xung đột lợi ích).
    - Đảm bảo Cửa hàng trưởng chỉ duyệt đơn của nhân viên thuộc chi nhánh mình.
    - Cập nhật trạng thái thành 'STORE_APPROVED', lưu dấu thời gian và chuyển tiếp lên HR.
    """
    emp_id = current_user.get("employee_id")
    roles = current_user.get("roles", [])
    note = body.note if body and body.note else "Cửa hàng trưởng đã kiểm tra ca kíp và đồng ý cho nghỉ."

    # Lấy thông tin đơn
    req_res = await db.execute(text("""
        SELECT lr.request_id, lr.employee_id, lr.status, lr.start_date, lr.end_date, lr.total_days,
               e.store_id, e.full_name as employee_name, lt.type_name as leave_type_name
        FROM leave_requests lr
        JOIN employees e ON lr.employee_id = e.employee_id
        JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        WHERE lr.request_id = :id
    """), {"id": request_id})
    leave_req = req_res.mappings().first()

    if not leave_req:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn nghỉ phép")

    if leave_req["status"] == "STORE_APPROVED":
        raise HTTPException(status_code=400, detail="Đơn này đã được Cửa hàng trưởng phê duyệt Cấp 1 trước đó.")
    elif leave_req["status"] == "HR_APPROVED":
        raise HTTPException(status_code=400, detail="Đơn này đã được Phòng Nhân sự phê duyệt chính thức hoàn tất.")
    elif leave_req["status"] == "REJECTED":
        raise HTTPException(status_code=400, detail="Không thể phê duyệt đơn đã bị từ chối.")
    elif leave_req["status"] == "CANCELLED":
        raise HTTPException(status_code=400, detail="Không thể phê duyệt đơn đã bị nhân viên hủy.")
    elif leave_req["status"] != "PENDING":
        raise HTTPException(status_code=400, detail=f"Trạng thái đơn không hợp lệ để duyệt: {leave_req['status']}")

    # ===== NO SELF-APPROVAL CHECK =====
    if emp_id and leave_req["employee_id"] == emp_id:
        raise HTTPException(
            status_code=400,
            detail="Cửa hàng trưởng không thể tự phê duyệt đơn của chính mình (nguyên tắc No Self-Approval). Đơn của bạn sẽ được chuyển thẳng đến Trưởng phòng Nhân sự duyệt."
        )

    # Kiểm tra phân quyền Cửa hàng trưởng
    # Chỉ duyệt đơn thuộc chi nhánh mình
    if leave_req["store_id"] != current_user.get("store_id"):
        raise HTTPException(
            status_code=403,
            detail="Bạn chỉ có quyền phê duyệt đơn của nhân viên thuộc chi nhánh cửa hàng mình quản lý."
        )

    # Đơn của Cửa hàng trưởng hoặc nhân sự quản lý không qua Cửa hàng trưởng duyệt
    applicant_mgr_check = await db.execute(text("""
        SELECT 1 FROM user_roles ur
        JOIN roles r ON ur.role_id = r.role_id
        JOIN users u ON ur.user_id = u.user_id
        WHERE u.employee_id = :eid AND r.role_code IN ('STORE_MANAGER', 'HR_MANAGER', 'ADMIN', 'DIRECTOR')
    """), {"eid": leave_req["employee_id"]})
    if applicant_mgr_check.first():
        raise HTTPException(
            status_code=403,
            detail="Đơn xin nghỉ phép của Cửa hàng trưởng / Quản lý chỉ do Trưởng phòng Nhân sự hoặc Ban Giám đốc trực tiếp phê duyệt."
        )

    await db.execute(text("""
        UPDATE leave_requests
        SET status = 'STORE_APPROVED', store_manager_id = :mgr_id,
            store_approved_at = CURRENT_TIMESTAMP, store_manager_note = :note,
            updated_at = CURRENT_TIMESTAMP
        WHERE request_id = :req_id
    """), {"mgr_id": emp_id, "note": note, "req_id": request_id})
    await db.commit()

    # Ghi nhật ký thanh tra
    client_ip = request.client.host if request.client else None
    await log_audit(
        db=db,
        user_id=current_user.get("user_id"),
        action="APPROVE_LEAVE_LEVEL1",
        entity_name="leave_requests",
        entity_id=str(request_id),
        old_values={"status": "PENDING"},
        new_values={
            "status": "STORE_APPROVED",
            "store_manager_id": emp_id,
            "note": note
        },
        ip_address=client_ip
    )

    return {
        "message": f"Duyệt Cấp 1 thành công cho nhân viên {leave_req['employee_name']}! Đã chuyển tiếp đến Phòng Nhân sự (HR).",
        "request_id": request_id,
        "status": "STORE_APPROVED"
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Menu "Tùy chọn thao tác" -> "Duyệt cấp 2 (HR)" / "Phê duyệt (Giám đốc)" / Nút "Duyệt" ("Giám đốc phê duyệt đơn này") -> Modal "Phê Duyệt Đơn Nghỉ Phép (HR)" / "Phê Duyệt Đơn Nghỉ Phép (Giám đốc)" (LeaveRequestsPage.tsx, Mobile requests.tsx)
# Tham số trả về: dict gồm: message, request_id, status ("HR_APPROVED").
# ==============================================================================
@router.post("/{request_id}/approve-hr", summary="Phòng Nhân sự duyệt chính thức Cấp 2 (Rubric III.3.1.3)")
@router.post("/{request_id}/approve-level2", summary="Phòng Nhân sự duyệt chính thức Cấp 2 (Workflow alias)")
async def hr_approve_leave(
    request_id: int,
    request: Request,
    body: Optional[LeaveApproveRequest] = None,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Quy trình duyệt Cấp 2:
    - HR duyệt đơn của Employee/Store Manager.
    - DIRECTOR duyệt đơn của HR_MANAGER/ADMIN (nguyên tắc No Self-Approval).
    - Tự động hóa tác vụ nhân sự đi kèm (thôi việc/thai sản).
    """
    emp_id = current_user.get("employee_id")
    user_roles = current_user.get("roles", [])

    req_res = await db.execute(text("""
        SELECT lr.request_id, lr.employee_id, lr.leave_type_id, lr.status, lr.start_date, lr.end_date, lr.total_days,
               e.full_name as employee_name, e.employee_code, lt.type_code, lt.type_name as leave_type_name
        FROM leave_requests lr
        JOIN employees e ON lr.employee_id = e.employee_id
        JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        WHERE lr.request_id = :id
    """), {"id": request_id})
    leave_req = req_res.mappings().first()

    if not leave_req:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn nghỉ phép")

    if leave_req["status"] == "HR_APPROVED":
        raise HTTPException(status_code=400, detail="Đơn này đã được phê duyệt chính thức trước đó.")
    elif leave_req["status"] == "REJECTED":
        raise HTTPException(status_code=400, detail="Không thể duyệt đơn đã bị từ chối.")
    elif leave_req["status"] == "CANCELLED":
        raise HTTPException(status_code=400, detail="Không thể duyệt đơn đã bị nhân viên hủy.")
    elif leave_req["status"] not in ("PENDING", "STORE_APPROVED"):
        raise HTTPException(status_code=400, detail=f"Trạng thái đơn không hợp lệ để duyệt: {leave_req['status']}")

    # ===== NO SELF-APPROVAL CHECK =====
    if emp_id and leave_req["employee_id"] == emp_id:
        raise HTTPException(
            status_code=400,
            detail="Không thể tự phê duyệt đơn nghỉ phép của chính mình (nguyên tắc No Self-Approval)."
        )

    # Lấy roles của người nộp đơn
    applicant_roles_res = await db.execute(text("""
        SELECT DISTINCT r.role_code
        FROM user_roles ur
        JOIN roles r ON ur.role_id = r.role_id
        JOIN users u ON ur.user_id = u.user_id
        WHERE u.employee_id = :eid
    """), {"eid": leave_req["employee_id"]})
    applicant_roles = [r["role_code"] for r in applicant_roles_res.mappings().all()]

    is_hr_or_admin = any(r in applicant_roles for r in ("HR_MANAGER", "ADMIN"))
    is_director = "DIRECTOR" in user_roles

    # Đơn của HR/Admin phải do DIRECTOR duyệt, KHÔNG được HR tự duyệt
    if is_hr_or_admin and not is_director:
        raise HTTPException(
            status_code=403,
            detail="Đơn nghỉ phép của Trưởng phòng Nhân sự / Quản trị viên chỉ được Giám đốc phê duyệt (nguyên tắc No Self-Approval)."
        )

    # DIRECTOR duyệt đơn của HR/Admin phải kiểm tra trạng thái PENDING (bỏ qua Store)
    # Đơn của Employee/Store Manager đã qua Store mới đến HR
    if is_director and not is_hr_or_admin:
        # DIRECTOR chỉ duyệt khi đơn của HR/Admin
        raise HTTPException(
            status_code=403,
            detail="Giám đốc chỉ duyệt đơn nghỉ phép của Trưởng phòng Nhân sự / Quản trị viên."
        )

    old_status = leave_req["status"]

    # Xác định ai là approver cuối (HR hay DIRECTOR)
    if is_director:
        # DIRECTOR duyệt đơn HR/Admin
        await db.execute(text("""
            UPDATE leave_requests
            SET status = 'HR_APPROVED', director_approver_id = :approver_id,
                director_approved_at = CURRENT_TIMESTAMP,
                rejected_by_id = NULL, rejected_at = NULL, rejection_reason = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE request_id = :req_id
        """), {"approver_id": emp_id, "req_id": request_id})
    else:
        # HR duyệt đơn Employee/Store Manager
        await db.execute(text("""
            UPDATE leave_requests
            SET status = 'HR_APPROVED', hr_approver_id = :hr_id,
                hr_approved_at = CURRENT_TIMESTAMP,
                rejected_by_id = NULL, rejected_at = NULL, rejection_reason = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE request_id = :req_id
        """), {"hr_id": emp_id, "req_id": request_id})

    # TỰ ĐỘNG HÓA NGHIỆP VỤ NHÂN SỰ
    # 1. Đơn xin thôi việc (type_code = 'THOI_VIEC' hoặc leave_type_id = 6)
    if leave_req["type_code"] == "THOI_VIEC" or leave_req["leave_type_id"] == 6:
        # Cập nhật hồ sơ nhân viên thành RESIGNED
        await db.execute(text("""
            UPDATE employees
            SET employment_status = 'RESIGNED', resignation_date = CURRENT_DATE, updated_at = CURRENT_TIMESTAMP
            WHERE employee_id = :eid
        """), {"eid": leave_req["employee_id"]})
        # Vô hiệu hóa tài khoản đăng nhập để bảo mật hệ thống
        await db.execute(text("""
            UPDATE users
            SET is_active = FALSE, updated_at = CURRENT_TIMESTAMP
            WHERE employee_id = :eid
        """), {"eid": leave_req["employee_id"]})
        # Tự động chấm dứt hợp đồng lao động ACTIVE/DRAFT
        hr_user_id = current_user.get("user_id")
        await db.execute(text("""
            UPDATE contracts
            SET status = 'TERMINATED',
                termination_date = :term_date,
                termination_reason = :term_reason,
                terminated_by = :user_id,
                updated_at = CURRENT_TIMESTAMP
            WHERE employee_id = :eid
            AND status IN ('ACTIVE', 'DRAFT')
        """), {
            "eid": leave_req["employee_id"],
            "term_date": leave_req["end_date"] or date.today(),
            "term_reason": f"Nghỉ việc theo đơn xin thôi việc (Leave Request #{request_id})",
            "user_id": hr_user_id
        })

    # 2. Đồng bộ hóa ngày nghỉ phép vào bảng chấm công (attendances) để tính công & giảm trừ lương tự động
    is_maternity = (leave_req["type_code"] == "THAI_SAN") or (leave_req["leave_type_id"] == 3)
    is_unpaid = (leave_req["type_code"] == "KHONG_LUONG") or (leave_req["leave_type_id"] == 5)
    lt_res = await db.execute(text("SELECT is_paid FROM leave_types WHERE leave_type_id = :ltid"), {"ltid": leave_req["leave_type_id"]})
    lt_row = lt_res.first()
    if lt_row and lt_row[0] is False and not is_maternity:
        is_unpaid = True

    if is_maternity:
        att_status = "MATERNITY_LEAVE"
    elif is_unpaid:
        att_status = "UNPAID_LEAVE"
    else:
        att_status = "ANNUAL_LEAVE"
    emp_store_res = await db.execute(text("SELECT store_id FROM employees WHERE employee_id = :eid"), {"eid": leave_req["employee_id"]})
    emp_store_id = emp_store_res.scalar() or 1

    for cur_d in await leave_working_dates(db, leave_req["start_date"], leave_req["end_date"]):
        if is_maternity:
            att_note = f"Đơn nghỉ phép #{leave_req['request_id']} ({leave_req['leave_type_name']}) - Chế độ thai sản (BHXH)"
        else:
            att_note = f"Đơn nghỉ phép #{leave_req['request_id']} ({leave_req['leave_type_name']}) - {'Có trừ lương' if is_unpaid else 'Hưởng lương'}"
        exist_res = await db.execute(
            text("SELECT attendance_id FROM attendances WHERE employee_id = :eid AND work_date = :w_date"),
            {"eid": leave_req["employee_id"], "w_date": cur_d}
        )
        existing_att_id = exist_res.scalar()
        if existing_att_id:
            await db.execute(text("""
                UPDATE attendances
                SET status = :status, notes = :note, actual_work_hours = 0, updated_at = CURRENT_TIMESTAMP
                WHERE attendance_id = :att_id
            """), {"status": att_status, "note": att_note, "att_id": existing_att_id})
        else:
            await db.execute(text("""
                INSERT INTO attendances (
                    employee_id, store_id, shift_id, work_date,
                    status, notes, overtime_hours, late_minutes, early_minutes, actual_work_hours
                ) VALUES (
                    :eid, :sid, 1, :w_date,
                    :status, :note, 0, 0, 0, 0
                )
            """), {
                "eid": leave_req["employee_id"],
                "sid": emp_store_id,
                "w_date": cur_d,
                "status": att_status,
                "note": att_note
            })

    # Đánh dấu cờ cần tính lại cho mọi kỳ lương liên quan
    await flag_payroll_recalc(db, leave_req["employee_id"], leave_req["start_date"], leave_req["end_date"])

    await db.commit()

    # Thai sản: ON_LEAVE chỉ có hiệu lực trong thời gian nghỉ, đơn tương lai để job đầu ngày xử lý
    if leave_req["type_code"] == "THAI_SAN" or leave_req["leave_type_id"] == 3:
        await apply_status_rules(db, local_now().date(), current_user.get("user_id"), leave_req["employee_id"])

    # Ghi nhật ký thanh tra
    client_ip = request.client.host if request.client else None
    await log_audit(
        db=db,
        user_id=current_user.get("user_id"),
        action="APPROVE_LEAVE_LEVEL2",
        entity_name="leave_requests",
        entity_id=str(request_id),
        old_values={"status": old_status},
        new_values={
            "status": "HR_APPROVED",
            "approver_role": "DIRECTOR" if is_director else "HR_MANAGER",
            "hr_approver_id": emp_id,
            "type_code": leave_req["type_code"]
        },
        ip_address=client_ip
    )

    approver_label = "Giám đốc" if is_director else "Phòng Nhân sự"
    return {
        "message": f"{approver_label} đã phê duyệt chính thức đơn {leave_req['leave_type_name']} của nhân viên {leave_req['employee_name']} thành công!",
        "request_id": request_id,
        "status": "HR_APPROVED"
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Menu "Tùy chọn thao tác" -> "Từ chối đơn" / "Hủy duyệt & Từ chối" -> Modal "Từ Chối Đơn Nghỉ Phép" / "Thu Hồi Phê Duyệt & Từ Chối Đơn Nghỉ Phép" (LeaveRequestsPage.tsx, Mobile requests.tsx)
# Tham số trả về: dict gồm: message, request_id, status ("REJECTED"), rejected_by_name.
# ==============================================================================
@router.post("/{request_id}/reject", summary="Từ chối đơn xin nghỉ phép (Cửa hàng trưởng, HR hoặc Giám đốc)")
async def reject_leave(
    request_id: int,
    body: LeaveRejectRequest,
    request: Request,
    current_user: dict = Depends(require_roles(["STORE_MANAGER", "HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    """
    Từ chối đơn xin nghỉ phép kèm lý do giải trình bắt buộc:
    - Cửa hàng trưởng có thể từ chối đơn ở Cấp 1 (khi đơn PENDING).
    - Phòng Nhân sự có thể từ chối đơn ở Cấp 2 (khi đơn STORE_APPROVED hoặc PENDING).
    - ĐẶC BIỆT: Nếu đơn ĐÃ ĐƯỢC DUYỆT CHÍNH THỨC (HR_APPROVED), Trưởng phòng Nhân sự hoặc Admin
      vẫn có quyền Thu hồi / Từ chối lại (ví dụ phát hiện vi phạm hoặc nhân viên rút đơn).
      Khi đó hệ thống tự động hoàn nguyên trạng thái nhân viên (nếu là thôi việc/thai sản) và hoàn lại ngày phép.
    - Cửa hàng trưởng không có quyền từ chối đơn đã được HR duyệt chính thức.
    - Ghi nhận rõ ràng ID người từ chối (rejected_by_id) và thời điểm từ chối (rejected_at).
    """
    if not body.rejection_reason or not body.rejection_reason.strip():
        raise HTTPException(status_code=400, detail="Vui lòng nhập lý do từ chối đơn nghỉ phép.")

    roles = current_user.get("roles", [])
    user_store_id = current_user.get("store_id")
    emp_id = current_user.get("employee_id")

    # Lấy thông tin đơn
    req_res = await db.execute(text("""
        SELECT lr.request_id, lr.employee_id, lr.status, lr.leave_type_id,
               lr.start_date, lr.end_date,
               e.store_id, e.full_name as employee_name, lt.type_code
        FROM leave_requests lr
        JOIN employees e ON lr.employee_id = e.employee_id
        JOIN leave_types lt ON lr.leave_type_id = lt.leave_type_id
        WHERE lr.request_id = :id
    """), {"id": request_id})
    leave_req = req_res.mappings().first()

    if not leave_req:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn nghỉ phép")

    if leave_req["status"] == "REJECTED":
        raise HTTPException(status_code=400, detail="Đơn này hiện tại đã ở trạng thái từ chối.")

    # Không cho phép hủy duyệt hoặc từ chối nếu thời gian xin nghỉ phép đã qua
    leave_end = leave_req.get("end_date") or leave_req.get("start_date")
    if leave_end and str(leave_end) < str(date.today()):
        raise HTTPException(
            status_code=400,
            detail="Thời gian xin nghỉ phép đã qua, cấp trên không thể hủy duyệt hoặc từ chối đơn này nữa."
        )

    # ===== NO SELF-APPROVAL CHECK =====
    if emp_id and leave_req["employee_id"] == emp_id:
        raise HTTPException(
            status_code=400,
            detail="Không thể tự từ chối đơn nghỉ phép của chính mình. Vui lòng sử dụng tính năng Hủy đơn (nguyên tắc No Self-Approval)."
        )

    # Lấy roles của người nộp đơn
    applicant_roles_res = await db.execute(text("""
        SELECT DISTINCT r.role_code
        FROM user_roles ur
        JOIN roles r ON ur.role_id = r.role_id
        JOIN users u ON ur.user_id = u.user_id
        WHERE u.employee_id = :eid
    """), {"eid": leave_req["employee_id"]})
    applicant_roles = [r["role_code"] for r in applicant_roles_res.mappings().all()]
    is_hr_or_admin = any(r in applicant_roles for r in ("HR_MANAGER", "ADMIN"))
    is_director = "DIRECTOR" in roles

    # Đơn của HR/Admin chỉ do Giám đốc từ chối / thu hồi
    if is_hr_or_admin and not is_director:
        raise HTTPException(
            status_code=403,
            detail="Đơn nghỉ phép của Trưởng phòng Nhân sự / Quản trị viên chỉ được Giám đốc xem xét từ chối (nguyên tắc No Self-Approval)."
        )

    # Kiểm tra quyền từ chối:
    # 1. Cửa hàng trưởng chỉ được từ chối nhân viên chi nhánh mình
    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if leave_req["store_id"] != user_store_id:
            raise HTTPException(status_code=403, detail="Bạn không có quyền từ chối đơn của nhân sự chi nhánh khác.")
        if leave_req["status"] == "HR_APPROVED":
            raise HTTPException(status_code=403, detail="Đơn đã được Phòng Nhân sự phê duyệt chính thức, Cửa hàng trưởng không thể từ chối.")

    old_status = leave_req["status"]
    if old_status == "HR_APPROVED":
        await ensure_leave_payroll_open(db, leave_req["employee_id"], leave_req["start_date"], leave_req["end_date"])

    # Cập nhật trạng thái từ chối kèm thông tin người từ chối
    await db.execute(text("""
        UPDATE leave_requests
        SET status = 'REJECTED', 
            rejection_reason = :reason,
            rejected_by_id = :rejector_id,
            rejected_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE request_id = :req_id
    """), {
        "reason": body.rejection_reason.strip(),
        "rejector_id": emp_id,
        "req_id": request_id
    })

    # NẾU ĐƠN NÀY TỪNG ĐƯỢC DUYỆT CHÍNH THỨC (HR_APPROVED) VÀ BỊ THU HỒI/TỪ CHỐI LẠI:
    # Tự động hoàn nguyên trạng thái hồ sơ nhân sự và chấm công
    if old_status == "HR_APPROVED":
        await revert_hr_approved_leave(db, leave_req, request_id)
        await flag_payroll_recalc(db, leave_req["employee_id"], leave_req["start_date"], leave_req["end_date"])

    await db.commit()

    # Hoàn nguyên đơn thai sản đã duyệt, trả về đúng ACTIVE hoặc PROBATION theo hợp đồng
    if old_status == "HR_APPROVED":
        await revert_maternity_after_commit(db, leave_req, current_user.get("user_id"))

    # Ghi nhật ký thanh tra
    client_ip = request.client.host if request.client else None
    await log_audit(
        db=db,
        user_id=current_user.get("user_id"),
        action="REJECT_LEAVE",
        entity_name="leave_requests",
        entity_id=str(request_id),
        old_values={"status": old_status},
        new_values={
            "status": "REJECTED",
            "rejection_reason": body.rejection_reason.strip(),
            "rejected_by_id": emp_id,
            "rejected_by_name": current_user.get("full_name")
        },
        ip_address=client_ip
    )

    msg = f"Đã từ chối đơn nghỉ phép của nhân viên {leave_req['employee_name']}."
    if old_status == "HR_APPROVED":
        msg = f"Đã thu hồi phê duyệt và từ chối đơn nghỉ phép của nhân viên {leave_req['employee_name']}. Số dư ngày phép và hồ sơ nhân sự đã được hoàn nguyên thành công!"

    return {
        "message": msg,
        "request_id": request_id,
        "status": "REJECTED",
        "rejected_by_name": current_user.get("full_name")
    }


# ==============================================================================
# [Võ Hoàng Bảo | UI] Menu "Tùy chọn thao tác" -> "Hủy đơn xin nghỉ" (LeaveRequestsPage.tsx, Mobile requests.tsx)
# Tham số trả về: dict gồm: message, request_id, status ("CANCELLED").
# ==============================================================================
@router.post("/{request_id}/cancel", summary="Hủy đơn xin nghỉ phép (Dành cho nhân viên đã gửi đơn)")
@router.delete("/{request_id}", summary="Hủy / Xóa đơn xin nghỉ phép đang chờ duyệt")
async def cancel_leave_request(
    request_id: int,
    request: Request,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Cho phép nhân viên tự hủy đơn nghỉ phép của mình khi đơn còn ở trạng thái 'PENDING'.
    HR Manager và Giám đốc có thể hủy đơn bất kỳ lúc nào nếu chưa chốt công.
    """
    roles = current_user.get("roles", [])
    user_emp_id = current_user.get("employee_id")

    req_res = await db.execute(text("""
        SELECT lr.request_id, lr.employee_id, lr.status, lr.total_days,
               lr.leave_type_id, lt.type_code, lr.start_date, lr.end_date,
               e.full_name as employee_name
        FROM leave_requests lr
        JOIN leave_types lt ON lt.leave_type_id = lr.leave_type_id
        JOIN employees e ON e.employee_id = lr.employee_id
        WHERE lr.request_id = :id
    """), {"id": request_id})
    leave_req = req_res.mappings().first()

    if not leave_req:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn nghỉ phép")

    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if leave_req["employee_id"] != user_emp_id:
            raise HTTPException(status_code=403, detail="Bạn chỉ có thể hủy đơn nghỉ phép của chính mình.")
        if leave_req["status"] != "PENDING":
            raise HTTPException(
                status_code=400,
                detail="Đơn nghỉ phép đã được phê duyệt ở ít nhất một cấp, nhân viên không thể tự ý hủy đơn giữa chừng. Vui lòng liên hệ cấp trên hoặc Phòng Nhân sự để được hỗ trợ."
            )

    # Nếu đơn đã duyệt HR_APPROVED, kiểm tra xem kỳ lương đã chốt chưa
    if leave_req["status"] == "HR_APPROVED":
        await ensure_leave_payroll_open(db, leave_req["employee_id"], leave_req["start_date"], leave_req["end_date"])

    await db.execute(text("""
        UPDATE leave_requests
        SET status = 'CANCELLED', updated_at = CURRENT_TIMESTAMP
        WHERE request_id = :id
    """), {"id": request_id})

    # Nếu đơn đã từng được duyệt chính thức (HR_APPROVED): dọn sạch attendances và hoàn nguyên hồ sơ
    if leave_req["status"] == "HR_APPROVED":
        await revert_hr_approved_leave(db, leave_req, request_id)
        await flag_payroll_recalc(db, leave_req["employee_id"], leave_req["start_date"], leave_req["end_date"])

    await db.commit()

    if leave_req["status"] == "HR_APPROVED":
        await revert_maternity_after_commit(db, leave_req, current_user.get("user_id"))

    # Ghi nhật ký thanh tra
    client_ip = request.client.host if request.client else None
    await log_audit(
        db=db,
        user_id=current_user.get("user_id"),
        action="CANCEL_LEAVE_REQUEST",
        entity_name="leave_requests",
        entity_id=str(request_id),
        old_values={"status": leave_req["status"]},
        new_values={"status": "CANCELLED"},
        ip_address=client_ip
    )

    return {
        "message": "Đã hủy đơn xin nghỉ phép thành công.",
        "request_id": request_id,
        "status": "CANCELLED"
    }


# ===================================================================================
# 5. TÍNH TOÁN SỐ DƯ PHÉP NĂM (LEAVE BALANCE CALCULATION - WEEK 2.2)
# ===================================================================================

# ==============================================================================
# [Võ Hoàng Bảo | UI] Trang "Quản lý nghỉ phép" / "Đơn nghỉ phép của tôi" — 4 Thẻ KPI (StatCard): "Phép năm còn lại", "Nghỉ ốm đau BHXH", "Phép năm đã duyệt" (LeaveRequestsPage.tsx, DashboardPage.tsx, Mobile requests.tsx)
# Tham số trả về: LeaveBalanceOut gồm: employee_id, employee_name, annual_leave_total, annual_leave_used, annual_leave_remaining, sick_leave_used, pending_leave_days, maternity_leave_used, unpaid_leave_used, seniority_bonus_days.
# ==============================================================================
@router.get("/balances/me", response_model=LeaveBalanceOut, summary="Số dư phép năm của người đăng nhập (Week 2.2)")
async def get_my_leave_balance(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Lấy số dư ngày phép năm và thống kê ngày nghỉ của nhân viên đang đăng nhập"""
    emp_id = current_user.get("employee_id")
    if not emp_id:
        emp_id = 1
    return await get_employee_leave_balance(emp_id, current_user, db)


# ==============================================================================
# [Võ Hoàng Bảo | UI] Hiển thị số dư phép năm khi chọn "Nhân viên xin nghỉ" trong Modal "Tạo Đơn Nghỉ Phép Cho Nhân Viên" (LeaveRequestsPage.tsx)
# Tham số trả về: LeaveBalanceOut gồm: employee_id, employee_name, annual_leave_total, annual_leave_used, annual_leave_remaining, sick_leave_used, pending_leave_days, maternity_leave_used, unpaid_leave_used, seniority_bonus_days.
# ==============================================================================
@router.get("/balances/{employee_id}", response_model=LeaveBalanceOut, summary="Số dư phép năm theo nhân viên (Week 2.2)")
async def get_employee_leave_balance(
    employee_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Tính toán số dư ngày phép năm chuẩn theo Bộ luật Lao động và chính sách TechZone:
    1. Tiêu chuẩn cơ bản: 12 ngày phép năm / năm.
    2. Chế độ thâm niên: Cứ đủ mỗi 5 năm làm việc tại TechZone được cộng thêm 1 ngày phép năm.
    3. Thống kê số ngày phép đã sử dụng trong năm (đã được HR phê duyệt).
    4. Thống kê số ngày đang chờ duyệt, nghỉ ốm đau BHXH, thai sản và không lương.
    """
    roles = current_user.get("roles", [])
    user_emp_id = current_user.get("employee_id")
    user_store_id = current_user.get("store_id")

    # Lấy thông tin nhân viên (họ tên, ngày vào làm, chi nhánh)
    emp_res = await db.execute(text("""
        SELECT e.employee_id, e.full_name, e.join_date, e.store_id
        FROM employees e
        WHERE e.employee_id = :id
    """), {"id": employee_id})
    emp_row = emp_res.mappings().first()

    if not emp_row:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên trong hệ thống.")

    # Kiểm tra phân quyền truy cập số dư
    if "HR_MANAGER" not in roles and "DIRECTOR" not in roles:
        if "STORE_MANAGER" in roles:
            if emp_row["store_id"] != user_store_id and employee_id != user_emp_id:
                raise HTTPException(status_code=403, detail="Bạn không có quyền tra cứu số dư phép của nhân viên chi nhánh khác.")
        else:
            if employee_id != user_emp_id:
                raise HTTPException(status_code=403, detail="Bạn chỉ có thể xem số dư phép của chính mình.")

    emp_name = emp_row["full_name"]
    join_date = emp_row["join_date"]

    # Tính thâm niên công tác (+1 ngày phép cho mỗi 5 năm làm việc)
    seniority_bonus_days = 0.0
    if join_date:
        today = date.today()
        # Tính số năm công tác
        years_of_service = (today - join_date).days / 365.25
        if years_of_service >= 5.0:
            seniority_bonus_days = float(int(years_of_service // 5))

    annual_leave_total = 12.0 + seniority_bonus_days

    # 1. Số ngày phép năm đã duyệt trong năm hiện tại (leave_type_id = 1, status = 'HR_APPROVED')
    used_annual = (await db.execute(text("""
        SELECT COALESCE(SUM(total_days), 0)
        FROM leave_requests 
        WHERE employee_id = :id 
          AND leave_type_id = 1 
          AND status = 'HR_APPROVED'
          AND EXTRACT(YEAR FROM start_date) = EXTRACT(YEAR FROM CURRENT_DATE)
    """), {"id": employee_id})).scalar() or 0.0

    # 2. Số ngày phép năm đang chờ duyệt trong năm hiện tại (status IN ('PENDING', 'STORE_APPROVED'))
    pending_annual = (await db.execute(text("""
        SELECT COALESCE(SUM(total_days), 0)
        FROM leave_requests 
        WHERE employee_id = :id 
          AND leave_type_id = 1 
          AND status IN ('PENDING', 'STORE_APPROVED')
          AND EXTRACT(YEAR FROM start_date) = EXTRACT(YEAR FROM CURRENT_DATE)
    """), {"id": employee_id})).scalar() or 0.0

    # 3. Số ngày nghỉ ốm đau BHXH đã duyệt (leave_type_id = 2)
    used_sick = (await db.execute(text("""
        SELECT COALESCE(SUM(total_days), 0)
        FROM leave_requests 
        WHERE employee_id = :id 
          AND leave_type_id = 2 
          AND status = 'HR_APPROVED'
          AND EXTRACT(YEAR FROM start_date) = EXTRACT(YEAR FROM CURRENT_DATE)
    """), {"id": employee_id})).scalar() or 0.0

    # 4. Số ngày nghỉ thai sản đã duyệt (leave_type_id = 3)
    used_maternity = (await db.execute(text("""
        SELECT COALESCE(SUM(total_days), 0)
        FROM leave_requests 
        WHERE employee_id = :id 
          AND leave_type_id = 3 
          AND status = 'HR_APPROVED'
          AND EXTRACT(YEAR FROM start_date) = EXTRACT(YEAR FROM CURRENT_DATE)
    """), {"id": employee_id})).scalar() or 0.0

    # 5. Số ngày nghỉ không lương đã duyệt (leave_type_id = 5)
    used_unpaid = (await db.execute(text("""
        SELECT COALESCE(SUM(total_days), 0)
        FROM leave_requests 
        WHERE employee_id = :id 
          AND leave_type_id = 5 
          AND status = 'HR_APPROVED'
          AND EXTRACT(YEAR FROM start_date) = EXTRACT(YEAR FROM CURRENT_DATE)
    """), {"id": employee_id})).scalar() or 0.0

    annual_remaining = max(0.0, annual_leave_total - float(used_annual))

    return LeaveBalanceOut(
        employee_id=employee_id,
        employee_name=emp_name,
        annual_leave_total=annual_leave_total,
        annual_leave_used=float(used_annual),
        annual_leave_remaining=annual_remaining,
        sick_leave_used=float(used_sick),
        pending_leave_days=float(pending_annual),
        maternity_leave_used=float(used_maternity),
        unpaid_leave_used=float(used_unpaid),
        seniority_bonus_days=seniority_bonus_days
    )


# ===================================================================================
# 6. THẨM ĐỊNH & QUẢN LÝ HỒ SƠ THAI SẢN CĂN CỨ BHXH (LUẬT BHXH 2024 & NĐ 161/2026)
# ===================================================================================

@router.get("/maternity/eligibility-preview", summary="Xem trước điều kiện hưởng & dự tính trợ cấp thai sản theo Luật BHXH 2024")
async def preview_maternity_eligibility(
    employee_id: int = Query(...),
    start_date: date = Query(...),
    benefit_category: str = Query("CHILDBIRTH_FEMALE"),
    eligibility_rule: str = Query("STD_6_IN_12"),
    prior_bhxh_months_override: int = Query(0, ge=0),
    children_count: int = Query(1, ge=1, le=10),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    roles = current_user.get("roles", [])
    user_emp_id = current_user.get("employee_id")
    if not any(r in roles for r in ("HR_MANAGER", "DIRECTOR", "STORE_MANAGER", "ADMIN")):
        if user_emp_id != employee_id:
            raise HTTPException(status_code=403, detail="Bạn chỉ có thể tra cứu điều kiện thai sản của chính mình.")

    hist = (await db.execute(
        text("SELECT * FROM public.fn_maternity_bhxh_history(:eid, :ref_d)"),
        {"eid": employee_id, "ref_d": start_date},
    )).mappings().first()

    cfg_rows = (await db.execute(text("""
        SELECT setting_key, numeric_value FROM payroll_policy_settings
        WHERE setting_key IN ('BHXH_REFERENCE_LEVEL', 'MATERNITY_LUMP_SUM_MULTIPLIER', 'MATERNITY_RECOVERY_DAILY_RATE')
          AND is_active = TRUE
    """))).fetchall()
    cfg = {r[0]: float(r[1]) for r in cfg_rows}
    ref_level = cfg.get("BHXH_REFERENCE_LEVEL", 2530000.0)
    lump_mult = cfg.get("MATERNITY_LUMP_SUM_MULTIPLIER", 2.0)
    rec_rate = cfg.get("MATERNITY_RECOVERY_DAILY_RATE", 0.30)

    m12 = int(hist["months_in_12m"] or 0) + prior_bhxh_months_override if hist else prior_bhxh_months_override
    m24 = int(hist["months_in_24m"] or 0) + prior_bhxh_months_override if hist else prior_bhxh_months_override
    m_tot = int(hist["total_months"] or 0) + prior_bhxh_months_override if hist else prior_bhxh_months_override
    avg_6m = float(hist["avg_insurance_salary_6m"] or 0) if hist else 0.0

    if eligibility_rule == "NO_MIN_MONTHS" or benefit_category in (
        "PRENATAL_CHECKUP", "PATERNITY_MALE", "CONTRACEPTION", "MISCARRIAGE_STILLBIRTH", "POSTPARTUM_RECOVERY"
    ):
        is_eligible = True
        rule_note = "Không yêu cầu mốc 6/12 tháng tối thiểu theo Luật BHXH 2024."
    elif eligibility_rule == "MEDICAL_REST_3_IN_12":
        is_eligible = (m_tot >= 12 and m12 >= 3)
        rule_note = "Điều 50 K.3 Luật BHXH 2024: Đã đóng ≥ 12 tháng và đóng ≥ 3 tháng trong 12 tháng liền kề."
    elif eligibility_rule == "INFERTILITY_6_IN_24":
        is_eligible = (m24 >= 6)
        rule_note = "Điều 50 K.5 Luật BHXH 2024: Đóng ≥ 6 tháng trong 24 tháng liền kề."
    else:
        is_eligible = (m12 >= 6)
        rule_note = "Điều 50 K.2 Luật BHXH 2024: Đóng ≥ 6 tháng trong 12 tháng liền kề."

    lump_sum_est = round(ref_level * lump_mult * children_count, 0) if (is_eligible and benefit_category in ("CHILDBIRTH_FEMALE", "ADOPTION_UNDER_6M")) else 0.0
    recovery_daily = round(ref_level * rec_rate, 0)

    return {
        "employee_id": employee_id,
        "start_date": str(start_date),
        "benefit_category": benefit_category,
        "eligibility_rule": eligibility_rule,
        "rule_note": rule_note,
        "months_in_12m": m12,
        "months_in_24m": m24,
        "total_months": m_tot,
        "prior_bhxh_months_override": prior_bhxh_months_override,
        "is_eligible_bhxh": is_eligible,
        "avg_insurance_salary_6m": avg_6m,
        "salary_source": hist["salary_source"] if hist else "AUTO_CONTRACT_FALLBACK",
        "breakdown": hist["breakdown"] if hist and hist["breakdown"] else [],
        "bhxh_reference_level": ref_level,
        "estimated_monthly_benefit": avg_6m if is_eligible else 0.0,
        "estimated_daily_div_30": round(avg_6m / 30.0, 0) if is_eligible else 0.0,
        "estimated_daily_div_24": round(avg_6m / 24.0, 0) if is_eligible else 0.0,
        "estimated_lump_sum": lump_sum_est,
        "recovery_daily_amount": recovery_daily,
        "legal_basis": "Luật BHXH 2024 (41/2024/QH15), NĐ 158/2025/NĐ-CP, TT 12/2025/TT-BNV & NĐ 161/2026/NĐ-CP",
    }


@router.get("/{request_id}/maternity-case", summary="Lấy hồ sơ thai sản BHXH gắn với đơn nghỉ phép")
async def get_maternity_case(
    request_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(text("""
        SELECT mc.*, lr.start_date, lr.end_date, lr.total_days, lr.status AS leave_status,
               e.full_name AS employee_name, e.employee_code
        FROM maternity_cases mc
        JOIN leave_requests lr ON lr.request_id = mc.leave_request_id
        JOIN employees e ON e.employee_id = mc.employee_id
        WHERE mc.leave_request_id = :rid
    """), {"rid": request_id})).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ thai sản cho đơn này.")
    roles = current_user.get("roles", [])
    if not any(r in roles for r in ("HR_MANAGER", "DIRECTOR", "STORE_MANAGER", "ADMIN")):
        if row["employee_id"] != current_user.get("employee_id"):
            raise HTTPException(status_code=403, detail="Bạn không có quyền xem hồ sơ thai sản này.")
    return dict(row)


@router.put("/{request_id}/maternity-case", summary="HR thẩm định & cập nhật hồ sơ thai sản BHXH")
async def update_maternity_case(
    request_id: int,
    req: MaternityCaseUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db),
):
    existing = (await db.execute(text("""
        SELECT mc.*, lr.start_date, lr.end_date
        FROM maternity_cases mc
        JOIN leave_requests lr ON lr.request_id = mc.leave_request_id
        WHERE mc.leave_request_id = :rid
    """), {"rid": request_id})).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ thai sản cho đơn này.")

    cat = req.benefit_category or existing["benefit_category"]
    rule = req.eligibility_rule or existing["eligibility_rule"]
    prior_m = req.prior_bhxh_months_override if req.prior_bhxh_months_override is not None else int(existing["prior_bhxh_months_override"] or 0)
    delivery_d = req.delivery_date or existing["delivery_date"] or existing["start_date"]
    children = req.children_count if req.children_count is not None else int(existing["children_count"] or 1)
    is_ces = req.is_cesarean_or_preterm if req.is_cesarean_or_preterm is not None else bool(existing["is_cesarean_or_preterm"])
    early_ret = req.early_return_date if req.early_return_date is not None else existing["early_return_date"]
    lump_period = req.lump_sum_period or existing["lump_sum_period"] or delivery_d.strftime("%Y-%m")
    payout_mode = req.payout_mode or existing["payout_mode"]
    notes = req.notes if req.notes is not None else existing["notes"]

    hist = (await db.execute(
        text("SELECT * FROM public.fn_maternity_bhxh_history(:eid, :ref_d)"),
        {"eid": existing["employee_id"], "ref_d": delivery_d},
    )).mappings().first()
    m12 = int(hist["months_in_12m"] or 0) + prior_m if hist else prior_m
    m24 = int(hist["months_in_24m"] or 0) + prior_m if hist else prior_m
    m_tot = int(hist["total_months"] or 0) + prior_m if hist else prior_m
    if rule == "NO_MIN_MONTHS" or cat in ("PRENATAL_CHECKUP", "PATERNITY_MALE", "CONTRACEPTION", "MISCARRIAGE_STILLBIRTH", "POSTPARTUM_RECOVERY"):
        eligible = True
    elif rule == "MEDICAL_REST_3_IN_12":
        eligible = (m_tot >= 12 and m12 >= 3)
    elif rule == "INFERTILITY_6_IN_24":
        eligible = (m24 >= 6)
    else:
        eligible = (m12 >= 6)

    if req.avg_insurance_salary_6m is not None:
        avg_sal = float(req.avg_insurance_salary_6m)
        sal_src = "MANUAL_VERIFIED"
    else:
        avg_sal = float(hist["avg_insurance_salary_6m"] or 0) if hist else float(existing["avg_insurance_salary_6m"] or 0)
        sal_src = hist["salary_source"] if hist else existing["avg_salary_source"]

    ref_level = float((await db.execute(text(
        "SELECT COALESCE((SELECT numeric_value FROM payroll_policy_settings WHERE setting_key='BHXH_REFERENCE_LEVEL' AND is_active=TRUE), 2530000)"
    ))).scalar() or 2530000)
    lump_mult = float((await db.execute(text(
        "SELECT COALESCE((SELECT numeric_value FROM payroll_policy_settings WHERE setting_key='MATERNITY_LUMP_SUM_MULTIPLIER' AND is_active=TRUE), 2)"
    ))).scalar() or 2)
    lump_amt = round(ref_level * lump_mult * children, 0) if (eligible and cat in ("CHILDBIRTH_FEMALE", "ADOPTION_UNDER_6M")) else 0.0

    updated = (await db.execute(text("""
        UPDATE maternity_cases
        SET benefit_category = :cat,
            eligibility_rule = :rule,
            prior_bhxh_months_override = :prior_m,
            bhxh_contributed_months = :contrib_m,
            is_eligible_bhxh = :eligible,
            avg_insurance_salary_6m = :avg_sal,
            avg_salary_source = :sal_src,
            delivery_date = :delivery_d,
            children_count = :children,
            is_cesarean_or_preterm = :is_ces,
            early_return_date = :early_ret,
            lump_sum_period = :lump_period,
            lump_sum_amount = :lump_amt,
            payout_mode = :payout_mode,
            notes = :notes,
            verified_by = :verifier,
            verified_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE leave_request_id = :rid
        RETURNING *
    """), {
        "rid": request_id, "cat": cat, "rule": rule, "prior_m": prior_m,
        "contrib_m": m24 if rule == "INFERTILITY_6_IN_24" else m12,
        "eligible": eligible, "avg_sal": avg_sal, "sal_src": sal_src,
        "delivery_d": delivery_d, "children": children, "is_ces": is_ces,
        "early_ret": early_ret, "lump_period": lump_period, "lump_amt": lump_amt,
        "payout_mode": payout_mode, "notes": notes,
        "verifier": current_user.get("employee_id"),
    })).mappings().first()

    await flag_payroll_recalc(db, existing["employee_id"], existing["start_date"], existing["end_date"])
    await db.commit()
    return dict(updated)


@router.patch("/maternity-cases/{case_id}/claim-status", summary="Cập nhật tiến độ quyết toán hồ sơ thai sản với cơ quan BHXH")
async def update_maternity_claim_status(
    case_id: int,
    req: MaternityClaimStatusUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db),
):
    updated = (await db.execute(text("""
        UPDATE maternity_cases
        SET bhxh_claim_status = :status,
            bhxh_claim_code = COALESCE(:code, bhxh_claim_code),
            notes = COALESCE(:notes, notes),
            updated_at = CURRENT_TIMESTAMP
        WHERE case_id = :cid
        RETURNING *
    """), {
        "cid": case_id,
        "status": req.bhxh_claim_status,
        "code": req.bhxh_claim_code,
        "notes": req.notes,
    })).mappings().first()
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy hồ sơ thai sản.")
    await db.commit()
    return dict(updated)
