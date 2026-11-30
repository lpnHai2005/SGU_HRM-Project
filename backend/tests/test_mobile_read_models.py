from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user, get_db
from app.api.v1.endpoints import reports


def client_for(user, db):
    app = FastAPI()
    app.include_router(reports.router, prefix="/reports")
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def test_hr_can_load_workforce_kpis():
    db = AsyncMock()
    total, pending, attendance = MagicMock(), MagicMock(), MagicMock()
    total.scalar.return_value = 4
    pending.scalar.return_value = 1
    attendance.one.return_value = (3, 1, 2)
    db.execute.side_effect = [total, pending, attendance]

    with client_for({"employee_id": 8, "roles": ["HR_MANAGER"]}, db) as client:
        response = client.get("/reports/dashboard-kpis")

    assert response.status_code == 200
    assert response.json() == {
        "active_employees": 4,
        "pending_leaves": 1,
        "attendance_today": {"checked_in": 3, "late": 1, "working": 2},
    }


def test_store_manager_and_employee_cannot_open_workforce_reports():
    db = AsyncMock()
    for role in ["STORE_MANAGER", "EMPLOYEE"]:
        with client_for({"employee_id": 7, "roles": [role], "store_id": 12}, db) as client:
            assert client.get("/reports/dashboard-kpis").status_code == 403
            assert client.get("/reports/dashboard-stats").status_code == 403
    db.execute.assert_not_awaited()
