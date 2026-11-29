"""Quy trình đề xuất thăng chức / điều chuyển / giáng chức có duyệt và phụ lục hợp đồng.

    PENDING -> APPROVED -> SIGNED -> APPLIED          (hoặc REJECTED / CANCELLED)

- Loại đề xuất do hệ thống tự xác định (classify):
    TRANSFER   giữ chức vụ và lương, chỉ đổi cửa hàng / phòng ban  -> HR duyệt luôn khi tạo
    PROMOTION  đổi chức vụ hoặc tăng lương                          -> Giám đốc duyệt
    DEMOTION   lương mới thấp hơn                                   -> Giám đốc duyệt, bắt buộc có biên bản đồng ý
- HR kích hoạt phụ lục đã ký trước khi áp dụng vào hồ sơ. Đề xuất thăng chức có thể chọn
  ngày nhận chức riêng, với lương theo chức vụ mới từ ngày 1 tháng kế tiếp.
"""
import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import record_audit_log
from app.core.attendance import local_now
from app.core.salary_band import band_message, ensure_salary_in_band

logger = logging.getLogger(__name__)

OPEN_STATUSES = ("PENDING", "APPROVED", "SIGNED")
TRANSFER, PROMOTION, DEMOTION = "TRANSFER", "PROMOTION", "DEMOTION"
REQUEST_ROLES = {"HR_MANAGER", "DIRECTOR"}
LEFT_STATUSES = ("RESIGNED", "TERMINATED")
BOARD_DEPARTMENT_CODES = ("BOD", "BGD")  # BOD là mã đang dùng; BGD là mã cũ từ migration 20261020
MAX_DECISION_LEN = 50
MAX_REASON_LEN = 255
AUDIT_ACTION_BY_TYPE = {
    TRANSFER: "EMPLOYEE_TRANSFERRED",
    PROMOTION: "EMPLOYEE_PROMOTED",
    DEMOTION: "EMPLOYEE_DEMOTED",
}


# ------------------------------------------------------------------ tiện ích thuần

def first_of_next_month(day: date) -> date:
    return (day.replace(day=1) + timedelta(days=32)).replace(day=1)


def in_effective_window(effective_date: date, today: date) -> bool:
    """Còn trong tháng hiệu lực (kể cả đã tới ngày 1): ký / duyệt trễ nhất hết tháng đó."""
    return (today.year, today.month) <= (effective_date.year, effective_date.month)


def _money(value: Any) -> Optional[Decimal]:
    return None if value is None else Decimal(str(value)).quantize(Decimal("0.01"))


def classify(old_position_id, new_position_id, old_salary, new_salary) -> str:
    old_salary, new_salary = _money(old_salary), _money(new_salary)
    if new_position_id == old_position_id and new_salary == old_salary:
        return TRANSFER
    return DEMOTION if new_salary < old_salary else PROMOTION


def _roles(user: dict) -> set:
    return set(user.get("roles", []))


def _first_line(exc: BaseException) -> str:
    message = str(getattr(exc, "orig", exc)).strip().splitlines()
    return message[0] if message else str(exc)


# ------------------------------------------------------------------ phân quyền chức vụ

async def ensure_can_assign(db: AsyncSession, current_user: dict, position_id: Optional[int], department_id: Optional[int]):
    """Chức vụ Giám đốc / phòng Ban Giám đốc chỉ DIRECTOR được gán (lương DIRECTOR mặc định đủ công)."""
    if 'DIRECTOR' in current_user.get('roles', []):
        return
    if position_id is not None:
        code = (await db.execute(text("SELECT position_code FROM positions WHERE position_id = :id"), {"id": position_id})).scalar()
        if code == 'DIRECTOR':
            raise HTTPException(status_code=403, detail='Chỉ Giám đốc mới được bổ nhiệm chức vụ Giám đốc')
    if department_id is not None:
        code = (await db.execute(text("SELECT department_code FROM departments WHERE department_id = :id"), {"id": department_id})).scalar()
        if code in BOARD_DEPARTMENT_CODES:
            raise HTTPException(status_code=403, detail='Chỉ Giám đốc mới được điều chuyển nhân sự vào Ban Giám đốc')


async def ensure_can_change_current(db: AsyncSession, current_user: dict, position_id: Optional[int], department_id: Optional[int]):
    """Giám đốc và thành viên Ban Giám đốc chỉ DIRECTOR mới được thăng/giáng chức hoặc điều chuyển."""
    if 'DIRECTOR' in current_user.get('roles', []):
        return
    if position_id is not None:
        code = (await db.execute(text("SELECT position_code FROM positions WHERE position_id = :id"), {"id": position_id})).scalar()
        if code == 'DIRECTOR':
            raise HTTPException(status_code=403, detail='Chỉ Giám đốc mới được thay đổi chức vụ của Giám đốc')
    if department_id is not None:
        code = (await db.execute(text("SELECT department_code FROM departments WHERE department_id = :id"), {"id": department_id})).scalar()
        if code in BOARD_DEPARTMENT_CODES:
            raise HTTPException(status_code=403, detail='Chỉ Giám đốc mới được điều chuyển nhân sự thuộc Ban Giám đốc')


# ------------------------------------------------------------------ điều kiện đủ để đề xuất

