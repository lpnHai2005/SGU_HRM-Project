"""
Integration & business-control tests for:
1. HR Manual Attendance Supplement (MANUAL_SUPPLEMENT) — forgot check-in or forgot both in & out
2. Flexible Time Adjustment (TIME_ADJUSTED) — early departure on open session, late stay / wrong punch

All database tests execute inside a rolled-back transaction so live DB state is never mutated.
"""

import asyncio
import unittest
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import text

from app.api.v1.endpoints import attendances
from app.api.v1.endpoints.payrolls import confirm_all_payrolls, get_payroll_attendance_review, pay_all_payrolls, update_payroll_status
from app.api.v1.endpoints.operations import (
    AttendanceAbsenceRequest,
    BatchAttendanceAbsenceRequest,
    ManualAttendanceCreateRequest,
    ResolveSessionRequest,
    activity,
    confirm_suspected_absences,
    create_manual_attendance_session,
    get_employee_day_context,
    mark_attendance_day_absent,
    monthly_attendance,
    resolve_attendance_session,
    summarize_work_sessions,
)
from app.core.attendance import VIETNAM_TZ
from app.core.database import AsyncSessionLocal, engine
from app.schemas.schemas import BatchPayrollStatusRequest, CheckInRequest, PayrollStatusUpdate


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


