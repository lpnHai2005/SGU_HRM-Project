"""Danh mục chức vụ: khung lương từng chức vụ và chức vụ thuộc từng phòng ban (department_positions).

Khung lương quyết định mức lương được phép khi tuyển người, thăng chức, đề xuất lương; chức vụ thuộc phòng ban
quyết định lựa chọn ở form nhân sự. Mọi thay đổi ghi nhật ký kiểm toán kèm giá trị cũ / mới.
Chức vụ Giám đốc và Ban Giám đốc chỉ DIRECTOR được sửa.
"""
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import record_audit_log, require_roles
from app.core.attendance import local_now
from app.core.database import get_db
from app.core.promotion_service import BOARD_DEPARTMENT_CODES

router = APIRouter()

HR_OR_DIRECTOR = ["HR_MANAGER", "DIRECTOR"]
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


def _is_director(user: dict) -> bool:
    return "DIRECTOR" in user.get("roles", [])


async def _position_rows(db: AsyncSession, today: date, position_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Chức vụ kèm số nhân viên đang giữ và số nhân viên có lương hợp đồng hiện hành nằm ngoài khung."""
    rows = (await db.execute(text("""
        SELECT p.position_id, p.position_code, p.position_name, p.base_salary_min, p.base_salary_max,
               p.position_allowance, p.is_store_role,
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
        FROM positions p
        WHERE (CAST(:pid AS integer) IS NULL OR p.position_id = CAST(:pid AS integer))
        ORDER BY p.position_name
    """), {"working": list(WORKING_STATUSES), "today": today, "pid": position_id})).mappings().all()
    return [dict(r) for r in rows]


async def _department_rows(db: AsyncSession, department_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Phòng ban kèm chức vụ thuộc phòng ban và số nhân viên đang giữ từng cặp (để cảnh báo khi gỡ)."""
    rows = (await db.execute(text("""
        SELECT d.department_id, d.department_code, d.department_name,
               COALESCE(array_agg(dp.position_id ORDER BY dp.position_id) FILTER (WHERE dp.position_id IS NOT NULL), '{}') AS position_ids
        FROM departments d
        LEFT JOIN department_positions dp ON dp.department_id = d.department_id
        WHERE d.is_active IS NOT FALSE AND (CAST(:did AS integer) IS NULL OR d.department_id = CAST(:did AS integer))
        GROUP BY d.department_id ORDER BY d.department_name
    """), {"did": department_id})).mappings().all()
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
