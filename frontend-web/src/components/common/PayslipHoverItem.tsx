import { Icons } from './Icons'
import React, { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../contexts/AuthContext'
import { canAccessPath } from '../../constants/navigation'
import { formatCurrency, formatDate, formatTime } from '../../utils/formatters'
import type { PayrollTimeBreakdown, PayrollTimeSession } from '../../types'

// Khớp LATE_TOLERANCE_MINUTES mặc định của sp_generate_monthly_payroll.
const LATE_GRACE_MINUTES = 15

export interface LateAttendanceRecord {
  work_date: string
  shift_name?: string | null
  check_in_time?: string | null
  check_out_time?: string | null
  late_minutes?: number
  early_minutes?: number
}

export interface PayslipHoverItemProps {
  label: string
  tooltipTitle: string
  tooltipLines: {
    label: string
    value?: string
    isHighlight?: boolean
    color?: string
    isSub?: boolean
  }[]
  children?: React.ReactNode
}

export function PayslipHoverItem({ label, tooltipTitle, tooltipLines, children }: PayslipHoverItemProps) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const [isPinned, setIsPinned] = useState(false)

  useEffect(() => {
    if (!isPinned) return
    const handleClickOutside = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setIsPinned(false)
      }
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsPinned(false)
    }
    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isPinned])

  return (
    <div
      ref={wrapRef}
      className={`payslip-item-hover-wrap ${isPinned ? 'is-pinned' : ''}`}
      onClick={() => setIsPinned(prev => !prev)}
    >
      <span className="payslip-item-hover-label" title="Nhấp để ghim mở bảng chi tiết">{label}</span>
      <div className="payslip-item-tooltip-bridge" />
      <div
        className={`payslip-item-tooltip-box ${isPinned ? 'is-pinned' : ''}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="payslip-item-tooltip-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span>{tooltipTitle}</span>
          {isPinned ? (
            <button
              type="button"
              className="payslip-tooltip-close-btn"
              onClick={(e) => { e.stopPropagation(); setIsPinned(false); }}
              title="Đóng bảng ghim (Esc)"
              aria-label="Đóng"
            >
              {Icons.x}
            </button>
          ) : (
            <span className="payslip-tooltip-pin-hint">Nhấp để ghim</span>
          )}
        </div>
        <div className="payslip-item-tooltip-body">
          {tooltipLines.map((line, idx) => (
            <div
              key={idx}
              className={`payslip-item-tooltip-row ${line.isSub ? 'payslip-tooltip-subrow' : ''} ${line.isHighlight ? 'payslip-tooltip-highlight' : ''}`}
            >
              <span className="payslip-tooltip-row-label">{line.label}</span>
              {line.value && (
                <span
                  className="payslip-tooltip-row-val"
                  style={{ color: line.color, fontWeight: line.isHighlight ? 700 : 500 }}
                >
                  {line.value}
                </span>
              )}
            </div>
          ))}
          {children}
        </div>
      </div>
    </div>
  )
}

/** 31.55 → "31h33′"; 0.45 → "27 phút". */
function formatHM(hours: number | null | undefined): string {
  const total = Math.round((Number(hours) || 0) * 60)
  if (total < 60) return `${total} phút`
  const m = total % 60
  return `${Math.floor(total / 60)}h${m ? String(m).padStart(2, '0') + '′' : ''}`
}

/** "Có mặt 8h17′ − ngoài khung ca 12 phút (không bù) − nghỉ giữa ca 1h = 7h05′ → thiếu 55 phút so với ca 8h" */
function sessionFormula(s: PayrollTimeSession, hourlyPrice: number): string {
  if (s.is_excluded) return 'HR loại phiên này → không tính công'
  if (s.payroll_hold) return 'Đang tạm giữ chờ giải trình → chưa tính công'
  if (!s.check_out_time) return 'Chưa check-out → chưa tính công'
  if (s.is_holiday) {
    const base = `Làm ngày Lễ${s.holiday_name ? ` (${s.holiday_name})` : ''}: không tính công thường; giờ ngoài ca tính qua OT 300% khi đã được duyệt`
    return s.ot_paid_hours > 0 ? `${base} (OT đã duyệt: ${formatHM(s.ot_paid_hours)})` : base
  }
  const outsideHours = Number(s.outside_schedule_hours ?? s.over_cap_hours ?? 0)
  const otPaidHours = Number(s.ot_paid_hours || 0)
  const unpaidOutside = Math.max(0, Math.round((outsideHours - otPaidHours) * 100) / 100)

  let f = `Có mặt ${formatHM(s.present_hours)}`
  if (unpaidOutside > 0) f += ` − ngoài khung ca ${formatHM(unpaidOutside)} (không bù)`
  if (otPaidHours > 0) f += ` − OT đã duyệt ${formatHM(otPaidHours)} (tính riêng)`
  if (s.break_deducted_hours > 0) f += ` − nghỉ giữa ca ${formatHM(s.break_deducted_hours)}`
  if (s.grace_credit_hours > 0) f += ` + ân hạn ${formatHM(s.grace_credit_hours)}`

  const inShiftNet =
    s.in_shift_hours != null
      ? Math.max(0, Math.round((Number(s.in_shift_hours) - Number(s.break_deducted_hours || 0)) * 100) / 100)
      : null
  if (inShiftNet != null && inShiftNet > s.payable_hours + 0.01) {
    f += ` = ${formatHM(inShiftNet)} → trần ca ${formatHM(s.payable_hours)}`
  } else {
    f += ` = ${formatHM(s.payable_hours)}`
  }

  return s.short_hours > 0
    ? `${f} → thiếu ${formatHM(s.short_hours)} (${s.short_hours}h) so với ca ${formatHM(s.shift_hours)}`
      + ` → ${s.short_hours}h × ${formatCurrency(hourlyPrice)}/h = -${formatCurrency(Math.round(s.short_hours * hourlyPrice))}`
    : `${f} → đủ giờ ca`
}

export function ActualBaseSalaryHoverItem({
  payroll,
  lateRecords = [],
  timeBreakdown = null
}: {
  payroll: any
  lateRecords?: LateAttendanceRecord[]
  timeBreakdown?: PayrollTimeBreakdown | null
}) {
  const navigate = useNavigate()
  const { user } = useAuth()
  const wrapRef = useRef<HTMLDivElement>(null)
  const [isPinned, setIsPinned] = useState(false)

  const canOpenAttendanceManagement = canAccessPath('/attendance', user)
  const canOpenPersonalAttendance = canAccessPath('/my-attendance', user)
  const canJumpToAttendance = canOpenAttendanceManagement || canOpenPersonalAttendance
  const jumpTargetLabel = canOpenAttendanceManagement ? 'Quản lý công' : 'Bảng công cá nhân'

  const handleJumpToSession = (e: React.MouseEvent, session: PayrollTimeSession) => {
    e.stopPropagation()
    if (!canJumpToAttendance) return
    const period = payroll?.salary_period || String(session.work_date || '').slice(0, 7)
    const params = new URLSearchParams()
    if (period) params.set('period', period)
    if (session.attendance_id) params.set('attendance_id', String(session.attendance_id))
    if (session.work_date) params.set('work_date', String(session.work_date).slice(0, 10))
    if (canOpenAttendanceManagement && payroll?.employee_id) {
      params.set('employee_id', String(payroll.employee_id))
    }
    setIsPinned(false)
    navigate(`${canOpenAttendanceManagement ? '/attendance' : '/my-attendance'}?${params.toString()}`)
  }

  useEffect(() => {
    if (!isPinned) return
    const handleClickOutside = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setIsPinned(false)
      }
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsPinned(false)
    }
    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isPinned])

  if (!payroll) return <span>Lương cơ bản theo ngày công thực tế</span>

  const contractSalary = Number(payroll.contract_salary) || 0
  const stdDays = Number(payroll.standard_working_days) || 26
  const actDays = Number(payroll.actual_working_days) || 0
  const paidDays = Number(payroll.paid_leave_days) || 0
  const holidayDays = Number(payroll.holiday_paid_days) || 0
  const dailyPrice = stdDays > 0 ? Math.round(contractSalary / stdDays) : 0
  // Cùng đơn giá giờ với SP: lương HĐ ÷ công chuẩn ÷ định mức giờ/ngày của nhân viên.
  const hourlyPrice = stdDays > 0 ? Math.round(contractSalary / (stdDays * (Number(payroll.daily_standard_hours) || 8))) : 0

  const earnedWork = Math.round(actDays * dailyPrice)
  const earnedPaid = Math.round(paidDays * dailyPrice)
  const earnedHoliday = Math.round(holidayDays * dailyPrice)
  const totalEarned = earnedWork + earnedPaid + earnedHoliday

  const timeDed = Number(payroll.time_deduction_amount) || 0
  const actualBase = Number(payroll.actual_base_salary) || 0

  const unpaidDays = Number(payroll.unpaid_leave_days) || 0
  const absentDays = Number(payroll.absent_days) || 0
  const totalMissingDays = unpaidDays + absentDays

  const dailyHours = Number(payroll.daily_standard_hours) || 8
  const bd = timeBreakdown && timeBreakdown.payroll_id === payroll.payroll_id ? timeBreakdown : null
  const grace = bd?.late_tolerance_minutes ?? LATE_GRACE_MINUTES
  const sessions = bd?.sessions ?? []
  const lates = bd ? sessions.filter(s => s.late_minutes > 0) : (lateRecords || []).filter(r => (r.late_minutes || 0) > 0)
  const earlies = bd ? sessions.filter(s => s.early_minutes > 0) : (lateRecords || []).filter(r => (r.early_minutes || 0) > 0)
  const lateMinutes = lates.reduce((sum, r) => sum + (r.late_minutes || 0), 0)
  const earlyMinutes = earlies.reduce((sum, r) => sum + (r.early_minutes || 0), 0)
  const graceLates = lates.filter(r => (r.late_minutes || 0) <= grace).length
  const unworked = Number(payroll.unworked_hours) || 0
  // Giờ thiếu trong các ca có đi làm; phần còn lại của giờ thiếu là giờ của ngày không đi làm.
  const inShiftShort = bd ? bd.in_shift_short_hours : Math.max(0, Math.round((unworked - totalMissingDays * dailyHours) * 100) / 100)
  const inShiftMoney = Math.min(timeDed, Math.round(inShiftShort * hourlyPrice))
  const missingHours = Math.max(0, Math.round((unworked - inShiftShort) * 100) / 100)
  const missingMoney = timeDed - inShiftMoney
  const notable = sessions.filter(s => s.late_minutes > 0 || s.early_minutes > 0 || s.short_hours > 0
    || s.ot_paid_hours > 0 || s.is_excluded || s.payroll_hold || s.is_holiday)

  return (
    <div
      ref={wrapRef}
      className={`payslip-item-hover-wrap ${isPinned ? 'is-pinned' : ''}`}
      onClick={() => setIsPinned(prev => !prev)}
    >
      <span className="payslip-item-hover-label" title="Nhấp để ghim mở bảng giải trình">
        Lương cơ bản theo ngày công thực tế
      </span>
      <div className="payslip-item-tooltip-bridge" />
      <div
        className={`payslip-item-tooltip-box payslip-item-tooltip-large ${isPinned ? 'is-pinned' : ''}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="payslip-item-tooltip-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span>Chi tiết tính lương cơ bản thực tế</span>
          {isPinned ? (
            <button
              type="button"
              className="payslip-tooltip-close-btn"
              onClick={(e) => { e.stopPropagation(); setIsPinned(false); }}
              title="Đóng bảng giải trình (Esc)"
              aria-label="Đóng"
            >
              {Icons.x}
            </button>
          ) : (
            <span className="payslip-tooltip-pin-hint">Nhấp để ghim</span>
          )}
        </div>
        <div className="payslip-item-tooltip-body">
          {/* Mức 1: Định mức HĐ */}
          <div className="payslip-item-tooltip-row">
            <span className="payslip-tooltip-section-title">1. Định mức HĐ:</span>
          </div>
          <div className="payslip-item-tooltip-row payslip-tooltip-subrow">
            <span>{formatCurrency(contractSalary)} ÷ {stdDays} ngày chuẩn = {formatCurrency(dailyPrice)} đ/ngày ({formatCurrency(hourlyPrice)} đ/h)</span>
          </div>

          <div className="payslip-calc-tooltip-divider" />

          {/* Mức 2: Tiền công kiếm được trước khi trừ */}
          <div className="payslip-item-tooltip-row">
            <span className="payslip-tooltip-section-title">2. Tiền công kiếm được trước khi trừ:</span>
            <span className="payslip-tooltip-row-val" style={{ color: 'var(--status-success)', fontWeight: 700 }}>
              +{formatCurrency(totalEarned)}
            </span>
          </div>
          <div className="payslip-item-tooltip-row payslip-tooltip-subrow">
            <span>
              • Đi làm {actDays} ngày: +{formatCurrency(earnedWork)}
              {paidDays > 0 ? ` | Phép ${paidDays} ngày: +${formatCurrency(earnedPaid)}` : ''}
              {holidayDays > 0 ? ` | Nghỉ Lễ/Tết ${holidayDays} ngày: +${formatCurrency(earnedHoliday)}` : ''}
            </span>
          </div>

          <div className="payslip-calc-tooltip-divider" />

          {/* Mức 3: Khấu trừ thời gian trong tháng */}
          <div className="payslip-item-tooltip-row">
            <span className="payslip-tooltip-section-title">3. Khấu trừ thời gian trong tháng:</span>
            <span className="payslip-tooltip-row-val" style={{ color: timeDed > 0 ? 'var(--status-error)' : 'inherit', fontWeight: 700 }}>
              {timeDed > 0 ? `-${formatCurrency(timeDed)}` : '0 đ'}
            </span>
          </div>
          {timeDed > 0 ? (
            <div className="payslip-item-tooltip-row payslip-tooltip-subrow" style={{ color: 'var(--text-secondary, #52525b)', flexDirection: 'column', alignItems: 'flex-start', gap: '4px' }}>
              {bd && (
                <div>• Giờ phải làm: ({stdDays} ngày chuẩn − {paidDays} ngày phép{holidayDays > 0 ? ` − ${holidayDays} ngày Lễ` : ''}) × {dailyHours}h = <strong>{formatHM(bd.required_hours)}</strong></div>
              )}
              {bd && (
                <div>• Giờ được tính lương: <strong>{formatHM(bd.payable_hours)}</strong> (có mặt {formatHM(bd.present_hours)}; chỉ tính trong khung ca cố định, đã trừ nghỉ giữa ca và giờ ngoài ca)</div>
              )}
              <div>• Giờ thiếu: <strong>{formatHM(unworked)} ({unworked}h)</strong> × {formatCurrency(hourlyPrice)}/h = <strong>-{formatCurrency(timeDed)}</strong>, gồm:</div>
              <div style={{ paddingLeft: '12px' }}>– Ngày không đi làm ({totalMissingDays} ngày): {formatHM(missingHours)} ({missingHours}h) × {formatCurrency(hourlyPrice)}/h = <strong>-{formatCurrency(missingMoney)}</strong></div>
              <div style={{ paddingLeft: '12px' }}>– Thiếu giờ trong các ca có đi làm: {formatHM(inShiftShort)} ({inShiftShort}h) × {formatCurrency(hourlyPrice)}/h = <strong>-{formatCurrency(inShiftMoney)}</strong></div>
              <div>
                • Đi trễ: {lateMinutes} phút ({lates.length} lần)
                {graceLates > 0 && ` — ${graceLates} lần trong ân hạn ${grace}′: miễn phạt, vẫn trừ giờ thiếu`}
                {lates.length - graceLates > 0 && ` — ${lates.length - graceLates} lần quá ân hạn: trừ giờ + phạt riêng`}
              </div>
              <div>• Về sớm: {earlyMinutes} phút ({earlies.length} lần)</div>
              <div style={{ fontSize: '11px', fontStyle: 'italic' }}>
                Giờ tính lương chỉ tính phần nằm trong khung ca cố định: đến sớm hoặc ở lại muộn ngoài khung ca không bù cho đi trễ/về sớm; trễ trong ân hạn ≤ {grace}′ được miễn phạt nhưng vẫn trừ giờ thiếu.
              </div>

              {notable.length > 0 && (
                <div className="payslip-tooltip-late-box">
                  <div className="payslip-tooltip-late-header">
                    <span>Chi tiết các ca có trễ/sớm/thiếu giờ:</span>
                    <span className="payslip-tooltip-late-badge">{notable.length} ca</span>
                  </div>
                  <div className="payslip-tooltip-late-list" style={{ maxHeight: '220px' }}>
                    {notable.map(s => (
                      <button
                        key={s.attendance_id}
                        type="button"
                        className={`payslip-tooltip-late-row ${canJumpToAttendance ? 'payslip-tooltip-late-row-link' : ''}`}
                        onClick={(e) => handleJumpToSession(e, s)}
                        disabled={!canJumpToAttendance}
                        title={canJumpToAttendance ? `Bấm để mở ca ngày ${formatDate(s.work_date)} bên ${jumpTargetLabel}` : undefined}
                      >
                        <span className="payslip-tooltip-late-top">
                          <span className="payslip-tooltip-late-date">
                            • <strong>{formatDate(s.work_date)}</strong> · {s.shift_name || 'Ca làm việc'}
                            {s.scheduled_start && s.scheduled_end ? ` ${s.scheduled_start}–${s.scheduled_end}` : ''}
                            {' '}· vào {formatTime(s.check_in_time)} – ra {formatTime(s.check_out_time)}
                          </span>
                          {canJumpToAttendance && (
                            <span className="payslip-tooltip-late-jump">Xem ca ↗</span>
                          )}
                        </span>
                        {s.late_minutes > 0 && (
                          <span>
                            Đi trễ {s.late_minutes} phút {s.late_minutes <= grace ? `(trong ân hạn ${grace}′ → miễn phạt, vẫn trừ giờ thiếu)` : `(quá ân hạn ${grace}′ → trừ giờ + phạt)`}
                          </span>
                        )}
                        {s.early_minutes > 0 && <span>Về sớm {s.early_minutes} phút</span>}
                        <span className="payslip-tooltip-late-val">{sessionFormula(s, hourlyPrice)}</span>
                      </button>
                    ))}
                  </div>
                  {sessions.length > notable.length && (
                    <div style={{ fontSize: '11px', marginTop: '4px' }}>{sessions.length - notable.length} ca còn lại đủ giờ, không bị trừ.</div>
                  )}
                </div>
              )}
            </div>
          ) : (
            <div className="payslip-item-tooltip-row payslip-tooltip-subrow" style={{ color: 'var(--text-secondary, #52525b)' }}>
              <span>• Đi làm đầy đủ, không phát sinh vắng mặt hay trễ/sớm</span>
            </div>
          )}

          <div className="payslip-calc-tooltip-divider" />

          {/* Mức 4: Lương cơ bản thực nhận */}
          <div className="payslip-item-tooltip-row payslip-tooltip-highlight">
            <span className="payslip-tooltip-section-title" style={{ color: 'var(--text-primary)' }}>
              4. Lương cơ bản thực nhận (chặn dưới 0):
            </span>
            <span
              className="payslip-tooltip-row-val"
              style={{
                color: actualBase > 0 ? 'var(--status-success)' : 'var(--status-error)',
                fontSize: '12px',
                fontWeight: 700,
              }}
            >
              {actualBase > 0 ? `+${formatCurrency(actualBase)}` : formatCurrency(0)}
            </span>
          </div>
        </div>
      </div>
    </div>
  )
}

