import { Icons } from './Icons'
import React, { useState, useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../contexts/AuthContext'
import { canAccessPath } from '../../constants/navigation'
import { formatCurrency, formatDate, formatTime } from '../../utils/formatters'
import type {
  PayrollTimeBreakdown,
  PayrollTimeSession,
  PayrollProjectAllowanceItem,
  PublicHoliday,
} from '../../types'

// Khớp LATE_TOLERANCE_MINUTES mặc định của sp_generate_monthly_payroll.
const LATE_GRACE_MINUTES = 15

export interface LateAttendanceRecord {
  attendance_id?: number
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

export type InsuranceCode = 'BHXH' | 'BHYT' | 'BHTN'

const INSURANCE_CONFIG: Record<
  InsuranceCode,
  { defaultLabel: string; baseTitle: string; amountField: 'bhxh_amount' | 'bhyt_amount' | 'bhtn_amount'; fallbackPct: number }
> = {
  BHXH: {
    defaultLabel: 'Bảo hiểm Xã hội (BHXH)',
    baseTitle: 'Bảo hiểm Xã hội bắt buộc',
    amountField: 'bhxh_amount',
    fallbackPct: 8,
  },
  BHYT: {
    defaultLabel: 'Bảo hiểm Y tế (BHYT)',
    baseTitle: 'Bảo hiểm Y tế bắt buộc',
    amountField: 'bhyt_amount',
    fallbackPct: 1.5,
  },
  BHTN: {
    defaultLabel: 'Bảo hiểm Thất nghiệp (BHTN)',
    baseTitle: 'Bảo hiểm Thất nghiệp',
    amountField: 'bhtn_amount',
    fallbackPct: 1,
  },
}

export function formatPercentClean(pct: number): string {
  return Number(pct).toFixed(2).replace(/\.?0+$/, '')
}

export function extractRatePctFromDetail(detail?: { item_name?: string; calculation_formula?: string } | null): number | null {
  if (!detail) return null
  for (const source of [detail.calculation_formula, detail.item_name]) {
    if (!source) continue
    const match = String(source).match(/(\d+(?:[.,]\d+)?)\s*%/)
    if (!match) continue
    const val = Number(match[1].replace(',', '.'))
    if (Number.isFinite(val) && val >= 0) {
      return val
    }
  }
  return null
}

/**
 * Xây dựng dữ liệu tooltip & label động cho BHXH / BHYT / BHTN từ payroll_details thực tế của phiếu lương.
 */
export function buildInsuranceTooltip(
  payroll: any,
  code: InsuranceCode,
): {
  label: string
  tooltipTitle: string
  tooltipLines: PayslipHoverItemProps['tooltipLines']
  amount: number
} {
  const cfg = INSURANCE_CONFIG[code]
  const details: any[] = Array.isArray(payroll?.details) ? payroll.details : []
  const detail = details.find((d) => d?.item_code === code)
  const amount = Number(detail?.amount ?? payroll?.[cfg.amountField] ?? 0)
  const parsedPct = extractRatePctFromDetail(detail)
  const ratePct = parsedPct !== null ? parsedPct : amount <= 0 ? 0 : cfg.fallbackPct

  const tooltipLines: PayslipHoverItemProps['tooltipLines'] = [
    { label: 'Tỷ lệ người lao động:', value: `${ratePct.toFixed(2)}% trích nộp` },
  ]
  if (detail?.calculation_formula) {
    tooltipLines.push({ label: 'Công thức:', value: String(detail.calculation_formula) })
  }
  tooltipLines.push({
    label: 'Mức trích nộp:',
    value: '-' + formatCurrency(amount),
    isHighlight: true,
    color: 'var(--status-error)',
  })

  return {
    label: detail?.item_name || cfg.defaultLabel,
    tooltipTitle: `${cfg.baseTitle} (${formatPercentClean(ratePct)}%)`,
    tooltipLines,
    amount,
  }
}

/**
 * Tổng hợp tỷ lệ BHXH/BHYT/BHTN thực tế của kỳ lương để hiển thị trên thẻ thống kê.
 */
export function extractInsuranceRatesSummary(payrolls: any[]): {
  bhxh: number
  bhyt: number
  bhtn: number
  total: number
  label: string
  footerNote: string
} {
  let bhxh: number | null = null
  let bhyt: number | null = null
  let bhtn: number | null = null

  for (const p of payrolls || []) {
    const details: any[] = Array.isArray(p?.details) ? p.details : []
    for (const d of details) {
      if (d?.item_code === 'BHXH' && bhxh === null) bhxh = extractRatePctFromDetail(d)
      if (d?.item_code === 'BHYT' && bhyt === null) bhyt = extractRatePctFromDetail(d)
      if (d?.item_code === 'BHTN' && bhtn === null) bhtn = extractRatePctFromDetail(d)
    }
    if (bhxh !== null && bhyt !== null && bhtn !== null) break
  }

  let resolvedBhxh = 8
  let resolvedBhyt = 1.5
  let resolvedBhtn = 1

  if (bhxh !== null || bhyt !== null || bhtn !== null) {
    resolvedBhxh = bhxh ?? 0
    resolvedBhyt = bhyt ?? 0
    resolvedBhtn = bhtn ?? 0
  } else if (
    Array.isArray(payrolls) &&
    payrolls.length > 0 &&
    payrolls.every((p) => Array.isArray(p?.details) && p.details.length > 0 && Number(p?.total_insurance || 0) === 0)
  ) {
    resolvedBhxh = 0
    resolvedBhyt = 0
    resolvedBhtn = 0
  }

  const total = Math.round((resolvedBhxh + resolvedBhyt + resolvedBhtn) * 100) / 100
  return {
    bhxh: resolvedBhxh,
    bhyt: resolvedBhyt,
    bhtn: resolvedBhtn,
    total,
    label: `Trích nộp bảo hiểm (${formatPercentClean(total)}%)`,
    footerNote: `BHXH ${formatPercentClean(resolvedBhxh)}%, BHYT ${formatPercentClean(resolvedBhyt)}%, BHTN ${formatPercentClean(resolvedBhtn)}%`,
  }
}

const WEEKDAY_VI = ['Chủ nhật', 'Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy']

function parseIsoDateLocal(iso?: string | null): Date | null {
  if (!iso) return null
  const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number)
  if (!y || !m || !d) return null
  return new Date(y, m - 1, d)
}

/**
 * Ô "Nghỉ Lễ/Tết" trong khối Thống kê ngày công & Chấm công:
 * Hiển thị tên ngày lễ & ngày nghỉ cụ thể khi hover / nhấp ghim.
 */
export function HolidayPaidDaysStatCell({
  salaryPeriod,
  holidayPaidDays,
  holidays = [],
  joinDate,
}: {
  salaryPeriod?: string | null
  holidayPaidDays?: number | null
  holidays?: PublicHoliday[]
  joinDate?: string | null
}) {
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

  const paidDays = Number(holidayPaidDays ?? 0)
  const periodPrefix = salaryPeriod ? String(salaryPeriod).slice(0, 7) : ''
  const joinIso = joinDate ? String(joinDate).slice(0, 10) : ''

  const periodHolidays = (holidays || [])
    .filter((h) => h.holiday_date && periodPrefix && String(h.holiday_date).slice(0, 7) === periodPrefix)
    .sort((a, b) => String(a.holiday_date).localeCompare(String(b.holiday_date)))
    .map((h) => {
      const iso = String(h.holiday_date).slice(0, 10)
      const dt = parseIsoDateLocal(iso)
      const isSunday = dt ? dt.getDay() === 0 : false
      const weekday = dt ? WEEKDAY_VI[dt.getDay()] : ''
      const beforeJoin = Boolean(joinIso && iso < joinIso)
      const isCounted = !isSunday && !beforeJoin && paidDays > 0
      return {
        ...h,
        iso,
        weekday,
        isSunday,
        beforeJoin,
        isCounted,
      }
    })

  const hasDetail = periodHolidays.length > 0 || paidDays > 0
  if (!hasDetail) {
    return (
      <div className="payslip-stats-cell">
        <span className="payslip-stats-cell-label">Nghỉ Lễ/Tết</span>
        <span className="payslip-stats-cell-value">
          0 <span className="payslip-stats-cell-unit">ngày</span>
        </span>
      </div>
    )
  }

  const periodLabel = formatPeriodDisplay(periodPrefix)

  return (
    <div
      ref={wrapRef}
      className={`payslip-stats-cell payslip-stats-cell-hoverable payslip-item-hover-wrap ${isPinned ? 'is-pinned' : ''}`}
      onClick={() => setIsPinned((prev) => !prev)}
      title="Di chuột hoặc nhấp để xem chi tiết tên và ngày nghỉ Lễ/Tết"
    >
      <span className="payslip-stats-cell-label">
        <span className="payslip-item-hover-label">Nghỉ Lễ/Tết</span>
        <span className="payslip-stats-cell-info" aria-hidden="true">i</span>
      </span>
      <span
        className="payslip-stats-cell-value"
        style={{ color: paidDays > 0 ? 'var(--primary-color, #2563eb)' : 'inherit' }}
      >
        {paidDays} <span className="payslip-stats-cell-unit">ngày</span>
      </span>

      <div className="payslip-item-tooltip-bridge" />
      <div
        className={`payslip-item-tooltip-box payslip-tooltip-align-right ${isPinned ? 'is-pinned' : ''}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="payslip-item-tooltip-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span>Ngày nghỉ Lễ / Tết {periodLabel ? `(Tháng ${periodLabel})` : ''}</span>
          {isPinned ? (
            <button
              type="button"
              className="payslip-tooltip-close-btn"
              onClick={(e) => { e.stopPropagation(); setIsPinned(false) }}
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
          {periodHolidays.length > 0 ? (
            <div className="payslip-tooltip-holiday-list">
              {periodHolidays.map((h) => (
                <div key={h.holiday_id || h.iso} className="payslip-tooltip-holiday-row">
                  <div className="payslip-tooltip-holiday-top">
                    <span className="payslip-tooltip-holiday-name">{h.holiday_name}</span>
                    <span className="payslip-tooltip-holiday-date">
                      {formatDate(h.iso)}{h.weekday ? ` (${h.weekday})` : ''}
                    </span>
                  </div>
                  {(h.isSunday || h.beforeJoin || h.notes) && (
                    <div className="payslip-tooltip-holiday-note">
                      {h.isSunday
                        ? 'Trùng Chủ nhật (ngày nghỉ hằng tuần, không cộng thêm ngày công lễ)'
                        : h.beforeJoin
                          ? 'Trước ngày vào làm của nhân sự'
                          : h.notes}
                    </div>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="payslip-item-tooltip-row payslip-tooltip-subrow">
              <span>Nghỉ Lễ/Tết hưởng nguyên lương theo lịch quy chế kỳ {periodLabel || salaryPeriod}.</span>
            </div>
          )}
          <div className="payslip-calc-tooltip-divider" />
          <div className="payslip-item-tooltip-row payslip-tooltip-highlight">
            <span className="payslip-tooltip-row-label" style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
              Số ngày hưởng nguyên lương:
            </span>
            <span className="payslip-tooltip-row-val" style={{ color: 'var(--primary-color, #2563eb)', fontWeight: 700 }}>
              {paidDays} ngày
            </span>
          </div>
        </div>
      </div>
    </div>
  )
}

/**
 * Tooltip giải trình chi tiết khoản "Khấu trừ khác / Phạt vi phạm":
 * Liệt kê từng ca đi muộn quá ngưỡng ân hạn (tương tự ActualBaseSalaryHoverItem) và hỗ trợ bấm nhảy tới ca.
 */
export function PenaltyDeductionHoverItem({
  payroll,
  lateRecords = [],
  timeBreakdown = null,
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

  const penaltyAmount = Number(payroll?.penalty_deduction || 0)
  const bd = timeBreakdown && timeBreakdown.payroll_id === payroll?.payroll_id ? timeBreakdown : null
  const grace = bd?.late_tolerance_minutes ?? LATE_GRACE_MINUTES

  type PenaltySessionItem = {
    key: string
    attendance_id?: number
    work_date: string
    shift_name?: string | null
    scheduled_start?: string | null
    scheduled_end?: string | null
    check_in_time?: string | null
    check_out_time?: string | null
    late_minutes: number
  }

  const allLateSessions: PenaltySessionItem[] = bd
    ? bd.sessions
        .filter((s) => (s.late_minutes || 0) > 0 && !s.is_excluded)
        .map((s) => ({
          key: `bd-${s.attendance_id}`,
          attendance_id: s.attendance_id,
          work_date: s.work_date,
          shift_name: s.shift_name,
          scheduled_start: s.scheduled_start,
          scheduled_end: s.scheduled_end,
          check_in_time: s.check_in_time,
          check_out_time: s.check_out_time,
          late_minutes: Number(s.late_minutes || 0),
        }))
    : (lateRecords || [])
        .filter((r) => (r.late_minutes || 0) > 0)
        .map((r, idx) => ({
          key: `lr-${r.attendance_id ?? r.work_date}-${idx}`,
          attendance_id: r.attendance_id,
          work_date: r.work_date,
          shift_name: r.shift_name,
          check_in_time: r.check_in_time,
          check_out_time: r.check_out_time,
          late_minutes: Number(r.late_minutes || 0),
        }))

  const penalizedSessions = allLateSessions.filter((s) => s.late_minutes > grace)
  const graceSessions = allLateSessions.filter((s) => s.late_minutes <= grace)

  const penaltyDetail = payroll?.details?.find((d: any) => d.item_code === 'PENALTY')
  let penaltyUnit = 50000
  if (penaltyDetail?.calculation_formula) {
    const match = String(penaltyDetail.calculation_formula).match(/(\d[\d.,]*)/)
    if (match) {
      const parsed = Number(match[1].replace(/[.,]/g, ''))
      if (Number.isFinite(parsed) && parsed > 0) penaltyUnit = parsed
    }
  } else if (penalizedSessions.length > 0 && penaltyAmount > 0) {
    penaltyUnit = Math.round(penaltyAmount / penalizedSessions.length)
  }

  const violationCount =
    penalizedSessions.length > 0
      ? penalizedSessions.length
      : penaltyUnit > 0
        ? Math.round(penaltyAmount / penaltyUnit)
        : 0

  const handleJumpToSession = (e: React.MouseEvent, session: PenaltySessionItem) => {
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

  return (
    <div
      ref={wrapRef}
      className={`payslip-item-hover-wrap ${isPinned ? 'is-pinned' : ''}`}
      onClick={() => setIsPinned((prev) => !prev)}
    >
      <span className="payslip-item-hover-label" title="Nhấp để ghim mở chi tiết các ca bị phạt">
        Khấu trừ khác / Phạt vi phạm
      </span>
      <div className="payslip-item-tooltip-bridge" />
      <div
        className={`payslip-item-tooltip-box payslip-item-tooltip-large ${isPinned ? 'is-pinned' : ''}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="payslip-item-tooltip-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span>Phạt vi phạm quy chế chấm công</span>
          {isPinned ? (
            <button
              type="button"
              className="payslip-tooltip-close-btn"
              onClick={(e) => { e.stopPropagation(); setIsPinned(false) }}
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
          <div className="payslip-item-tooltip-row">
            <span className="payslip-tooltip-row-label">Quy định phạt:</span>
            <span className="payslip-tooltip-row-val" style={{ fontWeight: 500 }}>
              {formatCurrency(penaltyUnit)} / lần đi muộn quá hạn (&gt; {grace} phút)
            </span>
          </div>
          <div className="payslip-item-tooltip-row">
            <span className="payslip-tooltip-row-label">Công thức phạt:</span>
            <span className="payslip-tooltip-row-val" style={{ fontWeight: 600 }}>
              {violationCount} lần × {formatCurrency(penaltyUnit)}
            </span>
          </div>

          {penalizedSessions.length > 0 && (
            <div className="payslip-tooltip-late-box">
              <div className="payslip-tooltip-late-header">
                <span>Chi tiết các ca bị phạt đi muộn (&gt; {grace}′):</span>
                <span className="payslip-tooltip-late-badge">{penalizedSessions.length} ca</span>
              </div>
              <div className="payslip-tooltip-late-list" style={{ maxHeight: '220px' }}>
                {penalizedSessions.map((s) => (
                  <button
                    key={s.key}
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
                    <span>
                      Đi trễ <strong>{s.late_minutes} phút</strong> (vượt ân hạn {grace}′ là {s.late_minutes - grace} phút)
                    </span>
                    <span className="payslip-tooltip-late-val">Phạt -{formatCurrency(penaltyUnit)}</span>
                  </button>
                ))}
              </div>
              {graceSessions.length > 0 && (
                <div style={{ fontSize: '11px', marginTop: '4px', color: 'var(--text-secondary)' }}>
                  Ngoài ra có {graceSessions.length} ca đi trễ ≤ {grace}′ (trong ngưỡng ân hạn, miễn phạt).
                </div>
              )}
            </div>
          )}

          <div className="payslip-calc-tooltip-divider" />
          <div className="payslip-item-tooltip-row payslip-tooltip-highlight">
            <span className="payslip-tooltip-row-label" style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
              Tổng tiền phạt:
            </span>
            <span className="payslip-tooltip-row-val" style={{ color: 'var(--status-error)', fontWeight: 700 }}>
              -{formatCurrency(penaltyAmount)}
            </span>
          </div>
        </div>
      </div>
    </div>
  )
}

/**
 * Hover chi tiết các ca "Đi trễ" / "Về sớm" trong khối Thống kê ngày công & Chấm công:
 * Chỉ mở sau khi giữ chuột đủ delayMs (mặc định 1000ms) để không gây chướng mắt khi lướt chuột ngang,
 * hoặc nhấp để ghim ngay.
 */
export function AttendanceViolationHoverItem({
  kind,
  payroll,
  lateRecords = [],
  timeBreakdown = null,
  delayMs = 1000,
}: {
  kind: 'late' | 'early'
  payroll: any
  lateRecords?: LateAttendanceRecord[]
  timeBreakdown?: PayrollTimeBreakdown | null
  delayMs?: number
}) {
  const navigate = useNavigate()
  const { user } = useAuth()
  const wrapRef = useRef<HTMLDivElement>(null)
  const popoverRef = useRef<HTMLDivElement>(null)
  const openTimerRef = useRef<number | null>(null)
  const closeTimerRef = useRef<number | null>(null)
  const [isHoverOpen, setIsHoverOpen] = useState(false)
  const [isPinned, setIsPinned] = useState(false)
  const [coords, setCoords] = useState<{ top: number; left: number; width: number }>({
    top: 0,
    left: 12,
    width: 400,
  })

  const canOpenAttendanceManagement = canAccessPath('/attendance', user)
  const canOpenPersonalAttendance = canAccessPath('/my-attendance', user)
  const canJumpToAttendance = canOpenAttendanceManagement || canOpenPersonalAttendance
  const jumpTargetLabel = canOpenAttendanceManagement ? 'Quản lý công' : 'Bảng công cá nhân'

  const clearTimers = () => {
    if (openTimerRef.current !== null) {
      window.clearTimeout(openTimerRef.current)
      openTimerRef.current = null
    }
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
  }

  const updatePosition = () => {
    const rect = wrapRef.current?.getBoundingClientRect()
    if (!rect) return
    const margin = 12
    const boxWidth = Math.min(430, window.innerWidth - margin * 2)
    const clampedLeft = Math.max(margin, Math.min(rect.left, window.innerWidth - boxWidth - margin))
    const estimatedHeight = popoverRef.current?.offsetHeight || 260
    const spaceBelow = window.innerHeight - rect.bottom - margin
    const top =
      spaceBelow >= Math.min(estimatedHeight, 220) || spaceBelow >= rect.top - margin
        ? Math.min(rect.bottom + 6, window.innerHeight - margin - 120)
        : Math.max(margin, rect.top - estimatedHeight - 6)
    setCoords({ top, left: clampedLeft, width: boxWidth })
  }

  useEffect(() => () => clearTimers(), [])

  const isVisible = isPinned || isHoverOpen

  useEffect(() => {
    if (!isVisible) return
    updatePosition()
    const handleReposition = () => updatePosition()
    window.addEventListener('resize', handleReposition)
    window.addEventListener('scroll', handleReposition, true)
    return () => {
      window.removeEventListener('resize', handleReposition)
      window.removeEventListener('scroll', handleReposition, true)
    }
  }, [isVisible])

  useEffect(() => {
    if (!isPinned) return
    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as Node
      if (
        wrapRef.current && !wrapRef.current.contains(target) &&
        (!popoverRef.current || !popoverRef.current.contains(target))
      ) {
        setIsPinned(false)
        setIsHoverOpen(false)
      }
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsPinned(false)
        setIsHoverOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isPinned])

  const bd = timeBreakdown && timeBreakdown.payroll_id === payroll?.payroll_id ? timeBreakdown : null
  const grace = bd?.late_tolerance_minutes ?? LATE_GRACE_MINUTES
  const isLate = kind === 'late'

  type ViolationSession = {
    key: string
    attendance_id?: number
    work_date: string
    shift_name?: string | null
    scheduled_start?: string | null
    scheduled_end?: string | null
    check_in_time?: string | null
    check_out_time?: string | null
    minutes: number
  }

  const sessions: ViolationSession[] = bd
    ? bd.sessions
        .filter((s) => !s.is_excluded && (isLate ? (s.late_minutes || 0) > 0 : (s.early_minutes || 0) > 0))
        .map((s) => ({
          key: `bd-${kind}-${s.attendance_id}`,
          attendance_id: s.attendance_id,
          work_date: s.work_date,
          shift_name: s.shift_name,
          scheduled_start: s.scheduled_start,
          scheduled_end: s.scheduled_end,
          check_in_time: s.check_in_time,
          check_out_time: s.check_out_time,
          minutes: Number(isLate ? s.late_minutes : s.early_minutes) || 0,
        }))
    : (lateRecords || [])
        .filter((r) => (isLate ? (r.late_minutes || 0) > 0 : (r.early_minutes || 0) > 0))
        .map((r, idx) => ({
          key: `lr-${kind}-${r.attendance_id ?? r.work_date}-${idx}`,
          attendance_id: r.attendance_id,
          work_date: r.work_date,
          shift_name: r.shift_name,
          check_in_time: r.check_in_time,
          check_out_time: r.check_out_time,
          minutes: Number(isLate ? r.late_minutes : r.early_minutes) || 0,
        }))

  const totalMinutes = sessions.reduce((sum, s) => sum + s.minutes, 0)
  const labelPrefix = isLate ? 'Đi trễ:' : 'Về sớm:'

  if (sessions.length === 0) {
    return (
      <span className="payslip-stats-footer-item">
        <span>{labelPrefix}</span>
        <strong>0 lần · 0p</strong>
      </span>
    )
  }

  const penalizedCount = isLate ? sessions.filter((s) => s.minutes > grace).length : 0
  const graceCount = isLate ? sessions.length - penalizedCount : 0

  const handleTriggerEnter = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
    if (isPinned || isHoverOpen) return
    openTimerRef.current = window.setTimeout(() => {
      updatePosition()
      setIsHoverOpen(true)
      openTimerRef.current = null
    }, delayMs)
  }

  const handlePopoverEnter = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
  }

  const handleMouseLeave = () => {
    if (openTimerRef.current !== null) {
      window.clearTimeout(openTimerRef.current)
      openTimerRef.current = null
    }
    if (isPinned) return
    closeTimerRef.current = window.setTimeout(() => {
      setIsHoverOpen(false)
      closeTimerRef.current = null
    }, 180)
  }

  const handleTogglePin = () => {
    clearTimers()
    if (isPinned) {
      setIsPinned(false)
      setIsHoverOpen(false)
    } else {
      updatePosition()
      setIsPinned(true)
      setIsHoverOpen(true)
    }
  }

  const handleJumpToSession = (e: React.MouseEvent, session: ViolationSession) => {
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
    clearTimers()
    setIsPinned(false)
    setIsHoverOpen(false)
    navigate(`${canOpenAttendanceManagement ? '/attendance' : '/my-attendance'}?${params.toString()}`)
  }

  return (
    <div
      ref={wrapRef}
      className={`payslip-stats-footer-item payslip-delayed-hover-wrap ${isVisible ? 'is-open' : ''} ${isPinned ? 'is-pinned' : ''}`}
      onMouseEnter={handleTriggerEnter}
      onMouseLeave={handleMouseLeave}
      onClick={handleTogglePin}
    >
      <span className="payslip-item-hover-label" title="Giữ chuột 1 giây hoặc nhấp để xem chi tiết các ca liên quan">
        <span>{labelPrefix} </span>
        <strong style={{ color: 'var(--status-error)' }}>
          {sessions.length} lần · {totalMinutes}p
        </strong>
      </span>

      {isVisible && createPortal(
        <div
          ref={popoverRef}
          className={`payslip-item-tooltip-box payslip-tooltip-portal is-open ${isPinned ? 'is-pinned' : ''}`}
          style={{
            position: 'fixed',
            top: `${coords.top}px`,
            left: `${coords.left}px`,
            width: `${coords.width}px`,
            minWidth: 0,
            maxWidth: 'calc(100vw - 24px)',
          }}
          onMouseEnter={handlePopoverEnter}
          onMouseLeave={handleMouseLeave}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="payslip-item-tooltip-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span>{isLate ? 'Chi tiết các ca đi trễ' : 'Chi tiết các ca về sớm'}</span>
            {isPinned ? (
              <button
                type="button"
                className="payslip-tooltip-close-btn"
                onClick={(e) => {
                  e.stopPropagation()
                  clearTimers()
                  setIsPinned(false)
                  setIsHoverOpen(false)
                }}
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
            <div className="payslip-item-tooltip-row">
              <span className="payslip-tooltip-row-label">Tổng cộng:</span>
              <span className="payslip-tooltip-row-val" style={{ color: 'var(--status-error)', fontWeight: 700 }}>
                {sessions.length} lần · {totalMinutes} phút
              </span>
            </div>
            {isLate && (
              <div className="payslip-item-tooltip-row payslip-tooltip-subrow" style={{ paddingLeft: 0, justifyContent: 'flex-start' }}>
                <span>
                  {penalizedCount > 0 ? `${penalizedCount} lần quá ân hạn (> ${grace}′)` : 'Không có lần quá ân hạn'}
                  {graceCount > 0 ? ` · ${graceCount} lần trong ân hạn (≤ ${grace}′, miễn phạt)` : ''}
                </span>
              </div>
            )}

            <div className="payslip-tooltip-late-box">
              <div className="payslip-tooltip-late-header">
                <span>{isLate ? 'Danh sách các ca đi trễ:' : 'Danh sách các ca về sớm:'}</span>
                <span className="payslip-tooltip-late-badge">{sessions.length} ca</span>
              </div>
              <div className="payslip-tooltip-late-list" style={{ maxHeight: '220px' }}>
                {sessions.map((s) => (
                  <button
                    key={s.key}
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
                    <span className="payslip-tooltip-late-val">
                      {isLate
                        ? `Đi trễ ${s.minutes} phút ${s.minutes > grace ? `(quá ân hạn ${grace}′)` : `(trong ân hạn ${grace}′, miễn phạt)`}`
                        : `Về sớm ${s.minutes} phút`}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>,
        document.body
      )}
    </div>
  )
}

/**
 * Hover / nhấp ghim giải trình mục "Vắng không phép" ở dòng footer Subform:
 * Phân biệt rõ ngày vắng không phép thực tế (ABSENT, có phạt) với các ngày không tính công
 * do mới vào làm giữa tháng, nghỉ việc giữa tháng, ngày lễ trong kỳ thai sản, hoặc kỳ đang chạy (0 đ phạt).
 */
export function AbsentDaysHoverItem({
  payroll,
  delayMs = 250,
}: {
  payroll: any
  delayMs?: number
}) {
  const navigate = useNavigate()
  const { user } = useAuth()
  const wrapRef = useRef<HTMLDivElement>(null)
  const popoverRef = useRef<HTMLDivElement>(null)
  const openTimerRef = useRef<number | null>(null)
  const closeTimerRef = useRef<number | null>(null)
  const [isHoverOpen, setIsHoverOpen] = useState(false)
  const [isPinned, setIsPinned] = useState(false)
  const [coords, setCoords] = useState<{ top: number; left: number; width: number }>({
    top: 0,
    left: 12,
    width: 420,
  })

  const canOpenAttendanceManagement = canAccessPath('/attendance', user)
  const canOpenPersonalAttendance = canAccessPath('/my-attendance', user)
  const canJumpToAttendance = canOpenAttendanceManagement || canOpenPersonalAttendance
  const jumpTargetLabel = canOpenAttendanceManagement ? 'Quản lý công' : 'Bảng công cá nhân'

  const clearTimers = () => {
    if (openTimerRef.current !== null) {
      window.clearTimeout(openTimerRef.current)
      openTimerRef.current = null
    }
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
  }

  const updatePosition = () => {
    const rect = wrapRef.current?.getBoundingClientRect()
    if (!rect) return
    const margin = 12
    const boxWidth = Math.min(440, window.innerWidth - margin * 2)
    const clampedLeft = Math.max(margin, Math.min(rect.left, window.innerWidth - boxWidth - margin))
    const estimatedHeight = popoverRef.current?.offsetHeight || 260
    const spaceBelow = window.innerHeight - rect.bottom - margin
    const top =
      spaceBelow >= Math.min(estimatedHeight, 220) || spaceBelow >= rect.top - margin
        ? Math.min(rect.bottom + 6, window.innerHeight - margin - 120)
        : Math.max(margin, rect.top - estimatedHeight - 6)
    setCoords({ top, left: clampedLeft, width: boxWidth })
  }

  useEffect(() => () => clearTimers(), [])

  const isVisible = isPinned || isHoverOpen

  useEffect(() => {
    if (!isVisible) return
    updatePosition()
    const handleReposition = () => updatePosition()
    window.addEventListener('resize', handleReposition)
    window.addEventListener('scroll', handleReposition, true)
    return () => {
      window.removeEventListener('resize', handleReposition)
      window.removeEventListener('scroll', handleReposition, true)
    }
  }, [isVisible])

  useEffect(() => {
    if (!isPinned) return
    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as Node
      if (
        wrapRef.current && !wrapRef.current.contains(target) &&
        (!popoverRef.current || !popoverRef.current.contains(target))
      ) {
        setIsPinned(false)
        setIsHoverOpen(false)
      }
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsPinned(false)
        setIsHoverOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleClickOutside)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isPinned])

  const confirmedDays = Number(payroll?.confirmed_absent_days ?? 0)
  const confirmedDates: string[] = Array.isArray(payroll?.confirmed_absent_dates)
    ? payroll.confirmed_absent_dates
    : []
  const totalMissing = Number(payroll?.absent_days ?? 0)
  const preJoinDays = Number(payroll?.pre_join_days ?? 0)
  const postResignDays = Number(payroll?.post_resign_days ?? 0)
  const matDays = Number(payroll?.maternity_leave_days ?? 0)
  const nonViolationDays = Math.max(0, Math.round((totalMissing - confirmedDays) * 100) / 100)
  const preJoinShown = Math.min(nonViolationDays, preJoinDays)
  const afterPre = Math.max(0, Math.round((nonViolationDays - preJoinShown) * 100) / 100)
  const postResignShown = Math.min(afterPre, postResignDays)
  const afterResign = Math.max(0, Math.round((afterPre - postResignShown) * 100) / 100)

  const now = new Date()
  const currentPeriod = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
  const periodStr = String(payroll?.salary_period || '').slice(0, 7)
  const isOngoingPeriod = payroll?.payment_status === 'DRAFT' && !!periodStr && periodStr >= currentPeriod
  const absentPenalty = Number(payroll?.absent_penalty_deduction ?? 0)

  if (confirmedDays === 0 && nonViolationDays === 0) {
    return (
      <span className="payslip-stats-footer-item">
        <span>Vắng không phép:</span>
        <strong>0 ngày</strong>
      </span>
    )
  }

  let inlineNote = ''
  if (nonViolationDays > 0) {
    if (preJoinShown > 0 && postResignShown === 0) {
      inlineNote = `(mới vào làm ${formatDate(payroll?.join_date)}: ${preJoinShown} ngày chưa tính công)`
    } else if (postResignShown > 0 && preJoinShown === 0) {
      inlineNote = `(nghỉ việc ${formatDate(payroll?.resignation_date)}: ${postResignShown} ngày không tính công)`
    } else if (preJoinShown > 0 && postResignShown > 0) {
      inlineNote = `(+${nonViolationDays} ngày ngoài thời gian làm việc)`
    } else if (matDays > 0) {
      inlineNote = `(ngày lễ trong kỳ TS: ${afterResign} ngày)`
    } else if (isOngoingPeriod) {
      inlineNote = `(chưa đến ngày công: ${afterResign} ngày)`
    } else {
      inlineNote = `(không tính công khác: ${afterResign} ngày)`
    }
  }

  const handleTriggerEnter = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
    if (isPinned || isHoverOpen) return
    openTimerRef.current = window.setTimeout(() => {
      updatePosition()
      setIsHoverOpen(true)
      openTimerRef.current = null
    }, delayMs)
  }

  const handlePopoverEnter = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
  }

  const handleMouseLeave = () => {
    if (openTimerRef.current !== null) {
      window.clearTimeout(openTimerRef.current)
      openTimerRef.current = null
    }
    if (isPinned) return
    closeTimerRef.current = window.setTimeout(() => {
      setIsHoverOpen(false)
      closeTimerRef.current = null
    }, 180)
  }

  const handleTogglePin = () => {
    clearTimers()
    if (isPinned) {
      setIsPinned(false)
      setIsHoverOpen(false)
    } else {
      updatePosition()
      setIsPinned(true)
      setIsHoverOpen(true)
    }
  }

  const handleJumpToDate = (e: React.MouseEvent, workDate: string) => {
    e.stopPropagation()
    if (!canJumpToAttendance) return
    const params = new URLSearchParams()
    if (periodStr) params.set('period', periodStr)
    if (workDate) params.set('work_date', String(workDate).slice(0, 10))
    if (canOpenAttendanceManagement && payroll?.employee_id) {
      params.set('employee_id', String(payroll.employee_id))
    }
    clearTimers()
    setIsPinned(false)
    setIsHoverOpen(false)
    navigate(`${canOpenAttendanceManagement ? '/attendance' : '/my-attendance'}?${params.toString()}`)
  }

  return (
    <div
      ref={wrapRef}
      className={`payslip-stats-footer-item payslip-delayed-hover-wrap ${isVisible ? 'is-open' : ''} ${isPinned ? 'is-pinned' : ''}`}
      onMouseEnter={handleTriggerEnter}
      onMouseLeave={handleMouseLeave}
      onClick={handleTogglePin}
    >
      <span className="payslip-item-hover-label" title="Rê chuột hoặc nhấp để xem chi tiết ngày vắng & ngày chưa tính công">
        <span>Vắng không phép: </span>
        <strong style={{ color: confirmedDays > 0 ? 'var(--status-error)' : undefined }}>
          {confirmedDays} ngày
        </strong>
        {inlineNote && (
          <span style={{ color: 'var(--text-secondary)', fontWeight: 400, marginLeft: '4px', fontSize: '11.5px' }}>
            {inlineNote}
          </span>
        )}
      </span>

      {isVisible && createPortal(
        <div
          ref={popoverRef}
          className={`payslip-item-tooltip-box payslip-tooltip-portal is-open ${isPinned ? 'is-pinned' : ''}`}
          style={{
            position: 'fixed',
            top: `${coords.top}px`,
            left: `${coords.left}px`,
            width: `${coords.width}px`,
            minWidth: 0,
            maxWidth: 'calc(100vw - 24px)',
          }}
          onMouseEnter={handlePopoverEnter}
          onMouseLeave={handleMouseLeave}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="payslip-item-tooltip-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span>Giải trình ngày vắng & ngày không tính công</span>
            {isPinned ? (
              <button
                type="button"
                className="payslip-tooltip-close-btn"
                onClick={(e) => {
                  e.stopPropagation()
                  clearTimers()
                  setIsPinned(false)
                  setIsHoverOpen(false)
                }}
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
            <div className="payslip-item-tooltip-row">
              <span className="payslip-tooltip-row-label">1. Vắng không phép (<code>ABSENT</code>):</span>
              <span className="payslip-tooltip-row-val" style={{ color: confirmedDays > 0 ? 'var(--status-error)' : 'var(--status-success)', fontWeight: 700 }}>
                {confirmedDays} ngày {confirmedDays > 0 ? `(-${formatCurrency(absentPenalty)})` : '(0 đ phạt)'}
              </span>
            </div>

            {confirmedDates.length > 0 ? (
              <div className="payslip-tooltip-late-box">
                <div className="payslip-tooltip-late-header">
                  <span>Các ngày bị ghi nhận vắng không phép:</span>
                  <span className="payslip-tooltip-late-badge">{confirmedDates.length} ngày</span>
                </div>
                <div className="payslip-tooltip-late-list" style={{ maxHeight: '160px' }}>
                  {confirmedDates.map((d) => (
                    <button
                      key={d}
                      type="button"
                      className={`payslip-tooltip-late-row ${canJumpToAttendance ? 'payslip-tooltip-late-row-link' : ''}`}
                      onClick={(e) => handleJumpToDate(e, d)}
                      disabled={!canJumpToAttendance}
                      title={canJumpToAttendance ? `Bấm để mở công ngày ${formatDate(d)} bên ${jumpTargetLabel}` : undefined}
                    >
                      <span className="payslip-tooltip-late-top">
                        <span className="payslip-tooltip-late-date">
                          • <strong>{formatDate(d)}</strong> — Trạng thái: Vắng không phép (ABSENT)
                        </span>
                        {canJumpToAttendance && (
                          <span className="payslip-tooltip-late-jump">Xem công ↗</span>
                        )}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="payslip-item-tooltip-row payslip-tooltip-subrow" style={{ paddingLeft: 0, justifyContent: 'flex-start' }}>
                <span>Không phát sinh phạt vắng không phép (0 đ).</span>
              </div>
            )}

            {nonViolationDays > 0 && (
              <>
                <div className="payslip-calc-tooltip-divider" />
                <div className="payslip-item-tooltip-row">
                  <span className="payslip-tooltip-row-label">2. Không tính công (0 đ phạt):</span>
                  <span className="payslip-tooltip-row-val" style={{ fontWeight: 700, color: 'var(--text-primary)' }}>
                    {nonViolationDays} ngày
                  </span>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', fontSize: '12px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                  {preJoinShown > 0 && (
                    <div>
                      • <strong style={{ color: 'var(--text-primary)' }}>Mới vào làm ngày {formatDate(payroll?.join_date)}:</strong>{' '}
                      {preJoinShown} ngày làm việc từ đầu tháng đến trước ngày nhận việc không tính công (chỉ giảm lương cơ bản theo ngày, <strong>0 đ phạt</strong>).
                    </div>
                  )}
                  {postResignShown > 0 && (
                    <div>
                      • <strong style={{ color: 'var(--text-primary)' }}>Nghỉ việc ngày {formatDate(payroll?.resignation_date)}:</strong>{' '}
                      {postResignShown} ngày làm việc sau ngày nghỉ việc không tính công (<strong>0 đ phạt</strong>).
                    </div>
                  )}
                  {afterResign > 0 && matDays > 0 && (
                    <div>
                      • {afterResign} ngày lễ nằm trong kỳ nghỉ thai sản trọn tháng không tính công công ty (đã hưởng chế độ BHXH, <strong>0 đ phạt</strong>).
                    </div>
                  )}
                  {afterResign > 0 && matDays <= 0 && isOngoingPeriod && (
                    <div>
                      • {afterResign} ngày làm việc còn lại của kỳ đang chạy chưa phát sinh chấm công (<strong>0 đ phạt</strong>).
                    </div>
                  )}
                  {afterResign > 0 && matDays <= 0 && !isOngoingPeriod && (
                    <div>
                      • {afterResign} ngày thiếu dữ liệu chấm công (không gắn trạng thái <code>ABSENT</code>, <strong>0 đ phạt</strong>).
                    </div>
                  )}
                </div>
              </>
            )}

            <div className="payslip-calc-tooltip-divider" />
            <div style={{ fontSize: '11.5px', color: 'var(--text-secondary)' }}>
              Phân biệt: Nghỉ có phép không lương ({payroll?.unpaid_leave_days ?? 0} ngày) chỉ không tính ngày công (0 đ phạt); chỉ bản ghi chấm công <code>ABSENT</code> mới bị phạt quy chế.
            </div>
          </div>
        </div>,
        document.body
      )}
    </div>
  )
}

const PROJECT_STATUS_LABEL_MAP: Record<string, string> = {
  IN_PROGRESS: 'Đang thực hiện',
  ACTIVE: 'Đang thực hiện',
  PLANNING: 'Đang lên kế hoạch',
  COMPLETED: 'Hoàn thành',
  CANCELLED: 'Đã hủy',
}

export function ProjectAllowanceHoverItem({
  payroll,
  preferPersonal = false,
}: {
  payroll: any
  preferPersonal?: boolean
}) {
  const navigate = useNavigate()
  const { user } = useAuth()
  const [isPinned, setIsPinned] = useState(false)
  const wrapRef = useRef<HTMLDivElement>(null)

  const canOpenManageProjects = canAccessPath('/projects', user)
  const canOpenMyProjects = canAccessPath('/my-projects', user)
  const targetBase = preferPersonal
    ? (canOpenMyProjects ? '/my-projects' : (canOpenManageProjects ? '/projects' : null))
    : (canOpenManageProjects ? '/projects' : (canOpenMyProjects ? '/my-projects' : null))
  const targetLabel = targetBase === '/projects' ? 'Quản lý dự án' : 'Dự án của tôi'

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

  const projectAllowance = Number(payroll?.project_allowance) || 0
  const items: PayrollProjectAllowanceItem[] = Array.isArray(payroll?.project_allowance_items)
    ? payroll.project_allowance_items
    : []
  const projectDetailNote = Array.isArray(payroll?.details)
    ? payroll.details.find((d: any) => d.item_code === 'PROJECT_ALLOWANCE')?.calculation_formula
    : null

  const handleJumpToProject = (e: React.MouseEvent, projectId?: number) => {
    e.stopPropagation()
    if (!targetBase) return
    setIsPinned(false)
    navigate(projectId ? `${targetBase}?project_id=${projectId}` : targetBase)
  }

  return (
    <div
      ref={wrapRef}
      className={`payslip-item-hover-wrap ${isPinned ? 'is-pinned' : ''}`}
      onClick={() => setIsPinned((prev) => !prev)}
    >
      <span
        className="payslip-item-hover-label"
        title="Di chuột hoặc nhấp để ghim chi tiết dự án & chuyển sang trang dự án"
      >
        Phụ cấp dự án
      </span>
      <div className="payslip-item-tooltip-bridge" />
      <div
        className={`payslip-item-tooltip-box payslip-item-tooltip-large ${isPinned ? 'is-pinned' : ''}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          className="payslip-item-tooltip-header"
          style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}
        >
          <span>Chi tiết phụ cấp tham gia dự án</span>
          {isPinned ? (
            <button
              type="button"
              className="payslip-tooltip-close-btn"
              onClick={(e) => {
                e.stopPropagation()
                setIsPinned(false)
              }}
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
          <div className="payslip-item-tooltip-row">
            <span className="payslip-tooltip-row-label">Tổng phụ cấp dự án:</span>
            <span className="payslip-tooltip-row-val" style={{ color: 'var(--status-success)', fontWeight: 700 }}>
              +{formatCurrency(projectAllowance)}
            </span>
          </div>

          {items.length > 0 ? (
            <>
              <div className="payslip-calc-tooltip-divider" />
              <div className="payslip-tooltip-late-box">
                <div className="payslip-tooltip-late-header">
                  <span>Dự án tham gia & chức vụ trong kỳ:</span>
                  <span className="payslip-tooltip-late-badge">{items.length} dự án</span>
                </div>
                <div className="payslip-tooltip-late-list">
                  {items.map((item) => {
                    const statusText = item.project_status
                      ? (PROJECT_STATUS_LABEL_MAP[item.project_status] || item.project_status)
                      : null
                    return (
                      <button
                        key={`${item.project_id}-${item.project_role}`}
                        type="button"
                        className={`payslip-tooltip-late-row ${targetBase ? 'payslip-tooltip-late-row-link' : ''}`}
                        onClick={(e) => handleJumpToProject(e, item.project_id)}
                        disabled={!targetBase}
                        title={targetBase ? `Bấm để mở dự án "${item.project_name}" bên ${targetLabel}` : undefined}
                      >
                        <span className="payslip-tooltip-late-top">
                          <span className="payslip-tooltip-late-date">
                            • <strong>{item.project_code ? `[${item.project_code}] ` : ''}{item.project_name}</strong>
                            {statusText ? ` · ${statusText}` : ''}
                          </span>
                          {targetBase && (
                            <span className="payslip-tooltip-late-jump">Xem dự án ↗</span>
                          )}
                        </span>
                        <span className="payslip-tooltip-late-val">
                          Chức vụ: <strong>{item.project_role_name || item.project_role}</strong>
                          {' · '}
                          Mức hưởng: +{formatCurrency(item.earned_amount)} ({item.tier_pct}% của {formatCurrency(item.monthly_allowance)})
                        </span>
                        {item.eff_start && item.eff_end && (
                          <span className="payslip-tooltip-late-val">
                            Hiệu lực trong kỳ: {formatDate(item.eff_start)} – {formatDate(item.eff_end)} ({item.active_days}/{item.month_days} ngày)
                          </span>
                        )}
                      </button>
                    )
                  })}
                </div>
              </div>
            </>
          ) : (
            <>
              <div className="payslip-item-tooltip-row">
                <span className="payslip-tooltip-row-label">Căn cứ:</span>
                <span className="payslip-tooltip-row-val">
                  {projectDetailNote || 'Vai trò thành viên dự án đang hoạt động'}
                </span>
              </div>
              {targetBase && (
                <div className="payslip-tooltip-late-box">
                  <button
                    type="button"
                    className="payslip-tooltip-late-row payslip-tooltip-late-row-link"
                    onClick={(e) => handleJumpToProject(e)}
                    title={`Bấm để mở trang ${targetLabel}`}
                  >
                    <span className="payslip-tooltip-late-top">
                      <span className="payslip-tooltip-late-date">Đi tới trang {targetLabel}</span>
                      <span className="payslip-tooltip-late-jump">Mở trang ↗</span>
                    </span>
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
