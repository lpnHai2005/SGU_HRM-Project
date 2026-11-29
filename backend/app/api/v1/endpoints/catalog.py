"""Danh mục chức vụ: khung lương từng chức vụ và chức vụ thuộc từng phòng ban (department_positions).

Khung lương quyết định mức lương được phép khi tuyển người, thăng chức, đề xuất lương; chức vụ thuộc phòng ban
quyết định lựa chọn ở form nhân sự; role mặc định của chức vụ được cấp khi thăng chức. Mọi thay đổi ghi nhật ký
kiểm toán kèm giá trị cũ / mới.
HR và Giám đốc sửa khung lương và chức vụ theo phòng ban; chỉ DIRECTOR thêm / đổi chức vụ, phòng ban và role mặc định.
Chức vụ Giám đốc và Ban Giám đốc chỉ DIRECTOR được sửa.
"""
import re
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import record_audit_log, require_roles
from app.core.attendance import local_now
from app.core.database import get_db
from app.core.promotion_service import AUTO_ROLE_CODES, BOARD_DEPARTMENT_CODES

router = APIRouter()

HR_OR_DIRECTOR = ["HR_MANAGER", "DIRECTOR"]
DIRECTOR_ONLY = ["DIRECTOR"]
CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,29}$")
# Chức vụ hệ thống: role mặc định và trạng thái gắn với logic hệ thống nên không sửa qua trang này
PROTECTED_POSITION_CODES = ("DIRECTOR", "ADMIN_SYS", "STORE_MGR")
MAX_AMOUNT = Decimal("1000000000000")
BOARD_POSITION_CODES = ("DIRECTOR",)
WORKING_STATUSES = ("ACTIVE", "PROBATION", "ON_LEAVE")


class SalaryBandUpdate(BaseModel):
    base_salary_min: Decimal = Field(..., ge=0, le=MAX_AMOUNT)
    base_salary_max: Decimal = Field(..., ge=0, le=MAX_AMOUNT)

    @model_validator(mode="after")
    def min_not_above_max(self):
        if self.base_salary_min > self.base_salary_max:
            raise ValueError("Lương tối thiểu không được lớn hơn lương tối đa")
        return self


class DepartmentPositionsUpdate(BaseModel):
    position_ids: List[int] = Field(default_factory=list)


def _clean_code(value: str) -> str:
    value = (value or "").strip().upper()
    if not CODE_PATTERN.match(value):
        raise ValueError("Mã chỉ gồm chữ in hoa, số, dấu gạch dưới; bắt đầu bằng chữ, dài 2-30 ký tự")
    return value


def _clean_name(value: str) -> str:
    value = " ".join((value or "").split())
    if not 2 <= len(value) <= 100:
        raise ValueError("Tên dài 2-100 ký tự")
    return value


class PositionCreate(BaseModel):
    position_code: str
    position_name: str
    is_store_role: bool
    base_salary_min: Decimal = Field(..., ge=0, le=MAX_AMOUNT)
    base_salary_max: Decimal = Field(..., ge=0, le=MAX_AMOUNT)
    default_role_code: str = "EMPLOYEE"
    department_ids: List[int] = Field(default_factory=list)

    _code = field_validator("position_code")(lambda cls, v: _clean_code(v))
    _name = field_validator("position_name")(lambda cls, v: _clean_name(v))

    @model_validator(mode="after")
    def valid(self):
        if self.base_salary_min > self.base_salary_max:
            raise ValueError("Lương tối thiểu không được lớn hơn lương tối đa")
        if self.default_role_code not in AUTO_ROLE_CODES:
            raise ValueError("Role mặc định chỉ được chọn: " + ", ".join(AUTO_ROLE_CODES))
        return self


class PositionUpdate(BaseModel):
    position_name: Optional[str] = None
    default_role_code: Optional[str] = None
    is_active: Optional[bool] = None

    @model_validator(mode="after")
    def valid(self):
        if self.position_name is not None:
            self.position_name = _clean_name(self.position_name)
        if self.default_role_code is not None and self.default_role_code not in AUTO_ROLE_CODES:
            raise ValueError("Role mặc định chỉ được chọn: " + ", ".join(AUTO_ROLE_CODES))
        return self