/**
 * Khóa khổ giấy A4 dọc và canh lề chuẩn khi mở modal in phiếu lương / bảng lương năm,
 * tránh bị rule @page landscape từ các trang chấm công / báo cáo khác ghi đè.
 */
export function useA4PortraitPrintPage(isOpen: boolean) {
  useEffect(() => {
    if (!isOpen) return
    const printPageRule = document.createElement('style')
    printPageRule.dataset.printPage = 'payslip-a4-portrait'
    // Đặt @page margin: 0 và canh lề trực tiếp bằng padding trên .payslip-a4-modal
    // để bản in PDF chuẩn lề 1:1 bất kể trình duyệt đang chọn Lề "Mặc định" hay "Không".
    printPageRule.textContent = '@media print { @page { size: A4 portrait; margin: 0; } }'
    document.head.appendChild(printPageRule)
    return () => {
      printPageRule.remove()
    }
  }, [isOpen])
}

/**
 * Dòng hiển thị khoản điều chỉnh thủ công (cộng hoặc khấu trừ) trong subform chi tiết lương.
 */
export function ManualAdjustmentRow({
  kind,
  amount,
  reason,
}: {
  kind: 'addition' | 'deduction'
  amount?: number | null
  reason?: string | null
}) {
  const value = Number(amount || 0)
  if (value <= 0) return null
  const isAddition = kind === 'addition'
  const sign = isAddition ? '+' : '-'
  const color = isAddition ? 'var(--status-success)' : 'var(--status-error)'
  return (
    <tr>
      <td style={{ padding: '8px 12px' }}>
        <PayslipHoverItem
          label={isAddition ? 'Điều chỉnh cộng (thủ công)' : 'Điều chỉnh khấu trừ (thủ công)'}
          tooltipTitle="Khoản điều chỉnh thủ công bởi HR"
          tooltipLines={[
            { label: 'Lý do điều chỉnh:', value: reason?.trim() || 'HR điều chỉnh trực tiếp trên phiếu nháp' },
            {
              label: isAddition ? 'Số tiền cộng:' : 'Số tiền khấu trừ:',
              value: `${sign}${formatCurrency(value)}`,
              isHighlight: true,
              color,
            },
          ]}
        />
      </td>
      <td
        style={{
          padding: '8px 12px',
          textAlign: 'right',
          fontFamily: 'var(--font-mono)',
          color: isAddition ? undefined : 'var(--status-error)',
        }}
      >
        {sign}{formatCurrency(value)}
      </td>
    </tr>
  )
}