async def evaluate_eligibility(
    db: AsyncSession,
    employee_id: int,
    today: date,
    effective_date: Optional[date] = None,
    lock: bool = False,
    exclude_request_id: Optional[int] = None,
    contract_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Ngữ cảnh + lý do chặn. `blockers` chặn mọi loại; `position_blockers` chỉ chặn thăng/giáng chức."""
    emp = (await db.execute(text("""
        SELECT e.employee_id, e.employee_code, e.full_name, e.employment_status,
               e.position_id, e.department_id, e.store_id,
               p.position_code, p.position_name, d.department_code
        FROM employees e
        LEFT JOIN positions p ON p.position_id = e.position_id
        LEFT JOIN departments d ON d.department_id = e.department_id
        WHERE e.employee_id = :id""" + (" FOR UPDATE OF e" if lock else "")), {"id": employee_id})).mappings().first()
    if not emp:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên")

    status = emp["employment_status"]
    blockers: List[str] = []
    position_blockers: List[str] = []
    min_effective = first_of_next_month(today)

    if status in LEFT_STATUSES:
        blockers.append("Nhân viên đã nghỉ việc")

    leave_end = None
    if status == "ON_LEAVE":
        leave_end = (await db.execute(text("""
            SELECT MAX(l.end_date) FROM leave_requests l JOIN leave_types t USING (leave_type_id)
            WHERE l.employee_id = :id AND t.type_code = 'THAI_SAN'
              AND l.status = 'HR_APPROVED' AND l.end_date >= :today
        """), {"id": employee_id, "today": today})).scalar()
        if leave_end:
            min_effective = max(min_effective, first_of_next_month(leave_end))

    check_date = effective_date or min_effective
    contracts = (await db.execute(text("""
        SELECT c.contract_id, c.contract_number, c.contract_type, c.start_date, c.end_date,
               t.position_id, t.department_id, t.basic_salary, t.insurance_salary
        FROM contracts c
        CROSS JOIN LATERAL public.fn_contract_effective_terms(c.contract_id, :today) t
        WHERE c.employee_id = :id AND c.status = 'ACTIVE' AND c.start_date <= :today
        ORDER BY (c.contract_type = 'PROBATION'), c.start_date DESC, c.contract_id DESC
    """), {"id": employee_id, "today": today})).mappings().all()
    covering = [
        c for c in contracts
        if (contract_id is None or c["contract_id"] == contract_id)
        and (c["end_date"] is None or c["end_date"] >= check_date)
    ]
    if not contracts:
        blockers.append("Nhân viên chưa có hợp đồng lao động đang hiệu lực")
    elif not covering:
        blockers.append("Hợp đồng hiện tại hết hạn trước ngày hiệu lực, cần gia hạn hợp đồng trước")
    contract = dict(covering[0]) if covering else None
    if contract and (status not in ("ACTIVE", "ON_LEAVE") or contract["contract_type"] == "PROBATION"):
        position_blockers.append(
            "Chỉ thăng chức / giáng chức / đổi lương cho nhân viên đã có hợp đồng chính thức. "
            "Nhân viên thử việc chỉ được điều chuyển"
        )

    if (await db.execute(text("""
        SELECT 1 FROM resignation_requests
        WHERE employee_id = :id
          AND (status = 'PENDING'
               OR (status = 'APPROVED'
                   AND COALESCE(approved_last_working_date, requested_last_working_date) >= :today))
        LIMIT 1
    """), {"id": employee_id, "today": today})).scalar():
        blockers.append("Nhân viên đang có đơn thôi việc")

    open_request = (await db.execute(text("""
        SELECT request_id, status, effective_date FROM promotion_requests
        WHERE employee_id = :id
          AND (status IN ('PENDING', 'APPROVED', 'SIGNED')
               OR (status = 'APPLIED' AND appointment_date IS NOT NULL AND effective_date > :today))
          AND (CAST(:skip AS integer) IS NULL OR request_id <> CAST(:skip AS integer))
        ORDER BY (status = 'APPLIED'), effective_date DESC, request_id DESC
        LIMIT 1
    """), {"id": employee_id, "skip": exclude_request_id, "today": today})).mappings().first()
    open_details = None
    if open_request:
        request_id = open_request["request_id"]
        open_details = {"request_id": request_id, "status": open_request["status"]}
        if open_request["status"] == "APPLIED":
            payroll_date = open_request["effective_date"]
            open_details["payroll_effective_date"] = payroll_date
            blockers.append(f"Lương theo đề xuất #{request_id} có hiệu lực từ {payroll_date:%d/%m/%Y}. Có thể lập đề xuất mới từ ngày này.")
        else:
            blockers.append(f"Nhân viên đang có đề xuất #{request_id} ({open_request['status']}) chưa hoàn tất")

    return {
        "employee": dict(emp), "contract": contract, "min_effective_date": min_effective,
        "leave_end": leave_end, "blockers": blockers, "position_blockers": position_blockers,
        "open_request": open_details,
    }


async def describe_eligibility(db: AsyncSession, current_user: dict, employee_id: int,
                               effective_date: Optional[date] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """Dữ liệu cho màn hình đề xuất: điều kiện, hợp đồng hiện hành, khung lương các chức vụ."""
    today = today or local_now().date()
    ctx = await evaluate_eligibility(db, employee_id, today, effective_date or today)
    emp, contract = ctx["employee"], ctx["contract"]
    blockers = list(ctx["blockers"])
    try:
        await ensure_can_change_current(db, current_user, emp["position_id"], emp["department_id"])
    except HTTPException as exc:
        blockers.append(exc.detail)
    if employee_id == current_user.get("employee_id"):
        blockers.append("Không được tự đề xuất cho chính mình")

    catalog = await load_org_catalog(db, current_user, emp["position_id"], emp["department_id"])
    positions, departments = catalog["positions"], catalog["departments"]
    return {
        "employee_id": employee_id,
        "employee_code": emp["employee_code"], "full_name": emp["full_name"],
        "employment_status": emp["employment_status"],
        "position_id": emp["position_id"], "position_name": emp["position_name"],
        "department_id": emp["department_id"], "store_id": emp["store_id"],
        "contract": contract,
        "current_basic_salary": contract["basic_salary"] if contract else None,
        "min_effective_date": ctx["min_effective_date"],
        "min_appointment_date": max(today, ctx["leave_end"] + timedelta(days=1)) if ctx["leave_end"] else today,
        "leave_end": ctx["leave_end"],
        "open_request": ctx["open_request"],
        "can_transfer": not blockers,
        "can_change_position": not blockers and not ctx["position_blockers"],
        "blockers": blockers,
        "position_blockers": ctx["position_blockers"],
        "positions": positions,
        "departments": departments,
        "current_is_store_role": next((p["is_store_role"] for p in positions if p["position_id"] == emp["position_id"]), None),
    }


async def _store_manager_conflict(db: AsyncSession, employee_id: int, store_id: int) -> Optional[str]:
    holder = (await db.execute(text("""
        SELECT s.store_name, s.manager_employee_id, m.full_name AS manager_name, m.employment_status AS manager_status
        FROM stores s LEFT JOIN employees m ON m.employee_id = s.manager_employee_id
        WHERE s.store_id = :sid FOR UPDATE OF s
    """), {"sid": store_id})).mappings().first()
    if (holder and holder["manager_employee_id"] not in (None, employee_id)
            and holder["manager_status"] not in (None, *LEFT_STATUSES)):
        return (f'Cửa hàng "{holder["store_name"]}" đang có cửa hàng trưởng là {holder["manager_name"]}. '
                'Hãy điều chuyển hoặc miễn nhiệm người này trước khi bổ nhiệm.')
    return None


async def load_org_catalog(db: AsyncSession, current_user: dict, current_position_id: Optional[int] = None,
                           current_department_id: Optional[int] = None) -> Dict[str, Any]:
    """Danh mục cho form chọn nhân sự: phòng ban kèm chức vụ thuộc phòng ban (department_positions), chức vụ kèm cờ
    khối cửa hàng và khung lương. Chức vụ Giám đốc / Ban Giám đốc chỉ DIRECTOR được chọn (nhân sự đang giữ vẫn hiện)."""
    positions = [dict(p) for p in (await db.execute(text("""
        SELECT position_id, position_code, position_name, base_salary_min, base_salary_max, is_store_role
        FROM positions WHERE is_active OR position_id = :current_position ORDER BY position_name
    """), {"current_position": current_position_id})).mappings().all()]
    departments = [dict(d) for d in (await db.execute(text("""
        SELECT d.department_id, d.department_code, d.department_name,
               COALESCE(array_agg(dp.position_id) FILTER (WHERE dp.position_id IS NOT NULL), '{}') AS position_ids
        FROM departments d
        LEFT JOIN department_positions dp ON dp.department_id = d.department_id
        WHERE d.is_active IS NOT FALSE OR d.department_id = :current_department
        GROUP BY d.department_id ORDER BY d.department_name
    """), {"current_department": current_department_id})).mappings().all()]
    if "DIRECTOR" not in _roles(current_user):
        positions = [p for p in positions if p["position_code"] != "DIRECTOR" or p["position_id"] == current_position_id]
        departments = [d for d in departments
                       if d["department_code"] not in BOARD_DEPARTMENT_CODES or d["department_id"] == current_department_id]
    allowed_positions = {p["position_id"] for p in positions}
    for d in departments:
        d["position_ids"] = [pid for pid in d["position_ids"] if pid in allowed_positions]
    return {"positions": positions, "departments": departments}


async def validate_org_assignment(
    db: AsyncSession, *, department_id: Optional[int], position_id: int, store_id: Optional[int],
    current_department_id: Optional[int] = None, current_position_id: Optional[int] = None,
    current_store_id: Optional[int] = None,
):
    """Kiểm tra bộ ba (phòng ban, chức vụ, cửa hàng); trả (thông tin chức vụ, cửa hàng đã chuẩn hoá).

    - Chức vụ phải thuộc phòng ban đích. Cặp (phòng ban, chức vụ) hiện tại ngoài danh mục (dữ liệu cũ)
      chỉ bị kiểm tra khi làm đổi phòng ban hoặc chức vụ.
    - Chức vụ khối cửa hàng bắt buộc có cửa hàng (còn hoạt động); chức vụ văn phòng không gắn cửa hàng."""
    position = (await db.execute(text("""
        SELECT position_code, position_name, base_salary_min, base_salary_max, is_store_role, is_active
        FROM positions WHERE position_id = :id
    """), {"id": position_id})).mappings().first()
    if not position:
        raise HTTPException(status_code=404, detail="Không tìm thấy chức vụ được chọn")
    if not position["is_active"] and position_id != current_position_id:
        raise HTTPException(status_code=422, detail=f'Chức vụ "{position["position_name"]}" đã ngừng sử dụng')
    if department_id is not None:
        department = (await db.execute(text("SELECT is_active, department_name FROM departments WHERE department_id = :id"),
                                       {"id": department_id})).mappings().first()
        if department is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy phòng ban được chọn")
        if department["is_active"] is False and department_id != current_department_id:
            raise HTTPException(status_code=422, detail=f'Phòng ban "{department["department_name"]}" đã ngừng sử dụng')

    if (position_id, department_id) != (current_position_id, current_department_id):
        in_catalog = department_id is not None and (await db.execute(text(
            "SELECT 1 FROM department_positions WHERE department_id = :d AND position_id = :p"
        ), {"d": department_id, "p": position_id})).scalar()
        if not in_catalog:
            department_name = (await db.execute(text("SELECT department_name FROM departments WHERE department_id = :d"),
                                                {"d": department_id})).scalar() or "đã chọn"
            raise HTTPException(
                status_code=422,
                detail=f'Chức vụ "{position["position_name"]}" không thuộc phòng ban "{department_name}". '
                       'Hãy chọn phòng ban trước, rồi chọn chức vụ thuộc phòng ban đó'
            )
    if position["is_store_role"]:
        if store_id is None:
            raise HTTPException(status_code=422, detail=f'Chức vụ "{position["position_name"]}" thuộc khối cửa hàng, vui lòng chọn cửa hàng')
    else:
        store_id = None

    if store_id is not None and store_id != current_store_id:
        store_active = (await db.execute(text("SELECT is_active FROM stores WHERE store_id = :id"), {"id": store_id})).scalar_one_or_none()
        if store_active is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy cửa hàng được chọn")
        if not store_active:
            raise HTTPException(status_code=409, detail="Không thể gán nhân viên vào cửa hàng đã ngừng hoạt động")
    return position, store_id


# ------------------------------------------------------------------ tạo đề xuất

async def create_request(db: AsyncSession, current_user: dict, data: dict, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or local_now().date()
    roles = _roles(current_user)
    if not roles & REQUEST_ROLES:
        raise HTTPException(status_code=403, detail="Không có quyền lập đề xuất thăng chức / điều chuyển")
    employee_id = data["employee_id"]
    if employee_id == current_user.get("employee_id"):
        raise HTTPException(status_code=403, detail="Không được tự đề xuất thăng chức / điều chuyển cho chính mình")

    decision_number = (data.get("decision_number") or "").strip()
    reason = (data.get("reason") or "").strip()
    if not decision_number:
        raise HTTPException(status_code=422, detail="Vui lòng nhập số quyết định")
    if len(decision_number) > MAX_DECISION_LEN:
        raise HTTPException(status_code=422, detail=f"Số quyết định tối đa {MAX_DECISION_LEN} ký tự")
    if not reason:
        raise HTTPException(status_code=422, detail="Vui lòng nhập lý do")
    if len(reason) > MAX_REASON_LEN:
        raise HTTPException(status_code=422, detail=f"Lý do tối đa {MAX_REASON_LEN} ký tự")
    appointment_date: Optional[date] = data.get("appointment_date")
    transfer_date: Optional[date] = data.get("transfer_date")
    if appointment_date and transfer_date:
        raise HTTPException(status_code=422, detail="Chỉ chọn một ngày hiệu lực cho đề xuất")
    if appointment_date:
        if appointment_date < today:
            raise HTTPException(status_code=422, detail="Ngày nhận chức phải từ hôm nay trở đi")
        if appointment_date.year == date.max.year and appointment_date.month == 12:
            raise HTTPException(status_code=422, detail="Ngày nhận chức vượt quá phạm vi hỗ trợ")
        effective_date = first_of_next_month(appointment_date)
    elif transfer_date:
        if transfer_date < today:
            raise HTTPException(status_code=422, detail="Ngày điều chuyển phải từ hôm nay trở đi")
        effective_date = transfer_date
    else:
        effective_date = data.get("effective_date")
    if effective_date is None or (not transfer_date and effective_date.day != 1):
        raise HTTPException(status_code=422, detail="Ngày hiệu lực phải là ngày 1 của tháng")

    ctx = await evaluate_eligibility(db, employee_id, today, effective_date, lock=True)
    emp, contract = ctx["employee"], ctx["contract"]
    new_position_id = data["new_position_id"]
    new_department_id = data.get("new_department_id")
    new_store_id = data.get("new_store_id")
    if new_department_id is None:
        new_department_id = emp["department_id"]
    if new_store_id is None:
        new_store_id = emp["store_id"]

    await ensure_can_assign(db, current_user, new_position_id, data.get("new_department_id"))
    await ensure_can_change_current(db, current_user, emp["position_id"], emp["department_id"])

    if appointment_date and ctx["leave_end"] and appointment_date <= ctx["leave_end"]:
        raise HTTPException(status_code=422, detail="Ngày nhận chức phải sau khi kết thúc kỳ nghỉ thai sản")
    if transfer_date and ctx["leave_end"] and transfer_date <= ctx["leave_end"]:
        raise HTTPException(status_code=422, detail="Ngày điều chuyển phải sau khi kết thúc kỳ nghỉ thai sản")
    if not transfer_date and effective_date < ctx["min_effective_date"]:
        raise HTTPException(status_code=422, detail=f"Ngày hiệu lực sớm nhất là {ctx['min_effective_date'].strftime('%d/%m/%Y')}")
    if ctx["blockers"]:
        raise HTTPException(status_code=409, detail="; ".join(ctx["blockers"]))

    new_position, new_store_id = await validate_org_assignment(
        db, department_id=new_department_id, position_id=new_position_id, store_id=new_store_id,
        current_department_id=emp["department_id"], current_position_id=emp["position_id"], current_store_id=emp["store_id"],
    )

    if contract["basic_salary"] is None:
        raise HTTPException(status_code=409, detail="Hợp đồng hiện hành chưa có lương cơ bản")
    old_salary = _money(contract["basic_salary"])
    new_salary =_money(data["new_basic_salary"]) if data.get("new_basic_salary") is not None else old_salary
    if (new_position_id, new_department_id, new_store_id, new_salary) == \
            (emp["position_id"], emp["department_id"], emp["store_id"], old_salary):
        raise HTTPException(status_code=400, detail="Không có thay đổi nào về chức vụ, phòng ban, cửa hàng hoặc lương")

    request_type = classify(emp["position_id"], new_position_id, old_salary, new_salary)
    if appointment_date and request_type != PROMOTION:
        raise HTTPException(status_code=422, detail="Ngày nhận chức riêng chỉ áp dụng cho đề xuất thăng chức")
    if transfer_date and request_type != TRANSFER:
        raise HTTPException(status_code=422, detail="Ngày điều chuyển chỉ áp dụng khi giữ nguyên chức vụ và lương")
    if request_type != TRANSFER and ctx["position_blockers"]:
        raise HTTPException(status_code=409, detail="; ".join(ctx["position_blockers"]))

    attachment_url = (data.get("attachment_url") or "").strip() or None
    if request_type == DEMOTION and not attachment_url:
        raise HTTPException(status_code=422, detail="Giáng chức / giảm lương bắt buộc đính kèm biên bản đồng ý của nhân viên")

    if request_type != TRANSFER:
        message = band_message(new_position, new_salary, "Lương đề xuất")
        if message:
            raise HTTPException(status_code=422, detail=message)
    new_insurance = _money(data["new_insurance_salary"]) if data.get("new_insurance_salary") is not None else None
    if new_insurance is None and new_salary != old_salary:
        new_insurance = new_salary

    if new_position["position_code"] == "STORE_MGR" and (emp["position_code"] != "STORE_MGR" or new_store_id != emp["store_id"]):
        if new_store_id is None:
            raise HTTPException(status_code=400, detail="Cửa hàng trưởng phải thuộc một cửa hàng cụ thể")
        conflict = await _store_manager_conflict(db, employee_id, new_store_id)
        if conflict:
            raise HTTPException(status_code=409, detail=conflict)

    used = (await db.execute(text("""
        SELECT 1 WHERE EXISTS (SELECT 1 FROM position_histories WHERE lower(decision_number) = lower(:d))
                    OR EXISTS (SELECT 1 FROM promotion_requests WHERE lower(decision_number) = lower(:d)
                               AND status NOT IN ('REJECTED', 'CANCELLED'))
    """), {"d": decision_number})).scalar()
    if used:
        raise HTTPException(status_code=409, detail=f'Số quyết định "{decision_number}" đã được sử dụng')

    try:
        async with db.begin_nested():
            request_id = (await db.execute(text("""
                INSERT INTO promotion_requests (
                    employee_id, contract_id, request_type,
                    old_position_id, new_position_id, old_department_id, new_department_id,
                    old_store_id, new_store_id, old_basic_salary, new_basic_salary, new_insurance_salary,
                    effective_date, appointment_date, decision_number, reason, attachment_url, requested_by
                ) VALUES (
                    :employee_id, :contract_id, :request_type,
                    :old_position_id, :new_position_id, :old_department_id, :new_department_id,
                    :old_store_id, :new_store_id, :old_salary, :new_salary, :new_insurance,
                    :effective_date, :appointment_date, :decision_number, :reason, :attachment_url, :user_id
                ) RETURNING request_id
            """), {
                "employee_id": employee_id, "contract_id": contract["contract_id"], "request_type": request_type,
                "old_position_id": emp["position_id"], "new_position_id": new_position_id,
                "old_department_id": emp["department_id"], "new_department_id": new_department_id,
                "old_store_id": emp["store_id"], "new_store_id": new_store_id,
                "old_salary": old_salary, "new_salary": new_salary, "new_insurance": new_insurance,
                "effective_date": effective_date, "appointment_date": appointment_date,
                "decision_number": decision_number, "reason": reason,
                "attachment_url": attachment_url, "user_id": current_user.get("user_id"),
            })).scalar_one()
    except DBAPIError as exc:
        raise HTTPException(status_code=409, detail=f"Không thể tạo đề xuất: {_first_line(exc)}")

    auto_approve = request_type == TRANSFER or "DIRECTOR" in roles
    amendment = None
    if auto_approve:
        req = await _load_request(db, request_id, lock=True)
        amendment = await _approve(db, req, current_user, today)
    await db.commit()
    await record_audit_log(
        db=db, user_id=current_user.get("user_id"), action="PROMOTION_REQUESTED",
        entity_name="promotion_request", entity_id=str(request_id),
        new_values={"employee_id": employee_id, "request_type": request_type,
                    "effective_date": str(effective_date), "appointment_date": appointment_date.isoformat() if appointment_date else None,
                    "decision_number": decision_number,
                    "new_position_id": new_position_id, "new_basic_salary": str(new_salary),
                    "auto_approved": auto_approve},
    )
    return {"request_id": request_id, "request_type": request_type,
            "status": "APPROVED" if auto_approve else "PENDING",
            "auto_approved": auto_approve, "amendment": amendment}


# ------------------------------------------------------------------ truy vấn / duyệt / từ chối / huỷ

async def _load_request(db: AsyncSession, request_id: int, lock: bool = False) -> Dict[str, Any]:
    row = (await db.execute(text(
        "SELECT * FROM promotion_requests WHERE request_id = :id" + (" FOR UPDATE" if lock else "")
    ), {"id": request_id})).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy đề xuất")
    return dict(row)


async def _next_amendment_number(db: AsyncSession, year: int) -> str:
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext('contract_amendment_number'))"))
    seq = (await db.execute(text("""
        SELECT COALESCE(MAX(NULLIF(SUBSTRING(amendment_number FROM 'PL-[0-9]{4}-([0-9]+)'), '')::integer), 0) + 1
        FROM contract_amendments WHERE amendment_number LIKE :pattern
    """), {"pattern": f"PL-{year}-%"})).scalar()
    return f"PL-{year}-{seq:04d}"


async def _approve(db: AsyncSession, req: Dict[str, Any], user: dict, today: date) -> Dict[str, Any]:
    """Kiểm tra lại điều kiện, lập phụ lục DRAFT và chuyển đề xuất sang APPROVED."""
    appointment_date = req.get("appointment_date")
    if req["request_type"] == PROMOTION and today > (appointment_date or req["effective_date"]):
        raise HTTPException(status_code=409, detail="Đã qua ngày nhận chức, hãy huỷ và lập đề xuất mới")
    if not in_effective_window(req["effective_date"], today):
        raise HTTPException(status_code=409, detail="Đã quá tháng hiệu lực của đề xuất, hãy huỷ và lập đề xuất mới")
    ctx = await evaluate_eligibility(db, req["employee_id"], today, req["effective_date"],
                                     lock=True, exclude_request_id=req["request_id"],
                                     contract_id=req["contract_id"] if appointment_date else None)
    problems = list(ctx["blockers"])
    if appointment_date and ctx["leave_end"] and appointment_date <= ctx["leave_end"]:
        problems.append("Ngày nhận chức phải sau khi kết thúc kỳ nghỉ thai sản")
    if req["request_type"] != TRANSFER:
        problems += ctx["position_blockers"]
    if problems:
        raise HTTPException(status_code=409, detail="; ".join(problems))
    if req["request_type"] != TRANSFER:
        # Khung lương có thể đã đổi từ lúc lập đề xuất
        await ensure_salary_in_band(db, req["new_position_id"], req["new_basic_salary"], "Lương đề xuất")

    changed_pos = req["new_position_id"] != req["old_position_id"]
    changed_dept = req["new_department_id"] != req["old_department_id"]
    changed_store = req["new_store_id"] != req["old_store_id"]
    changed_salary = _money(req["new_basic_salary"]) != _money(req["old_basic_salary"])
    number = await _next_amendment_number(db, req["effective_date"].year)
    try:
        async with db.begin_nested():
            amendment_id = (await db.execute(text("""
                INSERT INTO contract_amendments (
                    amendment_number, contract_id, promotion_request_id,
                    position_id, department_id, store_id, basic_salary, insurance_salary,
                    effective_date, status, created_by
                ) VALUES (
                    :number, :contract_id, :request_id,
                    :position_id, :department_id, :store_id, :basic_salary, :insurance_salary,
                    :effective_date, 'DRAFT', :user_id
                ) RETURNING amendment_id
            """), {
                "number": number, "contract_id": req["contract_id"], "request_id": req["request_id"],
                "position_id": req["new_position_id"] if changed_pos else None,
                "department_id": req["new_department_id"] if changed_dept else None,
                "store_id": req["new_store_id"] if changed_store else None,
                "basic_salary": req["new_basic_salary"] if changed_salary else None,
                "insurance_salary": (req["new_insurance_salary"] or req["new_basic_salary"]) if changed_salary else None,
                "effective_date": req["effective_date"], "user_id": user.get("user_id"),
            })).scalar_one()
    except DBAPIError as exc:
        raise HTTPException(status_code=409, detail=f"Không thể lập phụ lục hợp đồng: {_first_line(exc)}")

    await db.execute(text("""
        UPDATE promotion_requests SET status = 'APPROVED', reviewed_by = :uid, reviewed_at = now()
        WHERE request_id = :id
    """), {"uid": user.get("user_id"), "id": req["request_id"]})
    return {"amendment_id": amendment_id, "amendment_number": number}


async def approve_request(db: AsyncSession, current_user: dict, request_id: int, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or local_now().date()
    if "DIRECTOR" not in _roles(current_user):
        raise HTTPException(status_code=403, detail="Chỉ Giám đốc mới được duyệt thăng chức / giáng chức")
    req = await _load_request(db, request_id, lock=True)
    if req["status"] != "PENDING":
        raise HTTPException(status_code=409, detail=f"Đề xuất đang ở trạng thái {req['status']}, không thể duyệt")
    if req["employee_id"] == current_user.get("employee_id"):
        raise HTTPException(status_code=403, detail="Không được tự duyệt đề xuất của chính mình")
    amendment = await _approve(db, req, current_user, today)
    await db.commit()
    await record_audit_log(
        db=db, user_id=current_user.get("user_id"), action="PROMOTION_APPROVED",
        entity_name="promotion_request", entity_id=str(request_id), new_values=amendment,
    )
    return {"request_id": request_id, "status": "APPROVED", "amendment": amendment}


async def reject_request(db: AsyncSession, current_user: dict, request_id: int, reason: str) -> Dict[str, Any]:
    if "DIRECTOR" not in _roles(current_user):
        raise HTTPException(status_code=403, detail="Chỉ Giám đốc mới được từ chối đề xuất")
    reason = (reason or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="Vui lòng nhập lý do từ chối")
    req = await _load_request(db, request_id, lock=True)
    if req["status"] != "PENDING":
        raise HTTPException(status_code=409, detail=f"Đề xuất đang ở trạng thái {req['status']}, không thể từ chối")
    await db.execute(text("""
        UPDATE promotion_requests
        SET status = 'REJECTED', rejection_reason = :reason, reviewed_by = :uid, reviewed_at = now()
        WHERE request_id = :id
    """), {"reason": reason, "uid": current_user.get("user_id"), "id": request_id})
    await db.commit()
    await record_audit_log(
        db=db, user_id=current_user.get("user_id"), action="PROMOTION_REJECTED",
        entity_name="promotion_request", entity_id=str(request_id), new_values={"rejection_reason": reason},
    )
    return {"request_id": request_id, "status": "REJECTED"}


async def cancel_request(db: AsyncSession, current_user: dict, request_id: int, reason: Optional[str] = None) -> Dict[str, Any]:
    """Huỷ khi còn PENDING / APPROVED (phụ lục nháp bị huỷ theo). SIGNED trở đi không huỷ được."""
    roles = _roles(current_user)
    if not roles & REQUEST_ROLES:
        raise HTTPException(status_code=403, detail="Không có quyền huỷ đề xuất")
    req = await _load_request(db, request_id, lock=True)
    if "DIRECTOR" not in roles and req["requested_by"] != current_user.get("user_id"):
        raise HTTPException(status_code=403, detail="Chỉ người lập đề xuất hoặc Giám đốc mới được huỷ")
    if req["status"] not in ("PENDING", "APPROVED"):
        raise HTTPException(status_code=409, detail=f"Đề xuất đang ở trạng thái {req['status']}, không thể huỷ")
    reason = (reason or "").strip() or "Người lập đề xuất huỷ"
    await _cancel_request(db, request_id, reason, current_user.get("user_id"))
    return {"request_id": request_id, "status": "CANCELLED"}


async def _cancel_request(db: AsyncSession, request_id: int, reason: str, actor_user_id: Optional[int]) -> None:
    await db.execute(text("""
        UPDATE contract_amendments SET status = 'CANCELLED'
        WHERE promotion_request_id = :id AND status = 'DRAFT'
    """), {"id": request_id})
    await db.execute(text("""
        UPDATE promotion_requests SET status = 'CANCELLED', cancel_reason = :reason WHERE request_id = :id
    """), {"reason": reason, "id": request_id})
    await db.commit()
    await record_audit_log(
        db=db, user_id=actor_user_id, action="PROMOTION_CANCELLED",
        entity_name="promotion_request", entity_id=str(request_id), new_values={"cancel_reason": reason},
    )


# ------------------------------------------------------------------ phụ lục: tải bản ký + kích hoạt

async def set_amendment_file(db: AsyncSession, current_user: dict, amendment_id: int, file_url: str) -> None:
    if not _roles(current_user) & REQUEST_ROLES:
        raise HTTPException(status_code=403, detail="Không có quyền tải phụ lục")
    status = (await db.execute(text(
        "SELECT status FROM contract_amendments WHERE amendment_id = :id FOR UPDATE"
    ), {"id": amendment_id})).scalar()
    if status is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy phụ lục")
    if status != "DRAFT":
        raise HTTPException(status_code=409, detail="Chỉ tải bản ký lên phụ lục đang ở trạng thái DRAFT")
    await db.execute(text("UPDATE contract_amendments SET file_url = :url WHERE amendment_id = :id"),
                     {"url": file_url, "id": amendment_id})
    await db.commit()
    await record_audit_log(
        db=db, user_id=current_user.get("user_id"), action="CONTRACT_AMENDMENT_FILE_UPLOADED",
        entity_name="contract_amendment", entity_id=str(amendment_id), new_values={"file_url": file_url},
    )


async def activate_amendment(db: AsyncSession, current_user: dict, amendment_id: int,
                             signed_date: Optional[date] = None, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or local_now().date()
    if not _roles(current_user) & REQUEST_ROLES:
        raise HTTPException(status_code=403, detail="Không có quyền kích hoạt phụ lục")
    req = (await db.execute(text("""
        SELECT r.* FROM promotion_requests r
        JOIN contract_amendments a ON a.promotion_request_id = r.request_id
        WHERE a.amendment_id = :id FOR UPDATE OF r
    """), {"id": amendment_id})).mappings().first()
    am = (await db.execute(text("""
        SELECT a.amendment_id, a.amendment_number, a.status, a.file_url, a.effective_date,
               a.promotion_request_id, r.status AS request_status, r.employee_id
        FROM contract_amendments a
        LEFT JOIN promotion_requests r ON r.request_id = a.promotion_request_id
        WHERE a.amendment_id = :id FOR UPDATE OF a
    """), {"id": amendment_id})).mappings().first()
    if not am:
        raise HTTPException(status_code=404, detail="Không tìm thấy phụ lục")
    if req is None:
        raise HTTPException(status_code=409, detail="Phụ lục không gắn với đề xuất nào")
    if am["status"] != "DRAFT":
        raise HTTPException(status_code=409, detail=f"Phụ lục đang ở trạng thái {am['status']}, không thể kích hoạt")
    if am["request_status"] != "APPROVED":
        raise HTTPException(status_code=409, detail="Đề xuất chưa được duyệt hoặc đã bị huỷ")
    if am["employee_id"] == current_user.get("employee_id"):
        raise HTTPException(status_code=403, detail="Không được tự kích hoạt phụ lục của chính mình")
    if not am["file_url"]:
        raise HTTPException(status_code=422, detail="Cần tải lên bản phụ lục đã ký trước khi kích hoạt")
    if not in_effective_window(am["effective_date"], today):
        raise HTTPException(status_code=409, detail="Đã quá tháng hiệu lực của phụ lục, hãy huỷ đề xuất và lập mới")
    signed_date = signed_date or today
    if signed_date > today:
        raise HTTPException(status_code=422, detail="Ngày ký không được ở tương lai")

    appointment_date = req.get("appointment_date")
    if req["request_type"] == PROMOTION and today > (appointment_date or req["effective_date"]):
        raise HTTPException(status_code=409, detail="Đã qua ngày nhận chức, hãy huỷ và lập đề xuất mới")
    ctx = await evaluate_eligibility(db, am["employee_id"], today, am["effective_date"],
                                     lock=True, exclude_request_id=am["promotion_request_id"],
                                     contract_id=req["contract_id"] if appointment_date else None)
    problems = list(ctx["blockers"])
    if appointment_date and ctx["leave_end"] and appointment_date <= ctx["leave_end"]:
        problems.append("Ngày nhận chức phải sau khi kết thúc kỳ nghỉ thai sản")
    if req["request_type"] != TRANSFER:
        problems += ctx["position_blockers"]
    if problems:
        raise HTTPException(status_code=409, detail="; ".join(problems))
    if req["request_type"] != TRANSFER:
        await ensure_salary_in_band(db, req["new_position_id"], req["new_basic_salary"], "Lương trong phụ lục")

    try:
        async with db.begin_nested():
            await db.execute(text("""
                UPDATE contract_amendments
                SET status = 'ACTIVE', signed_date = :signed, activated_by = :uid, activated_at = now()
                WHERE amendment_id = :id
            """), {"signed": signed_date, "uid": current_user.get("user_id"), "id": amendment_id})
    except DBAPIError as exc:
        raise HTTPException(status_code=409, detail=f"Không thể kích hoạt phụ lục: {_first_line(exc)}")
    await db.execute(text("UPDATE promotion_requests SET status = 'SIGNED' WHERE request_id = :id"),
                     {"id": am["promotion_request_id"]})
    await db.commit()
    await record_audit_log(
        db=db, user_id=current_user.get("user_id"), action="CONTRACT_AMENDMENT_ACTIVATED",
        entity_name="contract_amendment", entity_id=str(amendment_id),
        new_values={"amendment_number": am["amendment_number"], "effective_date": str(am["effective_date"]),
                    "promotion_request_id": am["promotion_request_id"]},
    )
    applied = None
    if (appointment_date or am["effective_date"]) <= today:
        applied = await apply_request(db, am["promotion_request_id"], today, current_user.get("user_id"))
    return {"amendment_id": amendment_id, "status": "ACTIVE", "applied": applied}


# ------------------------------------------------------------------ áp dụng vào hồ sơ nhân viên

# Role do chức vụ tự cấp / gỡ khi đổi chức vụ. ADMIN và DIRECTOR không tự cấp: tài khoản quản trị là tài khoản kỹ thuật
# riêng, còn ghế Giám đốc chỉ gán có chủ đích (vẫn ghi trong role mặc định của chức vụ để tham chiếu).
AUTO_ROLE_CODES = ("EMPLOYEE", "STORE_MANAGER", "HR_MANAGER")


async def _auto_role(db: AsyncSession, position_id: Optional[int]) -> Optional[str]:
    if position_id is None:
        return None
    code = (await db.execute(text("""
        SELECT r.role_code FROM positions p JOIN roles r ON r.role_id = p.default_role_id WHERE p.position_id = :id
    """), {"id": position_id})).scalar()
    return code if code in AUTO_ROLE_CODES else None


async def _sync_roles(db: AsyncSession, employee_id: int, old_position_id: Optional[int],
                      new_position_id: Optional[int]) -> Dict[str, Optional[str]]:
    """Khi đổi chức vụ: gỡ role mặc định của chức vụ cũ, thêm role mặc định của chức vụ mới; không đụng role khác."""
    result: Dict[str, Optional[str]] = {"role_added": None, "role_removed": None}
    if old_position_id == new_position_id:
        return result
    user_id = (await db.execute(text("SELECT user_id FROM users WHERE employee_id = :id"), {"id": employee_id})).scalar()
    if not user_id:
        return result
    old_role, new_role = await _auto_role(db, old_position_id), await _auto_role(db, new_position_id)
    if old_role and old_role != new_role:
        removed = await db.execute(text("""
            DELETE FROM user_roles ur USING roles r
            WHERE ur.role_id = r.role_id AND ur.user_id = :uid AND r.role_code = :code
        """), {"uid": user_id, "code": old_role})
        if removed.rowcount:
            result["role_removed"] = old_role
    if new_role:
        added = await db.execute(text("""
            INSERT INTO user_roles (user_id, role_id) SELECT :uid, role_id FROM roles WHERE role_code = :code
            ON CONFLICT DO NOTHING
        """), {"uid": user_id, "code": new_role})
        if added.rowcount:
            result["role_added"] = new_role
        if new_role != "EMPLOYEE":
            # Role quản lý đã bao hàm quyền nhân viên nên bỏ role EMPLOYEE
            await db.execute(text("""
                DELETE FROM user_roles ur USING roles r
                WHERE ur.role_id = r.role_id AND ur.user_id = :uid AND r.role_code = 'EMPLOYEE'
            """), {"uid": user_id})
    await db.execute(text("""
        INSERT INTO user_roles (user_id, role_id)
        SELECT :uid, role_id FROM roles
        WHERE role_code = 'EMPLOYEE' AND NOT EXISTS (SELECT 1 FROM user_roles WHERE user_id = :uid)
    """), {"uid": user_id})
    return result


async def _sync_store_manager_and_roles(db: AsyncSession, employee_id: int, old_position_id: Optional[int],
                                        new_pos_code: Optional[str], new_position_id: Optional[int],
                                        target_store_id: Optional[int]):
    """Đồng bộ stores.manager_employee_id (chức vụ STORE_MGR) và role theo role mặc định của chức vụ.
    Trả (danh sách cửa hàng bị bỏ người quản lý, thay đổi role)."""
    cleared = (await db.execute(text(
        "UPDATE stores SET manager_employee_id = NULL WHERE manager_employee_id = :id RETURNING store_id"
    ), {"id": employee_id})).scalars().all()
    if new_pos_code == "STORE_MGR":
        await db.execute(text("UPDATE stores SET manager_employee_id = :id WHERE store_id = :sid"),
                         {"id": employee_id, "sid": target_store_id})
    role_change = await _sync_roles(db, employee_id, old_position_id, new_position_id)
    return list(cleared), role_change


async def apply_request(db: AsyncSession, request_id: int, today: Optional[date] = None,
                        actor_user_id: Optional[int] = None) -> Dict[str, Any]:
    """Áp dụng đề xuất SIGNED đã tới ngày hiệu lực vào hồ sơ nhân viên (một transaction)."""
    today = today or local_now().date()
    req = await _load_request(db, request_id, lock=True)
    if req["status"] != "SIGNED":
        return {"request_id": request_id, "applied": False, "reason": f"trạng thái {req['status']}"}
    application_date = req.get("appointment_date") or req["effective_date"]
    if application_date > today:
        return {"request_id": request_id, "applied": False, "reason": "chưa tới ngày hiệu lực"}

    emp = (await db.execute(text("""
        SELECT e.employee_id, e.employment_status, e.position_id, e.department_id, e.store_id, p.position_code AS old_pos_code
        FROM employees e LEFT JOIN positions p ON p.position_id = e.position_id
        WHERE e.employee_id = :id FOR UPDATE OF e
    """), {"id": req["employee_id"]})).mappings().first()
    if not emp or emp["employment_status"] in LEFT_STATUSES:
        reason = "Nhân viên đã nghỉ việc trước ngày áp dụng"
        await db.execute(text("""
            UPDATE promotion_requests SET status = 'CANCELLED', cancel_reason = :reason WHERE request_id = :id
        """), {"reason": reason, "id": request_id})
        await db.commit()
        await record_audit_log(db=db, user_id=actor_user_id, action="PROMOTION_CANCELLED",
                               entity_name="promotion_request", entity_id=str(request_id),
                               new_values={"cancel_reason": reason})
        return {"request_id": request_id, "applied": False, "reason": reason}

    new_pos_code = (await db.execute(text("SELECT position_code FROM positions WHERE position_id = :id"),
                                     {"id": req["new_position_id"]})).scalar()
    if new_pos_code == "STORE_MGR" and (emp["old_pos_code"] != "STORE_MGR" or req["new_store_id"] != emp["store_id"]):
        conflict = await _store_manager_conflict(db, req["employee_id"], req["new_store_id"])
        if conflict:
            logger.warning(f"[PROMOTION] Chưa áp dụng đề xuất #{request_id}: {conflict}")
            return {"request_id": request_id, "applied": False, "reason": conflict}

    await db.execute(text("""
        INSERT INTO position_histories (
            employee_id, old_position_id, new_position_id, old_store_id, new_store_id,
            old_department_id, new_department_id, decision_number, effective_date, reason, promotion_request_id
        ) VALUES (
            :employee_id, :old_pos, :new_pos, :old_store, :new_store,
            :old_dept, :new_dept, :decision, :effective_date, :reason, :request_id
        )
    """), {
        "employee_id": req["employee_id"], "old_pos": emp["position_id"], "new_pos": req["new_position_id"],
        "old_store": emp["store_id"], "new_store": req["new_store_id"],
        "old_dept": emp["department_id"], "new_dept": req["new_department_id"],
        "decision": req["decision_number"], "effective_date": application_date,
        "reason": req["reason"], "request_id": request_id,
    })
    await db.execute(text("""
        UPDATE employees
        SET position_id = :pos, store_id = :store, department_id = :dept, updated_at = CURRENT_TIMESTAMP
        WHERE employee_id = :id
    """), {"id": req["employee_id"], "pos": req["new_position_id"], "store": req["new_store_id"],
           "dept": req["new_department_id"]})
    from app.core.employee_transfers import sync_transfer_schedules
    await sync_transfer_schedules(db, req["employee_id"], emp["store_id"], req["new_store_id"])
    cleared, role_change = await _sync_store_manager_and_roles(
        db, req["employee_id"], emp["position_id"], new_pos_code, req["new_position_id"], req["new_store_id"])
    await db.execute(text("""
        UPDATE promotion_requests SET status = 'APPLIED', applied_at = now() WHERE request_id = :id
    """), {"id": request_id})
    await db.commit()
    await record_audit_log(
        db=db, user_id=actor_user_id, action=AUDIT_ACTION_BY_TYPE[req["request_type"]],
        entity_name="employee", entity_id=str(req["employee_id"]),
        old_values={"position_id": emp["position_id"], "department_id": emp["department_id"], "store_id": emp["store_id"]},
        new_values={"position_id": req["new_position_id"], "department_id": req["new_department_id"],
                    "store_id": req["new_store_id"], "decision_number": req["decision_number"],
                    "promotion_request_id": request_id, "effective_date": str(application_date),
                    "payroll_effective_date": str(req["effective_date"]),
                    "store_manager_cleared_store_ids": cleared,
                    "store_manager_assigned_store_id": req["new_store_id"] if new_pos_code == "STORE_MGR" else None,
                    **role_change},
    )
    return {"request_id": request_id, "applied": True, "request_type": req["request_type"]}


async def apply_due_requests(db: AsyncSession, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Huỷ đề xuất thăng chức quá hạn và áp dụng đề xuất đã ký tới ngày hiệu lực."""
    today = today or local_now().date()
    expired = (await db.execute(text("""
        SELECT request_id FROM promotion_requests
        WHERE request_type = 'PROMOTION' AND status IN ('PENDING', 'APPROVED')
          AND COALESCE(appointment_date, effective_date) < :today
        ORDER BY request_id
    """), {"today": today})).scalars().all()
    for request_id in expired:
        try:
            req = await _load_request(db, request_id, lock=True)
            deadline = req["appointment_date"] or req["effective_date"]
            if req["status"] in ("PENDING", "APPROVED") and deadline < today:
                pending = "chưa được duyệt" if req["status"] == "PENDING" else "chưa kích hoạt phụ lục đã ký"
                await _cancel_request(db, request_id, f"Tự hủy: đã qua ngày nhận chức {deadline:%d/%m/%Y} và {pending}.", None)
        except Exception:
            await db.rollback()
            logger.exception("[PROMOTION] Lỗi tự hủy đề xuất #%s", request_id)

    ids = (await db.execute(text("""
        SELECT request_id FROM promotion_requests
        WHERE status = 'SIGNED' AND COALESCE(appointment_date, effective_date) <= :today
        ORDER BY COALESCE(appointment_date, effective_date), request_id
    """), {"today": today})).scalars().all()
    results = []
    for request_id in ids:
        try:
            results.append(await apply_request(db, request_id, today))
        except Exception as exc:
            await db.rollback()
            logger.exception(f"[PROMOTION] Lỗi áp dụng đề xuất #{request_id}")
            results.append({"request_id": request_id, "applied": False, "error": str(exc)})
    return results
