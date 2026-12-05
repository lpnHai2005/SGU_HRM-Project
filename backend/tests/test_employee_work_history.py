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
            CREATE TABLE employees (employee_id INTEGER, store_id INTEGER);
            CREATE TABLE positions (position_id INTEGER, position_name TEXT);
            CREATE TABLE departments (department_id INTEGER, department_name TEXT);
            CREATE TABLE stores (store_id INTEGER, store_name TEXT);
            CREATE TABLE promotion_requests (request_id INTEGER, request_type TEXT);
            CREATE TABLE position_histories (
                history_id INTEGER, employee_id INTEGER, effective_date TEXT,
                decision_number TEXT, reason TEXT, promotion_request_id INTEGER,
                old_position_id INTEGER, new_position_id INTEGER,
                old_department_id INTEGER, new_department_id INTEGER,
                old_store_id INTEGER, new_store_id INTEGER
            );
            INSERT INTO employees VALUES (1, 1), (2, 2), (3, 1);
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

        app = FastAPI()
        app.include_router(router, prefix="/employees")
        app.dependency_overrides[get_db] = HistoryDatabase

        with TestClient(app) as client:
            def get(employee_id, role, store_id=None):
                app.dependency_overrides[get_current_user] = lambda: {"roles": [role], "store_id": store_id}
                return client.get(f"/employees/{employee_id}/work-history")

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
