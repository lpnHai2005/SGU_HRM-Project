import asyncio
from datetime import date, datetime
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints import contracts, resignations
from app.core.attendance import VIETNAM_TZ
from app.schemas.schemas import ContractTerminate


TODAY = date(2026, 12, 5)
TOMORROW = date(2026, 12, 6)
DOCUMENT_URL = "https://example.com/resignation.pdf"


@pytest.fixture
def db(monkeypatch):
    database = AsyncMock()
    database.execute.return_value = Mock(**{
        "mappings.return_value.fetchall.return_value": [],
        "mappings.return_value.first.return_value": {"user_id": 2, "username": "fixture"},
    })
    contract = {"status": "ACTIVE", "employee_id": 3, "start_date": date(2026, 1, 1), "end_date": None}
    monkeypatch.setattr(contracts.ContractService, "check_contract_exists", AsyncMock(return_value=contract))
    monkeypatch.setattr(contracts, "record_audit_log", AsyncMock())
    monkeypatch.setattr(contracts, "local_now", lambda: datetime(2026, 12, 5, 0, 1, tzinfo=VIETNAM_TZ))
    return database


def terminate(db, **overrides):
    payload = ContractTerminate(**{
        "termination_date": TODAY,
        "termination_type": "EMPLOYER_TERMINATION",
        "termination_reason": "Lý do kiểm thử",
        **overrides,
    })
    return asyncio.run(contracts.terminate_contract(4, payload, {"user_id": 5}, db))


@pytest.mark.parametrize("day", [date(2026, 12, 4), TODAY, TOMORROW])
def test_direct_termination_waits_until_effective_date(db, day):
    if day > TODAY:
        with pytest.raises(HTTPException, match="đã đến ngày hiệu lực"):
            terminate(db, termination_date=day, decision_number="QĐ-01")
        db.execute.assert_not_awaited()
        db.commit.assert_not_awaited()
        return

    result = terminate(db, termination_date=day, decision_number="QĐ-01")
    assert result["status"] == result["new_employee_status"] == "TERMINATED"
    assert result["user_account_locked"]


def test_resignation_document_requires_matching_approved_request(db):
    approved = {"approved_last_working_date": TODAY, "attachment_url": DOCUMENT_URL}
    db.execute.side_effect = [
        Mock(**{"mappings.return_value.first.return_value": approved}),
        *([db.execute.return_value] * 4),
    ]
    result = terminate(db, termination_type="EMPLOYEE_RESIGNATION", resignation_id=7)

    lookup, params = db.execute.await_args_list[0].args
    assert "status = 'APPROVED'" in str(lookup)
    assert params == {"employee_id": 3, "contract_id": 4, "resignation_id": 7}
    assert result["termination_document_url"] == DOCUMENT_URL


def test_employer_termination_needs_its_own_proof(db):
    with pytest.raises(HTTPException, match="Bắt buộc phải có giấy tờ"):
        terminate(db, resignation_id=7, termination_reason="Thay cho EMPLOYEE_RESIGNATION")
    db.execute.assert_not_awaited()


def test_approved_future_resignation_cannot_be_applied_early(db):
    db.execute.return_value.mappings.return_value.first.return_value = {
        "approved_last_working_date": TOMORROW,
        "attachment_url": DOCUMENT_URL,
    }
    with pytest.raises(HTTPException, match="đã đến ngày nghỉ đã duyệt"):
        terminate(db, termination_type="EMPLOYEE_RESIGNATION", resignation_id=7)
    db.execute.assert_awaited_once()
    db.commit.assert_not_awaited()


def test_finalize_resignation_waits_for_approved_date(db, monkeypatch):
    monkeypatch.setattr(resignations, "local_now", lambda: datetime(2026, 12, 5, 0, 1, tzinfo=VIETNAM_TZ))
    monkeypatch.setattr(resignations.ResignationService, "get_resignation_or_404", AsyncMock(return_value={
        "status": "APPROVED", "employee_id": 3, "approved_last_working_date": TOMORROW,
    }))
    with pytest.raises(HTTPException, match="đã đến ngày nghỉ đã duyệt"):
        asyncio.run(resignations.finalize_resignation(7, {"user_id": 5}, db))
    db.execute.assert_not_awaited()
