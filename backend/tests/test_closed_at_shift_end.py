"""
Regression & integration tests for HR resolution decision CLOSED_AT_SHIFT_END
("Chốt giờ ra cuối ca" to close OPEN_SESSION / OVERDUE_OPEN_SESSION cleanly).

All database tests execute inside a rolled-back transaction so no live data is mutated.
"""

import asyncio
import json
import unittest
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import text

from app.api.v1.endpoints import attendances, operations
from app.api.v1.endpoints.operations import (
    ResolveSessionRequest,
    resolve_attendance_session,
    summarize_work_sessions,
)
from app.core.attendance import VIETNAM_TZ
from app.core.database import AsyncSessionLocal, engine
from app.schemas.schemas import CheckInRequest


class RollbackOnlySession:
    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        return getattr(self._db, name)

    async def commit(self):
        await self._db.flush()


async def fetch_sql_payable(db, attendance_id: int) -> float:
    val = (
        await db.execute(
            text(
                """
                SELECT public.fn_attendance_payable_hours(
                    a.attendance_context, a.actual_work_hours, a.check_in_time, a.check_out_time,
                    a.late_minutes,
                    COALESCE(sh.work_hours, NULLIF(a.attendance_context->'actual'->>'work_hours', '')::NUMERIC),
                    0, 15, a.work_date,
                    COALESCE(sh.start_time, NULLIF(a.attendance_context->'actual'->>'start_time', '')::TIME),
                    COALESCE(sh.end_time, NULLIF(a.attendance_context->'actual'->>'end_time', '')::TIME),
                    COALESCE(NULLIF(a.attendance_context->'actual'->>'break_minutes', '')::INTEGER, sh.break_minutes)
                )
                FROM attendances a
                LEFT JOIN work_shifts sh ON sh.shift_id = a.shift_id
                WHERE a.attendance_id = :aid
                """
            ),
            {"aid": attendance_id},
        )
    ).scalar_one()
    return float(val or 0.0)


