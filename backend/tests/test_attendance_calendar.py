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
    ([MORNING], [], [], at(12), 'REVIEW'),
    ([MORNING], [], [LEAVE], at(18), 'LEAVE'),
    ([MORNING], [ABSENT], [], at(18), 'ABSENT'),
    ([MORNING], [WORKED], [], at(18), 'NORMAL'),
    ([MORNING], [{**WORKED, 'is_valid_late': True, 'late_minutes': 20}], [], at(18), 'LATE'),
    ([MORNING], [{**WORKED, 'is_grace_late': True, 'late_minutes': 10}], [], at(18), 'GRACE'),
    ([MORNING, AFTERNOON], [WORKED], [], at(18), 'REVIEW'),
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


def test_snapshot_matches_the_original_shift_after_reassignment():
    session = {**WORKED, 'shift_id': 3, 'attendance_context': {'planned': {'schedule_id': 1}}}
    assert calendar_day([MORNING], [session], [], at(18))['status'] == 'NORMAL'