class TestManualSupplementAndTimeAdjust(unittest.TestCase):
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
                                        'TEST-SUPP-01', 'Lan', 'Trần Thị', 'FEMALE', '1999-05-15',
                                        '079888666555', '0908666555', 'test.supp01@techzone.local', 'Test Addr',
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
                            "user_id": 999997,
                            "username": "emp_supp_test",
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

    def test_manual_supplement_matched_schedule_and_sql_parity(self):
        """Quên cả check-in và check-out trên ca được phân -> HR bổ sung công 8.00h, khớp SQL & audit_logs."""
        work_day = date.today() - timedelta(days=5)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            await self._assign_schedule(db, emp_id, store_id, 2, work_day)

            day_ctx = await get_employee_day_context(
                employee_id=emp_id, work_date=work_day, user=hr_user, db=db
            )
            self.assertEqual(len(day_ctx["schedules"]), 1)
            self.assertEqual(day_ctx["schedules"][0]["shift_id"], 2)
            self.assertFalse(day_ctx["period_locked"])

            res = await create_manual_attendance_session(
                body=ManualAttendanceCreateRequest(
                    employee_id=emp_id,
                    work_date=work_day,
                    shift_id=2,
                    store_id=store_id,
                    check_in_time=f"{work_day.isoformat()}T12:58",
                    check_out_time=f"{work_day.isoformat()}T21:03",
                    verification_source="STORE_MANAGER_CONFIRM",
                    evidence_ref="BB-202611-01",
                    reason="Nhân viên quên điện thoại không chấm công vào/ra, CHT xác nhận làm đủ ca chiều",
                ),
                user=hr_user,
                db=db,
            )
            self.assertTrue(res["success"])
            created = res["created_session"]
            aid = created["attendance_id"]

            self.assertEqual(created["schedule_status"], "MATCHED")
            self.assertEqual(created["review_decision"], "MANUAL_SUPPLEMENT")
            self.assertEqual(created["review_status"], "RESOLVED")
            self.assertFalse(created["needs_hr_review"])
            self.assertEqual(created["payable_hours"], 8.0)
            self.assertEqual(await fetch_sql_payable(db, aid), 8.0)
            self.assertEqual(created["hr_review"]["verification_source"], "STORE_MANAGER_CONFIRM")
            self.assertEqual(created["hr_review"]["evidence_ref"], "BB-202611-01")
            self.assertEqual(created["hr_review"]["created_by_name"], "HR Manager")

            audit_count = (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM audit_logs
                        WHERE action = 'ATTENDANCE_MANUAL_SUPPLEMENT' AND entity_id = :eid
                        """
                    ),
                    {"eid": str(aid)},
                )
            ).scalar_one()
            self.assertEqual(audit_count, 1)

            summary = summarize_work_sessions([created])
            self.assertEqual(summary["working_days"], 1)
            self.assertEqual(summary["actual_work_hours"], 8.0)
            self.assertEqual(summary["held_session_count"], 0)
            self.assertEqual(summary["open_session_count"], 0)

        self._run_in_rollback(scenario)

    def test_mark_absent_after_shift_end_records_zero_hours_and_rejects_duplicates(self):
        work_day = date(2099, 1, 2)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            await self._assign_schedule(db, emp_id, store_id, 2, work_day)
            body = AttendanceAbsenceRequest(
                employee_id=emp_id, work_date=work_day, reason='Cửa hàng xác nhận nhân viên vắng ca',
            )
            with self.assertRaises(HTTPException) as forbidden:
                await mark_attendance_day_absent(body, emp_user, db)
            self.assertEqual(forbidden.exception.status_code, 403)

            with patch('app.api.v1.endpoints.operations.local_now', return_value=datetime.combine(work_day, time.min, VIETNAM_TZ)):
                with self.assertRaises(HTTPException) as active_shift:
                    await mark_attendance_day_absent(body, hr_user, db)
                self.assertEqual(active_shift.exception.status_code, 409)

            with patch('app.api.v1.endpoints.operations.local_now', return_value=datetime.combine(work_day + timedelta(days=1), time.max, VIETNAM_TZ)):
                await mark_attendance_day_absent(body, hr_user, db)
                with self.assertRaises(HTTPException) as duplicate:
                    await mark_attendance_day_absent(body, hr_user, db)
                self.assertEqual(duplicate.exception.status_code, 409)

            row = (await db.execute(text('''
                SELECT a.status, a.actual_work_hours, a.check_in_time, a.check_out_time, l.new_values
                FROM attendances a
                JOIN audit_logs l ON l.entity_id = a.attendance_id::text
                WHERE a.employee_id = :eid AND a.work_date = :day AND l.action = 'ATTENDANCE_MARK_ABSENT'
            '''), {'eid': emp_id, 'day': work_day})).mappings().one()
            self.assertEqual(row['status'], 'ABSENT')
            self.assertEqual(row['actual_work_hours'], 0)
            self.assertIsNone(row['check_in_time'])
            self.assertIsNone(row['check_out_time'])
            self.assertEqual(row['new_values']['notes'], body.reason)

            journal = await activity(day=work_day, employee_id=emp_id, user=hr_user, db=db)
            self.assertEqual(journal['summary']['absent_employees'], 1)
            self.assertEqual(journal['summary']['absent_sessions'], 1)
            self.assertEqual(journal['summary']['not_checked_in'], 0)
            self.assertEqual(journal['summary']['checked_in'], 0)
            session = journal['employees'][0]['sessions'][0]
            self.assertTrue(session['is_confirmed_absence'])
            self.assertEqual(session['entry_evaluation'], 'Vắng đã xác nhận')
            self.assertEqual(session['notes'], body.reason)
            self.assertEqual(session['payable_hours'], 0)

            next_day = work_day + timedelta(days=1)
            await self._assign_schedule(db, emp_id, store_id, 2, next_day)
            period = await activity(from_date=work_day, to_date=next_day, employee_id=emp_id,
                                    user=hr_user, db=db, detail=False)
            self.assertEqual(period['summary']['not_checked_in'], 1)
            self.assertTrue(period['employees'][0]['sessions'][0]['is_confirmed_absence'])

        self._run_in_rollback(scenario)

    def test_resolve_blank_session_as_absent(self):
        work_day = date(2099, 1, 3)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            await self._assign_schedule(db, emp_id, store_id, 2, work_day)
            attendance_id = (await db.execute(text('''
                INSERT INTO attendances (employee_id, store_id, shift_id, work_date, status, actual_work_hours)
                VALUES (:eid, :store, 2, :day, 'NORMAL', 1)
                RETURNING attendance_id
            '''), {'eid': emp_id, 'store': store_id, 'day': work_day})).scalar_one()
            body = ResolveSessionRequest(decision='CONFIRMED_ABSENT', reason='Cửa hàng xác nhận vắng', version=0)

            with patch('app.api.v1.endpoints.operations.local_now', return_value=datetime.combine(work_day, time.min, VIETNAM_TZ)):
                with self.assertRaises(HTTPException) as active_shift:
                    await resolve_attendance_session(attendance_id, body, hr_user, db)
                self.assertEqual(active_shift.exception.status_code, 409)

            with patch('app.api.v1.endpoints.operations.local_now', return_value=datetime.combine(work_day + timedelta(days=1), time.max, VIETNAM_TZ)):
                result = await resolve_attendance_session(attendance_id, body, hr_user, db)
            session = result['updated_session']
            self.assertEqual(session['status'], 'ABSENT')
            self.assertEqual(session['actual_work_hours'], 0)
            self.assertEqual(session['payable_hours'], 0)
            self.assertIsNone(session['check_in_time'])
            self.assertIsNone(session['check_out_time'])
            self.assertEqual(session['review_decision'], 'CONFIRMED_ABSENT')
            self.assertEqual(session['audit_history'][-1]['reason'], body.reason)

            await db.execute(text('''
                UPDATE attendances SET check_in_time = :punch WHERE attendance_id = :aid
            '''), {'aid': attendance_id, 'punch': datetime.combine(work_day, time(13), VIETNAM_TZ)})
            with self.assertRaises(HTTPException) as has_punch:
                await resolve_attendance_session(attendance_id, body.model_copy(update={'version': 1}), hr_user, db)
            self.assertEqual(has_punch.exception.status_code, 409)

        self._run_in_rollback(scenario)

    def test_invalidate_wrong_punches_and_confirm_absence_for_the_planned_shift(self):
        work_day = date(2099, 1, 4)
        check_in = datetime.combine(work_day, time(13), VIETNAM_TZ)
        check_out = datetime.combine(work_day, time(21), VIETNAM_TZ)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            await self._assign_schedule(db, emp_id, store_id, 2, work_day)
            attendance_id = (await db.execute(text('''
                INSERT INTO attendances (
                    employee_id, store_id, shift_id, work_date, status, actual_work_hours,
                    check_in_time, check_out_time, attendance_context
                )
                SELECT employee_id, store_id, 1, work_date, 'NORMAL', 8, :cin, :cout,
                    jsonb_build_object('planned', jsonb_build_object('schedule_id', schedule_id))
                FROM work_schedules WHERE employee_id = :eid AND work_date = :day
                RETURNING attendance_id
            '''), {'eid': emp_id, 'day': work_day, 'cin': check_in, 'cout': check_out})).scalar_one()
            body = ResolveSessionRequest(
                decision='INVALIDATED_PUNCHES_ABSENT', reason='Xác minh thẻ bị ghi nhận nhầm',
                verification_source='CAMERA_POS_LOG', version=0,
            )

            with patch('app.api.v1.endpoints.operations.local_now', return_value=check_out):
                with self.assertRaises(HTTPException) as no_evidence:
                    await resolve_attendance_session(attendance_id, body, hr_user, db)
                self.assertEqual(no_evidence.exception.status_code, 400)
                result = await resolve_attendance_session(
                    attendance_id, body.model_copy(update={'evidence_ref': 'CAM-01'}), hr_user, db,
                )

            session = result['updated_session']
            self.assertEqual(session['status'], 'ABSENT')
            self.assertEqual(session['shift_id'], 2)
            self.assertEqual(session['payable_hours'], 0)
            self.assertIsNone(session['check_in_time'])
            self.assertIsNone(session['check_out_time'])
            self.assertEqual(session['hr_review']['original_check_in_time'], check_in.isoformat())
            self.assertEqual(session['hr_review']['original_check_out_time'], check_out.isoformat())
            self.assertEqual(session['audit_history'][-1]['previous_check_in_time'], check_in.isoformat())
            self.assertEqual(session['audit_history'][-1]['evidence_ref'], 'CAM-01')

        self._run_in_rollback(scenario)

    def test_batch_absence_confirms_only_eligible_shifts_and_keeps_per_shift_audit(self):
        start = date(2099, 3, 1)
        now = datetime.combine(date(2099, 4, 6), time(9), VIETNAM_TZ)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            days = [start + timedelta(days=i) for i in range(4)] + [date(2099, 4, 3)]
            for work_day in days:
                await self._assign_schedule(db, emp_id, store_id, 2, work_day)
            schedule_ids = (await db.execute(text('''
                SELECT schedule_id FROM work_schedules WHERE employee_id = :eid ORDER BY work_date
            '''), {'eid': emp_id})).scalars().all()
            first, placeholder, punched, leave, locked = schedule_ids
            params = {'eid': emp_id, 'store': store_id}
            placeholder_id = (await db.execute(text('''
                INSERT INTO attendances (employee_id, store_id, shift_id, work_date, status)
                VALUES (:eid, :store, 2, :day, 'NORMAL')
                RETURNING attendance_id
            '''), {**params, 'day': days[1]})).scalar_one()
            await db.execute(text('''
                INSERT INTO attendances (employee_id, store_id, shift_id, work_date, status, check_in_time, check_out_time)
                VALUES (:eid, :store, 2, :day, 'NORMAL', :cin, :cout)
            '''), {**params, 'day': days[2], 'cin': datetime.combine(days[2], time(13), VIETNAM_TZ),
                    'cout': datetime.combine(days[2], time(21), VIETNAM_TZ)})
            await db.execute(text('''
                INSERT INTO leave_requests (employee_id, leave_type_id, start_date, end_date, total_days, reason, status)
                SELECT :eid, leave_type_id, :day, :day, 1, 'Đơn phép mẫu', 'HR_APPROVED' FROM leave_types LIMIT 1
            '''), {**params, 'day': days[3]})
            await db.execute(text('''
                INSERT INTO payrolls (
                    employee_id, salary_period, standard_working_days, actual_working_days,
                    contract_salary, gross_income, net_salary, payment_status
                ) VALUES (:eid, '2099-04', 26, 20, 8000000, 8000000, 7500000, 'CONFIRMED')
            '''), params)
            body = BatchAttendanceAbsenceRequest(schedule_ids=[*schedule_ids, first], reason='Đối chiếu lịch ca và xác nhận của cửa hàng')
            with self.assertRaises(HTTPException) as forbidden:
                await confirm_suspected_absences(body, emp_user, db)
            self.assertEqual(forbidden.exception.status_code, 403)

            with patch('app.api.v1.endpoints.operations.local_now', return_value=now):
                result = await confirm_suspected_absences(body, hr_user, db)
                repeat = await confirm_suspected_absences(body, hr_user, db)

            self.assertEqual(set(result['confirmed']), {first, placeholder})
            self.assertEqual({row['schedule_id'] for row in result['skipped']}, {punched, leave, locked})
            self.assertEqual(repeat['confirmed'], [])
            saved = (await db.execute(text('''
                SELECT attendance_id, actual_work_hours, attendance_context
                FROM attendances WHERE employee_id = :eid AND status = 'ABSENT' ORDER BY work_date
            '''), params)).mappings().all()
            self.assertEqual(len(saved), 2)
            self.assertEqual(saved[1]['attendance_id'], placeholder_id)
            for session in saved:
                self.assertEqual(session['actual_work_hours'], 0)
                self.assertEqual(session['attendance_context']['audit_history'][-1]['reason'], body.reason)

        self._run_in_rollback(scenario)

    def test_payroll_bulk_payment_requires_approved_slips(self):
        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            period = '2099-06'
            payroll_id = (await db.execute(text('''
                INSERT INTO payrolls (
                    employee_id, salary_period, standard_working_days, actual_working_days,
                    contract_salary, gross_income, net_salary, payment_status
                ) VALUES (:eid, :period, 26, 20, 8000000, 8000000, 7500000, 'DRAFT')
                RETURNING payroll_id
            '''), {'eid': emp_id, 'period': period})).scalar_one()
            request = BatchPayrollStatusRequest(salary_period=period, payment_date=date(2099, 7, 1))
            with self.assertRaises(HTTPException) as draft:
                await pay_all_payrolls(request, hr_user, db)
            self.assertEqual(draft.exception.status_code, 409)
            await db.execute(text("UPDATE payrolls SET payment_status = 'CONFIRMED' WHERE payroll_id = :id"),
                             {'id': payroll_id})
            paid = await pay_all_payrolls(request, hr_user, db)
            self.assertEqual(paid['paid_count'], 1)
            with self.assertRaises(HTTPException) as already_paid:
                await pay_all_payrolls(request, hr_user, db)
            self.assertEqual(already_paid.exception.status_code, 409)

        self._run_in_rollback(scenario)

    def test_payroll_approval_waits_for_suspected_absence_and_unresolved_attendance(self):
        work_day = date(2099, 5, 3)
        period = work_day.strftime('%Y-%m')

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            await self._assign_schedule(db, emp_id, store_id, 2, work_day)
            payroll_id = (await db.execute(text('''
                INSERT INTO payrolls (
                    employee_id, salary_period, standard_working_days, actual_working_days,
                    contract_salary, gross_income, net_salary, payment_status
                ) VALUES (:eid, :period, 26, 20, 8000000, 8000000, 7500000, 'DRAFT')
                RETURNING payroll_id
            '''), {'eid': emp_id, 'period': period})).scalar_one()
            batch = BatchPayrollStatusRequest(salary_period=period)
            single = PayrollStatusUpdate(payment_status='CONFIRMED')
            missing_checkout = work_day + timedelta(days=1)
            missing_checkin = work_day + timedelta(days=2)
            held_work = work_day + timedelta(days=3)
            session_ids = (await db.execute(text('''
                INSERT INTO attendances (
                    employee_id, store_id, shift_id, work_date, status, check_in_time, check_out_time, attendance_context
                ) VALUES
                    (:eid, :store, 2, :missing_out, 'NORMAL', :cin_first, NULL, NULL),
                    (:eid, :store, 2, :missing_in, 'NORMAL', NULL, :cout_second, NULL),
                    (:eid, :store, 2, :held, 'NORMAL', :cin_third, :cout_third,
                        '{"hr_review":{"review_decision":"NEEDS_MORE_INFO"}}')
                RETURNING attendance_id
            '''), {
                'eid': emp_id, 'store': store_id, 'missing_out': missing_checkout,
                'missing_in': missing_checkin, 'held': held_work,
                'cin_first': datetime.combine(missing_checkout, time(13), VIETNAM_TZ),
                'cout_second': datetime.combine(missing_checkin, time(21), VIETNAM_TZ),
                'cin_third': datetime.combine(held_work, time(13), VIETNAM_TZ),
                'cout_third': datetime.combine(held_work, time(21), VIETNAM_TZ),
            })).scalars().all()
            now = datetime.combine(held_work + timedelta(days=1), time.min, VIETNAM_TZ)
            with (
                patch('app.core.attendance_calendar.local_now', return_value=now),
                patch('app.api.v1.endpoints.operations.local_now', return_value=now),
                patch('app.api.v1.endpoints.payrolls.ensure_fresh_payroll'),
            ):
                review = await get_payroll_attendance_review(period, hr_user, db)
                self.assertEqual(review, {'salary_period': period, 'employee_count': 1, 'shift_count': 1,
                                          'review_employee_count': 1, 'review_session_count': 3})
                with self.assertRaises(HTTPException) as bulk_error:
                    await confirm_all_payrolls(batch, hr_user, db)
                with self.assertRaises(HTTPException) as single_error:
                    await update_payroll_status(payroll_id, single, hr_user, db)
                for blocked in (bulk_error, single_error):
                    self.assertEqual(blocked.exception.status_code, 409)
                    self.assertIn('1 ca nghi vắng', blocked.exception.detail)
                    self.assertIn('3 phiên cần kiểm tra', blocked.exception.detail)

                await mark_attendance_day_absent(
                    AttendanceAbsenceRequest(employee_id=emp_id, work_date=work_day, reason='Cửa hàng xác nhận vắng'),
                    hr_user, db,
                )
                review = await get_payroll_attendance_review(period, hr_user, db)
                self.assertEqual(review['shift_count'], 0)
                await db.execute(text("UPDATE payrolls SET payment_status = 'DRAFT' WHERE payroll_id = :id"),
                                 {'id': payroll_id})
                with self.assertRaises(HTTPException) as still_pending:
                    await confirm_all_payrolls(batch, hr_user, db)
                self.assertIn('3 phiên cần kiểm tra', still_pending.exception.detail)
                for attendance_id in session_ids:
                    await resolve_attendance_session(attendance_id, ResolveSessionRequest(
                        decision='EXCLUDED_INVALID', reason='Đã xác minh đây là bản ghi kỹ thuật không hợp lệ',
                    ), hr_user, db)
                review = await get_payroll_attendance_review(period, hr_user, db)
                self.assertEqual(review['review_session_count'], 0)
                await db.execute(text("UPDATE payrolls SET payment_status = 'DRAFT' WHERE payroll_id = :id"),
                                 {'id': payroll_id})
                created = await confirm_all_payrolls(batch, hr_user, db)
                self.assertEqual(created['confirmed_count'], 1)

        self._run_in_rollback(scenario)

    def test_locked_payroll_is_reported_and_blocks_late_confirmation(self):
        work_day = date(2099, 4, 3)
        period = '2099-04'

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            await self._assign_schedule(db, emp_id, store_id, 2, work_day)
            params = {'eid': emp_id, 'day': work_day, 'period': period, 'store': store_id}
            attendance_id = (await db.execute(text('''
                INSERT INTO attendances (employee_id, store_id, shift_id, work_date, status, late_minutes)
                VALUES (:eid, :store, 2, :day, 'LATE', 20)
                RETURNING attendance_id
            '''), params)).scalar_one()
            await db.execute(text('''
                INSERT INTO payrolls (
                    employee_id, salary_period, standard_working_days, actual_working_days,
                    contract_salary, gross_income, net_salary, payment_status
                ) VALUES (:eid, :period, 26, 20, 8000000, 8000000, 7500000, 'DRAFT')
            '''), params)
            open_month = await monthly_attendance(period=period, employee_id=emp_id, user=hr_user, db=db, detail=False)
            self.assertFalse(open_month['period_locked'])

            for status in ('CONFIRMED', 'PAID'):
                await db.execute(text('''
                    UPDATE payrolls SET payment_status = :status
                    WHERE employee_id = :eid AND salary_period = :period
                '''), {**params, 'status': status})
                month = await monthly_attendance(period=period, employee_id=emp_id, user=hr_user, db=db, detail=False)
                journal = await activity(from_date=date(2099, 3, 30), to_date=work_day,
                                         employee_id=emp_id, user=hr_user, db=db, detail=False)
                self.assertTrue(month['period_locked'])
                self.assertEqual(journal['locked_periods'], [period])
                with self.assertRaises(HTTPException) as locked:
                    await resolve_attendance_session(attendance_id, ResolveSessionRequest(
                        decision='CONFIRMED_LATE', reason='Cửa hàng xác nhận đi trễ',
                    ), hr_user, db)
                self.assertEqual(locked.exception.status_code, 409)

        self._run_in_rollback(scenario)

    def test_time_adjusted_early_departure_on_open_session_preserves_original_time(self):
        """Có check-in 12:57 nhưng về sớm 19:30 quên bấm ra -> TIME_ADJUSTED tính 6.50h, lưu nguyên giờ gốc."""
        work_day = date.today() - timedelta(days=6)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            await self._assign_schedule(db, emp_id, store_id, 2, work_day)
            t_in = datetime.combine(work_day, time(12, 57), VIETNAM_TZ)
            with patch.object(attendances, "local_now", return_value=t_in):
                res_in = await attendances.check_in(CheckInRequest(shift_id=2), emp_user, db, request=None)
            aid = res_in["attendance_id"]

            res1 = await resolve_attendance_session(
                session_id=aid,
                body=ResolveSessionRequest(
                    decision="TIME_ADJUSTED",
                    adjusted_check_in_time=f"{work_day.isoformat()}T12:57",
                    adjusted_check_out_time=f"{work_day.isoformat()}T19:30",
                    verification_source="CAMERA_POS_LOG",
                    evidence_ref="CAM-Q1-1930",
                    reason="Nhân viên xin về sớm lúc 19:30 nhưng quên bấm ra, đối chiếu camera quầy 1",
                    version=0,
                ),
                user=hr_user,
                db=db,
            )
            s1 = res1["updated_session"]
            self.assertEqual(s1["review_decision"], "TIME_ADJUSTED")
            self.assertFalse(s1["needs_hr_review"])
            self.assertEqual(s1["payable_hours"], 6.5)
            self.assertEqual(await fetch_sql_payable(db, aid), 6.5)
            self.assertEqual(s1["early_minutes"], 90)
            self.assertTrue(s1["is_valid_early"])
            self.assertIsNotNone(s1["hr_review"]["original_check_in_time"])
            self.assertIsNone(s1["hr_review"]["original_check_out_time"])

            # Chỉnh sửa lần 2 sang 20:00 -> vẫn bảo toàn original_check_out_time = None ban đầu
            res2 = await resolve_attendance_session(
                session_id=aid,
                body=ResolveSessionRequest(
                    decision="TIME_ADJUSTED",
                    adjusted_check_in_time=f"{work_day.isoformat()}T12:57",
                    adjusted_check_out_time=f"{work_day.isoformat()}T20:00",
                    verification_source="HANDOVER_LOG",
                    evidence_ref="SGC-2000",
                    reason="Cập nhật lại theo sổ giao ca bàn giao lúc 20:00",
                    version=1,
                ),
                user=hr_user,
                db=db,
            )
            s2 = res2["updated_session"]
            self.assertEqual(s2["payable_hours"], 7.0)
            self.assertEqual(await fetch_sql_payable(db, aid), 7.0)
            self.assertEqual(s2["early_minutes"], 60)
            self.assertIsNone(s2["hr_review"]["original_check_out_time"])
            self.assertEqual(len(s2["audit_history"]), 2)

        self._run_in_rollback(scenario)

    def test_time_adjusted_late_stay_caps_regular_hours_and_records_outside_hours(self):
        """Ở lại làm sau giờ kết thúc ca (13:00 -> 22:30) nhưng quên check-out -> giờ công thường giữ trần 8.00h, ngoài ca 1.50h."""
        work_day = date.today() - timedelta(days=4)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            await self._assign_schedule(db, emp_id, store_id, 2, work_day)
            t_in = datetime.combine(work_day, time(13, 0), VIETNAM_TZ)
            with patch.object(attendances, "local_now", return_value=t_in):
                res_in = await attendances.check_in(CheckInRequest(shift_id=2), emp_user, db, request=None)
            aid = res_in["attendance_id"]

            res = await resolve_attendance_session(
                session_id=aid,
                body=ResolveSessionRequest(
                    decision="TIME_ADJUSTED",
                    adjusted_check_in_time=f"{work_day.isoformat()}T13:00",
                    adjusted_check_out_time=f"{work_day.isoformat()}T22:30",
                    verification_source="STORE_MANAGER_CONFIRM",
                    evidence_ref="BB-OT-2230",
                    reason="Nhân viên kiểm kê kho đến 22:30 quên check-out, CHT xác nhận giờ ra thực tế",
                    version=0,
                ),
                user=hr_user,
                db=db,
            )
            updated = res["updated_session"]
            self.assertEqual(updated["payable_hours"], 8.0)
            self.assertEqual(await fetch_sql_payable(db, aid), 8.0)
            self.assertEqual(updated["outside_schedule_hours"], 1.5)
            self.assertEqual(updated["early_minutes"], 0)
            self.assertEqual(updated["late_minutes"], 0)

        self._run_in_rollback(scenario)

    def test_business_controls_rbac_leave_overlap_future_and_payroll_lock(self):
        """Kiểm tra đầy đủ chốt chặn nghiệp vụ: RBAC, ngày tương lai, trùng nghỉ phép, trùng/chồng phiên, khóa kỳ lương."""
        work_day = date(2025, 9, 15)  # Kỳ quá khứ riêng biệt để test khóa payrolls an toàn

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            store_mgr = {"user_id": 2, "username": "sm_test", "roles": ["STORE_MANAGER"]}

            # 1) RBAC: Cửa hàng trưởng bị chặn 403
            with self.assertRaises(HTTPException) as ctx_rbac:
                await create_manual_attendance_session(
                    body=ManualAttendanceCreateRequest(
                        employee_id=emp_id,
                        work_date=work_day,
                        shift_id=1,
                        store_id=store_id,
                        check_in_time="2025-09-15T08:00",
                        check_out_time="2025-09-15T16:00",
                        verification_source="STORE_MANAGER_CONFIRM",
                        reason="CHT cố tình tự bổ sung công",
                    ),
                    user=store_mgr,
                    db=db,
                )
            self.assertEqual(ctx_rbac.exception.status_code, 403)

            # 2) Ngày tương lai -> chặn 409
            tomorrow = date.today() + timedelta(days=1)
            with self.assertRaises(HTTPException) as ctx_future:
                await create_manual_attendance_session(
                    body=ManualAttendanceCreateRequest(
                        employee_id=emp_id,
                        work_date=tomorrow,
                        shift_id=1,
                        store_id=store_id,
                        check_in_time=f"{tomorrow.isoformat()}T08:00",
                        check_out_time=f"{tomorrow.isoformat()}T16:00",
                        verification_source="STORE_MANAGER_CONFIRM",
                        reason="Bổ sung trước cho ngày mai",
                    ),
                    user=hr_user,
                    db=db,
                )
            self.assertEqual(ctx_future.exception.status_code, 409)

            # 3) Giờ ra <= giờ vào (ISO đầy đủ) -> chặn 400
            with self.assertRaises(HTTPException) as ctx_order:
                await create_manual_attendance_session(
                    body=ManualAttendanceCreateRequest(
                        employee_id=emp_id,
                        work_date=work_day,
                        shift_id=1,
                        store_id=store_id,
                        check_in_time="2025-09-15T16:00",
                        check_out_time="2025-09-15T08:00",
                        verification_source="STORE_MANAGER_CONFIRM",
                        reason="Nhập ngược giờ vào và giờ ra",
                    ),
                    user=hr_user,
                    db=db,
                )
            self.assertEqual(ctx_order.exception.status_code, 400)

            # 4) Trùng đơn nghỉ phép đã duyệt HR_APPROVED -> chặn 409
            lt_id = (
                await db.execute(text("SELECT leave_type_id FROM leave_types LIMIT 1"))
            ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO leave_requests (employee_id, leave_type_id, start_date, end_date, total_days, reason, status)
                    VALUES (:emp, :lt, :d, :d, 1, 'Nghỉ phép năm đã duyệt', 'HR_APPROVED')
                    """
                ),
                {"emp": emp_id, "lt": lt_id, "d": date(2025, 9, 16)},
            )
            with self.assertRaises(HTTPException) as ctx_leave:
                await create_manual_attendance_session(
                    body=ManualAttendanceCreateRequest(
                        employee_id=emp_id,
                        work_date=date(2025, 9, 16),
                        shift_id=1,
                        store_id=store_id,
                        check_in_time="2025-09-16T08:00",
                        check_out_time="2025-09-16T16:00",
                        verification_source="STORE_MANAGER_CONFIRM",
                        reason="Cố tình bổ sung công vào ngày đang nghỉ phép",
                    ),
                    user=hr_user,
                    db=db,
                )
            self.assertEqual(ctx_leave.exception.status_code, 409)

            # 5) Có bảng lương DRAFT -> sau khi bổ sung công thì tự chuyển sang NEEDS_RECALCULATION
            await db.execute(
                text(
                    """
                    INSERT INTO payrolls (
                        employee_id, salary_period, standard_working_days, actual_working_days,
                        contract_salary, gross_income, net_salary, payment_status
                    ) VALUES (
                        :emp, '2025-09', 26, 20, 8000000, 8000000, 7500000, 'DRAFT'
                    )
                    """
                ),
                {"emp": emp_id},
            )
            res_ok = await create_manual_attendance_session(
                body=ManualAttendanceCreateRequest(
                    employee_id=emp_id,
                    work_date=work_day,
                    shift_id=2,
                    store_id=store_id,
                    check_in_time="2025-09-15T13:00",
                    check_out_time="2025-09-15T21:00",
                    verification_source="STORE_MANAGER_CONFIRM",
                    reason="Bổ sung ca chiều hợp lệ ngày 15/09",
                ),
                user=hr_user,
                db=db,
            )
            self.assertTrue(res_ok["success"])

            p_status = (
                await db.execute(
                    text("SELECT payment_status FROM payrolls WHERE employee_id = :emp AND salary_period = '2025-09'"),
                    {"emp": emp_id},
                )
            ).scalar_one()
            self.assertEqual(p_status, "NEEDS_RECALCULATION")

            # 6) Chồng lấn khung giờ với phiên đã có trong ngày -> chặn 409
            with self.assertRaises(HTTPException) as ctx_overlap:
                await create_manual_attendance_session(
                    body=ManualAttendanceCreateRequest(
                        employee_id=emp_id,
                        work_date=work_day,
                        shift_id=2,
                        store_id=store_id,
                        check_in_time="2025-09-15T15:00",
                        check_out_time="2025-09-15T20:00",
                        verification_source="CAMERA_POS_LOG",
                        reason="Bổ sung trùng khung giờ ca chiều đã tồn tại",
                    ),
                    user=hr_user,
                    db=db,
                )
            self.assertEqual(ctx_overlap.exception.status_code, 409)

            # 7) Đang có OPEN_SESSION chưa check-out trong ngày -> chặn tạo mới 409
            open_day = date(2025, 9, 17)
            t_open_in = datetime.combine(open_day, time(8, 0), VIETNAM_TZ)
            with patch.object(attendances, "local_now", return_value=t_open_in):
                await attendances.check_in(CheckInRequest(shift_id=1), emp_user, db, request=None)
            with self.assertRaises(HTTPException) as ctx_open:
                await create_manual_attendance_session(
                    body=ManualAttendanceCreateRequest(
                        employee_id=emp_id,
                        work_date=open_day,
                        shift_id=1,
                        store_id=store_id,
                        check_in_time="2025-09-17T08:00",
                        check_out_time="2025-09-17T16:00",
                        verification_source="STORE_MANAGER_CONFIRM",
                        reason="Tạo mới thay vì xử lý phiên đang mở",
                    ),
                    user=hr_user,
                    db=db,
                )
            self.assertEqual(ctx_open.exception.status_code, 409)

            # 8) Kỳ lương đã CONFIRMED -> chặn cả bổ sung mới lẫn điều chỉnh phiên cũ (409)
            await db.execute(
                text("UPDATE payrolls SET payment_status = 'CONFIRMED' WHERE employee_id = :emp AND salary_period = '2025-09'"),
                {"emp": emp_id},
            )
            with self.assertRaises(HTTPException) as ctx_locked:
                await create_manual_attendance_session(
                    body=ManualAttendanceCreateRequest(
                        employee_id=emp_id,
                        work_date=date(2025, 9, 18),
                        shift_id=1,
                        store_id=store_id,
                        check_in_time="2025-09-18T08:00",
                        check_out_time="2025-09-18T16:00",
                        verification_source="STORE_MANAGER_CONFIRM",
                        reason="Bổ sung vào kỳ lương đã khóa",
                    ),
                    user=hr_user,
                    db=db,
                )
            self.assertEqual(ctx_locked.exception.status_code, 409)

        self._run_in_rollback(scenario)

    def test_shift_reassigned_then_time_adjusted_and_sp_generate_monthly_payroll_parity(self):
        """
        Kiểm tra đồng bộ tuyệt đối giữa Monthly Attendance (Python) và sp_generate_monthly_payroll (SQL):
        - SHIFT_REASSIGNED -> TIME_ADJUSTED (giữ nguyên ca mới) phải đồng bộ attendance_context.actual
        - Kết hợp MANUAL_SUPPLEMENT + CLOSED_AT_SHIFT_END + TIME_ADJUSTED + NEEDS_MORE_INFO
        - NEEDS_MORE_INFO phải đánh dấu DRAFT -> NEEDS_RECALCULATION và chặn 409 khi CONFIRMED.
        """
        period_str = "2025-10"
        d1 = date(2025, 10, 6)
        d2 = date(2025, 10, 7)
        d3 = date(2025, 10, 8)
        d4 = date(2025, 10, 9)
        d5 = date(2025, 10, 10)

        async def scenario(db, hr_user, emp_user, emp_id, store_id):
            base_contract_type = (
                await db.execute(
                    text("SELECT contract_type FROM contracts WHERE status = 'ACTIVE' LIMIT 1")
                )
            ).scalar_one()
            await db.execute(
                text(
                    """
                    INSERT INTO contracts (
                        employee_id, contract_number, contract_type, signed_date, start_date,
                        basic_salary, insurance_salary, status
                    ) VALUES (
                        :emp, 'HD-TEST-PARITY-01', :ctype, '2025-01-01', '2025-01-01',
                        10400000, 10400000, 'ACTIVE'
                    )
                    """
                ),
                {"emp": emp_id, "ctype": base_contract_type},
            )

            # 1) d1: Check-in shift 1 lúc 13:00 (chưa có lịch) -> SHIFT_REASSIGNED sang shift 2 -> TIME_ADJUSTED giữ shift 2 (13:00-21:00)
            with patch.object(attendances, "local_now", return_value=datetime.combine(d1, time(13, 0), VIETNAM_TZ)):
                r1 = await attendances.check_in(CheckInRequest(shift_id=1), emp_user, db, request=None)
            aid1 = r1["attendance_id"]
            await resolve_attendance_session(
                session_id=aid1,
                body=ResolveSessionRequest(decision="SHIFT_REASSIGNED", new_shift_id=2, reason="Đổi sang ca chiều", version=0),
                user=hr_user,
                db=db,
            )
            res1_adj = await resolve_attendance_session(
                session_id=aid1,
                body=ResolveSessionRequest(
                    decision="TIME_ADJUSTED",
                    adjusted_check_in_time=f"{d1.isoformat()}T13:00",
                    adjusted_check_out_time=f"{d1.isoformat()}T21:00",
                    verification_source="STORE_MANAGER_CONFIRM",
                    reason="Điều chỉnh giờ ra ca chiều sau khi đã đổi ca",
                    version=1,
                ),
                user=hr_user,
                db=db,
            )
            s1 = res1_adj["updated_session"]
            self.assertEqual(s1["attendance_context"]["actual"]["shift_id"], 2)
            self.assertEqual(s1["payable_hours"], 8.0)
            self.assertEqual(await fetch_sql_payable(db, aid1), 8.0)

            # 2) d2: MANUAL_SUPPLEMENT (8.00h)
            await self._assign_schedule(db, emp_id, store_id, 2, d2)
            res2 = await create_manual_attendance_session(
                body=ManualAttendanceCreateRequest(
                    employee_id=emp_id,
                    work_date=d2,
                    shift_id=2,
                    store_id=store_id,
                    check_in_time=f"{d2.isoformat()}T13:00",
                    check_out_time=f"{d2.isoformat()}T21:00",
                    verification_source="CAMERA_POS_LOG",
                    reason="Bổ sung công ngày 07/10",
                ),
                user=hr_user,
                db=db,
            )
            s2 = res2["created_session"]

            # 3) d3: CLOSED_AT_SHIFT_END (8.00h)
            await self._assign_schedule(db, emp_id, store_id, 2, d3)
            with patch.object(attendances, "local_now", return_value=datetime.combine(d3, time(13, 0), VIETNAM_TZ)):
                r3 = await attendances.check_in(CheckInRequest(shift_id=2), emp_user, db, request=None)
            res3 = await resolve_attendance_session(
                session_id=r3["attendance_id"],
                body=ResolveSessionRequest(
                    decision="CLOSED_AT_SHIFT_END",
                    reason="Chốt giờ ra cuối ca 08/10",
                    version=0,
                ),
                user=hr_user,
                db=db,
            )
            s3 = res3["updated_session"]

            # 4) d4: TIME_ADJUSTED về sớm 19:30 -> 6.50h
            await self._assign_schedule(db, emp_id, store_id, 2, d4)
            with patch.object(attendances, "local_now", return_value=datetime.combine(d4, time(13, 0), VIETNAM_TZ)):
                r4 = await attendances.check_in(CheckInRequest(shift_id=2), emp_user, db, request=None)
            res4 = await resolve_attendance_session(
                session_id=r4["attendance_id"],
                body=ResolveSessionRequest(
                    decision="TIME_ADJUSTED",
                    adjusted_check_in_time=f"{d4.isoformat()}T13:00",
                    adjusted_check_out_time=f"{d4.isoformat()}T19:30",
                    verification_source="HANDOVER_LOG",
                    reason="Về sớm lúc 19:30 ngày 09/10",
                    version=0,
                ),
                user=hr_user,
                db=db,
            )
            s4 = res4["updated_session"]

            # 5) d5: NEEDS_MORE_INFO (hold 0.00h)
            await self._assign_schedule(db, emp_id, store_id, 2, d5)
            with patch.object(attendances, "local_now", return_value=datetime.combine(d5, time(13, 0), VIETNAM_TZ)):
                r5 = await attendances.check_in(CheckInRequest(shift_id=2), emp_user, db, request=None)
            aid5 = r5["attendance_id"]
            res5 = await resolve_attendance_session(
                session_id=aid5,
                body=ResolveSessionRequest(
                    decision="NEEDS_MORE_INFO",
                    reason="Chờ giải trình thêm",
                    version=0,
                ),
                user=hr_user,
                db=db,
            )
            s5 = res5["updated_session"]

            summary = summarize_work_sessions([s1, s2, s3, s4, s5])
            self.assertEqual(summary["working_days"], 4)
            self.assertEqual(summary["actual_work_hours"], 30.5)

            # Chạy sp_generate_monthly_payroll thật trong transaction rollback
            await db.execute(
                text("CALL public.sp_generate_monthly_payroll(:period, :hr_id, :emp_id)"),
                {"period": period_str, "hr_id": 1, "emp_id": emp_id},
            )
            pr = (
                await db.execute(
                    text(
                        """
                        SELECT payroll_id, actual_working_days, actual_work_hours, payment_status
                        FROM payrolls
                        WHERE salary_period = :period AND employee_id = :emp_id
                        """
                    ),
                    {"period": period_str, "emp_id": emp_id},
                )
            ).mappings().one()
            self.assertEqual(float(pr["actual_working_days"]), 4.0)
            self.assertEqual(float(pr["actual_work_hours"]), 30.5)
            self.assertEqual(pr["payment_status"], "DRAFT")

            penalty = (
                await db.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(amount), 0)
                        FROM payroll_details
                        WHERE payroll_id = :pid AND item_code = 'PENALTY'
                        """
                    ),
                    {"pid": pr["payroll_id"]},
                )
            ).scalar_one()
            self.assertEqual(float(penalty), 0.0)

            # Chuyển d5 từ NEEDS_MORE_INFO sang CLOSED_AT_SHIFT_END -> DRAFT tự chuyển NEEDS_RECALCULATION
            await resolve_attendance_session(
                session_id=aid5,
                body=ResolveSessionRequest(
                    decision="CLOSED_AT_SHIFT_END",
                    reason="Đã bổ sung xác nhận chốt cuối ca",
                    version=1,
                ),
                user=hr_user,
                db=db,
            )
            st_after = (
                await db.execute(
                    text("SELECT payment_status FROM payrolls WHERE payroll_id = :pid"),
                    {"pid": pr["payroll_id"]},
                )
            ).scalar_one()
            self.assertEqual(st_after, "NEEDS_RECALCULATION")

            # Đổi lại NEEDS_MORE_INFO khi payroll đang CONFIRMED -> phải chặn 409
            await db.execute(
                text("UPDATE payrolls SET payment_status = 'CONFIRMED' WHERE payroll_id = :pid"),
                {"pid": pr["payroll_id"]},
            )
            with self.assertRaises(HTTPException) as ctx_hold_lock:
                await resolve_attendance_session(
                    session_id=aid5,
                    body=ResolveSessionRequest(
                        decision="NEEDS_MORE_INFO",
                        reason="Thử chuyển hold trên kỳ đã chốt",
                        version=2,
                    ),
                    user=hr_user,
                    db=db,
                )
            self.assertEqual(ctx_hold_lock.exception.status_code, 409)

        self._run_in_rollback(scenario)


if __name__ == "__main__":
    unittest.main()
