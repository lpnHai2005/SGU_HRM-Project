"""Quy tắc thuần của quy trình đề xuất thăng chức: ngày hiệu lực, phân loại, và các kiểm tra chạy trước khi chạm DB."""
import asyncio
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.core import promotion_service as svc

HR = {"user_id": 1, "employee_id": 7, "roles": ["HR_MANAGER"]}
DIRECTOR = {"user_id": 2, "employee_id": 8, "roles": ["DIRECTOR"]}
STAFF = {"user_id": 3, "employee_id": 9, "roles": ["EMPLOYEE"]}


def run(coro):
    return asyncio.run(coro)


def payload(**overrides):
    data = dict(employee_id=5, new_position_id=3, effective_date=date(2026, 12, 1),
                decision_number="QĐ-001", reason="Hoàn thành tốt KPI")
    data.update(overrides)
    return data


def status_of(coro):
    with pytest.raises(HTTPException) as exc:
        run(coro)
    return exc.value.status_code


# ---------- ngày hiệu lực ----------

@pytest.mark.parametrize("today,expected", [
    (date(2026, 11, 29), date(2026, 12, 1)),
    (date(2026, 12, 1), date(2027, 1, 1)),
    (date(2026, 12, 31), date(2027, 1, 1)),
    (date(2027, 1, 31), date(2027, 2, 1)),
])
def test_first_of_next_month(today, expected):
    assert svc.first_of_next_month(today) == expected


def test_effective_window_closes_at_the_end_of_the_effective_month():
    eff = date(2026, 12, 1)
    assert svc.in_effective_window(eff, date(2026, 11, 20))
    assert svc.in_effective_window(eff, date(2026, 12, 1))
    assert svc.in_effective_window(eff, date(2026, 12, 31))
    assert not svc.in_effective_window(eff, date(2027, 1, 1))


# ---------- phân loại ----------

def test_classification():
    assert svc.classify(2, 2, Decimal("10000000"), Decimal("10000000")) == svc.TRANSFER
    assert svc.classify(2, 3, Decimal("10000000"), Decimal("10000000")) == svc.PROMOTION   # đổi chức vụ giữ lương
    assert svc.classify(2, 3, Decimal("10000000"), Decimal("12000000")) == svc.PROMOTION
    assert svc.classify(2, 2, Decimal("10000000"), Decimal("11000000")) == svc.PROMOTION   # chỉ tăng lương
    assert svc.classify(3, 2, Decimal("12000000"), Decimal("10000000")) == svc.DEMOTION
    assert svc.classify(2, 2, 10000000.0, "9000000") == svc.DEMOTION                        # kiểu số khác nhau


# ---------- chặn trước khi chạm DB (db=None) ----------

def test_request_requires_hr_or_director():
    assert status_of(svc.create_request(None, STAFF, payload())) == 403


def test_cannot_request_for_yourself():
    assert status_of(svc.create_request(None, HR, payload(employee_id=7))) == 403


@pytest.mark.parametrize("overrides", [
    {"decision_number": ""}, {"decision_number": "   "}, {"decision_number": "Q" * 51},
    {"reason": ""}, {"reason": "x" * 256},
    {"effective_date": date(2026, 12, 2)},
])
def test_request_field_validation(overrides):
    assert status_of(svc.create_request(None, HR, payload(**overrides))) == 422


def test_only_director_approves_or_rejects():
    assert status_of(svc.approve_request(None, HR, 1)) == 403
    assert status_of(svc.reject_request(None, HR, 1, "lý do")) == 403


def test_rejection_requires_a_reason():
    assert status_of(svc.reject_request(None, DIRECTOR, 1, "   ")) == 422


def test_amendment_actions_require_hr_or_director():
    assert status_of(svc.activate_amendment(None, STAFF, 1)) == 403
    assert status_of(svc.set_amendment_file(None, STAFF, 1, "/uploads/x.pdf")) == 403
    assert status_of(svc.cancel_request(None, STAFF, 1)) == 403


def test_direct_promotion_helpers_still_protect_directors():
    class Db:
        async def execute(self, stmt, params=None):
            sql = str(stmt)

            class R:
                def scalar(self_inner):
                    if "FROM positions" in sql:
                        return {1: "DIRECTOR", 2: "SALES"}[params["id"]]
                    return {10: "BGD", 12: "BOD", 11: "SALES"}[params["id"]]
            return R()

    with pytest.raises(HTTPException) as exc:
        run(svc.ensure_can_change_current(Db(), HR, 1, 11))
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException):
        run(svc.ensure_can_change_current(Db(), HR, 2, 10))
    with pytest.raises(HTTPException) as exc:   # mã Ban Giám đốc đang dùng trong DB là BOD
        run(svc.ensure_can_change_current(Db(), HR, 2, 12))
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException):
        run(svc.ensure_can_assign(Db(), HR, 2, 12))
    run(svc.ensure_can_assign(Db(), DIRECTOR, 1, 12))
    run(svc.ensure_can_change_current(Db(), HR, 2, 11))
    run(svc.ensure_can_change_current(Db(), DIRECTOR, 1, 10))


# ---------- PDF phụ lục ----------

def test_amendment_pdf_lists_only_changed_terms_and_renders():
    from app.core.amendment_pdf import build_changes, generate_amendment_pdf

    amendment = {"amendment_number": "PL-2026-0001", "effective_date": date(2026, 12, 1), "decision_number": "QĐ-001",
                 "position_id": 3, "position_name": "Trưởng nhóm bán hàng", "department_id": None, "store_id": None,
                 "basic_salary": Decimal("12000000"), "insurance_salary": Decimal("12000000")}
    old = {"position_name": "Nhân viên bán hàng", "basic_salary": Decimal("10000000"), "insurance_salary": Decimal("10000000")}
    rows = build_changes(amendment, old)
    assert [r[0] for r in rows] == ["Chức vụ", "Lương cơ bản", "Lương đóng bảo hiểm"]
    assert rows[1][1:] == ["10.000.000 đồng", "12.000.000 đồng"]

    pdf = generate_amendment_pdf(
        amendment, {"contract_number": "HD-2026-0001", "signed_date": date(2026, 1, 5)},
        {"full_name": "Nguyễn Văn An", "employee_code": "TZ-010"}, old, {"name": "TechZone"})
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000
