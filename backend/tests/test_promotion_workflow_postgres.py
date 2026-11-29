"""Vòng đời đề xuất thăng chức / điều chuyển trên PostgreSQL thật (migration 20261129 + promotion_service).

Cần DB thử nghiệm có dữ liệu seed (scripts/seed_clean_data.py). Migration được áp dụng tự động trong
transaction nếu chưa có. Đặt PROMOTION_TEST_DATABASE_URL (postgresql://..., loopback, tên DB chứa
test/synthetic/fixture/e2e). Mọi thay đổi nằm trong một transaction và luôn rollback.
"""
import asyncio
import re
from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import promotion_service as svc
from promotion_pg import NoFixture, drive, load_fixtures, roles_of, session_scope, validated_async_url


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

    fx = await load_fixtures(db, today)
    eff1, eff2, eff3 = fx.eff1, fx.eff2, fx.eff3
    HR, DIRECTOR = fx.HR, fx.DIRECTOR
    director = DIRECTOR
    A, salary, old_position = fx.a["employee_id"], fx.a["basic_salary"], fx.a["position_id"]
    old_store, old_dept = fx.a["store_id"], fx.a["department_id"]
    new_position, store_mgr, other_store, other_dept = fx.new_position, fx.store_mgr, fx.other_store, fx.other_dept
    B, b_contract = fx.b["employee_id"], fx.b["contract_id"]
    raise_salary = fx.raise_salary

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
    period_end = eff2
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

    # ---------- nhân viên thử việc chỉ được điều chuyển (nhân viên B) ----------
    await db.execute(text("SET LOCAL app.allow_contract_term_edit = 'on'"))
    await db.execute(text("UPDATE contracts SET contract_type = 'PROBATION' WHERE contract_id = :c"), {"c": b_contract})
    await db.execute(text("SET LOCAL app.allow_contract_term_edit = 'off'"))
    await db.execute(text("UPDATE employees SET employment_status = 'PROBATION' WHERE employee_id = :b"), {"b": B})
    t2 = eff2
    code, _ = await outcome(svc.create_request(db, HR, fx.payload(emp=fx.b, new_position_id=fx.new_position_b, effective_date=eff3,
                                                                  decision_number="QD-IT-005"), t2))
    check("Nhân viên thử việc không được đổi chức vụ", code == 409, code)
    code, res = await outcome(svc.create_request(db, HR, fx.payload(emp=fx.b, new_position_id=fx.b["position_id"],
                                                                     new_basic_salary=fx.b["basic_salary"], new_department_id=fx.other_dept_b,
                                                                     effective_date=eff3, decision_number="QD-IT-006"), t2))
    check("Nhân viên thử việc được điều chuyển, HR duyệt luôn", code == 200 and res["request_type"] == "TRANSFER" and res["auto_approved"], res)
    if code == 200:
        tam = await _row(db, "SELECT * FROM contract_amendments WHERE promotion_request_id = :r", r=res["request_id"])
        check("Phụ lục điều chuyển chỉ đổi phòng ban", tam and tam["department_id"] == fx.other_dept_b and tam["position_id"] is None and tam["basic_salary"] is None, tam)
        code, _ = await outcome(svc.cancel_request(db, HR, res["request_id"], "Huỷ điều chuyển"))
        check("Huỷ đề xuất APPROVED: phụ lục nháp bị huỷ theo",
              code == 200 and await _scalar(db, "SELECT status FROM contract_amendments WHERE amendment_id = :i", i=tam["amendment_id"]) == "CANCELLED")
    return results


def test_promotion_workflow():
    url = validated_async_url()
    asyncio.run(_run(url))


def test_promotion_appointment_precedes_payroll():
    asyncio.run(_run_split_appointment(validated_async_url()))


def test_probation_transfer_before_contract_expires():
    asyncio.run(_run_probation_transfer(validated_async_url()))


def test_unfinished_promotions_expire_after_appointment():
    asyncio.run(_run_expiration(validated_async_url()))


async def _run_expiration(url):
    async with session_scope(url) as db:
        try:
            fx = await load_fixtures(db)
        except NoFixture as exc:
            pytest.skip(str(exc))
        deadline = fx.eff1.replace(day=15)
        pending = await svc.create_request(db, fx.HR, fx.payload(appointment_date=deadline), fx.today)
        approved = await svc.create_request(db, fx.DIRECTOR, fx.payload(
            emp=fx.b, new_position_id=fx.new_position_b, appointment_date=deadline,
        ), fx.today)
        amendment_id = approved["amendment"]["amendment_id"]
        await svc.set_amendment_file(db, fx.HR, amendment_id, "/uploads/signed.pdf")
        await svc.apply_due_requests(db, deadline)
        for result in (pending, approved):
            assert await _scalar(db, "SELECT status FROM promotion_requests WHERE request_id = :r", r=result["request_id"]) == result["status"]

        await svc.apply_due_requests(db, deadline + timedelta(days=1))
        for result, reason in ((pending, "chưa được duyệt"), (approved, "chưa kích hoạt")):
            request_id = result["request_id"]
            row = await _row(db, "SELECT status, cancel_reason FROM promotion_requests WHERE request_id = :r", r=request_id)
            assert row["status"] == "CANCELLED" and reason in row["cancel_reason"]
            assert await _scalar(db, """
                SELECT count(*) FROM audit_logs
                WHERE action = 'PROMOTION_CANCELLED' AND entity_name = 'promotion_request'
                  AND entity_id = :r AND user_id IS NULL
            """, r=str(request_id)) == 1
        assert await _scalar(db, "SELECT status FROM contract_amendments WHERE amendment_id = :a", a=amendment_id) == "CANCELLED"


