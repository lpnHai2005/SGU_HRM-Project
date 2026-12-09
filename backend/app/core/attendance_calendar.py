"""Read-only daily attendance for the monthly attendance grid."""

from collections import defaultdict
from calendar import monthrange
from datetime import timedelta
import json

from sqlalchemy import text

from app.core.attendance import local_now, local_time
from app.core.leave_days import working_dates
from app.core.work_schedule import interval


ABSENCE_SYNC_DELAY = timedelta(minutes=30)


def planned_schedule_id(session):
    context = session.get('attendance_context') or {}
    if isinstance(context, str):
        try:
            context = json.loads(context)
        except ValueError:
            context = {}
    return (context.get('planned') or {}).get('schedule_id')


def session_schedule(schedules, session):
    planned_id = planned_schedule_id(session)
    return next((shift for shift in schedules if (
        str(shift['schedule_id']) == str(planned_id) if planned_id is not None else
        shift['shift_id'] == session['shift_id'] and shift['store_id'] == session['store_id']
    )), None)


def calendar_day(schedules, sessions, leaves, now):
    worked = [s for s in sessions if s['status'] != 'ABSENT' and not s.get('is_excluded') and s['check_in_time']]
    absent = [s for s in sessions if s['status'] == 'ABSENT' and not s.get('is_excluded')]
    worked_shifts = set()
    absent_shifts = set()
    legacy_day_absent = False
    open_shift = False
    unmatched_work = False
    issues = []
    payroll_review_sessions = {}
    for session in worked + absent:
        if session['status'] == 'ABSENT' and planned_schedule_id(session) is None:
            legacy_day_absent = True
            continue
        matching = session_schedule(schedules, session)
        if matching:
            (absent_shifts if session['status'] == 'ABSENT' else worked_shifts).add(matching['schedule_id'])
        if session['status'] == 'ABSENT':
            continue
        if not matching:
            unmatched_work = True
        if not session['check_out_time']:
            shift_end = session.get('calendar_shift_end')
            if not shift_end and matching:
                shift_end = matching['ends_at']
            if shift_end and local_time(session['check_in_time']) <= now < shift_end and session.get('review_decision') != 'NEEDS_MORE_INFO':
                open_shift = True
            else:
                issues.append('Thiếu giờ ra')
                payroll_review_sessions[session['attendance_id']] = 'Thiếu giờ ra'
        elif (session.get('payroll_hold') or
              local_time(session['check_out_time']) <= local_time(session['check_in_time'])):
            issues.append('Chưa xác định được giờ công')
            payroll_review_sessions[session['attendance_id']] = 'Chưa xác định được giờ công'
        elif session.get('needs_hr_review'):
            issues.append('Có lượt chấm công cần đối soát')

    covered = worked_shifts | absent_shifts
    missing = [shift for shift in schedules if shift['schedule_id'] not in covered and shift['ends_at'] <= now]
    missing_check_in = [s for s in sessions if not s['check_in_time'] and s['check_out_time']]
    suspected_absences = []
    waiting_for_sync = False
    if absent and worked and (
        len(absent_shifts) != len(absent) or len(worked_shifts) != len(worked) or absent_shifts & worked_shifts
    ):
        issues.append('Có ca vắng và ca đã đi làm trong cùng ngày')
    if leaves and worked:
        issues.append('Có cả lượt chấm công và phép đã duyệt')
    if any(s.get('is_excluded') for s in sessions):
        issues.append('Có lượt chấm công bị loại khỏi tính công')
    if missing_check_in:
        issues.append('Thiếu giờ vào')
        for session in missing_check_in:
            if not session.get('is_excluded'):
                payroll_review_sessions[session['attendance_id']] = 'Thiếu giờ vào'
    if missing and not (leaves or (legacy_day_absent and not worked)):
        if unmatched_work or missing_check_in or any(s.get('is_excluded') for s in sessions):
            issues.append(f'{len(missing)} ca đã kết thúc chưa có lượt chấm công khớp lịch')
        else:
            suspected_absences = [
                shift['schedule_id'] for shift in missing if shift['ends_at'] + ABSENCE_SYNC_DELAY <= now
            ]
            waiting_for_sync = len(suspected_absences) < len(missing)

    late = any(s.get('is_valid_late') for s in worked)
    early = any(s.get('is_valid_early') for s in worked)
    if issues:
        status = 'REVIEW'
    elif leaves:
        status = 'LEAVE'
    elif suspected_absences:
        status = 'SUSPECTED_ABSENCE'
    elif waiting_for_sync:
        status = 'PENDING_SYNC'
    elif open_shift or (not legacy_day_absent and any(
        s['schedule_id'] not in covered and s['ends_at'] > now for s in schedules
    )):
        status = 'PENDING'
    elif absent and worked:
        status = 'PARTIAL_ABSENCE'
    elif absent:
        status = 'ABSENT'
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
        'suspected_absences': suspected_absences,
        'payroll_review_sessions': [
            {'attendance_id': aid, 'reason': reason} for aid, reason in payroll_review_sessions.items()
        ],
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


