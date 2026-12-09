import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1.endpoints.employees import router
from app.core.database import get_db


@pytest.fixture
def request_history():
    with sqlite3.connect(":memory:", check_same_thread=False) as connection:
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            CREATE TABLE employees (employee_id INTEGER, store_id INTEGER, employment_status TEXT, resignation_date TEXT);
            CREATE TABLE positions (position_id INTEGER, position_name TEXT);
            CREATE TABLE departments (department_id INTEGER, department_name TEXT);
            CREATE TABLE stores (store_id INTEGER, store_name TEXT);
            CREATE TABLE promotion_requests (request_id INTEGER, request_type TEXT);
            CREATE TABLE resignation_requests (
                resignation_id INTEGER, employee_id INTEGER, status TEXT, submitted_date TEXT,
                approved_last_working_date TEXT, requested_last_working_date TEXT
            );
            CREATE TABLE contracts (
                contract_id INTEGER, employee_id INTEGER, status TEXT, termination_date TEXT, end_date TEXT
            );
            CREATE TABLE position_histories (
                history_id INTEGER, employee_id INTEGER, effective_date TEXT,
                decision_number TEXT, reason TEXT, promotion_request_id INTEGER,
                old_position_id INTEGER, new_position_id INTEGER,
                old_department_id INTEGER, new_department_id INTEGER,
                old_store_id INTEGER, new_store_id INTEGER
            );
            INSERT INTO employees VALUES
                (1, 1, 'RESIGNED', '2025-03-01'), (2, 2, 'TERMINATED', '2025-04-01'),
                (3, 1, 'ACTIVE', NULL), (4, 1, 'RESIGNED', '2025-06-01');
            INSERT INTO resignation_requests VALUES
                (10, 1, 'APPROVED', '2025-01-01', '2025-03-01', '2025-02-01'),
                (11, 1, 'PENDING', '2025-02-01', NULL, '2025-03-01'),
                (12, 4, 'APPROVED', '2025-01-01', '2025-02-01', '2025-02-01');
            INSERT INTO contracts VALUES
                (20, 1, 'TERMINATED', '2025-03-01', NULL),
                (21, 2, 'TERMINATED', '2025-04-01', NULL),
                (22, 2, 'TERMINATED', '2025-05-01', NULL),
                (23, 2, 'EXPIRED', NULL, '2025-04-01');
            INSERT INTO positions VALUES (1, 'Nhân viên'), (2, 'Cửa hàng trưởng');
            INSERT INTO departments VALUES (1, 'Bán hàng'), (2, 'Vận hành');
            INSERT INTO stores VALUES (1, 'Chi nhánh 1'), (2, 'Chi nhánh 2');
            INSERT INTO promotion_requests VALUES (8, 'TRANSFER');
            INSERT INTO position_histories VALUES
                (1, 1, '2024-01-01', 'QD-01', 'Bổ nhiệm', NULL, 1, 2, NULL, NULL, 2, 2),
                (2, 1, '2025-01-01', 'QD-02', 'Điều chuyển', 8, 2, 2, 1, 2, 2, 1),
                (3, 2, '2025-02-01', 'QD-03', NULL, NULL, 1, 2, 1, 1, 2, 2);
        """)

        class HistoryDatabase:
            async def execute(self, query, params):
                self.rows = connection.execute(str(query), params).fetchall()
                return self

            def mappings(self):
                return self

            def all(self):
                return self.rows

            def one_or_none(self):
                return self.rows[0] if self.rows else None

        app = FastAPI()
        app.include_router(router, prefix="/employees")
        app.dependency_overrides[get_db] = HistoryDatabase

        with TestClient(app) as client:
            def get(employee_id, role, store_id=None, *, include_departure=False):
                app.dependency_overrides[get_current_user] = lambda: {"roles": [role], "store_id": store_id}
                params = {"include_departure": "true"} if include_departure else None
                return client.get(f"/employees/{employee_id}/work-history", params=params)

            yield get


def test_hr_sees_recent_changes_first_and_legacy_entries(request_history):
    response = request_history(1, "HR_MANAGER")
    assert response.status_code == 200
    recent, legacy = response.json()
    assert [recent["history_id"], legacy["history_id"]] == [2, 1]
    assert recent["request_type"] == "TRANSFER"
    assert recent["old_store_name"] == "Chi nhánh 2"
    assert recent["new_department_name"] == "Vận hành"
    assert recent["store_changed"] and recent["department_changed"]
    assert not recent["position_changed"]
    assert recent["promotion_request_id"] == 8
    assert legacy["decision_number"] == "QD-01"
    assert legacy["request_type"] is None


def test_store_manager_sees_only_own_store_and_general_history(request_history):
    assert request_history(2, "STORE_MANAGER", 1).status_code == 404
    response = request_history(1, "STORE_MANAGER", 1)
    assert response.status_code == 200
    assert all(
        entry[field] is None
        for entry in response.json()
        for field in ("decision_number", "reason", "promotion_request_id")
    )


def test_employee_access_and_empty_history(request_history):
    assert request_history(1, "EMPLOYEE", 1).status_code == 403
    assert request_history(99, "DIRECTOR").status_code == 404
    response = request_history(3, "DIRECTOR")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize("employee_id, status, date, reference_id", [
    (1, "RESIGNED", "2025-03-01", 10),
    (2, "TERMINATED", "2025-04-01", 21),
    (4, "RESIGNED", "2025-06-01", None),
])
def test_departure_links_only_to_matching_history(request_history, employee_id, status, date, reference_id):
    response = request_history(employee_id, "HR_MANAGER", include_departure=True)
    assert response.status_code == 200
    assert response.json()["departure"] == {"status": status, "date": date, "reference_id": reference_id}


def test_departure_respects_store_scope_and_detail_permissions(request_history):
    assert request_history(2, "STORE_MANAGER", 1, include_departure=True).status_code == 404
    response = request_history(1, "STORE_MANAGER", 1, include_departure=True)
    assert response.json()["departure"] == {"status": "RESIGNED", "date": None, "reference_id": None}
    response = request_history(3, "DIRECTOR", include_departure=True)
    assert response.json() == {"entries": [], "departure": None}
