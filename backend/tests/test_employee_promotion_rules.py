"""Quy tắc thăng chức / điều chuyển (P0): điều kiện hợp đồng, bảo vệ Giám đốc, cửa hàng trưởng, audit.

Dùng DB giả trong bộ nhớ, khớp câu SQL theo đoạn text, nên chạy được không cần PostgreSQL.
Kiểm tra cả việc bị từ chối thì KHÔNG ghi gì xuống DB.
"""
import asyncio

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints import employees

HR = {"user_id": 1, "employee_id": 99, "roles": ["HR_MANAGER"]}
DIRECTOR = {"user_id": 2, "employee_id": 98, "roles": ["DIRECTOR"]}

POSITIONS = {1: "DIRECTOR", 2: "SALES", 3: "SALES_LEAD", 4: "STORE_MGR"}
DEPARTMENTS = {10: "BGD", 11: "SALES", 12: "OPS"}


class _Res:
    def __init__(self, rows=None, value=None, values=None):
        self._rows, self._value, self._values = rows or [], value, values or []

    def mappings(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)

    def scalar(self):
        return self._value

    def scalar_one_or_none(self):
        return self._value

    def scalars(self):
        return _Scalars(self._values)


class _Scalars:
    def __init__(self, values):
        self._values = values

    def all(self):
        return list(self._values)


class FakeDb:
    def __init__(self, *, status="ACTIVE", position_id=2, department_id=11, store_id=1,
                 contracts=("FIXED_1_YEAR",), pending_resignation=False, decisions=(),
                 stores=None, user_id=50, cleared=()):
        self.emp = {"position_id": position_id, "department_id": department_id,
                    "store_id": store_id, "employment_status": status}
        self.contracts = list(contracts)
        self.pending_resignation = pending_resignation
        self.decisions = {d.lower() for d in decisions}
        self.stores = stores or {
            1: {"store_name": "Q1", "is_active": True, "manager_employee_id": None,
                "manager_name": None, "manager_status": None},
            2: {"store_name": "Q3", "is_active": True, "manager_employee_id": None,
                "manager_name": None, "manager_status": None},
        }
        self.user_id = user_id
        self.cleared = list(cleared)
        self.writes = []

    async def commit(self):
        pass

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        params = params or {}
        if sql.startswith(("INSERT", "UPDATE", "DELETE")):
            self.writes.append((sql, params))
        if "FROM employees WHERE employee_id = :id FOR UPDATE" in sql:
            return _Res(rows=[self.emp])
        if "SELECT position_code FROM positions" in sql:
            return _Res(value=POSITIONS.get(params["id"]))
        if "SELECT department_code FROM departments" in sql:
            return _Res(value=DEPARTMENTS.get(params["id"]))
        if "SELECT 1 FROM departments" in sql:
            return _Res(value=1 if params["id"] in DEPARTMENTS else None)
        if "SELECT is_active FROM stores" in sql:
            store = self.stores.get(params["id"])
            return _Res(value=store["is_active"] if store else None)
        if "SELECT contract_type FROM contracts" in sql:
            return _Res(values=self.contracts)
        if "FROM resignation_requests" in sql:
            return _Res(value=1 if self.pending_resignation else None)
        if "FROM position_histories WHERE lower(decision_number)" in sql:
            return _Res(value=1 if params["d"].lower() in self.decisions else None)
        if "FROM stores s LEFT JOIN employees m" in sql:
            store = self.stores.get(params["sid"])
            return _Res(rows=[store] if store else [])
        if "UPDATE work_schedules" in sql:
            return _Res(rows=[])
        if "UPDATE stores SET manager_employee_id = NULL" in sql:
            return _Res(values=self.cleared)
        if "SELECT user_id FROM users" in sql:
            return _Res(value=self.user_id)
        if "SELECT role_id FROM roles" in sql:
            return _Res(value=2)
        return _Res()

    def wrote(self, fragment):
        return any(fragment in sql for sql, _ in self.writes)


