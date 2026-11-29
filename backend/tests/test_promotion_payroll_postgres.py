"""Phụ lục + chức vụ theo kỳ đi vào bảng lương thật (sp_generate_monthly_payroll), và gia hạn kế thừa phụ lục.

- scenario_payroll: kỳ trước ngày hiệu lực giữ nguyên kết quả cũ kể cả khi tính lại sau khi đã đổi chức vụ;
  kỳ từ ngày hiệu lực dùng lương hợp đồng mới, lương đóng bảo hiểm mới và phụ cấp chức danh mới.
- scenario_renew: hợp đồng gia hạn mang điều khoản sau phụ lục.
"""
import asyncio
from datetime import date, timedelta
from unittest import mock

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from promotion_pg import (
    Checks, NoFixture, add_months, load_fixtures, row, scalar, session_scope, validated_async_url,
)

OLD_ALLOWANCE, NEW_ALLOWANCE = 1_000_000, 3_000_000
PAYROLL_FIELDS = ("contract_salary", "total_allowances", "total_insurance", "gross_income", "net_salary")


async def _calc(db, hr_user_id, employee_id, period):
    """Tính lại lương một nhân viên; trả (snapshot, lỗi)."""
    try:
        async with db.begin_nested():
            await db.execute(text("CALL sp_generate_monthly_payroll(:p, :hr, :e)"), {"p": period, "hr": hr_user_id, "e": employee_id})
    except DBAPIError as exc:
        return None, str(exc.orig).splitlines()[0]
    snap = await row(db, f"SELECT payroll_id, {', '.join(PAYROLL_FIELDS)} FROM payrolls WHERE employee_id = :e AND salary_period = :p",
                     e=employee_id, p=period)
    if snap:
        snap["position_allowance"] = await scalar(
            db, "SELECT amount FROM payroll_details WHERE payroll_id = :i AND item_code = 'POSITION_ALLOWANCE'", i=snap["payroll_id"])
    return snap, None


