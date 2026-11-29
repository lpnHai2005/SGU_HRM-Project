"""Vòng đời đề xuất thăng chức / điều chuyển trên PostgreSQL thật (migration 20261129 + promotion_service).

Cần DB thử nghiệm có dữ liệu seed (scripts/seed_clean_data.py). Migration được áp dụng tự động trong
transaction nếu chưa có. Đặt PROMOTION_TEST_DATABASE_URL (postgresql://..., loopback, tên DB chứa
test/synthetic/fixture/e2e). Mọi thay đổi nằm trong một transaction và luôn rollback.
"""
import asyncio
import ipaddress
import os
import re
from datetime import date
from urllib.parse import urlparse

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core import promotion_service as svc

DATABASE_URL = os.getenv("PROMOTION_TEST_DATABASE_URL")
MIGRATION = os.path.join(os.path.dirname(__file__), "..", "migrations",
                         "20261129_promotion_requests_and_contract_amendments.sql")


class NoFixture(Exception):
    """DB không có dữ liệu phù hợp để chạy kịch bản."""


def _validated_url():
    if not DATABASE_URL:
        pytest.skip("Set PROMOTION_TEST_DATABASE_URL to run the PostgreSQL promotion workflow")
    parsed = urlparse(DATABASE_URL)
    host = (parsed.hostname or "").lower()
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not loopback:
        pytest.fail("Refusing PostgreSQL write test: database host must be loopback")
    if not re.search(r"(test|synthetic|fixture|e2e)", parsed.path, re.IGNORECASE):
        pytest.fail("Refusing PostgreSQL write test: database name must identify a test/synthetic database")
    return DATABASE_URL


async def ensure_migration(connection):
    exists = (await connection.execute(text("SELECT to_regclass('public.contract_amendments')"))).scalar()
    if exists:
        return
    sql = open(MIGRATION, encoding="utf-8").read()
    sql = re.sub(r"(?m)^\s*(BEGIN|COMMIT);\s*$", "", sql)
    raw = await connection.get_raw_connection()
    await raw.driver_connection.execute(sql)


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


async def _scalar(db, sql, **params):
    return (await db.execute(text(sql), params)).scalar()


async def _row(db, sql, **params):
    row = (await db.execute(text(sql), params)).mappings().first()
    return dict(row) if row else None