@pytest.fixture
def audit(monkeypatch):
    calls = []

    async def fake_audit(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(employees, "record_audit_log", fake_audit)
    return calls


def promote(db, user=HR, **overrides):
    args = dict(employee_id=5, new_position_id=3, new_store_id=None, new_department_id=None,
                decision_number="QĐ-001", reason="Hoàn thành tốt KPI", current_user=user, db=db)
    args.update(overrides)
    return asyncio.run(employees.promote_employee(**args))


def rejected(db, status_code, **kwargs):
    with pytest.raises(HTTPException) as exc:
        promote(db, **kwargs)
    assert exc.value.status_code == status_code
    assert db.writes == [], "bị từ chối thì không được ghi DB"
    return exc.value.detail


# ---------- điều kiện nhân viên / hợp đồng ----------

def test_official_contract_employee_can_be_promoted_and_audited(audit):
    db = FakeDb()
    assert promote(db)["new_position_id"] == 3
    assert db.wrote("INSERT INTO position_histories")
    assert audit[0]["action"] == "EMPLOYEE_PROMOTED"
    assert audit[0]["entity_id"] == "5"
    assert audit[0]["new_values"]["decision_number"] == "QĐ-001"
    assert audit[0]["old_values"]["position_id"] == 2


@pytest.mark.parametrize("status", ["RESIGNED", "TERMINATED"])
def test_left_employee_cannot_be_promoted_or_transferred(status):
    rejected(FakeDb(status=status), 409)
    rejected(FakeDb(status=status), 409, new_position_id=2, new_store_id=2)


def test_on_leave_employee_is_blocked_until_effective_date_is_supported():
    rejected(FakeDb(status="ON_LEAVE"), 409)


def test_employee_without_active_contract_cannot_be_promoted():
    rejected(FakeDb(contracts=()), 409)
    rejected(FakeDb(contracts=()), 409, new_position_id=2, new_store_id=2)


def test_probation_employee_cannot_change_position():
    detail = rejected(FakeDb(status="PROBATION", contracts=("PROBATION",)), 409)
    assert "thử việc" in detail


def test_active_status_but_only_probation_contract_cannot_change_position():
    rejected(FakeDb(status="ACTIVE", contracts=("PROBATION",)), 409)


def test_probation_employee_can_still_be_transferred(audit):
    db = FakeDb(status="PROBATION", contracts=("PROBATION",))
    promote(db, new_position_id=2, new_store_id=2)  # giữ chức vụ, đổi cửa hàng
    assert db.wrote("UPDATE employees")
    assert audit[0]["action"] == "EMPLOYEE_TRANSFERRED"


def test_pending_resignation_blocks_promotion():
    rejected(FakeDb(pending_resignation=True), 409)


# ---------- số quyết định / lý do ----------

@pytest.mark.parametrize("value", [None, "", "   "])
def test_decision_number_is_required(value):
    rejected(FakeDb(), 422, decision_number=value)


def test_decision_number_and_reason_length_limits_match_columns():
    rejected(FakeDb(), 422, decision_number="Q" * 51)
    rejected(FakeDb(), 422, reason="x" * 256)
    rejected(FakeDb(), 422, reason="  ")


def test_decision_number_cannot_be_reused_case_insensitively():
    rejected(FakeDb(decisions=("QĐ-001",)), 409, decision_number="qđ-001")


# ---------- bảo vệ Giám đốc ----------

def test_hr_cannot_change_director_position_or_bgd_member():
    rejected(FakeDb(position_id=1, department_id=10), 403)
    rejected(FakeDb(position_id=2, department_id=10), 403, new_position_id=3)


def test_director_can_change_director_position(audit):
    db = FakeDb(position_id=1, department_id=10)
    promote(db, user=DIRECTOR, new_position_id=3, new_department_id=11)
    assert db.wrote("UPDATE employees")


# ---------- cửa hàng trưởng ----------

def test_store_manager_must_belong_to_a_store():
    rejected(FakeDb(store_id=None), 400, new_position_id=4)


def test_store_cannot_have_two_managers():
    stores = {1: {"store_name": "Q1", "is_active": True, "manager_employee_id": 77,
                  "manager_name": "Lê Văn C", "manager_status": "ACTIVE"}}
    detail = rejected(FakeDb(stores=stores), 409, new_position_id=4)
    assert "Lê Văn C" in detail


def test_manager_who_already_left_does_not_block_new_manager(audit):
    stores = {1: {"store_name": "Q1", "is_active": True, "manager_employee_id": 77,
                  "manager_name": "Lê Văn C", "manager_status": "RESIGNED"}}
    db = FakeDb(stores=stores)
    promote(db, new_position_id=4)
    assert db.wrote("UPDATE stores SET manager_employee_id = :id")


def test_promoting_to_store_manager_assigns_store_and_keeps_other_roles(audit):
    db = FakeDb()
    promote(db, new_position_id=4)
    assigned = [p for sql, p in db.writes if "UPDATE stores SET manager_employee_id = :id" in sql]
    assert assigned == [{"id": 5, "sid": 1}]
    assert audit[0]["new_values"]["store_manager_assigned_store_id"] == 1
    # Không còn xoá sạch user_roles, chỉ thêm STORE_MANAGER và gỡ riêng EMPLOYEE
    assert not any("DELETE FROM user_roles WHERE user_id" in sql for sql, _ in db.writes)
    assert db.wrote("INSERT INTO user_roles")
    assert any("DELETE FROM user_roles ur" in sql and "'EMPLOYEE'" in sql for sql, _ in db.writes)


def test_leaving_store_manager_position_clears_store_manager_pointer(audit):
    db = FakeDb(position_id=4, cleared=[1])
    promote(db, new_position_id=2)
    assert audit[0]["new_values"]["store_manager_cleared_store_ids"] == [1]
    assert audit[0]["new_values"]["store_manager_assigned_store_id"] is None
    assert not db.wrote("UPDATE stores SET manager_employee_id = :id")
