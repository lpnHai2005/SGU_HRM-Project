from datetime import date
from typing import Literal, Optional, List, Union
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from app.core.database import get_db
from app.api.deps import get_current_user, require_roles
from app.core.promotion_service import (
    ensure_can_assign as _ensure_can_assign, load_org_catalog, validate_org_assignment, _store_manager_conflict,
)
from app.core.contract_service import ContractService
from app.schemas.schemas import (
    EmployeeCreate, EmployeeUpdate, EmployeeOut
)

router = APIRouter()

# (trường, tên hiển thị) bắt buộc khi thêm nhân viên mới; khớp các cột NOT NULL của bảng employees
NEW_EMPLOYEE_REQUIRED_FIELDS = (
    ("last_name", "họ"), ("first_name", "tên"), ("dob", "ngày sinh"), ("identity_card", "số CCCD"),
    ("phone", "số điện thoại"), ("company_email", "email công ty"), ("current_address", "địa chỉ hiện tại"),
    ("education_level_id", "trình độ"), ("join_date", "ngày vào làm"),
    ("department_id", "phòng ban"), ("position_id", "chức vụ"),
)

# ===================== Tìm kiếm nâng cao =====================
# Client gửi danh sách điều kiện [{join, not, field, op, value, value2}] dạng JSON.
# Tên trường và phép toán chỉ lấy từ whitelist dưới đây; giá trị luôn đi qua bind param.

def _address_part(column: str, from_end: int) -> str:
    """Phần thứ from_end tính từ cuối của địa chỉ 'số nhà đường, phường/xã, tỉnh/thành phố'."""
    parts = f"string_to_array({column}, ',')"
    return f"trim(({parts})[cardinality({parts}) - {from_end - 1}])"


ACTIVE_CONTRACT_SALARY = (
    "(SELECT c.basic_salary FROM contracts c WHERE c.employee_id = e.employee_id "
    "AND c.status = 'ACTIVE' ORDER BY c.start_date DESC LIMIT 1)"
)

