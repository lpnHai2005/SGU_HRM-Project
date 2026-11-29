"""Hạ tầng dùng chung cho các test PostgreSQL của quy trình thăng chức / phụ lục hợp đồng.

- Cần DB thử nghiệm đã có dữ liệu seed (scripts/seed_clean_data.py); migrations tự được áp dụng
  trong transaction nếu chưa có.
- Đặt PROMOTION_TEST_DATABASE_URL (postgresql://..., loopback, tên DB chứa test/synthetic/fixture/e2e).
- Mỗi kịch bản chạy trong một transaction riêng và luôn rollback.
"""
import contextlib
import ipaddress
import itertools
import os
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from urllib.parse import urlparse

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core import promotion_service as svc

MIGRATIONS = [
    ("SELECT to_regclass('public.contract_amendments')", "20261129_promotion_requests_and_contract_amendments.sql"),
    ("SELECT to_regclass('public.department_positions')", "20261130_department_positions.sql"),
    (
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
        "AND table_name = 'positions' AND column_name = 'default_role_id')",
        "20261202_position_default_role.sql",
    ),
    (
        "SELECT to_regprocedure('public.fn_payroll_position_at(integer,date)')",
        "20261203_promotion_appointment_date.sql",
    ),
    (
        "SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'public.promotion_requests'::regclass "
        "AND conname = 'promotion_requests_effective_date_check' AND pg_get_constraintdef(oid) LIKE '%TRANSFER%')",
        "20261204_transfer_effective_date.sql",
    ),
]
_MIGRATION_DIR = os.path.join(os.path.dirname(__file__), "..", "migrations")


class NoFixture(Exception):
    """DB không có dữ liệu phù hợp để chạy kịch bản."""


def validated_async_url() -> str:
    url = os.getenv("PROMOTION_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set PROMOTION_TEST_DATABASE_URL to run the PostgreSQL promotion tests")
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not loopback:
        pytest.fail("Refusing PostgreSQL write test: database host must be loopback")
    if not re.search(r"(test|synthetic|fixture|e2e)", parsed.path, re.IGNORECASE):
        pytest.fail("Refusing PostgreSQL write test: database name must identify a test/synthetic database")
    return url.replace("postgresql://", "postgresql+asyncpg://", 1)


class Checks:
    """Gom kết quả kiểm tra để in từng dòng và báo cáo tất cả lỗi cùng lúc."""

    def __init__(self):
        self.results = []

    def check(self, name, ok, detail=""):
        self.results.append((name, bool(ok), str(detail)[:400]))

    async def outcome(self, coro):
        try:
            return 200, await coro
        except HTTPException as exc:
            return exc.status_code, exc.detail

    def failures(self):
        return [f"{name}: {detail}" for name, ok, detail in self.results if not ok]


async def ensure_migration(connection):
    """Áp dụng (trong transaction của phiên test) các migration mà DB chưa có."""
    for check, filename in MIGRATIONS:
        if (await connection.execute(text(check))).scalar():
            continue
        sql = re.sub(r"(?m)^\s*(BEGIN|COMMIT);\s*$", "", open(os.path.join(_MIGRATION_DIR, filename), encoding="utf-8").read())
        raw = await connection.get_raw_connection()
        await raw.driver_connection.execute(sql)


@contextlib.asynccontextmanager
async def session_scope(async_url: str):
    """Phiên AsyncSession nằm trong transaction ngoài luôn bị rollback (commit của service chỉ release savepoint)."""
    engine = create_async_engine(async_url, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                await connection.execute(text("SET LOCAL statement_timeout = '120s'"))
                await ensure_migration(connection)
                async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint",
                                        expire_on_commit=False) as db:
                    yield db
            finally:
                await outer.rollback()
    finally:
        await engine.dispose()


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


async def scalar(db, sql, **params):
    return (await db.execute(text(sql), params)).scalar()


async def row(db, sql, **params):
    found = (await db.execute(text(sql), params)).mappings().first()
    return dict(found) if found else None


async def bypass_contract_lock(db, statement: str, **params):
    """Chạy một câu lệnh sửa điều khoản hợp đồng đã kích hoạt như DBA (chỉ dùng để dựng dữ liệu thử)."""
    await db.execute(text("SET LOCAL app.allow_contract_term_edit = 'on'"))
    try:
        await db.execute(text(statement), params)
    finally:
        await db.execute(text("SET LOCAL app.allow_contract_term_edit = 'off'"))


