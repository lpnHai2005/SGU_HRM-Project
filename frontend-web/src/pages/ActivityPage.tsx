import { toast } from 'sonner'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { AlertTriangle, ArrowLeft, Calendar, Clock, ShieldCheck } from 'lucide-react'
import { api } from '../services/api'
import { DatePicker } from '../components/common/DatePicker'
import { Icons } from '../components/common/Icons'
import { formatQualityFlag } from '../utils/formatters'
import { operationToday, scheduleLabels } from '../utils/operations'
import {
  AttendanceResolutionModal,
  DEFAULT_VERIFICATION_SOURCES,
  buildShiftDatetimePair,
  defaultAttendanceDecision,
  toVietnamDatetimeLocal,
  type DecisionType,
  type ShiftOption,
  type VerificationSourceOption,
} from './EmployeeAttendanceDetailModal'
import './MonthlyAttendancePage.css'
import './ActivityPage.css'

export const attendanceLabels: Record<string, string> = {
  NORMAL: 'Đúng giờ',
  LATE: 'Đi muộn',
  EARLY: 'Về sớm',
  LATE_AND_EARLY: 'Đi muộn & về sớm',
  OVERTIME: 'Giờ ngoài ca ghi nhận',
  ABSENT: 'Vắng đã xác nhận',
  ANNUAL_LEAVE: 'Nghỉ phép',
  UNPAID_LEAVE: 'Nghỉ không lương',
  SICK_LEAVE: 'Nghỉ ốm',
  MATERNITY_LEAVE: 'Nghỉ thai sản',
}

export const qualityLabels: Record<string, { label: string; className: string }> = {
  NORMAL: { label: 'Bình thường', className: 'badge-quality-normal' },
  SHORT_SESSION: { label: 'Phiên ngắn (≤15p)', className: 'badge-quality-short' },
  NEEDS_REVIEW: { label: 'Cần HR rà soát', className: 'badge-quality-review' },
  OUTSIDE_SHIFT: { label: 'Lệch khung ca', className: 'badge-quality-outside' },
  OPEN_SESSION: { label: 'Chưa check-out', className: 'badge-quality-open' },
}