const NON_HOLIDAY_BONUS_CODES = new Set([
  'PRODUCTIVITY_BONUS',
  'COMMISSION',
  'EXTRA_COMMISSION',
  'EXTRA_BONUS',
])

function formatPeriodDisplay(period?: string | null): string {
  if (!period) return ''
  const parts = String(period).split('-')
  if (parts.length === 2) return `${parts[1]}/${parts[0]}`
  return String(period)
}

function formatFormulaNumbers(formula: string): string {
  return formula
    .replace(/\b(\d{5,})\b/g, (m) => Number(m).toLocaleString('vi-VN'))
    .replace(/\s\*\s/g, ' × ')
}

function computeTenureDuration(joinDateStr?: string | null, salaryPeriod?: string | null): {
  years: number
  months: number
  text: string
} | null {
  if (!joinDateStr) return null
  const iso = String(joinDateStr).slice(0, 10)
  const [jy, jm, jd] = iso.split('-').map(Number)
  if (!jy || !jm || !jd) return null

  let refY: number
  let refM: number
  let refD: number
  if (salaryPeriod && /^\d{4}-\d{2}$/.test(salaryPeriod)) {
    const [py, pm] = salaryPeriod.split('-').map(Number)
    refY = py
    refM = pm
    refD = 1
  } else {
    const now = new Date()
    refY = now.getFullYear()
    refM = now.getMonth() + 1
    refD = now.getDate()
  }

  let years = refY - jy
  let months = refM - jm
  let days = refD - jd
  if (days < 0) {
    months -= 1
  }
  if (months < 0) {
    years -= 1
    months += 12
  }
  if (years < 0) return { years: 0, months: 0, text: 'Dưới 1 tháng' }

  let text = ''
  if (years > 0 && months > 0) text = `${years} năm ${months} tháng`
  else if (years > 0) text = `${years} năm`
  else if (months > 0) text = `${months} tháng`
  else text = 'Dưới 1 tháng'

  return { years, months, text }
}