async def _run_probation_transfer(url):
    async with session_scope(url) as db:
        try:
            fx = await load_fixtures(db)
        except NoFixture as exc:
            pytest.skip(str(exc))
        employee_id = fx.a["employee_id"]
        today = fx.eff1.replace(day=10)
        transfer_date = today.replace(day=15)
        await db.execute(text("SET LOCAL app.allow_contract_term_edit = 'on'"))
        await db.execute(text("UPDATE contracts SET contract_type = 'PROBATION', end_date = :d WHERE contract_id = :c"),
                         {"d": today.replace(day=19), "c": fx.a["contract_id"]})
        await db.execute(text("SET LOCAL app.allow_contract_term_edit = 'off'"))
        await db.execute(text("UPDATE employees SET employment_status = 'PROBATION' WHERE employee_id = :e"), {"e": employee_id})
        eligibility = await svc.describe_eligibility(db, fx.HR, employee_id, today=today)
        assert eligibility["can_transfer"] and not eligibility["can_change_position"]
        _, amendment_id = await drive(db, fx, fx.payload(
            effective_date=None, transfer_date=transfer_date, new_position_id=fx.a["position_id"],
            new_department_id=fx.other_dept, new_basic_salary=fx.a["basic_salary"],
        ), today=today, apply_on=transfer_date)
        amendment = await _row(db, "SELECT effective_date, basic_salary FROM contract_amendments WHERE amendment_id = :a", a=amendment_id)
        assert amendment == {"effective_date": transfer_date, "basic_salary": None}
        assert await _scalar(db, "SELECT department_id FROM employees WHERE employee_id = :e", e=employee_id) == fx.other_dept


async def _run_split_appointment(url):
    async with session_scope(url) as db:
        try:
            fx = await load_fixtures(db)
        except NoFixture as exc:
            pytest.skip(str(exc))
        employee_id, old_position = fx.a["employee_id"], fx.a["position_id"]
        await db.execute(text("UPDATE stores SET manager_employee_id = NULL WHERE store_id = :s"), {"s": fx.a["store_id"]})
        appointment = fx.eff1.replace(day=15)
        payroll_date = fx.eff2
        roles_before = await roles_of(db, employee_id)
        request_id, amendment_id = await drive(db, fx, fx.payload(
            effective_date=None, appointment_date=appointment, new_position_id=fx.store_mgr,
        ))
        assert await _scalar(db, "SELECT effective_date FROM contract_amendments WHERE amendment_id = :a", a=amendment_id) == payroll_date
        eligibility = await svc.describe_eligibility(db, fx.HR, employee_id, today=fx.today)
        assert eligibility["open_request"] == {"request_id": request_id, "status": "SIGNED"}
        assert not any(r["request_id"] == request_id for r in await svc.apply_due_requests(db, appointment - timedelta(days=1)))
        assert await roles_of(db, employee_id) == roles_before
        assert await _scalar(
            db, "SELECT basic_salary FROM fn_contract_effective_terms(:c, :d)",
            c=fx.a["contract_id"], d=payroll_date,
        ) == fx.a["basic_salary"]
        assert any(r["applied"] for r in await svc.apply_due_requests(db, appointment) if r["request_id"] == request_id)
        assert "STORE_MANAGER" in await roles_of(db, employee_id)
        assert await _scalar(db, "SELECT fn_employee_position_at(:e, :d)", e=employee_id, d=appointment) == fx.store_mgr
        while_waiting = await svc.describe_eligibility(db, fx.HR, employee_id, today=payroll_date - timedelta(days=1))
        assert not while_waiting["can_transfer"]
        assert while_waiting["open_request"] == {
            "request_id": request_id, "status": "APPLIED", "payroll_effective_date": payroll_date,
        }
        with pytest.raises(HTTPException) as blocked:
            await svc.create_request(db, fx.HR, fx.payload(
                effective_date=None, transfer_date=appointment + timedelta(days=1),
                new_position_id=fx.store_mgr, new_basic_salary=fx.raise_salary, new_store_id=fx.other_store,
            ), appointment + timedelta(days=1))
        assert blocked.value.status_code == 409
        on_payroll_date = await svc.describe_eligibility(db, fx.HR, employee_id, today=payroll_date)
        assert on_payroll_date["can_transfer"] and on_payroll_date["open_request"] is None

        for day, position, salary in [
            (payroll_date - timedelta(days=1), old_position, fx.a["basic_salary"]),
            (payroll_date, fx.store_mgr, fx.raise_salary),
        ]:
            assert await _scalar(db, "SELECT fn_payroll_position_at(:e, :d)", e=employee_id, d=day) == position
            assert await _scalar(
                db, "SELECT basic_salary FROM fn_payroll_contract(:e, CAST(:d AS date), CAST(:d AS date))",
                e=employee_id, d=day,
            ) == salary


async def _run(url):
    async with session_scope(url) as db:
        try:
            results = await run_workflow_checks(db, date.today())
        except NoFixture as exc:
            pytest.skip(str(exc))
    failed = [f"{name}: {detail}" for name, ok, detail in results if not ok]
    assert not failed, "\n".join(failed)
