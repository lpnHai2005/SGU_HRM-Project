from datetime import date, datetime, time, timedelta

import pytest

from app.core.attendance import VIETNAM_TZ
from app.core.attendance_calendar import calendar_day


DAY = date(2026, 11, 9)


def at(hour):
    return datetime.combine(DAY, time(hour), VIETNAM_TZ)


MORNING = dict(schedule_id=1, shift_id=1, store_id=1, shift_name='Ca sáng', starts_at=at(8), ends_at=at(12))
AFTERNOON = dict(schedule_id=2, shift_id=2, store_id=1, shift_name='Ca chiều', starts_at=at(13), ends_at=at(17))
WORKED = dict(attendance_id=1, shift_id=1, store_id=1, shift_name='Ca sáng', status='NORMAL', check_in_time=at(8), check_out_time=at(12))
LEAVE = dict(request_id=1, type_name='Phép năm', is_paid=True)
ABSENT = {**WORKED, 'status': 'ABSENT', 'check_in_time': None, 'check_out_time': None}


@pytest.mark.parametrize(('schedules', 'sessions', 'leaves', 'now', 'expected'), [
    ([MORNING], [], [], at(9), 'PENDING'),
    ([MORNING], [], [], at(12), 'PENDING_SYNC'),
    ([MORNING], [], [], at(12) + timedelta(minutes=29), 'PENDING_SYNC'),
    ([MORNING], [], [], at(12) + timedelta(minutes=30), 'SUSPECTED_ABSENCE'),
    ([MORNING], [{**WORKED, 'check_in_time': None, 'check_out_time': None}], [], at(18), 'SUSPECTED_ABSENCE'),
    ([MORNING], [{**WORKED, 'check_in_time': None}], [], at(18), 'REVIEW'),
    ([MORNING], [{**WORKED, 'check_out_time': None}], [], at(12), 'REVIEW'),
    ([MORNING], [], [LEAVE], at(18), 'LEAVE'),
    ([MORNING], [ABSENT], [], at(18), 'ABSENT'),
    ([MORNING], [WORKED], [], at(18), 'NORMAL'),
    ([MORNING], [{**WORKED, 'is_valid_late': True, 'late_minutes': 20}], [], at(18), 'LATE'),
    ([MORNING], [{**WORKED, 'is_grace_late': True, 'late_minutes': 10}], [], at(18), 'GRACE'),
    ([MORNING, AFTERNOON], [WORKED], [], at(18), 'SUSPECTED_ABSENCE'),
    ([MORNING, AFTERNOON], [WORKED], [], at(14), 'PENDING'),
    ([MORNING], [WORKED], [LEAVE], at(18), 'REVIEW'),
    ([MORNING], [WORKED, ABSENT], [], at(18), 'REVIEW'),
    ([AFTERNOON], [WORKED], [], at(18), 'REVIEW'),
])
def test_daily_status(schedules, sessions, leaves, now, expected):
    assert calendar_day(schedules, sessions, leaves, now)['status'] == expected


def test_open_overnight_shift_needs_review_only_after_end():
    overnight_end = at(6) + timedelta(days=1)
    session = {**WORKED, 'check_in_time': at(22), 'check_out_time': None, 'calendar_shift_end': overnight_end}
    assert calendar_day([], [session], [], overnight_end - timedelta(minutes=1))['status'] == 'PENDING'
    assert calendar_day([], [session], [], overnight_end)['issues'] == ['Thiếu giờ ra']


@pytest.mark.parametrize(('session', 'now', 'reason'), [
    ({**WORKED, 'check_out_time': None}, at(10), None),
    ({**WORKED, 'check_out_time': None}, at(12), 'Thiếu giờ ra'),
    ({**WORKED, 'check_in_time': None}, at(18), 'Thiếu giờ vào'),
    ({**WORKED, 'payroll_hold': True}, at(18), 'Chưa xác định được giờ công'),
    ({**WORKED, 'needs_hr_review': True}, at(18), None),
    ({**WORKED, 'check_out_time': None, 'is_excluded': True}, at(18), None),
])
def test_only_unresolved_work_hours_require_payroll_review(session, now, reason):
    day = calendar_day([MORNING], [session], [], now)
    assert day['payroll_review_sessions'] == ([{'attendance_id': 1, 'reason': reason}] if reason else [])


def test_snapshot_matches_the_original_shift_after_reassignment():
    session = {**WORKED, 'shift_id': 3, 'attendance_context': {'planned': {'schedule_id': 1}}}
    assert calendar_day([MORNING], [session], [], at(18))['status'] == 'NORMAL'


def test_confirmed_absence_covers_only_the_assigned_shift():
    session = {**ABSENT, 'attendance_context': {'planned': {'schedule_id': 1}}}
    assert calendar_day([MORNING], [session], [], at(18))['status'] == 'ABSENT'
    assert calendar_day([MORNING, AFTERNOON], [session], [], at(14))['status'] == 'PENDING'
    assert calendar_day([MORNING, AFTERNOON], [session], [], at(18))['status'] == 'SUSPECTED_ABSENCE'


def test_distinct_worked_and_absent_shifts_are_both_confirmed():
    afternoon_absence = {**ABSENT, 'shift_id': 2, 'attendance_context': {'planned': {'schedule_id': 2}}}
    day = calendar_day([MORNING, AFTERNOON], [WORKED, afternoon_absence], [], at(18))
    assert day['status'] == 'PARTIAL_ABSENCE'
    assert [session['status'] for session in day['sessions']] == ['NORMAL', 'ABSENT']
    assert not day['issues']


def test_suspected_absence_identifies_only_the_unpunched_shift():
    day = calendar_day([MORNING, AFTERNOON], [WORKED], [], at(18))
    assert day['suspected_absences'] == [AFTERNOON['schedule_id']]
    assert day['sessions'][0]['status'] == 'NORMAL'
    assert calendar_day([MORNING, AFTERNOON], [WORKED], [LEAVE], at(18))['suspected_absences'] == []


def test_overnight_absence_waits_until_the_day_after_the_shift_starts():
    overnight_end = at(6) + timedelta(days=1)
    overnight = {**MORNING, 'starts_at': at(22), 'ends_at': overnight_end}
    assert calendar_day([overnight], [], [], at(23))['status'] == 'PENDING'
    assert calendar_day([overnight], [], [], overnight_end)['status'] == 'PENDING_SYNC'
    assert calendar_day([overnight], [], [], overnight_end + timedelta(minutes=30))['status'] == 'SUSPECTED_ABSENCE'