class DepartmentCreate(BaseModel):
    department_code: str
    department_name: str
    position_ids: List[int] = Field(default_factory=list)

    _code = field_validator("department_code")(lambda cls, v: _clean_code(v))
    _name = field_validator("department_name")(lambda cls, v: _clean_name(v))


class DepartmentUpdate(BaseModel):
    department_name: Optional[str] = None
    is_active: Optional[bool] = None

    @model_validator(mode="after")
    def valid(self):
        if self.department_name is not None:
            self.department_name = _clean_name(self.department_name)
        return self


def _is_director(user: dict) -> bool:
    return "DIRECTOR" in user.get("roles", [])


async def _position_rows(db: AsyncSession, today: date, position_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Chức vụ kèm số nhân viên đang giữ và số nhân viên có lương hợp đồng hiện hành nằm ngoài khung."""
    rows = (await db.execute(text("""
        SELECT p.position_id, p.position_code, p.position_name, p.base_salary_min, p.base_salary_max,
               p.position_allowance, p.is_store_role, p.is_active, dr.role_code AS default_role_code,
               (SELECT count(*) FROM employees e
                  JOIN users u ON u.employee_id = e.employee_id
                 WHERE e.position_id = p.position_id AND e.employment_status = ANY(:working)
                   AND dr.role_code IN ('STORE_MANAGER', 'HR_MANAGER')
                   AND NOT EXISTS (SELECT 1 FROM user_roles ur JOIN roles r ON r.role_id = ur.role_id
                                    WHERE ur.user_id = u.user_id AND r.role_code = dr.role_code)) AS role_mismatch_count,
               (SELECT count(*) FROM employees e
                 WHERE e.position_id = p.position_id AND e.employment_status = ANY(:working)) AS employee_count,
               (SELECT count(*) FROM employees e
                  JOIN contracts c ON c.employee_id = e.employee_id AND c.status = 'ACTIVE'
                       AND c.start_date <= :today AND (c.end_date IS NULL OR c.end_date >= :today)
                  CROSS JOIN LATERAL public.fn_contract_effective_terms(c.contract_id, :today) t
                 WHERE e.position_id = p.position_id AND e.employment_status = ANY(:working)
                   AND t.basic_salary IS NOT NULL
                   AND ((p.base_salary_min IS NOT NULL AND t.basic_salary < p.base_salary_min)
                        OR (p.base_salary_max IS NOT NULL AND t.basic_salary > p.base_salary_max))) AS out_of_band_count
        FROM positions p JOIN roles dr ON dr.role_id = p.default_role_id
        WHERE (CAST(:pid AS integer) IS NULL OR p.position_id = CAST(:pid AS integer))
        ORDER BY p.is_active DESC, p.position_name
    """), {"working": list(WORKING_STATUSES), "today": today, "pid": position_id})).mappings().all()
    return [dict(r) for r in rows]


async def _department_rows(db: AsyncSession, department_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Phòng ban kèm chức vụ thuộc phòng ban và số nhân viên đang giữ từng cặp (để cảnh báo khi gỡ)."""
    rows = (await db.execute(text("""
        SELECT d.department_id, d.department_code, d.department_name, COALESCE(d.is_active, TRUE) AS is_active,
               COALESCE(array_agg(dp.position_id ORDER BY dp.position_id) FILTER (WHERE dp.position_id IS NOT NULL), '{}') AS position_ids,
               (SELECT count(*) FROM employees e WHERE e.department_id = d.department_id
                   AND e.employment_status = ANY(:working)) AS employee_count
        FROM departments d
        LEFT JOIN department_positions dp ON dp.department_id = d.department_id
        WHERE (CAST(:did AS integer) IS NULL OR d.department_id = CAST(:did AS integer))
        GROUP BY d.department_id ORDER BY COALESCE(d.is_active, TRUE) DESC, d.department_name
    """), {"did": department_id, "working": list(WORKING_STATUSES)})).mappings().all()
    holders = (await db.execute(text("""
        SELECT department_id, position_id, count(*) AS n FROM employees
        WHERE department_id IS NOT NULL AND position_id IS NOT NULL AND employment_status = ANY(:working)
        GROUP BY department_id, position_id
    """), {"working": list(WORKING_STATUSES)})).mappings().all()
    by_department: Dict[int, Dict[int, int]] = {}
    for h in holders:
        by_department.setdefault(h["department_id"], {})[h["position_id"]] = h["n"]
    result = []
    for r in rows:
        item = dict(r)
        item["holder_counts"] = {str(pid): n for pid, n in by_department.get(r["department_id"], {}).items()}
        result.append(item)
    return result


@router.get("/positions", summary="Chức vụ kèm khung lương, số nhân viên và số nhân viên ngoài khung")
async def list_positions(
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    return await _position_rows(db, local_now().date())


@router.put("/positions/{position_id}/salary-band", summary="Cập nhật khung lương của chức vụ")
async def update_salary_band(
    position_id: int,
    body: SalaryBandUpdate,
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    old = (await db.execute(text("""
        SELECT position_code, position_name, base_salary_min, base_salary_max FROM positions
        WHERE position_id = :id FOR UPDATE
    """), {"id": position_id})).mappings().first()
    if not old:
        raise HTTPException(status_code=404, detail="Không tìm thấy chức vụ")
    if old["position_code"] in BOARD_POSITION_CODES and not _is_director(current_user):
        raise HTTPException(status_code=403, detail="Chỉ Giám đốc mới được sửa khung lương chức vụ Giám đốc")
    await db.execute(text("""
        UPDATE positions SET base_salary_min = :lo, base_salary_max = :hi WHERE position_id = :id
    """), {"lo": body.base_salary_min, "hi": body.base_salary_max, "id": position_id})
    await db.commit()
    await record_audit_log(
        db=db, user_id=current_user.get("user_id"), action="POSITION_SALARY_BAND_UPDATED",
        entity_name="position", entity_id=str(position_id),
        old_values={"base_salary_min": str(old["base_salary_min"]), "base_salary_max": str(old["base_salary_max"])},
        new_values={"position_name": old["position_name"], "base_salary_min": str(body.base_salary_min),
                    "base_salary_max": str(body.base_salary_max)},
    )
    return (await _position_rows(db, local_now().date(), position_id))[0]


@router.get("/departments", summary="Phòng ban kèm chức vụ thuộc phòng ban")
async def list_departments(
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    return await _department_rows(db)


@router.put("/departments/{department_id}/positions", summary="Cập nhật chức vụ thuộc phòng ban")
async def update_department_positions(
    department_id: int,
    body: DepartmentPositionsUpdate,
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    department = (await db.execute(text("""
        SELECT department_code, department_name FROM departments WHERE department_id = :id FOR UPDATE
    """), {"id": department_id})).mappings().first()
    if not department:
        raise HTTPException(status_code=404, detail="Không tìm thấy phòng ban")
    wanted = sorted(set(body.position_ids))
    found = {r["position_id"]: r["position_code"] for r in (await db.execute(
        text("SELECT position_id, position_code FROM positions WHERE position_id = ANY(:ids)"), {"ids": wanted}
    )).mappings().all()}
    missing = [pid for pid in wanted if pid not in found]
    if missing:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy chức vụ: {', '.join(map(str, missing))}")

    current = {r[0] for r in (await db.execute(
        text("SELECT position_id FROM department_positions WHERE department_id = :id"), {"id": department_id}
    )).all()}
    added, removed = sorted(set(wanted) - current), sorted(current - set(wanted))
    if added:
        inactive = [r["position_name"] for r in (await db.execute(text(
            "SELECT position_name FROM positions WHERE position_id = ANY(:ids) AND NOT is_active"), {"ids": added})).mappings().all()]
        if inactive:
            raise HTTPException(status_code=422, detail=f"Chức vụ đã ngừng sử dụng, không thể gán vào phòng ban: {', '.join(inactive)}")
    board_change = department["department_code"] in BOARD_DEPARTMENT_CODES
    if not board_change and (added or removed):
        codes = {found[pid] for pid in added} | {r["position_code"] for r in (await db.execute(
            text("SELECT position_code FROM positions WHERE position_id = ANY(:ids)"), {"ids": removed or [0]})).mappings().all()}
        board_change = bool(codes & set(BOARD_POSITION_CODES))
    if board_change and not _is_director(current_user):
        raise HTTPException(status_code=403, detail="Chỉ Giám đốc mới được sửa chức vụ của Ban Giám đốc / chức vụ Giám đốc")

    if removed:
        await db.execute(text("DELETE FROM department_positions WHERE department_id = :d AND position_id = ANY(:ids)"),
                         {"d": department_id, "ids": removed})
    for position_id in added:
        await db.execute(text("""
            INSERT INTO department_positions (department_id, position_id) VALUES (:d, :p) ON CONFLICT DO NOTHING
        """), {"d": department_id, "p": position_id})
    still_held = [dict(r) for r in (await db.execute(text("""
        SELECT position_id, count(*) AS employee_count FROM employees
        WHERE department_id = :d AND position_id = ANY(:ids) AND employment_status = ANY(:working)
        GROUP BY position_id
    """), {"d": department_id, "ids": removed or [0], "working": list(WORKING_STATUSES)})).mappings().all()]
    await db.commit()
    if added or removed:
        await record_audit_log(
            db=db, user_id=current_user.get("user_id"), action="DEPARTMENT_POSITIONS_UPDATED",
            entity_name="department", entity_id=str(department_id),
            old_values={"position_ids": sorted(current)},
            new_values={"department_name": department["department_name"], "position_ids": wanted,
                        "added": added, "removed": removed},
        )
    result = (await _department_rows(db, department_id))[0]
    # Nhân viên đang giữ cặp vừa gỡ vẫn giữ nguyên hồ sơ; chỉ khi đổi phòng ban / chức vụ mới bị kiểm tra
    result["removed_still_held"] = still_held
    return result


@router.get("/roles", summary="Role có thể chọn làm role mặc định của chức vụ")
async def list_assignable_roles(
    current_user: dict = Depends(require_roles(HR_OR_DIRECTOR)),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(text("""
        SELECT role_code, role_name, description FROM roles WHERE role_code = ANY(:codes)
        ORDER BY array_position(CAST(:codes AS text[]), role_code::text)
    """), {"codes": list(AUTO_ROLE_CODES)})).mappings().all()
    return [dict(r) for r in rows]


async def _role_id(db: AsyncSession, role_code: str) -> int:
    role_id = (await db.execute(text("SELECT role_id FROM roles WHERE role_code = :c"), {"c": role_code})).scalar()
    if role_id is None:
        raise HTTPException(status_code=500, detail=f"Hệ thống chưa có role {role_code}")
    return role_id


@router.post("/positions", status_code=201, summary="Thêm chức vụ mới (Giám đốc)")
async def create_position(
    body: PositionCreate,
    current_user: dict = Depends(require_roles(DIRECTOR_ONLY)),
    db: AsyncSession = Depends(get_db),
):
    if (await db.execute(text("SELECT 1 FROM positions WHERE position_code = :c"), {"c": body.position_code})).scalar():
        raise HTTPException(status_code=409, detail=f'Mã chức vụ "{body.position_code}" đã tồn tại')
    if (await db.execute(text("SELECT 1 FROM positions WHERE lower(position_name) = lower(:n)"), {"n": body.position_name})).scalar():
        raise HTTPException(status_code=409, detail=f'Tên chức vụ "{body.position_name}" đã tồn tại')
    department_ids = sorted(set(body.department_ids))
    if department_ids:
        found = {r[0] for r in (await db.execute(text(
            "SELECT department_id FROM departments WHERE department_id = ANY(:ids) AND is_active IS NOT FALSE"
        ), {"ids": department_ids})).all()}
        missing = [d for d in department_ids if d not in found]
        if missing:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy phòng ban đang hoạt động: {', '.join(map(str, missing))}")
    position_id = (await db.execute(text("""
        INSERT INTO positions (position_code, position_name, base_salary_min, base_salary_max, is_store_role, default_role_id)
        VALUES (:code, :name, :lo, :hi, :store, :role) RETURNING position_id
    """), {"code": body.position_code, "name": body.position_name, "lo": body.base_salary_min, "hi": body.base_salary_max,
           "store": body.is_store_role, "role": await _role_id(db, body.default_role_code)})).scalar()
    for department_id in department_ids:
        await db.execute(text("INSERT INTO department_positions (department_id, position_id) VALUES (:d, :p) ON CONFLICT DO NOTHING"),
                         {"d": department_id, "p": position_id})
    await db.commit()
    await record_audit_log(
        db=db, user_id=current_user.get("user_id"), action="POSITION_CREATED", entity_name="position", entity_id=str(position_id),
        new_values={"position_code": body.position_code, "position_name": body.position_name,
                    "is_store_role": body.is_store_role, "base_salary_min": str(body.base_salary_min),
                    "base_salary_max": str(body.base_salary_max), "default_role_code": body.default_role_code,
                    "department_ids": department_ids},
    )
    return (await _position_rows(db, local_now().date(), position_id))[0]


@router.put("/positions/{position_id}", summary="Sửa tên, role mặc định, trạng thái chức vụ (Giám đốc)")
async def update_position(
    position_id: int,
    body: PositionUpdate,
    current_user: dict = Depends(require_roles(DIRECTOR_ONLY)),
    db: AsyncSession = Depends(get_db),
):
    old = (await db.execute(text("""
        SELECT p.position_code, p.position_name, p.is_active, dr.role_code AS default_role_code
        FROM positions p JOIN roles dr ON dr.role_id = p.default_role_id WHERE p.position_id = :id FOR UPDATE OF p
    """), {"id": position_id})).mappings().first()
    if not old:
        raise HTTPException(status_code=404, detail="Không tìm thấy chức vụ")
    protected = old["position_code"] in PROTECTED_POSITION_CODES
    changes_role = body.default_role_code is not None and body.default_role_code != old["default_role_code"]
    changes_active = body.is_active is not None and body.is_active != old["is_active"]
    if protected and (changes_role or changes_active):
        raise HTTPException(status_code=409, detail="Chức vụ hệ thống: không đổi role mặc định hoặc ngừng sử dụng")
    if body.position_name and body.position_name.lower() != old["position_name"].lower() and (await db.execute(text(
            "SELECT 1 FROM positions WHERE lower(position_name) = lower(:n) AND position_id <> :id"
    ), {"n": body.position_name, "id": position_id})).scalar():
        raise HTTPException(status_code=409, detail=f'Tên chức vụ "{body.position_name}" đã tồn tại')

    sets, params = [], {"id": position_id}
    if body.position_name is not None:
        sets.append("position_name = :name")
        params["name"] = body.position_name
    if changes_role:
        sets.append("default_role_id = :role")
        params["role"] = await _role_id(db, body.default_role_code)
    if changes_active:
        sets.append("is_active = :active")
        params["active"] = body.is_active
    if sets:
        await db.execute(text(f"UPDATE positions SET {', '.join(sets)} WHERE position_id = :id"), params)
        await db.commit()
        await record_audit_log(
            db=db, user_id=current_user.get("user_id"), action="POSITION_UPDATED", entity_name="position",
            entity_id=str(position_id),
            old_values={"position_name": old["position_name"], "default_role_code": old["default_role_code"],
                        "is_active": old["is_active"]},
            new_values={"position_name": body.position_name or old["position_name"],
                        "default_role_code": body.default_role_code or old["default_role_code"],
                        "is_active": old["is_active"] if body.is_active is None else body.is_active},
        )
    # Đổi role mặc định chỉ áp dụng cho lần thăng chức sau; role_mismatch_count cho biết bao nhiêu người đang giữ chức vụ chưa có role này
    return (await _position_rows(db, local_now().date(), position_id))[0]


@router.post("/departments", status_code=201, summary="Thêm phòng ban mới (Giám đốc)")
async def create_department(
    body: DepartmentCreate,
    current_user: dict = Depends(require_roles(DIRECTOR_ONLY)),
    db: AsyncSession = Depends(get_db),
):
    if (await db.execute(text("SELECT 1 FROM departments WHERE department_code = :c"), {"c": body.department_code})).scalar():
        raise HTTPException(status_code=409, detail=f'Mã phòng ban "{body.department_code}" đã tồn tại')
    if (await db.execute(text("SELECT 1 FROM departments WHERE lower(department_name) = lower(:n)"), {"n": body.department_name})).scalar():
        raise HTTPException(status_code=409, detail=f'Tên phòng ban "{body.department_name}" đã tồn tại')
    position_ids = sorted(set(body.position_ids))
    if position_ids:
        found = {r[0] for r in (await db.execute(text(
            "SELECT position_id FROM positions WHERE position_id = ANY(:ids) AND is_active"), {"ids": position_ids})).all()}
        missing = [x for x in position_ids if x not in found]
        if missing:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy chức vụ đang sử dụng: {', '.join(map(str, missing))}")
    department_id = (await db.execute(text("""
        INSERT INTO departments (department_code, department_name, is_active) VALUES (:code, :name, TRUE) RETURNING department_id
    """), {"code": body.department_code, "name": body.department_name})).scalar()
    for position_id in position_ids:
        await db.execute(text("INSERT INTO department_positions (department_id, position_id) VALUES (:d, :p) ON CONFLICT DO NOTHING"),
                         {"d": department_id, "p": position_id})
    await db.commit()
    await record_audit_log(
        db=db, user_id=current_user.get("user_id"), action="DEPARTMENT_CREATED", entity_name="department",
        entity_id=str(department_id),
        new_values={"department_code": body.department_code, "department_name": body.department_name, "position_ids": position_ids},
    )
    return (await _department_rows(db, department_id))[0]


@router.put("/departments/{department_id}", summary="Đổi tên / ngừng sử dụng phòng ban (Giám đốc)")
async def update_department(
    department_id: int,
    body: DepartmentUpdate,
    current_user: dict = Depends(require_roles(DIRECTOR_ONLY)),
    db: AsyncSession = Depends(get_db),
):
    old = (await db.execute(text("""
        SELECT department_code, department_name, COALESCE(is_active, TRUE) AS is_active
        FROM departments WHERE department_id = :id FOR UPDATE
    """), {"id": department_id})).mappings().first()
    if not old:
        raise HTTPException(status_code=404, detail="Không tìm thấy phòng ban")
    if body.is_active is False and old["is_active"]:
        if old["department_code"] in BOARD_DEPARTMENT_CODES:
            raise HTTPException(status_code=409, detail="Không thể ngừng sử dụng Ban Giám đốc")
        working = (await db.execute(text("""
            SELECT count(*) FROM employees WHERE department_id = :id AND employment_status = ANY(:working)
        """), {"id": department_id, "working": list(WORKING_STATUSES)})).scalar()
        if working:
            raise HTTPException(status_code=409, detail=f"Còn {working} nhân viên đang thuộc phòng ban này; hãy điều chuyển họ trước khi ngừng sử dụng")
    if body.department_name and body.department_name.lower() != old["department_name"].lower() and (await db.execute(text(
            "SELECT 1 FROM departments WHERE lower(department_name) = lower(:n) AND department_id <> :id"
    ), {"n": body.department_name, "id": department_id})).scalar():
        raise HTTPException(status_code=409, detail=f'Tên phòng ban "{body.department_name}" đã tồn tại')

    sets, params = [], {"id": department_id}
    if body.department_name is not None and body.department_name != old["department_name"]:
        sets.append("department_name = :name")
        params["name"] = body.department_name
    if body.is_active is not None and body.is_active != old["is_active"]:
        sets.append("is_active = :active")
        params["active"] = body.is_active
    if sets:
        await db.execute(text(f"UPDATE departments SET {', '.join(sets)} WHERE department_id = :id"), params)
        await db.commit()
        await record_audit_log(
            db=db, user_id=current_user.get("user_id"), action="DEPARTMENT_UPDATED", entity_name="department",
            entity_id=str(department_id),
            old_values={"department_name": old["department_name"], "is_active": old["is_active"]},
            new_values={"department_name": body.department_name or old["department_name"],
                        "is_active": old["is_active"] if body.is_active is None else body.is_active},
        )
    return (await _department_rows(db, department_id))[0]
