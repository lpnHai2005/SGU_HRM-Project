import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { ArrowUpRight, CalendarDays, Check, X } from 'lucide-react'
import { TablePagination, useClientPagination } from '../components/common/TablePagination'
import { api } from '../services/api'
import './MonthlyAttendanceCalendar.css'

const statuses = {
  NORMAL: { mark: '', label: 'Đi làm đúng giờ', tone: 'work' },
  LATE: { mark: 'T', label: 'Đi trễ', tone: 'time' },
  EARLY: { mark: 'S', label: 'Về sớm', tone: 'time' },
  LATE_EARLY: { mark: 'T/S', label: 'Đi trễ và về sớm', tone: 'time' },
  GRACE: { mark: 'Â', label: 'Đi trễ trong ân hạn', tone: 'grace' },
  LEAVE: { mark: 'P', label: 'Phép đã duyệt', tone: 'leave' },
  ABSENT: { mark: 'V', label: 'Vắng đã ghi nhận', tone: 'absent' },
  REVIEW: { mark: '!', label: 'Cần kiểm tra', tone: 'review' },
  PENDING: { mark: '·', label: 'Ca chưa kết thúc', tone: 'pending' },
  UNSCHEDULED: { mark: '—', label: 'Chưa xếp ca', tone: 'muted' },
  HOLIDAY: { mark: 'L', label: 'Ngày lễ, chưa xếp ca', tone: 'muted' },
  FUTURE: { mark: '—', label: 'Ngày chưa tới', tone: 'muted' },
} as const

type DayStatus = keyof typeof statuses
type CalendarDay = {
  status: DayStatus
  issues: string[]
  shifts: { schedule_id: number; shift_name: string; starts_at: string; ends_at: string }[]
  sessions: {
    attendance_id: number
    shift_name: string | null
    check_in_time: string | null
    check_out_time: string | null
    status: string
    late_minutes: number
    early_minutes: number
    is_grace_late: boolean
  }[]
  leaves: { request_id: number; type_name: string | null; is_paid: boolean }[]
}

interface CalendarEmployee {
  employee_id: number
  employee_code: string
  employee_name: string
  store_name: string | null
  calendar_days: Record<string, CalendarDay>
}

export interface AttendanceCalendarInfo {
  today: string
  holidays: Record<string, string>
}