# key -> (biểu thức SQL, kiểu, nhạy cảm)
SEARCH_FIELDS = {
    "name": (("e.full_name",), "text", False),
    "code": (("e.employee_code",), "text", False),
    "phone": (("e.phone",), "text", False),
    "email": (("e.personal_email", "e.company_email"), "text", False),
    "address": (("e.permanent_address", "e.current_address"), "text", False),
    "current_province": ((_address_part("e.current_address", 1),), "province", False),
    "current_ward": ((_address_part("e.current_address", 2),), "text", False),
    "permanent_province": ((_address_part("e.permanent_address", 1),), "province", False),
    "permanent_ward": ((_address_part("e.permanent_address", 2),), "text", False),
    "identity_card": (("e.identity_card",), "text", False),
    "department": (("d.department_name",), "text", False),
    "department_code": (("d.department_code",), "select", False),
    "position_code": (("pos.position_code",), "select", False),
    "employment_status": (("e.employment_status",), "select", False),
    "bank_name": (("e.bank_name",), "text", False),
    "tax_code": (("e.tax_code",), "text", True),
    "insurance_code": (("e.insurance_code",), "text", True),
    "bank_account": (("e.bank_account_number",), "text", True),
    "base_salary": ((ACTIVE_CONTRACT_SALARY,), "number", False),
    "age": (("date_part('year', age(current_date, e.dob))",), "number", False),
    "join_date": (("e.join_date",), "date", False),
}
SEARCH_OPS = {
    "text": {"contains", "eq", "neq", "starts"},
    "select": {"eq", "neq"},
    "province": {"eq", "neq", "in"},
    "number": {"eq", "neq", "gt", "gte", "lt", "lte", "between"},
    "date": {"eq", "neq", "gt", "gte", "lt", "lte", "between"},
}
COMPARE_SQL = {"eq": "=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
SENSITIVE_SEARCH_ROLES = {"HR_MANAGER", "DIRECTOR"}
MAX_SEARCH_CONDITIONS = 10
PROFILE_DETAIL_COLUMNS = """,
               e.identity_issued_date, e.identity_issued_place, e.tax_code, e.insurance_code, e.resignation_date,
               COALESCE((SELECT u.avatar_url FROM users u WHERE u.employee_id = e.employee_id LIMIT 1), e.avatar) AS avatar"""


def profile_detail_columns(user_roles) -> str:
    return PROFILE_DETAIL_COLUMNS if SENSITIVE_SEARCH_ROLES & set(user_roles) else ""


class SearchCondition(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    join: Literal["AND", "OR"] = "AND"
    negate: bool = Field(False, alias="not")
    field: str
    op: str
    value: Union[str, float, int, List[str]]  # danh sách chỉ dùng cho op "in"
    value2: Optional[Union[str, float, int]] = None


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _parse_value(raw, kind: str):
    if kind == "number":
        number = float(raw)
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError("số không hợp lệ")
        return number
    if kind == "date":
        return date.fromisoformat(str(raw))
    text_value = str(raw).strip()
    if not text_value or len(text_value) > 100:
        raise ValueError("giá trị chữ phải dài 1-100 ký tự")
    return text_value


def _condition_sql(cond: SearchCondition, index: int, params: dict, can_see_sensitive: bool) -> str:
    if cond.field not in SEARCH_FIELDS:
        raise HTTPException(status_code=422, detail=f"Trường tìm kiếm không hợp lệ: {cond.field}")
    columns, kind, sensitive = SEARCH_FIELDS[cond.field]
    if sensitive and not can_see_sensitive:
        raise HTTPException(status_code=403, detail="Bạn không có quyền tìm kiếm theo trường này.")
    if cond.op not in SEARCH_OPS[kind]:
        raise HTTPException(status_code=422, detail=f"Phép toán '{cond.op}' không áp dụng cho trường {cond.field}")
    try:
        if cond.op == "in":
            # "thuộc một trong": 1-34 giá trị (34 tỉnh/thành)
            if not isinstance(cond.value, list) or not 1 <= len(cond.value) <= 34:
                raise ValueError("cần 1-34 giá trị")
            value = [_parse_value(item, kind) for item in cond.value]
        elif isinstance(cond.value, list):
            raise ValueError("chỉ phép 'thuộc một trong' nhận danh sách")
        else:
            value = _parse_value(cond.value, kind)
        value2 = _parse_value(cond.value2, kind) if cond.op == "between" else None
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail=f"Giá trị không hợp lệ cho trường {cond.field}")
    if value2 is not None and value2 < value:
        raise HTTPException(status_code=422, detail=f"Khoảng giá trị của {cond.field} bị ngược")

    p = f"c{index}"
    if cond.op == "in":
        names = [f"{p}_{i}" for i in range(len(value))]
        params.update({name: _like_escape(item) for name, item in zip(names, value)})
        expr = " OR ".join(
            f"extensions.unaccent({col}) ILIKE extensions.unaccent(:{name})" for col in columns for name in names
        )
    elif kind in ("text", "province"):
        patterns = {"contains": f"%{_like_escape(value)}%", "starts": f"{_like_escape(value)}%"}
        params[p] = patterns.get(cond.op, _like_escape(value))
        # Không dấu, không phân biệt hoa thường; eq/neq so khớp nguyên chuỗi
        expr = " OR ".join(f"extensions.unaccent({col}) ILIKE extensions.unaccent(:{p})" for col in columns)
    elif cond.op == "between":
        params[p], params[f"{p}b"] = value, value2
        expr = f"{columns[0]} BETWEEN :{p} AND :{p}b"
    else:
        params[p] = value
        expr = f"{columns[0]} {COMPARE_SQL['eq' if cond.op == 'neq' else cond.op]} :{p}"
    # COALESCE để NULL được coi là "không khớp", nhờ vậy NOT / ≠ vẫn trả về bản ghi thiếu dữ liệu
    sql = f"COALESCE(({expr}), FALSE)"
    if cond.op == "neq":
        sql = f"NOT {sql}"
    return f"NOT {sql}" if cond.negate else sql


def build_advanced_search(raw_conditions: str, user_roles, params: dict) -> str:
    """Trả về biểu thức SQL đã bọc ngoặc; SQL tự tính AND trước OR."""
    try:
        conditions = TypeAdapter(List[SearchCondition]).validate_json(raw_conditions)
    except ValidationError:
        raise HTTPException(status_code=422, detail="Điều kiện tìm kiếm nâng cao không hợp lệ")
    if len(conditions) > MAX_SEARCH_CONDITIONS:
        raise HTTPException(status_code=422, detail=f"Tối đa {MAX_SEARCH_CONDITIONS} điều kiện")
    can_see_sensitive = bool(SENSITIVE_SEARCH_ROLES & set(user_roles))
    parts = []
    for index, cond in enumerate(conditions):
        sql = _condition_sql(cond, index, params, can_see_sensitive)
        parts.append(sql if index == 0 else f"{cond.join} {sql}")
    return "(" + " ".join(parts) + ")" if parts else ""


def _unaccent_match(columns, param: str) -> str:
    """So khớp không dấu, không phân biệt hoa thường (cần extension unaccent)."""
    return "(" + " OR ".join(
        f"extensions.unaccent({col}) ILIKE extensions.unaccent(:{param})" for col in columns
    ) + ")"


EMPLOYEE_LIST_FROM = """
        FROM employees e
        LEFT JOIN stores s ON e.store_id = s.store_id
        JOIN departments d ON e.department_id = d.department_id
        JOIN positions pos ON e.position_id = pos.position_id
        JOIN education_levels edu ON e.education_level_id = edu.education_level_id
"""


def _employee_list_scope(current_user, store_id, department_id, employment_status, search, conditions, position_id=None):
    # Kiểm tra quyền: DIRECTOR, HR_MANAGER, STORE_MANAGER được phép xem danh sách nhân sự
    user_roles = current_user.get("roles", [])
    if not any(role in user_roles for role in ["DIRECTOR", "HR_MANAGER", "STORE_MANAGER"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn không có quyền truy cập trang quản lý nhân sự."
        )

    # Store Manager chỉ xem nhân viên chi nhánh mình phụ trách
    if "STORE_MANAGER" in user_roles and "HR_MANAGER" not in user_roles and "DIRECTOR" not in user_roles:
        store_id = current_user.get("store_id")
        if not store_id:
            raise HTTPException(403, "Tài khoản chưa được gán cửa hàng.")

    where = " WHERE 1=1"
    params = {}
    if store_id:
        where += " AND e.store_id = :store_id"
        params["store_id"] = store_id
    if department_id:
        where += " AND e.department_id = :department_id"
        params["department_id"] = department_id
    if employment_status:
        where += " AND e.employment_status = :status"
        params["status"] = employment_status
    if search:
        where += " AND " + _unaccent_match(("e.full_name", "e.employee_code", "e.phone"), "search")
        params["search"] = f"%{search}%"
    if conditions:
        # Bọc ngoặc rồi AND với bộ lọc/phạm vi ở trên để OR không vượt được giới hạn cửa hàng
        advanced_sql = build_advanced_search(conditions, user_roles, params)
        if advanced_sql:
            where += " AND " + advanced_sql

    if position_id:
        where += " AND e.position_id = :position_id"
        params["position_id"] = position_id
    return where, params, user_roles


def _employee_list_select(user_roles):
    return f"""
        SELECT e.employee_id, e.employee_code, e.first_name, e.last_name, e.full_name,
               e.gender, e.dob, e.identity_card, e.phone, e.personal_email, e.company_email,
               e.permanent_address, e.current_address, e.store_id, e.department_id,
               e.position_id, e.education_level_id, e.join_date, e.employment_status,
               e.bank_account_number, e.bank_name, e.created_at,
               s.store_name, d.department_name, pos.position_name, edu.level_name as education_level_name{profile_detail_columns(user_roles)}
    """


@router.get("", response_model=List[EmployeeOut], summary="Danh sách nhân sự chuỗi TechZone")
async def list_employees(
    store_id: Optional[int] = Query(None, description="Lọc theo chi nhánh cửa hàng"),
    department_id: Optional[int] = Query(None, description="Lọc theo phòng ban"),
    status: Optional[str] = Query(None, description="Lọc theo trạng thái"),
    search: Optional[str] = Query(None, description="Tìm theo họ tên, mã NV, SĐT"),
    conditions: Optional[str] = Query(None, description="Tìm nâng cao: JSON [{join, not, field, op, value, value2}]"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    where, params, user_roles = _employee_list_scope(
        current_user, store_id, department_id, status, search, conditions
    )
    query = _employee_list_select(user_roles) + EMPLOYEE_LIST_FROM + where
    result = await db.execute(text(query + " ORDER BY e.employee_id ASC"), params)
    return result.mappings().all()


@router.get("/metadata/page", summary="Danh sách nhân sự có phân trang")
async def list_employee_page(
    store_id: Optional[int] = None,
    department_id: Optional[int] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    conditions: Optional[str] = None,
    position_id: Optional[int] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    where, params, user_roles = _employee_list_scope(
        current_user, store_id, department_id, status, search, conditions, position_id
    )
    query = f"""
        WITH matching AS MATERIALIZED (
            SELECT e.employee_id {EMPLOYEE_LIST_FROM} {where}
        ), page_info AS (
            SELECT count(*) AS total,
                   LEAST(:page, GREATEST(1, (count(*) + :page_size - 1) / :page_size)) AS page
            FROM matching
        ), page_ids AS (
            SELECT employee_id FROM matching ORDER BY employee_id
            LIMIT :page_size OFFSET (SELECT (page - 1) * :page_size FROM page_info)
        )
        SELECT page_info.total, page_info.page, employee.*
        FROM page_info LEFT JOIN (
            {_employee_list_select(user_roles)}
            {EMPLOYEE_LIST_FROM}
            JOIN page_ids ON page_ids.employee_id = e.employee_id
        ) employee ON TRUE
        ORDER BY employee.employee_id
    """
    rows = (await db.execute(text(query), {**params, "page": page, "page_size": page_size})).mappings().all()
    return {
        "data": [EmployeeOut.model_validate(dict(row)) for row in rows if row["employee_id"] is not None],
        "total": rows[0]["total"],
        "page": rows[0]["page"],
    }


@router.get("/metadata/options", summary="Danh sách rút gọn cho bộ chọn nhân viên")
async def list_employee_options(
    store_id: Optional[int] = None,
    status: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    where, params, _ = _employee_list_scope(current_user, store_id, None, status, None, None)
    query = """
        SELECT e.employee_id, e.employee_code, e.first_name, e.last_name, e.full_name,
               e.store_id, s.store_name, e.department_id, d.department_name,
               e.position_id, pos.position_name, e.employment_status
    """ + EMPLOYEE_LIST_FROM + where + " ORDER BY e.employee_id ASC"
    rows = (await db.execute(text(query), params)).mappings().all()
    return [dict(row) for row in rows]


@router.get("/metadata/lookups", summary="Danh mục tham chiếu (phòng ban, cửa hàng, chức vụ, học vấn)")
async def get_lookups(db: AsyncSession = Depends(get_db)):
    rows = await db.execute(text("""
        SELECT
            ARRAY(SELECT row_to_json(d) FROM (
                SELECT department_id, department_code, department_name FROM departments WHERE is_active = TRUE
            ) d) AS departments,
            ARRAY(SELECT row_to_json(s) FROM (
                SELECT store_id, store_code, store_name, district, city FROM stores WHERE is_active = TRUE
            ) s) AS stores,
            ARRAY(SELECT row_to_json(p) FROM (
                SELECT position_id, position_code, position_name, position_allowance FROM positions
            ) p) AS positions,
            ARRAY(SELECT row_to_json(e) FROM (
                SELECT education_level_id, level_code, level_name FROM education_levels
            ) e) AS education_levels,
            ARRAY(SELECT row_to_json(ws) FROM (
                SELECT shift_id, shift_code, shift_name, start_time, end_time, work_hours
                FROM work_shifts WHERE is_active = TRUE
            ) ws) AS work_shifts
    """))
    return dict(rows.mappings().one())

@router.get("/metadata/org-catalog", summary="Danh mục phòng ban - chức vụ - khung lương cho form nhân sự")
async def get_org_catalog(
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db),
):
    return await load_org_catalog(db, current_user)

# ===================================================================================
# ===================================================================================
# Xem hợp đồng của nhân viên (read-only)
# Đã chuyển sang module /contracts riêng. Endpoint này chỉ để backward compat.
# ===================================================================================

@router.get("/contracts", summary="[DEPRECATED] Danh sách hợp đồng - chuyển sang /contracts")
async def list_contracts_deprecated(
    employee_id: Optional[int] = Query(None, description="Lọc theo nhân viên"),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """DEPRECATED: Sử dụng GET /contracts thay thế"""
    q = """
        SELECT c.contract_id, c.contract_number, c.employee_id, c.contract_type,
               c.start_date, c.end_date, c.status, c.basic_salary,
               e.full_name as employee_name, e.employee_code
        FROM contracts c
        JOIN employees e ON c.employee_id = e.employee_id
        WHERE 1=1
    """
    params = {}
    roles = current_user.get("roles", [])
    if not any(role in roles for role in ("HR_MANAGER", "DIRECTOR")):
        if "STORE_MANAGER" in roles:
            if not current_user.get("store_id"):
                raise HTTPException(status_code=403, detail="Tài khoản chưa được gán cửa hàng")
            q += " AND e.store_id = :assigned_store_id"
            params["assigned_store_id"] = current_user["store_id"]
        else:
            if not current_user.get("employee_id"):
                raise HTTPException(status_code=403, detail="Tài khoản chưa liên kết nhân viên")
            q += " AND c.employee_id = :self_employee_id"
            params["self_employee_id"] = current_user["employee_id"]
    if employee_id:
        q += " AND c.employee_id = :emp_id"
        params["emp_id"] = employee_id
    q += " ORDER BY c.contract_id DESC"
    res = await db.execute(text(q), params)
    return res.mappings().all()


@router.get("/{employee_id}/contracts", summary="Xem danh sách hợp đồng của nhân sự")
async def get_employee_contracts(
    employee_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Xem lịch sử / danh sách hợp đồng của nhân viên (read-only) với phân quyền RBAC:
    - HR_MANAGER/DIRECTOR: Xem đầy đủ
    - STORE_MANAGER: Chỉ xem nhân viên thuộc store mình
    - EMPLOYEE: Chỉ xem của chính mình
    """
    from app.api.v1.endpoints.contracts import get_employee_contract_history
    return await get_employee_contract_history(employee_id, current_user, db)

@router.get("/{employee_id}/work-history", summary="Xem lịch sử công tác của nhân viên")
async def get_employee_work_history(
    employee_id: int,
    include_departure: bool = False,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    where, params, user_roles = _employee_list_scope(current_user, None, None, None, None, None)
    params.update(employee_id=employee_id, show_decision=bool(SENSITIVE_SEARCH_ROLES.intersection(user_roles)))
    query = text(f"""
        SELECT h.history_id, h.effective_date, r.request_type,
               CASE WHEN :show_decision THEN h.decision_number END AS decision_number,
               CASE WHEN :show_decision THEN h.reason END AS reason,
               CASE WHEN :show_decision THEN h.promotion_request_id END AS promotion_request_id,
               h.old_position_id IS DISTINCT FROM h.new_position_id AS position_changed,
               h.old_department_id IS DISTINCT FROM h.new_department_id AS department_changed,
               h.old_store_id IS DISTINCT FROM h.new_store_id AS store_changed,
               op.position_name AS old_position_name, np.position_name AS new_position_name,
               od.department_name AS old_department_name, nd.department_name AS new_department_name,
               os.store_name AS old_store_name, ns.store_name AS new_store_name
        FROM employees e
        LEFT JOIN position_histories h ON h.employee_id = e.employee_id
        LEFT JOIN promotion_requests r ON r.request_id = h.promotion_request_id
        LEFT JOIN positions op ON op.position_id = h.old_position_id
        LEFT JOIN positions np ON np.position_id = h.new_position_id
        LEFT JOIN departments od ON od.department_id = h.old_department_id
        LEFT JOIN departments nd ON nd.department_id = h.new_department_id
        LEFT JOIN stores os ON os.store_id = h.old_store_id
        LEFT JOIN stores ns ON ns.store_id = h.new_store_id
        {where} AND e.employee_id = :employee_id
        ORDER BY h.effective_date DESC, h.history_id DESC
    """)
    rows = (await db.execute(query, params)).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên trong phạm vi quản lý")
    entries = [dict(row) for row in rows if row["history_id"] is not None]
    if not include_departure:
        return entries

    departure_query = text(f"""
        SELECT e.employment_status AS status,
               CASE WHEN :show_decision THEN e.resignation_date END AS date,
               CASE WHEN :show_decision THEN CASE e.employment_status
                   WHEN 'RESIGNED' THEN (
                       SELECT rr.resignation_id FROM resignation_requests rr
                       WHERE rr.employee_id = e.employee_id AND rr.status = 'APPROVED'
                         AND COALESCE(rr.approved_last_working_date, rr.requested_last_working_date) = e.resignation_date
                       ORDER BY rr.submitted_date DESC, rr.resignation_id DESC
                       LIMIT 1
                   )
                   WHEN 'TERMINATED' THEN (
                       SELECT c.contract_id FROM contracts c
                       WHERE c.employee_id = e.employee_id AND c.status = 'TERMINATED'
                         AND (e.resignation_date IS NULL OR COALESCE(c.termination_date, c.end_date) = e.resignation_date)
                       ORDER BY COALESCE(c.termination_date, c.end_date) DESC NULLS LAST, c.contract_id DESC
                       LIMIT 1
                   )
               END END AS reference_id
        FROM employees e
        {where} AND e.employee_id = :employee_id AND e.employment_status IN ('RESIGNED', 'TERMINATED')
    """)
    departure = (await db.execute(departure_query, params)).mappings().one_or_none()
    return {"entries": entries, "departure": dict(departure) if departure is not None else None}


@router.get("/{employee_id}", response_model=EmployeeOut, summary="Xem chi tiết 1 nhân sự")
async def get_employee(
    employee_id: int,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    query = text(f"""
        SELECT e.employee_id, e.employee_code, e.first_name, e.last_name, e.full_name,
               e.gender, e.dob, e.identity_card, e.phone, e.personal_email, e.company_email,
               e.permanent_address, e.current_address, e.store_id, e.department_id,
               e.position_id, e.education_level_id, e.join_date, e.employment_status,
               e.bank_account_number, e.bank_name, e.created_at,
               s.store_name, d.department_name, pos.position_name, edu.level_name as education_level_name{profile_detail_columns(current_user.get('roles', []))}
        FROM employees e
        LEFT JOIN stores s ON e.store_id = s.store_id
        JOIN departments d ON e.department_id = d.department_id
        JOIN positions pos ON e.position_id = pos.position_id
        JOIN education_levels edu ON e.education_level_id = edu.education_level_id
        WHERE e.employee_id = :employee_id;
    """)
    res = await db.execute(query, {"employee_id": employee_id})
    emp = res.mappings().first()
    if not emp:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên")
    roles = set(current_user.get('roles', []))
    if not roles & {'HR_MANAGER', 'DIRECTOR'} and employee_id != current_user.get('employee_id'):
        if 'STORE_MANAGER' not in roles or not current_user.get('store_id') or emp['store_id'] != current_user['store_id']:
            raise HTTPException(403, 'Không được xem hồ sơ ngoài phạm vi quản lý')
    return emp

@router.post("", response_model=EmployeeOut, summary="Thêm nhân sự mới (Rubric III.3.1.1)")
async def create_employee(
    emp: EmployeeCreate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    # Các cột bắt buộc trong DB: báo rõ trường còn thiếu thay vì để DB trả lỗi 500
    missing = [label for field, label in NEW_EMPLOYEE_REQUIRED_FIELDS if not getattr(emp, field, None)]
    if missing:
        raise HTTPException(status_code=422, detail="Vui lòng nhập: " + ", ".join(missing))
    await _ensure_can_assign(db, current_user, emp.position_id, emp.department_id)
    position, emp.store_id = await validate_org_assignment(
        db, department_id=emp.department_id, position_id=emp.position_id, store_id=emp.store_id,
    )
    # Lương hợp đồng đầu tiên: mặc định mức tối thiểu của khung lương và phải nằm trong khung
    low, high = position["base_salary_min"], position["base_salary_max"]
    if emp.basic_salary is None:
        emp.basic_salary = float(low) if low is not None else 8000000.0
    if (low is not None and emp.basic_salary < low) or (high is not None and emp.basic_salary > high):
        raise HTTPException(
            status_code=422,
            detail=f'Lương cơ bản phải nằm trong khung lương của chức vụ "{position["position_name"]}" '
                   f'({int(low or 0):,} - {int(high or 0):,})'.replace(",", ".")
        )
    if position["position_code"] == "STORE_MGR":
        conflict = await _store_manager_conflict(db, 0, emp.store_id)
        if conflict:
            raise HTTPException(status_code=409, detail=conflict)
    # Tự sinh mã nhân viên TZ-xxx nếu chưa nhập
    if not emp.employee_code:
        max_id = (await db.execute(text("SELECT COALESCE(MAX(employee_id), 0) FROM employees"))).scalar() or 0
        emp.employee_code = f"TZ-{(max_id + 1):03d}"

    # Kiểm tra trùng mã NV, CCCD, phone, email
    check_query = text("""
        SELECT employee_id FROM employees 
        WHERE employee_code = :code OR identity_card = :id_card OR phone = :phone OR company_email = :email
    """)
    res = await db.execute(check_query, {
        "code": emp.employee_code, "id_card": emp.identity_card, "phone": emp.phone, "email": emp.company_email
    })
    if res.first():
        raise HTTPException(status_code=400, detail="Mã nhân viên, CCCD, số điện thoại hoặc email công ty đã tồn tại")

    insert_query = text("""
        INSERT INTO employees (
            employee_code, first_name, last_name, gender, dob, identity_card,
            phone, personal_email, company_email, permanent_address, current_address,
            store_id, department_id, position_id, education_level_id, join_date,
            employment_status, bank_account_number, bank_name
        ) VALUES (
            :employee_code, :first_name, :last_name, :gender, :dob, :identity_card,
            :phone, :personal_email, :company_email, :permanent_address, :current_address,
            :store_id, :department_id, :position_id, :education_level_id, :join_date,
            :employment_status, :bank_account_number, :bank_name
        ) RETURNING employee_id;
    """)
    emp_data = emp.model_dump()
    basic_salary = emp_data.pop("basic_salary")
    emp_res = await db.execute(insert_query, emp_data)
    new_id = emp_res.scalar()
    if position["position_code"] == "STORE_MGR":
        await db.execute(text("UPDATE stores SET manager_employee_id = :id WHERE store_id = :sid"),
                         {"id": new_id, "sid": emp.store_id})

    # Tự động tạo hợp đồng lao động ban đầu (status = DRAFT để HR review)
    contract_num = f"HDLD-{emp.employee_code}-2026"
    await db.execute(text("""
        INSERT INTO contracts (
            contract_number, employee_id, contract_type, start_date, end_date,
            basic_salary, insurance_salary, signed_date, status
        ) VALUES (
            :c_num, :emp_id, 'FIXED_1_YEAR', :start_date, :end_date,
            :b_sal, :b_sal, :start_date, 'DRAFT'
        )
    """), {
        "c_num": contract_num, "emp_id": new_id,
        "start_date": emp.join_date,
        "end_date": ContractService.fixed_term_end_date(emp.join_date, 1) if emp.join_date else None,
        "b_sal": basic_salary
    })

    await db.commit()
    return await get_employee(new_id, current_user, db)

@router.put("/{employee_id}", response_model=EmployeeOut, summary="Cập nhật hồ sơ nhân sự (Week 2.1)")
async def update_employee(
    employee_id: int,
    emp: EmployeeUpdate,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    await get_employee(employee_id, current_user, db)
    current_status = (await db.execute(text('SELECT employment_status FROM employees WHERE employee_id=:id FOR UPDATE'), {'id': employee_id})).scalar_one()
    update_fields = []
    params = {"id": employee_id}
    data = emp.model_dump(exclude_unset=True)
    new_status = data.get('employment_status')
    if new_status and new_status != current_status and {new_status, current_status} & {'RESIGNED', 'TERMINATED'}:
        raise HTTPException(
            status_code=409,
            detail='Thôi việc / tái tuyển dụng phải đi qua quy trình nghỉ việc hoặc gia hạn hợp đồng, không sửa trực tiếp'
        )

    # Note: Thay đổi lương cơ bản của nhân viên nên được thực hiện qua:
    # 1. Tạo hợp đồng mới (renew) - Giữ nguyên lịch sử
    # 2. Tạo phụ lục hợp đồng - Sắp triển khai
    # Không tự động cập nhật basic_salary của hợp đồng ACTIVE trực tiếp
    # để đảm bảo tính lịch sử của hợp đồng lao động.
    data.pop("basic_salary", None)

    for k, v in data.items():
        if k in ["employee_id", "full_name"]:
            continue
        update_fields.append(f"{k} = :{k}")
        params[k] = v

    if update_fields:
        update_fields.append("updated_at = CURRENT_TIMESTAMP")
        q = f"UPDATE employees SET {', '.join(update_fields)} WHERE employee_id = :id"
        await db.execute(text(q), params)
        await db.commit()

    return await get_employee(employee_id, current_user, db)

@router.delete("/{employee_id}", summary="Thôi việc nhân viên (Week 2.1)")
async def delete_employee(
    employee_id: int,
    current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"])),
    db: AsyncSession = Depends(get_db)
):
    await db.execute(text("""
        UPDATE employees
        SET employment_status = 'RESIGNED', resignation_date = CURRENT_DATE, updated_at = CURRENT_TIMESTAMP
        WHERE employee_id = :id
    """), {"id": employee_id})
    # Terminate all ACTIVE contracts with proper audit fields
    user_id = current_user.get("user_id")
    await db.execute(text("""
        UPDATE contracts
        SET status = 'TERMINATED',
            termination_date = CURRENT_DATE,
            termination_reason = 'Nhân viên thôi việc (RESIGNED)',
            terminated_by = :user_id,
            updated_at = CURRENT_TIMESTAMP
        WHERE employee_id = :id AND status = 'ACTIVE'
    """), {"id": employee_id, "user_id": user_id})
    await db.execute(text("""
        UPDATE users
        SET is_active = FALSE, updated_at = CURRENT_TIMESTAMP
        WHERE employee_id = :id
    """), {"id": employee_id})
    await db.commit()
    return {"message": "Nhân viên đã được cập nhật trạng thái thôi việc (RESIGNED)."}

PROMOTION_MOVED_DETAIL = (
    "Thăng chức / điều chuyển phải đi qua quy trình đề xuất có duyệt: "
    "POST /api/v1/promotions (xem docs/specs/TECHZONE_PROMOTION_WORKFLOW.md)"
)


@router.post("/promotions", status_code=410, summary="[Đã bỏ] Thăng chức trực tiếp, dùng /promotions")
async def promotions_endpoint_removed(current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"]))):
    raise HTTPException(status_code=410, detail=PROMOTION_MOVED_DETAIL)


@router.post("/{employee_id}/promote", status_code=410, summary="[Đã bỏ] Thăng chức trực tiếp, dùng /promotions")
async def promote_employee_removed(employee_id: int, current_user: dict = Depends(require_roles(["HR_MANAGER", "DIRECTOR"]))):
    raise HTTPException(status_code=410, detail=PROMOTION_MOVED_DETAIL)
