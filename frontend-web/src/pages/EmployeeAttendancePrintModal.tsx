import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useCompanyProfile } from '../hooks/useCompanyProfile'
import { Printer, X, CheckCircle2, AlertTriangle } from 'lucide-react'
import {
  formatDate,
  formatTime,
  formatDurationMinutes,
  formatCurrency,
  formatQualityFlag,
  formatQualityStatus,
} from '../utils/formatters'
import './AttendancePrint.css'

interface EmployeeAttendancePrintModalProps {
  employee: any
  period: string
  standardWorkingDays?: number
  lateToleranceMinutes?: number
  latePenaltyAmount?: number
  onClose: () => void
}

function getDayOfWeek(dateStr: string): string {
  try {
    const d = new Date(dateStr)
    const day = d.getDay()
    if (day === 0) return 'CN'
    return `T${day + 1}`
  } catch {
    return '—'
  }
}

export function EmployeeAttendancePrintModal({
  employee,
  period,
  standardWorkingDays,
  lateToleranceMinutes,
  latePenaltyAmount,
  onClose,
}: EmployeeAttendancePrintModalProps) {
  const [checksum, setChecksum] = useState<string>('COMPUTING...')
  const company = useCompanyProfile()

  const appliedStandardDays = standardWorkingDays ?? employee.standard_working_days ?? 26
  const toleranceMinutes = lateToleranceMinutes ?? 15
  const penaltyPerViolation = latePenaltyAmount ?? 50000

  const isReconciled =
    (employee.needs_review_session_count || 0) === 0 &&
    (employee.attendance_quality_status === 'RECONCILED' || employee.statuses?.includes('RECONCILED'))
  const watermarkText = isReconciled ? 'BẢNG CÔNG CHÍNH THỨC' : 'DỰ THẢO - CHỜ HR RÀ SOÁT'

  // Phân loại phiên: Phiên hợp lệ (Bảng II) vs Phiên bất thường (Bảng III) vs Phiên loại trừ (Bảng IV) vs Nghỉ phép (Bảng V)
  const sessions = employee.sessions || []

  const getPayableHours = (session: any): number | null => {
    if (session.payable_hours == null) return null
    const n = Number(session.payable_hours)
    return Number.isFinite(n) ? Math.max(0, n) : null
  }

  const getReviewDecision = (session: any) =>
    String(
      session.review_decision ||
        session.hr_review?.review_decision ||
        session.hr_review?.decision ||
        session.attendance_context?.hr_review?.review_decision ||
        session.attendance_context?.hr_review?.decision ||
        ''
    )
      .trim()
      .toUpperCase()
  const isExcludedSession = (session: any) =>
    session.is_excluded === true || getReviewDecision(session) === 'EXCLUDED_INVALID'
  const isHeldSession = (session: any) =>
    session.payroll_hold === true || getReviewDecision(session) === 'NEEDS_MORE_INFO'
  const isLeaveSession = (session: any) =>
    !session.check_in_time && (
      ['ANNUAL_LEAVE', 'UNPAID_LEAVE', 'PAID_LEAVE', 'SICK_LEAVE', 'MATERNITY_LEAVE'].includes(session.status) ||
      Boolean(session.notes?.includes('Đơn nghỉ phép'))
    )
  const isOpenSession = (session: any) =>
    Boolean(session.check_in_time) && !session.check_out_time

  const isConfirmedAsRawWork = (session: any) =>
    getReviewDecision(session) === 'CONFIRMED_RAW_WORK'

  const HR_RESOLVED_DECISIONS = new Set([
    'CLOSED_AT_SHIFT_END',
    'TIME_ADJUSTED',
    'MANUAL_SUPPLEMENT',
    'CONFIRMED_RAW_WORK',
    'CONFIRMED_LATE',
    'SHIFT_REASSIGNED',
    'EXCLUDED_INVALID',
  ])
  const isResolvedByHrSession = (session: any) =>
    isExcludedSession(session) || HR_RESOLVED_DECISIONS.has(getReviewDecision(session))

  const getHrDecisionLabel = (session: any): string => {
    switch (getReviewDecision(session)) {
      case 'CLOSED_AT_SHIFT_END':
        return 'Chốt giờ ra cuối ca'
      case 'TIME_ADJUSTED':
        return 'Điều chỉnh giờ vào/ra'
      case 'MANUAL_SUPPLEMENT':
        return 'HR bổ sung chấm công'
      case 'CONFIRMED_RAW_WORK':
        return 'Xác nhận công thực tế'
      case 'CONFIRMED_LATE':
        return 'Xác nhận đi trễ'
      case 'SHIFT_REASSIGNED':
        return 'Điều chỉnh phân ca'
      case 'EXCLUDED_INVALID':
        return 'Loại trừ phiên'
      default:
        return isExcludedSession(session) ? 'Loại trừ phiên' : 'HR đã xử lý'
    }
  }

  const excludedSessions = sessions.filter(isExcludedSession)
  const resolvedHrSessions = sessions.filter(isResolvedByHrSession)
  const leaveSessions = sessions.filter(isLeaveSession)

  // Phiên bất thường: phiên bị tạm giữ (hold/chờ giải trình) hoặc phiên mở chưa checkout
  const anomalySessions = sessions.filter(
    (s: any) =>
      !isExcludedSession(s) &&
      !isLeaveSession(s) &&
      (isHeldSession(s) || isOpenSession(s))
  )

  // Phiên làm việc thực tế hợp lệ: đã đóng (check-in & check-out), không bị loại trừ, không bị hold, không phải dòng nghỉ phép
  const regularSessions = sessions.filter(
    (s: any) =>
      Boolean(s.check_in_time) &&
      Boolean(s.check_out_time) &&
      !isExcludedSession(s) &&
      !isHeldSession(s) &&
      !isLeaveSession(s)
  )

  // Đồng bộ quy tắc summarize_work_sessions & EmployeeAttendanceDetailModal:
  // chỉ đếm ngày có giờ công hợp lệ trong ca > 0
  const actualWorkDates = new Set(
    regularSessions
      .filter((session: any) => (getPayableHours(session) ?? 0) > 0)
      .map((session: any) => String(session.work_date || '').slice(0, 10))
      .filter(Boolean)
  )
  const actualWorkingDays = Array.isArray(employee.sessions)
    ? actualWorkDates.size
    : (employee.working_days ?? 0)

  // Theo dõi ngày công cho cột "Tính ngày trễ" (1 ngày nhiều phiên chỉ +1 ngày)
  const seenLateDates = new Set<string>()

  const totalLatePenalty =
    employee.late_penalty_amount ?? (employee.late_session_count ?? 0) * penaltyPerViolation

  const hasCompletePayableHours = regularSessions.every((s: any) => getPayableHours(s) !== null)
  const totalPayableHours = regularSessions.reduce((sum: number, s: any) => {
    return sum + (getPayableHours(s) ?? 0)
  }, 0)
  const summaryPayableHours =
    Array.isArray(employee.sessions) && hasCompletePayableHours
      ? totalPayableHours
      : Number(employee.actual_work_hours ?? 0)

  const totalPrintLateMinutes = regularSessions.reduce(
    (sum: number, s: any) => sum + (s.is_valid_late ? Number(s.late_minutes || 0) : 0),
    0
  )

  const totalPrintEarlyMinutes = regularSessions.reduce(
    (sum: number, s: any) => sum + (s.is_valid_early ? Number(s.early_minutes || 0) : 0),
    0
  )

  const totalPrintOtHours = regularSessions.reduce(
    (sum: number, s: any) => sum + (s.has_verified_ot ? Number(s.verified_ot_hours || 0) : 0),
    0
  )

  // Sinh mã Checksum SHA-256 thật bằng Web Crypto API
  useEffect(() => {
    const rawData = [
      employee.employee_code || `NV${employee.employee_id}`,
      period,
      (employee.scheduled_hours ?? 0).toFixed(2),
      summaryPayableHours.toFixed(2),
      employee.late_day_count ?? 0,
      employee.late_session_count ?? 0,
      employee.verified_late_minutes ?? 0,
      totalLatePenalty,
      employee.early_day_count ?? 0,
      (employee.verified_ot_hours ?? 0).toFixed(2),
      employee.needs_review_session_count ?? 0,
      actualWorkingDays,
      resolvedHrSessions
        .map((session: any) => `${session.attendance_id}:${getReviewDecision(session)}`)
        .sort()
        .join(','),
    ].join('|')

    if (window.crypto && window.crypto.subtle) {
      const msgBuffer = new TextEncoder().encode(rawData)
      window.crypto.subtle
        .digest('SHA-256', msgBuffer)
        .then(hashBuffer => {
          const hashArray = Array.from(new Uint8Array(hashBuffer))
          const hashHex = hashArray.map(b => b.toString(16).padStart(2, '0')).join('')
          setChecksum(hashHex.slice(0, 24).toUpperCase())
        })
        .catch(() => {
          setChecksum(`TZ-${employee.employee_id}-${period.replace('-', '')}-SECURE`)
        })
    } else {
      setChecksum(`TZ-${employee.employee_id}-${period.replace('-', '')}-SECURE`)
    }
  }, [employee, period, totalLatePenalty, summaryPayableHours, actualWorkingDays])

  // ESC để đóng modal
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  useEffect(() => {
    const printPageRule = document.createElement('style')
    printPageRule.dataset.printPage = 'attendance-a4-portrait'
    printPageRule.textContent = '@media print { @page { size: A4 portrait; margin: 12mm 14mm; } }'
    document.head.appendChild(printPageRule)
    return () => printPageRule.remove()
  }, [])

  const handlePrint = () => {
    window.print()
  }

  const [yearStr, monthStr] = period.split('-')

  return createPortal((
    <div className="attendance-print-overlay print-active-overlay" onClick={onClose}>
      <div className="attendance-print-actions-bar no-print" onClick={e => e.stopPropagation()}>
        <div className="attendance-print-actions-left">
          <strong style={{ fontSize: '13px', color: 'var(--text-primary)' }}>
            Xem trước Bảng xác nhận chấm công · {employee.employee_name} ({period})
          </strong>
          <span
            style={{
              fontSize: '11px',
              padding: '2px 8px',
              borderRadius: 4,
              fontWeight: 600,
              background: isReconciled ? 'var(--status-success-bg, #ecfdf5)' : 'var(--status-warning-bg, #fffbeb)',
              color: isReconciled ? 'var(--status-success, #059669)' : 'var(--status-warning, #b45309)',
              border: `1px solid ${isReconciled ? 'var(--status-success-border, #a7f3d0)' : 'var(--status-warning-border, #fde68a)'}`,
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
            }}
          >
            {isReconciled ? (
              <>
                <CheckCircle2 size={13} />
                <span>Đã đối soát đạt chuẩn</span>
              </>
            ) : (
              <>
                <AlertTriangle size={13} />
                <span>Có phiên chờ rà soát</span>
              </>
            )}
          </span>
        </div>
        <div className="attendance-print-actions-right">
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={handlePrint}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
          >
            <Printer size={14} />
            <span>In ra giấy / Lưu PDF (A4)</span>
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={onClose}
            style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}
          >
            <X size={14} />
            <span>Đóng</span>
          </button>
        </div>
      </div>

      <div className="attendance-a4-sheet print-modal" onClick={e => e.stopPropagation()}>
        {/* Watermark kiểm soát trạng thái */}
        <div className={`print-watermark ${isReconciled ? 'is-official' : 'is-draft'}`}>
          {watermarkText}
        </div>

        {/* 1. Quốc hiệu & Tên cơ quan chuẩn Nghị định 30/2020/NĐ-CP */}
        <header className="print-header-grid">
          <div className="print-hdr-org">
            <div className="print-org-name">{company.name}</div>
            <div className="print-org-sub">{employee.store_name || 'HỆ THỐNG BÁN LẺ & VĂN PHÒNG'}</div>
            <div className="print-doc-number">
              Số: TS-{period.replace('-', '')}/{employee.employee_code || `NV${employee.employee_id}`}
            </div>
          </div>
          <div className="print-hdr-motto">
            <div className="print-motto-country">CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</div>
            <div className="print-motto-desc">Độc lập - Tự do - Hạnh phúc</div>
            <div className="print-motto-rule"></div>
            <div className="print-date-issued">
              Tp. Hồ Chí Minh, ngày {new Date().getDate()} tháng {new Date().getMonth() + 1} năm {new Date().getFullYear()}
            </div>
          </div>
        </header>

        {/* 2. Tiêu đề văn bản */}
        <div className="print-title-section">
          <h1 className="print-timesheet-title">BẢNG XÁC NHẬN CHẤM CÔNG VÀ GIỜ LÀM VIỆC</h1>
          <div className="print-timesheet-subtitle">
            Kỳ đối soát: Tháng {monthStr} năm {yearStr} · Quy định: Chuẩn {appliedStandardDays} ngày công · Ân hạn trễ: {toleranceMinutes} phút (0đ) · Phạt trễ quá hạn: {formatCurrency(penaltyPerViolation)}/lần
          </div>
        </div>

        {/* 3. Thông tin người lao động */}
        <section className="print-emp-info-grid">
          <div className="print-info-item">
            <span className="print-info-label">Họ và tên:</span>
            <span className="print-info-val">{employee.employee_name}</span>
          </div>
          <div className="print-info-item">
            <span className="print-info-label">Mã nhân viên:</span>
            <span className="print-info-val">{employee.employee_code || `NV${employee.employee_id}`}</span>
          </div>
          <div className="print-info-item">
            <span className="print-info-label">Phòng ban:</span>
            <span className="print-info-val">{employee.department_name || '—'}</span>
          </div>
          <div className="print-info-item">
            <span className="print-info-label">Cơ sở / Cửa hàng:</span>
            <span className="print-info-val">{employee.store_name || '—'}</span>
          </div>
        </section>

        {/* 4. Khung tổng hợp chỉ số chuẩn hóa HR */}
        <section className="print-kpi-summary-box">
          <div className="print-kpi-title">I. TỔNG HỢP CÔNG &amp; THỜI GIAN LÀM VIỆC TRONG THÁNG (CHUẨN HOÁ HR)</div>
          <div className="print-kpi-grid">
            <div className="print-kpi-cell">
              <div className="print-kpi-lbl">Giờ công trong ca / Phân ca</div>
              <div className="print-kpi-val">
                {hasCompletePayableHours ? `${summaryPayableHours.toFixed(2)}h` : '—'} / {Number(employee.scheduled_hours ?? 0).toFixed(2)}h
              </div>
              <div className="print-kpi-sub">
                {actualWorkingDays} / {appliedStandardDays} ngày công thực tế
              </div>
            </div>
            <div className="print-kpi-cell">
              <div className="print-kpi-lbl">Phép năm hưởng lương (AL)</div>
              <div className="print-kpi-val">{employee.paid_leave_days ?? 0} ngày</div>
            </div>
            <div className="print-kpi-cell">
              <div className="print-kpi-lbl">Nghỉ việc riêng K.lương (UL)</div>
              <div className="print-kpi-val">{employee.unpaid_leave_days ?? 0} ngày</div>
            </div>
            <div className="print-kpi-cell">
              <div className="print-kpi-lbl">OT đối soát hợp lệ (VERIFIED)</div>
              <div className="print-kpi-val highlight-ot">
                {employee.verified_ot_source_available === false || employee.verified_ot_hours == null
                  ? '—'
                  : `${Number(employee.verified_ot_hours).toFixed(2)} giờ`}
              </div>
            </div>

            <div className="print-kpi-cell">
              <div className="print-kpi-lbl">Số ngày đi trễ (&gt;{toleranceMinutes}p)</div>
              <div className={`print-kpi-val ${(employee.late_day_count ?? 0) > 0 ? 'highlight-alert' : ''}`}>
                {employee.late_day_count ?? 0} ngày ({employee.late_session_count ?? 0} lần phạt)
              </div>
              {(employee.grace_late_session_count ?? 0) > 0 && (
                <div className="print-kpi-sub">
                  Ân hạn ≤{toleranceMinutes}p: {employee.grace_late_session_count} lần ({employee.grace_late_minutes ?? 0}p · 0₫)
                </div>
              )}
            </div>
            <div className="print-kpi-cell">
              <div className="print-kpi-lbl">Tổng phút trễ &amp; Tiền phạt</div>
              <div className="print-kpi-val" style={{ color: totalLatePenalty > 0 ? '#b91c1c' : 'inherit' }}>
                {employee.verified_late_minutes ?? 0}p · Phạt: {formatCurrency(totalLatePenalty)}
              </div>
            </div>
            <div className="print-kpi-cell">
              <div className="print-kpi-lbl">Số ngày về sớm (Hợp lệ)</div>
              <div className={`print-kpi-val ${(employee.early_day_count ?? 0) > 0 ? 'highlight-late' : ''}`}>
                {employee.early_day_count ?? 0} ngày ({employee.verified_early_minutes ?? 0}p)
              </div>
              {(employee.early_session_count ?? 0) > 0 && (
                <div className="print-kpi-sub">{employee.early_session_count} lần về sớm</div>
              )}
            </div>
            <div className="print-kpi-cell">
              <div className="print-kpi-lbl">Phiên bất thường cần rà soát</div>
              <div className={`print-kpi-val ${(employee.needs_review_session_count ?? 0) > 0 ? 'highlight-alert' : ''}`}>
                {employee.needs_review_session_count ?? 0} phiên
              </div>
            </div>
          </div>
        </section>

        {/* 5. Bảng II: Nhật ký các phiên làm việc trong kỳ */}
        <div className="print-section-title">
          <span>
            II. NHẬT KÝ CÁC PHIÊN LÀM VIỆC TRONG KỲ ({regularSessions.length} phiên · {actualWorkingDays} ngày công thực tế)
          </span>
        </div>
        <div style={{ margin: '-3px 0 6px', color: '#475569', fontSize: '9px', lineHeight: 1.4 }}>
          Số phiên đếm từng bản ghi chấm công hợp lệ đã đóng; giờ công tính phần thời gian làm việc hợp lệ nằm trong khung ca cố định (đã trừ nghỉ giữa ca và giới hạn theo định mức ca); ngày công thực tế đếm ngày duy nhất có giờ công &gt; 0h.
        </div>
        <table className="print-table">
          <thead>
            <tr>
              <th style={{ width: '70px' }}>Ngày</th>
              <th style={{ width: '38px' }}>Thứ</th>
              <th>Ca kế hoạch</th>
              <th style={{ width: '90px' }}>Khung giờ ca</th>
              <th style={{ width: '65px' }}>Check-in</th>
              <th style={{ width: '65px' }}>Check-out</th>
              <th style={{ width: '64px' }}>Giờ công</th>
              <th style={{ width: '58px' }}>Trễ (p)</th>
              <th style={{ width: '58px' }}>Sớm (p)</th>
              <th style={{ width: '85px' }}>OT / Ngoài ca*</th>
              <th style={{ width: '125px' }}>Tính ngày trễ &amp; Phạt</th>
            </tr>
          </thead>
          <tbody>
            {regularSessions.length > 0 ? (
              regularSessions.map((s: any) => {
                const workDateStr = s.work_date ? String(s.work_date).slice(0, 10) : ''
                const scheduledTime = s.scheduled_start
                  ? `${s.scheduled_start.slice(0, 5)} - ${s.scheduled_end?.slice(0, 5) || '—'}`
                  : s.attendance_context?.actual?.start_time
                  ? `${s.attendance_context.actual.start_time.slice(0, 5)} - ${s.attendance_context.actual.end_time?.slice(0, 5) || '—'}`
                  : '—'
                const shiftLabel =
                  getReviewDecision(s) === 'SHIFT_REASSIGNED'
                    ? s.shift_name || s.attendance_context?.actual?.shift_name || 'Ca làm việc'
                    : s.attendance_context?.actual?.shift_name || s.shift_name || 'Ca làm việc'

                let lateDayText = <span style={{ color: '#94a3b8' }}>—</span>
                const rawWorkConfirmed = isConfirmedAsRawWork(s)
                const penaltyShortLabel = `${Math.round(penaltyPerViolation / 1000)}k`
                if (rawWorkConfirmed) {
                  lateDayText = (
                    <span title="HR xác nhận công thực tế, chưa kết luận vi phạm trễ hoặc tiền phạt">
                      Chưa kết luận từ phiên thô
                    </span>
                  )
                } else if (s.is_valid_late) {
                  if (!seenLateDates.has(workDateStr)) {
                    seenLateDates.add(workDateStr)
                    lateDayText = <span className="tag-print-late-day">+1 ngày trễ ({penaltyShortLabel})</span>
                  } else {
                    lateDayText = <span className="tag-print-late-sub">Trễ ca 2 (0d, {penaltyShortLabel})</span>
                  }
                } else if ((s.late_minutes ?? 0) > 0 && (s.late_minutes ?? 0) <= toleranceMinutes) {
                  lateDayText = <span style={{ color: '#059669', fontSize: '9px' }}>≤{toleranceMinutes}p (Miễn phạt)</span>
                }

                const outsideValue = Number(s.outside_schedule_hours ?? s.overtime_hours ?? 0)
                const outsideH = Number.isFinite(outsideValue) ? outsideValue.toFixed(2) : '—'
                const lateMinutes = Number(s.late_minutes ?? 0)
                const earlyMinutes = Number(s.early_minutes ?? 0)
                const payableHours = getPayableHours(s)
                const verifiedOtValue = Number(s.verified_ot_hours ?? 0)

                return (
                  <tr key={s.attendance_id}>
                    <td className="text-center">{formatDate(s.work_date)}</td>
                    <td className="text-center">{getDayOfWeek(s.work_date)}</td>
                    <td className="text-left">{shiftLabel}</td>
                    <td className="text-center">{scheduledTime}</td>
                    <td className="text-center">{formatTime(s.check_in_time)}</td>
                    <td className="text-center">{s.check_out_time ? formatTime(s.check_out_time) : '—'}</td>
                    <td className="text-center">
                      <strong>{payableHours !== null ? `${payableHours.toFixed(2)}h` : 'Chưa tính'}</strong>
                    </td>
                    <td className="text-center">
                      {rawWorkConfirmed && lateMinutes > 0 ? (
                        <span title="Số phút trễ đo thô; chưa được HR xác nhận là vi phạm" style={{ color: '#64748b' }}>
                          {lateMinutes}*
                        </span>
                      ) : s.is_valid_late ? (
                        <strong style={{ color: '#b91c1c' }}>{lateMinutes}</strong>
                      ) : lateMinutes > 0 && lateMinutes <= toleranceMinutes ? (
                        <span style={{ color: '#059669' }}>{lateMinutes}</span>
                      ) : (
                        rawWorkConfirmed ? '—' : '0'
                      )}
                    </td>
                    <td className="text-center">
                      {rawWorkConfirmed && earlyMinutes > 0 ? (
                        <span title="Số phút về sớm đo thô; chưa được HR xác nhận là vi phạm" style={{ color: '#64748b' }}>
                          {earlyMinutes}*
                        </span>
                      ) : s.is_valid_early ? (
                        <strong style={{ color: '#c2410c' }}>{earlyMinutes}</strong>
                      ) : earlyMinutes > 0 ? (
                        <span style={{ color: '#d97706' }}>{earlyMinutes}</span>
                      ) : (
                        rawWorkConfirmed ? '—' : '0'
                      )}
                    </td>
                    <td className="text-center">
                      {s.has_verified_ot && verifiedOtValue > 0 ? (
                        <div>
                          <span style={{ color: '#059669', fontWeight: 700 }} title={`Đơn OT #${s.ot_request_id} đã duyệt & đối soát`}>
                            ✓ {verifiedOtValue.toFixed(2)}h
                          </span>
                          {Number(outsideH) > verifiedOtValue && (
                            <div style={{ fontSize: '9px', color: '#64748b' }}>
                              (+{(Number(outsideH) - verifiedOtValue).toFixed(2)}h thô)
                            </div>
                          )}
                        </div>
                      ) : Number(outsideH) > 0 ? (
                        <span style={{ color: '#64748b' }}>{outsideH}h thô</span>
                      ) : (
                        '0h'
                      )}
                    </td>
                    <td className="text-center">{lateDayText}</td>
                  </tr>
                )
              })
            ) : (
              <tr>
                <td colSpan={11} className="text-center" style={{ padding: '12px', color: '#64748b' }}>
                  Chưa phát sinh phiên làm việc hợp lệ trong kỳ.
                </td>
              </tr>
            )}
          </tbody>
          <tfoot>
            <tr className="print-table-total-row">
              <td colSpan={6} style={{ textAlign: 'right', paddingRight: '8px', fontWeight: 700 }}>
                TỔNG GIỜ CÔNG:
              </td>
              <td className="text-center" style={{ fontWeight: 700 }}>
                {hasCompletePayableHours ? `${totalPayableHours.toFixed(2)}h` : '—'}
              </td>
              <td
                className="text-center"
                style={{ fontWeight: 700, color: totalPrintLateMinutes > 0 ? '#b91c1c' : '#64748b' }}
              >
                {totalPrintLateMinutes}
              </td>
              <td
                className="text-center"
                style={{ fontWeight: 700, color: totalPrintEarlyMinutes > 0 ? '#c2410c' : '#64748b' }}
              >
                {totalPrintEarlyMinutes}
              </td>
              <td
                className="text-center"
                style={{ fontWeight: 700, color: totalPrintOtHours > 0 ? '#059669' : '#64748b' }}
              >
                {totalPrintOtHours > 0 ? `${totalPrintOtHours.toFixed(2)}h` : '0h'}
              </td>
              <td className="text-center" style={{ fontWeight: 700 }}>
                {totalLatePenalty > 0 ? formatCurrency(totalLatePenalty) : '0₫'}
              </td>
            </tr>
          </tfoot>
        </table>

        {/* 6. Bảng III: Các phiên bất thường vẫn cần HR xác minh */}
        <div className="print-section-title">
          <span>
            III. PHIÊN BẤT THƯỜNG / CHƯA ĐƯỢC CÔNG NHẬN LÀ CÔNG HỢP LỆ ({anomalySessions.length} phiên)
          </span>
        </div>
        <table className="print-table print-table-anomaly">
          <thead>
            <tr>
              <th style={{ width: '70px' }}>Ngày</th>
              <th>Ca gán ban đầu</th>
              <th style={{ width: '70px' }}>Vào thực tế</th>
              <th style={{ width: '70px' }}>Ra thực tế</th>
              <th style={{ width: '90px' }}>Giờ công / Có mặt</th>
              <th style={{ width: '75px' }}>Trễ thô (p)</th>
              <th style={{ width: '75px' }}>Sớm thô (p)</th>
              <th style={{ width: '130px' }}>Cờ cảnh báo (Flags)</th>
              <th>Lý do loại trừ &amp; Hướng xử lý</th>
            </tr>
          </thead>
          <tbody>
            {anomalySessions.length > 0 ? (
              anomalySessions.map((s: any) => {
                const anomalyPayable = getPayableHours(s)
                return (
                  <tr key={s.attendance_id}>
                    <td className="text-center"><strong>{formatDate(s.work_date)}</strong></td>
                    <td className="text-left">{s.attendance_context?.actual?.shift_name || s.shift_name || 'Ca làm việc'}</td>
                    <td className="text-center">{formatTime(s.check_in_time)}</td>
                    <td className="text-center">{s.check_out_time ? formatTime(s.check_out_time) : 'Chưa ra'}</td>
                    <td className="text-center">
                      <div><strong>{anomalyPayable !== null ? `${anomalyPayable.toFixed(2)}h công` : 'Chưa tính'}</strong></div>
                      <div style={{ fontSize: '9px', color: '#64748b' }}>
                        {s.raw_duration_minutes ? `Có mặt: ${formatDurationMinutes(s.raw_duration_minutes)}` : 'Chưa checkout'}
                      </div>
                    </td>
                    <td className="text-center" style={{ color: '#b91c1c' }}><strong>{s.late_minutes ?? 0}p</strong></td>
                    <td className="text-center" style={{ color: '#c2410c' }}>{s.early_minutes ?? 0}p</td>
                    <td className="text-center">
                      <span style={{ fontSize: '9px', fontWeight: 600, color: '#92400e' }}>
                        {s.quality_flags?.map((f: string) => formatQualityFlag(f)).join(', ') ||
                          formatQualityStatus(s.session_quality_status)}
                      </span>
                    </td>
                    <td className="text-left" style={{ fontSize: '10px', color: '#475569' }}>
                      {isHeldSession(s)
                        ? (s.hr_review?.reason ? `Chờ giải trình: ${s.hr_review.reason}` : 'Phiên đang tạm giữ (HOLD) chờ HR và nhân viên giải trình.')
                        : s.session_quality_status === 'OPEN_SESSION' || !s.check_out_time
                        ? 'Phiên chưa check-out, chờ nhân sự giải trình thời gian ra thực tế.'
                        : s.session_quality_status === 'SHORT_SESSION'
                        ? 'Phiên kiểm thử ngắn ≤15p, lệch giờ ca. Chờ HR đối soát.'
                        : 'Thời lượng hoặc độ lệch vượt ngưỡng (>240p), chờ HR đối soát.'}
                    </td>
                  </tr>
                )
              })
            ) : (
              <tr>
                <td colSpan={9} className="text-center" style={{ padding: '8px', color: '#059669' }}>
                  ✓ Không có phiên bất thường nào trong kỳ công. Dữ liệu đối soát toàn vẹn.
                </td>
              </tr>
            )}
          </tbody>
        </table>

        {/* 7. Phụ lục các phiên đã được HR đối soát & xử lý */}
        <div className="print-section-title">
          <span>
            IV. PHỤ LỤC CÁC PHIÊN ĐÃ XỬ LÝ — NHẬT KÝ ĐỐI SOÁT HR ({resolvedHrSessions.length} phiên
            {excludedSessions.length > 0 ? ` · ${excludedSessions.length} loại trừ` : ''})
          </span>
        </div>
        <table className="print-table print-table-anomaly">
          <thead>
            <tr>
              <th style={{ width: '68px' }}>Ngày</th>
              <th>Ca / Phiên</th>
              <th style={{ width: '58px' }}>Check-in</th>
              <th style={{ width: '58px' }}>Check-out</th>
              <th style={{ width: '92px' }}>Giờ công ghi nhận</th>
              <th style={{ width: '115px' }}>Quyết định HR</th>
              <th style={{ width: '105px' }}>HR xử lý</th>
              <th>Căn cứ xác minh</th>
            </tr>
          </thead>
          <tbody>
            {resolvedHrSessions.length > 0 ? (
              resolvedHrSessions.map((session: any) => {
                const excluded = isExcludedSession(session)
                const payable = getPayableHours(session)
                const hrReview = session.hr_review || session.attendance_context?.hr_review
                const shiftLabel =
                  getReviewDecision(session) === 'SHIFT_REASSIGNED'
                    ? session.shift_name || session.attendance_context?.actual?.shift_name || 'Phiên chấm công'
                    : session.attendance_context?.actual?.shift_name || session.shift_name || 'Phiên chấm công'
                return (
                  <tr key={session.attendance_id}>
                    <td className="text-center">{formatDate(session.work_date)}</td>
                    <td className="text-left">
                      {shiftLabel} <span style={{ color: '#64748b', fontSize: '9.5px' }}>(#{session.attendance_id})</span>
                    </td>
                    <td className="text-center">{formatTime(session.check_in_time)}</td>
                    <td className="text-center">{session.check_out_time ? formatTime(session.check_out_time) : 'Chưa ra'}</td>
                    <td className="text-center">
                      {excluded ? (
                        <div>
                          <strong style={{ color: '#dc2626' }}>0.00h (Loại trừ)</strong>
                          {session.raw_duration_minutes ? (
                            <div style={{ fontSize: '9px', color: '#64748b' }}>
                              Thô: {formatDurationMinutes(session.raw_duration_minutes)}
                            </div>
                          ) : null}
                        </div>
                      ) : (
                        <strong style={{ color: '#059669' }}>
                          {payable !== null ? `${payable.toFixed(2)}h (Mục II)` : '—'}
                        </strong>
                      )}
                    </td>
                    <td className="text-center">
                      <strong style={{ color: excluded ? '#b91c1c' : '#0f172a' }}>
                        {getHrDecisionLabel(session)}
                      </strong>
                    </td>
                    <td className="text-left">
                      {hrReview?.reviewed_by_name || hrReview?.created_by_name || hrReview?.user_name || 'HR'}
                    </td>
                    <td className="text-left">
                      {hrReview?.verification_source_label ? (
                        <div style={{ fontSize: '9.5px', color: '#334155', marginBottom: '2px' }}>
                          <strong>[{hrReview.verification_source_label}]</strong>
                          {hrReview.evidence_ref ? ` (${hrReview.evidence_ref})` : ''}
                        </div>
                      ) : null}
                      <div>{hrReview?.reason || 'Không ghi nhận căn cứ'}</div>
                    </td>
                  </tr>
                )
              })
            ) : (
              <tr>
                <td colSpan={8} className="text-center" style={{ padding: '8px', color: '#64748b' }}>
                  Không có phiên nào phát sinh can thiệp đối soát của HR trong kỳ.
                </td>
              </tr>
            )}
          </tbody>
        </table>

        {/* 8. Danh mục nghỉ phép đã duyệt trong kỳ */}
        {leaveSessions.length > 0 && (
          <>
            <div className="print-section-title">
              <span>V. DANH MỤC NGHỈ PHÉP ĐÃ DUYỆT TRONG KỲ ({leaveSessions.length} ngày)</span>
            </div>
            <table className="print-table print-table-anomaly">
              <thead>
                <tr>
                  <th style={{ width: '80px' }}>Ngày nghỉ</th>
                  <th style={{ width: '50px' }}>Thứ</th>
                  <th style={{ width: '180px' }}>Loại phép</th>
                  <th style={{ width: '140px' }}>Chế độ hưởng lương</th>
                  <th>Căn cứ / Ghi chú đơn</th>
                </tr>
              </thead>
              <tbody>
                {leaveSessions.map((ls: any) => {
                  const isPaid = ls.status === 'ANNUAL_LEAVE' || ls.status === 'PAID_LEAVE'
                  const leaveTypeLabel =
                    ls.status === 'ANNUAL_LEAVE'
                      ? 'Nghỉ phép năm (AL)'
                      : ls.status === 'UNPAID_LEAVE'
                      ? 'Nghỉ việc riêng không lương (UL)'
                      : ls.status || 'Nghỉ phép'
                  return (
                    <tr key={ls.attendance_id}>
                      <td className="text-center"><strong>{formatDate(ls.work_date)}</strong></td>
                      <td className="text-center">{getDayOfWeek(ls.work_date)}</td>
                      <td className="text-left">{leaveTypeLabel}</td>
                      <td className="text-center">
                        <strong style={{ color: isPaid ? '#059669' : '#dc2626' }}>
                          {isPaid ? 'Hưởng nguyên lương' : 'Không hưởng lương'}
                        </strong>
                      </td>
                      <td className="text-left" style={{ fontSize: '10px', color: '#475569' }}>
                        {ls.notes || 'Đơn nghỉ phép đã được phê duyệt hợp lệ'}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </>
        )}

        {/* 8. Chú thích đối soát & Cam kết */}
        <div className="print-footnote">
          <strong>Ghi chú bắt buộc:</strong>
          <br />
          - <strong>Giờ công trong ca:</strong> Tính phần thời gian làm việc hợp lệ nằm trong khung ca cố định (đã trừ giờ nghỉ giữa ca theo cấu hình và giới hạn tối đa theo định mức giờ ca); thời gian trước hoặc sau khung ca không cộng bù vào giờ công thường.
          <br />
          - (*) <strong>OT / Ngoài ca:</strong> Ký hiệu (✓) thể hiện giờ OT đã có đơn duyệt và mã đối soát hợp lệ liên kết schema (VERIFIED). Giờ ngoài ca không có ký hiệu (✓) là giờ làm thực tế ngoài ca chưa duyệt đơn OT. Chỉ số{' '}
          <strong>OT đối soát (VERIFIED)</strong> trên Khung tổng hợp là căn cứ tính phụ cấp/lương làm thêm giờ sau khi
          được HR phê duyệt theo quy trình đối soát OT.
          <br />
          - <strong>Xác nhận công loại trừ thô:</strong> HR xác nhận giờ công thực tế trong khung ca, không đồng nghĩa xác nhận trễ/sớm hợp lệ hoặc đơn OT được duyệt.
          Số phút có dấu (*) ở phiên này là số đo thô, không phải kết luận vi phạm.
          <br />
          - <strong>Phụ lục IV (Nhật ký đối soát HR):</strong> Lưu dấu vết kiểm toán toàn bộ các phiên đã được HR xử lý hoặc tạo bổ sung (Bổ sung chấm công, Điều chỉnh giờ vào/ra, Chốt giờ ra cuối ca, Điều chỉnh phân ca, Xác nhận công thực tế, Xác nhận đi trễ, Loại trừ phiên) kèm nguồn xác nhận minh bạch. Các phiên hợp lệ sau xử lý đã được cộng vào ngày công và giờ công tại Mục II; riêng phiên bị &quot;Loại trừ phiên&quot; không tính công.
          <br />
          - <strong>Chính sách ân hạn &amp; Xử lý vi phạm:</strong> Thời gian trễ cho phép tối đa {toleranceMinutes} phút đầu ca (không trừ tiền).
          Mỗi lần trễ vượt quá {toleranceMinutes} phút bị phạt {formatCurrency(penaltyPerViolation)}/lần theo quy chế công ty TechZone.
          <br />
          - <strong>Cam kết xác nhận:</strong> Người lao động có trách nhiệm kiểm tra toàn bộ mốc thời gian và phản hồi cho HR
          trong vòng 48 giờ kể từ ngày ban hành. Sau thời hạn này, bảng công được coi là chính thức chốt để lập phiếu lương.
        </div>

        {/* 9. Chữ ký 3 bên theo chuẩn Nghị định 30/2020/NĐ-CP */}
        <footer className="print-signatures-grid">
          <div className="print-sig-col">
            <div className="print-sig-title">NGƯỜI LAO ĐỘNG</div>
            <div className="print-sig-note">(Ký và ghi rõ họ tên)</div>
            <div className="print-sig-space"></div>
            <div className="print-sig-name">{employee.employee_name}</div>
          </div>
          <div className="print-sig-col">
            <div className="print-sig-title">QUẢN LÝ CƠ SỞ / TRỰC TIẾP</div>
            <div className="print-sig-note">(Cửa hàng trưởng / Trưởng phòng)</div>
            <div className="print-sig-space"></div>
            <div className="print-sig-name">Xác nhận thực tế làm việc</div>
          </div>
          <div className="print-sig-col">
            <div className="print-sig-title">TRƯỞNG PHÒNG NHÂN SỰ</div>
            <div className="print-sig-note">(Ký duyệt đối soát kỳ công)</div>
            <div className="print-sig-space"></div>
            <div className="print-sig-name">Bộ phận Nhân sự TechZone</div>
          </div>
        </footer>

        {/* 10. Checksum bảo mật tính toàn vẹn */}
        <div className="print-checksum-bar">
          <div>
            Mã kiểm tra tính toàn vẹn (SHA-256 Checksum):{' '}
            <span className="print-checksum-val">{checksum}</span>
          </div>
          <div>Bản in chính thức phát hành qua TechZone Enterprise HRM · Trang 1/1</div>
        </div>
      </div>
    </div>
  ), document.body)
}
