"""Scoped workforce read models shared by web and mobile."""
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta, time
from math import ceil
from fastapi import APIRouter, Depends, Query, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from urllib.parse import urlsplit
import base64
import hashlib
import httpx
import json
import logging
import os
import re
from app.api.deps import get_current_user, client_ip_var
from app.core.attendance import MAX_SESSION_HOURS, local_now
from app.core.attendance_calendar import calendar_day, monthly_calendar, session_schedule
from app.core.config import settings
from app.core.database import get_db
from app.core.work_schedule import interval, scope

router=APIRouter()
logger=logging.getLogger(__name__)


DEFAULT_LATE_TOLERANCE_MINUTES = 15
PROJECT_GRACE_PERIOD_MINUTES = DEFAULT_LATE_TOLERANCE_MINUTES
DEFAULT_LATE_PENALTY_AMOUNT = 50000
VIETNAM_TZ = timezone(timedelta(hours=7))

# ATT-UI-04 Standardized Anomaly & Quality Thresholds
EXCESSIVE_LATE_THRESHOLD_MINUTES = 240
EXCESSIVE_EARLY_THRESHOLD_MINUTES = 240
SHORT_SESSION_THRESHOLD_MINUTES = 15
OVERDUE_OPEN_SESSION_DAYS = 7


def _as_vietnam_datetime(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=VIETNAM_TZ)
    return value.astimezone(VIETNAM_TZ)


def _shift_deviation_minutes(check_in, check_out, work_date, shift_start, shift_end):
    """Return late/early using the same VN wall-clock rules as check-in/out."""
    late = early = 0
    start = datetime.combine(work_date, shift_start, tzinfo=VIETNAM_TZ)
    end = datetime.combine(work_date, shift_end, tzinfo=VIETNAM_TZ)
    if shift_end <= shift_start:
        end += timedelta(days=1)
    if check_in:
        local_in = _as_vietnam_datetime(check_in)
        late = max(0, ceil((local_in - start).total_seconds() / 60))
    if check_out:
        local_out = _as_vietnam_datetime(check_out)
        early = max(0, int((end - local_out).total_seconds() / 60))
    return late, early