async def scenario_payroll(db, fx, c: Checks):
    periods = (await db.execute(text("SELECT DISTINCT salary_period FROM payrolls ORDER BY 1"))).scalars().all()
    if len(periods) < 2:
        raise NoFixture("cần ít nhất 2 kỳ lương trong DB")
    first_day = lambda p: date(int(p[:4]), int(p[5:7]), 1)
    emp = await row(db, """
        SELECT e.employee_id, e.position_id, c.contract_id, c.basic_salary
        FROM employees e JOIN contracts c ON c.employee_id = e.employee_id
        WHERE e.employment_status = 'ACTIVE' AND c.status = 'ACTIVE' AND c.contract_type <> 'PROBATION'
          AND c.basic_salary IS NOT NULL AND c.start_date <= :start AND (c.end_date IS NULL OR c.end_date >= :end)
          AND e.position_id NOT IN (SELECT position_id FROM positions WHERE position_code IN ('DIRECTOR'))
          AND EXISTS (SELECT 1 FROM payrolls p WHERE p.employee_id = e.employee_id AND p.salary_period IN (:p1, :p2))
        ORDER BY e.employee_id LIMIT 1
    """, start=first_day(periods[0]), end=add_months(first_day(periods[-1]), 1) - timedelta(days=1), p1=periods[0], p2=periods[-1])
    if not emp:
        raise NoFixture("không có nhân viên có hợp đồng phủ các kỳ lương")
    E, old_pos = emp["employee_id"], emp["position_id"]
    hr = fx.HR["user_id"]

    # Chọn 2 kỳ tính lại được (DB hiện có kỳ lỗi sẵn từ trước, không liên quan phụ lục)
    usable = {}
    for period in periods:
        snap, err = await _calc(db, hr, E, period)
        if snap:
            usable[period] = snap
    if len(usable) < 2:
        raise NoFixture(f"không đủ 2 kỳ tính lại được: {sorted(usable)}")
    before_period, after_period = sorted(usable)[0], sorted(usable)[-1]
    baseline_before, baseline_after = usable[before_period], usable[after_period]
    effective = first_day(after_period)

    new_pos = await scalar(db, """SELECT position_id FROM positions WHERE position_id <> :p
                                  AND position_code NOT IN ('DIRECTOR', 'STORE_MGR', 'ADMIN_SYS') ORDER BY position_id LIMIT 1""", p=old_pos)
    await db.execute(text("UPDATE positions SET position_allowance = :a WHERE position_id = :p"), {"a": OLD_ALLOWANCE, "p": old_pos})
    await db.execute(text("UPDATE positions SET position_allowance = :a WHERE position_id = :p"), {"a": NEW_ALLOWANCE, "p": new_pos})
    baseline_before, _ = await _calc(db, hr, E, before_period)       # tính lại với phụ cấp chuẩn hoá
    baseline_after, _ = await _calc(db, hr, E, after_period)
    c.check("Baseline: phụ cấp chức danh cũ ở cả hai kỳ",
            baseline_before["position_allowance"] == OLD_ALLOWANCE and baseline_after["position_allowance"] == OLD_ALLOWANCE,
            (baseline_before["position_allowance"], baseline_after["position_allowance"]))

    # Thăng chức hiệu lực từ ngày 1 của kỳ sau (như P2 sẽ ghi): lịch sử + phụ lục + hồ sơ
    raise_by = 1_000_000
    await db.execute(text("""INSERT INTO position_histories (employee_id, old_position_id, new_position_id, decision_number, effective_date, reason)
                             VALUES (:e, :o, :n, 'QD-PAY-001', :d, 'kiểm thử lương')"""), {"e": E, "o": old_pos, "n": new_pos, "d": effective})
    await db.execute(text("UPDATE employees SET position_id = :n WHERE employee_id = :e"), {"n": new_pos, "e": E})
    await db.execute(text("""INSERT INTO contract_amendments (amendment_number, contract_id, position_id, basic_salary, insurance_salary, effective_date)
                             VALUES ('PL-2099-0501', :c, :p, :s, :s, :d)"""),
                     {"c": emp["contract_id"], "p": new_pos, "s": emp["basic_salary"] + raise_by, "d": effective})
    await db.execute(text("UPDATE contract_amendments SET status = 'ACTIVE', file_url = '/uploads/x.pdf' WHERE amendment_number = 'PL-2099-0501'"))

    # Kỳ trước ngày hiệu lực: tính lại vẫn ra kết quả cũ dù hồ sơ đã sang chức vụ mới
    again_before, err = await _calc(db, hr, E, before_period)
    diffs = {f: (baseline_before[f], again_before[f]) for f in (*PAYROLL_FIELDS, "position_allowance") if again_before and baseline_before[f] != again_before[f]}
    c.check("Tính lại kỳ trước ngày hiệu lực ra đúng kết quả cũ", again_before is not None and not diffs, diffs or err)

    # Kỳ từ ngày hiệu lực: lương hợp đồng + lương đóng BH + phụ cấp chức danh mới
    new_after, err = await _calc(db, hr, E, after_period)
    c.check("Kỳ hiệu lực tính lại được", new_after is not None, err)
    if new_after:
        c.check("Kỳ hiệu lực: phụ cấp chức danh theo chức vụ mới", new_after["position_allowance"] == NEW_ALLOWANCE, new_after["position_allowance"])
        c.check("Kỳ hiệu lực: lương hợp đồng tăng theo phụ lục",
                new_after["contract_salary"] > baseline_after["contract_salary"], (baseline_after["contract_salary"], new_after["contract_salary"]))
        c.check("Kỳ hiệu lực: bảo hiểm tính trên lương đóng BH mới",
                new_after["total_insurance"] > baseline_after["total_insurance"], (baseline_after["total_insurance"], new_after["total_insurance"]))
        c.check("Kỳ hiệu lực: tổng thu nhập tăng", new_after["gross_income"] > baseline_after["gross_income"],
                (baseline_after["gross_income"], new_after["gross_income"]))