export function buildPositionAllowanceTooltipLines(payroll: any): PayslipHoverItemProps['tooltipLines'] {
  const detail = payroll?.details?.find((d: any) => d.item_code === 'POSITION_ALLOWANCE')
  let positionName = payroll?.position_name || ''
  if (detail?.calculation_formula) {
    const match = String(detail.calculation_formula).match(/Định mức chức danh:\s*(.+)$/i)
    if (match?.[1]?.trim()) {
      positionName = match[1].trim()
    }
  }
  return [
    { label: 'Chức vụ:', value: positionName || 'Theo chức danh HĐLĐ' },
    { label: 'Căn cứ:', value: 'Định mức phụ cấp trách nhiệm chức vụ theo quy chế' },
    {
      label: 'Mức phụ cấp:',
      value: '+' + formatCurrency(payroll?.position_allowance),
      isHighlight: true,
      color: 'var(--status-success)',
    },
  ]
}

export function buildSeniorityAllowanceTooltipLines(
  payroll: any,
  fallbackJoinDate?: string | null,
): PayslipHoverItemProps['tooltipLines'] {
  const joinDate = payroll?.join_date || fallbackJoinDate || null
  const tenure = computeTenureDuration(joinDate, payroll?.salary_period)
  const detail = payroll?.details?.find((d: any) => d.item_code === 'SENIORITY_ALLOWANCE')
  const periodLabel = formatPeriodDisplay(payroll?.salary_period)

  let tierLabel = ''
  if (detail?.calculation_formula) {
    const raw = String(detail.calculation_formula)
    tierLabel = raw.includes(':') ? raw.split(':')[0].trim() : raw.trim()
  } else if (tenure) {
    if (tenure.years >= 5) tierLabel = 'Thâm niên ≥ 5 năm'
    else if (tenure.years >= 3) tierLabel = 'Thâm niên ≥ 3 năm'
    else if (tenure.years >= 1) tierLabel = 'Thâm niên ≥ 1 năm'
  }

  const lines: PayslipHoverItemProps['tooltipLines'] = []
  if (joinDate) {
    lines.push({ label: 'Ngày vào làm:', value: formatDate(joinDate) })
  }
  if (tenure) {
    lines.push({
      label: 'Thời gian công tác:',
      value: periodLabel ? `${tenure.text} (tính đến ${periodLabel})` : tenure.text,
    })
  }
  lines.push({
    label: 'Mốc áp dụng:',
    value: tierLabel || 'Theo thời gian công tác tại công ty',
  })
  lines.push({
    label: 'Mức phụ cấp:',
    value: '+' + formatCurrency(payroll?.seniority_allowance),
    isHighlight: true,
    color: 'var(--status-success)',
  })
  return lines
}