const WEEKDAYS = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN']
const ABNORMAL = new Set<DayStatus>(['LATE', 'EARLY', 'LATE_EARLY', 'ABSENT', 'REVIEW'])
const timeFormat = new Intl.DateTimeFormat('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

function formatClock(time: string | null) {
  return time ? timeFormat.format(new Date(time)) : '—'
}

function dateLabel(value: string) {
  return value.split('-').reverse().join('/')
}

function Mark({ status }: { status: DayStatus }) {
  const style = statuses[status]
  return <span className={`attendance-day-mark is-${style.tone}`} aria-hidden="true">
    {status === 'NORMAL' ? <Check size={15} strokeWidth={2.6} /> : style.mark}
  </span>
}

function getCalendarDays(period: string, info: AttendanceCalendarInfo) {
  const [year, month] = period.split('-').map(Number)
  const dayCount = new Date(Date.UTC(year, month, 0)).getUTCDate()
  const firstWeekday = (new Date(Date.UTC(year, month - 1, 1)).getUTCDay() + 6) % 7
  return Array.from({ length: dayCount }, (_, i) => {
    const date = `${period}-${String(i + 1).padStart(2, '0')}`
    return { date, number: i + 1, weekday: (firstWeekday + i) % 7, holiday: info.holidays[date] }
  })
}

function statusFor(employee: CalendarEmployee, day: string, info: AttendanceCalendarInfo): DayStatus {
  return employee.calendar_days[day]?.status ?? (info.holidays[day] ? 'HOLIDAY' : day > info.today ? 'FUTURE' : 'UNSCHEDULED')
}

function dayLabel(day: string, status: DayStatus, info: AttendanceCalendarInfo) {
  return [dateLabel(day), info.holidays[day], statuses[status].label].filter(Boolean).join(' · ')
}

function AttendanceMonthGrid({ days, info, employee, selectedDate, onSelect }: {
  days: ReturnType<typeof getCalendarDays>
  info: AttendanceCalendarInfo
  employee: CalendarEmployee
  selectedDate: string | null
  onSelect: (date: string, button: HTMLButtonElement) => void
}) {
  return <div className="attendance-calendar-weeks" role="group" aria-label="Ngày trong tháng">
    {WEEKDAYS.map(day => <span className="attendance-calendar-weekday" key={day}>{day}</span>)}
    {Array.from({ length: days[0]?.weekday ?? 0 }, (_, i) => <span aria-hidden="true" key={`empty-${i}`} />)}
    {days.map(day => {
      const status = statusFor(employee, day.date, info)
      return <button type="button" key={day.date} className="attendance-calendar-cell"
        aria-label={dayLabel(day.date, status, info)} title={day.holiday}
        aria-current={day.date === info.today ? 'date' : undefined}
        aria-pressed={selectedDate === day.date}
        onClick={event => onSelect(day.date, event.currentTarget)}>
        <span>{day.number}{day.holiday && <span className="attendance-calendar-holiday"> Lễ</span>}</span><Mark status={status} />
      </button>
    })}
  </div>
}

interface EmployeeCalendarData {
  employee: CalendarEmployee
  info: AttendanceCalendarInfo
}

export function EmployeeAttendanceCalendarPanel({ employeeId, period, revision, selectedDate, onSelect }: {
  employeeId: number
  period: string
  revision: number
  selectedDate: string | null
  onSelect: (date: string) => void
}) {
  const [data, setData] = useState<EmployeeCalendarData | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    let active = true
    setData(null)
    setError('')
    api.get<{ employees: CalendarEmployee[]; calendar?: AttendanceCalendarInfo }>(
      '/operations/monthly-attendance', { period, employee_id: employeeId, detail: false, calendar: true },
    ).then(response => {
      if (!active) return
      const employee = response.employees.find(row => row.employee_id === employeeId)
      if (!employee || !response.calendar) {
        setError('Không có lịch công cho nhân viên trong kỳ đã chọn.')
        return
      }
      setData({ employee, info: response.calendar })
    }).catch(() => {
      if (active) setError('Không tải được lịch công.')
    })
    return () => { active = false }
  }, [employeeId, period, revision, retry])

  const [year, month] = period.split('-').map(Number)
  const selectedDay = data && selectedDate ? data.employee.calendar_days[selectedDate] : undefined

  return <aside className="att-detail-calendar-panel" id="employee-attendance-month" aria-labelledby="employee-attendance-month-heading">
    <h3 id="employee-attendance-month-heading">Lịch công tháng {month}/{year}</h3>
    {error ? <div className="att-detail-calendar-message">
      <p role="alert">{error}</p>
      <button type="button" className="btn btn-secondary btn-sm" onClick={() => setRetry(value => value + 1)}>Tải lại</button>
    </div> : data ? <>
      <AttendanceMonthGrid days={getCalendarDays(period, data.info)} info={data.info} employee={data.employee}
        selectedDate={selectedDate} onSelect={onSelect} />
      {selectedDate ? <div className="att-detail-calendar-selection" aria-live="polite">
        <strong>{dayLabel(selectedDate, statusFor(data.employee, selectedDate, data.info), data.info)}</strong>
        {selectedDay?.issues.map(issue => <p key={issue}>{issue}</p>)}
        {selectedDay?.sessions.length ? null : selectedDay?.shifts.map(shift => <p key={shift.schedule_id}>
          {shift.shift_name} · {formatClock(shift.starts_at)} – {formatClock(shift.ends_at)}
        </p>)}
      </div> : <p className="att-detail-calendar-message">Chọn một ngày để đối chiếu với bảng phiên.</p>}
    </> : <p role="status" className="att-detail-calendar-message">Đang tải lịch công…</p>}
  </aside>
}

interface CalendarProps {
  period: string
  info: AttendanceCalendarInfo
  employees: CalendarEmployee[]
  onOpenEmployee: (employeeId: number, date: string) => void
}