async def run_workflow_checks(db: AsyncSession, today: date):
    """Trả về list (tên, đạt, chi tiết). Gọi trong transaction sẽ rollback."""
    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), str(detail)))

    async def outcome(coro):
        try:
            return 200, await coro
        except HTTPException as exc:
            return exc.status_code, exc.detail

    eff1 = svc.first_of_next_month(today)
    eff2, eff3 = _add_months(eff1, 1), _add_months(eff1, 2)

    hr = await _row(db, """SELECT u.user_id, u.employee_id FROM users u JOIN user_roles ur USING (user_id)
                           JOIN roles r USING (role_id) WHERE r.role_code = 'HR_MANAGER' AND u.employee_id IS NOT NULL
                           ORDER BY u.user_id LIMIT 1""")
    director = await _row(db, """SELECT u.user_id, u.employee_id FROM users u JOIN user_roles ur USING (user_id)
                                 JOIN roles r USING (role_id) WHERE r.role_code = 'DIRECTOR' AND u.employee_id IS NOT NULL
                                 ORDER BY u.user_id LIMIT 1""")
    if not hr or not director:
        raise NoFixture("thiếu tài khoản HR_MANAGER / DIRECTOR gắn nhân viên")
    HR = {"user_id": hr["user_id"], "employee_id": hr["employee_id"], "roles": ["HR_MANAGER"]}
    DIRECTOR = {"user_id": director["user_id"], "employee_id": director["employee_id"], "roles": ["DIRECTOR"]}

    emp = await _row(db, """
        SELECT e.employee_id, e.store_id, e.position_id, e.department_id, c.contract_id, c.basic_salary, c.contract_type
        FROM employees e JOIN contracts c ON c.employee_id = e.employee_id
        WHERE e.employment_status = 'ACTIVE' AND c.status = 'ACTIVE' AND c.contract_type <> 'PROBATION'
          AND c.start_date <= :today AND (c.end_date IS NULL OR c.end_date >= :eff3)
          AND c.basic_salary IS NOT NULL AND e.store_id IS NOT NULL AND e.department_id IS NOT NULL
          AND e.employee_id NOT IN (:hr_emp, :dir_emp)
          AND e.position_id NOT IN (SELECT position_id FROM positions WHERE position_code IN ('DIRECTOR', 'STORE_MGR'))
          AND NOT EXISTS (SELECT 1 FROM promotion_requests r WHERE r.employee_id = e.employee_id AND r.status IN ('PENDING','APPROVED','SIGNED'))
          AND NOT EXISTS (SELECT 1 FROM resignation_requests rr WHERE rr.employee_id = e.employee_id AND rr.status IN ('PENDING','APPROVED'))
          AND EXISTS (SELECT 1 FROM users u WHERE u.employee_id = e.employee_id)
        ORDER BY e.employee_id LIMIT 1
    """, today=today, eff3=eff3, hr_emp=hr["employee_id"], dir_emp=director["employee_id"])
    if not emp:
        raise NoFixture("không có nhân viên chính thức phù hợp")
    A, salary, old_position = emp["employee_id"], emp["basic_salary"], emp["position_id"]
    old_store, old_dept, contract_id = emp["store_id"], emp["department_id"], emp["contract_id"]

    new_position = await _scalar(db, """SELECT position_id FROM positions WHERE position_id <> :cur
                                        AND position_code NOT IN ('DIRECTOR', 'STORE_MGR', 'ADMIN_SYS')
                                        ORDER BY position_id LIMIT 1""", cur=old_position)
    store_mgr = await _scalar(db, "SELECT position_id FROM positions WHERE position_code = 'STORE_MGR'")
    other_store = await _scalar(db, "SELECT store_id FROM stores WHERE is_active AND store_id <> :s ORDER BY store_id LIMIT 1", s=old_store)
    other_dept = await _scalar(db, "SELECT department_id FROM departments WHERE department_id <> :d AND department_code <> 'BGD' ORDER BY department_id LIMIT 1", d=old_dept)
    if not all([new_position, store_mgr, other_store, other_dept]):
        raise NoFixture("thiếu chức vụ / cửa hàng / phòng ban để thay đổi")
    # Khung lương rộng để không phụ thuộc dữ liệu seed
    await db.execute(text("UPDATE positions SET base_salary_min = 0, base_salary_max = 1000000000 WHERE position_id IN (:a, :b, :c)"),
                     {"a": old_position, "b": new_position, "c": store_mgr})
    raise_salary = salary + 1_000_000

    def payload(**kw):
        data = dict(employee_id=A, new_position_id=new_position, effective_date=eff1,
                    decision_number="QD-IT-001", reason="Hoàn thành tốt KPI", new_basic_salary=raise_salary)
        data.update(kw)
        return data

    # ---------- điều kiện ----------
    info = await svc.describe_eligibility(db, HR, A, today=today)
    check("Điều kiện: nhân viên chính thức được đổi chức vụ", info["can_change_position"] and not info["blockers"], info["blockers"])
    check("Điều kiện: ngày hiệu lực sớm nhất là ngày 1 tháng sau", info["min_effective_date"] == eff1, info["min_effective_date"])
    check("Điều kiện: trả khung lương các chức vụ", len(info["positions"]) > 0)

    code, _ = await outcome(svc.create_request(db, HR, payload(effective_date=today.replace(day=1)), today))
    check("Ngày hiệu lực không phải tháng sau bị chặn", code == 422, code)
    code, _ = await outcome(svc.create_request(db, HR, payload(employee_id=director["employee_id"]), today))
    check("HR không đề xuất cho Giám đốc", code == 403, code)
    code, _ = await outcome(svc.create_request(db, HR, payload(employee_id=HR["employee_id"]), today))
    check("Không tự đề xuất cho chính mình", code == 403, code)

    # ---------- thăng chức: HR lập -> Giám đốc duyệt ----------
    code, res = await outcome(svc.create_request(db, HR, payload(), today))
    check("HR lập đề xuất thăng chức -> PENDING", code == 200 and res["status"] == "PENDING" and res["request_type"] == "PROMOTION", res)
    rid = res["request_id"] if code == 200 else None
    check("Đề xuất chờ duyệt chưa có phụ lục", await _scalar(db, "SELECT count(*) FROM contract_amendments WHERE promotion_request_id = :r", r=rid) == 0)
    check("Ghi audit PROMOTION_REQUESTED", await _scalar(db, "SELECT count(*) FROM audit_logs WHERE action = 'PROMOTION_REQUESTED' AND entity_id = :r", r=str(rid)) == 1)
    code, _ = await outcome(svc.create_request(db, HR, payload(decision_number="QD-IT-002"), today))
    check("Mỗi nhân viên chỉ 1 đề xuất đang mở", code == 409, code)
    code, _ = await outcome(svc.approve_request(db, HR, rid, today))
    check("HR không được duyệt", code == 403, code)
    code, res = await outcome(svc.approve_request(db, DIRECTOR, rid, today))
    check("Giám đốc duyệt -> APPROVED kèm phụ lục", code == 200 and re.fullmatch(r"PL-\d{4}-\d{4}", res["amendment"]["amendment_number"]), res)
    am = await _row(db, "SELECT * FROM contract_amendments WHERE promotion_request_id = :r", r=rid)
    check("Phụ lục DRAFT chỉ ghi điều khoản thay đổi",
          am and am["status"] == "DRAFT" and am["position_id"] == new_position and am["basic_salary"] == raise_salary
          and am["store_id"] is None and am["department_id"] is None and am["effective_date"] == eff1, am)

    # ---------- ký phụ lục + áp dụng ----------
    code, _ = await outcome(svc.activate_amendment(db, HR, am["amendment_id"], today=today))
    check("Kích hoạt khi chưa tải bản ký bị chặn", code == 422, code)
    await svc.set_amendment_file(db, HR, am["amendment_id"], "/uploads/pl-signed.pdf")
    code, res = await outcome(svc.activate_amendment(db, HR, am["amendment_id"], today=today))
    check("Kích hoạt phụ lục -> ACTIVE, đề xuất SIGNED, chưa áp dụng (ngày hiệu lực ở tương lai)",
          code == 200 and res["applied"] is None
          and await _scalar(db, "SELECT status FROM promotion_requests WHERE request_id = :r", r=rid) == "SIGNED", res)
    code, _ = await outcome(svc.activate_amendment(db, HR, am["amendment_id"], today=today))
    check("Kích hoạt lần hai bị chặn", code == 409, code)
    check("Chưa tới ngày hiệu lực: hồ sơ nhân viên chưa đổi",
          await _scalar(db, "SELECT position_id FROM employees WHERE employee_id = :a", a=A) == old_position)
    period_end = _add_months(eff1, 1)
    payroll = await _row(db, "SELECT basic_salary, position_id FROM fn_payroll_contract(:e, :s, (CAST(:p AS date) - 1))",
                         e=A, s=eff1, p=period_end)
    check("Payroll kỳ hiệu lực đọc lương + chức vụ từ phụ lục", payroll and payroll["basic_salary"] == raise_salary and payroll["position_id"] == new_position, payroll)
    check("Cron trước ngày hiệu lực không áp dụng gì", not [r for r in await svc.apply_due_requests(db, today) if r["request_id"] == rid])
    results_apply = await svc.apply_due_requests(db, eff1)
    check("Cron đúng ngày hiệu lực áp dụng đề xuất", any(r["request_id"] == rid and r.get("applied") for r in results_apply), results_apply)
    now = await _row(db, "SELECT position_id, store_id FROM employees WHERE employee_id = :a", a=A)
    check("Hồ sơ nhân viên đã đổi chức vụ", now["position_id"] == new_position and now["store_id"] == old_store, now)
    hist = await _row(db, "SELECT * FROM position_histories WHERE promotion_request_id = :r", r=rid)
    check("Lịch sử chức vụ có phòng ban + liên kết đề xuất",
          hist and hist["old_position_id"] == old_position and hist["new_position_id"] == new_position
          and hist["effective_date"] == eff1 and hist["decision_number"] == "QD-IT-001" and hist["old_department_id"] == old_dept, hist)
    check("Đề xuất APPLIED", await _scalar(db, "SELECT status FROM promotion_requests WHERE request_id = :r", r=rid) == "APPLIED")
    check("Ghi audit EMPLOYEE_PROMOTED",
          await _scalar(db, "SELECT count(*) FROM audit_logs WHERE action = 'EMPLOYEE_PROMOTED' AND entity_id = :a AND new_values->>'promotion_request_id' = :r",
                        a=str(A), r=str(rid)) == 1)
    check("Chức vụ theo kỳ lương: trước ngày hiệu lực = cũ, từ ngày hiệu lực = mới",
          await _scalar(db, "SELECT fn_employee_position_at(:a, CAST(:d AS date) - 1)", a=A, d=eff1) == old_position
          and await _scalar(db, "SELECT fn_employee_position_at(:a, :d)", a=A, d=eff1) == new_position)

    # ---------- từ giờ coi như đã sang ngày hiệu lực ----------
    t1 = eff1
    lower_salary = raise_salary - 500_000          # thấp hơn lương hiện hành (đã có phụ lục) -> giáng chức
    code, _ = await outcome(svc.create_request(db, HR, payload(employee_id=A, new_position_id=new_position, new_basic_salary=lower_salary,
                                                                effective_date=eff2, decision_number="QD-IT-003"), t1))
    check("Giáng chức thiếu biên bản đồng ý bị chặn", code == 422, code)
    code, res = await outcome(svc.create_request(db, HR, payload(employee_id=A, new_position_id=new_position, new_basic_salary=lower_salary,
                                                                  effective_date=eff2, decision_number="QD-IT-003", attachment_url="/uploads/dong-y.pdf"), t1))
    check("Giáng chức có biên bản -> PENDING (chờ Giám đốc)", code == 200 and res["request_type"] == "DEMOTION" and res["status"] == "PENDING", res)
    demotion = res["request_id"] if code == 200 else None
    code, _ = await outcome(svc.reject_request(db, DIRECTOR, demotion, "  "))
    check("Từ chối bắt buộc lý do", code == 422, code)
    code, _ = await outcome(svc.reject_request(db, DIRECTOR, demotion, "Chưa phù hợp"))
    check("Giám đốc từ chối -> REJECTED", code == 200 and await _scalar(db, "SELECT status FROM promotion_requests WHERE request_id = :r", r=demotion) == "REJECTED")
    code, res = await outcome(svc.create_request(db, HR, payload(employee_id=A, new_position_id=new_position, new_basic_salary=lower_salary,
                                                                  effective_date=eff2, decision_number="QD-IT-003", attachment_url="/uploads/dong-y.pdf"), t1))
    check("Đề xuất bị từ chối thì dùng lại được số quyết định", code == 200, res)
    code, _ = await outcome(svc.cancel_request(db, HR, res["request_id"], "Lập nhầm"))
    check("Người lập huỷ đề xuất PENDING", code == 200 and await _scalar(db, "SELECT status FROM promotion_requests WHERE request_id = :r", r=res["request_id"]) == "CANCELLED")

    # ---------- bổ nhiệm Cửa hàng trưởng ----------
    holder = await _scalar(db, "SELECT manager_employee_id FROM stores WHERE store_id = :s", s=old_store)
    if holder not in (None, A):
        code, detail = await outcome(svc.create_request(db, DIRECTOR, payload(new_position_id=store_mgr, new_basic_salary=raise_salary,
                                                                              effective_date=eff2, decision_number="QD-IT-004"), t1))
        check("Cửa hàng đã có cửa hàng trưởng thì không bổ nhiệm thêm", code == 409 and "cửa hàng trưởng" in str(detail), (code, detail))
        await db.execute(text("UPDATE stores SET manager_employee_id = NULL WHERE store_id = :s"), {"s": old_store})
    roles_before = set((await db.execute(text("""SELECT r.role_code FROM user_roles ur JOIN roles r USING (role_id)
                                                 JOIN users u USING (user_id) WHERE u.employee_id = :a"""), {"a": A})).scalars().all())
    code, res = await outcome(svc.create_request(db, DIRECTOR, payload(new_position_id=store_mgr, new_basic_salary=raise_salary,
                                                                        effective_date=eff2, decision_number="QD-IT-004"), t1))
    check("Giám đốc lập đề xuất -> duyệt luôn, có phụ lục", code == 200 and res["auto_approved"] and res["status"] == "APPROVED", res)
    mgr_rid = res["request_id"] if code == 200 else None
    mgr_am = await _scalar(db, "SELECT amendment_id FROM contract_amendments WHERE promotion_request_id = :r", r=mgr_rid)
    await svc.set_amendment_file(db, HR, mgr_am, "/uploads/pl2.pdf")
    await svc.activate_amendment(db, HR, mgr_am, today=t1)
    applied = await svc.apply_due_requests(db, eff2)
    check("Áp dụng bổ nhiệm Cửa hàng trưởng", any(r["request_id"] == mgr_rid and r.get("applied") for r in applied), applied)
    check("stores.manager_employee_id trỏ đúng người", await _scalar(db, "SELECT manager_employee_id FROM stores WHERE store_id = :s", s=old_store) == A)
    roles_after = set((await db.execute(text("""SELECT r.role_code FROM user_roles ur JOIN roles r USING (role_id)
                                                JOIN users u USING (user_id) WHERE u.employee_id = :a"""), {"a": A})).scalars().all())
    check("Role: thêm STORE_MANAGER, bỏ EMPLOYEE, giữ role khác", roles_after == (roles_before - {"EMPLOYEE"}) | {"STORE_MANAGER"}, (roles_before, roles_after))

    # ---------- nhân viên thử việc chỉ được điều chuyển ----------
    await db.execute(text("SET LOCAL app.allow_contract_term_edit = 'on'"))
    await db.execute(text("UPDATE contracts SET contract_type = 'PROBATION' WHERE contract_id = :c"), {"c": contract_id})
    await db.execute(text("SET LOCAL app.allow_contract_term_edit = 'off'"))
    await db.execute(text("UPDATE employees SET employment_status = 'PROBATION' WHERE employee_id = :a"), {"a": A})
    t2 = eff2
    code, _ = await outcome(svc.create_request(db, HR, payload(new_position_id=new_position, new_basic_salary=raise_salary,
                                                                effective_date=eff3, decision_number="QD-IT-005"), t2))
    check("Nhân viên thử việc không được đổi chức vụ", code == 409, code)
    code, res = await outcome(svc.create_request(db, HR, payload(new_position_id=store_mgr, new_basic_salary=raise_salary,
                                                                  new_department_id=other_dept, effective_date=eff3,
                                                                  decision_number="QD-IT-006"), t2))
    check("Nhân viên thử việc được điều chuyển, HR duyệt luôn", code == 200 and res["request_type"] == "TRANSFER" and res["auto_approved"], res)
    if code == 200:
        tam = await _row(db, "SELECT * FROM contract_amendments WHERE promotion_request_id = :r", r=res["request_id"])
        check("Phụ lục điều chuyển chỉ đổi phòng ban", tam and tam["department_id"] == other_dept and tam["position_id"] is None and tam["basic_salary"] is None, tam)
        code, _ = await outcome(svc.cancel_request(db, HR, res["request_id"], "Huỷ điều chuyển"))
        check("Huỷ đề xuất APPROVED: phụ lục nháp bị huỷ theo",
              code == 200 and await _scalar(db, "SELECT status FROM contract_amendments WHERE amendment_id = :i", i=tam["amendment_id"]) == "CANCELLED")
    return results


def test_promotion_workflow():
    url = _validated_url()
    asyncio.run(_run(url))


async def _run(url):
    engine = create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://", 1))
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                await ensure_migration(connection)
                async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as db:
                    try:
                        results = await run_workflow_checks(db, date.today())
                    except NoFixture as exc:
                        pytest.skip(str(exc))
                failed = [f"{name}: {detail}" for name, ok, detail in results if not ok]
                assert not failed, "\n".join(failed)
            finally:
                await outer.rollback()
    finally:
        await engine.dispose()