export function buildHolidayBonusTooltip(payroll: any): {
  tooltipTitle: string
  tooltipLines: PayslipHoverItemProps['tooltipLines']
} {
  const details: any[] = Array.isArray(payroll?.details) ? payroll.details : []
  const bonusItems = details.filter(
    (d) =>
      d?.item_type === 'BONUS' &&
      !NON_HOLIDAY_BONUS_CODES.has(d?.item_code) &&
      Number(d?.amount || 0) > 0,
  )
  const periodLabel = formatPeriodDisplay(payroll?.salary_period)

  if (bonusItems.length === 1) {
    const item = bonusItems[0]
    const bonusName = item.item_name || item.item_code || 'Thưởng Lễ / Tết'
    const lines: PayslipHoverItemProps['tooltipLines'] = [
      { label: 'Tên khoản thưởng:', value: bonusName },
    ]
    if (periodLabel) {
      lines.push({ label: 'Kỳ áp dụng:', value: `Tháng ${periodLabel}` })
    }
    if (item.calculation_formula) {
      lines.push({
        label: 'Cách tính:',
        value: formatFormulaNumbers(String(item.calculation_formula)),
      })
    }
    lines.push({
      label: 'Mức tiền thưởng:',
      value: '+' + formatCurrency(payroll?.holiday_bonus ?? item.amount),
      isHighlight: true,
      color: 'var(--status-success)',
    })
    return {
      tooltipTitle: bonusName,
      tooltipLines: lines,
    }
  }

  if (bonusItems.length > 1) {
    const lines: PayslipHoverItemProps['tooltipLines'] = []
    for (const item of bonusItems) {
      lines.push({
        label: `• ${item.item_name || item.item_code}:`,
        value: '+' + formatCurrency(item.amount),
      })
      if (item.calculation_formula) {
        lines.push({
          label: formatFormulaNumbers(String(item.calculation_formula)),
          isSub: true,
        })
      }
    }
    lines.push({
      label: 'Tổng thưởng Lễ / Tết:',
      value: '+' + formatCurrency(payroll?.holiday_bonus),
      isHighlight: true,
      color: 'var(--status-success)',
    })
    return {
      tooltipTitle: `Chi tiết thưởng Lễ / Tết (${bonusItems.length} khoản)`,
      tooltipLines: lines,
    }
  }

  return {
    tooltipTitle: 'Thưởng Lễ / Tết chính thức',
    tooltipLines: [
      { label: 'Tên khoản thưởng:', value: 'Thưởng Lễ / Tết theo chính sách kỳ lương' },
      {
        label: 'Mức tiền thưởng:',
        value: '+' + formatCurrency(payroll?.holiday_bonus),
        isHighlight: true,
        color: 'var(--status-success)',
      },
    ],
  }
}
