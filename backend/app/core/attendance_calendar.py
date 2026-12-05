"""Read-only daily attendance for the monthly attendance grid."""

from collections import defaultdict
from datetime import timedelta
import json

from sqlalchemy import text

from app.core.attendance import local_now, local_time
from app.core.leave_days import working_dates
from app.core.work_schedule import interval


def calendar_day(schedules, sessions, leaves, now):
    worked = [s for s in sessions if s['status'] != 'ABSENT' and not s.get('is_excluded') and s['check_in_time']]
    absent = any(s['status'] == 'ABSENT' and not s.get('is_excluded') for s in sessions)
    covered = set()
    open_shift = False
    issues = []
    for session in worked:
        context = session.get('attendance_context') or {}
        if isinstance(context, str):
            try:
                context = json.loads(context)
            except ValueError:
                context = {}
        planned_id = (context.get('planned') or {}).get('schedule_id')
        matching = next((shift for shift in schedules if (
            str(shift['schedule_id']) == str(planned_id) if planned_id is not None else
            shift['shift_id'] == session['shift_id'] and shift['store_id'] == session['store_id']
        )), None)
        if matching:
            covered.add(matching['schedule_id'])
        if not session['check_out_time']:
            shift_end = session.get('calendar_shift_end')
            if not shift_end and matching:
                shift_end = matching['ends_at']
            if shift_end and local_time(session['check_in_time']) <= now < shift_end and session.get('review_decision') != 'NEEDS_MORE_INFO':
                open_shift = True
            else:
                issues.append('Thiếu giờ ra')
        elif session.get('needs_hr_review'):
            issues.append('Có lượt chấm công cần đối soát')

    missing = [shift for shift in schedules if shift['schedule_id'] not in covered and shift['ends_at'] <= now]
    if absent and worked:
        issues.append('Có ca vắng và ca đã đi làm trong cùng ngày')
    if leaves and worked:
        issues.append('Có cả lượt chấm công và phép đã duyệt')
    if any(s.get('is_excluded') for s in sessions):
        issues.append('Có lượt chấm công bị loại khỏi tính công')
    if any(not s['check_in_time'] and s['check_out_time'] for s in sessions):
        issues.append('Thiếu giờ vào')
    if missing and not (leaves or (absent and not worked)):
        issues.append(f'{len(missing)} ca đã kết thúc chưa có lượt chấm công khớp lịch')

    late = any(s.get('is_valid_late') for s in worked)
    early = any(s.get('is_valid_early') for s in worked)
    if issues:
        status = 'REVIEW'
    elif leaves:
        status = 'LEAVE'
    elif absent:
        status = 'ABSENT'
    elif open_shift or any(s['schedule_id'] not in covered and s['ends_at'] > now for s in schedules):
        status = 'PENDING'
    elif late or early:
        status = 'LATE_EARLY' if late and early else 'LATE' if late else 'EARLY'
    elif any(s.get('is_grace_late') for s in worked):
        status = 'GRACE'
    else:
        status = 'NORMAL' if worked else 'REVIEW'
        if not worked:
            issues.append('Chưa có lượt chấm công hợp lệ')

    return {
        'status': status,
        'issues': list(dict.fromkeys(issues)),
        'shifts': [{key: s[key] for key in ('schedule_id', 'shift_name', 'starts_at', 'ends_at')} for s in schedules],
        'sessions': [{
            'attendance_id': s['attendance_id'],
            'shift_name': s['shift_name'],
            'check_in_time': local_time(s['check_in_time']) if s['check_in_time'] else None,
            'check_out_time': local_time(s['check_out_time']) if s['check_out_time'] else None,
            'status': s['status'],
            'late_minutes': s['late_minutes'] if s.get('is_valid_late') or s.get('is_grace_late') else 0,
            'early_minutes': s['early_minutes'] if s.get('is_valid_early') else 0,
            'is_grace_late': bool(s.get('is_grace_late')),
        } for s in sessions],
        'leaves': [{key: leave[key] for key in ('request_id', 'type_name', 'is_paid')} for leave in leaves],
    }


async def monthly_calendar(db, params, people, sessions, leaves):
    start, end = params['start'], params['end']
    holidays = dict((await db.execute(text('''
        SELECT holiday_date, holiday_name FROM public_holidays WHERE holiday_date BETWEEN :start AND :end
    '''), params)).all())
    day_rows = defaultdict(lambda: defaultdict(lambda: ([], [], [])))
    schedules = (await db.execute(text('''
        SELECT ws.schedule_id, ws.employee_id, ws.work_date, ws.shift_id, ws.store_id,
               ws.starts_at, ws.ends_at, sh.shift_name, sh.start_time, sh.end_time
        FROM work_schedules ws JOIN work_shifts sh USING(shift_id)
        WHERE ws.employee_id=ANY(:ids) AND ws.work_date BETWEEN :start AND :end
          AND ws.cancelled_at IS NULL
        ORDER BY ws.work_date, sh.start_time, ws.schedule_id
    '''), params)).mappings().all()
    for row in schedules:
        shift = dict(row)
        if not (shift['starts_at'] and shift['ends_at']):
            shift['starts_at'], shift['ends_at'] = interval(row['work_date'], row['start_time'], row['end_time'])
        day_rows[row['employee_id']][row['work_date']][0].append(shift)
    for session in sessions:
        if session['status'] not in ('ANNUAL_LEAVE', 'UNPAID_LEAVE') or session['check_in_time'] or session['check_out_time']:
            day_rows[session['employee_id']][session['work_date']][1].append(session)
    for leave in leaves:
        leave_start, leave_end = max(start, leave['start_date']), min(end, leave['end_date'])
        dates = working_dates(leave_start, leave_end, holidays)
        if leave['type_code'] == 'THAI_SAN':
            dates = [leave_start + timedelta(days=i) for i in range((leave_end - leave_start).days + 1)]
        for day in dates:
            day_rows[leave['employee_id']][day][2].append(leave)
    now = local_now()
    for person in people:
        person['calendar_days'] = {
            day.isoformat(): calendar_day(*records, now)
            for day, records in day_rows[person['employee_id']].items()
        }
    return {'today': now.date().isoformat(), 'holidays': {d.isoformat(): name for d, name in holidays.items()}}
