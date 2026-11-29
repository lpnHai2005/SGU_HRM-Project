import { useEffect, useMemo, useState, useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'
import { EmptyState } from '../components/common/EmptyState'
import { Icons } from '../components/common/Icons'
import { DatePicker } from '../components/common/DatePicker'
import { employeeApi, overtimeRequestApi, workScheduleApi } from '../services/api'
import { WorkScheduleDrawer } from '../components/schedule/WorkScheduleDrawer'
import { OvertimeRequestDrawer } from '../components/schedule/OvertimeRequestDrawer'
import { overtimeStatusClass, overtimeStatusLabel } from '../components/schedule/overtimeDisplay'
import { WorkScheduleCalendar } from '../components/schedule/WorkScheduleCalendar'
import { ShiftTemplateModal } from '../components/schedule/ShiftTemplateModal'
import { normalizeText } from '../utils/searchConditions'
import type { EmployeeOption, Lookups, OvertimeRequest, WorkSchedule, WorkScheduleQuery, WorkScheduleWrite } from '../types'
import './WorkSchedulesPage.css'

type ViewMode = 'month' | 'week' | 'day' | 'table'

type DialogState =
  | { action: 'edit'; schedule: WorkSchedule }
  | { action: 'cancel'; schedule: WorkSchedule }
  | null

const localDate = (date: Date) => {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const today = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Ho_Chi_Minh' })

const displayDate = (value: string) => new Date(`${value}T00:00:00`).toLocaleDateString('vi-VN')
const displayTime = (value: string) => value.slice(0, 5)
const nextSunday = (value: string) => {
  const date = new Date(`${value}T12:00:00`)
  date.setDate(date.getDate() + ((7 - date.getDay()) % 7))
  return localDate(date)
}

function moveDate(value: string, view: ViewMode, direction: number) {
  const [year, month, day] = value.split('-').map(Number)
  const date = new Date(year, month - 1, day)
  if (view === 'day') date.setDate(date.getDate() + direction)
  if (view === 'week' || view === 'table') date.setDate(date.getDate() + direction * 7)
  if (view === 'month') {
    const targetMonth = new Date(year, month - 1 + direction, 1)
    const lastDay = new Date(targetMonth.getFullYear(), targetMonth.getMonth() + 1, 0).getDate()
    targetMonth.setDate(Math.min(day, lastDay))
    return localDate(targetMonth)
  }
  return localDate(date)
}

function periodLabel(value: string, view: ViewMode) {
  const date = new Date(`${value}T00:00:00`)
  if (view === 'day') return date.toLocaleDateString('vi-VN', { weekday: 'long', day: '2-digit', month: '2-digit', year: 'numeric' })
  if (view === 'month') return date.toLocaleDateString('vi-VN', { month: 'long', year: 'numeric' })
  const monday = new Date(date)
  monday.setDate(date.getDate() - ((date.getDay() + 6) % 7))
  const sunday = new Date(monday)
  sunday.setDate(monday.getDate() + 6)
  return `${monday.toLocaleDateString('vi-VN')} – ${sunday.toLocaleDateString('vi-VN')}`
}

function overtimePeriod(value: string, view: ViewMode) {
  const [year, month, day] = value.split('-').map(Number)
  const date = new Date(year, month - 1, day)
  if (view === 'day') return { date_from: value, date_to: value }
  if (view === 'month') {
    return { date_from: localDate(new Date(year, month - 1, 1)), date_to: localDate(new Date(year, month, 0)) }
  }
  date.setDate(date.getDate() - ((date.getDay() + 6) % 7))
  const monday = localDate(date)
  date.setDate(date.getDate() + 6)  // Tuần xoay ca T2 -> CN
  return { date_from: monday, date_to: localDate(date) }
}

export function WorkSchedulesPage({ user }: { user: any }) {
  const [searchParams] = useSearchParams()
  const urlEmployeeId = searchParams.get('employee_id')

  const roles: string[] = user?.roles || []
  const isStoreManager = roles.includes('STORE_MANAGER') && !roles.includes('ADMIN') && !roles.includes('HR_MANAGER') && !roles.includes('DIRECTOR')
  const canManage = roles.includes('DIRECTOR') || roles.includes('HR_MANAGER') || roles.includes('STORE_MANAGER')
  const canCreateOvertime = roles.includes('STORE_MANAGER') && !roles.includes('HR_MANAGER')

  const [selectedDate, setSelectedDate] = useState(today)
  const [view, setView] = useState<ViewMode>('week')
  const [employeeFilter, setEmployeeFilter] = useState(urlEmployeeId || '')
  const [employeeSearch, setEmployeeSearch] = useState('')
  const [departmentFilter, setDepartmentFilter] = useState('')
  const [positionFilter, setPositionFilter] = useState('')
  const [shiftFilter, setShiftFilter] = useState('')
  const [storeFilter, setStoreFilter] = useState(isStoreManager && user?.store_id ? String(user.store_id) : '')
  const [includeCancelled, setIncludeCancelled] = useState(false)
  // Lịch phân ca luôn hiển thị đủ 7 ngày T2 -> CN (xoay ca, bắt buộc 1 ngày OFF/tuần).
  const showSunday = true
  const [shiftCatalogOpen, setShiftCatalogOpen] = useState(false)
  const canEditShiftCatalog = roles.includes('DIRECTOR') || roles.includes('HR_MANAGER')
  const canViewShiftCatalog = canEditShiftCatalog || roles.includes('ADMIN') || roles.includes('STORE_MANAGER')

  const [schedules, setSchedules] = useState<WorkSchedule[]>([])
  const [overtimeRequests, setOvertimeRequests] = useState<OvertimeRequest[]>([])
  const [employees, setEmployees] = useState<EmployeeOption[]>([])
  const [lookups, setLookups] = useState<Lookups | null>(null)
  const [dialog, setDialog] = useState<DialogState>(null)
  const [cancelFixedScope, setCancelFixedScope] = useState<'day_only' | 'stop_rule'>('day_only')
  const [editFixedScope, setEditFixedScope] = useState<'day_only' | 'future'>('day_only')
  const [effectiveDate, setEffectiveDate] = useState(today)
  const [fixedWeekdays, setFixedWeekdays] = useState('1,2,3,4,5,6')
  const [fixedEndDate, setFixedEndDate] = useState<string | null>(null)
  const [fixedRuleStart, setFixedRuleStart] = useState<string | null>(null)
  const [form, setForm] = useState<WorkScheduleWrite | null>(null)
  const [reason, setReason] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [overtimeError, setOvertimeError] = useState('')
  const [notice, setNotice] = useState('')
  const [refresh, setRefresh] = useState(0)

  // Drawer state
  const [drawerState, setDrawerState] = useState<{
    isOpen: boolean
    mode: 'daily' | 'recurring'
    date?: string
    shiftId?: number
  }>({
    isOpen: false,
    mode: 'daily',
  })
  const [overtimeDrawerState, setOvertimeDrawerState] = useState<{
    isOpen: boolean
    date: string
    storeId?: number
    employeeId?: number
  }>({ isOpen: false, date: today() })

  // Load lookups and employees once
  useEffect(() => {
    let active = true
    Promise.all([employeeApi.getLookups(), employeeApi.getOptions()])
      .then(([lookupData, employeeData]) => {
        if (!active) return
        setLookups(lookupData)
        setEmployees(employeeData)
      })
      .catch((err: unknown) => {
        if (active) setError(`Không tải được danh mục lịch (GET /employees/metadata/lookups hoặc /employees/metadata/options): ${err instanceof Error ? err.message : 'Lỗi không xác định.'}`)
      })
    return () => { active = false }
  }, [])

  // Sync url param if provided
  useEffect(() => {
    if (urlEmployeeId) {
      setEmployeeFilter(urlEmployeeId)
      setEmployeeSearch('')
    }
  }, [urlEmployeeId])

  // Fetch schedules
  const fetchSchedules = useCallback(async () => {
    const params: WorkScheduleQuery = {
      day: selectedDate,
      view: view === 'table' ? 'week' : view,
      include_cancelled: includeCancelled,
      compact: view === 'month' || undefined,
    }
    if (employeeFilter) params.employee_id = Number(employeeFilter)
    if (departmentFilter) params.department_id = Number(departmentFilter)
    if (positionFilter) params.position_id = Number(positionFilter)
    if (shiftFilter) params.shift_id = Number(shiftFilter)
    if (storeFilter) params.store_id = Number(storeFilter)

    return workScheduleApi.getAll(params)
  }, [selectedDate, view, employeeFilter, departmentFilter, positionFilter, shiftFilter, storeFilter, includeCancelled])

  useEffect(() => {
    let active = true
    setLoading(true)
    fetchSchedules()
      .then(rows => {
        if (active) {
          setSchedules(rows)
          setError('')
        }
      })
      .catch((err: unknown) => {
        if (active) setError(`Không tải được lịch làm việc (GET /work-schedules): ${err instanceof Error ? err.message : 'Lỗi không xác định.'}`)
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [fetchSchedules, refresh])

  useEffect(() => {
    let active = true
    const range = overtimePeriod(selectedDate, view)
    const params: { date_from: string; date_to: string; store_id?: number; employee_id?: number; limit: number } = { ...range, limit: 200 }
    if (storeFilter) params.store_id = Number(storeFilter)
    if (employeeFilter) params.employee_id = Number(employeeFilter)
    overtimeRequestApi.list(params)
      .then(rows => { if (active) { setOvertimeRequests(rows); setOvertimeError('') } })
      .catch((err: unknown) => { if (active) setOvertimeError(err instanceof Error ? err.message : 'Không tải được đăng ký OT.') })
    return () => { active = false }
  }, [selectedDate, view, storeFilter, employeeFilter, refresh])

  const search = normalizeText(employeeSearch)
  const matchesEmployee = useCallback((row: { employee_name: string; employee_code?: string | null }) =>
    normalizeText(row.employee_name).includes(search) || normalizeText(row.employee_code).includes(search),
  [search])
  const matchingSchedules = useMemo(
    () => search ? schedules.filter(matchesEmployee) : schedules,
    [schedules, search, matchesEmployee],
  )

  const sortedSchedules = useMemo(
    () => [...matchingSchedules].sort((a, b) =>
      a.work_date.localeCompare(b.work_date) ||
      a.start_time.localeCompare(b.start_time) ||
      a.employee_name.localeCompare(b.employee_name)
    ),
    [matchingSchedules],
  )
  const selectedEmployee = employees.find(employee => String(employee.employee_id) === employeeFilter)

  // Cảnh báo tuần T2–CN: vượt 48h công chuẩn hoặc không còn ngày OFF.
  const weeklyAlerts = useMemo(() => {
    if (view !== 'week' && view !== 'table') return []
    const byEmployee = new Map<number, { name: string; hours: number; days: Set<string> }>()
    for (const row of matchingSchedules) {
      if (row.cancelled_at) continue
      const item = byEmployee.get(row.employee_id) || { name: row.employee_name, hours: 0, days: new Set<string>() }
      item.hours += Number(row.work_hours || 0)
      item.days.add(row.work_date)
      byEmployee.set(row.employee_id, item)
    }
    return [...byEmployee.values()]
      .filter(item => item.hours > 48 || item.days.size > 6)
      .map(item => `${item.name}: ${item.days.size} ngày / ${item.hours}h${item.days.size > 6 ? ' (thiếu ngày OFF)' : ''}`)
  }, [matchingSchedules, view])

  const visibleOvertimeRequests = useMemo(() => overtimeRequests.filter(request => {
    const employee = employees.find(row => row.employee_id === request.employee_id)
    if (departmentFilter && employee?.department_id !== Number(departmentFilter)) return false
    if (positionFilter && employee?.position_id !== Number(positionFilter)) return false
    return !search || matchesEmployee({ ...request, employee_code: request.employee_code || employee?.employee_code })
  }), [overtimeRequests, employees, departmentFilter, positionFilter, search, matchesEmployee])

  const openDrawer = (mode: 'daily' | 'recurring', date?: string, shiftId?: number) => {
    setDrawerState({
      isOpen: true,
      mode,
      date: date || selectedDate,
      shiftId: shiftId || 1,
    })
  }

  const openOvertimeDrawer = (date = selectedDate, employeeId?: number, storeId?: number) => {
    setOvertimeDrawerState({
      isOpen: true,
      date,
      storeId: storeId || (storeFilter ? Number(storeFilter) : isStoreManager ? Number(user?.store_id) : undefined),
      employeeId,
    })
  }

  const closeDrawer = () => {
    setDrawerState(prev => ({ ...prev, isOpen: false }))
  }

  const handleDrawerSuccess = (msg: string) => {
    setNotice(msg)
    // Reload schedules without resetting filter or view state
    setRefresh(v => v + 1)
  }

  const handleOvertimeSuccess = (msg: string) => {
    setNotice(msg)
    setRefresh(value => value + 1)
  }

  const beginEdit = (schedule: WorkSchedule) => {
    setForm({
      employee_id: schedule.employee_id,
      store_id: schedule.store_id,
      shift_id: schedule.shift_id,
      work_date: schedule.work_date,
      notes: schedule.notes || '',
      reason: '',
    })
    setReason('')
    setEditFixedScope('day_only')
    setEffectiveDate(schedule.work_date >= today() ? schedule.work_date : today())
    setFixedWeekdays('1,2,3,4,5,6')
    setFixedEndDate(null)
    setFixedRuleStart(null)
    if (schedule.fixed_rule_id) {
      workScheduleApi.getFixedRules(schedule.employee_id).then(rules => {
        const rule = rules.find((item: any) => item.rule_id === schedule.fixed_rule_id)
        if (rule) {
          setFixedWeekdays(rule.weekdays || '1,2,3,4,5,6')
          setFixedEndDate(rule.end_date || null)
          setFixedRuleStart(rule.start_date || null)
        }
      }).catch(() => setError('Không tải được quy tắc ca cố định để chỉnh sửa.'))
    }
    setDialog({ action: 'edit', schedule })
    setNotice('')
  }

  const beginCancel = (schedule: WorkSchedule) => {
    setReason('')
    setCancelFixedScope('day_only')
    setEffectiveDate(schedule.work_date >= today() ? schedule.work_date : today())
    setDialog({ action: 'cancel', schedule })
    setNotice('')
  }

  const closeDialog = () => {
    if (saving) return
    setDialog(null)
    setForm(null)
    setReason('')
  }

  const submitDialog = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!dialog || reason.trim().length < 3) return
    setSaving(true)
    setError('')
    try {
      if (dialog.action === 'edit') {
        if (!form) return
        if (dialog.schedule.fixed_rule_id && editFixedScope === 'future') {
          await workScheduleApi.updateFixed(dialog.schedule.fixed_rule_id, {
            effective_date: effectiveDate,
            shift_id: form.shift_id,
            weekdays: fixedWeekdays,
            notes: form.notes || 'Phân ca nhân viên chính thức',
            end_date: fixedEndDate,
            reason: reason.trim(),
          })
          setNotice(`Đã cập nhật mọi ca cố định từ ${displayDate(effectiveDate)} trở đi.`)
        } else {
          const updated = await workScheduleApi.update(dialog.schedule.schedule_id, { ...form, reason: reason.trim() })
          const warnings = (updated.warnings || []).map(w => w.replace(/^[A-Z0-9_]+:\s*/, ''))
          setNotice('Đã cập nhật lịch làm việc của ngày được chọn.' + (warnings.length ? ` Lưu ý: ${warnings.join(' ')}` : ''))
        }
      } else {
        // Cancel action
        if (dialog.schedule.fixed_rule_id && cancelFixedScope === 'stop_rule') {
          // Stop entire fixed rule
          await workScheduleApi.stopFixed(dialog.schedule.fixed_rule_id, reason.trim(), effectiveDate)
          setNotice(`Đã dừng ca cố định từ ${displayDate(effectiveDate)}; giữ nguyên lịch sử đã chấm công.`)
        } else {
          // Cancel only this occurrence
          await workScheduleApi.cancel(dialog.schedule.schedule_id, reason.trim())
          setNotice('Đã hủy lịch làm việc cho ngày này. Lịch được giữ lại trong lịch sử đối chiếu.')
        }
      }
      setDialog(null)
      setForm(null)
      setReason('')
      setRefresh(v => v + 1)
    } catch (err: any) {
      const detail = err.response?.data?.detail
      setError(typeof detail === 'string' ? detail : (err.message || 'Không thể lưu thay đổi lịch.'))
    } finally {
      setSaving(false)
    }
  }

  const shiftOptions = lookups?.work_shifts || []
  const storeOptions = lookups?.stores || []

  return (
    <div className="page-container work-schedules-page">
      {/* Page Header */}
      <header className="page-header work-schedules-header">
        <div>
          <h1 className="page-title">Quản lý lịch làm việc</h1>
          <p className="page-subtitle">
            Phân công ca làm việc theo ngày và ca cố định; theo dõi thời khóa biểu qua lịch Tháng, Tuần, Ngày.
          </p>
        </div>
        {(canManage || canViewShiftCatalog) && (
          <div className="work-schedule-header-actions">
            {canViewShiftCatalog && (
              <button type="button" className="btn btn-secondary" onClick={() => setShiftCatalogOpen(true)}
                title="Xem/chỉnh khung giờ ca, nghỉ giữa ca và định mức giờ công">
                {Icons.clockOutline}<span>Danh mục ca</span>
              </button>
            )}
            {canManage && <>
            {canCreateOvertime && <button type="button" className="btn btn-secondary btn-overtime-register" onClick={() => openOvertimeDrawer(selectedDate)}>
              {Icons.clockOutline}<span>Đăng ký OT</span>
            </button>}
            <button
              type="button"
              className="btn btn-secondary btn-fixed-shift"
              onClick={() => openDrawer('recurring')}
              title="Thiết lập ca cố định lặp lại hằng tuần"
            >
              <span className="btn-icon-custom">{Icons.refresh}</span>
              <span>Ca cố định</span>
            </button>
            <button
              type="button"
              className="btn btn-primary btn-daily-shift"
              onClick={() => openDrawer('daily')}
              title="Phân ca làm việc theo ngày cụ thể"
            >
              <span className="btn-icon-custom">{Icons.plus}</span>
              <span>Phân ca</span>
            </button>
            </>}
          </div>
        )}
      </header>

      {/* Filter Section */}
      <section className="work-schedule-filters" aria-label="Bộ lọc lịch làm việc">
        <DatePicker
          key={selectedDate}
          value={selectedDate}
          label="Ngày tham chiếu"
          onChange={date => { setLoading(true); setSelectedDate(date) }}
        />

        {/* View Mode Selector */}
        <label className="form-group">
          <span className="form-label">Chế độ xem</span>
          <select
            className="form-select"
            value={view}
            onChange={event => { setLoading(true); setView(event.target.value as ViewMode) }}
          >
            <option value="week">Tuần (Thời khóa biểu)</option>
            <option value="month">Tháng</option>
            <option value="day">Ngày (Chi tiết ca)</option>
            <option value="table">Bảng danh sách</option>
          </select>
        </label>

        {/* Store Filter */}
        <label className="form-group">
          <span className="form-label">Cửa hàng</span>
          <select
            className="form-select"
            value={storeFilter}
            disabled={isStoreManager}
            onChange={event => { setLoading(true); setStoreFilter(event.target.value) }}
          >
            {!isStoreManager && <option value="">Tất cả cửa hàng</option>}
            {storeOptions
              .filter(store => !isStoreManager || store.store_id === user?.store_id)
              .map(store => (
                <option key={store.store_id} value={store.store_id}>
                  {store.store_name}
                </option>
              ))}
          </select>
        </label>

        {/* Employee Filter */}
        <label className="form-group">
          <span className="form-label">Tìm nhân viên</span>
          <input
            type="search"
            className="form-input"
            placeholder="Tên hoặc mã"
            value={employeeFilter ? selectedEmployee?.full_name || selectedEmployee?.employee_code || employeeFilter : employeeSearch}
            onChange={event => {
              setEmployeeFilter('')
              setEmployeeSearch(event.target.value)
            }}
          />
        </label>

        {/* Shift Filter */}
        <label className="form-group">
          <span className="form-label">Ca làm việc</span>
          <select
            className="form-select"
            value={shiftFilter}
            onChange={event => { setLoading(true); setShiftFilter(event.target.value) }}
          >
            <option value="">Tất cả ca làm</option>
            {shiftOptions.map(shift => (
              <option key={shift.shift_id} value={shift.shift_id}>
                {shift.shift_name} ({displayTime(shift.start_time)}–{displayTime(shift.end_time)})
              </option>
            ))}
          </select>
        </label>

        {/* Department Filter */}
        <label className="form-group">
          <span className="form-label">Phòng ban</span>
          <select
            className="form-select"
            value={departmentFilter}
            onChange={event => { setLoading(true); setDepartmentFilter(event.target.value) }}
          >
            <option value="">Tất cả phòng ban</option>
            {lookups?.departments.map(department => (
              <option key={department.department_id} value={department.department_id}>
                {department.department_name}
              </option>
            ))}
          </select>
        </label>

        {/* Position Filter */}
        <label className="form-group">
          <span className="form-label">Chức vụ</span>
          <select
            className="form-select"
            value={positionFilter}
            onChange={e => { setLoading(true); setPositionFilter(e.target.value) }}
          >
            <option value="">Tất cả chức vụ</option>
            {lookups?.positions.map(p => (
              <option key={p.position_id} value={p.position_id}>
                {p.position_name}
              </option>
            ))}
          </select>
        </label>

        {/* Additional Toggles */}
        <div className="work-schedule-filter-toggles">
          <label className="work-schedule-checkbox-toggle">
            <input
              type="checkbox"
              checked={includeCancelled}
              onChange={event => { setLoading(true); setIncludeCancelled(event.target.checked) }}
            />
            <span>Hiện lịch đã hủy</span>
          </label>
        </div>
      </section>

      {/* Main Content Area */}
      <section className="work-schedule-card">
        {/* Navigation Toolbar */}
        <div className="work-schedule-toolbar">
          <div className="toolbar-nav-group">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => { setLoading(true); setSelectedDate(value => moveDate(value, view, -1)) }}
              aria-label="Kỳ trước"
            >
              ‹ Trước
            </button>
            <strong className="toolbar-period-label">{periodLabel(selectedDate, view)}</strong>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => { setLoading(true); setSelectedDate(value => moveDate(value, view, 1)) }}
              aria-label="Kỳ sau"
            >
              Sau ›
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                const date = today()
                setLoading(true)
                setSelectedDate(date)
                setRefresh(value => value + 1)
              }}
            >
              Hôm nay
            </button>
          </div>

          {/* Quick View switcher tabs */}
          <div className="toolbar-view-tabs" role="tablist">
            <button
              type="button"
              className={`view-tab-btn ${view === 'week' ? 'active' : ''}`}
              onClick={() => setView('week')}
            >
              Tuần
            </button>
            <button
              type="button"
              className={`view-tab-btn ${view === 'month' ? 'active' : ''}`}
              onClick={() => setView('month')}
            >
              Tháng
            </button>
            <button
              type="button"
              className={`view-tab-btn ${view === 'day' ? 'active' : ''}`}
              onClick={() => setView('day')}
            >
              Ngày
            </button>
            <button
              type="button"
              className={`view-tab-btn ${view === 'table' ? 'active' : ''}`}
              onClick={() => setView('table')}
            >
              Bảng
            </button>
          </div>
        </div>

        {/* Notices and Alerts */}
        {notice && <div className="work-schedule-notice" role="status">{notice}</div>}
        {error && <div className="work-schedule-error" role="alert">{error}</div>}
        {overtimeError && <div className="work-schedule-error" role="alert">Không tải được lớp đề xuất OT: {overtimeError}</div>}
        {weeklyAlerts.length > 0 && (
          <div className="work-schedule-error" role="alert">
            Lịch hiện có vượt chuẩn tuần (tối đa 6 ca / 48h, bắt buộc 1 ngày OFF; ca mới vượt chuẩn sẽ bị chặn): {weeklyAlerts.join('; ')}
          </div>
        )}

        {/* Calendar or Table View */}
        {loading ? (
          <div className="work-schedule-loading">Đang tải lịch làm việc...</div>
        ) : search && view !== 'day' && matchingSchedules.length === 0 && visibleOvertimeRequests.length === 0 ? (
          <EmptyState
            icon={Icons.search}
            title="Không tìm thấy nhân viên phù hợp"
            description="Thử nhập tên hoặc mã nhân viên khác."
          />
        ) : view !== 'table' ? (
          <WorkScheduleCalendar
            view={view}
            selectedDate={selectedDate}
            schedules={view === 'day' ? schedules : matchingSchedules}
            employeeSearch={search}
            matchesEmployee={matchesEmployee}
            overtimeRequests={visibleOvertimeRequests}
            lookups={lookups}
            showSunday={showSunday}
            user={user}
            onSelectDate={date => setSelectedDate(date)}
            onSelectView={setView}
            onOpenDrawer={(date, shiftId) => openDrawer('daily', date, shiftId)}
            onEditSchedule={s => beginEdit(s)}
            onCancelSchedule={s => beginCancel(s)}
            canCreateOvertime={canCreateOvertime}
            onOpenOvertimeDrawer={openOvertimeDrawer}
          />
        ) : sortedSchedules.length === 0 ? (
          <EmptyState
            icon={Icons.calendar}
            title="Không có lịch làm việc"
            description="Thử đổi thời gian hoặc bộ lọc để xem lịch được phân công."
          />
        ) : (
          <div className="table-container">
            <table className="data-table work-schedule-table">
              <thead>
                <tr>
                  <th>Ngày</th>
                  <th>Nhân viên</th>
                  <th>Chức vụ</th>
                  <th>Phòng ban</th>
                  <th>Cửa hàng</th>
                  <th>Ca làm</th>
                  <th>Nguồn</th>
                  <th>Ghi chú</th>
                  <th>Trạng thái</th>
                  <th>Thao tác</th>
                </tr>
              </thead>
              <tbody>
                {sortedSchedules.map(schedule => {
                  const isFixed = Boolean(schedule.fixed_rule_id)
                  const isSelf = schedule.employee_id === user?.employee_id
                  const isCancelled = Boolean(schedule.cancelled_at)
                  const status = isCancelled ? 'cancelled' : schedule.approved_leave ? 'on-leave' : 'active'

                  return (
                    <tr key={schedule.schedule_id} className={isCancelled ? 'is-cancelled' : ''}>
                      <td>{displayDate(schedule.work_date)}</td>
                      <td>
                        <strong>{schedule.employee_name}</strong>
                      </td>
                      <td>{(schedule as any).position_name || '—'}</td>
                      <td>
                        {lookups?.departments.find(d => d.department_id === schedule.department_id)?.department_name || '—'}
                      </td>
                      <td>{schedule.store_name}</td>
                      <td>
                        <strong>{schedule.shift_name}</strong>
                        <br />
                        <span>{displayTime(schedule.start_time)}–{displayTime(schedule.end_time)}</span>
                      </td>
                      <td>
                        <span className={`source-pill ${isFixed ? 'fixed' : 'daily'}`}>
                          {isFixed ? '↻ Ca cố định' : '+ Theo ngày'}
                        </span>
                      </td>
                      <td>{schedule.notes || '—'}</td>
                      <td>
                        <span className={`work-schedule-status ${status}`}>
                          {status === 'cancelled' ? 'Đã hủy' : status === 'on-leave' ? 'Nghỉ phép đã duyệt' : 'Đang hiệu lực'}
                        </span>
                      </td>
                      <td className="work-schedule-actions">
                        {!isCancelled && (
                          <>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              disabled={isSelf || (schedule.employment_status !== 'ACTIVE' && schedule.employment_status !== 'PROBATION')}
                              title={
                                isSelf
                                  ? 'Không thể tự sửa lịch của bản thân.'
                                  : schedule.employment_status !== 'ACTIVE' && schedule.employment_status !== 'PROBATION'
                                  ? 'Không thể sửa ca khi nhân viên đang nghỉ việc.'
                                  : 'Chỉnh sửa ca'
                              }
                              onClick={() => beginEdit(schedule)}
                            >
                              Sửa
                            </button>
                            <button
                              type="button"
                              className="btn btn-danger btn-sm"
                              disabled={isSelf}
                              title={isSelf ? 'Không được tự hủy lịch của bản thân.' : 'Hủy phân ca'}
                              onClick={() => beginCancel(schedule)}
                            >
                              Hủy
                            </button>
                          </>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {!loading && view === 'table' && <section className="schedule-overtime-table" aria-label="Đăng ký OT trong kỳ">
          <header><div><h3>Đăng ký OT · lớp đề xuất</h3><p>Các trạng thái ở đây không ghi vào danh sách ca làm việc chính thức.</p></div>{canCreateOvertime && <button type="button" className="btn btn-secondary btn-sm" onClick={() => openOvertimeDrawer(selectedDate)}>{Icons.plus} Đăng ký OT</button>}</header>
          {visibleOvertimeRequests.length ? <div className="table-container"><table className="data-table"><thead><tr><th>Mã đơn</th><th>Nhân viên</th><th>Ngày OT</th><th>Thời gian</th><th>Cửa hàng</th><th>Trạng thái</th></tr></thead><tbody>{visibleOvertimeRequests.map(request => <tr key={request.request_id}>
            <td>OT #{request.request_id}</td><td>{request.employee_name}</td><td>{displayDate(request.work_date)}</td><td>{request.starts_at.slice(11, 16)}–{request.ends_at.slice(11, 16)}</td><td>{request.store_name}</td>
            <td><span className={`calendar-overtime-chip ${overtimeStatusClass(request.status)}`}>{overtimeStatusLabel(request.status)}</span></td>
          </tr>)}</tbody></table></div> : <p className="day-overtime-empty">Chưa có đăng ký OT trong kỳ này.</p>}
        </section>}

        {!loading && (
          <div className="work-schedule-count">
            {matchingSchedules.length} lịch phân công trong kỳ đang xem
          </div>
        )}
      </section>

      {/* Edit / Cancel Dialog */}
      {dialog && (
        <div
          className="modal-overlay"
          role="presentation"
          onMouseDown={event => { if (event.target === event.currentTarget) closeDialog() }}
        >
          <section
            className="modal work-schedule-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="work-schedule-dialog-title"
          >
            <header className="modal-header">
              <h2 id="work-schedule-dialog-title">
                {dialog.action === 'edit' ? 'Chỉnh sửa phân ca' : 'Hủy lịch phân công'}
              </h2>
              <button type="button" className="btn btn-secondary" onClick={closeDialog} disabled={saving}>
                Đóng
              </button>
            </header>

            <form onSubmit={submitDialog} className="work-schedule-dialog-form">
              <div className="work-schedule-dialog-body modal-body">
              {dialog.action === 'edit' && form && (
                <>
                  <label className="form-group">
                    <span className="form-label">Nhân viên</span>
                    <input className="form-input" value={dialog.schedule.employee_name} disabled />
                  </label>

                  <div className="work-schedule-date-group">
                    <DatePicker
                      key={`${dialog.schedule.schedule_id}-${form.work_date}`}
                      value={form.work_date}
                      label="Ngày làm việc"
                      disabled={Boolean(dialog.schedule.fixed_rule_id)}
                      onChange={date => setForm(current => (current ? { ...current, work_date: date } : current))}
                    />
                    {Boolean(dialog.schedule.fixed_rule_id) && (
                      <small className="form-hint">
                        Lịch thuộc ca cố định: để đổi ngày làm, hãy hủy ngày này và phân lịch mới.
                      </small>
                    )}
                  </div>

                  {dialog.schedule.fixed_rule_id && (
                    <div className="form-group cancel-fixed-scope-options">
                      <span className="form-label">Phạm vi chỉnh sửa ca cố định</span>
                      <div className="radio-options-column">
                        <label className="radio-option-label">
                          <input type="radio" name="edit_scope" checked={editFixedScope === 'day_only'} onChange={() => setEditFixedScope('day_only')} />
                          <span>Chỉ ngày này ({displayDate(dialog.schedule.work_date)})</span>
                        </label>
                        <label className="radio-option-label">
                          <input type="radio" name="edit_scope" checked={editFixedScope === 'future'} onChange={() => setEditFixedScope('future')} />
                          <span>Từ ngày hiệu lực trở đi (toàn bộ ca tương lai)</span>
                        </label>
                      </div>
                      {editFixedScope === 'future' && (
                        <>
                          <DatePicker key={`effective-${effectiveDate}`} value={effectiveDate} label="Ngày bắt đầu áp dụng" onChange={date => {
                            const aligned = fixedWeekdays === '7' ? nextSunday(date) : date
                            setEffectiveDate(aligned)
                            if (fixedWeekdays === '7' && fixedEndDate) setFixedEndDate(aligned)
                          }} disabled={saving} />
                          <small className="form-hint">Những ca trước ngày này và các ngày đã hủy vẫn được giữ nguyên. Quy tắc bắt đầu {fixedRuleStart ? displayDate(fixedRuleStart) : 'đang tải...'}; ngày hiệu lực tối đa trong 90 ngày tới.</small>
                          <label className="form-label">Lặp lại vào các thứ</label>
                          <div className="weekday-pill-group">
                            {[1, 2, 3, 4, 5, 6, 7].map(day => {
                              const selected = fixedWeekdays.split(',').includes(String(day))
                              return <button key={day} type="button" className={`weekday-pill ${selected ? 'active' : ''}`} onClick={() => {
                                const next = new Set(fixedWeekdays.split(',').map(Number))
                                if (selected && next.size > 1) next.delete(day)
                                else next.add(day)
                                setFixedWeekdays([...next].sort((a, b) => a - b).join(','))
                                if (day === 7 && !selected) {
                                  const sunday = nextSunday(effectiveDate)
                                  setEffectiveDate(sunday)
                                  if (fixedEndDate) setFixedEndDate(sunday)
                                }
                              }}>{day === 7 ? 'CN' : `T${day + 1}`}</button>
                            })}
                          </div>
                          <label className="radio-option-label">
                            <input type="checkbox" checked={Boolean(fixedEndDate)} onChange={event => setFixedEndDate(event.target.checked ? effectiveDate : null)} />
                            <span>Có ngày kết thúc</span>
                          </label>
                          {fixedEndDate && <DatePicker key={`end-${fixedEndDate}`} value={fixedEndDate} label="Ngày kết thúc" onChange={date => setFixedEndDate(date)} disabled={saving} />}
                        </>
                      )}
                    </div>
                  )}

                  <label className="form-group">
                    <span className="form-label">Cửa hàng</span>
                    <select
                      className="form-select"
                      value={form.store_id}
                      disabled={isStoreManager || (Boolean(dialog.schedule.fixed_rule_id) && editFixedScope === 'future')}
                      onChange={event => setForm(current => (current ? { ...current, store_id: Number(event.target.value) } : current))}
                    >
                      {storeOptions
                        .filter(store => !isStoreManager || store.store_id === user?.store_id)
                        .map(store => (
                          <option key={store.store_id} value={store.store_id}>
                            {store.store_name}
                          </option>
                        ))}
                      {!storeOptions.some(store => store.store_id === dialog.schedule.store_id) && (
                        <option value={dialog.schedule.store_id}>{dialog.schedule.store_name}</option>
                      )}
                    </select>
                  </label>

                  <label className="form-group">
                    <span className="form-label">Ca làm việc</span>
                    <select
                      className="form-select"
                      value={form.shift_id}
                      onChange={event => {
                        const shift = shiftOptions.find(item => item.shift_id === Number(event.target.value))
                        if (dialog.schedule.fixed_rule_id && editFixedScope === 'future' && shift?.shift_name.toLowerCase().includes('cuối tuần')) {
                          setFixedWeekdays('7')
                          const sunday = nextSunday(effectiveDate)
                          setEffectiveDate(sunday)
                          if (fixedEndDate) setFixedEndDate(sunday)
                        }
                        setForm(current => (current ? { ...current, shift_id: Number(event.target.value) } : current))
                      }}
                      required
                    >
                      {shiftOptions.map(shift => (
                        <option key={shift.shift_id} value={shift.shift_id}>
                          {shift.shift_name} ({displayTime(shift.start_time)}–{displayTime(shift.end_time)})
                        </option>
                      ))}
                      {!shiftOptions.some(shift => shift.shift_id === dialog.schedule.shift_id) && (
                        <option value={dialog.schedule.shift_id}>
                          {dialog.schedule.shift_name} ({displayTime(dialog.schedule.start_time)}–{displayTime(dialog.schedule.end_time)})
                        </option>
                      )}
                    </select>
                  </label>

                  <label className="form-group">
                    <span className="form-label">Ghi chú</span>
                    <input
                      className="form-input"
                      maxLength={255}
                      value={form.notes || ''}
                      onChange={event => setForm(current => (current ? { ...current, notes: event.target.value } : current))}
                    />
                  </label>
                </>
              )}

              {dialog.action === 'cancel' && dialog.schedule.fixed_rule_id && (
                <div className="form-group cancel-fixed-scope-options">
                  <span className="form-label">Phạm vi hủy ca cố định</span>
                  <div className="radio-options-column">
                    <label className="radio-option-label">
                      <input
                        type="radio"
                        name="cancel_scope"
                        checked={cancelFixedScope === 'day_only'}
                        onChange={() => setCancelFixedScope('day_only')}
                      />
                      <div>
                        <strong>Chỉ hủy ngày này ({displayDate(dialog.schedule.work_date)})</strong>
                        <p className="radio-desc">Giữ nguyên quy tắc lặp hằng tuần cho các tuần tiếp theo.</p>
                      </div>
                    </label>
                    <label className="radio-option-label">
                      <input
                        type="radio"
                        name="cancel_scope"
                        checked={cancelFixedScope === 'stop_rule'}
                        onChange={() => setCancelFixedScope('stop_rule')}
                      />
                      <div>
                        <strong>Dừng toàn bộ ca cố định</strong>
                        <p className="radio-desc">Dừng quy tắc và hủy toàn bộ lịch trong tương lai chưa phát sinh chấm công.</p>
                      </div>
                    </label>
                    {cancelFixedScope === 'stop_rule' && (
                      <DatePicker key={`stop-${effectiveDate}`} value={effectiveDate} label="Ngày hiệu lực dừng" onChange={setEffectiveDate} disabled={saving} />
                    )}
                  </div>
                </div>
              )}

              <label className="form-group">
                <span className="form-label">
                  Lý do {dialog.action === 'cancel' ? 'hủy' : 'chỉnh sửa'} <span className="label-required">*</span>
                </span>
                <textarea
                  className="form-input"
                  rows={3}
                  minLength={3}
                  maxLength={500}
                  placeholder="Nhập lý do điều chỉnh lịch phân ca..."
                  value={reason}
                  onChange={event => setReason(event.target.value)}
                  required
                />
              </label>

              {dialog.action === 'edit' && (
                <p className="work-schedule-dialog-hint">
                  Lịch đã được dùng để ghi nhận chấm công không thể chỉnh sửa trực tiếp vì snapshot chấm công được bảo lưu.
                </p>
              )}
              </div>

              <footer className="work-schedule-dialog-actions modal-footer">
                <button type="button" className="btn btn-secondary" onClick={closeDialog} disabled={saving}>
                  Quay lại
                </button>
                <button
                  type="submit"
                  className={`btn ${dialog.action === 'cancel' ? 'btn-danger' : 'btn-primary'}`}
                  disabled={saving || reason.trim().length < 3 || (dialog.action === 'edit' && !form)}
                >
                  {saving ? 'Đang lưu...' : dialog.action === 'edit' ? 'Lưu thay đổi' : 'Xác nhận hủy'}
                </button>
              </footer>
            </form>
          </section>
        </div>
      )}


      {/* Unified Drawer */}
      <WorkScheduleDrawer
        isOpen={drawerState.isOpen}
        onClose={closeDrawer}
        initialMode={drawerState.mode}
        initialDate={drawerState.date}
        initialShiftId={drawerState.shiftId}
        user={user}
        lookups={lookups}
        employees={employees}
        existingSchedules={schedules}
        onSuccess={handleDrawerSuccess}
      />
      <OvertimeRequestDrawer
        isOpen={overtimeDrawerState.isOpen}
        onClose={() => setOvertimeDrawerState(state => ({ ...state, isOpen: false }))}
        user={user}
        employees={employees}
        lookups={lookups}
        initialDate={overtimeDrawerState.date}
        initialStoreId={overtimeDrawerState.storeId}
        initialEmployeeId={overtimeDrawerState.employeeId}
        onSuccess={handleOvertimeSuccess}
      />
      <ShiftTemplateModal
        isOpen={shiftCatalogOpen}
        canEdit={canEditShiftCatalog}
        onClose={() => setShiftCatalogOpen(false)}
        onSaved={msg => { setNotice(msg); setRefresh(value => value + 1) }}
      />
    </div>
  )
}