/** Format duration into readable Hh Mm (e.g., 8h 00m, 8h 10m, 45m) */
export function formatDurationDetailed(minutes?: number | null): string {
  if (minutes === null || minutes === undefined) return '—'
  if (minutes === 0) return '0m'
  const h = Math.floor(minutes / 60)
  const m = Math.round(minutes % 60)
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m`
  return `${m}m`
}

export function formatDurationMinutes(minutes?: number | null): string {
  return formatDurationDetailed(minutes)
}

export type ActivityProof = {
  proof_id: number
  check_type: 'CHECK_IN' | 'CHECK_OUT'
  latitude: number
  longitude: number
  distance_meters?: number | null
  radius_meters?: number | null
  verification_status: string
}

export type ActivitySession = {
  attendance_id: number
  work_date: string
  check_in_time?: string | null
  check_out_time?: string | null
  actual_work_hours?: number | null
  payable_hours?: number | null
  raw_duration_minutes?: number | null
  net_duration_minutes?: number | null
  break_minutes?: number | null
  scheduled_start?: string | null
  scheduled_end?: string | null
  scheduled_hours?: number | null
  late_minutes?: number | null
  early_minutes?: number | null
  is_valid_late?: boolean
  is_grace_late?: boolean
  is_valid_early?: boolean
  verified_late_minutes?: number | null
  grace_late_minutes?: number | null
  verified_early_minutes?: number | null
  outside_schedule_hours?: number | null
  overtime_hours?: number | null
  has_verified_ot?: boolean
  verified_ot_hours?: number | null
  verified_ot_source_available?: boolean
  ot_request_id?: number | null
  ot_reconciliation_status?: string | null
  ot_request_status?: string | null
  status: string
  is_confirmed_absence?: boolean
  notes?: string | null
  schedule_status: string
  shift_reconciliation?: string
  entry_evaluation?: string
  session_quality_status?: 'NORMAL' | 'SHORT_SESSION' | 'NEEDS_REVIEW' | 'OUTSIDE_SHIFT' | 'OPEN_SESSION'
  quality_flags?: string[]
  review_status?: string
  payroll_hold?: boolean
  is_overdue_open_session?: boolean
  shift_name?: string | null
  shift_id?: number | null
  attendance_store_name?: string | null
  proofs?: ActivityProof[]
  review_decision?: string | null
  hr_review?: { reason?: string; version?: number; new_shift_id?: number; review_decision?: string } | null
  needs_hr_review?: boolean
  missing_proof?: boolean
}

const PENDING_ACTIVITY_REVIEW_STATES = new Set([
  'PENDING',
  'NEEDS_REVIEW',
  'NEEDS_MORE_INFO',
  'PENDING_REVIEW',
  'UNDER_REVIEW',
])
const FINAL_ACTIVITY_REVIEW_STATES = new Set(['RESOLVED', 'CLOSED', 'COMPLETED', 'VERIFIED', 'APPROVED'])
const PENDING_ACTIVITY_REVIEW_DECISIONS = new Set(['PENDING', 'NEEDS_MORE_INFO', 'NEEDS_REVIEW'])

function isPendingActivityReview(session: ActivitySession): boolean {
  const state = String(session.review_status || '').trim().toUpperCase()
  const decision = String(session.review_decision || session.hr_review?.review_decision || '').trim().toUpperCase()
  const hasStoredReview = Boolean(session.hr_review)
  if (PENDING_ACTIVITY_REVIEW_STATES.has(state)) return true
  if (hasStoredReview && state && !FINAL_ACTIVITY_REVIEW_STATES.has(state)) return true
  if (hasStoredReview && PENDING_ACTIVITY_REVIEW_DECISIONS.has(decision)) return true
  return Boolean(session.needs_hr_review || session.payroll_hold)
}

export type Person = {
  employee_id: number
  employee_code?: string | null
  employee_name: string
  department_name?: string | null
  store_name?: string | null
  sessions: ActivitySession[]
  flagged_sessions_count?: number
  short_sessions_count?: number
}

export type ActivityData = {
  day?: string
  from_date?: string
  to_date?: string
  locked_periods?: string[]
  is_date_range?: boolean
  summary: Record<string, number>
  employees: Person[]
  late_tolerance_minutes?: number
  late_penalty_amount?: number
}

type ProofViewerData = {
  proof: ActivityProof
  employee: Person
  session: ActivitySession
}

type StatusTone = 'success' | 'warning' | 'error' | 'info' | 'neutral'

/** Icon gọn trong ô bảng; nhãn đầy đủ hiện khi hover/focus (giống bảng công đối soát đi trễ). */
function StatusIconPill({
  tone,
  icon,
  title,
  label,
  detail,
}: {
  tone: StatusTone
  icon: ReactNode
  title: string
  label: string
  detail?: string
}) {
  return (
    <span className="act-status-wrap">
      <button type="button" className={`act-status-trigger is-${tone}`} aria-label={`${title}: ${label}`}>
        {icon}
      </button>
      <span className="act-status-popover" role="tooltip">
        <span className="act-status-popover-title">{title}</span>
        <span className={`act-status-pill is-${tone}`}>{label}</span>
        {detail && <span className="act-status-popover-detail">{detail}</span>}
      </span>
    </span>
  )
}

function ProtectedProofImage({
  proofId,
  size,
  alt,
  zoom = 1,
}: {
  proofId: number
  size: 'thumb' | 'full'
  alt: string
  zoom?: number
}) {
  const [src, setSrc] = useState('')
  const [failed, setFailed] = useState(false)
  const [failureReason, setFailureReason] = useState('')

  useEffect(() => {
    let active = true
    let objectUrl = ''
    setSrc('')
    setFailed(false)
    setFailureReason('')
    api
      .getBlob(`/operations/activity/proofs/${proofId}`, { size })
      .then(blob => {
        if (!active) return
        if (!blob.type.startsWith('image/'))
          throw new Error('API không trả về dữ liệu ảnh hợp lệ.')
        objectUrl = URL.createObjectURL(blob)
        setSrc(objectUrl)
      })
      .catch(reason => {
        if (!active) return
        const message =
          reason instanceof Error ? reason.message : 'Không tải được ảnh minh chứng.'
        if (import.meta.env.DEV)
          console.warn('[ActivityProof] image proxy request failed', {
            proofId,
            size,
            message,
          })
        setFailed(true)
        setFailureReason(message)
      })
    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [proofId, size])

  if (failed)
    return (
      <span
        className="activity-proof-fallback"
        role="img"
        aria-label="Không tải được ảnh"
        title={failureReason}
      >
        {Icons.imageOff}
        <small>{size === 'full' ? failureReason : 'Không tải được ảnh'}</small>
      </span>
    )
  if (!src)
    return (
      <span className="activity-proof-fallback" aria-label="Đang tải ảnh">
        {Icons.image}
        <small>Đang tải</small>
      </span>
    )
  return (
    <img
      src={src}
      alt={alt}
      onError={() => {
        if (import.meta.env.DEV)
          console.warn('[ActivityProof] browser could not decode image response', {
            proofId,
            size,
          })
        setFailed(true)
        setFailureReason(
          'Dữ liệu ảnh nhận được không đọc được. Hãy tải lại hoặc báo quản trị viên.'
        )
      }}
      style={size === 'full' ? { transform: `scale(${zoom})` } : undefined}
    />
  )
}

function getAttendanceContext(search: URLSearchParams) {
  if (search.get('from') !== 'attendance') return null
  const employeeId = search.get('employee_id') || ''
  const period = search.get('period') || ''
  if (!/^[1-9]\d*$/.test(employeeId) || Number(employeeId) > 2147483647 || !/^\d{4}-(0[1-9]|1[0-2])$/.test(period)) return null

  const [year, month] = period.split('-').map(Number)
  if (year === 0) return null
  const fromDate = `${period}-01`
  const toDate = `${period}-${new Date(Date.UTC(year, month, 0)).getUTCDate()}`
  const requestedDay = search.get('day') || ''
  const day = /^\d{4}-\d{2}-\d{2}$/.test(requestedDay) && requestedDay >= fromDate && requestedDay <= toDate
    ? requestedDay
    : null
  const backParams = new URLSearchParams({ period, employee_id: employeeId })
  if (day) backParams.set('work_date', day)
  if (search.get('view') === 'calendar') backParams.set('view', 'calendar')
  return { employeeId, fromDate, toDate, day, backTo: `/attendance?${backParams}` }
}

export function ActivityPage({
  user,
  personal = false,
}: {
  user: any
  personal?: boolean
}) {
  const [search] = useSearchParams()
  const todayStr = useMemo(() => operationToday(), [])
  const manager = Boolean(user?.roles?.some((role: string) =>
    ['ADMIN', 'DIRECTOR', 'HR_MANAGER', 'STORE_MANAGER'].includes(role)
  )) && !personal
  const attendanceContext = manager ? getAttendanceContext(search) : null

  // Date Filter Modes & Presets (Mục 8)
  const [dateMode, setDateMode] = useState<'single' | 'range'>(attendanceContext && !attendanceContext.day ? 'range' : 'single')
  const [preset, setPreset] = useState(attendanceContext?.day && attendanceContext.day !== todayStr ? '' : dateMode === 'range' ? 'custom' : 'today')
  const [day, setDay] = useState(attendanceContext?.day ?? attendanceContext?.fromDate ?? todayStr)
  const [fromDate, setFromDate] = useState(attendanceContext?.day ?? attendanceContext?.fromDate ?? todayStr)
  const [toDate, setToDate] = useState(attendanceContext?.day ?? attendanceContext?.toDate ?? todayStr)

  const [filters, setFilters] = useState({
    employee_id: attendanceContext?.employeeId ?? '',
    department_id: '',
    store_id: '',
  })
  const [applied, setApplied] = useState(() => ({
    dateMode,
    day,
    fromDate,
    toDate,
    ...filters,
  }))

  const [group, setGroup] = useState('auto')
  const [kind, setKind] = useState(search.get('kind') || 'all')
  const [searchTerm, setSearchTerm] = useState('')
  const [data, setData] = useState<ActivityData | null>(null)
  const lockedPeriods = data?.locked_periods ?? []
  const isPeriodLocked = (workDate: string) => lockedPeriods.includes(workDate.slice(0, 7))
  const [isExporting, setIsExporting] = useState(false)
  const [sessionDetails, setSessionDetails] = useState<Record<number, ActivitySession[] | 'error'>>({})
  const activeActivity = useRef<object | null>(null)
  const [options, setOptions] = useState<any>({
    employees: [],
    departments: [],
    stores: [],
  })
  const [error, setError] = useState('')
  const [viewer, setViewer] = useState<ProofViewerData | null>(null)
  const [zoom, setZoom] = useState(1)

  // HR Resolution State (ATT-UI-05B Mục 5)
  const [resolvingSession, setResolvingSession] = useState<any | null>(null)
  const [availableShifts, setAvailableShifts] = useState<ShiftOption[]>([])
  const [verificationSources, setVerificationSources] = useState<VerificationSourceOption[]>(
    DEFAULT_VERIFICATION_SOURCES
  )
  const [resolutionDecision, setResolutionDecision] = useState<DecisionType>('CONFIRMED_RAW_WORK')
  const [resolutionReason, setResolutionReason] = useState('')
  const [resolutionNewShiftId, setResolutionNewShiftId] = useState<number | ''>('')
  const [adjustedCheckIn, setAdjustedCheckIn] = useState('')
  const [adjustedCheckOut, setAdjustedCheckOut] = useState('')
  const [verificationSource, setVerificationSource] = useState('STORE_MANAGER_CONFIRM')
  const [evidenceRef, setEvidenceRef] = useState('')
  const [submittingResolution, setSubmittingResolution] = useState(false)
  const [resolutionError, setResolutionError] = useState('')
  const [refreshTrigger, setRefreshTrigger] = useState(0)

  // Pre-fetch work shifts for resolution reassignment
  useEffect(() => {
    api
      .get<{ shifts?: ShiftOption[]; verification_sources?: VerificationSourceOption[] }>(
        '/operations/work-shifts'
      )
      .then(res => {
        if (res.shifts) {
          setAvailableShifts(res.shifts)
        }
        if (res.verification_sources?.length) {
          setVerificationSources(res.verification_sources)
        }
      })
      .catch(() => {})
  }, [])

  const isStoreManager = Boolean(
    (user?.roles?.includes('STORE_MANAGER') &&
      !user?.roles?.some((role: string) =>
        ['ADMIN', 'HR_MANAGER', 'DIRECTOR'].includes(role)
      )) ||
      user?.role === 'STORE_MANAGER'
  )
  // Chỉ HR và Giám đốc được xử lý phiên chấm công.
  const canResolveSession = Boolean(user?.roles?.some((role: string) => ['HR_MANAGER', 'DIRECTOR'].includes(role)))

  const handleOpenResolveSession = (session: ActivitySession) => {
    if (isPeriodLocked(session.work_date)) return
    if (isStoreManager) {
      toast.error('Bạn không có quyền thao tác chức năng này')
      return
    }
    setResolvingSession(session)
    setResolutionDecision(defaultAttendanceDecision(session))
    setResolutionReason(session.hr_review?.reason || '')
    setResolutionNewShiftId(
      session.hr_review?.new_shift_id || session.shift_id || (availableShifts[0]?.shift_id ?? '')
    )
    const defaultPair = buildShiftDatetimePair(
      session.work_date,
      session.scheduled_start,
      session.scheduled_end
    )
    setAdjustedCheckIn(toVietnamDatetimeLocal(session.check_in_time, defaultPair.inLocal))
    setAdjustedCheckOut(toVietnamDatetimeLocal(session.check_out_time, defaultPair.outLocal))
    setVerificationSource((session.hr_review as any)?.verification_source || 'STORE_MANAGER_CONFIRM')
    setEvidenceRef((session.hr_review as any)?.evidence_ref || '')
    setResolutionError('')
  }

  const handleExecuteResolution = async () => {
    if (isStoreManager) {
      toast.error('Bạn không có quyền thao tác chức năng này')
      return
    }
    if (!resolvingSession) return
    if (isPeriodLocked(resolvingSession.work_date)) return
    if (!resolutionReason.trim()) {
      setResolutionError('Lý do xác minh và tham chiếu căn cứ là bắt buộc.')
      return
    }
    if (resolutionDecision === 'SHIFT_REASSIGNED' && !resolutionNewShiftId) {
      setResolutionError('Vui lòng chọn ca làm việc thay thế.')
      return
    }
    if (resolutionDecision === 'TIME_ADJUSTED') {
      if (resolutionReason.trim().length < 5) {
        setResolutionError('Lý do điều chỉnh giờ thực tế phải có ít nhất 5 ký tự.')
        return
      }
      if (!adjustedCheckIn || !adjustedCheckOut) {
        setResolutionError('Vui lòng nhập đầy đủ giờ vào thực tế và giờ ra thực tế.')
        return
      }
      if (adjustedCheckOut <= adjustedCheckIn) {
        setResolutionError('Giờ ra thực tế phải sau giờ vào thực tế.')
        return
      }
      if (!verificationSource) {
        setResolutionError('Vui lòng chọn nguồn xác nhận / bằng chứng.')
        return
      }
    }

    setSubmittingResolution(true)
    setResolutionError('')
    try {
      const payload: {
        decision: DecisionType
        reason: string
        version: number
        new_shift_id?: number
        adjusted_check_in_time?: string
        adjusted_check_out_time?: string
        verification_source?: string
        evidence_ref?: string
      } = {
        decision: resolutionDecision,
        reason: resolutionReason.trim(),
        version: resolvingSession.hr_review?.version ?? 0,
      }
      if (resolutionDecision === 'SHIFT_REASSIGNED' && resolutionNewShiftId) {
        payload.new_shift_id = Number(resolutionNewShiftId)
      }
      if (resolutionDecision === 'INVALIDATED_PUNCHES_ABSENT') {
        payload.verification_source = verificationSource
        payload.evidence_ref = evidenceRef.trim()
      }
      if (resolutionDecision === 'TIME_ADJUSTED') {
        payload.adjusted_check_in_time = adjustedCheckIn
        payload.adjusted_check_out_time = adjustedCheckOut
        payload.verification_source = verificationSource
        if (evidenceRef.trim()) {
          payload.evidence_ref = evidenceRef.trim()
        }
        if (resolutionNewShiftId) {
          payload.new_shift_id = Number(resolutionNewShiftId)
        }
      }

      const res = await api.post<{ success: boolean; updated_session: any }>(
        `/operations/attendance-sessions/${resolvingSession.attendance_id}/resolve`,
        payload
      )

      if (res.success) {
        setResolvingSession(null)
        setRefreshTrigger(prev => prev + 1)
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Lỗi khi lưu quyết định xử lý phiên chấm công.'
      setResolutionError(msg)
    } finally {
      setSubmittingResolution(false)
    }
  }

  const storeOnly =
    user?.roles?.includes('STORE_MANAGER') &&
    !user.roles.some((role: string) =>
      ['ADMIN', 'HR_MANAGER', 'DIRECTOR'].includes(role)
    )

  // Fetch filter options
  useEffect(() => {
    let active = true
    api
      .getShared('/operations/filter-options')
      .then(value => {
        if (active) setOptions(value)
      })
      .catch(reason => {
        if (active) setError(reason.message)
      })
    return () => {
      active = false
    }
  }, [])

  // Apply Date Preset helper
  const handleSelectPreset = (newPreset: string) => {
    setPreset(newPreset)
    const now = new Date()

    if (newPreset === 'today') {
      setDateMode('single')
      setDay(todayStr)
      setFromDate(todayStr)
      setToDate(todayStr)
    } else if (newPreset === 'yesterday') {
      setDateMode('single')
      const yDate = new Date(now)
      yDate.setDate(yDate.getDate() - 1)
      const yStr = yDate.toLocaleDateString('en-CA', {
        timeZone: 'Asia/Ho_Chi_Minh',
      })
      setDay(yStr)
      setFromDate(yStr)
      setToDate(yStr)
    } else if (newPreset === '7days') {
      setDateMode('range')
      const start7 = new Date(now)
      start7.setDate(start7.getDate() - 6)
      const start7Str = start7.toLocaleDateString('en-CA', {
        timeZone: 'Asia/Ho_Chi_Minh',
      })
      setFromDate(start7Str)
      setToDate(todayStr)
    } else if (newPreset === 'this_month') {
      setDateMode('range')
      const y = now.getFullYear()
      const m = String(now.getMonth() + 1).padStart(2, '0')
      const startMStr = `${y}-${m}-01`
      setFromDate(startMStr)
      setToDate(todayStr)
    } else {
      setDateMode('range')
    }
  }

  const activityParams = useMemo(() => {
    const params: Record<string, any> = {
      personal: !manager,
    }

    if (applied.dateMode === 'range') {
      params.from_date = applied.fromDate
      params.to_date = applied.toDate
    } else {
      params.day = applied.day
    }

    if (applied.employee_id) params.employee_id = applied.employee_id
    if (applied.department_id) params.department_id = applied.department_id
    if (applied.store_id) params.store_id = applied.store_id
    return params
  }, [applied, manager])

  const activityScope = useMemo(() => ({}), [activityParams, refreshTrigger, user?.user_id])
  useEffect(() => {
    activeActivity.current = activityScope
    setData(null)
    setSessionDetails({})
    const params = { ...activityParams, detail: false }
    const request = refreshTrigger === 0
      ? api.getShared<ActivityData>('/operations/activity', params)
      : api.get<ActivityData>('/operations/activity', params)
    request
      .then(value => {
        if (activeActivity.current === activityScope) {
          setData(value)
          setError('')
        }
      })
      .catch(reason => {
        if (activeActivity.current === activityScope) setError(reason.message)
      })

    return () => {
      activeActivity.current = null
    }
  }, [activityParams, activityScope, refreshTrigger])

  const loadSessionDetails = async (employeeId: number) => {
    if (Array.isArray(sessionDetails[employeeId])) return
    let sessions: ActivitySession[] | 'error'
    try {
      const result = await api.getShared<ActivityData>('/operations/activity', { ...activityParams, employee_id: employeeId })
      sessions = (result.employees[0]?.sessions || []).filter(session => !isPendingActivityReview(session))
    } catch {
      sessions = 'error'
    }
    if (activeActivity.current === activityScope) {
      setSessionDetails(previous => ({ ...previous, [employeeId]: sessions }))
    }
  }

  // Filter and Group employees & sessions
  const grouped = useMemo(() => {
    const result: Record<string, Person[]> = {}
    const isMultiDay = applied.dateMode === 'range' && applied.fromDate !== applied.toDate

    const mode =
      group === 'auto'
        ? applied.employee_id
          ? 'none'
          : applied.store_id || storeOnly
          ? applied.department_id
            ? 'employee'
            : 'department'
          : isMultiDay
          ? 'date'
          : 'store'
        : group

    for (const person of data?.employees || []) {
      const visiblePerson: Person = {
        ...person,
        sessions: (person.sessions || []).filter(session =>
          !isPendingActivityReview(session) && (kind !== 'ABSENT' || session.is_confirmed_absence),
        ),
      }

      // Search filter
      if (searchTerm.trim()) {
        const q = searchTerm.toLowerCase()
        const matchesName = person.employee_name.toLowerCase().includes(q)
        const matchesCode = (person.employee_code || '').toLowerCase().includes(q)
        if (!matchesName && !matchesCode) continue
      }

      // Status filter
      if (
        kind === 'working' &&
        !visiblePerson.sessions.some(s => s.check_in_time && !s.check_out_time)
      )
        continue
      if (
        kind === 'late' &&
        !visiblePerson.sessions.some(s => s.is_valid_late)
      )
        continue
      if (
        kind === 'early' &&
        !visiblePerson.sessions.some(s => s.is_valid_early)
      )
        continue
      if (
        kind === 'flagged' &&
        !visiblePerson.sessions.some(
          s =>
            (s.session_quality_status && s.session_quality_status !== 'NORMAL') ||
            (s.quality_flags && s.quality_flags.length > 0)
        )
      )
        continue
      if (
        kind === 'short' &&
        !visiblePerson.sessions.some(s => s.session_quality_status === 'SHORT_SESSION')
      )
        continue
      if (
        !['all', 'working', 'late', 'early', 'flagged', 'short'].includes(kind) &&
        !visiblePerson.sessions.some(s => s.status === kind)
      )
        continue

      // Grouping keys
      if (mode === 'none') {
        ;(result['Danh sách tổng hợp'] ??= []).push(visiblePerson)
      } else if (mode === 'employee') {
        const key = person.employee_code
          ? `[${person.employee_code}] ${person.employee_name}`
          : person.employee_name
        ;(result[key] ??= []).push(visiblePerson)
      } else if (mode === 'department') {
        const key = person.department_name || 'Chưa có phòng ban'
        ;(result[key] ??= []).push(visiblePerson)
      } else if (mode === 'date') {
        // Multi-day grouping: split person sessions by work_date
        const datesMap: Record<string, ActivitySession[]> = {}
        for (const s of visiblePerson.sessions) {
          const dStr = s.work_date ? String(s.work_date).slice(0, 10) : 'Chưa có ngày'
          ;(datesMap[dStr] ??= []).push(s)
        }
        if (visiblePerson.sessions.length === 0) {
          const emptyKey = applied.day || applied.fromDate
          ;(result[emptyKey] ??= []).push(visiblePerson)
        } else {
          for (const [dStr, dSessions] of Object.entries(datesMap)) {
            const datePerson: Person = {
              ...visiblePerson,
              sessions: dSessions,
            }
            ;(result[dStr] ??= []).push(datePerson)
          }
        }
      } else {
        // Default Store
        const key =
          `${person.store_name || 'Chưa có cửa hàng'}${
            group === 'auto' && !applied.department_id
              ? ' / ' + (person.department_name || 'Chưa có phòng ban')
              : ''
          }`
        ;(result[key] ??= []).push(visiblePerson)
      }
    }
    return result
  }, [data, kind, group, applied, storeOnly, searchTerm])

  const time = (value?: string | null) =>
    value
      ? new Date(value).toLocaleTimeString('vi-VN', {
          timeZone: 'Asia/Ho_Chi_Minh',
          hour: '2-digit',
          minute: '2-digit',
        })
      : '—'

  const openProof = (
    proof: ActivityProof,
    employee: Person,
    session: ActivitySession
  ) => {
    setZoom(1)
    setViewer({ proof, employee, session })
  }

  // Export CSV handler (Mục 8)
  const handleExportCsv = async () => {
    if (!data?.employees?.length) {
      toast.warning('Không có dữ liệu để xuất CSV.')
      return
    }
    setIsExporting(true)
    let exportData: ActivityData
    try {
      exportData = await api.get<ActivityData>('/operations/activity', activityParams)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Không thể tải dữ liệu xuất CSV.')
      return
    } finally {
      setIsExporting(false)
    }

    const headers = [
      'Ngày',
      'Mã NV',
      'Họ và tên',
      'Cửa hàng',
      'Phòng ban',
      'Ca làm việc',
      'Khung giờ ca',
      'Check-in',
      'Check-out',
      'Thời lượng thô',
      'Giờ tính công',
      'Nghỉ giữa ca',
      'Trễ ghi nhận / xác nhận (phút)',
      'Sớm ghi nhận / xác nhận (phút)',
      'Ngoài ca ghi nhận chưa duyệt (giờ)',
      'OT VERIFIED (giờ)',
      'Đối chiếu ca',
      'Đánh giá vào/ra',
      'Chất lượng phiên',
      'Cờ cảnh báo',
      'Lý do xác nhận vắng',
    ]

    const rows: string[][] = []

    for (const person of exportData.employees) {
      const exportSessions = (person.sessions || []).filter(session => !isPendingActivityReview(session))
      if (!person.sessions.length) {
        rows.push([
          applied.dateMode === 'range' ? `${applied.fromDate} đến ${applied.toDate}` : applied.day,
          person.employee_code || '',
          person.employee_name,
          person.store_name || '',
          person.department_name || '',
          'Chưa phân ca',
          '—',
          '—',
          '—',
          '—',
          '0',
          '0',
          '0',
          '0',
          '0',
          '0',
          '—',
          'Chưa chấm công',
          'Chưa chấm công',
          '',
          '',
        ])
      } else if (exportSessions.length) {
        for (const s of exportSessions) {
          const isAbsent = s.is_confirmed_absence
          const rawDuration = s.raw_duration_minutes
            ? formatDurationDetailed(s.raw_duration_minutes)
            : '—'
          const workHours = isAbsent ? '0h' : !s.check_out_time
            ? 'Chưa chốt'
            : s.payable_hours !== null && s.payable_hours !== undefined
              ? `${Number(s.payable_hours).toFixed(2)}h`
              : 'Chưa đủ dữ liệu'
          const lateText = Number(s.late_minutes || 0) <= 0
            ? '0'
            : s.is_valid_late
              ? `${Number(s.verified_late_minutes ?? s.late_minutes)} (vi phạm đã xác nhận)`
              : s.is_grace_late
                ? `${Number(s.grace_late_minutes ?? s.late_minutes)} (ân hạn)`
                : `${Number(s.late_minutes)} (ghi nhận, không tính vi phạm)`
          const earlyText = Number(s.early_minutes || 0) <= 0
            ? '0'
            : s.is_valid_early
              ? `${Number(s.verified_early_minutes ?? s.early_minutes)} (đã xác nhận)`
              : `${Number(s.early_minutes)} (ghi nhận, không tính vi phạm)`
          const breakM = s.break_minutes != null ? `${s.break_minutes}p` : '—'
          const schedTime = s.scheduled_start && s.scheduled_end
            ? `${s.scheduled_start.slice(0, 5)} - ${s.scheduled_end.slice(0, 5)}`
            : '—'

          rows.push([
            s.work_date ? String(s.work_date).slice(0, 10) : applied.day,
            person.employee_code || '',
            person.employee_name,
            s.attendance_store_name || person.store_name || '',
            person.department_name || '',
            s.shift_name || 'Chưa gán ca',
            schedTime,
            s.check_in_time ? time(s.check_in_time) : '—',
            s.check_out_time ? time(s.check_out_time) : isAbsent ? '—' : 'Chưa ra',
            rawDuration,
            workHours,
            breakM,
            isAbsent ? '—' : lateText,
            isAbsent ? '—' : earlyText,
            String(s.outside_schedule_hours ?? 0),
            s.verified_ot_source_available === false
              ? 'Nguồn chưa khả dụng'
              : String(s.verified_ot_hours ?? 0),
            s.shift_reconciliation || scheduleLabels[s.schedule_status] || s.schedule_status,
            isAbsent ? attendanceLabels.ABSENT : s.entry_evaluation || 'Đúng giờ',
            isAbsent ? '—' : qualityLabels[s.session_quality_status || 'NORMAL']?.label || 'Bình thường',
            (s.quality_flags || []).map((f: string) => formatQualityFlag(f)).join('; '),
            isAbsent ? s.hr_review?.reason || s.notes || '' : '',
          ])
        }
      }
    }

    const csvContent =
      '\uFEFF' +
      [headers.join(','), ...rows.map(r => r.map(c => `"${String(c).replace(/"/g, '""')}"`).join(','))].join(
        '\r\n'
      )

    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `NhatKyChamCong_${applied.dateMode === 'range' ? `${applied.fromDate}_${applied.toDate}` : applied.day}.csv`
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(url)
  }

  // Summary Metrics from API
  const summary = data?.summary || {}

  return (
    <div className="page-container operations-page">
      <div className="fund-header-row page-header" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 16 }}>
        <div className="fund-header-title">
          <h1 className="page-title">
            Nhật ký làm việc &amp; Hoạt động
          </h1>
          <p className="page-subtitle" style={{ margin: '4px 0 0', fontSize: '13px', color: 'var(--text-secondary)' }}>
            Đối soát trực quan tình hình làm việc, tính giờ công thực tế và kiểm tra minh chứng theo ca
          </p>
        </div>

        <div className="fund-actions-bar" style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
          {attendanceContext && <Link to={attendanceContext.backTo} className="btn btn-secondary">
            <ArrowLeft size={15} aria-hidden="true" />
            Về bảng công
          </Link>}
          <button
            type="button"
            className="btn btn-secondary"
            onClick={handleExportCsv}
            disabled={isExporting}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
            title="Xuất bảng dữ liệu hiện hành ra file Excel CSV"
          >
            {Icons.download}
            <span>Xuất CSV</span>
          </button>
        </div>
      </div>

      {/* BỘ LỌC THỜI GIAN & ĐỐI TƯỢNG (MỤC 8) */}
      <div className="card activity-filter-card">
        {/* Preset Range Selector */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10 }}>
          <div className="date-preset-pills">
            <span style={{ fontSize: '12px', fontWeight: 700, color: 'var(--text-secondary)', marginRight: 4 }}>
              Kỳ tra cứu:
            </span>
            <button
              type="button"
              className={`date-preset-btn ${preset === 'today' ? 'is-active' : ''}`}
              onClick={() => handleSelectPreset('today')}
            >
              Hôm nay
            </button>
            <button
              type="button"
              className={`date-preset-btn ${preset === 'yesterday' ? 'is-active' : ''}`}
              onClick={() => handleSelectPreset('yesterday')}
            >
              Hôm qua
            </button>
            <button
              type="button"
              className={`date-preset-btn ${preset === '7days' ? 'is-active' : ''}`}
              onClick={() => handleSelectPreset('7days')}
            >
              7 ngày qua
            </button>
            <button
              type="button"
              className={`date-preset-btn ${preset === 'this_month' ? 'is-active' : ''}`}
              onClick={() => handleSelectPreset('this_month')}
            >
              Tháng này
            </button>
            <button
              type="button"
              className={`date-preset-btn ${preset === 'custom' ? 'is-active' : ''}`}
              onClick={() => handleSelectPreset('custom')}
            >
              Tùy chọn khoảng ngày
            </button>
          </div>

          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <span style={{ fontSize: '12px', color: 'var(--text-tertiary)' }}>
              Chế độ:{' '}
              <strong>{dateMode === 'range' ? 'Khoảng ngày (Tối đa 31 ngày)' : 'Một ngày'}</strong>
            </span>
          </div>
        </div>

        {/* Date Inputs & Dimension Filters */}
        <div className="date-inputs-row">
          {dateMode === 'single' ? (
            <DatePicker value={day} onChange={setDay} label="Ngày tham chiếu" />
          ) : (
            <>
              <DatePicker value={fromDate} onChange={setFromDate} label="Từ ngày" />
              <DatePicker value={toDate} onChange={setToDate} label="Đến ngày" />
            </>
          )}

          {manager &&
            (['employee_id', 'department_id', 'store_id'] as const).map(
              (key, index) => (
                <label key={key} className="filter-select-label">
                  <span className="form-label">{['Nhân viên', 'Phòng ban', 'Cửa hàng'][index]}</span>
                  <select
                    className="form-select"
                    value={
                      storeOnly && key === 'store_id'
                        ? String(user.store_id)
                        : filters[key]
                    }
                    disabled={storeOnly && key === 'store_id'}
                    onChange={event =>
                      setFilters({ ...filters, [key]: event.target.value })
                    }
                  >
                    <option value="">Tất cả</option>
                    {(index === 0
                      ? options.employees
                      : index === 1
                      ? options.departments
                      : options.stores
                    ).map((item: any) => (
                      <option
                        key={item.id || item.employee_id}
                        value={item.id || item.employee_id}
                      >
                        {item.name || item.full_name}
                      </option>
                    ))}
                  </select>
                </label>
              )
            )}

          <button
            type="button"
            className="btn btn-primary"
            onClick={() =>
              setApplied({
                dateMode,
                day,
                fromDate,
                toDate,
                ...filters,
              })
            }
          >
            Lọc dữ liệu
          </button>

          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              const empty = { employee_id: '', department_id: '', store_id: '' }
              setPreset('today')
              setDateMode('single')
              setDay(todayStr)
              setFromDate(todayStr)
              setToDate(todayStr)
              setFilters(empty)
              setApplied({
                dateMode: 'single',
                day: todayStr,
                fromDate: todayStr,
                toDate: todayStr,
                ...empty,
              })
              setGroup('auto')
              setKind('all')
              setSearchTerm('')
            }}
          >
            Đặt lại
          </button>
        </div>
      </div>

      {error && (
        <p role="alert" className="text-danger" style={{ margin: '4px 0', display: 'flex', alignItems: 'center', gap: '6px' }}>
          <span className="status-pill rejected" style={{ padding: '1px 6px', fontSize: '11px' }}>Lỗi</span>
          <span>{error}</span>
        </p>
      )}

      {lockedPeriods.length > 0 && (
        <p role="status" className="badge badge-warning">Kỳ lương đã khóa · {lockedPeriods.join(', ')}</p>
      )}

      {/* DẢI 8 THẺ KPI CHUẨN 2 HÀNG (MỤC 7) */}
      <div className="kpi-8-grid">
        <div className="card kpi-hover-card kpi-card">
          <span className="kpi-card-title">NHÂN VIÊN THEO LỊCH</span>
          <div className="kpi-card-value">
            {summary.scheduled_employees !== undefined ? summary.scheduled_employees : summary.total ?? '—'}
            <span className="kpi-card-unit">người</span>
          </div>
          <span className="kpi-card-subtext">Có ca phân công hợp lệ</span>
        </div>

        <div className="card kpi-hover-card kpi-card">
          <span className="kpi-card-title">ĐÃ CHẤM CÔNG</span>
          <div className="kpi-card-value">
            {summary.checked_in ?? '—'}
            <span className="kpi-card-unit">người</span>
          </div>
          <span className="kpi-card-subtext">Đã phát sinh lượt check-in</span>
        </div>

        <div className="card kpi-hover-card kpi-card">
          <span className="kpi-card-title">ĐANG LÀM VIỆC</span>
          <div className="kpi-card-value">
            {summary.working ?? '—'}
            <span className="kpi-card-unit">người</span>
          </div>
          <span className="kpi-card-subtext">Đang trong ca (chưa check-out)</span>
        </div>

        <div className="card kpi-hover-card kpi-card activity-kpi-attendance-gaps">
          <div>
            <span className="kpi-card-title">CHƯA CHẤM CÔNG</span>
            <div className="kpi-card-value">
              {summary.not_checked_in ?? '—'}
              <span className="kpi-card-unit">người</span>
            </div>
          </div>
          <div>
            <span className="kpi-card-title">VẮNG ĐÃ XÁC NHẬN</span>
            <div className="kpi-card-value">
              {summary.absent_employees ?? '—'}
              <span className="kpi-card-unit">người</span>
            </div>
            {summary.absent_sessions != null && <span className="kpi-card-subtext">{summary.absent_sessions} ca vắng</span>}
          </div>
        </div>

        <div className="card kpi-hover-card kpi-card">
          <span className="kpi-card-title">ĐI MUỘN</span>
          <div className="kpi-card-value">
            {summary.late_employees !== undefined ? summary.late_employees : summary.late ?? '—'}
            <span className="kpi-card-unit">người vi phạm</span>
          </div>
          <span className="kpi-card-subtext">
            {summary.late_sessions !== undefined ? `${summary.late_sessions} phiên đi muộn` : 'Chi tiết các phiên trễ'}
          </span>
        </div>

        <div className="card kpi-hover-card kpi-card">
          <span className="kpi-card-title">VỀ SỚM</span>
          <div className="kpi-card-value">
            {summary.early_employees !== undefined ? summary.early_employees : summary.early ?? '—'}
            <span className="kpi-card-unit">người về sớm</span>
          </div>
          <span className="kpi-card-subtext">
            {summary.early_sessions !== undefined ? `${summary.early_sessions} phiên về sớm` : 'Chi tiết phiên sớm'}
          </span>
        </div>

        <div className="card kpi-hover-card kpi-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span className="kpi-card-title">PHIÊN CHỜ HR · ĐÃ ẨN</span>
            <span className="status-pill" style={{ fontSize: '9.5px', padding: '0 4px', lineHeight: '14px', textTransform: 'none' }}>Đã lọc</span>
          </div>
          <div className="kpi-card-value">
            {summary.excluded_hr_review_sessions ?? 0}
            <span className="kpi-card-unit">phiên</span>
          </div>
          <span className="kpi-card-subtext">Theo dõi và xử lý tại Quản lý công</span>
        </div>

        <div className="card kpi-hover-card kpi-card">
          <span className="kpi-card-title">PHIÊN NGẮN (≤15P)</span>
          <div className="kpi-card-value">
            {summary.short_sessions ?? '—'}
            <span className="kpi-card-unit">phiên</span>
          </div>
          <span className="kpi-card-subtext">Chỉ số theo dõi kỹ thuật</span>
        </div>
      </div>

      {/* TOOLBAR TÙY CHỌN HIỂN THỊ */}
      <div className="operations-toolbar">
        <label>
          Tìm kiếm nhân viên
          <input
            type="text"
            className="form-input"
            placeholder="Tên hoặc mã nhân viên..."
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
          />
        </label>

        <label>
          Nhóm dữ liệu theo
          <select
            className="form-select"
            value={group}
            onChange={event => setGroup(event.target.value)}
          >
            {Object.entries({
              auto: 'Tự động (Theo bối cảnh)',
              date: 'Ngày làm việc',
              store: 'Cửa hàng',
              department: 'Phòng ban',
              employee: 'Nhân viên',
              none: 'Không nhóm',
            }).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>

        <label>
          Bộ lọc trạng thái phiên
          <select
            className="form-select"
            value={kind}
            onChange={event => setKind(event.target.value)}
          >
            {Object.entries({
              all: 'Tất cả trạng thái',
              working: 'Đang làm việc (chưa ra)',
              late: 'Đi muộn (>15p)',
              early: 'Về sớm (>0p)',
              flagged: 'Có phiên cần rà soát',
              short: 'Phiên ngắn (≤15p)',
              ...attendanceLabels,
            }).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>

      {!data && !error && <p>Đang tải dữ liệu chấm công…</p>}
      {data && !Object.keys(grouped).length && (
        <div className="card" style={{ padding: 32, textAlign: 'center', color: 'var(--text-tertiary)' }}>
          Không tìm thấy lượt chấm công nào phù hợp với bộ lọc đã chọn.
        </div>
      )}

      {/* DANH SÁCH NHÓM & BẢNG CHI TIẾT PHIÊN (MỤC 6) */}
      {Object.entries(grouped).map(([groupTitle, people]) => (
        <section className="card activity-group-card" key={groupTitle}>
          <div className="activity-date-group-title">
            <span className="activity-date-group-name">{groupTitle}</span>
            <span className="activity-date-group-meta">
              {people.length} nhân viên · {people.reduce((acc, p) => acc + p.sessions.length, 0)} phiên
            </span>
          </div>

          {people.map(person => {
            const employeeDetails = sessionDetails[person.employee_id]
            const isLinkedEmployee = attendanceContext?.employeeId === applied.employee_id && String(person.employee_id) === applied.employee_id
            const sessionIds = new Set(person.sessions.map(session => session.attendance_id))
            const visibleSessions = Array.isArray(employeeDetails)
              ? employeeDetails.filter(session => sessionIds.has(session.attendance_id))
              : []
            const flaggedCount = person.sessions.filter(
              s =>
                (s.session_quality_status && s.session_quality_status !== 'NORMAL') ||
                (s.quality_flags && s.quality_flags.length > 0)
            ).length

            return (
              <details className="activity-person-details" key={`${groupTitle}-${person.employee_id}`}
                open={isLinkedEmployee || undefined}
                onToggle={event => {
                  if (event.currentTarget.open && person.sessions.length) void loadSessionDetails(person.employee_id)
                }}>
                <summary>
                  <span className="activity-expand-indicator" aria-hidden="true">
                    {Icons.chevronRight}
                  </span>
                  <span className="activity-person-main">
                    <strong className="activity-person-name">
                      {person.employee_code ? `[${person.employee_code}] ` : ''}
                      {person.employee_name}
                    </strong>
                    <span className="activity-person-meta">
                      {person.store_name || 'Chưa gán CH'} · {person.department_name || 'Chưa gán PB'}
                    </span>
                  </span>
                  <span className="activity-person-count">
                    {person.sessions.length} phiên
                    {person.sessions.length === 0 ? ' · Chưa check-in' : ''}
                  </span>

                  {flaggedCount > 0 && (
                    <span
                      className="person-flag-badge"
                      title={`${flaggedCount} phiên bất thường cần kiểm tra`}
                    >
                      <AlertTriangle size={11} aria-hidden="true" />
                      <span>{flaggedCount} phiên cần rà soát</span>
                    </span>
                  )}
                </summary>

                {person.sessions.length > 0 && employeeDetails === 'error' ? (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => {
                    setSessionDetails(previous => {
                      const next = { ...previous }
                      delete next[person.employee_id]
                      return next
                    })
                    void loadSessionDetails(person.employee_id)
                  }}>Thử tải lại chi tiết</button>
                ) : person.sessions.length > 0 && !employeeDetails ? (
                  <p role="status">Đang tải chi tiết chấm công…</p>
                ) : (
                <div className="activity-session-table-wrap">
                  <table className="data-table activity-session-table">
                    <colgroup>
                      <col className="col-shift" />
                      <col className="col-inout" />
                      <col className="col-duration" />
                      <col className="col-deviation" />
                      <col className="col-outside" />
                      <col className="col-assess" />
                      <col className="col-proof" />
                    </colgroup>
                    <thead>
                      <tr>
                        <th>Ca làm việc</th>
                        <th className="is-center">Vào → Ra</th>
                        <th>Thời lượng</th>
                        <th className="is-center">Trễ / Sớm</th>
                        <th className="is-center">Ngoài ca · OT</th>
                        <th className="is-center" title="Đối chiếu ca · Đánh giá vào/ra · Chất lượng phiên">Đánh giá</th>
                        <th className="is-center">Minh chứng</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visibleSessions.map(session => {
                        const isAbsent = session.is_confirmed_absence
                        const periodLocked = isPeriodLocked(session.work_date)
                        const isLateViolation = Boolean(session.is_valid_late)
                        const isGraceLate = Boolean(session.is_grace_late)
                        const isEarlyViolation = Boolean(session.is_valid_early)

                        let qualityLabel = 'Bình thường'
                        let qualityTone: StatusTone = 'success'
                        if (session.review_status === 'RESOLVED' && session.hr_review) {
                          qualityLabel = 'HR đã xử lý'
                          qualityTone = 'info'
                        } else if (session.session_quality_status && session.session_quality_status !== 'NORMAL') {
                          const qObj = qualityLabels[session.session_quality_status]
                          qualityLabel = qObj?.label || session.session_quality_status
                          qualityTone =
                            session.session_quality_status === 'SHORT_SESSION'
                              ? 'warning'
                              : session.session_quality_status === 'OPEN_SESSION' || session.session_quality_status === 'OUTSIDE_SHIFT'
                              ? 'info'
                              : 'error'
                        } else if (isLateViolation) {
                          qualityLabel = `Đi trễ (${session.late_minutes}p)`
                          qualityTone = 'error'
                        } else if (isEarlyViolation) {
                          qualityLabel = `Về sớm (${session.early_minutes}p)`
                          qualityTone = 'warning'
                        } else if (isGraceLate) {
                          qualityLabel = `Trễ ${session.late_minutes}p (Ân hạn)`
                          qualityTone = 'success'
                        }
                        const qualityFlagsText = (session.quality_flags || []).map(f => formatQualityFlag(f)).join(' · ')

                        const rawDurationFmt = formatDurationDetailed(session.raw_duration_minutes)
                        const outsideHours = Number(session.outside_schedule_hours ?? 0)
                        const breakMinutes = session.break_minutes
                        const workHoursText = isAbsent ? '0 giờ công' : !session.check_out_time
                          ? 'Chưa chốt'
                          : session.payable_hours !== null && session.payable_hours !== undefined
                            ? `${Number(session.payable_hours).toFixed(2)}h công`
                            : 'Chưa đủ dữ liệu'

                        const reconcText =
                          session.shift_reconciliation ||
                          scheduleLabels[session.schedule_status] ||
                          session.schedule_status ||
                          'Chưa đối chiếu'
                        const reconcTone: StatusTone =
                          reconcText === 'Khớp ca'
                            ? 'success'
                            : reconcText === 'Sai ca phân công'
                            ? 'error'
                            : reconcText === 'Ngoài lịch ca'
                            ? 'warning'
                            : reconcText === 'Đã xác nhận đổi ca'
                            ? 'info'
                            : 'neutral'

                        const evalText = session.entry_evaluation || 'Đúng giờ'
                        const evalTone: StatusTone = session.is_valid_late
                          ? 'error'
                          : session.is_valid_early
                            ? 'warning'
                            : evalText.includes('Chưa')
                              ? 'info'
                              : 'success'

                        const needsHrAction =
                          !isAbsent && manager &&
                          (session.session_quality_status === 'NEEDS_REVIEW' ||
                            session.needs_hr_review ||
                            (session.quality_flags && session.quality_flags.length > 0) ||
                            session.session_quality_status === 'SHORT_SESSION' ||
                            session.session_quality_status === 'OPEN_SESSION' ||
                            isLateViolation)

                        return (
                          <tr key={session.attendance_id}>
                            {/* 1. Ca làm việc & khung giờ */}
                            <td data-label="Ca làm việc">
                              <div className="scheduled-shift-box">
                                <span className="scheduled-shift-title">{session.shift_name || 'Chưa gán ca'}</span>
                                {session.scheduled_start && session.scheduled_end && (
                                  <span className="scheduled-shift-time">
                                    {session.scheduled_start.slice(0, 5)} – {session.scheduled_end.slice(0, 5)}
                                  </span>
                                )}
                                <span className="scheduled-shift-store">
                                  {session.attendance_store_name || person.store_name}
                                </span>
                              </div>
                            </td>

                            {/* 2. Vào → Ra */}
                            <td data-label="Vào → Ra" className="is-center">
                              {isAbsent ? '—' : <span className="activity-inout">
                                <strong>{time(session.check_in_time)}</strong>
                                <span className="activity-inout-arrow" aria-hidden="true">→</span>
                                {session.check_out_time ? (
                                  <strong>{time(session.check_out_time)}</strong>
                                ) : (
                                  <span className="activity-inout-open">Chưa ra</span>
                                )}
                              </span>}
                            </td>

                            {/* 3. Thời lượng */}
                            <td data-label="Thời lượng">
                              <div className="duration-box">
                                <span className="duration-raw">{rawDurationFmt}</span>
                                <span className="duration-work">
                                  Tính công: <strong>{workHoursText}</strong>
                                </span>
                                {!isAbsent && breakMinutes != null && breakMinutes > 0 && (
                                  <span className="duration-break" title="Nghỉ theo ca (tham khảo)">
                                    Nghỉ ca: {formatDurationDetailed(breakMinutes)}
                                  </span>
                                )}
                              </div>
                            </td>

                            {/* 4. Trễ / Sớm */}
                            <td data-label="Trễ / Sớm" className="is-center">
                              {isAbsent ? '—' : <div className="activity-deviation">
                                {(session.late_minutes ?? 0) > 0 ? (
                                  <span className={isLateViolation ? 'is-late' : isGraceLate ? 'is-grace' : 'is-muted'}>
                                    {isLateViolation
                                      ? `Trễ ${session.verified_late_minutes ?? session.late_minutes}p (đã xác nhận)`
                                      : isGraceLate
                                        ? `Trễ ${session.grace_late_minutes ?? session.late_minutes}p (ân hạn)`
                                        : `Trễ ghi nhận ${session.late_minutes}p (không tính vi phạm)`}
                                  </span>
                                ) : null}
                                {(session.early_minutes ?? 0) > 0 ? (
                                  <span className={isEarlyViolation ? 'is-early' : 'is-muted'}>
                                    {isEarlyViolation
                                      ? `Sớm ${session.verified_early_minutes ?? session.early_minutes}p (đã xác nhận)`
                                      : `Sớm ghi nhận ${session.early_minutes}p (không tính vi phạm)`}
                                  </span>
                                ) : null}
                                {(session.late_minutes ?? 0) <= 0 && (session.early_minutes ?? 0) <= 0 && (
                                  <span className="is-muted">Đúng giờ</span>
                                )}
                              </div>}
                            </td>

                            {/* 5. Ngoài ca · OT */}
                            <td data-label="Ngoài ca · OT" className="is-center">
                              {isAbsent ? '—' : <div className="activity-deviation">
                                {outsideHours > 0 ? (
                                  <span className="outside-schedule-val" title="Giờ ghi nhận ngoài khung ca (chưa phải OT được duyệt)">
                                    Ngoài ca {outsideHours}h
                                  </span>
                                ) : (
                                  <span className="is-muted">0h ngoài ca</span>
                                )}
                                {session.verified_ot_source_available === false ? (
                                  <span className="is-muted" title="Không đọc được nguồn OT đã đối soát; không thay bằng giờ OT legacy.">
                                    Nguồn OT VERIFIED chưa khả dụng
                                  </span>
                                ) : session.has_verified_ot && (session.verified_ot_hours ?? 0) > 0 ? (
                                  <span
                                    className="badge-ot-verified"
                                    title={`Đơn OT #${session.ot_request_id} đã duyệt & đối soát VERIFIED`}
                                  >
                                    ✓ OT {session.verified_ot_hours}h
                                  </span>
                                ) : session.ot_request_id && session.ot_request_status === 'APPROVED' ? (
                                  <span className="badge-ot-pending" title={`Đơn OT #${session.ot_request_id} đang chờ đối soát`}>
                                    OT chờ đối soát
                                  </span>
                                ) : null}
                              </div>}
                            </td>

                            {/* 6. Đánh giá: đối chiếu ca · vào/ra · chất lượng (icon + popover) */}
                            <td data-label="Đánh giá" className="is-center td-activity-assess">
                              {isAbsent ? <span className="status-pill rejected">{attendanceLabels.ABSENT}</span> : <div className="act-status-group">
                                <StatusIconPill
                                  tone={reconcTone}
                                  icon={<Calendar size={14} aria-hidden="true" />}
                                  title="Đối chiếu ca"
                                  label={reconcText}
                                />
                                <StatusIconPill
                                  tone={evalTone}
                                  icon={<Clock size={14} aria-hidden="true" />}
                                  title="Đánh giá vào/ra"
                                  label={evalText}
                                />
                                <StatusIconPill
                                  tone={qualityTone}
                                  icon={
                                    qualityTone === 'success'
                                      ? <ShieldCheck size={14} aria-hidden="true" />
                                      : <AlertTriangle size={14} aria-hidden="true" />
                                  }
                                  title="Chất lượng phiên"
                                  label={qualityLabel}
                                  detail={qualityFlagsText || undefined}
                                />
                              </div>}
                              {needsHrAction && (
                                <button
                                  type="button"
                                  className="hr-resolve-action-btn"
                                  disabled={periodLocked}
                                  onClick={() => {
                                    if (!canResolveSession) {
                                      toast.error('Bạn không có quyền thao tác chức năng này')
                                      return
                                    }
                                    handleOpenResolveSession(session)
                                  }}
                                  title={
                                    periodLocked
                                      ? 'Kỳ lương đã khóa'
                                      : !canResolveSession
                                      ? 'Bạn không có quyền thao tác chức năng này'
                                      : 'HR Ra quyết định xử lý cho phiên chấm công này'
                                  }
                                  style={!canResolveSession ? { opacity: 0.65, cursor: 'not-allowed' } : undefined}
                                >
                                  {Icons.shield}
                                  <span>HR Xử lý</span>
                                </button>
                              )}
                            </td>

                            {/* 7. Minh chứng */}
                            <td data-label="Minh chứng" className="is-center">
                              <div className="activity-proof-list">
                                {isAbsent ? (
                                  <span className="activity-absence-reason">
                                    {session.hr_review?.reason || session.notes || 'Chưa lưu lý do xác nhận'}
                                  </span>
                                ) : (session.proofs || []).length ? (
                                  session.proofs?.map(proof => (
                                    <button
                                      type="button"
                                      className={`activity-proof-view ${
                                        proof.check_type === 'CHECK_IN' ? 'is-check-in' : 'is-check-out'
                                      }`}
                                      key={proof.proof_id}
                                      onClick={() => openProof(proof, person, session)}
                                      aria-label={proof.check_type === 'CHECK_IN' ? 'Xem ảnh check-in' : 'Xem ảnh check-out'}
                                      title={proof.check_type === 'CHECK_IN' ? 'Ảnh minh chứng Check-in' : 'Ảnh minh chứng Check-out'}
                                    >
                                      {Icons.eye}
                                      <span>{proof.check_type === 'CHECK_IN' ? 'Vào' : 'Ra'}</span>
                                    </button>
                                  ))
                                ) : session.missing_proof ? (
                                  <span className="activity-missing-proof-badge" title="Phiên chấm công thiếu minh chứng ảnh bắt buộc">
                                    Thiếu minh chứng
                                  </span>
                                ) : (
                                  <span className="activity-card-proof-badge" title="Chấm công qua thiết bị thẻ từ / vân tay tại cửa hàng">
                                    Chấm qua thẻ
                                  </span>
                                )}
                              </div>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
                )}
              </details>
            )
          })}
        </section>
      ))}

      {/* MODAL XEM ẢNH MINH CHỨNG & THÔNG TIN ĐỐI SOÁT */}
      {viewer && (
        <div
          className="activity-proof-overlay"
          role="presentation"
          onMouseDown={event => {
            if (event.target === event.currentTarget) setViewer(null)
          }}
        >
          <section
            className="activity-proof-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="activity-proof-title"
          >
            <header>
              <div>
                <h2 id="activity-proof-title">Minh chứng chấm công</h2>
                <p>
                  {viewer.proof.check_type === 'CHECK_IN' ? 'Check-in' : 'Check-out'} ·{' '}
                  {viewer.employee.employee_name}
                </p>
              </div>
              <button
                type="button"
                className="activity-proof-close"
                onClick={() => setViewer(null)}
                aria-label="Đóng"
              >
                {Icons.close}
              </button>
            </header>
            <div className="activity-proof-content">
              <div className="activity-proof-image-pane">
                <ProtectedProofImage
                  proofId={viewer.proof.proof_id}
                  size="full"
                  alt="Ảnh minh chứng chấm công"
                  zoom={zoom}
                />
              </div>
              <aside className="activity-proof-details">
                <h3>Chi tiết đối soát phiên làm việc</h3>
                <dl>
                  <dt>Nhân viên</dt>
                  <dd>
                    <strong className="activity-proof-employee">
                      {viewer.employee.employee_code ? `[${viewer.employee.employee_code}] ` : ''}
                      {viewer.employee.employee_name}
                    </strong>
                  </dd>

                  <dt>Ca làm quy định</dt>
                  <dd>
                    {viewer.session.shift_name || 'Chưa gán ca'}
                    {viewer.session.scheduled_start &&
                      viewer.session.scheduled_end &&
                      ` (${viewer.session.scheduled_start.slice(0, 5)} - ${viewer.session.scheduled_end.slice(0, 5)})`}
                  </dd>

                  <dt>Thời gian thực tế</dt>
                  <dd>
                    Vào: <strong>{time(viewer.session.check_in_time)}</strong> · Ra:{' '}
                    <strong>{time(viewer.session.check_out_time)}</strong>
                  </dd>

                  <dt>Thời lượng &amp; Giờ công</dt>
                  <dd>
                    Có mặt: {formatDurationDetailed(viewer.session.raw_duration_minutes)} · Tính công:{' '}
                    <strong>
                      {!viewer.session.check_out_time
                        ? 'Chưa chốt'
                        : viewer.session.payable_hours !== null && viewer.session.payable_hours !== undefined
                          ? `${Number(viewer.session.payable_hours).toFixed(2)} giờ`
                          : 'Chưa đủ dữ liệu'}
                    </strong>
                  </dd>

                  <dt>Ngoài ca ghi nhận</dt>
                  <dd>{Number(viewer.session.outside_schedule_hours ?? 0).toFixed(2)} giờ · chưa phải OT được duyệt</dd>

                  <dt>OT đối soát VERIFIED</dt>
                  <dd>
                    {viewer.session.verified_ot_source_available === false
                      ? 'Nguồn OT VERIFIED chưa khả dụng'
                      : viewer.session.has_verified_ot
                        ? `${Number(viewer.session.verified_ot_hours ?? 0).toFixed(2)} giờ`
                        : '0.00 giờ'}
                  </dd>

                  <dt>A. Đối chiếu ca</dt>
                  <dd>
                    <span className="badge-reconc badge-reconc-matched">
                      {viewer.session.shift_reconciliation ||
                        scheduleLabels[viewer.session.schedule_status] ||
                        viewer.session.schedule_status}
                    </span>
                  </dd>

                  <dt>B. Đánh giá giờ vào/ra</dt>
                  <dd>
                    <strong>{viewer.session.entry_evaluation || 'Đúng giờ'}</strong>
                  </dd>

                  <dt>C. Chất lượng phiên</dt>
                  <dd>
                    <span
                      className={
                        qualityLabels[viewer.session.session_quality_status || 'NORMAL']?.className ||
                        'badge-quality-normal'
                      }
                    >
                      {viewer.session.review_status === 'RESOLVED' && viewer.session.hr_review
                        ? 'HR đã xử lý'
                        : qualityLabels[viewer.session.session_quality_status || 'NORMAL']?.label || 'Bình thường'}
                    </span>
                    {viewer.session.quality_flags && viewer.session.quality_flags.length > 0 && (
                      <div style={{ fontSize: '11px', color: 'var(--status-warning)', marginTop: 4 }}>
                        Cờ: {viewer.session.quality_flags.map(f => formatQualityFlag(f)).join(', ')}
                      </div>
                    )}
                  </dd>

                  <dt>Tọa độ GPS thiết bị</dt>
                  <dd>
                    {viewer.proof.latitude.toFixed(6)}, {viewer.proof.longitude.toFixed(6)}
                  </dd>
                  {viewer.proof.distance_meters !== null && viewer.proof.distance_meters !== undefined && (
                    <>
                      <dt>Khoảng cách kiểm tra</dt>
                      <dd>
                        {Math.round(viewer.proof.distance_meters)}m (bán kính cho phép: {viewer.proof.radius_meters || 100}m)
                      </dd>
                    </>
                  )}
                </dl>
              </aside>
            </div>
            <footer>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setZoom(value => Math.max(0.75, value - 0.25))}
              >
                {Icons.zoomOut} Thu nhỏ
              </button>
              <span>{Math.round(zoom * 100)}%</span>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setZoom(value => Math.min(2.5, value + 0.25))}
              >
                {Icons.zoomIn} Phóng to
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setViewer(null)}
              >
                Đóng
              </button>
            </footer>
          </section>
        </div>
      )}

      {/* HR Resolution Modal (ATT-UI-05B Item 5) */}
      {resolvingSession && !isPeriodLocked(resolvingSession.work_date) && (
        <AttendanceResolutionModal
          session={resolvingSession}
          availableShifts={availableShifts}
          decision={resolutionDecision}
          reason={resolutionReason}
          newShiftId={resolutionNewShiftId}
          adjustedCheckIn={adjustedCheckIn}
          adjustedCheckOut={adjustedCheckOut}
          verificationSource={verificationSource}
          evidenceRef={evidenceRef}
          verificationSources={verificationSources}
          isSubmitting={submittingResolution}
          error={resolutionError}
          onDecisionChange={setResolutionDecision}
          onReasonChange={setResolutionReason}
          onNewShiftIdChange={setResolutionNewShiftId}
          onAdjustedCheckInChange={setAdjustedCheckIn}
          onAdjustedCheckOutChange={setAdjustedCheckOut}
          onVerificationSourceChange={setVerificationSource}
          onEvidenceRefChange={setEvidenceRef}
          onCancel={() => setResolvingSession(null)}
          onSubmit={handleExecuteResolution}
        />
      )}
    </div>
  )
}