async def monthly_attendance_review_counts(db, start, prepare_session):
    end = start.replace(day=monthrange(start.year, start.month)[1])
    params = {'start': start, 'end': end}
    ids = (await db.execute(text('''
        SELECT e.employee_id FROM employees e
        WHERE e.join_date <= :end AND (e.resignation_date IS NULL OR e.resignation_date >= :start)
          AND (EXISTS (
              SELECT 1 FROM work_schedules ws
              WHERE ws.employee_id = e.employee_id AND ws.cancelled_at IS NULL AND ws.work_date BETWEEN :start AND :end
          ) OR EXISTS (
              SELECT 1 FROM attendances a
              WHERE a.employee_id = e.employee_id AND a.work_date BETWEEN :start AND :end
          ))
    '''), params)).scalars().all()
    if not ids:
        return {'employee_count': 0, 'shift_count': 0, 'review_employee_count': 0, 'review_session_count': 0}

    params['ids'] = ids
    sessions = [dict(row) for row in (await db.execute(text('''
        SELECT a.attendance_id, a.employee_id, a.work_date, a.shift_id, a.store_id, a.status,
               sh.shift_name, a.check_in_time, a.check_out_time, a.attendance_context, a.actual_work_hours,
               a.late_minutes, a.early_minutes, a.overtime_hours,
               a.attendance_context->>'schedule_status' AS schedule_status,
               sh.start_time AS scheduled_start, sh.end_time AS scheduled_end, sh.work_hours AS scheduled_hours,
               sh.break_minutes
        FROM attendances a LEFT JOIN work_shifts sh USING (shift_id)
        WHERE a.employee_id = ANY(:ids) AND a.work_date BETWEEN :start AND :end
    '''), params)).mappings().all()]
    for session in sessions:
        prepare_session(session)
    leaves = (await db.execute(text('''
        SELECT lr.request_id, lr.employee_id, lr.start_date, lr.end_date,
               COALESCE(lt.is_paid, TRUE) AS is_paid, lt.type_name, lt.type_code
        FROM leave_requests lr LEFT JOIN leave_types lt USING (leave_type_id)
        WHERE lr.employee_id = ANY(:ids) AND lr.status = 'HR_APPROVED'
          AND lr.start_date <= :end AND lr.end_date >= :start
    '''), params)).mappings().all()
    people = [{'employee_id': employee_id} for employee_id in ids]
    await monthly_calendar(db, params, people, sessions, leaves)
    counts = [sum(len(day['suspected_absences']) for day in person['calendar_days'].values()) for person in people]
    reviews = [sum(len(day['payroll_review_sessions']) for day in person['calendar_days'].values()) for person in people]
    return {
        'employee_count': sum(count > 0 for count in counts),
        'shift_count': sum(counts),
        'review_employee_count': sum(count > 0 for count in reviews),
        'review_session_count': sum(reviews),
    }