def _utc_datetime(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        raise ValueError("OT interval timestamp must be a datetime")
    # Legacy PostgreSQL timestamp-without-time-zone values are Vietnam wall time.
    return _as_vietnam_datetime(value).astimezone(timezone.utc)


def _merge_utc_intervals(intervals):
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def verified_ot_metrics(reconciliations, sessions, period_start, period_end):
    """Count current VERIFIED intervals once and attribute only unambiguous time.

    The input rows must come from v_overtime_verified_current. The interval ledger,
    not the raw reconciliation duration, is used so month boundaries and duplicate
    overlapping rows cannot inflate the total.
    """
    period_begin = datetime.combine(period_start, time.min, tzinfo=VIETNAM_TZ).astimezone(timezone.utc)
    period_finish = datetime.combine(period_end + timedelta(days=1), time.min,
                                     tzinfo=VIETNAM_TZ).astimezone(timezone.utc)
    sessions_by_id = {int(row["attendance_id"]): row for row in sessions if row.get("attendance_id") is not None}
    employee_intervals = defaultdict(list)
    session_intervals = defaultdict(list)
    session_request_ids = defaultdict(set)
    ambiguous_session_ids = set()

    for reconciliation in reconciliations:
        try:
            eligible = reconciliation.get("eligible_intervals") or []
            if isinstance(eligible, str):
                eligible = json.loads(eligible)
            parsed = [(_utc_datetime(item["starts_at"]), _utc_datetime(item["ends_at"]))
                      for item in eligible]
            expected_us = int(reconciliation.get("verified_microseconds") or 0)
            actual_us = sum(
                (delta := end - start).days * 86_400_000_000
                + delta.seconds * 1_000_000 + delta.microseconds
                for start, end in parsed
            )
            if expected_us != actual_us:
                logger.error("Skipping inconsistent current VERIFIED OT interval ledger for request_id=%s",
                             reconciliation.get("request_id"))
                continue
        except (TypeError, ValueError, KeyError, json.JSONDecodeError):
            logger.error("Skipping malformed current VERIFIED OT interval ledger for request_id=%s",
                         reconciliation.get("request_id"))
            continue

        employee_id = int(reconciliation["employee_id"])
        attendance_ids = {int(value) for value in (reconciliation.get("attendance_ids") or [])}
        for start, end in parsed:
            clipped = (max(start, period_begin), min(end, period_finish))
            if clipped[1] <= clipped[0]:
                continue
            employee_intervals[employee_id].append(clipped)

            candidates = []
            for attendance_id in attendance_ids:
                session = sessions_by_id.get(attendance_id)
                if not session or int(session.get("employee_id") or -1) != employee_id:
                    continue
                check_in = session.get("check_in_time")
                check_out = session.get("check_out_time")
                if not check_in or not check_out:
                    continue
                session_start, session_end = _utc_datetime(check_in), _utc_datetime(check_out)
                overlap = (max(clipped[0], session_start), min(clipped[1], session_end))
                if overlap[1] > overlap[0]:
                    candidates.append((attendance_id, overlap))

            overlap_found = False
            for index, (_, left) in enumerate(candidates):
                if any(left[0] < right[1] and right[0] < left[1]
                       for _, right in candidates[index + 1:]):
                    overlap_found = True
                    break
            if overlap_found:
                ambiguous_session_ids.update(attendance_id for attendance_id, _ in candidates)
                continue
            for attendance_id, overlap in candidates:
                session_intervals[attendance_id].append(overlap)
                session_request_ids[attendance_id].add(int(reconciliation["request_id"]))

    employee_hours = {
        employee_id: sum((end - start).total_seconds() for start, end in _merge_utc_intervals(intervals)) / 3600
        for employee_id, intervals in employee_intervals.items()
    }
    session_hours = {
        attendance_id: sum((end - start).total_seconds() for start, end in _merge_utc_intervals(intervals)) / 3600
        for attendance_id, intervals in session_intervals.items()
    }
    return employee_hours, session_hours, session_request_ids, ambiguous_session_ids


LATE_POLICY_SELECT = """
    SELECT setting_key, setting_value FROM public.system_settings
    WHERE setting_key IN ('LATE_TOLERANCE_MINUTES', 'LATE_PENALTY_AMOUNT')
"""


def _late_policy_values(rows) -> tuple[int, int]:
    tolerance = DEFAULT_LATE_TOLERANCE_MINUTES
    penalty = DEFAULT_LATE_PENALTY_AMOUNT
    try:
        for key, value in rows:
            if key == 'LATE_TOLERANCE_MINUTES' and value:
                tolerance = int(float(value))
            elif key == 'LATE_PENALTY_AMOUNT' and value:
                penalty = int(float(value))
    except (ValueError, TypeError, OverflowError) as e:
        logger.debug("Invalid late policy setting: %s", e)
    return tolerance, penalty


async def get_late_policy_settings(db: AsyncSession) -> tuple[int, int]:
    try:
        check_table = await db.execute(text("SELECT to_regclass('public.system_settings') IS NOT NULL"))
        if check_table.scalar_one():
            return _late_policy_values((await db.execute(text(LATE_POLICY_SELECT))).all())
    except Exception as e:
        logger.debug("Policy settings query failed, falling back to defaults: %s", e)
    return DEFAULT_LATE_TOLERANCE_MINUTES, DEFAULT_LATE_PENALTY_AMOUNT


def is_valid_late_session(row: dict, tolerance_minutes: int = 15) -> bool:
    """
    Conditions for valid late attendance session (ATT-UI-04 §II.2 & §IV.A):
    1. If HR reviewed and decided CONFIRMED_LATE -> valid late session.
    2. If HR decided EXCLUDED_INVALID or NEEDS_MORE_INFO -> not valid late.
    3. Normal technical checks:
       - late_minutes > tolerance_minutes
       - Has check_in_time and check_out_time
       - Not UNSCHEDULED, SHIFT_MISMATCH, OUTSIDE_SHIFT, INVALID_TIME
       - raw_duration_minutes > SHORT_SESSION_THRESHOLD_MINUTES (15)
       - late_minutes <= EXCESSIVE_LATE_THRESHOLD_MINUTES (240)
       - quality_status not in ("SHORT_SESSION", "OUTSIDE_SHIFT", "NEEDS_REVIEW", "OPEN_SESSION", "INVALID_TIME")
       - No anomaly flags in ("SHORT_SESSION", "SHIFT_MISMATCH", "UNSCHEDULED", "EXCESSIVE_LATE", "OPEN_SESSION", "INVALID_TIME")
    """
    ctx = row.get("attendance_context") or {}
    if isinstance(ctx, str):
        try:
            ctx = json.loads(ctx)
        except Exception:
            ctx = {}
    hr_rev = ctx.get("hr_review") or row.get("hr_review")
    if hr_rev:
        decision = hr_rev.get("review_decision")
        if decision == "CONFIRMED_LATE":
            return True
        if decision in ("CONFIRMED_RAW_WORK", "EXCLUDED_INVALID", "NEEDS_MORE_INFO"):
            return False

    late_m = int(row.get("late_minutes") or 0)
    if late_m <= tolerance_minutes:
        return False
    if not row.get("check_in_time") or not row.get("check_out_time"):
        return False
    sched_status = row.get("schedule_status")
    if sched_status in ("SHIFT_MISMATCH", "UNSCHEDULED", "OUTSIDE_SHIFT", "INVALID_TIME"):
        return False
    raw_dur = row.get("raw_duration_minutes")
    if raw_dur is not None and raw_dur <= SHORT_SESSION_THRESHOLD_MINUTES:
        return False
    if late_m > EXCESSIVE_LATE_THRESHOLD_MINUTES:
        return False
    quality_status = row.get("session_quality_status", "NORMAL")
    if quality_status in ("SHORT_SESSION", "OUTSIDE_SHIFT", "NEEDS_REVIEW", "OPEN_SESSION", "INVALID_TIME"):
        return False
    flags = row.get("quality_flags") or []
    if any(f in flags for f in ("SHORT_SESSION", "SHIFT_MISMATCH", "UNSCHEDULED", "EXCESSIVE_LATE", "OPEN_SESSION", "INVALID_TIME")):
        return False
    return True


def is_grace_late_session(row: dict, tolerance_minutes: int = 15) -> bool:
    """
    Grace late session: valid session with 1 <= late_minutes <= tolerance_minutes.
    Exempt from penalty (0 VND), not counted in late_day_count.
    """
    ctx = row.get("attendance_context") or {}
    if isinstance(ctx, str):
        try:
            ctx = json.loads(ctx)
        except Exception:
            ctx = {}
    hr_rev = ctx.get("hr_review") or row.get("hr_review")
    if hr_rev:
        decision = hr_rev.get("review_decision")
        if decision in ("CONFIRMED_RAW_WORK", "CONFIRMED_LATE", "EXCLUDED_INVALID", "NEEDS_MORE_INFO"):
            return False

    late_m = int(row.get("late_minutes") or 0)
    if not (1 <= late_m <= tolerance_minutes):
        return False
    if not row.get("check_in_time") or not row.get("check_out_time"):
        return False
    sched_status = row.get("schedule_status")
    if sched_status in ("SHIFT_MISMATCH", "UNSCHEDULED", "OUTSIDE_SHIFT", "INVALID_TIME"):
        return False
    raw_dur = row.get("raw_duration_minutes")
    if raw_dur is not None and raw_dur <= SHORT_SESSION_THRESHOLD_MINUTES:
        return False
    quality_status = row.get("session_quality_status", "NORMAL")
    if quality_status in ("SHORT_SESSION", "OUTSIDE_SHIFT", "NEEDS_REVIEW", "OPEN_SESSION", "INVALID_TIME"):
        return False
    flags = row.get("quality_flags") or []
    if any(f in flags for f in ("SHORT_SESSION", "SHIFT_MISMATCH", "UNSCHEDULED", "EXCESSIVE_LATE", "OPEN_SESSION", "INVALID_TIME")):
        return False
    return True


def is_valid_early_session(row: dict) -> bool:
    """
    Conditions for valid early leave session (ATT-UI-04 §II.2):
    1. Has valid check_in and check_out.
    2. Has matched shift/schedule.
    3. early_minutes > 0.
    4. Not a short session (raw_duration_minutes > SHORT_SESSION_THRESHOLD_MINUTES).
    5. Not excessive anomaly (early_minutes <= EXCESSIVE_EARLY_THRESHOLD_MINUTES) without HR verification.
    6. Quality status is NORMAL with no anomaly flags.
    """
    ctx = row.get("attendance_context") or {}
    if isinstance(ctx, str):
        try:
            ctx = json.loads(ctx)
        except Exception:
            ctx = {}
    hr_rev = ctx.get("hr_review") or row.get("hr_review")
    if hr_rev:
        decision = hr_rev.get("review_decision")
        if decision in ("CONFIRMED_RAW_WORK", "EXCLUDED_INVALID", "NEEDS_MORE_INFO"):
            return False
        if decision in ("TIME_ADJUSTED", "MANUAL_SUPPLEMENT"):
            early_m = int(row.get("early_minutes") or 0)
            sched_status = row.get("schedule_status")
            return bool(
                early_m > 0
                and row.get("check_in_time")
                and row.get("check_out_time")
                and sched_status not in ("SHIFT_MISMATCH", "UNSCHEDULED", "OUTSIDE_SHIFT", "INVALID_TIME")
            )

    early_m = int(row.get("early_minutes") or 0)
    if early_m <= 0:
        return False
    if not row.get("check_in_time") or not row.get("check_out_time"):
        return False
    sched_status = row.get("schedule_status")
    if sched_status in ("SHIFT_MISMATCH", "UNSCHEDULED", "OUTSIDE_SHIFT", "INVALID_TIME"):
        return False
    raw_dur = row.get("raw_duration_minutes")
    if raw_dur is not None and raw_dur <= SHORT_SESSION_THRESHOLD_MINUTES:
        return False
    if early_m > EXCESSIVE_EARLY_THRESHOLD_MINUTES:
        return False
    quality_status = row.get("session_quality_status", "NORMAL")
    if quality_status in ("SHORT_SESSION", "OUTSIDE_SHIFT", "NEEDS_REVIEW", "OPEN_SESSION", "INVALID_TIME"):
        return False
    flags = row.get("quality_flags") or []
    if any(f in flags for f in ("SHORT_SESSION", "SHIFT_MISMATCH", "UNSCHEDULED", "EXCESSIVE_EARLY", "OPEN_SESSION", "INVALID_TIME")):
        return False
    return True


def _as_time(value):
    if value is None:
        return None
    if isinstance(value, time):
        return value
    if isinstance(value, timedelta):  # asyncpg có thể trả TIME dạng timedelta
        return (datetime.min + value).time()
    try:
        return time.fromisoformat(str(value)[:8])
    except ValueError:
        return None


def _effective_shift_values(row: dict) -> tuple[time | None, time | None, float | None, int]:
    """Return the shift snapshot that governs this attendance session.

    The check-in snapshot is authoritative unless HR explicitly reassigned the
    session. A reassigned session uses the newly joined shift values.
    """
    ctx = row.get("attendance_context") or {}
    if isinstance(ctx, str):
        try:
            ctx = json.loads(ctx)
        except (TypeError, ValueError, json.JSONDecodeError):
            ctx = {}

    actual = ctx.get("actual") or {}
    review = ctx.get("hr_review") or {}
    reassigned = (
        review.get("review_decision") == "SHIFT_REASSIGNED"
        or (
            review.get("old_shift_id") is not None
            and review.get("new_shift_id") is not None
            and review.get("old_shift_id") != review.get("new_shift_id")
        )
    )

    def first_time(*values):
        for value in values:
            parsed = _as_time(value)
            if parsed is not None:
                return parsed
        return None

    def first_number(*values):
        for value in values:
            if value not in (None, ""):
                try:
                    return float(value)
                except (TypeError, ValueError):
                    continue
        return None

    if reassigned:
        start_values = (row.get("scheduled_start"),)
        end_values = (row.get("scheduled_end"),)
        hours_values = (row.get("scheduled_hours"), row.get("scheduled_work_hours"))
        break_values = (row.get("break_minutes"),)
    else:
        start_values = (actual.get("start_time"), row.get("scheduled_start"))
        end_values = (actual.get("end_time"), row.get("scheduled_end"))
        hours_values = (actual.get("work_hours"), row.get("scheduled_hours"), row.get("scheduled_work_hours"))
        break_values = (actual.get("break_minutes"), row.get("break_minutes"))

    start = first_time(*start_values)
    end = first_time(*end_values)
    hours = first_number(*hours_values)
    break_minutes = int(first_number(*break_values) or 0)
    return start, end, hours, max(0, break_minutes)


def _shift_window(row: dict):
    work_date = row.get("work_date")
    if isinstance(work_date, str):
        try:
            work_date = date.fromisoformat(work_date[:10])
        except ValueError:
            return None
    if not isinstance(work_date, date):
        return None

    start, end, scheduled_hours, break_minutes = _effective_shift_values(row)
    if start is None or end is None:
        return None

    shift_start = datetime.combine(work_date, start, tzinfo=VIETNAM_TZ)
    shift_end = datetime.combine(work_date, end, tzinfo=VIETNAM_TZ)
    if end <= start:
        shift_end += timedelta(days=1)
    return shift_start, shift_end, scheduled_hours, break_minutes


def in_shift_hours(row: dict) -> float | None:
    """Số giờ của phiên nằm trong khung ca (giờ Việt Nam, ca qua đêm cộng 1 ngày).

    Trả None khi thiếu check-in/check-out hoặc không xác định được khung ca.
    """
    check_in, check_out, work_date = row.get("check_in_time"), row.get("check_out_time"), row.get("work_date")
    if not check_in or not check_out or not work_date:
        return None
    window = _shift_window(row)
    if window is None:
        return None
    shift_start, shift_end, _, _ = window
    local_in, local_out = _as_vietnam_datetime(check_in), _as_vietnam_datetime(check_out)
    overlap = (min(local_out, shift_end) - max(local_in, shift_start)).total_seconds()
    return round(max(0.0, overlap) / 3600, 2)


def fixed_shift_work_components(row: dict, base_hours: float | None = None) -> dict | None:
    """Calculate payable regular time strictly inside the assigned shift.

    Time before shift start or after shift end is never added to regular hours.
    The grace period and overtime approvals are intentionally not used here;
    those are separate attendance/payroll decisions.
    """
    check_in, check_out = row.get("check_in_time"), row.get("check_out_time")
    window = _shift_window(row)
    if not check_in or not check_out or window is None:
        return None

    shift_start, shift_end, scheduled_hours, break_minutes = window
    local_in, local_out = _as_vietnam_datetime(check_in), _as_vietnam_datetime(check_out)
    if local_out <= local_in:
        return {"payable_hours": 0.0, "in_shift_hours": 0.0, "break_deducted_hours": 0.0}

    overlap_seconds = max(0.0, (min(local_out, shift_end) - max(local_in, shift_start)).total_seconds())
    in_shift = overlap_seconds / 3600.0
    recorded_hours = max(0.0, float(row.get("actual_work_hours") or 0.0))
    candidate_hours = max(0.0, float(base_hours)) if base_hours is not None else recorded_hours
    credited_before_break = min(in_shift, candidate_hours)

    midpoint = shift_start + (shift_end - shift_start) / 2
    break_hours = min(credited_before_break, break_minutes / 60.0) if (
        break_minutes > 0 and local_in <= midpoint <= local_out
    ) else 0.0

    window_net_hours = max(0.0, (shift_end - shift_start).total_seconds() / 3600.0 - break_minutes / 60.0)
    configured_cap = scheduled_hours if scheduled_hours is not None and scheduled_hours > 0 else window_net_hours
    # Inconsistent shift configuration must not create payable time beyond the
    # physical shift window after its configured break.
    cap = min(configured_cap, window_net_hours)
    payable = min(max(0.0, credited_before_break - break_hours), cap)
    return {
        "payable_hours": round(payable, 2),
        "in_shift_hours": round(in_shift, 2),
        "break_deducted_hours": round(break_hours, 2),
    }


def raw_work_credit(row: dict) -> dict:
    """Giờ được tính khi HR "Xác nhận công loại trừ thô": chỉ phần trong khung ca.

    Kết quả được lưu vào attendance_context.hr_review lúc HR xử lý phiên.
    """
    raw_hours = round(max(0.0, float(row.get("actual_work_hours") or 0)), 2)
    within_shift = in_shift_hours(row)
    # Missing fixed-shift data never falls back to raw elapsed time.
    credited = round(min(raw_hours, within_shift), 2) if within_shift is not None else 0.0
    return {"raw_work_hours": raw_hours, "credited_work_hours": credited,
            "hr_excluded_hours": round(raw_hours - credited, 2)}


def enrich_session_record(row: dict, tolerance_minutes: int = 15) -> dict:
    """
    ATT-UI-04: Normalize and enrich attendance session with explicit duration,
    quality flags, and HR review state machine without overwriting technical status.
    """
    check_in = row.get("check_in_time")
    check_out = row.get("check_out_time")
    actual_hours = float(row.get("actual_work_hours") or 0.0)
    late_m = int(row.get("late_minutes") or 0)
    early_m = int(row.get("early_minutes") or 0)
    overtime_h = float(row.get("overtime_hours") or 0.0)
    ctx = row.get("attendance_context") or {}
    if isinstance(ctx, str):
        try:
            ctx = json.loads(ctx)
        except Exception:
            ctx = {}
    actual_snapshot = ctx.get("actual") or {}

    raw_duration_minutes = None
    if check_in and check_out:
        try:
            diff_seconds = (check_out - check_in).total_seconds()
            raw_duration_minutes = max(0, round(diff_seconds / 60.0))
        except Exception:
            raw_duration_minutes = round(actual_hours * 60)
    elif check_in:
        raw_duration_minutes = None

    configured_break = actual_snapshot.get("break_minutes")
    if configured_break is None:
        configured_break = row.get("break_minutes")
    break_m = int(configured_break) if configured_break is not None else None

    # Keep the legacy response key for clients, but report elapsed time without
    # subtracting an undocumented default break from attendance hours.
    net_duration_minutes = raw_duration_minutes

    # Check if check-in occurred after shift scheduled end (for regular daytime shift)
    is_after_shift_end = False
    if check_in and row.get("scheduled_start") and row.get("scheduled_end"):
        try:
            s_start = row["scheduled_start"]
            s_end = row["scheduled_end"]
            if isinstance(s_start, str):
                s_start = datetime.strptime(s_start[:8], "%H:%M:%S").time()
            if isinstance(s_end, str):
                s_end = datetime.strptime(s_end[:8], "%H:%M:%S").time()
            c_time = check_in.time() if hasattr(check_in, 'time') else None
            if c_time and s_start and s_end and s_end > s_start:
                if c_time > s_end:
                    is_after_shift_end = True
        except Exception:
            pass

    quality_flags = []
    is_overdue_open = False
    payroll_hold = False

    # Check OPEN_SESSION and > 7 days overdue
    if check_in and not check_out:
        quality_status = "OPEN_SESSION"
        quality_flags.append("OPEN_SESSION")
        w_date = row.get("work_date")
        if w_date:
            try:
                if isinstance(w_date, str):
                    w_date_obj = datetime.strptime(w_date[:10], "%Y-%m-%d").date()
                elif hasattr(w_date, "year"):
                    w_date_obj = w_date
                else:
                    w_date_obj = date.today()
                if (date.today() - w_date_obj).days > OVERDUE_OPEN_SESSION_DAYS:
                    quality_flags.append("OVERDUE_OPEN_SESSION")
                    is_overdue_open = True
                    payroll_hold = True
            except Exception:
                pass
    elif raw_duration_minutes is not None and raw_duration_minutes <= SHORT_SESSION_THRESHOLD_MINUTES:
        quality_status = "SHORT_SESSION"
        quality_flags.append("SHORT_SESSION")
    elif late_m > EXCESSIVE_LATE_THRESHOLD_MINUTES or early_m > EXCESSIVE_EARLY_THRESHOLD_MINUTES:
        quality_status = "NEEDS_REVIEW"
        if late_m > EXCESSIVE_LATE_THRESHOLD_MINUTES:
            quality_flags.append("EXCESSIVE_LATE")
        if early_m > EXCESSIVE_EARLY_THRESHOLD_MINUTES:
            quality_flags.append("EXCESSIVE_EARLY")
    elif row.get("schedule_status") == "SHIFT_MISMATCH":
        quality_status = "OUTSIDE_SHIFT"
        quality_flags.append("SHIFT_MISMATCH")
    elif row.get("schedule_status") == "UNSCHEDULED":
        quality_status = "OUTSIDE_SHIFT"
        quality_flags.append("UNSCHEDULED")
    else:
        quality_status = "NORMAL"

    # Context & HR review parsing
    hr_rev = ctx.get("hr_review")
    audit_history = ctx.get("audit_history") or []

    if hr_rev:
        review_status = hr_rev.get("review_status") or "RESOLVED"
        review_decision = hr_rev.get("review_decision") or "PENDING"
    else:
        review_status = "PENDING" if (quality_status != "NORMAL" or bool(quality_flags)) else "RESOLVED"
        review_decision = "PENDING"

    row["raw_duration_minutes"] = raw_duration_minutes
    row["break_minutes"] = break_m
    row["net_duration_minutes"] = net_duration_minutes
    row["session_quality_status"] = quality_status
    row["quality_flags"] = quality_flags
    row["review_status"] = review_status
    row["review_decision"] = review_decision
    row["hr_review"] = hr_rev
    row["audit_history"] = audit_history
    row["is_overdue_open_session"] = is_overdue_open
    row["payroll_hold"] = payroll_hold

    row["excessive_late_threshold_minutes"] = EXCESSIVE_LATE_THRESHOLD_MINUTES

    # Keep measured elapsed time separate from regular hours credited to the shift.
    raw_work_hours = max(0.0, actual_hours)
    hr_excluded_hours = 0.0

    if review_decision == "CONFIRMED_LATE":
        is_valid_late = True
        is_grace_late = False
        is_valid_early = False
        is_excluded = False
        needs_hr_review = False
    elif review_decision == "EXCLUDED_INVALID":
        is_valid_late = False
        is_grace_late = False
        is_valid_early = False
        is_excluded = True
        needs_hr_review = False
        hr_excluded_hours = raw_work_hours
        actual_hours = 0.0
    elif review_decision == "CONFIRMED_RAW_WORK":
        stored = (hr_rev or {}).get("credited_work_hours")
        within_shift = in_shift_hours(row)
        if stored is not None and within_shift is not None:
            try:
                within_shift = min(within_shift, max(0.0, float(stored)))
            except (TypeError, ValueError):
                pass
        if within_shift is not None:
            credited = min(raw_work_hours, max(0.0, within_shift))
            hr_excluded_hours = round(raw_work_hours - credited, 2)
            actual_hours = credited
        is_valid_late = False
        is_grace_late = False
        is_valid_early = False
        is_excluded = False
        needs_hr_review = False
    elif review_decision == "SHIFT_REASSIGNED":
        is_excluded = False
        needs_hr_review = False
        is_valid_late = is_valid_late_session(row, tolerance_minutes)
        is_grace_late = is_grace_late_session(row, tolerance_minutes)
        is_valid_early = is_valid_early_session(row)
    elif review_decision in ("CLOSED_AT_SHIFT_END", "TIME_ADJUSTED", "MANUAL_SUPPLEMENT"):
        is_excluded = False
        needs_hr_review = not bool(check_in and check_out)
        is_valid_late = is_valid_late_session(row, tolerance_minutes)
        is_grace_late = is_grace_late_session(row, tolerance_minutes)
        is_valid_early = is_valid_early_session(row)
    elif review_decision == "NEEDS_MORE_INFO":
        is_excluded = False
        needs_hr_review = True
        payroll_hold = True
        is_valid_late = False
        is_grace_late = False
        is_valid_early = False
    else:  # PENDING
        is_excluded = False
        needs_hr_review = (quality_status != "NORMAL") or bool(quality_flags)
        is_valid_late = is_valid_late_session(row, tolerance_minutes)
        is_grace_late = is_grace_late_session(row, tolerance_minutes)
        is_valid_early = is_valid_early_session(row)

    stored_credit = None
    if review_decision == "CONFIRMED_RAW_WORK" and hr_rev:
        try:
            if hr_rev.get("credited_work_hours") is not None:
                stored_credit = float(hr_rev["credited_work_hours"])
        except (TypeError, ValueError):
            stored_credit = None

    shift_components = fixed_shift_work_components(row, base_hours=stored_credit)
    in_shift = shift_components["in_shift_hours"] if shift_components else None
    if check_in and check_out and not is_excluded and not payroll_hold and shift_components is None:
        # Missing schedule data must never fall back to raw elapsed time.
        payroll_hold = True
        needs_hr_review = True
        quality_status = "NEEDS_REVIEW"
        review_status = "PENDING"
        if "FIXED_SHIFT_MISSING" not in quality_flags:
            quality_flags.append("FIXED_SHIFT_MISSING")

    payable_hours = 0.0
    break_deducted_hours = 0.0
    if shift_components is not None and not is_excluded and not payroll_hold:
        payable_hours = shift_components["payable_hours"]
        break_deducted_hours = shift_components["break_deducted_hours"]

    if in_shift is None:
        hr_excluded_hours = raw_work_hours
    else:
        hr_excluded_hours = round(max(0.0, raw_work_hours - min(raw_work_hours, in_shift)), 2)
    if is_excluded:
        hr_excluded_hours = raw_work_hours

    outside_schedule_hours = 0.0 if is_excluded else hr_excluded_hours
    approved_ot_hours = max(0.0, float(row.get("approved_ot_hours") or 0.0))
    ot_paid_hours = min(approved_ot_hours, outside_schedule_hours)

    row["is_excluded"] = is_excluded
    row["payroll_hold"] = payroll_hold
    row["session_quality_status"] = quality_status
    row["quality_flags"] = quality_flags
    row["review_status"] = review_status
    row["raw_work_hours"] = raw_work_hours
    row["hr_excluded_hours"] = hr_excluded_hours
    row["in_shift_hours"] = round(in_shift, 2) if in_shift is not None else None
    row["actual_work_hours"] = actual_hours
    row["payable_hours"] = payable_hours
    row["break_deducted_hours"] = round(break_deducted_hours, 2)
    row["grace_credit_hours"] = 0.0
    row["ot_paid_hours"] = round(ot_paid_hours, 2)
    row["over_cap_hours"] = round(outside_schedule_hours, 2)
    row["outside_schedule_hours"] = outside_schedule_hours
    row["is_valid_late"] = is_valid_late
    row["is_grace_late"] = is_grace_late
    row["is_valid_early"] = is_valid_early
    row["needs_hr_review"] = needs_hr_review
    row["raw_late_minutes"] = late_m
    row["verified_late_minutes"] = late_m if is_valid_late else 0
    row["grace_late_minutes"] = late_m if is_grace_late else 0
    row["raw_early_minutes"] = early_m
    row["verified_early_minutes"] = early_m if is_valid_early else 0
    return row


def prepare_attendance_calendar_session(row: dict, tolerance_minutes: int = DEFAULT_LATE_TOLERANCE_MINUTES):
    enrich_session_record(row, tolerance_minutes)
    if row['check_in_time'] and not row['check_out_time']:
        window = _shift_window(row)
        if window:
            row['calendar_shift_end'] = window[1]


def is_pending_activity_hr_review(row: dict) -> bool:
    """Whether a session is still awaiting HR review and should stay out of the activity log."""
    hr_review = row.get("hr_review")
    review_status = str(row.get("review_status") or "").strip().upper()
    review_decision = str(row.get("review_decision") or "").strip().upper()

    pending_statuses = {"PENDING", "NEEDS_REVIEW", "NEEDS_MORE_INFO", "PENDING_REVIEW", "UNDER_REVIEW"}
    final_statuses = {"RESOLVED", "CLOSED", "COMPLETED", "VERIFIED", "APPROVED"}
    pending_decisions = {"PENDING", "NEEDS_MORE_INFO", "NEEDS_REVIEW"}

    if review_status in pending_statuses:
        return True
    if hr_review and review_status and review_status not in final_statuses:
        return True
    if hr_review and review_decision in pending_decisions:
        return True
    return bool(row.get("needs_hr_review") or row.get("payroll_hold"))


def summarize_work_sessions(rows: list[dict]) -> dict:
    """Tổng hợp CÔNG & GIỜ LÀM từ các phiên đã qua enrich_session_record.

    Một nguồn số duy nhất cho bảng công tháng, bản in xác nhận và chi tiết nhân viên:
      - Chỉ phiên đã check-out mới có công; phiên mở chưa tính.
      - Phiên HR loại trừ không có công; phiên "cần thêm giải trình" bị tạm giữ.
      - Gi\u1edd t\u00ednh c\u00f4ng l\u00e0 ph\u1ea7n n\u1eb1m trong ca c\u1ed1 \u0111\u1ecbnh; gi\u1edd th\u00f4 theo d\u00f5i ri\u00eang.
    """
    closed = [r for r in rows if r.get('check_in_time') and r.get('check_out_time')]
    held = [r for r in closed if r.get('payroll_hold') and not r.get('is_excluded')]
    counted = [r for r in closed if not r.get('is_excluded') and not r.get('payroll_hold')]

    def payable(row):
        return float(row.get('payable_hours', row.get('actual_work_hours')) or 0)

    actual = round(sum(payable(row) for row in counted), 2)
    return {
        'working_days': len({str(r['work_date'])[:10] for r in counted if r.get('work_date') and payable(r) > 0}),
        'actual_work_hours': actual,
        'grace_credit_hours': round(sum(float(r.get('grace_credit_hours') or 0) for r in counted), 2),
        'ot_paid_hours': round(sum(float(r.get('ot_paid_hours') or 0) for r in counted), 2),
        'over_cap_hours': round(sum(float(r.get('over_cap_hours') or 0) for r in counted), 2),
        'break_deducted_hours': round(sum(float(r.get('break_deducted_hours') or 0) for r in counted), 2),
        'raw_work_hours': round(sum(float(r.get('raw_work_hours', r.get('actual_work_hours')) or 0) for r in closed), 2),
        'excluded_session_count': sum(1 for r in closed if r.get('is_excluded')),
        'excluded_hours': round(sum(float(r.get('hr_excluded_hours') or 0) for r in closed if not r.get('payroll_hold') or r.get('is_excluded')), 2),
        'trimmed_outside_shift_hours': round(sum(float(r.get('hr_excluded_hours') or 0) for r in closed if not r.get('is_excluded') and not r.get('payroll_hold')), 2),
        'held_session_count': len(held),
        'held_hours': round(sum(float(r.get('raw_work_hours', r.get('actual_work_hours')) or 0) for r in held), 2),
        'open_session_count': sum(1 for r in rows if r.get('check_in_time') and not r.get('check_out_time')),
        'outside_schedule_hours': round(sum(float(r.get('outside_schedule_hours') or 0) for r in counted), 2),
    }


@router.get('/monthly-attendance')
async def monthly_attendance(period:str=Query(...,pattern=r'^\d{4}-(0[1-9]|1[0-2])$'),
    employee_id:int|None=None,department_id:int|None=None,store_id:int|None=None,status:str|None=None,
    user=Depends(get_current_user),db:AsyncSession=Depends(get_db),detail:bool=True,calendar:bool=False):
    """Monthly attendance summary with working-hour totals and session details."""
    from calendar import monthrange
    year,month=map(int,period.split('-'))
    start,end=date(year,month,1),date(year,month,monthrange(year,month)[1])
    period_locked = bool(await _locked_attendance_periods(db, period, period))
    params={'start':start,'end':end}
    where=scope(user,params,'e')
    for name,value in [('employee_id',employee_id),('department_id',department_id),('store_id',store_id)]:
        if value is not None:
            params[name]=value
            where+=f' AND e.{name}=:{name}'
    calendar_people = '''OR EXISTS (
        SELECT 1 FROM work_schedules ws WHERE ws.employee_id=e.employee_id AND ws.cancelled_at IS NULL
        AND ws.work_date BETWEEN :start AND :end
    ) OR EXISTS (
        SELECT 1 FROM leave_requests lr WHERE lr.employee_id=e.employee_id AND lr.status='HR_APPROVED'
        AND lr.start_date<=:end AND lr.end_date>=:start
    )''' if calendar else ''
    people_sql = f'''
        SELECT e.employee_id,e.employee_code,e.full_name AS employee_name,d.department_name,s.store_name
        FROM employees e LEFT JOIN departments d USING(department_id) LEFT JOIN stores s USING(store_id)
        WHERE e.join_date <= :end
          AND (e.resignation_date >= :start OR (
              e.resignation_date IS NULL AND (
                  e.employment_status IN ('ACTIVE','PROBATION','ON_LEAVE') OR EXISTS (
                      SELECT 1 FROM attendances a WHERE a.employee_id=e.employee_id AND a.work_date BETWEEN :start AND :end
                  ) {calendar_people}
              )
          )) {where}
        ORDER BY s.store_name,d.department_name,e.full_name,e.employee_id
    '''

    sources = (await db.execute(text('''
        SELECT to_regclass('public.system_settings') IS NOT NULL AS policy,
               to_regclass('public.v_payroll_period_working_days') IS NOT NULL AS working_days,
               to_regclass('public.v_overtime_verified_current') IS NOT NULL AS verified_ot
    '''))).mappings().one()
    policy_sql = f"ARRAY(SELECT jsonb_build_array(setting_key, setting_value) FROM ({LATE_POLICY_SELECT}) settings)" if sources['policy'] else 'NULL'
    standard_sql = '''(
        SELECT row_to_json(standard) FROM (
            SELECT calendar_days, sundays_count, holidays_count,
                   auto_standard_days, manual_standard_days, locked_standard_days,
                   applied_standard_days, is_manual_override, is_locked, reason
            FROM public.v_payroll_period_working_days WHERE salary_period = :period LIMIT 1
        ) standard
    )''' if sources['working_days'] else 'NULL'
    metadata = (await db.execute(text(f'''
        SELECT ARRAY(SELECT row_to_json(person) FROM ({people_sql}) person) AS people,
               {policy_sql} AS late_policy, {standard_sql} AS standard_working_days_info
    '''), {**params, 'period': period})).mappings().one()
    people = metadata['people']
    tolerance_minutes, penalty_amount = _late_policy_values(metadata['late_policy'] or [])
    standard_working_days = 26.0
    standard_working_days_info = metadata['standard_working_days_info']
    if standard_working_days_info and standard_working_days_info['applied_standard_days'] is not None:
        for key in ('applied_standard_days', 'auto_standard_days', 'manual_standard_days', 'locked_standard_days'):
            if standard_working_days_info[key] is not None:
                standard_working_days_info[key] = float(standard_working_days_info[key])
        for key in ('is_manual_override', 'is_locked'):
            standard_working_days_info[key] = bool(standard_working_days_info[key])
        standard_working_days = standard_working_days_info['applied_standard_days']
    else:
        standard_working_days_info = None
    ids=[p['employee_id'] for p in people]
    verified_ot_source_available = sources['verified_ot']
    if not ids: return {'period':period,'period_locked':period_locked,'employees':[],'summary':{
        'total_employees':0,'with_attendance':0,'without_attendance':0,'flagged_sessions':0,
        'total_working_days':0.0,'total_actual_work_hours':0.0,
        'total_late_days':0,'total_late_sessions':0,'total_late_minutes':0,'total_late_penalty_amount':0,
        'total_grace_late_sessions':0,'total_grace_late_minutes':0,'employees_with_late':0,
        'total_early_days':0,'total_early_sessions':0,'total_early_minutes':0,'employees_with_early':0,
        'total_unreviewed_late_minutes':0,'total_unreviewed_early_minutes':0,
        'total_paid_leave_days':0.0,'total_unpaid_leave_days':0.0,
        'total_verified_ot_hours':0.0 if verified_ot_source_available else None,
        'verified_ot_source_available': verified_ot_source_available,
        'standard_working_days': standard_working_days,
    },'late_tolerance_minutes':tolerance_minutes,'late_penalty_amount':penalty_amount,'excessive_late_threshold_minutes':EXCESSIVE_LATE_THRESHOLD_MINUTES,
    'standard_working_days': standard_working_days, 'standard_working_days_info': standard_working_days_info,
    **({'calendar': {'today': local_now().date().isoformat(), 'holidays': {}}} if calendar else {})}
    params['ids']=ids
    sessions=[dict(r) for r in (await db.execute(text('''SELECT a.attendance_id,a.employee_id,a.store_id,a.work_date,a.check_in_time,a.check_out_time,
        a.shift_id,
        a.actual_work_hours,a.late_minutes,a.early_minutes,a.overtime_hours,a.status,a.notes,a.attendance_context,
        COALESCE(a.attendance_context->>'schedule_status','LEGACY_UNKNOWN') AS schedule_status,
        sh.shift_name,sh.start_time AS scheduled_start,sh.end_time AS scheduled_end,sh.work_hours AS scheduled_hours,
        sh.break_minutes AS break_minutes,
        s.store_name AS attendance_store_name,
        COALESCE(ota.approved_hours, 0) AS approved_ot_hours
        FROM attendances a LEFT JOIN work_shifts sh USING(shift_id) LEFT JOIN stores s ON a.store_id=s.store_id
        LEFT JOIN attendance_overtime_approvals ota ON ota.attendance_id=a.attendance_id AND ota.decision='APPROVED'
        WHERE a.employee_id=ANY(:ids) AND a.work_date BETWEEN :start AND :end ORDER BY a.work_date,a.check_in_time,a.attendance_id'''),params)).mappings().all()]
    month_start_utc = datetime.combine(start, time.min, tzinfo=VIETNAM_TZ).astimezone(timezone.utc)
    month_end_utc = datetime.combine(end + timedelta(days=1), time.min,
                                     tzinfo=VIETNAM_TZ).astimezone(timezone.utc)
    verified_sql = '''ARRAY(SELECT row_to_json(verified) FROM (
        SELECT employee_id, request_id, verified_microseconds, eligible_intervals, attendance_ids
        FROM public.v_overtime_verified_current
        WHERE employee_id=ANY(:ids) AND starts_at<:period_end AND ends_at>:period_start
    ) verified)''' if verified_ot_source_available else 'NULL'
    monthly_inputs = (await db.execute(text(f'''
        SELECT ARRAY(SELECT row_to_json(scheduled) FROM (
            SELECT ws.employee_id, COUNT(DISTINCT ws.work_date) AS days,
                SUM(COALESCE(sh.work_hours, (EXTRACT(EPOCH FROM (sh.end_time-sh.start_time+
                    CASE WHEN sh.end_time<=sh.start_time THEN interval '1 day' ELSE interval '0 day' END
                ))/3600 - COALESCE(sh.break_minutes, 0)/60.0))) AS hours
            FROM work_schedules ws JOIN work_shifts sh USING(shift_id)
            WHERE ws.employee_id=ANY(:ids) AND ws.work_date BETWEEN :start AND :end
              AND (ws.cancelled_at IS NULL OR EXISTS (
                  SELECT 1 FROM attendances prior WHERE prior.employee_id=ws.employee_id
                  AND prior.attendance_context->'planned'->>'schedule_id'=ws.schedule_id::text))
            GROUP BY ws.employee_id
        ) scheduled) AS planned,
        ARRAY(SELECT row_to_json(approved_leave) FROM (
            SELECT lr.request_id, lr.employee_id, lr.start_date, lr.end_date, lr.total_days,
                   COALESCE(lt.is_paid, TRUE) AS is_paid, lt.type_name, lt.type_code
            FROM leave_requests lr LEFT JOIN leave_types lt USING(leave_type_id)
            WHERE lr.employee_id=ANY(:ids) AND lr.status='HR_APPROVED'
              AND lr.start_date<=:end AND lr.end_date>=:start
            ORDER BY lr.start_date, lr.request_id
        ) approved_leave) AS leaves,
        {verified_sql} AS verified_ot
    '''), {**params, 'period_start': month_start_utc, 'period_end': month_end_utc})).mappings().one()
    planned = {row['employee_id']: row for row in monthly_inputs['planned']}
    leaves = monthly_inputs['leaves']
    for leave in leaves:
        leave['start_date'] = date.fromisoformat(leave['start_date'])
        leave['end_date'] = date.fromisoformat(leave['end_date'])
    ot_verified, ot_session_hours, ot_session_request_ids, ambiguous_ot_sessions = verified_ot_metrics(
        monthly_inputs['verified_ot'] or [], sessions, start, end)
    sessions_by_employee = defaultdict(list)
    leaves_by_employee = defaultdict(list)
    for leave in leaves:
        leaves_by_employee[leave["employee_id"]].append(leave)
    for s in sessions:
        if calendar:
            prepare_attendance_calendar_session(s, tolerance_minutes)
        else:
            enrich_session_record(s, tolerance_minutes)
        if detail:
            shift_start, shift_end, shift_hours, shift_break = _effective_shift_values(s)
            if shift_start is not None and shift_end is not None:
                s.update(scheduled_start=shift_start, scheduled_end=shift_end,
                         scheduled_hours=shift_hours, break_minutes=shift_break)
        attendance_id = int(s["attendance_id"])
        s["verified_ot_hours"] = round(ot_session_hours.get(attendance_id, 0.0), 2)
        s["has_verified_ot"] = s["verified_ot_hours"] > 0
        s["ot_request_ids"] = sorted(ot_session_request_ids.get(attendance_id, set()))
        s["ot_request_id"] = s["ot_request_ids"][0] if len(s["ot_request_ids"]) == 1 else None
        s["verified_ot_attribution_ambiguous"] = attendance_id in ambiguous_ot_sessions
        sessions_by_employee[s["employee_id"]].append(s)
    result=[]
    for person in people:
        rows=sessions_by_employee[person['employee_id']]
        if status and status!='ALL' and not any(r['status']==status for r in rows): continue
        lr=leaves_by_employee[person['employee_id']]
        sched_info=planned.get(person['employee_id'],{'hours':0.0,'days':0})
        paid_leave=sum(float(r['total_days']) for r in lr if r.get('is_paid') is True)
        unpaid_leave=sum(float(r['total_days']) for r in lr if r.get('is_paid') is False)

        valid_late_rows = [r for r in rows if r.get('is_valid_late')]
        grace_late_rows = [r for r in rows if r.get('is_grace_late')]
        valid_early_rows = [r for r in rows if r.get('is_valid_early')]
        needs_review_rows = [r for r in rows if r.get('needs_hr_review') or r.get('session_quality_status') != 'NORMAL' or r.get('quality_flags')]

        late_dates = sorted(list({str(r['work_date']) for r in valid_late_rows if r.get('work_date')}))
        late_day_count = len(late_dates)
        late_session_count = len(valid_late_rows)
        late_violation_count = late_session_count
        verified_late_minutes = sum(int(r.get('late_minutes') or 0) for r in valid_late_rows)
        late_penalty_amount = late_session_count * penalty_amount

        grace_late_session_count = len(grace_late_rows)
        grace_late_minutes = sum(int(r.get('late_minutes') or 0) for r in grace_late_rows)

        raw_late_minutes = sum(int(r.get('late_minutes') or 0) for r in rows)

        early_day_count = len({r['work_date'] for r in valid_early_rows})
        early_session_count = len(valid_early_rows)
        verified_early_minutes = sum(int(r.get('early_minutes') or 0) for r in valid_early_rows)
        raw_early_minutes = sum(int(r.get('early_minutes') or 0) for r in rows)

        needs_review_session_count = len(needs_review_rows)
        reconciled_status = 'NEEDS_HR_REVIEW' if needs_review_session_count > 0 else 'RECONCILED' if rows else 'PENDING'

        unreviewed_late_minutes = sum(int(s.get("late_minutes") or 0) for s in rows if s.get("needs_hr_review"))
        unreviewed_early_minutes = sum(int(s.get("early_minutes") or 0) for s in rows if s.get("needs_hr_review"))

        work = summarize_work_sessions(rows)
        person.update(
            scheduled_days=int(sched_info['days']),
            scheduled_hours=float(sched_info['hours']),
            **work,
            overtime_hours=sum(float(r['overtime_hours'] or 0) for r in rows),
            verified_ot_hours=(round(ot_verified.get(person['employee_id'], 0.0), 2)
                               if verified_ot_source_available else None),
            verified_ot_source_available=verified_ot_source_available,
            late_day_count=late_day_count,
            late_session_count=late_session_count,
            late_violation_count=late_violation_count,
            verified_late_minutes=verified_late_minutes,
            raw_late_minutes=raw_late_minutes,
            late_minutes=verified_late_minutes,
            late_penalty_amount=late_penalty_amount,
            grace_late_session_count=grace_late_session_count,
            grace_late_minutes=grace_late_minutes,
            late_dates=late_dates,
            early_day_count=early_day_count,
            early_session_count=early_session_count,
            verified_early_minutes=verified_early_minutes,
            raw_early_minutes=raw_early_minutes,
            early_minutes=verified_early_minutes,
            unreviewed_late_minutes=unreviewed_late_minutes,
            unreviewed_early_minutes=unreviewed_early_minutes,
            needs_review_session_count=needs_review_session_count,
            flagged_sessions_count=needs_review_session_count,
            standard_working_days=standard_working_days,
            paid_leave_days=paid_leave,
            unpaid_leave_days=unpaid_leave,
            leave_days=None if any(r['start_date']<start or r['end_date']>end for r in lr) else (paid_leave + unpaid_leave),
            attendance_quality_status=reconciled_status,
            statuses=sorted({r['status'] for r in rows})
        )
        if detail:
            person.update(sessions=rows, leave_requests=lr)
        else:
            reference_fields = ("attendance_id", "shift_name", "check_in_time", "check_out_time", "status")
            person["session_count"] = len(rows)
            person["session_refs"] = [{key: row.get(key) for key in reference_fields} for row in rows]
        result.append(person)
    summary_totals={
        'total_employees': len(people),
        'with_attendance': sum(1 for p in result if p['working_days'] > 0),
        'without_attendance': sum(1 for p in result if p['working_days'] == 0),
        'flagged_sessions': sum(p['needs_review_session_count'] for p in result),
        'needs_review_session_count': sum(p['needs_review_session_count'] for p in result),
        'total_needs_review_sessions': sum(p['needs_review_session_count'] for p in result),
        'total_late_days': sum(p['late_day_count'] for p in result),
        'total_late_sessions': sum(p['late_session_count'] for p in result),
        'total_late_minutes': sum(p['verified_late_minutes'] for p in result),
        'total_late_penalty_amount': sum(p['late_penalty_amount'] for p in result),
        'total_grace_late_sessions': sum(p['grace_late_session_count'] for p in result),
        'total_grace_late_minutes': sum(p['grace_late_minutes'] for p in result),
        'total_unreviewed_late_minutes': sum(p['unreviewed_late_minutes'] for p in result),
        'total_unreviewed_early_minutes': sum(p['unreviewed_early_minutes'] for p in result),
        'employees_with_late': sum(1 for p in result if p['late_session_count'] > 0),
        'total_early_days': sum(p['early_day_count'] for p in result),
        'total_early_sessions': sum(p['early_session_count'] for p in result),
        'total_early_minutes': sum(p['verified_early_minutes'] for p in result),
        'employees_with_early': sum(1 for p in result if p['early_session_count'] > 0),
        'total_paid_leave_days': sum(p['paid_leave_days'] for p in result),
        'total_unpaid_leave_days': sum(p['unpaid_leave_days'] for p in result),
        'total_verified_ot_hours': (round(sum(p['verified_ot_hours'] or 0 for p in result), 2)
                                    if verified_ot_source_available else None),
        'verified_ot_source_available': verified_ot_source_available,
        'total_working_days': round(sum(p['working_days'] for p in result), 2),
        'total_actual_work_hours': round(sum(p['actual_work_hours'] for p in result), 2),
        'standard_working_days': standard_working_days,
    }
    calendar_info = await monthly_calendar(db, params, result, sessions, leaves) if calendar else None
    return {
        'period': period,
        'period_locked': period_locked,
        'employees': result,
        'summary': summary_totals,
        'standard_working_days': standard_working_days,
        'standard_working_days_info': standard_working_days_info,
        'late_tolerance_minutes': tolerance_minutes,
        'late_penalty_amount': penalty_amount,
        'excessive_late_threshold_minutes': EXCESSIVE_LATE_THRESHOLD_MINUTES,
        **({'calendar': calendar_info} if calendar else {}),
    }

@router.get('/notifications')
async def notifications(user=Depends(get_current_user),db:AsyncSession=Depends(get_db)):
    params={}
    where=scope(user,params,'e')
    manager=bool(set(user.get('roles',[])) & {'HR_MANAGER','STORE_MANAGER','DIRECTOR'})
    condition="lr.status IN ('PENDING','STORE_APPROVED')" if manager else "lr.status IN ('HR_APPROVED','REJECTED','STORE_APPROVED')"
    rows=(await db.execute(text('''SELECT lr.request_id,lr.status,lr.updated_at,e.full_name
        FROM leave_requests lr JOIN employees e USING(employee_id)
        WHERE '''+condition+where+' ORDER BY lr.request_id DESC LIMIT 50'),params)).mappings().all()
    labels={'PENDING':'Chờ duyệt','STORE_APPROVED':'Chờ HR duyệt','HR_APPROVED':'Đã duyệt','REJECTED':'Đã từ chối'}
    result=[{'id':f"leave-{r['request_id']}-{r['status']}",'title':f"{r['full_name']} · Đơn #{r['request_id']}: {labels[r['status']]}",'href':'/leave',
             'category':'Đơn từ & nghỉ phép','tone':'success' if r['status']=='HR_APPROVED' else 'error' if r['status']=='REJECTED' else 'warning',
             'created_at':r['updated_at'].isoformat() if r['updated_at'] else None} for r in rows]
    # OT notices are projected from the append-only event row committed in the same
    # transaction as each state change. Stable event IDs make retries/read marking safe.
    roles=set(user.get('roles',[]))
    overtime_params={'ot_viewer':user['user_id']}
    recipient_clauses=['o.created_by=:ot_viewer']
    if user.get('employee_id'):
        overtime_params['ot_employee']=user['employee_id']
        recipient_clauses.append('o.employee_id=:ot_employee')
    if 'HR_MANAGER' in roles:
        recipient_clauses.append("(ev.to_status='PENDING_HR' OR ev.action IN ('EMPLOYEE_DECLINE','APPROVE','REJECT','REVOKE_REQUEST','REVOKE_APPROVE','REVOKE_REJECT','AMEND_APPROVE'))")
    if 'STORE_MANAGER' in roles and user.get('store_id'):
        overtime_params['ot_store']=user['store_id']
        recipient_clauses.append("(o.store_id=:ot_store AND ev.action IN ('SUBMIT','EMPLOYEE_CONFIRM','EMPLOYEE_DECLINE','APPROVE','REJECT','CANCEL','REVOKE_REQUEST','REVOKE_APPROVE','REVOKE_REJECT','AMEND_REQUEST','AMEND_APPROVE'))")
    overtime_rows=[]
    if (await db.execute(text("SELECT to_regclass('overtime_request_events') IS NOT NULL"))).scalar_one():
        overtime_rows=(await db.execute(text('''SELECT ev.event_id,ev.action,ev.to_status,ev.created_at,
                o.request_id,o.created_by,o.employee_id,e.full_name
            FROM overtime_request_events ev
            JOIN overtime_requests o ON o.request_id=ev.request_id
            JOIN employees e ON e.employee_id=o.employee_id
            WHERE ev.action IN ('SUBMIT','EMPLOYEE_CONFIRM','EMPLOYEE_DECLINE','APPROVE','REJECT','CANCEL','REVOKE_REQUEST','REVOKE_APPROVE','REVOKE_REJECT','AMEND_REQUEST','AMEND_APPROVE')
              AND ev.actor_id<>:ot_viewer AND ('''+ ' OR '.join(recipient_clauses) + ''')
            ORDER BY ev.created_at DESC,ev.event_id DESC LIMIT 50'''),overtime_params)).mappings().all()
    overtime_event_labels={
        'PENDING_EMPLOYEE_CONFIRMATION':'chờ nhân viên xác nhận',
        'PENDING_HR':'chờ HR duyệt',
        'APPROVED':'đã được HR duyệt',
        'REJECTED':'bị HR từ chối',
        'EMPLOYEE_DECLINED':'bị nhân viên từ chối',
        'CANCELLED':'đã được hủy',
    }
    overtime_event_labels.update({
        'REVOKE_PENDING': 'yêu cầu thu hồi đang chờ HR quyết định',
        'REVOKED': 'đã thu hồi; giữ nguyên lịch sử',
        'REVOKE_REJECTED': 'yêu cầu thu hồi bị từ chối; đơn gốc vẫn hiệu lực',
        'REPLACED': 'đơn gốc đã được thay thế',
    })
    for row in overtime_rows:
        label=overtime_event_labels.get(row['to_status'],'đã cập nhật')
        result.append({'id':f"overtime-event-{row['event_id']}",
            'title':f"{row['full_name']} · OT #{row['request_id']}: {label}",
            'href':f"/leave?tab=overtime&request_id={row['request_id']}",'category':'Đăng ký OT',
            'overtime_status':row['to_status'],
            'tone':'success' if row['to_status'] in {'APPROVED','REVOKED','REPLACED'} else 'error' if row['to_status'] in {'REJECTED','EMPLOYEE_DECLINED','REVOKE_REJECTED'} else 'warning' if row['to_status'] in {'PENDING_EMPLOYEE_CONFIRMATION','PENDING_HR','REVOKE_PENDING'} else 'info',
            'created_at':row['created_at'].isoformat() if row['created_at'] else None})
    if (await db.execute(text("""SELECT
            to_regclass('public.overtime_reconciliation_cases') IS NOT NULL AND
            to_regclass('public.overtime_reconciliation_case_events') IS NOT NULL"""))).scalar_one():
        case_params={'case_viewer':user['user_id']}
        case_recipients=['o.created_by=:case_viewer']
        if user.get('employee_id'):
            case_params['case_employee']=user['employee_id']
            case_recipients.append('o.employee_id=:case_employee')
        if 'HR_MANAGER' in roles:
            case_recipients.append('TRUE')
        if case_recipients:
            case_rows=(await db.execute(text('''SELECT ce.case_event_id,ce.action,ce.to_status,ce.created_at,
                    c.case_id,c.case_type,o.request_id,e.full_name
                FROM public.overtime_reconciliation_case_events ce
                JOIN public.overtime_reconciliation_cases c USING(case_id)
                JOIN public.overtime_requests o ON o.request_id=c.request_id
                JOIN public.employees e ON e.employee_id=o.employee_id
                WHERE ce.actor_id<>:case_viewer AND ('''+ ' OR '.join(case_recipients) + ''')
                ORDER BY ce.created_at DESC,ce.case_event_id DESC LIMIT 50'''),case_params)).mappings().all()
        case_labels={
            'EXPLANATION_REQUESTED':'cần bạn giải trình giờ OT',
            'EXPLANATION_SUBMITTED':'đã gửi giải trình OT',
            'EXPLANATION_CLOSED':'đã xử lý yêu cầu giải trình OT',
            'REVIEW_REQUESTED':'đã yêu cầu xem xét lại đối soát OT',
            'REVIEW_ACCEPTED':'đã mở phiên đối soát OT mới',
            'REVIEW_DECLINED':'đã từ chối yêu cầu xem xét OT',
        }
        for row in case_rows:
            tone=('success' if row['action']=='REVIEW_ACCEPTED' else
                  'error' if row['action']=='REVIEW_DECLINED' else
                  'warning' if row['action'] in {'EXPLANATION_REQUESTED','REVIEW_REQUESTED'} else 'info')
            result.append({'id':f"overtime-reconciliation-case-{row['case_event_id']}",
                'title':f"{row['full_name']} · OT #{row['request_id']}: {case_labels.get(row['action'],'đã cập nhật hồ sơ ngoại lệ')}",
                'href':f"/leave?tab=overtime&request_id={row['request_id']}&case_id={row['case_id']}",
                'category':'Ngoại lệ đối soát OT','overtime_case_id':row['case_id'],
                'overtime_case_type':row['case_type'],'tone':tone,
                'created_at':row['created_at'].isoformat() if row['created_at'] else None})
    # Đề xuất thăng chức / điều chuyển: Giám đốc thấy đề xuất chờ duyệt, HR thấy kết quả duyệt gần đây.
    if (roles & {'DIRECTOR','HR_MANAGER'}) and (await db.execute(text("SELECT to_regclass('public.promotion_requests') IS NOT NULL"))).scalar_one():
        promotion_clauses=[]
        if 'DIRECTOR' in roles:
            promotion_clauses.append("r.status='PENDING'")
        if 'HR_MANAGER' in roles:
            promotion_clauses.append("(r.status IN ('APPROVED','REJECTED') AND r.reviewed_at >= now() - interval '30 days')")
        promotion_rows=(await db.execute(text('''SELECT r.request_id,r.request_type,r.status,r.reviewed_at,r.requested_at,e.full_name
            FROM promotion_requests r JOIN employees e ON e.employee_id=r.employee_id
            WHERE '''+' OR '.join(promotion_clauses)+' ORDER BY r.request_id DESC LIMIT 30'))).mappings().all()
        type_labels={'PROMOTION':'thăng chức','TRANSFER':'điều chuyển','DEMOTION':'giáng chức'}
        status_labels={'PENDING':'chờ Giám đốc duyệt','APPROVED':'đã duyệt, cần ký phụ lục','REJECTED':'bị từ chối'}
        for row in promotion_rows:
            when=row['reviewed_at'] or row['requested_at']
            result.append({'id':f"promotion-{row['request_id']}-{row['status']}",
                'title':f"{row['full_name']} · Đề xuất {type_labels.get(row['request_type'],'nhân sự')} #{row['request_id']}: {status_labels[row['status']]}",
                'href':'/promotions','category':'Thăng chức & Điều chuyển',
                'tone':'warning' if row['status']=='PENDING' else 'error' if row['status']=='REJECTED' else 'success',
                'created_at':when.isoformat() if when else None})
    attendance_params={}
    attendance_scope=scope(user,attendance_params,'e')
    attendance_rows=(await db.execute(text('''SELECT a.attendance_id,a.check_in_time,a.check_out_time,a.late_minutes,e.full_name
        FROM attendances a JOIN employees e ON e.employee_id=a.employee_id
        WHERE a.check_in_time >= now() - interval '7 days'
          AND a.check_in_time <= now() '''+attendance_scope+'''
        ORDER BY a.check_in_time DESC,a.attendance_id DESC LIMIT 30'''),attendance_params)).mappings().all()
    for row in attendance_rows:
        base={'category':'Chấm công','href':'/activity'}
        result.append({**base,'id':f"attendance-in-{row['attendance_id']}",
            'title':f"{row['full_name']} · Đã chấm công vào",
            'tone':'warning' if (row['late_minutes'] or 0)>15 else 'success',
            'created_at':row['check_in_time'].isoformat()})
        if row['check_out_time']:
            result.append({**base,'id':f"attendance-out-{row['attendance_id']}",
                'title':f"{row['full_name']} · Hoàn thành chấm công ra",
                'tone':'success','created_at':row['check_out_time'].isoformat()})
    result.sort(key=lambda item:item['created_at'] or '',reverse=True)
    result=result[:50]
    if result:
        read=(await db.execute(text('SELECT notice_id FROM notification_reads WHERE user_id=:id AND notice_id=ANY(:ids)'),
            {'id':user['user_id'],'ids':[r['id'] for r in result]})).scalars().all()
        for item in result: item['is_read']=item['id'] in read
    return result

@router.post('/notifications/{notice_id}/read')
async def read_notification(notice_id:str,user=Depends(get_current_user),db:AsyncSession=Depends(get_db)):
    if not any(item['id']==notice_id for item in await notifications(user,db)):
        raise HTTPException(404,'Không tìm thấy thông báo trong phạm vi tài khoản')
    await db.execute(text('''INSERT INTO notification_reads(user_id,notice_id) VALUES(:user,:notice)
        ON CONFLICT(user_id,notice_id) DO NOTHING'''),{'user':user['user_id'],'notice':notice_id})
    await db.commit()
    return {'notice_id':notice_id,'is_read':True}

@router.get('/activity')
async def activity(day:date|None=None,from_date:date|None=None,to_date:date|None=None,
                   employee_id:int|None=None,department_id:int|None=None,store_id:int|None=None,
                   personal:bool=False,user=Depends(get_current_user),db:AsyncSession=Depends(get_db),detail:bool=True):
    tolerance_minutes, penalty_amount = await get_late_policy_settings(db)

    # Xử lý tham số ngày: hỗ trợ cả chế độ 1 ngày (day) và khoảng ngày (from_date, to_date)
    if from_date is not None and to_date is not None:
        if from_date > to_date:
            raise HTTPException(400, "Ngày bắt đầu không được lớn hơn ngày kết thúc.")
        if (to_date - from_date).days > 31:
            raise HTTPException(400, "Khoảng thời gian tra cứu tối đa là 31 ngày.")
        start_date = from_date
        end_date = to_date
    elif day is not None:
        start_date = day
        end_date = day
    elif from_date is not None:
        start_date = from_date
        end_date = from_date
    elif to_date is not None:
        start_date = to_date
        end_date = to_date
    else:
        start_date = end_date = local_now().date()

    params = {'start': start_date, 'end': end_date, 'day': start_date}
    where = scope(user, params, 'e')
    if personal:
        params['personal'] = user.get('employee_id') or -1
        where += ' AND e.employee_id=:personal'
    for name, value in [('employee_id', employee_id), ('department_id', department_id), ('store_id', store_id)]:
        if value is not None:
            params[name] = value
            where += f' AND e.{name}=:{name}'

    people = [dict(r) for r in (await db.execute(text('''SELECT e.employee_id,e.employee_code,e.full_name AS employee_name,
      e.department_id,d.department_name,e.store_id,s.store_name FROM employees e
      LEFT JOIN departments d USING(department_id) LEFT JOIN stores s USING(store_id)
      WHERE (e.employment_status IN ('ACTIVE','PROBATION') OR EXISTS
        (SELECT 1 FROM attendances a WHERE a.employee_id=e.employee_id AND a.work_date BETWEEN :start AND :end))'''+where+
      ' ORDER BY s.store_name,d.department_name,e.full_name,e.employee_id'), params)).mappings().all()]
    ids = [p['employee_id'] for p in people]

    sessions = []
    excluded_hr_review_sessions = 0
    scheduled_shifts = defaultdict(set)
    leaves_by_emp_date = set()

    if ids:
        # Lấy lịch phân ca của nhân viên trong kỳ
        sched_rows = (await db.execute(text('''
            SELECT ws.employee_id, ws.work_date, ws.shift_id
            FROM work_schedules ws
            WHERE ws.employee_id=ANY(:ids) AND ws.work_date BETWEEN :start AND :end
              AND ws.cancelled_at IS NULL
        '''), {'ids': ids, 'start': start_date, 'end': end_date})).mappings().all()

        # Lấy các đơn nghỉ phép đã HR duyệt chính thức
        leave_rows = (await db.execute(text('''
            SELECT lr.employee_id, lr.start_date, lr.end_date
            FROM leave_requests lr
            WHERE lr.employee_id=ANY(:ids) AND lr.status='HR_APPROVED'
              AND lr.start_date <= :end AND lr.end_date >= :start
        '''), {'ids': ids, 'start': start_date, 'end': end_date})).mappings().all()

        for lr in leave_rows:
            cur = max(lr['start_date'], start_date)
            cur_end = min(lr['end_date'], end_date)
            while cur <= cur_end:
                leaves_by_emp_date.add((lr['employee_id'], str(cur)))
                cur += timedelta(days=1)

        for sr in sched_rows:
            key = (sr['employee_id'], str(sr['work_date']))
            if key not in leaves_by_emp_date:
                scheduled_shifts[sr['employee_id']].add((sr['work_date'], sr['shift_id']))

        activity_start_utc = datetime.combine(start_date, time.min, tzinfo=VIETNAM_TZ).astimezone(timezone.utc)
        activity_end_utc = datetime.combine(end_date + timedelta(days=1), time.min,
                                            tzinfo=VIETNAM_TZ).astimezone(timezone.utc)
        verified_ot_source_available = bool((await db.execute(text(
            "SELECT to_regclass('public.v_overtime_verified_current') IS NOT NULL"
        ))).scalar_one())
        ot_rows = []
        if verified_ot_source_available:
            ot_rows = (await db.execute(text('''
                SELECT employee_id,request_id,starts_at,ends_at,verified_microseconds,
                       eligible_intervals,attendance_ids
                FROM public.v_overtime_verified_current
                WHERE employee_id=ANY(:ids) AND starts_at<:period_end AND ends_at>:period_start
            '''), {"ids": ids, "period_start": activity_start_utc,
                   "period_end": activity_end_utc})).mappings().all()

        sessions = [dict(r) for r in (await db.execute(text('''SELECT a.attendance_id, a.employee_id, a.store_id, a.work_date, a.shift_id,
          a.check_in_time, a.check_out_time, a.actual_work_hours, a.late_minutes, a.early_minutes, a.overtime_hours,
          a.status, a.notes, a.attendance_context,
          COALESCE(a.attendance_context->>'schedule_status','LEGACY_UNKNOWN') AS schedule_status,
          sh.shift_name, sh.start_time AS scheduled_start, sh.end_time AS scheduled_end, sh.work_hours AS scheduled_hours,
          sh.break_minutes AS break_minutes,
          s.store_name AS attendance_store_name
          FROM attendances a LEFT JOIN work_shifts sh USING(shift_id) LEFT JOIN stores s ON a.store_id=s.store_id
          WHERE a.employee_id=ANY(:ids) AND a.work_date BETWEEN :start AND :end
          ORDER BY a.work_date DESC, a.check_in_time DESC, a.attendance_id DESC'''),
          {'ids': ids, 'start': start_date, 'end': end_date})).mappings().all()]

        # Apply the same attendance/HR assessment used by Monthly Attendance
        # before building Activity results, counters, proofs, or OT attribution.
        for session in sessions:
            enrich_session_record(session, tolerance_minutes)
        excluded_hr_review_sessions = sum(
            1 for session in sessions if is_pending_activity_hr_review(session)
        )
        sessions = [
            session for session in sessions
            if not is_pending_activity_hr_review(session)
        ]

        attendance_ids = [row['attendance_id'] for row in sessions]
        proofs_by_attendance = {}
        if detail and attendance_ids:
            proofs = [dict(r) for r in (await db.execute(text('''SELECT proof_id, attendance_id, employee_id, check_type, latitude, longitude,
                distance_meters, radius_meters, verification_status, created_at FROM mobile_attendance_proofs
                WHERE attendance_id=ANY(:ids) AND verification_status='SUCCESS'
                ORDER BY created_at, proof_id'''), {'ids': attendance_ids})).mappings().all()]
            for proof in proofs:
                proofs_by_attendance.setdefault(proof['attendance_id'], []).append(proof)

        _, session_ot_hours, session_ot_request_ids, ambiguous_ot_sessions = verified_ot_metrics(
            [dict(row) for row in ot_rows], sessions, start_date, end_date)

        for s in sessions:
            enrich_session_record(s, tolerance_minutes)
            s['proofs'] = proofs_by_attendance.get(s['attendance_id'], [])
            s['is_confirmed_absence'] = s['status'] == 'ABSENT' and not s['is_excluded']

            # Ưu tiên lấy từ snapshot ca (actual/planned) và đồng bộ khung giờ chính xác
            ctx = s.get("attendance_context") or {}
            if isinstance(ctx, str):
                try: ctx = json.loads(ctx)
                except Exception: ctx = {}
            actual_snap = ctx.get("actual") or {}
            planned_snap = ctx.get("planned") or {}
            hr_rev_snap = ctx.get("hr_review") or {}
            reassigned_shift_id = hr_rev_snap.get("new_shift_id")

            # Nếu có snapshot ca lúc điểm danh, ưu tiên sử dụng snapshot thực tế
            if actual_snap.get("start_time") and actual_snap.get("end_time"):
                s["scheduled_start"] = str(actual_snap["start_time"])
                s["scheduled_end"] = str(actual_snap["end_time"])
                if actual_snap.get("shift_name"):
                    s["shift_name"] = actual_snap["shift_name"]
                if actual_snap.get("work_hours"):
                    s["scheduled_hours"] = float(actual_snap["work_hours"])
            else:
                if not s.get("scheduled_start"):
                    s["scheduled_start"] = actual_snap.get("start_time") or planned_snap.get("start_time")
                if not s.get("scheduled_end"):
                    s["scheduled_end"] = actual_snap.get("end_time") or planned_snap.get("end_time")
                if not s.get("shift_name"):
                    s["shift_name"] = actual_snap.get("shift_name") or planned_snap.get("shift_name")
                if not s.get("scheduled_hours"):
                    s["scheduled_hours"] = actual_snap.get("work_hours") or planned_snap.get("work_hours")

            # Đồng bộ định dạng chuỗi HH:MM:SS
            if s.get("scheduled_start") is not None:
                s["scheduled_start"] = str(s["scheduled_start"])
            if s.get("scheduled_end") is not None:
                s["scheduled_end"] = str(s["scheduled_end"])

            # Khắc phục triệt để lỗi gán nhầm giờ kết thúc ca chiều (13:00 - 16:00 -> 13:00 - 21:00)
            has_attendance_shift_snapshot = bool(actual_snap.get("start_time") and actual_snap.get("end_time"))
            if (not has_attendance_shift_snapshot and s.get("scheduled_start")
                    and str(s["scheduled_start"]).startswith("13:00")):
                if not s.get("scheduled_end") or str(s["scheduled_end"]).startswith("16:00"):
                    s["scheduled_end"] = "21:00:00"
                    s["shift_name"] = s.get("shift_name") or "Ca chiều bán lẻ"
                    s["scheduled_hours"] = 8.0

            # Attach current VERIFIED time only to the attendance interval that
            # uniquely overlaps it; never copy a request total onto every session.
            attendance_id = int(s['attendance_id'])
            s['verified_ot_hours'] = round(session_ot_hours.get(attendance_id, 0.0), 2)
            s['has_verified_ot'] = s['verified_ot_hours'] > 0
            request_ids = sorted(session_ot_request_ids.get(attendance_id, set()))
            s['ot_request_ids'] = request_ids
            s['ot_request_id'] = request_ids[0] if len(request_ids) == 1 else None
            s['ot_reconciliation_status'] = 'VERIFIED' if s['has_verified_ot'] else None
            s['ot_request_status'] = 'APPROVED' if s['has_verified_ot'] else None
            s['verified_ot_attribution_ambiguous'] = attendance_id in ambiguous_ot_sessions
            s['verified_ot_source_available'] = verified_ot_source_available

            # Ba nhóm đánh giá độc lập (Mục 2):
            # A. Đối chiếu ca (shift_reconciliation)
            rev_dec = s.get('review_decision')
            sched_st = s.get('schedule_status') or 'LEGACY_UNKNOWN'
            if rev_dec == 'SHIFT_REASSIGNED':
                s['shift_reconciliation'] = 'Đã xác nhận đổi ca'
            elif sched_st == 'MATCHED':
                s['shift_reconciliation'] = 'Khớp ca'
            elif sched_st == 'SHIFT_MISMATCH':
                s['shift_reconciliation'] = 'Sai ca phân công'
            elif sched_st == 'UNSCHEDULED':
                s['shift_reconciliation'] = 'Ngoài lịch ca'
            else:
                s['shift_reconciliation'] = 'Chờ HR xác minh'

            # B. Đánh giá giờ vào/ra (entry_evaluation)
            cin = s.get('check_in_time')
            cout = s.get('check_out_time')
            late_m = int(s.get('late_minutes') or 0)
            early_m = int(s.get('early_minutes') or 0)
            is_valid_l = bool(s.get('is_valid_late'))
            is_grace_l = bool(s.get('is_grace_late'))
            is_valid_e = bool(s.get('is_valid_early'))

            if s['is_confirmed_absence']:
                s['entry_evaluation'] = 'Vắng đã xác nhận'
            elif not cin and not cout:
                s['entry_evaluation'] = 'Chưa chấm công'
            elif cin and not cout:
                if is_valid_l:
                    s['entry_evaluation'] = f'Đi trễ {late_m}p (Chưa ra)'
                elif is_grace_l:
                    s['entry_evaluation'] = f'Trễ {late_m}p (Ân hạn, Chưa ra)'
                elif late_m > 0:
                    s['entry_evaluation'] = f'Trễ ghi nhận {late_m}p (Chưa ra)'
                else:
                    s['entry_evaluation'] = 'Đúng giờ (Chưa ra)'
            else:
                evaluations = []
                if is_valid_l:
                    evaluations.append(f'Đi trễ {int(s.get("verified_late_minutes") or late_m)}p')
                elif is_grace_l:
                    evaluations.append(f'Trễ {int(s.get("grace_late_minutes") or late_m)}p (Ân hạn)')
                elif late_m > 0:
                    evaluations.append(f'Trễ ghi nhận {late_m}p (không tính vi phạm)')

                if is_valid_e:
                    evaluations.append(f'Về sớm {int(s.get("verified_early_minutes") or early_m)}p')
                elif early_m > 0:
                    evaluations.append(f'Sớm ghi nhận {early_m}p (không tính vi phạm)')

                s['entry_evaluation'] = ' · '.join(evaluations) if evaluations else 'Đúng giờ'

    by_employee = {}
    for row in sessions:
        by_employee.setdefault(row['employee_id'], []).append(row)

    checked_in_emp_ids = set()
    absent_shifts = defaultdict(set)
    absent_sessions = 0
    working_emp_ids = set()
    finished_emp_ids = set()
    late_emp_ids = set()
    early_emp_ids = set()
    overtime_emp_ids = set()
    total_late_sessions = 0
    total_early_sessions = 0
    flagged_sessions_count = 0
    short_sessions_count = 0

    for person in people:
        rows = by_employee.get(person['employee_id'], [])
        person['sessions'] = rows
        for row in rows:
            if row['is_confirmed_absence']:
                absent_shifts[person['employee_id']].add((row['work_date'], row['shift_id']))
                absent_sessions += 1
        has_checked = any(r.get('check_in_time') for r in rows)
        is_working = any(r.get('check_in_time') and not r.get('check_out_time') for r in rows)
        is_finished = has_checked and not is_working

        p_flagged = sum(1 for r in rows if r.get('session_quality_status') in ('SHORT_SESSION', 'NEEDS_REVIEW', 'OUTSIDE_SHIFT') or bool(r.get('quality_flags')) or r.get('needs_hr_review'))
        p_short = sum(1 for r in rows if r.get('session_quality_status') == 'SHORT_SESSION')
        person['flagged_sessions_count'] = p_flagged
        person['short_sessions_count'] = p_short
        flagged_sessions_count += p_flagged
        short_sessions_count += p_short

        if has_checked:
            checked_in_emp_ids.add(person['employee_id'])
        if is_working:
            working_emp_ids.add(person['employee_id'])
        if is_finished:
            finished_emp_ids.add(person['employee_id'])

        p_late_sess = sum(1 for r in rows if r.get('is_valid_late'))
        p_early_sess = sum(1 for r in rows if r.get('is_valid_early'))
        total_late_sessions += p_late_sess
        total_early_sessions += p_early_sess

        if p_late_sess > 0:
            late_emp_ids.add(person['employee_id'])
        if p_early_sess > 0:
            early_emp_ids.add(person['employee_id'])
        if any(r.get('has_verified_ot') for r in rows):
            overtime_emp_ids.add(person['employee_id'])

    # Chỉ tính nhân viên có lịch làm việc hợp lệ trong khoảng lọc vào nhóm chưa chấm công (Mục 7)
    not_checked_in = sum(
        1 for employee_id, shifts in scheduled_shifts.items()
        if employee_id not in checked_in_emp_ids and shifts - absent_shifts.get(employee_id, set())
    )

    summary = {
        'total': len(people),
        'scheduled_employees': len(scheduled_shifts),
        'checked_in': len(checked_in_emp_ids),
        'working': len(working_emp_ids),
        'finished': len(finished_emp_ids),
        'not_checked_in': not_checked_in,
        'absent_employees': len(absent_shifts),
        'absent_sessions': absent_sessions,
        'late_employees': len(late_emp_ids),
        'late_sessions': total_late_sessions,
        'early_employees': len(early_emp_ids),
        'early_sessions': total_early_sessions,
        'late': len(late_emp_ids),
        'early': len(early_emp_ids),
        'overtime': len(overtime_emp_ids),
        'flagged_sessions': flagged_sessions_count,
        'excluded_hr_review_sessions': excluded_hr_review_sessions,
        'short_sessions': short_sessions_count,
        'total_sessions': len(sessions)
    }

    if not detail:
        filter_fields = (
            'attendance_id', 'work_date', 'check_in_time', 'check_out_time', 'status', 'is_confirmed_absence',
            'late_minutes', 'early_minutes', 'is_valid_late', 'is_valid_early',
            'review_status', 'review_decision', 'needs_hr_review', 'payroll_hold',
            'is_overdue_open_session', 'session_quality_status', 'quality_flags',
        )
        for person in people:
            person['sessions'] = [{key: row.get(key) for key in filter_fields} for row in person['sessions']]

    return {
        'day': start_date,
        'from_date': start_date,
        'to_date': end_date,
        'is_date_range': (start_date != end_date),
        'locked_periods': sorted(await _locked_attendance_periods(
            db, start_date.strftime('%Y-%m'), end_date.strftime('%Y-%m')
        )),
        'summary': summary,
        'employees': people,
        'late_tolerance_minutes': tolerance_minutes,
        'late_penalty_amount': penalty_amount,
    }

@router.get('/activity/proofs/{proof_id}')
async def activity_proof(proof_id:int,size:str=Query('thumb',pattern='^(thumb|full)$'),
                         user=Depends(get_current_user),db:AsyncSession=Depends(get_db)):
    """Proxy a Cloudinary proof only after applying the same employee/store scope as activity."""
    params={}
    where=scope(user,params,'e')
    row=(await db.execute(text('''SELECT p.photo_url FROM mobile_attendance_proofs p
        JOIN employees e ON e.employee_id=p.employee_id
        WHERE p.proof_id=:proof_id AND p.attendance_id IS NOT NULL
          AND p.verification_status='SUCCESS' '''+where),{'proof_id':proof_id,**params})).mappings().first()
    if not row: raise HTTPException(404,'Không tìm thấy minh chứng hoặc bạn không có quyền xem.')
    photo_url = row['photo_url']
    await db.rollback()
    if not settings.CLOUDINARY_CLOUD_NAME or not settings.CLOUDINARY_API_SECRET: raise HTTPException(503,'Cloudinary chưa được cấu hình.')
    source=urlsplit(photo_url)
    base_path=f'/{settings.CLOUDINARY_CLOUD_NAME}/image/'
    if source.scheme!='https' or source.hostname!='res.cloudinary.com' or not source.path.startswith(base_path):
        raise HTTPException(502,'Nguồn ảnh minh chứng không hợp lệ.')
    if source.path.startswith(base_path+'authenticated/'):
        # New attendance proofs are private Cloudinary assets. Sign this exact
        # eager thumbnail or original path; the signed URL stays server-side.
        resource_path=source.path[len(base_path+'authenticated/'):]
        # Cloudinary may return secure_url with its own s--...-- segment.
        # It is not part of the resource path to be signed again; retaining it
        # makes Cloudinary parse the old signature as a transformation (HTTP 400).
        resource_path=re.sub(r'^s--[A-Za-z0-9_-]{8}--/','',resource_path,count=1)
        signed_path=f'c_limit,w_320,h_320,q_auto:good/{resource_path}' if size=='thumb' else resource_path
        signature=base64.urlsafe_b64encode(hashlib.sha1(
            f'{signed_path}{settings.CLOUDINARY_API_SECRET}'.encode()).digest()).decode()[:8]
        delivery_path=f'{base_path}authenticated/s--{signature}--/{signed_path}'
    elif source.path.startswith(base_path+'upload/'):
        # Previously uploaded public assets remain viewable through this scoped proxy.
        transform='c_limit,w_320,h_320,q_auto:good,f_auto' if size=='thumb' else 'c_limit,w_1280,h_1280,q_auto:good,f_auto'
        delivery_path=source.path.replace('/image/upload/','/image/upload/'+transform+'/',1)
    else:
        raise HTTPException(502,'Loại lưu trữ ảnh minh chứng không được hỗ trợ.')
    cloudinary_url=source._replace(path=delivery_path).geturl()
    try:
        async with httpx.AsyncClient(timeout=20,follow_redirects=False) as client:
            image=await client.get(cloudinary_url)
        if image.status_code!=200:
            provider_status=image.status_code
            provider_detail=image.headers.get('x-cld-error') or image.text[:500]
            if os.getenv('ENVIRONMENT','development').lower() in {'development','dev','local'}:
                safe_detail=re.sub(r'https?://\S+','[URL đã ẩn]',provider_detail)
                safe_detail=re.sub(r's--[^/\s]+--','s--[chữ ký đã ẩn]--',safe_detail)
                safe_detail=re.sub(r'(?i)(api[_ -]?key|api[_ -]?secret|token|signature)\s*[:=]\s*[^\s,;]+',r'\1=[đã ẩn]',safe_detail)[:240]
                logger.warning('Attendance proof delivery failed proof_id=%s size=%s asset_type=%s upstream_status=%s reason=%s',
                    proof_id,size,'authenticated' if source.path.startswith(base_path+'authenticated/') else 'upload',
                    provider_status,safe_detail)
            raise HTTPException(502,detail={
                'code':'PROOF_IMAGE_PROVIDER_ERROR',
                'message':'Không tải được ảnh minh chứng từ nhà cung cấp ảnh.',
                'provider_status':provider_status,
            })
        if len(image.content)>8*1024*1024: raise HTTPException(413,'Ảnh minh chứng vượt quá giới hạn xem.')
        media_type=image.headers.get('content-type','image/jpeg').split(';',1)[0]
        if not media_type.startswith('image/'): raise HTTPException(502,'Cloudinary trả về dữ liệu không phải ảnh.')
        return Response(image.content,media_type=media_type,headers={
            'Cache-Control':'private, max-age=60','X-Content-Type-Options':'nosniff',
        })
    except httpx.HTTPError as exc:
        raise HTTPException(502,'Cloudinary tạm thời không truy cập được.') from exc

@router.get('/filter-options')
async def options(user=Depends(get_current_user),db:AsyncSession=Depends(get_db)):
    params={}; where=scope(user,params,'e')
    rows=[dict(r) for r in (await db.execute(text('''SELECT e.employee_id,e.full_name,e.department_id,d.department_name,
       e.store_id,s.store_name,e.position_id,p.position_name FROM employees e LEFT JOIN departments d USING(department_id)
       LEFT JOIN positions p USING(position_id)
       LEFT JOIN stores s USING(store_id) WHERE TRUE'''+where+
       ' ORDER BY e.full_name'),params)).mappings().all()]
    return {'employees':rows,
       'departments':list({r['department_id']:{'id':r['department_id'],'name':r['department_name']} for r in rows if r['department_id']}.values()),
       'stores':list({r['store_id']:{'id':r['store_id'],'name':r['store_name']} for r in rows if r['store_id']}.values()),
       'positions':list({r['position_id']:{'id':r['position_id'],'name':r['position_name']} for r in rows if r['position_id']}.values())}


VERIFICATION_SOURCE_LABELS: dict[str, str] = {
    "STORE_MANAGER_CONFIRM": "Xác nhận của Cửa hàng trưởng / Quản lý trực tiếp",
    "CAMERA_POS_LOG": "Đối chiếu Camera an ninh / Nhật ký POS quầy",
    "HANDOVER_LOG": "Sổ bàn giao ca / Bảng chấm công giấy tại quầy",
    "WORK_PROOF": "Chứng từ giao dịch / Kết quả công việc thực tế",
    "EMPLOYEE_EXPLANATION": "Biên bản giải trình có xác nhận hai bên",
    "OTHER": "Nguồn xác minh hợp lệ khác theo quy chế",
}


class ResolveSessionRequest(BaseModel):
    decision: str  # CONFIRMED_RAW_WORK, CLOSED_AT_SHIFT_END, TIME_ADJUSTED, CONFIRMED_LATE, SHIFT_REASSIGNED, EXCLUDED_INVALID, NEEDS_MORE_INFO
    reason: str
    new_shift_id: int | None = None
    adjusted_check_in_time: str | None = None
    adjusted_check_out_time: str | None = None
    verification_source: str | None = None
    evidence_ref: str | None = None
    version: int | None = None


class ManualAttendanceCreateRequest(BaseModel):
    employee_id: int
    work_date: date
    shift_id: int
    store_id: int | None = None
    check_in_time: str
    check_out_time: str
    verification_source: str
    evidence_ref: str | None = None
    reason: str


class AttendanceAbsenceRequest(BaseModel):
    employee_id: int
    work_date: date
    reason: str


class BatchAttendanceAbsenceRequest(BaseModel):
    schedule_ids: list[int] = Field(min_length=1, max_length=100)
    reason: str


def _parse_wall_datetime_input(raw_val: str, base_date: date, field_label: str) -> datetime:
    val = (raw_val or "").strip()
    if not val:
        raise HTTPException(400, f"Thiếu {field_label}.")
    # Nếu chỉ truyền HH:MM hoặc HH:MM:SS thì ghép với base_date theo giờ Việt Nam
    if re.fullmatch(r"\d{2}:\d{2}(:\d{2})?", val):
        t_parsed = time.fromisoformat(val)
        return datetime.combine(base_date, t_parsed, tzinfo=VIETNAM_TZ)
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(400, f"Định dạng {field_label} không hợp lệ: {val}") from exc
    return _as_vietnam_datetime(dt)


def _validate_and_resolve_in_out_datetimes(
    work_date_val: date,
    check_in_raw: str | datetime,
    check_out_raw: str | datetime,
) -> tuple[datetime, datetime]:
    if isinstance(check_in_raw, datetime):
        in_dt = _as_vietnam_datetime(check_in_raw)
    else:
        in_dt = _parse_wall_datetime_input(check_in_raw, work_date_val, "giờ vào thực tế")

    if isinstance(check_out_raw, datetime):
        out_dt = _as_vietnam_datetime(check_out_raw)
    else:
        raw_out_str = (check_out_raw or "").strip()
        is_time_only = bool(re.fullmatch(r"\d{2}:\d{2}(:\d{2})?", raw_out_str))
        out_dt = _parse_wall_datetime_input(raw_out_str, in_dt.date(), "giờ ra thực tế")
        # Hỗ trợ ca qua đêm khi truyền dạng HH:MM (giờ ra sang ngày kế tiếp)
        if is_time_only and out_dt <= in_dt:
            out_dt += timedelta(days=1)

    if out_dt <= in_dt:
        raise HTTPException(400, "Giờ ra thực tế phải sau giờ vào thực tế.")

    duration_hours = (out_dt - in_dt).total_seconds() / 3600.0
    if duration_hours > MAX_SESSION_HOURS:
        raise HTTPException(
            400,
            f"Thời lượng một phiên chấm công không được vượt quá {MAX_SESSION_HOURS:g} giờ.",
        )

    # Kiểm tra mốc check-in thuộc phạm vi hợp lý của ngày công (cho phép đến sớm tối đa 6h trước 00:00 hoặc trong ngày công)
    day_start = datetime.combine(work_date_val, time.min, tzinfo=VIETNAM_TZ)
    if in_dt < (day_start - timedelta(hours=6)) or in_dt >= (day_start + timedelta(days=1, hours=6)):
        raise HTTPException(
            400,
            "Thời gian vào thực tế lệch quá xa so với ngày làm việc đã chọn. Vui lòng kiểm tra lại ngày/giờ.",
        )

    now_vn = local_now()
    if in_dt > now_vn or out_dt > now_vn:
        raise HTTPException(409, "Không thể ghi nhận thời gian chấm công ở tương lai.")

    return in_dt, out_dt


async def _locked_attendance_periods(db: AsyncSession, start_period: str, end_period: str) -> dict[str, str]:
    rows = (await db.execute(text('''
        SELECT salary_period, MAX(payment_status::text)
        FROM payrolls
        WHERE salary_period BETWEEN :start AND :end AND payment_status IN ('CONFIRMED', 'PAID')
        GROUP BY salary_period
    '''), {'start': start_period, 'end': end_period})).all()
    return dict(rows)


async def _ensure_period_editable_and_flag_draft_payroll(
    db: AsyncSession,
    employee_id: int,
    work_date_val: date,
) -> str:
    period_str = work_date_val.strftime("%Y-%m")
    locked = (await _locked_attendance_periods(db, period_str, period_str)).get(period_str)
    if locked:
        raise HTTPException(
            409,
            f"Kỳ lương {period_str} đã chốt ({locked}), không thể bổ sung hoặc điều chỉnh dữ liệu chấm công.",
        )

    await db.execute(
        text(
            """
            UPDATE payrolls
            SET payment_status = 'NEEDS_RECALCULATION',
                updated_at = NOW()
            WHERE salary_period = :period
              AND employee_id = :emp_id
              AND payment_status = 'DRAFT'
            """
        ),
        {"period": period_str, "emp_id": employee_id},
    )
    return period_str


async def _check_no_session_overlap(
    db: AsyncSession,
    employee_id: int,
    work_date_val: date,
    check_in_dt: datetime,
    check_out_dt: datetime,
    exclude_attendance_id: int | None = None,
) -> None:
    nearby = (
        await db.execute(
            text(
                """
                SELECT attendance_id, work_date, check_in_time, check_out_time, attendance_context
                FROM attendances
                WHERE employee_id = :emp
                  AND check_in_time IS NOT NULL
                  AND work_date BETWEEN :d_start AND :d_end
                """
            ),
            {
                "emp": employee_id,
                "d_start": work_date_val - timedelta(days=1),
                "d_end": work_date_val + timedelta(days=1),
            },
        )
    ).mappings().all()

    for r in nearby:
        aid = int(r["attendance_id"])
        if exclude_attendance_id is not None and aid == exclude_attendance_id:
            continue
        r_ctx = r.get("attendance_context") or {}
        if isinstance(r_ctx, str):
            try:
                r_ctx = json.loads(r_ctx)
            except Exception:
                r_ctx = {}
        rev_dec = (r_ctx.get("hr_review") or {}).get("review_decision")
        if rev_dec == "EXCLUDED_INVALID":
            continue

        ex_in = _as_vietnam_datetime(r["check_in_time"])
        ex_out = _as_vietnam_datetime(r["check_out_time"]) if r.get("check_out_time") else None
        if ex_out is None:
            if r["work_date"] == work_date_val and exclude_attendance_id is None:
                raise HTTPException(
                    409,
                    f"Nhân viên đang có phiên mở #{aid} chưa check-out trong ngày {work_date_val}. Vui lòng xử lý phiên đang mở thay vì tạo phiên mới.",
                )
            continue

        if ex_in < check_out_dt and ex_out > check_in_dt:
            raise HTTPException(
                409,
                f"Khoảng thời gian vào/ra bị chồng lấn với phiên chấm công #{aid} ({ex_in.strftime('%H:%M')} - {ex_out.strftime('%H:%M')}).",
            )


def _compute_technical_session_fields(
    check_in_dt: datetime,
    check_out_dt: datetime,
    work_date_val: date,
    sh_start: time,
    sh_end: time,
    sh_work_hours: float | None,
    tolerance_minutes: int,
) -> tuple[float, int, int, float, str]:
    late_m, early_m = _shift_deviation_minutes(
        check_in_dt, check_out_dt, work_date_val, sh_start, sh_end
    )
    elapsed_hours = max(0.0, (check_out_dt - check_in_dt).total_seconds()) / 3600.0
    actual_h = round(min(elapsed_hours, MAX_SESSION_HOURS), 2)
    ot_h = (
        round(max(0.0, actual_h - float(sh_work_hours)), 2)
        if sh_work_hours is not None and float(sh_work_hours) > 0
        else 0.0
    )
    is_late = int(late_m or 0) > tolerance_minutes
    tech_status = (
        "LATE_AND_EARLY"
        if is_late and early_m > 0
        else "LATE"
        if is_late
        else "EARLY"
        if early_m > 0
        else "OVERTIME"
        if ot_h > 0
        else "NORMAL"
    )
    return actual_h, int(late_m or 0), int(early_m or 0), ot_h, tech_status


@router.get('/work-shifts')
async def list_work_shifts(
    user=Depends(get_current_user),
    db: AsyncSession=Depends(get_db)
):
    """
    ATT-UI-04: Returns active work shifts with times and hours
    for shift re-assignment & manual attendance supplement dropdowns.
    """
    shifts = [dict(r) for r in (await db.execute(text('''
        SELECT shift_id, shift_code, shift_name,
               to_char(start_time, 'HH24:MI') AS start_time,
               to_char(end_time, 'HH24:MI') AS end_time,
               work_hours,
               COALESCE(break_minutes, 0) AS break_minutes
        FROM work_shifts
        ORDER BY shift_id
    '''))).mappings().all()]
    for s in shifts:
        s["work_hours"] = float(s["work_hours"]) if s.get("work_hours") is not None else 0.0
    return {
        "shifts": shifts,
        "verification_sources": [
            {"code": code, "label": label}
            for code, label in VERIFICATION_SOURCE_LABELS.items()
        ],
    }


@router.get('/employee-day-context')
async def get_employee_day_context(
    employee_id: int = Query(...),
    work_date: date = Query(...),
    user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Tra cứu lịch phân ca, phiên hiện có, đơn nghỉ phép và trạng thái khóa kỳ lương của 1 ngày."""
    user_roles = user.get("roles") or []
    if not any(r in user_roles for r in ("HR_MANAGER", "DIRECTOR", "ADMIN", "STORE_MANAGER")):
        raise HTTPException(403, "Bạn không có quyền tra cứu dữ liệu này.")

    emp = (
        await db.execute(
            text(
                """
                SELECT e.employee_id, e.employee_code, e.full_name, e.store_id,
                       s.store_name, e.join_date, e.resignation_date, e.employment_status
                FROM employees e
                LEFT JOIN stores s ON s.store_id = e.store_id
                WHERE e.employee_id = :eid
                """
            ),
            {"eid": employee_id},
        )
    ).mappings().one_or_none()
    if not emp:
        raise HTTPException(404, "Không tìm thấy nhân viên.")

    schedules = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    """
                    SELECT ws.schedule_id, ws.shift_id, sh.shift_name,
                           to_char(sh.start_time, 'HH24:MI') AS start_time,
                           to_char(sh.end_time, 'HH24:MI') AS end_time,
                           sh.work_hours, COALESCE(sh.break_minutes, 0) AS break_minutes,
                           ws.store_id, s.store_name
                    FROM work_schedules ws
                    JOIN work_shifts sh ON sh.shift_id = ws.shift_id
                    LEFT JOIN stores s ON s.store_id = ws.store_id
                    WHERE ws.employee_id = :eid
                      AND ws.work_date = :d
                      AND ws.cancelled_at IS NULL
                    ORDER BY sh.start_time, ws.schedule_id
                    """
                ),
                {"eid": employee_id, "d": work_date},
            )
        ).mappings().all()
    ]
    for sc in schedules:
        sc["work_hours"] = float(sc["work_hours"]) if sc.get("work_hours") is not None else 0.0

    existing_sessions = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    """
                    SELECT a.attendance_id, a.shift_id, sh.shift_name,
                           a.check_in_time, a.check_out_time, a.status,
                           COALESCE(a.attendance_context->'hr_review'->>'review_decision', 'PENDING') AS review_decision
                    FROM attendances a
                    LEFT JOIN work_shifts sh ON sh.shift_id = a.shift_id
                    WHERE a.employee_id = :eid AND a.work_date = :d
                    ORDER BY a.check_in_time NULLS LAST, a.attendance_id
                    """
                ),
                {"eid": employee_id, "d": work_date},
            )
        ).mappings().all()
    ]

    approved_leaves = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    """
                    SELECT lr.request_id, lt.type_name, lr.start_date, lr.end_date, lr.reason
                    FROM leave_requests lr
                    LEFT JOIN leave_types lt ON lt.leave_type_id = lr.leave_type_id
                    WHERE lr.employee_id = :eid
                      AND lr.status = 'HR_APPROVED'
                      AND :d BETWEEN lr.start_date AND lr.end_date
                    """
                ),
                {"eid": employee_id, "d": work_date},
            )
        ).mappings().all()
    ]

    period_str = work_date.strftime("%Y-%m")
    period_locked = bool(await _locked_attendance_periods(db, period_str, period_str))

    stores = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    """
                    SELECT store_id, store_name
                    FROM stores
                    WHERE COALESCE(is_active, TRUE) = TRUE
                    ORDER BY store_name, store_id
                    """
                )
            )
        ).mappings().all()
    ]

    return {
        "employee": dict(emp),
        "work_date": str(work_date),
        "schedules": schedules,
        "existing_sessions": existing_sessions,
        "approved_leaves": approved_leaves,
        "period_locked": period_locked,
        "stores": stores,
        "verification_sources": [
            {"code": code, "label": label}
            for code, label in VERIFICATION_SOURCE_LABELS.items()
        ],
    }


@router.post('/attendance-days/absent', status_code=201)
async def mark_attendance_day_absent(
    body: AttendanceAbsenceRequest,
    user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not {'HR_MANAGER', 'DIRECTOR'}.intersection(user.get('roles') or []):
        raise HTTPException(403, 'Bạn không có quyền ghi nhận vắng.')

    reason = body.reason.strip()
    if len(reason) < 5:
        raise HTTPException(400, 'Lý do ghi nhận vắng phải có ít nhất 5 ký tự.')

    params = {'eid': body.employee_id, 'day': body.work_date}
    employee = (await db.execute(text('''
        SELECT join_date, resignation_date FROM employees WHERE employee_id = :eid FOR UPDATE
    '''), params)).mappings().one_or_none()
    if not employee:
        raise HTTPException(404, 'Không tìm thấy nhân viên.')

    now = local_now()
    if (body.work_date > now.date()
        or employee['join_date'] and body.work_date < employee['join_date']
        or employee['resignation_date'] and body.work_date > employee['resignation_date']
    ):
        raise HTTPException(409, 'Ngày ghi nhận vắng phải thuộc thời gian làm việc của nhân viên và không ở tương lai.')

    schedules = (await db.execute(text('''
        SELECT ws.schedule_id, ws.starts_at, ws.ends_at, sh.start_time, sh.end_time
        FROM work_schedules ws JOIN work_shifts sh USING (shift_id)
        WHERE ws.employee_id = :eid AND ws.work_date = :day AND ws.cancelled_at IS NULL
    '''), params)).mappings().all()
    if not schedules or any(
        (shift['ends_at'] if shift['starts_at'] and shift['ends_at']
         else interval(body.work_date, shift['start_time'], shift['end_time'])[1]) > now
        for shift in schedules
    ):
        raise HTTPException(409, 'Chỉ có thể ghi nhận vắng sau khi tất cả ca được xếp trong ngày đã kết thúc.')

    conflict = (await db.execute(text('''
        SELECT EXISTS (SELECT 1 FROM attendances WHERE employee_id = :eid AND work_date = :day)
            OR EXISTS (
                SELECT 1 FROM leave_requests
                WHERE employee_id = :eid AND status = 'HR_APPROVED' AND :day BETWEEN start_date AND end_date
            )
    '''), params)).scalar_one()
    if conflict:
        raise HTTPException(409, 'Ngày này đã có dữ liệu chấm công hoặc phép đã duyệt. Vui lòng tải lại để đối soát.')

    await _ensure_period_editable_and_flag_draft_payroll(db, body.employee_id, body.work_date)
    await _record_scheduled_absences(db, [s['schedule_id'] for s in schedules], reason, user)
    await db.commit()
    return {'message': 'Đã ghi nhận vắng.'}


async def _record_scheduled_absences(db, schedule_ids, reason, user):
    reviewer = user.get('full_name') or user.get('username')
    review = {
        'review_status': 'RESOLVED', 'review_decision': 'CONFIRMED_ABSENT', 'version': 1,
        'reason': reason, 'reviewed_by_id': user['user_id'],
        'reviewed_by_name': reviewer, 'reviewed_at': local_now().isoformat(),
    }
    audit = {
        'version': 1, 'action': 'ATTENDANCE_MARK_ABSENT', 'decision': 'CONFIRMED_ABSENT',
        'reason': reason, 'user_id': user['user_id'], 'user_name': reviewer, 'timestamp': review['reviewed_at'],
    }
    await db.execute(text('''
        WITH recorded AS (
            INSERT INTO attendances (
                employee_id, store_id, shift_id, work_date, status, notes,
                late_minutes, early_minutes, actual_work_hours, overtime_hours, attendance_context
            )
            SELECT employee_id, store_id, shift_id, work_date, 'ABSENT', :reason, 0, 0, 0, 0,
                jsonb_build_object('version', 1, 'schedule_status', 'MATCHED',
                    'planned', jsonb_build_object('schedule_id', schedule_id),
                    'hr_review', CAST(:review AS jsonb), 'audit_history', jsonb_build_array(CAST(:audit AS jsonb)))
            FROM work_schedules WHERE schedule_id = ANY(:schedule_ids)
            RETURNING attendance_id, employee_id, store_id, shift_id, work_date, status, notes, attendance_context
        )
        INSERT INTO audit_logs (user_id, action, entity_name, entity_id, new_values, created_at, ip_address)
        SELECT :user_id, 'ATTENDANCE_MARK_ABSENT', 'attendances', attendance_id::text,
            to_jsonb(recorded), NOW(), :client_ip
        FROM recorded
    ''').bindparams(client_ip=client_ip_var.get()), {
        'reason': reason,
        'schedule_ids': schedule_ids,
        'user_id': user['user_id'],
        'review': json.dumps(review),
        'audit': json.dumps(audit),
    })


@router.post('/attendance-days/absent/batch')
async def confirm_suspected_absences(
    body: BatchAttendanceAbsenceRequest,
    user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not {'HR_MANAGER', 'DIRECTOR'}.intersection(user.get('roles') or []):
        raise HTTPException(403, 'Bạn không có quyền ghi nhận vắng.')
    reason = body.reason.strip()
    if len(reason) < 5:
        raise HTTPException(400, 'Lý do ghi nhận vắng phải có ít nhất 5 ký tự.')

    requested = set(body.schedule_ids)
    assignments = (await db.execute(text('''
        SELECT schedule_id, employee_id, work_date FROM work_schedules
        WHERE schedule_id = ANY(:ids) ORDER BY employee_id, schedule_id
    '''), {'ids': list(requested)})).mappings().all()
    skipped = [
        {'schedule_id': sid, 'reason': 'Không còn tìm thấy ca được xếp.'}
        for sid in sorted(requested - {row['schedule_id'] for row in assignments})
    ]
    confirmed = []
    for assignment in assignments:
        try:
            async with db.begin_nested():
                await _confirm_suspected_shift(db, assignment, reason, user)
        except HTTPException as exc:
            skipped.append({'schedule_id': assignment['schedule_id'], 'reason': exc.detail})
        else:
            confirmed.append(assignment['schedule_id'])
    await db.commit()
    return {'confirmed': confirmed, 'skipped': skipped}


async def _confirm_suspected_shift(db, assignment, reason, user):
    sid, eid, work_date = assignment['schedule_id'], assignment['employee_id'], assignment['work_date']
    params = {'eid': eid, 'day': work_date}
    employee = (await db.execute(text('''
        SELECT join_date, resignation_date FROM employees WHERE employee_id = :eid FOR UPDATE
    '''), params)).mappings().one_or_none()
    now = local_now()
    if (not employee or work_date > now.date()
        or employee['join_date'] and work_date < employee['join_date']
        or employee['resignation_date'] and work_date > employee['resignation_date']
    ):
        raise HTTPException(409, 'Ngày này không thuộc thời gian làm việc của nhân viên.')

    schedules = [dict(row) for row in (await db.execute(text('''
        SELECT ws.schedule_id, ws.shift_id, ws.store_id, ws.starts_at, ws.ends_at,
               sh.shift_name, sh.start_time, sh.end_time
        FROM work_schedules ws JOIN work_shifts sh USING (shift_id)
        WHERE ws.employee_id = :eid AND ws.work_date = :day AND ws.cancelled_at IS NULL
    '''), params)).mappings().all()]
    if not any(shift['schedule_id'] == sid for shift in schedules):
        raise HTTPException(409, 'Ca đã bị hủy hoặc thay đổi.')
    for shift in schedules:
        if not (shift['starts_at'] and shift['ends_at']):
            shift['starts_at'], shift['ends_at'] = interval(work_date, shift['start_time'], shift['end_time'])

    approved_leave = (await db.execute(text('''
        SELECT EXISTS (
            SELECT 1 FROM leave_requests
            WHERE employee_id = :eid AND status = 'HR_APPROVED' AND :day BETWEEN start_date AND end_date
        )
    '''), params)).scalar_one()
    if approved_leave:
        raise HTTPException(409, 'Ngày đã có phép được duyệt.')

    sessions = [dict(row) for row in (await db.execute(text('''
        SELECT a.attendance_id, a.shift_id, a.store_id, sh.shift_name, a.status,
               a.check_in_time, a.check_out_time, a.attendance_context,
               a.attendance_context->'hr_review'->>'review_decision' = 'EXCLUDED_INVALID' AS is_excluded
        FROM attendances a LEFT JOIN work_shifts sh USING (shift_id)
        WHERE a.employee_id = :eid AND a.work_date = :day
    '''), params)).mappings().all()]
    if sid not in calendar_day(schedules, sessions, [], now)['suspected_absences']:
        raise HTTPException(409, 'Ca không còn nghi vắng. Có thể đã có dữ liệu chấm công hoặc cần đối soát.')
    existing = [session for session in sessions if (session_schedule(schedules, session) or {}).get('schedule_id') == sid]
    if len(existing) > 1 or any(session['status'] == 'ABSENT' for session in existing):
        raise HTTPException(409, 'Ca có nhiều bản ghi cần đối soát hoặc đã được ghi nhận vắng.')
    if existing:
        await _resolve_attendance_session(
            existing[0]['attendance_id'], ResolveSessionRequest(decision='CONFIRMED_ABSENT', reason=reason),
            user, db, commit=False,
        )
    else:
        await _ensure_period_editable_and_flag_draft_payroll(db, eid, work_date)
        await _record_scheduled_absences(db, [sid], reason, user)


@router.post('/attendance-sessions/manual', status_code=201)
async def create_manual_attendance_session(
    body: ManualAttendanceCreateRequest,
    user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    HR / Giám đốc bổ sung phiên chấm công mới khi nhân viên quên check-in (hoặc quên cả vào & ra),
    có kiểm soát nghiệp vụ nghiêm ngặt và lưu vết kiểm toán đầy đủ.
    """
    user_roles = user.get("roles") or []
    if not any(r in user_roles for r in ("HR_MANAGER", "DIRECTOR")):
        raise HTTPException(403, "Bạn không có quyền bổ sung phiên chấm công.")

    reason = (body.reason or "").strip()
    if len(reason) < 5:
        raise HTTPException(400, "Lý do bổ sung phải có ít nhất 5 ký tự.")

    ver_source = (body.verification_source or "").strip().upper()
    if ver_source not in VERIFICATION_SOURCE_LABELS:
        raise HTTPException(
            400,
            f"Nguồn xác nhận không hợp lệ. Phải thuộc: {', '.join(VERIFICATION_SOURCE_LABELS.keys())}",
        )
    evidence_ref = (body.evidence_ref or "").strip() or None

    today_vn = local_now().date()
    if body.work_date > today_vn:
        raise HTTPException(409, "Không thể bổ sung chấm công cho ngày trong tương lai.")

    emp = (
        await db.execute(
            text(
                """
                SELECT employee_id, employee_code, full_name, store_id,
                       join_date, resignation_date, employment_status
                FROM employees
                WHERE employee_id = :eid
                FOR UPDATE
                """
            ),
            {"eid": body.employee_id},
        )
    ).mappings().one_or_none()
    if not emp:
        raise HTTPException(404, "Không tìm thấy nhân viên.")

    if emp["join_date"] and body.work_date < emp["join_date"]:
        raise HTTPException(409, "Ngày làm việc trước ngày nhận việc của nhân viên.")
    if emp["resignation_date"] and body.work_date > emp["resignation_date"]:
        raise HTTPException(409, "Ngày làm việc sau ngày thôi việc của nhân viên.")

    await _ensure_period_editable_and_flag_draft_payroll(db, body.employee_id, body.work_date)

    # Kiểm tra trùng ngày nghỉ phép đã duyệt
    leave_conflict = (
        await db.execute(
            text(
                """
                SELECT lr.request_id, lt.type_name
                FROM leave_requests lr
                LEFT JOIN leave_types lt ON lt.leave_type_id = lr.leave_type_id
                WHERE lr.employee_id = :eid
                  AND lr.status = 'HR_APPROVED'
                  AND :d BETWEEN lr.start_date AND lr.end_date
                LIMIT 1
                """
            ),
            {"eid": body.employee_id, "d": body.work_date},
        )
    ).mappings().first()
    if leave_conflict:
        raise HTTPException(
            409,
            f"Ngày {body.work_date} nhân viên đang có đơn nghỉ phép đã duyệt (#{leave_conflict['request_id']} - {leave_conflict['type_name'] or 'Nghỉ phép'}). Vui lòng điều chỉnh đơn nghỉ phép trước khi bổ sung công.",
        )

    shift = (
        await db.execute(
            text(
                """
                SELECT shift_id, shift_code, shift_name, start_time, end_time,
                       work_hours, COALESCE(break_minutes, 0) AS break_minutes
                FROM work_shifts
                WHERE shift_id = :sid
                """
            ),
            {"sid": body.shift_id},
        )
    ).mappings().one_or_none()
    if not shift:
        raise HTTPException(404, "Không tìm thấy ca làm việc.")

    # Đối chiếu lịch phân ca liên quan trong ngày
    schedule = (
        await db.execute(
            text(
                """
                SELECT schedule_id, shift_id, store_id,
                       starts_at::text AS starts_at, ends_at::text AS ends_at,
                       COUNT(*) OVER () AS candidate_count
                FROM work_schedules
                WHERE employee_id = :eid
                  AND work_date = :d
                  AND cancelled_at IS NULL
                ORDER BY (shift_id = :sid) DESC, schedule_id
                LIMIT 1
                """
            ),
            {"eid": body.employee_id, "d": body.work_date, "sid": body.shift_id},
        )
    ).mappings().first()

    resolved_store_id = body.store_id or (schedule["store_id"] if schedule else None) or emp["store_id"]
    if not resolved_store_id:
        raise HTTPException(400, "Vui lòng chọn cửa hàng làm việc.")

    store_row = (
        await db.execute(
            text("SELECT store_id, store_name, is_active FROM stores WHERE store_id = :stid"),
            {"stid": resolved_store_id},
        )
    ).mappings().one_or_none()
    if not store_row:
        raise HTTPException(404, "Không tìm thấy cửa hàng.")

    in_dt, out_dt = _validate_and_resolve_in_out_datetimes(
        body.work_date, body.check_in_time, body.check_out_time
    )
    await _check_no_session_overlap(db, body.employee_id, body.work_date, in_dt, out_dt)

    tolerance_minutes, _ = await get_late_policy_settings(db)
    actual_h, late_m, early_m, ot_h, tech_status = _compute_technical_session_fields(
        in_dt,
        out_dt,
        body.work_date,
        shift["start_time"],
        shift["end_time"],
        float(shift["work_hours"]) if shift.get("work_hours") is not None else None,
        tolerance_minutes,
    )

    schedule_status = (
        "UNSCHEDULED"
        if not schedule
        else "MATCHED"
        if schedule["shift_id"] == shift["shift_id"] and schedule["store_id"] == resolved_store_id
        else "SHIFT_MISMATCH"
    )

    reviewer_id = user.get("user_id") or user.get("sub")
    reviewer_name = user.get("full_name") or user.get("username") or "HR Manager"
    now_iso = datetime.now(timezone.utc).isoformat()

    hr_review = {
        "review_status": "RESOLVED",
        "review_decision": "MANUAL_SUPPLEMENT",
        "reason": reason,
        "verification_source": ver_source,
        "verification_source_label": VERIFICATION_SOURCE_LABELS[ver_source],
        "evidence_ref": evidence_ref,
        "reviewed_by_id": reviewer_id,
        "reviewed_by_name": reviewer_name,
        "reviewed_at": now_iso,
        "created_by_id": reviewer_id,
        "created_by_name": reviewer_name,
        "created_at": now_iso,
        "old_shift_id": None,
        "new_shift_id": shift["shift_id"],
        "adjusted_check_in_time": in_dt.isoformat(),
        "adjusted_check_out_time": out_dt.isoformat(),
        "version": 1,
    }
    audit_entry = {
        "version": 1,
        "action": "ATTENDANCE_MANUAL_SUPPLEMENT",
        "decision": "MANUAL_SUPPLEMENT",
        "reason": reason,
        "verification_source": ver_source,
        "verification_source_label": VERIFICATION_SOURCE_LABELS[ver_source],
        "evidence_ref": evidence_ref,
        "adjusted_check_in_time": in_dt.isoformat(),
        "adjusted_check_out_time": out_dt.isoformat(),
        "user_id": reviewer_id,
        "user_name": reviewer_name,
        "timestamp": now_iso,
        "old_shift_id": None,
        "new_shift_id": shift["shift_id"],
    }
    context = {
        "version": 1,
        "manual_entry": True,
        "schedule_status": schedule_status,
        "planned": dict(schedule) if schedule else None,
        "actual": {
            "shift_id": shift["shift_id"],
            "shift_name": shift["shift_name"],
            "start_time": shift["start_time"].isoformat(),
            "end_time": shift["end_time"].isoformat(),
            "work_hours": float(shift["work_hours"]),
            "break_minutes": int(shift["break_minutes"] or 0),
        },
        "hr_review": hr_review,
        "audit_history": [audit_entry],
    }

    note_parts = [
        f"[HR bổ sung công - {VERIFICATION_SOURCE_LABELS[ver_source]}]",
        f"Căn cứ: {evidence_ref}" if evidence_ref else None,
        reason,
    ]
    notes_str = " | ".join(filter(None, note_parts))

    new_aid = (
        await db.execute(
            text(
                """
                INSERT INTO attendances (
                    employee_id, store_id, shift_id, work_date,
                    check_in_time, check_out_time,
                    late_minutes, early_minutes, actual_work_hours, overtime_hours,
                    status, notes, attendance_context
                ) VALUES (
                    :emp, :store, :shift, :wdate,
                    :cin, :cout,
                    :late_m, :early_m, :actual_h, :ot_h,
                    :st, :notes, CAST(:ctx AS jsonb)
                ) RETURNING attendance_id
                """
            ),
            {
                "emp": body.employee_id,
                "store": resolved_store_id,
                "shift": shift["shift_id"],
                "wdate": body.work_date,
                "cin": in_dt,
                "cout": out_dt,
                "late_m": late_m,
                "early_m": early_m,
                "actual_h": actual_h,
                "ot_h": ot_h,
                "st": tech_status,
                "notes": notes_str,
                "ctx": json.dumps(context),
            },
        )
    ).scalar_one()

    await db.execute(
        text(
            """
            INSERT INTO audit_logs (user_id, action, entity_name, entity_id, old_values, new_values, created_at, ip_address)
            VALUES (:user_id, 'ATTENDANCE_MANUAL_SUPPLEMENT', 'attendances', :entity_id, NULL, CAST(:new_vals AS jsonb), NOW(), :client_ip)
            """
        ).bindparams(client_ip=client_ip_var.get()),
        {
            "user_id": reviewer_id if isinstance(reviewer_id, int) else None,
            "entity_id": str(new_aid),
            "new_vals": json.dumps(
                {
                    "attendance_id": new_aid,
                    "employee_id": body.employee_id,
                    "store_id": resolved_store_id,
                    "shift_id": shift["shift_id"],
                    "work_date": str(body.work_date),
                    "check_in_time": in_dt.isoformat(),
                    "check_out_time": out_dt.isoformat(),
                    "actual_work_hours": actual_h,
                    "hr_review": hr_review,
                },
                default=str,
            ),
        },
    )

    await db.commit()

    created_row = (
        await db.execute(
            text(
                """
                SELECT a.attendance_id, a.employee_id, a.store_id, a.shift_id, a.work_date,
                       a.check_in_time, a.check_out_time, a.actual_work_hours, a.late_minutes,
                       a.early_minutes, a.overtime_hours, a.status, a.notes, a.attendance_context,
                       COALESCE(a.attendance_context->>'schedule_status','LEGACY_UNKNOWN') AS schedule_status,
                       sh.shift_name, sh.start_time AS scheduled_start, sh.end_time AS scheduled_end, sh.work_hours AS scheduled_hours,
                       sh.break_minutes AS break_minutes,
                       s.store_name AS attendance_store_name
                FROM attendances a
                LEFT JOIN work_shifts sh USING(shift_id)
                LEFT JOIN stores s ON a.store_id=s.store_id
                WHERE a.attendance_id = :aid
                """
            ),
            {"aid": new_aid},
        )
    ).mappings().one()
    created_dict = enrich_session_record(dict(created_row), tolerance_minutes)

    return {
        "success": True,
        "message": f"Đã bổ sung phiên chấm công #{new_aid} thành công.",
        "created_session": created_dict,
    }


@router.post('/attendance-sessions/{session_id}/resolve')
async def resolve_attendance_session(
    session_id: int,
    body: ResolveSessionRequest,
    user=Depends(get_current_user),
    db: AsyncSession=Depends(get_db)
):
    return await _resolve_attendance_session(session_id, body, user, db, commit=True)


async def _resolve_attendance_session(session_id, body, user, db, *, commit):
    """
    ATT-UI-04: HR Review & Resolution for Abnormal Attendance Session.
    Supports explicit HR decisions with optimistic locking,
    DB audit_logs and session audit trail preservation.
    """
    decision = body.decision.strip().upper()
    valid_decisions = (
        'CONFIRMED_RAW_WORK',
        'CLOSED_AT_SHIFT_END',
        'TIME_ADJUSTED',
        'CONFIRMED_LATE',
        'SHIFT_REASSIGNED',
        'CONFIRMED_ABSENT',
        'INVALIDATED_PUNCHES_ABSENT',
        'EXCLUDED_INVALID',
        'NEEDS_MORE_INFO',
    )
    if decision not in valid_decisions:
        raise HTTPException(400, f"Quyết định không hợp lệ. Phải là một trong: {', '.join(valid_decisions)}")

    reason = body.reason.strip()
    if not reason:
        raise HTTPException(400, "Lý do xác minh là bắt buộc.")

    if decision == 'SHIFT_REASSIGNED' and not body.new_shift_id:
        raise HTTPException(400, "Vui lòng chọn ca làm việc thay thế.")

    # RBAC Check: Only HR_MANAGER, DIRECTOR can edit/resolve attendance sessions.
    # STORE_MANAGER is strictly forbidden from editing and will receive 403.
    user_roles = user.get("roles") or []
    if not any(r in user_roles for r in ('HR_MANAGER', 'DIRECTOR')):
        raise HTTPException(403, "Bạn không có quyền thao tác chức năng này.")

    confirms_absence = decision in ('CONFIRMED_ABSENT', 'INVALIDATED_PUNCHES_ABSENT')
    invalidates_punches = decision == 'INVALIDATED_PUNCHES_ABSENT'
    await db.execute(text('''
        SELECT employee_id FROM employees
        WHERE employee_id = (SELECT employee_id FROM attendances WHERE attendance_id = :session_id)
        FOR UPDATE
    '''), {"session_id": session_id})

    # Fetch session with lock
    row = (await db.execute(text('''
        SELECT a.attendance_id, a.employee_id, a.store_id, a.shift_id, a.work_date,
               a.check_in_time, a.check_out_time, a.actual_work_hours, a.late_minutes,
               a.early_minutes, a.overtime_hours, a.status, a.notes, a.attendance_context,
               COALESCE(a.attendance_context->>'schedule_status','LEGACY_UNKNOWN') AS schedule_status,
               sh.shift_name, sh.start_time AS scheduled_start, sh.end_time AS scheduled_end, sh.work_hours AS scheduled_hours,
               sh.break_minutes AS break_minutes,
               s.store_name AS attendance_store_name
        FROM attendances a
        LEFT JOIN work_shifts sh USING(shift_id)
        LEFT JOIN stores s ON a.store_id=s.store_id
        WHERE a.attendance_id = :session_id
        FOR UPDATE OF a
    '''), {"session_id": session_id})).mappings().one_or_none()

    if not row:
        raise HTTPException(404, "Không tìm thấy phiên chấm công.")

    session_dict = dict(row)

    if decision == 'CONFIRMED_RAW_WORK' and (
        not session_dict.get('check_in_time')
        or not session_dict.get('check_out_time')
        or float(session_dict.get('actual_work_hours') or 0) <= 0
    ):
        raise HTTPException(400, "Chỉ xác nhận công thực tế cho phiên đã có check-in, check-out và giờ công lớn hơn 0.")

    if decision == 'CONFIRMED_RAW_WORK' and in_shift_hours(session_dict) is None:
        raise HTTPException(409, "Kh\u00f4ng th\u1ec3 x\u00e1c nh\u1eadn gi\u1edd c\u00f4ng khi thi\u1ebfu khung ca c\u1ed1 \u0111\u1ecbnh. Vui l\u00f2ng g\u00e1n/kh\u00f4i ph\u1ee5c ca l\u00e0m vi\u1ec7c tr\u01b0\u1edbc.")

    # Optimistic Concurrency Check
    ctx = session_dict.get("attendance_context") or {}
    if isinstance(ctx, str):
        try:
            ctx = json.loads(ctx)
        except Exception:
            ctx = {}

    current_hr_review = ctx.get("hr_review") or {}
    current_version = current_hr_review.get("version", 0)

    if body.version is not None and body.version != current_version:
        raise HTTPException(409, "Phiên chấm công đã được cập nhật bởi một người dùng khác. Vui lòng tải lại trang.")

    if confirms_absence:
        has_punches = bool(session_dict['check_in_time'] or session_dict['check_out_time'])
        if has_punches and not invalidates_punches:
            raise HTTPException(409, 'Phiên đã có giờ chấm công. Vui lòng đối soát giờ vào hoặc giờ ra.')
        if invalidates_punches and not has_punches:
            raise HTTPException(409, 'Phiên không còn giờ chấm công cần loại. Vui lòng tải lại để kiểm tra.')

        absence_params = {
            'eid': session_dict['employee_id'], 'day': session_dict['work_date'],
            'store': session_dict['store_id'], 'shift': session_dict['shift_id'], 'session_id': session_id,
            'planned_id': str((ctx.get('planned') or {}).get('schedule_id') or ''),
        }
        schedule = (await db.execute(text('''
            SELECT ws.schedule_id, ws.shift_id, ws.store_id, ws.starts_at, ws.ends_at, sh.start_time, sh.end_time
            FROM work_schedules ws JOIN work_shifts sh USING (shift_id)
            WHERE ws.employee_id = :eid AND ws.work_date = :day AND ws.cancelled_at IS NULL
                AND (ws.schedule_id::text = :planned_id OR
                    (:planned_id = '' AND ws.store_id = :store AND ws.shift_id = :shift))
        '''), absence_params)).mappings().one_or_none()
        if not schedule:
            raise HTTPException(409, 'Phiên này chưa khớp một ca được xếp trong ngày.')
        shift_end = schedule['ends_at'] if schedule['starts_at'] and schedule['ends_at'] else interval(
            session_dict['work_date'], schedule['start_time'], schedule['end_time']
        )[1]
        now = local_now()
        if session_dict['work_date'] > now.date() or shift_end > now:
            raise HTTPException(409, 'Chỉ có thể xác nhận vắng sau khi ca đã kết thúc.')
        absence_params.update(store=schedule['store_id'], shift=schedule['shift_id'], planned_id=str(schedule['schedule_id']))
        conflict = (await db.execute(text('''
            SELECT EXISTS (
                SELECT 1 FROM leave_requests
                WHERE employee_id = :eid AND status = 'HR_APPROVED' AND :day BETWEEN start_date AND end_date
            ) OR EXISTS (
                SELECT 1 FROM attendances
                WHERE employee_id = :eid AND work_date = :day
                    AND ((store_id = :store AND shift_id = :shift)
                        OR attendance_context->'planned'->>'schedule_id' = :planned_id)
                    AND attendance_id != :session_id
                    AND (check_in_time IS NOT NULL OR check_out_time IS NOT NULL OR status = 'ABSENT')
            )
        '''), absence_params)).scalar_one()
        if conflict:
            raise HTTPException(409, 'Đã có phép được duyệt hoặc bản ghi chấm công khác cho ca này.')
        ctx['planned'] = {**(ctx.get('planned') or {}), 'schedule_id': schedule['schedule_id']}
        ctx['schedule_status'] = 'MATCHED'
        previous_actual_shift = ctx.pop('actual', None)

    tolerance_minutes, _ = await get_late_policy_settings(db)

    old_values = {
        "shift_id": session_dict["shift_id"],
        "store_id": session_dict["store_id"],
        "check_in_time": session_dict.get("check_in_time"),
        "check_out_time": session_dict.get("check_out_time"),
        "late_minutes": session_dict["late_minutes"],
        "early_minutes": session_dict["early_minutes"],
        "actual_work_hours": float(session_dict["actual_work_hours"] or 0),
        "overtime_hours": float(session_dict.get("overtime_hours") or 0),
        "status": session_dict["status"],
        "hr_review": current_hr_review
    }
    if confirms_absence and previous_actual_shift:
        old_values["actual_shift"] = previous_actual_shift

    if session_dict.get("work_date"):
        await _ensure_period_editable_and_flag_draft_payroll(
            db, int(session_dict["employee_id"]), session_dict["work_date"]
        )

    new_shift_id = schedule["shift_id"] if confirms_absence else session_dict["shift_id"]
    new_late_minutes = session_dict["late_minutes"]
    new_early_minutes = session_dict["early_minutes"]
    closed_check_out_iso: str | None = None
    adjusted_check_in_iso: str | None = None
    adjusted_check_out_iso: str | None = None
    ver_source_clean: str | None = None
    evidence_ref_clean: str | None = (body.evidence_ref or "").strip() or None

    if body.verification_source:
        cand_src = body.verification_source.strip().upper()
        if cand_src not in VERIFICATION_SOURCE_LABELS:
            raise HTTPException(
                400,
                f"Nguồn xác nhận không hợp lệ. Phải thuộc: {', '.join(VERIFICATION_SOURCE_LABELS.keys())}",
            )
        ver_source_clean = cand_src

    if invalidates_punches and (len(reason) < 5 or not ver_source_clean or not evidence_ref_clean):
        raise HTTPException(400, 'Nhập lý do ít nhất 5 ký tự, nguồn xác nhận và tham chiếu minh chứng.')

    if decision == 'TIME_ADJUSTED':
        if len(reason) < 5:
            raise HTTPException(400, "Lý do điều chỉnh giờ thực tế phải có ít nhất 5 ký tự.")
        if not ver_source_clean:
            raise HTTPException(400, "Vui lòng chọn nguồn xác nhận / bằng chứng khi điều chỉnh giờ vào/ra thực tế.")
        if not body.adjusted_check_out_time:
            raise HTTPException(400, "Vui lòng nhập giờ ra thực tế cần điều chỉnh.")

        w_date = session_dict.get("work_date")
        if not w_date:
            raise HTTPException(400, "Phiên chấm công thiếu ngày làm việc.")

        raw_in_source = body.adjusted_check_in_time or session_dict.get("check_in_time")
        if not raw_in_source:
            raise HTTPException(400, "Vui lòng nhập giờ vào thực tế cần điều chỉnh.")

        # Cho phép gán lại ca nếu HR chọn kèm new_shift_id hợp lệ, ngược lại dùng khung ca hiệu lực hiện tại
        if body.new_shift_id and body.new_shift_id != session_dict["shift_id"]:
            target_sh = (
                await db.execute(
                    text(
                        """
                        SELECT shift_id, shift_name, start_time, end_time, work_hours,
                               COALESCE(break_minutes, 0) AS break_minutes
                        FROM work_shifts WHERE shift_id = :sid
                        """
                    ),
                    {"sid": body.new_shift_id},
                )
            ).mappings().one_or_none()
            if not target_sh:
                raise HTTPException(400, "Ca làm việc mới không tồn tại.")
            new_shift_id = target_sh["shift_id"]
            eff_start = target_sh["start_time"]
            eff_end = target_sh["end_time"]
            eff_hours = float(target_sh["work_hours"]) if target_sh.get("work_hours") is not None else None
            eff_break = int(target_sh["break_minutes"] or 0)
            eff_shift_name = target_sh["shift_name"]
        else:
            eff_start, eff_end, eff_hours, eff_break = _effective_shift_values(session_dict)
            eff_shift_name = (ctx.get("actual") or {}).get("shift_name") or session_dict.get("shift_name")

        if eff_start is None or eff_end is None:
            raise HTTPException(
                409,
                "Không thể điều chỉnh giờ khi phiên thiếu khung ca cố định. Vui lòng chọn ca làm việc hợp lệ.",
            )

        adj_in_dt, adj_out_dt = _validate_and_resolve_in_out_datetimes(
            w_date, raw_in_source, body.adjusted_check_out_time
        )
        await _check_no_session_overlap(
            db,
            int(session_dict["employee_id"]),
            w_date,
            adj_in_dt,
            adj_out_dt,
            exclude_attendance_id=session_id,
        )

        adj_actual_h, new_late_minutes, new_early_minutes, adj_ot_h, adj_status = _compute_technical_session_fields(
            adj_in_dt,
            adj_out_dt,
            w_date,
            eff_start,
            eff_end,
            eff_hours,
            tolerance_minutes,
        )
        adjusted_check_in_iso = adj_in_dt.isoformat()
        adjusted_check_out_iso = adj_out_dt.isoformat()

        # Luôn đồng bộ snapshot actual theo ca hiệu lực (kể cả khi phiên từng SHIFT_REASSIGNED trước đó)
        # để SQL fn_attendance_payable_hours và Python đọc cùng một khung ca tuyệt đối.
        ctx["actual"] = {
            "shift_id": new_shift_id,
            "shift_name": eff_shift_name,
            "start_time": eff_start.isoformat(),
            "end_time": eff_end.isoformat(),
            "work_hours": eff_hours,
            "break_minutes": eff_break,
        }

        await db.execute(
            text(
                """
                UPDATE attendances
                SET shift_id = :sid,
                    check_in_time = :cin,
                    check_out_time = :cout,
                    actual_work_hours = :actual_h,
                    late_minutes = :late_m,
                    early_minutes = :early_m,
                    overtime_hours = :ot_h,
                    status = :st,
                    updated_at = NOW()
                WHERE attendance_id = :session_id
                """
            ),
            {
                "sid": new_shift_id,
                "cin": adj_in_dt,
                "cout": adj_out_dt,
                "actual_h": adj_actual_h,
                "late_m": new_late_minutes,
                "early_m": new_early_minutes,
                "ot_h": adj_ot_h,
                "st": adj_status,
                "session_id": session_id,
            },
        )

    if decision == 'CLOSED_AT_SHIFT_END':
        if not session_dict.get("check_in_time"):
            raise HTTPException(400, "Phiên chấm công chưa có thời gian check-in, không thể chốt giờ ra cuối ca.")

        already_closed_at_shift_end = current_hr_review.get("review_decision") == "CLOSED_AT_SHIFT_END"
        if session_dict.get("check_out_time") is not None and not already_closed_at_shift_end:
            raise HTTPException(
                400,
                "Quyết định 'Chốt giờ ra cuối ca' chỉ áp dụng cho phiên chưa check-out (OPEN_SESSION).",
            )

        window = _shift_window(session_dict)
        if window is None:
            raise HTTPException(
                409,
                "Không thể chốt giờ ra cuối ca khi thiếu khung ca cố định. Vui lòng điều chỉnh/gán ca trước.",
            )

        shift_start_dt, shift_end_dt, eff_shift_hours, eff_break_minutes = window
        now_vn = local_now()
        if shift_end_dt > now_vn:
            raise HTTPException(
                409,
                "Ca làm việc chưa kết thúc, không thể chốt giờ ra cuối ca ở tương lai.",
            )

        local_in = _as_vietnam_datetime(session_dict["check_in_time"])
        if local_in >= shift_end_dt:
            raise HTTPException(
                409,
                "Giờ check-in diễn ra sau giờ kết thúc ca, không thể chốt giờ ra bằng cuối ca. Vui lòng chọn Loại trừ phiên hoặc Điều chỉnh ca.",
            )

        elapsed_hours = max(0.0, (shift_end_dt - local_in).total_seconds()) / 3600.0
        resolved_actual_hours = round(min(elapsed_hours, MAX_SESSION_HOURS), 2)
        if new_late_minutes is None:
            new_late_minutes = max(0, ceil((local_in - shift_start_dt).total_seconds() / 60))
        new_early_minutes = 0
        resolved_status = "LATE" if int(new_late_minutes or 0) > tolerance_minutes else "NORMAL"
        closed_check_out_iso = shift_end_dt.isoformat()

        # Nếu phiên trước đó đã được HR đổi ca (SHIFT_REASSIGNED), đồng bộ snapshot actual
        # để SQL fn_attendance_payable_hours và Python đọc cùng một khung ca.
        if (
            current_hr_review.get("review_decision") == "SHIFT_REASSIGNED"
            or (
                current_hr_review.get("old_shift_id") is not None
                and current_hr_review.get("new_shift_id") is not None
                and current_hr_review.get("old_shift_id") != current_hr_review.get("new_shift_id")
            )
        ):
            ctx["actual"] = {
                "shift_id": session_dict["shift_id"],
                "shift_name": session_dict.get("shift_name"),
                "start_time": shift_start_dt.timetz().replace(tzinfo=None).isoformat(),
                "end_time": shift_end_dt.timetz().replace(tzinfo=None).isoformat(),
                "work_hours": float(eff_shift_hours) if eff_shift_hours is not None else None,
                "break_minutes": int(eff_break_minutes or 0),
            }

        await db.execute(text('''
            UPDATE attendances
            SET check_out_time = :cout,
                actual_work_hours = :actual_h,
                late_minutes = :late_m,
                early_minutes = 0,
                overtime_hours = 0,
                status = :st,
                updated_at = NOW()
            WHERE attendance_id = :session_id
        '''), {
            "cout": shift_end_dt,
            "actual_h": resolved_actual_hours,
            "late_m": int(new_late_minutes or 0),
            "st": resolved_status,
            "session_id": session_id,
        })

    if decision == 'SHIFT_REASSIGNED':
        # Validate new shift exists
        target_shift = (await db.execute(text('''
            SELECT shift_id, shift_code, shift_name, start_time, end_time, work_hours
            FROM work_shifts
            WHERE shift_id = :shift_id
        '''), {"shift_id": body.new_shift_id})).mappings().one_or_none()

        if not target_shift:
            raise HTTPException(400, "Ca làm việc mới không tồn tại.")

        new_shift_id = target_shift["shift_id"]
        sh_start = target_shift["start_time"]
        sh_end = target_shift["end_time"]
        c_in = session_dict.get("check_in_time")
        c_out = session_dict.get("check_out_time")
        w_date = session_dict.get("work_date")

        # Match check-in rounding, treat naive PostgreSQL timestamps as Vietnam
        # local wall time, and move an overnight shift end to the next day.
        if w_date and sh_start and sh_end and (c_in or c_out):
            calculated_late, calculated_early = _shift_deviation_minutes(
                c_in, c_out, w_date, sh_start, sh_end)
            if c_in:
                new_late_minutes = calculated_late
            if c_out:
                new_early_minutes = calculated_early

        # Update attendances table with new shift and recalculated metrics
        await db.execute(text('''
            UPDATE attendances
            SET shift_id = :new_shift_id,
                late_minutes = :late_m,
                early_minutes = :early_m,
                updated_at = NOW()
            WHERE attendance_id = :session_id
        '''), {
            "new_shift_id": new_shift_id,
            "late_m": new_late_minutes,
            "early_m": new_early_minutes,
            "session_id": session_id
        })

        # Sync work_schedules if exists for this employee and date
        await db.execute(text('''
            UPDATE work_schedules
            SET shift_id = :new_shift_id
            WHERE employee_id = :emp_id AND work_date = :wdate
        '''), {
            "new_shift_id": new_shift_id,
            "emp_id": session_dict["employee_id"],
            "wdate": session_dict["work_date"]
        })

    new_version = current_version + 1
    reviewer_id = user.get("user_id") or user.get("sub")
    reviewer_name = user.get("full_name") or user.get("username") or "HR Manager"
    now_iso = datetime.now(timezone.utc).isoformat()

    new_hr_review = {
        "review_status": "NEEDS_MORE_INFO" if decision == "NEEDS_MORE_INFO" else "RESOLVED",
        "review_decision": decision,
        "reason": reason,
        "reviewed_by_id": reviewer_id,
        "reviewed_by_name": reviewer_name,
        "reviewed_at": now_iso,
        "old_shift_id": session_dict["shift_id"],
        "new_shift_id": new_shift_id,
        "version": new_version
    }
    if decision == 'CONFIRMED_RAW_WORK':
        # Lưu giờ được tính (chỉ phần trong khung ca) vào attendance_context.hr_review;
        # sp_generate_monthly_payroll đọc đúng số này nên bảng lương khớp bảng công.
        new_hr_review.update(raw_work_credit(session_dict))
    elif decision == 'CLOSED_AT_SHIFT_END' and closed_check_out_iso:
        new_hr_review["closed_check_out_time"] = closed_check_out_iso
    elif decision == 'TIME_ADJUSTED' or confirms_absence:
        # Bảo toàn mốc máy chấm gốc ban đầu qua nhiều lần chỉnh sửa
        orig_in = current_hr_review.get("original_check_in_time")
        if orig_in is None and session_dict.get("check_in_time") is not None:
            orig_in = _as_vietnam_datetime(session_dict["check_in_time"]).isoformat()
        orig_out = current_hr_review.get("original_check_out_time")
        if "original_check_out_time" not in current_hr_review:
            orig_out = (
                _as_vietnam_datetime(session_dict["check_out_time"]).isoformat()
                if session_dict.get("check_out_time") is not None
                else None
            )
        new_hr_review["original_check_in_time"] = orig_in
        new_hr_review["original_check_out_time"] = orig_out
        if decision == 'TIME_ADJUSTED':
            new_hr_review["adjusted_check_in_time"] = adjusted_check_in_iso
            new_hr_review["adjusted_check_out_time"] = adjusted_check_out_iso

    if ver_source_clean:
        new_hr_review["verification_source"] = ver_source_clean
        new_hr_review["verification_source_label"] = VERIFICATION_SOURCE_LABELS[ver_source_clean]
    if evidence_ref_clean:
        new_hr_review["evidence_ref"] = evidence_ref_clean

    audit_entry = {
        "version": new_version,
        "action": "ATTENDANCE_SESSION_RESOLVE",
        "decision": decision,
        "reason": reason,
        "user_id": reviewer_id,
        "user_name": reviewer_name,
        "timestamp": now_iso,
        "old_shift_id": session_dict["shift_id"],
        "new_shift_id": new_shift_id
    }
    if closed_check_out_iso:
        audit_entry["closed_check_out_time"] = closed_check_out_iso
    if adjusted_check_in_iso or adjusted_check_out_iso or invalidates_punches:
        audit_entry["previous_check_in_time"] = (
            _as_vietnam_datetime(session_dict["check_in_time"]).isoformat()
            if session_dict.get("check_in_time")
            else None
        )
        audit_entry["previous_check_out_time"] = (
            _as_vietnam_datetime(session_dict["check_out_time"]).isoformat()
            if session_dict.get("check_out_time")
            else None
        )
        audit_entry["adjusted_check_in_time"] = adjusted_check_in_iso
        audit_entry["adjusted_check_out_time"] = adjusted_check_out_iso
    if ver_source_clean:
        audit_entry["verification_source"] = ver_source_clean
        audit_entry["verification_source_label"] = VERIFICATION_SOURCE_LABELS[ver_source_clean]
    if evidence_ref_clean:
        audit_entry["evidence_ref"] = evidence_ref_clean

    audit_history = ctx.get("audit_history") or []
    audit_history.append(audit_entry)
    ctx["hr_review"] = new_hr_review
    ctx["audit_history"] = audit_history

    if confirms_absence:
        await db.execute(text('''
            UPDATE attendances
            SET status = 'ABSENT', check_in_time = NULL, check_out_time = NULL,
                shift_id = :shift_id, store_id = :store_id,
                actual_work_hours = 0, overtime_hours = 0,
                late_minutes = 0, early_minutes = 0
            WHERE attendance_id = :session_id
        '''), {"session_id": session_id, "shift_id": new_shift_id, "store_id": schedule["store_id"]})

    await db.execute(text('''
        UPDATE attendances
        SET attendance_context = CAST(:ctx AS jsonb),
            updated_at = NOW()
        WHERE attendance_id = :session_id
    '''), {
        "ctx": json.dumps(ctx),
        "session_id": session_id
    })

    # Write audit log to audit_logs table
    await db.execute(text('''
        INSERT INTO audit_logs (user_id, action, entity_name, entity_id, old_values, new_values, created_at, ip_address)
        VALUES (:user_id, 'ATTENDANCE_SESSION_RESOLVE', 'attendances', :entity_id, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb), NOW(), :client_ip)
    ''').bindparams(client_ip=client_ip_var.get()), {
        "user_id": reviewer_id if isinstance(reviewer_id, int) else None,
        "entity_id": str(session_id),
        "old_vals": json.dumps(old_values, default=str),
        "new_vals": json.dumps(new_hr_review, default=str)
    })

    if commit:
        await db.commit()

    # Re-fetch session to return updated state
    updated_row = (await db.execute(text('''
        SELECT a.attendance_id, a.employee_id, a.store_id, a.shift_id, a.work_date,
               a.check_in_time, a.check_out_time, a.actual_work_hours, a.late_minutes,
               a.early_minutes, a.overtime_hours, a.status, a.notes, a.attendance_context,
               COALESCE(a.attendance_context->>'schedule_status','LEGACY_UNKNOWN') AS schedule_status,
               sh.shift_name, sh.start_time AS scheduled_start, sh.end_time AS scheduled_end, sh.work_hours AS scheduled_hours,
               sh.break_minutes AS break_minutes,
               s.store_name AS attendance_store_name
        FROM attendances a
        LEFT JOIN work_shifts sh USING(shift_id)
        LEFT JOIN stores s ON a.store_id=s.store_id
        WHERE a.attendance_id = :session_id
    '''), {"session_id": session_id})).mappings().one()

    tolerance_minutes, _ = await get_late_policy_settings(db)
    updated_dict = enrich_session_record(dict(updated_row), tolerance_minutes)

    return {
        "success": True,
        "message": f"Xử lý phiên thành công với quyết định: {decision}",
        "updated_session": updated_dict
    }
