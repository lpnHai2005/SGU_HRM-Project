"""Unit tests for payroll policy setting updates without requiring a live database."""
import unittest
from datetime import datetime, timezone

from fastapi import HTTPException

from app.api.v1.endpoints.payrolls import update_payroll_policy_setting
from app.schemas.schemas import PayrollPolicySettingUpdate


class FakeMappingsResult:
    def __init__(self, row=None):
        self._row = row

    def first(self):
        return self._row


class FakeResult:
    def __init__(self, mapping_row=None, rows=None):
        self._mapping_row = mapping_row
        self._rows = rows if rows is not None else []

    def mappings(self):
        return FakeMappingsResult(self._mapping_row)

    def fetchall(self):
        return self._rows


class FakePolicyDatabase:
    def __init__(self, setting_row):
        self.setting_row = dict(setting_row)
        self.updated_val = None
        self.committed = False

    async def execute(self, statement, params=None, **_kwargs):
        sql = str(statement)
        params = params or {}
        if "SELECT * FROM payroll_policy_settings WHERE setting_key" in sql:
            if params.get("key") == self.setting_row["setting_key"]:
                return FakeResult(mapping_row=dict(self.setting_row))
            return FakeResult(mapping_row=None)
        if "UPDATE payroll_policy_settings" in sql:
            self.updated_val = params["val"]
            updated_row = {
                **self.setting_row,
                "numeric_value": params["val"],
                "description": params["desc"],
                "updated_at": datetime.now(timezone.utc),
            }
            return FakeResult(mapping_row=updated_row)
        if "INSERT INTO audit_logs" in sql:
            return FakeResult()
        if "SELECT DISTINCT salary_period FROM payrolls" in sql:
            return FakeResult(rows=[])
        return FakeResult()

    async def commit(self):
        self.committed = True


class PayrollPolicySettingsTests(unittest.IsolatedAsyncioTestCase):
    def _actor(self):
        return {"user_id": 2, "employee_id": 2, "roles": ["HR_MANAGER"]}

    def _bhxh_setting(self):
        return {
            "setting_id": 6,
            "setting_key": "BHXH_EMPLOYEE_RATE",
            "setting_name": "Tỷ lệ đóng BHXH người lao động",
            "setting_group": "INSURANCE",
            "numeric_value": 0.08,
            "unit": "TY_LE",
            "description": "Bảo hiểm Xã hội trích nộp từ lương nhân viên (8%)",
            "is_active": True,
            "updated_at": datetime.now(timezone.utc),
        }

    async def test_percentage_rates_persist_without_double_division(self):
        cases = [
            (0.0, 0.0),
            (0.0005, 0.0005),
            (0.08, 0.08),
            (0.1, 0.1),
            (0.105, 0.105),
            (0.15, 0.15),
            (0.25, 0.25),
            (1.0, 1.0),
        ]
        for input_val, expected_val in cases:
            with self.subTest(input_val=input_val):
                db = FakePolicyDatabase(self._bhxh_setting())
                res = await update_payroll_policy_setting(
                    setting_key="BHXH_EMPLOYEE_RATE",
                    req=PayrollPolicySettingUpdate(numeric_value=input_val),
                    current_user=self._actor(),
                    db=db,
                )
                self.assertAlmostEqual(db.updated_val, expected_val, places=6)
                self.assertAlmostEqual(res["numeric_value"], expected_val, places=6)
                self.assertTrue(db.committed)

    async def test_percentage_rate_above_one_is_rejected_with_422(self):
        for invalid_val in (1.01, 10.0, 15.0):
            with self.subTest(invalid_val=invalid_val):
                db = FakePolicyDatabase(self._bhxh_setting())
                with self.assertRaises(HTTPException) as raised:
                    await update_payroll_policy_setting(
                        setting_key="BHXH_EMPLOYEE_RATE",
                        req=PayrollPolicySettingUpdate(numeric_value=invalid_val),
                        current_user=self._actor(),
                        db=db,
                    )
                self.assertEqual(raised.exception.status_code, 422)
                self.assertIsNone(db.updated_val)
                self.assertFalse(db.committed)

    async def test_non_percentage_settings_keep_values_above_one(self):
        for unit, key, value in [
            ("VND", "LATE_PENALTY_AMOUNT", 50000.0),
            ("HE_SO", "OVERTIME_RATE_NORMAL", 1.5),
        ]:
            with self.subTest(unit=unit, value=value):
                setting = {
                    "setting_id": 2,
                    "setting_key": key,
                    "setting_name": key,
                    "setting_group": "PENALTY",
                    "numeric_value": 1.0,
                    "unit": unit,
                    "description": "",
                    "is_active": True,
                    "updated_at": datetime.now(timezone.utc),
                }
                db = FakePolicyDatabase(setting)
                res = await update_payroll_policy_setting(
                    setting_key=key,
                    req=PayrollPolicySettingUpdate(numeric_value=value),
                    current_user=self._actor(),
                    db=db,
                )
                self.assertEqual(db.updated_val, value)
                self.assertEqual(res["numeric_value"], value)
                self.assertTrue(db.committed)