async def scenario_renew(db, fx, c: Checks):
    from app.api.v1.endpoints import contracts
    from app.core.contract_service import FIXED_TERM_YEARS, ContractService
    from app.schemas.schemas import ContractRenew

    old = await row(db, """
        SELECT c.contract_id, c.contract_type, c.start_date, c.end_date, c.basic_salary, c.position_id, c.department_id
        FROM contracts c
        WHERE c.status = 'ACTIVE' AND c.contract_type LIKE 'FIXED%' AND c.end_date IS NOT NULL AND c.basic_salary IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM contracts n WHERE n.previous_contract_id = c.contract_id AND n.status <> 'CANCELLED')
          AND date_trunc('month', c.end_date)::date >= c.start_date
        ORDER BY c.contract_id LIMIT 1""")
    if not old:
        raise NoFixture("không có hợp đồng xác định thời hạn đang hiệu lực chưa gia hạn")
    other_pos = await scalar(db, "SELECT position_id FROM positions WHERE position_id <> COALESCE(:p, -1) ORDER BY position_id LIMIT 1", p=old["position_id"])
    effective = old["end_date"].replace(day=1)
    raised = old["basic_salary"] + 1_000_000
    await db.execute(text("""INSERT INTO contract_amendments (amendment_number, contract_id, position_id, basic_salary, insurance_salary, effective_date)
                             VALUES ('PL-2099-0601', :c, :p, :s, :s, :d)"""),
                     {"c": old["contract_id"], "p": other_pos, "s": raised, "d": effective})
    await db.execute(text("UPDATE contract_amendments SET status = 'ACTIVE', file_url = '/uploads/x.pdf' WHERE amendment_number = 'PL-2099-0601'"))

    start = old["end_date"] + timedelta(days=1)
    end = ContractService.fixed_term_end_date(start, FIXED_TERM_YEARS[old["contract_type"]])
    user = {"user_id": fx.HR["user_id"], "roles": ["HR_MANAGER"]}

    async def no_pdf(*args, **kwargs):
        return None

    with mock.patch.object(contracts, "_generate_and_save_contract_pdf", no_pdf):
        result = await contracts.renew_contract(old["contract_id"], ContractRenew(new_start_date=start, new_end_date=end), user, db)
    new = await row(db, "SELECT basic_salary, insurance_salary, position_id, department_id FROM contracts WHERE contract_id = :i", i=result["new_contract_id"])
    c.check("Gia hạn mang lương sau phụ lục", new["basic_salary"] == raised and new["insurance_salary"] == raised, new)
    c.check("Gia hạn mang chức vụ sau phụ lục", new["position_id"] == other_pos, new)
    c.check("Gia hạn giữ phòng ban khi phụ lục không đổi", new["department_id"] == old["department_id"], new)

    # Chủ động ghi đè vẫn được ưu tiên hơn điều khoản kế thừa
    await db.execute(text("UPDATE contracts SET status = 'CANCELLED' WHERE contract_id = :i"), {"i": result["new_contract_id"]})
    with mock.patch.object(contracts, "_generate_and_save_contract_pdf", no_pdf):
        result = await contracts.renew_contract(
            old["contract_id"], ContractRenew(new_start_date=start, new_end_date=end, new_basic_salary=old["basic_salary"] + 5_000_000), user, db)
    new = await row(db, "SELECT basic_salary FROM contracts WHERE contract_id = :i", i=result["new_contract_id"])
    c.check("Lương nhập tay khi gia hạn ưu tiên hơn lương kế thừa", new["basic_salary"] == old["basic_salary"] + 5_000_000, new)


SCENARIOS = {"payroll": scenario_payroll, "renew": scenario_renew}


async def run_scenario(name, async_url):
    async with session_scope(async_url) as db:
        fx = await load_fixtures(db)
        checks = Checks()
        await SCENARIOS[name](db, fx, checks)
        return checks


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_promotion_payroll_and_renew(name):
    url = validated_async_url()
    try:
        checks = asyncio.run(run_scenario(name, url))
    except NoFixture as exc:
        pytest.skip(str(exc))
    assert not checks.failures(), "\n".join(checks.failures())