@dataclass
class Fx:
    today: date
    eff1: date
    eff2: date
    eff3: date
    HR: dict
    DIRECTOR: dict
    a: dict
    b: dict
    new_position: int        # chức vụ khác trong phòng ban của a
    new_position_b: int      # chức vụ khác trong phòng ban của b
    store_mgr: int
    other_store: int
    other_dept: int          # phòng ban khác (có chứa chức vụ hiện tại của a) để điều chuyển a mà giữ chức vụ
    other_dept_b: int        # tương tự cho b
    hr_dept: int
    hr_position: int         # chức vụ khối văn phòng thuộc phòng ban hr_dept
    raise_salary: Decimal
    _counter: itertools.count = field(default_factory=lambda: itertools.count(1))

    def decision(self, prefix="QD-PG") -> str:
        return f"{prefix}-{next(self._counter):03d}"

    def payload(self, emp=None, **overrides) -> dict:
        emp = emp or self.a
        data = dict(employee_id=emp["employee_id"], new_position_id=self.new_position,
                    new_basic_salary=emp["basic_salary"] + 1_000_000, effective_date=self.eff1,
                    decision_number=self.decision(), reason="Kiểm thử")
        data.update(overrides)
        return data


async def load_fixtures(db, today: date = None) -> Fx:
    today = today or date.today()
    eff1 = svc.first_of_next_month(today)
    eff2, eff3 = add_months(eff1, 1), add_months(eff1, 2)

    async def user_with(role):
        return await row(db, """SELECT u.user_id, u.employee_id FROM users u JOIN user_roles ur USING (user_id)
                                JOIN roles r USING (role_id) WHERE r.role_code = :role AND u.employee_id IS NOT NULL
                                ORDER BY u.user_id LIMIT 1""", role=role)
    hr, director = await user_with("HR_MANAGER"), await user_with("DIRECTOR")
    if not hr or not director:
        raise NoFixture("thiếu tài khoản HR_MANAGER / DIRECTOR gắn nhân viên")

    candidates = (await db.execute(text("""
        SELECT e.employee_id, e.store_id, e.position_id, e.department_id, c.contract_id, c.basic_salary
        FROM employees e JOIN contracts c ON c.employee_id = e.employee_id
        WHERE e.employment_status = 'ACTIVE' AND c.status = 'ACTIVE' AND c.contract_type <> 'PROBATION'
          AND c.start_date <= :today AND (c.end_date IS NULL OR c.end_date >= :eff3)
          AND c.basic_salary IS NOT NULL AND e.store_id IS NOT NULL AND e.department_id IS NOT NULL
          AND e.employee_id NOT IN (:hr_emp, :dir_emp)
          AND e.position_id NOT IN (SELECT position_id FROM positions WHERE position_code IN ('DIRECTOR', 'STORE_MGR'))
          AND NOT EXISTS (SELECT 1 FROM promotion_requests r WHERE r.employee_id = e.employee_id AND r.status IN ('PENDING','APPROVED','SIGNED'))
          AND NOT EXISTS (SELECT 1 FROM resignation_requests rr WHERE rr.employee_id = e.employee_id AND rr.status IN ('PENDING','APPROVED'))
          AND EXISTS (SELECT 1 FROM users u WHERE u.employee_id = e.employee_id)
          -- phòng ban có chức vụ khác để thăng chức và có chức vụ Cửa hàng trưởng
          AND EXISTS (SELECT 1 FROM department_positions x JOIN positions px USING (position_id)
                      WHERE x.department_id = e.department_id AND x.position_id <> e.position_id
                        AND px.position_code NOT IN ('DIRECTOR', 'STORE_MGR', 'ADMIN_SYS'))
          AND EXISTS (SELECT 1 FROM department_positions y JOIN positions py USING (position_id)
                      WHERE y.department_id = e.department_id AND py.position_code = 'STORE_MGR')
          -- có phòng ban khác (không phải Ban Giám đốc) cũng chứa chức vụ hiện tại để điều chuyển
          AND EXISTS (SELECT 1 FROM department_positions z JOIN departments dz USING (department_id)
                      WHERE z.position_id = e.position_id AND z.department_id <> e.department_id
                        AND dz.department_code NOT IN ('BOD', 'BGD'))
        ORDER BY e.employee_id LIMIT 2
    """), {"today": today, "eff3": eff3, "hr_emp": hr["employee_id"], "dir_emp": director["employee_id"]})).mappings().all()
    if len(candidates) < 2:
        raise NoFixture("không đủ 2 nhân viên chính thức có phòng ban / chức vụ phù hợp (cần bảng department_positions)")
    a, b = dict(candidates[0]), dict(candidates[1])

    new_position = await scalar(db, """SELECT dp.position_id FROM department_positions dp JOIN positions p USING (position_id)
                                       WHERE dp.department_id = :d AND dp.position_id <> :cur
                                         AND p.position_code NOT IN ('DIRECTOR', 'STORE_MGR', 'ADMIN_SYS')
                                       ORDER BY dp.position_id LIMIT 1""", d=a["department_id"], cur=a["position_id"])
    new_position_b = await scalar(db, """SELECT dp.position_id FROM department_positions dp JOIN positions p USING (position_id)
                                         WHERE dp.department_id = :d AND dp.position_id <> :cur
                                           AND p.position_code NOT IN ('DIRECTOR', 'STORE_MGR', 'ADMIN_SYS')
                                         ORDER BY dp.position_id LIMIT 1""", d=b["department_id"], cur=b["position_id"])
    store_mgr = await scalar(db, "SELECT position_id FROM positions WHERE position_code = 'STORE_MGR'")
    other_store = await scalar(db, "SELECT store_id FROM stores WHERE is_active AND store_id <> :s ORDER BY store_id LIMIT 1", s=a["store_id"])

    async def other_dept_for(emp):
        return await scalar(db, """SELECT dp.department_id FROM department_positions dp JOIN departments d USING (department_id)
                                   WHERE dp.position_id = :p AND dp.department_id <> :d AND d.department_code NOT IN ('BOD', 'BGD')
                                   ORDER BY dp.department_id LIMIT 1""", p=emp["position_id"], d=emp["department_id"])
    other_dept, other_dept_b = await other_dept_for(a), await other_dept_for(b)
    hr_position = await scalar(db, """SELECT p.position_id FROM positions p WHERE p.position_code = 'HR_STAFF' AND p.is_store_role = FALSE""")
    hr_dept = await scalar(db, "SELECT department_id FROM departments WHERE department_code = 'HR'")
    if not all([new_position, new_position_b, store_mgr, other_store, other_dept, other_dept_b, hr_position, hr_dept]):
        raise NoFixture("thiếu chức vụ / cửa hàng / phòng ban để thay đổi")
    # Khung lương rộng để kịch bản không phụ thuộc dữ liệu seed
    await db.execute(text("UPDATE positions SET base_salary_min = 0, base_salary_max = 1000000000 WHERE position_id IN (:a, :b, :c, :d, :e, :f)"),
                     {"a": a["position_id"], "b": b["position_id"], "c": new_position, "d": store_mgr, "e": hr_position, "f": new_position_b})
    return Fx(today=today, eff1=eff1, eff2=eff2, eff3=eff3,
              HR={"user_id": hr["user_id"], "employee_id": hr["employee_id"], "roles": ["HR_MANAGER"]},
              DIRECTOR={"user_id": director["user_id"], "employee_id": director["employee_id"], "roles": ["DIRECTOR"]},
              a=a, b=b, new_position=new_position, new_position_b=new_position_b, store_mgr=store_mgr, other_store=other_store,
              other_dept=other_dept, other_dept_b=other_dept_b, hr_dept=hr_dept, hr_position=hr_position,
              raise_salary=a["basic_salary"] + 1_000_000)