export function MonthlyAttendanceCalendar({ period, info, employees, onOpenEmployee }: CalendarProps) {
  const [abnormalOnly, setAbnormalOnly] = useState(false)
  const [employeeId, setEmployeeId] = useState<number>()
  const [selected, setSelected] = useState<{ employeeId: number; date: string } | null>(null)
  const [gridFocus, setGridFocus] = useState<{ employeeId: number; date: string } | null>(null)
  const detailRef = useRef<HTMLElement>(null)
  const cellRef = useRef<HTMLButtonElement>(null)
  const filtered = abnormalOnly
    ? employees.filter(employee => Object.values(employee.calendar_days).some(day => ABNORMAL.has(day.status)))
    : employees
  const mobileEmployee = filtered.find(employee => employee.employee_id === employeeId) ?? filtered[0]
  const { pageItems, paginationProps } = useClientPagination(filtered, `${abnormalOnly}|${employees.map(e => e.employee_id).join(',')}`, 10)
  const focusedCell = gridFocus && pageItems.some(e => e.employee_id === gridFocus.employeeId) ? gridFocus : null
  const [year, month] = period.split('-').map(Number)
  const days = getCalendarDays(period, info)
  const selectedEmployee = selected && filtered.find(employee => employee.employee_id === selected.employeeId)
  const selectedDay = selected && selectedEmployee ? selectedEmployee.calendar_days[selected.date] : undefined

  useEffect(() => {
    if (selected && selectedEmployee) detailRef.current?.focus()
  }, [selected, selectedEmployee])

  function selectDay(employee: CalendarEmployee, day: string, button: HTMLButtonElement) {
    cellRef.current = button
    setSelected({ employeeId: employee.employee_id, date: day })
  }

  function closeDay() {
    setSelected(null)
    cellRef.current?.focus()
  }

  function moveGridFocus(event: KeyboardEvent<HTMLButtonElement>, row: number, column: number) {
    const offsets: Record<string, [number, number]> = { ArrowRight: [0, 1], ArrowLeft: [0, -1], ArrowDown: [1, 0], ArrowUp: [-1, 0] }
    const offset = offsets[event.key]
    if (!offset) return
    event.preventDefault()
    const table = event.currentTarget.closest('table')
    table?.querySelector<HTMLButtonElement>(`[data-cell="${row + offset[0]}-${column + offset[1]}"]`)?.focus()
  }

  return (
    <section className="card attendance-calendar" aria-labelledby="attendance-calendar-heading">
      <header className="attendance-calendar-header">
        <div>
          <h2 id="attendance-calendar-heading">Bảng công tháng {month}/{year}</h2>
          <p>{filtered.length} nhân viên · {days.length} ngày</p>
        </div>
        <label className="attendance-calendar-filter">
          <input type="checkbox" checked={abnormalOnly} onChange={event => {
            setAbnormalOnly(event.target.checked)
            setSelected(null)
          }} />
          Có bất thường
        </label>
      </header>
      <ul className="attendance-calendar-legend" aria-label="Chú giải bảng công">
        <li><Mark status="NORMAL" /> Đúng giờ</li>
        <li><Mark status="LATE_EARLY" /> Trễ / về sớm</li>
        <li><Mark status="GRACE" /> Trong ân hạn</li>
        <li><Mark status="LEAVE" /> Nghỉ phép</li>
        <li><Mark status="ABSENT" /> Vắng</li>
        <li><Mark status="REVIEW" /> Cần kiểm tra</li>
        <li><Mark status="PENDING" /> Chờ kết thúc ca</li>
        <li><Mark status="HOLIDAY" /> Lễ, chưa xếp ca</li>
        <li><Mark status="UNSCHEDULED" /> Chưa xếp ca / ngày chưa tới</li>
      </ul>

      {filtered.length === 0 ? (
        <p className="attendance-calendar-empty" role="status">
          {abnormalOnly ? 'Không có nhân viên có bất thường trong danh sách đang xem.' : 'Không có nhân viên phù hợp với bộ lọc.'}
        </p>
      ) : (
        <>
          <div className="attendance-calendar-desktop">
            <div className="attendance-calendar-scroll" role="region" aria-label="Bảng công theo ngày">
              <table className="attendance-calendar-table">
                <thead>
                  <tr>
                    <th scope="col">Nhân viên</th>
                    {days.map(day => <th scope="col" key={day.date} data-sunday={day.weekday === 6} data-holiday={!!day.holiday}
                      title={day.holiday} aria-label={day.holiday ? `${WEEKDAYS[day.weekday]}, ${dateLabel(day.date)} · Ngày lễ · ${day.holiday}` : undefined}
                      aria-current={day.date === info.today ? 'date' : undefined}>
                      <span>{WEEKDAYS[day.weekday]}</span>
                      <strong>{String(day.number).padStart(2, '0')}</strong>
                      {day.holiday && <span className="attendance-calendar-holiday">Lễ</span>}
                    </th>)}
                  </tr>
                </thead>
                <tbody>
                  {pageItems.map((employee, row) => <tr key={employee.employee_id}>
                    <th scope="row">
                      <strong title={employee.employee_name}>{employee.employee_name}</strong>
                      <span>{[employee.employee_code, employee.store_name].filter(Boolean).join(' · ')}</span>
                    </th>
                    {days.map((day, column) => {
                      const status = statusFor(employee, day.date, info)
                      const label = `${employee.employee_name}, ${dayLabel(day.date, status, info)}`
                      const tabbable = focusedCell ? focusedCell.employeeId === employee.employee_id && focusedCell.date === day.date : row === 0 && column === 0
                      return <td key={day.date} data-sunday={day.weekday === 6} data-holiday={!!day.holiday}>
                        <button type="button" className="attendance-calendar-cell" data-cell={`${row}-${column}`} tabIndex={tabbable ? 0 : -1}
                          aria-label={label} title={label} aria-pressed={selected?.employeeId === employee.employee_id && selected.date === day.date}
                          onFocus={() => setGridFocus({ employeeId: employee.employee_id, date: day.date })}
                          onKeyDown={event => moveGridFocus(event, row, column)}
                          onClick={event => selectDay(employee, day.date, event.currentTarget)}>
                          <Mark status={status} />
                        </button>
                      </td>
                    })}
                  </tr>)}
                </tbody>
              </table>
            </div>
            <TablePagination {...paginationProps} />
          </div>

          <div className="attendance-calendar-mobile">
            <label>
              <span className="form-label">Nhân viên</span>
              <select className="form-select" value={mobileEmployee.employee_id} onChange={event => {
                setEmployeeId(Number(event.target.value))
                setSelected(null)
              }}>
                {filtered.map(employee => <option value={employee.employee_id} key={employee.employee_id}>{employee.employee_name} · {employee.employee_code}</option>)}
              </select>
            </label>
            <AttendanceMonthGrid days={days} info={info} employee={mobileEmployee}
              selectedDate={selected?.employeeId === mobileEmployee.employee_id ? selected.date : null}
              onSelect={(date, button) => selectDay(mobileEmployee, date, button)} />
          </div>
        </>
      )}

      {selected && selectedEmployee && (
        <section className="attendance-calendar-detail" ref={detailRef} tabIndex={-1} aria-labelledby="attendance-calendar-detail-heading"
          onKeyDown={event => { if (event.key === 'Escape') closeDay() }}>
          <header>
            <div>
              <p><CalendarDays size={15} /> {dateLabel(selected.date)}</p>
              <h3 id="attendance-calendar-detail-heading">{selectedEmployee.employee_name}</h3>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" aria-label="Đóng chi tiết ngày" onClick={closeDay}><X size={16} /></button>
          </header>
          <p className="attendance-calendar-day-status">
            <Mark status={statusFor(selectedEmployee, selected.date, info)} />
            <strong>{statuses[statusFor(selectedEmployee, selected.date, info)].label}</strong>
            {info.holidays[selected.date] && <span>· {info.holidays[selected.date]}</span>}
          </p>
          {selectedDay?.issues.length ? <ul className="attendance-calendar-issues">{selectedDay.issues.map(issue => <li key={issue}>{issue}</li>)}</ul> : null}
          {selectedDay && <div className="attendance-calendar-detail-grid">
            <div>
              <h4>Ca được xếp</h4>
              {selectedDay.shifts.length ? <ul>
                {selectedDay.shifts.map(shift => <li key={shift.schedule_id}>{shift.shift_name} · {formatClock(shift.starts_at)} – {formatClock(shift.ends_at)}</li>)}
              </ul> : <p>Chưa xếp ca</p>}
            </div>
            <div>
              <h4>Giờ vào / ra</h4>
              {selectedDay.sessions.length ? <ul>
                {selectedDay.sessions.map(session => <li key={session.attendance_id}>
                  {session.shift_name || 'Lượt chấm công'} · {session.status === 'ABSENT' ? 'Vắng' : `${formatClock(session.check_in_time)} – ${formatClock(session.check_out_time)}`}
                  {session.late_minutes > 0 && ` · Trễ ${session.late_minutes} phút${session.is_grace_late ? ' (ân hạn)' : ''}`}
                  {session.early_minutes > 0 && ` · Sớm ${session.early_minutes} phút`}
                </li>)}
              </ul> : <p>Chưa có lượt chấm công</p>}
            </div>
            {selectedDay.leaves.length > 0 && <div>
              <h4>Phép đã duyệt</h4>
              <ul>{selectedDay.leaves.map(leave => <li key={leave.request_id}>{leave.type_name || 'Nghỉ phép'} · {leave.is_paid ? 'Có lương' : 'Không lương'}</li>)}</ul>
            </div>}
          </div>}
          {selectedDay && (selectedDay.shifts.length > 0 || selectedDay.sessions.length > 0) && <button type="button" className="btn btn-secondary btn-sm"
            onClick={() => onOpenEmployee(selectedEmployee.employee_id, selected.date)}>
            Mở chi tiết đối soát <ArrowUpRight size={14} />
          </button>}
        </section>
      )}
    </section>
  )
}