class TestClosedAtShiftEnd(unittest.TestCase):
    def _run_in_rollback(self, coro_fn):
        async def runner():
            try:
                async with AsyncSessionLocal() as real_db:
                    tx = await real_db.begin()
                    try:
                        wrapped = RollbackOnlySession(real_db)
                        base_emp = (
                            await real_db.execute(
                                text(
                                    """
                                    SELECT store_id, department_id, position_id, education_level_id
                                    FROM employees WHERE store_id IS NOT NULL LIMIT 1
                                    """
                                )
                            )
                        ).mappings().one()
                        emp_id = (
                            await real_db.execute(
                                text(
                                    """
                                    INSERT INTO employees (
                                        employee_code, first_name, last_name, gender, dob,
                                        identity_card, phone, company_email, current_address,
                                        store_id, department_id, position_id, education_level_id,
                                        join_date, employment_status
                                    ) VALUES (
                                        'TEST-CLOSE-END', 'Mai', 'Bùi Thu', 'FEMALE', '2000-01-01',
                                        '079999777666', '0909777666', 'test.closeend@techzone.local', 'Test Addr',
                                        :store, :dept, :pos, :edu, '2025-01-01', 'ACTIVE'
                                    ) RETURNING employee_id
                                    """
                                ),
                                {
                                    "store": base_emp["store_id"],
                                    "dept": base_emp["department_id"],
                                    "pos": base_emp["position_id"],
                                    "edu": base_emp["education_level_id"],
                                },
                            )
                        ).scalar_one()
                        hr_user = {
                            "user_id": 1,
                            "username": "hr_test",
                            "full_name": "HR Manager",
                            "roles": ["HR_MANAGER"],
                        }
                        emp_user = {
                            "user_id": 999998,
                            "username": "emp_test",
                            "employee_id": emp_id,
                            "store_id": base_emp["store_id"],
                            "roles": ["EMPLOYEE"],
                        }
                        await coro_fn(wrapped, hr_user, emp_user, emp_id, base_emp["store_id"])
                    finally:
                        await tx.rollback()
            finally:
                await engine.dispose()

        asyncio.run(runner())

    async def _assign_schedule(self, db, emp_id: int, store_id: int, shift_id: int, work_day: date):
        sh = (
            await db.execute(
                text("SELECT start_time, end_time FROM work_shifts WHERE shift_id = :id"),
                {"id": shift_id},
            )
        ).mappings().one()
        s_at = datetime.combine(work_day, sh["start_time"], VIETNAM_TZ)
        e_at = datetime.combine(work_day, sh["end_time"], VIETNAM_TZ)
        if e_at <= s_at:
            e_at += timedelta(days=1)
        await db.execute(
            text(
                """
                INSERT INTO work_schedules (employee_id, store_id, shift_id, work_date, starts_at, ends_at)
                VALUES (:emp, :store, :shift, :day, :s_at, :e_at)
                """
            ),
            {"emp": emp_id, "store": store_id, "shift": shift_id, "day": work_day, "s_at": s_at, "e_at": e_at},
        )

    def test_overdue_open_session_closed_at_shift_end_and_unblocks_employee(self):
        """Phiên mở quá hạn (giống #3876: vào 12:57:05 ca 13:00-21:00) -> chốt 21:00, đủ 8.00h công, gỡ khóa check-in."""
        work_day = date.today() - timedelta(days=12)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            await self._assign_schedule(db, emp_id, store_id, 2, work_day)
            t_in = datetime.combine(work_day, time(12, 57, 5), VIETNAM_TZ)
            with patch.object(attendances, "local_now", return_value=t_in):
                res_in = await attendances.check_in(CheckInRequest(shift_id=2), emp_user, db, request=None)
            aid = res_in["attendance_id"]

            res = await resolve_attendance_session(
                session_id=aid,
                body=ResolveSessionRequest(
                    decision="CLOSED_AT_SHIFT_END",
                    reason="Xác nhận nhân viên làm đủ ca chiều theo camera cửa hàng",
                    version=0,
                ),
                user=hr_user,
                db=db,
            )
            self.assertTrue(res["success"])
            updated = res["updated_session"]

            expected_out = datetime.combine(work_day, time(21, 0), VIETNAM_TZ)
            self.assertEqual(updated["check_out_time"].astimezone(VIETNAM_TZ), expected_out)
            self.assertEqual(updated["review_decision"], "CLOSED_AT_SHIFT_END")
            self.assertEqual(updated["review_status"], "RESOLVED")
            self.assertFalse(updated["needs_hr_review"])
            self.assertFalse(updated["payroll_hold"])
            self.assertFalse(updated["is_overdue_open_session"])
            self.assertEqual(updated["quality_flags"], [])
            self.assertEqual(updated["payable_hours"], 8.0)
            self.assertEqual(await fetch_sql_payable(db, aid), 8.0)

            summary = summarize_work_sessions([updated])
            self.assertEqual(summary["working_days"], 1)
            self.assertEqual(summary["actual_work_hours"], 8.0)
            self.assertEqual(summary["open_session_count"], 0)

            # Nhân viên không còn bị kẹt 409 khi check-in ngày mới
            t_today_in = datetime.combine(date.today(), time(8, 0), VIETNAM_TZ)
            with patch.object(attendances, "local_now", return_value=t_today_in):
                res_today = await attendances.check_in(CheckInRequest(shift_id=1), emp_user, db, request=None)
            self.assertIsNotNone(res_today["attendance_id"])

        self._run_in_rollback(scenario)

    def test_late_open_session_and_office_break_closed_at_shift_end(self):
        """Phiên mở có đi trễ 30p ca hành chính (08:00-17:00, nghỉ 60p) -> chốt 17:00, tính 7.50h công & giữ 1 lần đi trễ."""
        work_day = date.today() - timedelta(days=3)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            # Tìm ca hành chính 08:00-17:00 có break 60p (hoặc tạo tạm nếu chưa có)
            office_shift = (
                await db.execute(
                    text(
                        """
                        SELECT shift_id FROM work_shifts
                        WHERE start_time = '08:00:00' AND end_time = '17:00:00' AND COALESCE(break_minutes, 0) = 60
                        LIMIT 1
                        """
                    )
                )
            ).scalar_one_or_none()
            if office_shift is None:
                office_shift = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO work_shifts (shift_code, shift_name, start_time, end_time, work_hours, break_minutes)
                            VALUES ('TEST_HC', 'Ca hành chính test', '08:00:00', '17:00:00', 8.0, 60)
                            RETURNING shift_id
                            """
                        )
                    )
                ).scalar_one()

            await self._assign_schedule(db, emp_id, store_id, office_shift, work_day)
            t_in = datetime.combine(work_day, time(8, 30), VIETNAM_TZ)
            with patch.object(attendances, "local_now", return_value=t_in):
                res_in = await attendances.check_in(CheckInRequest(shift_id=office_shift), emp_user, db, request=None)
            aid = res_in["attendance_id"]

            res = await resolve_attendance_session(
                session_id=aid,
                body=ResolveSessionRequest(
                    decision="CLOSED_AT_SHIFT_END",
                    reason="Quên bấm ra lúc 17:00, xác nhận làm hết ca",
                    version=0,
                ),
                user=hr_user,
                db=db,
            )
            updated = res["updated_session"]
            self.assertEqual(updated["payable_hours"], 7.5)
            self.assertEqual(await fetch_sql_payable(db, aid), 7.5)
            self.assertTrue(updated["is_valid_late"])
            self.assertEqual(updated["late_minutes"], 30)
            self.assertEqual(updated["early_minutes"], 0)

        self._run_in_rollback(scenario)

    def test_reassigned_open_session_then_closed_at_shift_end_matches_sql(self):
        """Phiên mở được HR đổi sang Ca chiều (SHIFT_REASSIGNED) rồi chốt cuối ca (CLOSED_AT_SHIFT_END) -> đồng bộ SQL 8.00h."""
        work_day = date.today() - timedelta(days=4)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            # Nhân viên bấm nhầm Ca sáng (shift 1) lúc 13:00 và quên check-out
            t_in = datetime.combine(work_day, time(13, 0), VIETNAM_TZ)
            with patch.object(attendances, "local_now", return_value=t_in):
                res_in = await attendances.check_in(CheckInRequest(shift_id=1), emp_user, db, request=None)
            aid = res_in["attendance_id"]

            # Bước 1: HR đổi sang Ca chiều (shift 2: 13:00-21:00)
            await resolve_attendance_session(
                session_id=aid,
                body=ResolveSessionRequest(
                    decision="SHIFT_REASSIGNED",
                    new_shift_id=2,
                    reason="Đổi sang ca chiều thực tế",
                    version=0,
                ),
                user=hr_user,
                db=db,
            )

            # Bước 2: HR chốt giờ ra cuối ca chiều (21:00)
            res2 = await resolve_attendance_session(
                session_id=aid,
                body=ResolveSessionRequest(
                    decision="CLOSED_AT_SHIFT_END",
                    reason="Chốt giờ ra cuối ca chiều 21:00",
                    version=1,
                ),
                user=hr_user,
                db=db,
            )
            updated = res2["updated_session"]
            self.assertEqual(updated["payable_hours"], 8.0)
            self.assertEqual(await fetch_sql_payable(db, aid), 8.0)
            self.assertEqual(updated["late_minutes"], 0)
            self.assertFalse(updated["is_valid_late"])

        self._run_in_rollback(scenario)

    def test_guards_reject_already_closed_or_ongoing_or_post_shift_checkin(self):
        """Chặn 400 nếu phiên đã có check-out thật; chặn 409 nếu ca chưa kết thúc hoặc check-in sau giờ kết thúc ca."""
        work_day = date.today() - timedelta(days=2)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            # 1) Phiên đã có check-out thật (về sớm 15:00) -> không cho ghi đè bằng CLOSED_AT_SHIFT_END
            aid_closed = (
                await db.execute(
                    text(
                        """
                        INSERT INTO attendances (
                            employee_id, store_id, shift_id, work_date,
                            check_in_time, check_out_time, actual_work_hours,
                            late_minutes, early_minutes, overtime_hours, status, attendance_context
                        ) VALUES (
                            :emp, :store, 1, :d,
                            :cin, :cout, 7.0, 0, 60, 0, 'EARLY',
                            CAST(:ctx AS jsonb)
                        ) RETURNING attendance_id
                        """
                    ),
                    {
                        "emp": emp_id,
                        "store": store_id,
                        "d": work_day,
                        "cin": datetime.combine(work_day, time(8, 0), VIETNAM_TZ),
                        "cout": datetime.combine(work_day, time(15, 0), VIETNAM_TZ),
                        "ctx": json.dumps(
                            {
                                "schedule_status": "MATCHED",
                                "actual": {"shift_id": 1, "start_time": "08:00:00", "end_time": "16:00:00", "work_hours": 8.0},
                            }
                        ),
                    },
                )
            ).scalar_one()

            with self.assertRaises(HTTPException) as e400:
                await resolve_attendance_session(
                    session_id=aid_closed,
                    body=ResolveSessionRequest(decision="CLOSED_AT_SHIFT_END", reason="Thử ghi đè"),
                    user=hr_user,
                    db=db,
                )
            self.assertEqual(e400.exception.status_code, 400)

            # 2) Ca đang diễn ra (chưa tới giờ kết thúc ca) -> chặn 409
            today = date.today()
            t_ongoing = datetime.combine(today, time(14, 0), VIETNAM_TZ)
            with patch.object(attendances, "local_now", return_value=datetime.combine(today, time(13, 0), VIETNAM_TZ)):
                r_open = await attendances.check_in(CheckInRequest(shift_id=2), emp_user, db, request=None)
            with patch.object(operations, "local_now", return_value=t_ongoing):
                with self.assertRaises(HTTPException) as e409_future:
                    await resolve_attendance_session(
                        session_id=r_open["attendance_id"],
                        body=ResolveSessionRequest(decision="CLOSED_AT_SHIFT_END", reason="Chốt sớm khi ca chưa hết"),
                        user=hr_user,
                        db=db,
                    )
                self.assertEqual(e409_future.exception.status_code, 409)

            # 3) Check-in diễn ra sau giờ kết thúc ca (check-in 16:30 cho ca 08:00-16:00) -> chặn 409
            aid_after = (
                await db.execute(
                    text(
                        """
                        INSERT INTO attendances (
                            employee_id, store_id, shift_id, work_date,
                            check_in_time, check_out_time, actual_work_hours,
                            late_minutes, early_minutes, overtime_hours, status, attendance_context
                        ) VALUES (
                            :emp, :store, 1, :d,
                            :cin, NULL, 0, 510, 0, 0, 'LATE',
                            CAST(:ctx AS jsonb)
                        ) RETURNING attendance_id
                        """
                    ),
                    {
                        "emp": emp_id,
                        "store": store_id,
                        "d": work_day - timedelta(days=1),
                        "cin": datetime.combine(work_day - timedelta(days=1), time(16, 30), VIETNAM_TZ),
                        "ctx": json.dumps(
                            {
                                "schedule_status": "MATCHED",
                                "actual": {"shift_id": 1, "start_time": "08:00:00", "end_time": "16:00:00", "work_hours": 8.0},
                            }
                        ),
                    },
                )
            ).scalar_one()
            with self.assertRaises(HTTPException) as e409_after:
                await resolve_attendance_session(
                    session_id=aid_after,
                    body=ResolveSessionRequest(decision="CLOSED_AT_SHIFT_END", reason="Checkin sau ca"),
                    user=hr_user,
                    db=db,
                )
            self.assertEqual(e409_after.exception.status_code, 409)

        self._run_in_rollback(scenario)


if __name__ == "__main__":
    unittest.main(verbosity=2)