async def drive(db, fx: Fx, data: dict, today: date = None, apply_on: date = None, creator: dict = None):
    """Đi hết vòng đời: lập → (duyệt) → tải bản ký → kích hoạt → (áp dụng). Trả về (request_id, amendment_id)."""
    today = today or fx.today
    res = await svc.create_request(db, creator or fx.HR, data, today)
    request_id = res["request_id"]
    if res["status"] == "PENDING":
        await svc.approve_request(db, fx.DIRECTOR, request_id, today)
    amendment_id = await scalar(db, "SELECT amendment_id FROM contract_amendments WHERE promotion_request_id = :r AND status <> 'CANCELLED'", r=request_id)
    await svc.set_amendment_file(db, fx.HR, amendment_id, "/uploads/signed.pdf")
    await svc.activate_amendment(db, fx.HR, amendment_id, today=today)
    if apply_on:
        await svc.apply_due_requests(db, apply_on)
    return request_id, amendment_id


async def roles_of(db, employee_id: int) -> set:
    return set((await db.execute(text("""SELECT r.role_code FROM user_roles ur JOIN roles r USING (role_id)
                                         JOIN users u USING (user_id) WHERE u.employee_id = :e"""),
                                 {"e": employee_id})).scalars().all())


def report(results):
    for name, ok, detail in results:
        print(("  PASS " if ok else "  FAIL ") + name + ("" if ok else f"\n        -> {detail}"))
    print(f"  => {sum(ok for _, ok, _ in results)}/{len(results)} đạt")
