import asyncio
from datetime import date
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints import resignations
from app.schemas.schemas import ResignationCreate


@pytest.mark.parametrize("last_day, accepted", [
    (date(2026, 12, 30), False),
    (date(2027, 1, 2), True),
    (date(2027, 1, 3), True),
])
def test_hr_intake_validates_date_order(last_day, accepted, monkeypatch):
    payload = ResignationCreate(
        employee_id=1,
        contract_id=2,
        submitted_date=date(2027, 1, 2),
        requested_last_working_date=last_day,
        reason="Lý do cá nhân",
    )
    rows = [
        {"employment_status": "ACTIVE"},
        {"employee_id": 1, "status": "ACTIVE"},
        None,
        {"resignation_id": 3},
    ]
    db = AsyncMock()
    db.execute.side_effect = [Mock(**{"mappings.return_value.first.return_value": row}) for row in rows]
    monkeypatch.setattr(resignations, "record_audit_log", AsyncMock())
    current_user = {"user_id": 4}

    if not accepted:
        with pytest.raises(HTTPException) as error:
            asyncio.run(resignations.create_resignation(payload, current_user, db))
        assert error.value.status_code == 400
        assert error.value.detail == "Ngày dự kiến nghỉ việc không được trước ngày nộp đơn"
        db.execute.assert_not_awaited()
        return

    result = asyncio.run(resignations.create_resignation(payload, current_user, db))
    assert result["resignation_id"] == 3
    assert db.execute.await_args.args[1]["requested_last_working_date"] == last_day
    db.commit.assert_awaited_once()
