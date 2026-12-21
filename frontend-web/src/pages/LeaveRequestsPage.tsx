import { DatePicker } from '../components/common/DatePicker'
import { toast } from 'sonner'
import { confirmAction } from '../components/common/ConfirmDialog'
import { useCompanyProfile } from '../hooks/useCompanyProfile'
import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import { createPortal } from 'react-dom'
import { useSearchParams } from 'react-router-dom'
import { Icons } from '../components/common/Icons'
import { StatCard } from '../components/common/StatCard'
import { EmptyState } from '../components/common/EmptyState'
import { EmployeeSearchSelect } from '../components/common/EmployeeSearchSelect'
import { useA4PortraitPrintPage } from '../components/common/PayslipHoverItem'
import { LEAVE_STATUS_LABELS } from '../constants/navigation'
import { formatDate } from '../utils/formatters'
import type { LeaveRequest, LeaveBalance, LeaveType, LeaveRequestCreate, EmployeeOption, PublicHoliday } from '../types'
import { leaveApi, employeeApi, payrollApi } from '../services/api'
import { TablePagination, useClientPagination } from '../components/common/TablePagination'
import './LeavePrint.css'

export interface LeaveRequestsPageProps {
  user: any
  personal?: boolean
}

const vietnamDate = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Ho_Chi_Minh', year: 'numeric', month: '2-digit', day: '2-digit',
})

function isAwaitingLeaveApproval(request: LeaveRequest): boolean {
  return request.status === 'PENDING' || request.status === 'STORE_APPROVED'
}

function leaveDisplayStatus(request: LeaveRequest, today: string): string {
  return isAwaitingLeaveApproval(request) && request.end_date && request.end_date < today
    ? 'OVERDUE'
    : request.status
}

function getStatusBadgeClass(status: string): string {
  switch (status) {
    case 'HR_APPROVED':
      return 'active' // green
    case 'STORE_APPROVED':
      return 'badge-blue'
    case 'PENDING':
      return 'pending' // amber
    case 'OVERDUE':
      return 'warning'
    case 'REJECTED':
      return 'rejected' // red
    case 'CANCELLED':
      return 'badge-gray'
    default:
      return 'pending'
  }
}

function getStatusDisplayLabel(status: string, req?: LeaveRequest | null): string {
  const isHrOrAdminReq = Boolean(
    req?.is_hr_or_admin_request ?? (
      req?.position_name === 'Trưởng phòng Nhân sự' ||
      req?.position_name === 'Quản trị viên' ||
      req?.position_name === 'Giám đốc'
    )
  )
  const isChtReq = Boolean(req?.is_store_manager_request || req?.position_name === 'Cửa hàng trưởng' || (!req?.store_id && !isHrOrAdminReq))
  switch (status) {
    case 'PENDING':
      if (isHrOrAdminReq) return 'Chờ Giám đốc duyệt'
      return isChtReq ? 'Chờ HR duyệt' : 'Chờ CHT duyệt'
    case 'STORE_APPROVED':
      return 'Chờ HR duyệt'
    case 'OVERDUE':
      return 'Quá hạn'
    case 'HR_APPROVED':
      return req?.director_approved_at ? 'Giám đốc đã duyệt' : 'Đã duyệt'
    case 'REJECTED':
      return req?.hr_approved_at || req?.director_approved_at ? 'Đã hủy duyệt' : 'Đã từ chối'
    case 'CANCELLED':
      return 'Đã hủy'
    default:
      return LEAVE_STATUS_LABELS[status] || status
  }
}

function formatMonthDisplay(monthStr: string): string {
  if (!monthStr) return ''
  const parts = monthStr.split('-')
  if (parts.length === 2) {
    const [y, m] = parts
    return `${m}-${y}`
  }
  return monthStr
}

function formatFileSize(bytes: number): string {
  if (bytes <= 0) return '0 B'
  const kb = bytes / 1024
  if (kb < 1024) return `${Math.round(kb)} KB`
  return `${(kb / 1024).toFixed(1)} MB`
}

function parseAttachmentUrls(rawUrl?: string | null): {
  cloudinaryUrls: string[]
  cloudinaryUrl: string | null
  driveUrl: string | null
} {
  if (!rawUrl) return { cloudinaryUrls: [], cloudinaryUrl: null, driveUrl: null }
  const parts = rawUrl.split('|').map(s => s.trim()).filter(Boolean)
  const cloudinaryUrls: string[] = []
  let driveUrl: string | null = null

  for (const p of parts) {
    if (p.includes('cloudinary.com') || /\.(jpe?g|png|webp|gif|bmp|svg|pdf)($|\?)/i.test(p)) {
      cloudinaryUrls.push(p)
    } else if (!driveUrl) {
      driveUrl = p
    } else {
      cloudinaryUrls.push(p)
    }
  }

  if (cloudinaryUrls.length === 0 && !driveUrl && parts.length > 0) {
    driveUrl = parts[0]
  }

  return {
    cloudinaryUrls,
    cloudinaryUrl: cloudinaryUrls[0] || null,
    driveUrl,
  }
}

function getCloudinaryDisplayUrl(url?: string | null): string {
  if (!url) return ''
  // Nếu là tệp PDF lưu trên Cloudinary (/image/upload/ hoặc đuôi .pdf),
  // tự động chuyển đổi phần mở rộng sang .jpg để Cloudinary render trang xem trước,
  // tránh lỗi 401 deny or ACL failure của Cloudinary đối với direct .pdf delivery
  if (url.includes('cloudinary.com') && /\.pdf($|\?)/i.test(url)) {
    return url.replace(/\.pdf($|\?)/i, '.jpg$1')
  }
  return url
}

interface LocalProofFile {
  id: string
  file: File
  previewUrl: string
  name: string
  size: number
  isImage: boolean
}

export function LeaveRequestsPage({ user, personal = false }: LeaveRequestsPageProps) {
  const company = useCompanyProfile()
  const [searchParams, setSearchParams] = useSearchParams()
  const deepLinkPeriod = searchParams.get('period')
  const deepLinkEmployeeId = searchParams.get('employee_id')
  const deepLinkSearch = searchParams.get('search')
  const deepLinkLeaveKind = searchParams.get('leave_kind')
  const deepLinkTab = searchParams.get('tab')
  const deepLinkRequestId = searchParams.get('request_id')
  const handledLeaveDeepLinkRef = useRef<string | null>(null)

  const [leaveRequests, setLeaveRequests] = useState<LeaveRequest[]>([])
  const [leaveBalance, setLeaveBalance] = useState<LeaveBalance | null>(null)
  const [leaveTypes, setLeaveTypes] = useState<LeaveType[]>([])
  const [publicHolidays, setPublicHolidays] = useState<PublicHoliday[]>([])
  const [leaveStats, setLeaveStats] = useState<any>(null)
  const [calendarLeaves, setCalendarLeaves] = useState<LeaveRequest[]>([])

  const [activeTab, setActiveTab] = useState<'all' | 'pending' | 'overdue' | 'director_pending' | 'approved' | 'rejected' | 'calendar'>(() => {
    const allowed = ['all', 'pending', 'overdue', 'director_pending', 'approved', 'rejected', 'calendar'] as const
    if (deepLinkTab && (allowed as readonly string[]).includes(deepLinkTab)) {
      return deepLinkTab as typeof allowed[number]
    }
    return 'all'
  })
  const todayVietnam = vietnamDate.format(new Date())
  const [searchTerm, setSearchTerm] = useState(() => deepLinkSearch || '')
  const [selectedTypeFilter, setSelectedTypeFilter] = useState<string>('all')
  const [periodFilter, setPeriodFilter] = useState<string>(() => (
    deepLinkPeriod && /^\d{4}-(0[1-9]|1[0-2])$/.test(deepLinkPeriod) ? deepLinkPeriod : ''
  ))
  const [leaveKindFilter, setLeaveKindFilter] = useState<'all' | 'paid' | 'unpaid' | 'maternity'>(() => (
    deepLinkLeaveKind === 'paid' || deepLinkLeaveKind === 'unpaid' || deepLinkLeaveKind === 'maternity' ? deepLinkLeaveKind : 'all'
  ))
  const [employeeIdFilter, setEmployeeIdFilter] = useState<number | null>(() => {
    const parsed = deepLinkEmployeeId ? Number(deepLinkEmployeeId) : NaN
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null
  })
  const [calendarMonth, setCalendarMonth] = useState<string>(() => (
    deepLinkPeriod && /^\d{4}-(0[1-9]|1[0-2])$/.test(deepLinkPeriod)
      ? deepLinkPeriod
      : new Date().toISOString().slice(0, 7)
  ))

  useEffect(() => {
    if (deepLinkPeriod && /^\d{4}-(0[1-9]|1[0-2])$/.test(deepLinkPeriod)) {
      setPeriodFilter(deepLinkPeriod)
      setCalendarMonth(deepLinkPeriod)
    }
    if (deepLinkSearch !== null) {
      setSearchTerm(deepLinkSearch)
    }
    if (deepLinkLeaveKind === 'paid' || deepLinkLeaveKind === 'unpaid' || deepLinkLeaveKind === 'maternity') {
      setLeaveKindFilter(deepLinkLeaveKind)
    }
    if (deepLinkEmployeeId) {
      const parsed = Number(deepLinkEmployeeId)
      if (Number.isFinite(parsed) && parsed > 0) setEmployeeIdFilter(parsed)
    }
    const allowed = ['all', 'pending', 'overdue', 'director_pending', 'approved', 'rejected', 'calendar'] as const
    if (deepLinkTab && (allowed as readonly string[]).includes(deepLinkTab)) {
      setActiveTab(deepLinkTab as typeof allowed[number])
    }
  }, [deepLinkPeriod, deepLinkEmployeeId, deepLinkSearch, deepLinkLeaveKind, deepLinkTab])

  const clearDeepLinkFilters = () => {
    setPeriodFilter('')
    setLeaveKindFilter('all')
    setEmployeeIdFilter(null)
    setSearchTerm('')
    if (deepLinkPeriod || deepLinkEmployeeId || deepLinkSearch || deepLinkLeaveKind || deepLinkTab || deepLinkRequestId) {
      const next = new URLSearchParams(searchParams)
      next.delete('period')
      next.delete('employee_id')
      next.delete('search')
      next.delete('leave_kind')
      next.delete('tab')
      next.delete('request_id')
      setSearchParams(next, { replace: true })
    }
  }
  const [isLoading, setIsLoading] = useState(true)
  const [actionLoading, setActionLoading] = useState(false)
  const [openMenuId, setOpenMenuId] = useState<number | null>(null)

  // Modals state
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false)
  const [detailModalRequest, setDetailModalRequest] = useState<LeaveRequest | null>(null)
  const [printModalRequest, setPrintModalRequest] = useState<LeaveRequest | null>(null)
  useA4PortraitPrintPage(Boolean(printModalRequest))
  const [selectedDayLeavesModal, setSelectedDayLeavesModal] = useState<{ dateStr: string; leaves: LeaveRequest[] } | null>(null)
  const [storeApproveModalRequest, setStoreApproveModalRequest] = useState<LeaveRequest | null>(null)
  const [hrApproveModalRequest, setHrApproveModalRequest] = useState<LeaveRequest | null>(null)
  const [rejectModalRequest, setRejectModalRequest] = useState<LeaveRequest | null>(null)
  const [maternityPreview, setMaternityPreview] = useState<any>(null)
  const [loadingMaternityPreview, setLoadingMaternityPreview] = useState(false)
  const [maternityDetails, setMaternityDetails] = useState<{
    benefit_category: 'CHILDBIRTH_FEMALE' | 'PATERNITY_MALE' | 'PRENATAL_CHECKUP' | 'MISCARRIAGE_STILLBIRTH' | 'ADOPTION_UNDER_6M' | 'CONTRACEPTION' | 'POSTPARTUM_RECOVERY'
    eligibility_rule: 'STD_6_IN_12' | 'MEDICAL_REST_3_IN_12' | 'INFERTILITY_6_IN_24' | 'NO_MIN_MONTHS'
    prior_bhxh_months_override: number
    children_count: number
    is_cesarean_or_preterm: boolean
    payout_mode: 'COMPANY_ADVANCE' | 'BHXH_DIRECT'
  }>({
    benefit_category: 'CHILDBIRTH_FEMALE',
    eligibility_rule: 'STD_6_IN_12',
    prior_bhxh_months_override: 0,
    children_count: 1,
    is_cesarean_or_preterm: false,
    payout_mode: 'COMPANY_ADVANCE',
  })

  useEffect(() => {
    if (!hrApproveModalRequest || (hrApproveModalRequest.leave_type_code !== 'THAI_SAN' && hrApproveModalRequest.leave_type_id !== 3)) {
      setMaternityPreview(null)
      return
    }
    let cancelled = false
    setLoadingMaternityPreview(true)
    leaveApi.getMaternityEligibilityPreview({
      employee_id: hrApproveModalRequest.employee_id,
      start_date: hrApproveModalRequest.start_date,
    })
      .then((res) => { if (!cancelled) setMaternityPreview(res) })
      .catch(() => { if (!cancelled) setMaternityPreview(null) })
      .finally(() => { if (!cancelled) setLoadingMaternityPreview(false) })
    return () => { cancelled = true }
  }, [hrApproveModalRequest])

  // Form states
  const [employeeList, setEmployeeList] = useState<EmployeeOption[]>([])
  const [selectedEmpBalance, setSelectedEmpBalance] = useState<LeaveBalance | null>(null)
  const [loadingEmployees, setLoadingEmployees] = useState(false)

  // Selected local proof files (max 5) & drive link states
  const [selectedProofFiles, setSelectedProofFiles] = useState<LocalProofFile[]>([])
  const [manualDriveLink, setManualDriveLink] = useState('')
  const fileInputRef = useRef<HTMLInputElement>(null)

  const [newRequest, setNewRequest] = useState<LeaveRequestCreate>({
    employee_id: null,
    leave_type_id: 1,
    start_date: new Date().toISOString().slice(0, 10),
    end_date: new Date().toISOString().slice(0, 10),
    total_days: 1.0,
    reason: '',
    attachment_url: '',
  })
  const [storeManagerNote, setStoreManagerNote] = useState('Cửa hàng trưởng đã kiểm tra ca kíp và duyệt sơ bộ.')
  const [rejectionReason, setRejectionReason] = useState('')

  // Roles determination
  const userRoles = useMemo(() => user?.roles || [], [user])
  const canManageLeaves = useMemo(() => {
    return userRoles.includes('ADMIN') || userRoles.includes('DIRECTOR') || userRoles.includes('HR_MANAGER') || userRoles.includes('STORE_MANAGER')
  }, [userRoles])

  // Giao diện cá nhân: Khi có cờ personal=true HOẶC khi là nhân viên bình thường (không có quyền quản lý)
  const isPersonalView = personal || !canManageLeaves

  const isAdmin = !isPersonalView && userRoles.includes('ADMIN')
  const isHrManager = !isPersonalView && userRoles.includes('HR_MANAGER')
  const isStoreManager = !isPersonalView && userRoles.includes('STORE_MANAGER')
  const isDirector = !isPersonalView && userRoles.includes('DIRECTOR')
  // Backend chỉ cho HR và Cửa hàng trưởng tạo đơn thay nhân viên khác.
  const canCreateForOthers = isHrManager || isStoreManager



  // Leave balances and limits
  const annualTotal = leaveBalance?.annual_leave_total ?? 12
  const annualRemaining = leaveBalance?.annual_leave_remaining ?? 12
  const annualUsed = leaveBalance?.annual_leave_used ?? 0
  const pendingCount = leaveStats?.pending_store_approval ?? leaveRequests.filter(r => r.status === 'PENDING').length

  // Số lượng đơn của HR/Admin đang chờ Giám đốc duyệt (No Self-Approval)
  const pendingDirectorCount = useMemo(() => {
    return leaveRequests.filter(r =>
      r.status === 'PENDING' &&
      Boolean(r.is_hr_or_admin_request || r.position_name === 'Trưởng phòng Nhân sự' || r.position_name === 'Quản trị viên') &&
      r.employee_id !== user?.employee_id
    ).length
  }, [leaveRequests, user?.employee_id])

  const selectedEmp = useMemo(() => {
    if (!newRequest.employee_id) return null
    return employeeList.find(e => e.employee_id === newRequest.employee_id) || null
  }, [employeeList, newRequest.employee_id])

  const activeModalBalance = (!isPersonalView && selectedEmpBalance) ? selectedEmpBalance : leaveBalance
  const activeAnnualRemaining = activeModalBalance?.annual_leave_remaining ?? 12
  const activeAnnualTotal = activeModalBalance?.annual_leave_total ?? 12

  const selectedTypeInfo = useMemo(() => {
    return leaveTypes.find(t => t.leave_type_id === newRequest.leave_type_id)
  }, [leaveTypes, newRequest.leave_type_id])

  const handleSelectEmployee = async (empOrId: EmployeeOption | number | string | null, empObj?: any) => {
    let numericId: number | null = null
    if (typeof empOrId === 'object' && empOrId !== null) {
      numericId = (empOrId as EmployeeOption).employee_id
    } else if (empOrId) {
      numericId = Number(empOrId)
    }
    setNewRequest(prev => ({ ...prev, employee_id: numericId }))
    if (numericId) {
      try {
        const bal = await leaveApi.getEmployeeBalance(numericId)
        setSelectedEmpBalance(bal)
        if (selectedTypeInfo?.type_code === 'PHEP_NAM') {
          const rem = bal.annual_leave_remaining ?? 12
          setNewRequest(prev => ({
            ...prev,
            total_days: prev.total_days > rem ? rem : prev.total_days,
          }))
        }
      } catch (err) {
        console.error('Lỗi khi tra cứu số dư phép nhân viên:', err)
        setSelectedEmpBalance(null)
      }
    } else {
      setSelectedEmpBalance(null)
    }
  }

  const handleProofFilesSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files
    if (!files || files.length === 0) return

    const newFiles = Array.from(files)
    const currentCount = selectedProofFiles.length
    const availableSlots = 5 - currentCount

    if (availableSlots <= 0) {
      showNotification('error', 'Bạn chỉ có thể đính kèm tối đa 5 tệp.')
      if (fileInputRef.current) fileInputRef.current.value = ''
      return
    }

    const filesToAdd = newFiles.slice(0, availableSlots)
    if (newFiles.length > availableSlots) {
      showNotification('error', `Chỉ chọn được tối đa 5 tệp. Đã nhận ${availableSlots} tệp hợp lệ.`)
    }

    const validNewLocalFiles: LocalProofFile[] = []
    for (const file of filesToAdd) {
      if (file.size > 10 * 1024 * 1024) {
        showNotification('error', `Tệp "${file.name}" quá lớn (vượt quá 10MB trước khi nén).`)
        continue
      }
      const isImage = file.type.startsWith('image/')
      const previewUrl = URL.createObjectURL(file)
      validNewLocalFiles.push({
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        file,
        previewUrl,
        name: file.name,
        size: file.size,
        isImage,
      })
    }

    if (validNewLocalFiles.length > 0) {
      setSelectedProofFiles(prev => [...prev, ...validNewLocalFiles])
    }

    if (fileInputRef.current) fileInputRef.current.value = ''
  }

  const handleRemoveProofFile = (id: string) => {
    setSelectedProofFiles(prev => {
      const target = prev.find(f => f.id === id)
      if (target?.previewUrl) {
        URL.revokeObjectURL(target.previewUrl)
      }
      return prev.filter(f => f.id !== id)
    })
  }

  const maxAllowedDays = useMemo(() => {
    if (!selectedTypeInfo) return 180
    if (selectedTypeInfo.type_code === 'PHEP_NAM') {
      return activeAnnualRemaining
    }
    if (selectedTypeInfo.max_days_allowed && selectedTypeInfo.max_days_allowed > 0) {
      return Number(selectedTypeInfo.max_days_allowed)
    }
    return 180
  }, [selectedTypeInfo, activeAnnualRemaining])

  const holidayByDateMap = useMemo(() => {
    const map = new Map<string, PublicHoliday>()
    publicHolidays.forEach(h => {
      if (h.holiday_date) {
        map.set(h.holiday_date.slice(0, 10), h)
      }
    })
    return map
  }, [publicHolidays])

  const analyzeLeaveDates = useCallback(
    (startStr: string, endStr: string, typeCode?: string) => {
      if (!startStr || !endStr) {
        return { calendarDays: 0, workingDays: 0, overlappedOffDays: [] as Array<{ dateStr: string; label: string; isHoliday: boolean; isSunday: boolean }> }
      }
      const [sy, sm, sd] = startStr.split('-').map(Number)
      const [ey, em, ed] = endStr.split('-').map(Number)
      if (!sy || !sm || !sd || !ey || !em || !ed) {
        return { calendarDays: 0, workingDays: 0, overlappedOffDays: [] as Array<{ dateStr: string; label: string; isHoliday: boolean; isSunday: boolean }> }
      }
      const start = new Date(sy, sm - 1, sd)
      const end = new Date(ey, em - 1, ed)
      if (end < start) {
        return { calendarDays: 0, workingDays: 0, overlappedOffDays: [] as Array<{ dateStr: string; label: string; isHoliday: boolean; isSunday: boolean }> }
      }

      const isMaternity = typeCode === 'THAI_SAN'
      let calendarDays = 0
      let workingDays = 0
      const overlappedOffDays: Array<{ dateStr: string; label: string; isHoliday: boolean; isSunday: boolean }> = []

      const cur = new Date(start)
      while (cur <= end) {
        calendarDays += 1
        const yyyy = cur.getFullYear()
        const mm = String(cur.getMonth() + 1).padStart(2, '0')
        const dd = String(cur.getDate()).padStart(2, '0')
        const iso = `${yyyy}-${mm}-${dd}`
        const displayDate = `${dd}/${mm}/${yyyy}`
        const isSunday = cur.getDay() === 0
        const holiday = holidayByDateMap.get(iso)

        if (isMaternity) {
          workingDays += 1
        } else if (holiday || isSunday) {
          let label = ''
          if (holiday && isSunday) {
            label = `Ngày lễ ${holiday.holiday_name} & Chủ nhật (${displayDate})`
          } else if (holiday) {
            label = `Ngày lễ ${holiday.holiday_name} (${displayDate})`
          } else {
            label = `Chủ nhật (${displayDate})`
          }
          overlappedOffDays.push({
            dateStr: iso,
            label,
            isHoliday: Boolean(holiday),
            isSunday,
          })
        } else {
          workingDays += 1
        }
        cur.setDate(cur.getDate() + 1)
      }

      return { calendarDays, workingDays, overlappedOffDays }
    },
    [holidayByDateMap],
  )

  // Tách số ngày nghỉ theo từng kỳ lương (YYYY-MM) cho đơn vắt ngang nhiều tháng (khớp sp_generate_monthly_payroll: trừ Chủ nhật & ngày Lễ)
  const getCrossMonthBreakdown = useCallback(
    (startStr?: string | null, endStr?: string | null): Array<{ period: string; label: string; days: number }> => {
      if (!startStr || !endStr) return []
      const sIso = String(startStr).slice(0, 10)
      const eIso = String(endStr).slice(0, 10)
      const startPeriod = sIso.slice(0, 7)
      const endPeriod = eIso.slice(0, 7)
      if (!/^\d{4}-\d{2}-\d{2}$/.test(sIso) || !/^\d{4}-\d{2}-\d{2}$/.test(eIso) || startPeriod === endPeriod || eIso < sIso) {
        return []
      }
      const result: Array<{ period: string; label: string; days: number }> = []
      let [y, m] = startPeriod.split('-').map(Number)
      const [ey, em] = endPeriod.split('-').map(Number)
      while (y < ey || (y === ey && m <= em)) {
        const pStr = `${y}-${String(m).padStart(2, '0')}`
        const mStart = `${pStr}-01`
        const lastDay = new Date(y, m, 0).getDate()
        const mEnd = `${pStr}-${String(lastDay).padStart(2, '0')}`
        const clipStart = sIso > mStart ? sIso : mStart
        const clipEnd = eIso < mEnd ? eIso : mEnd
        const { workingDays } = analyzeLeaveDates(clipStart, clipEnd)
        result.push({
          period: pStr,
          label: `${String(m).padStart(2, '0')}/${y}`,
          days: workingDays,
        })
        m += 1
        if (m > 12) {
          m = 1
          y += 1
        }
      }
      return result
    },
    [analyzeLeaveDates],
  )

  const leaveRangeAnalysis = useMemo(
    () => analyzeLeaveDates(newRequest.start_date, newRequest.end_date, selectedTypeInfo?.type_code),
    [analyzeLeaveDates, newRequest.start_date, newRequest.end_date, selectedTypeInfo?.type_code],
  )

  // Auto calculate total days (trừ Chủ nhật & Ngày lễ trong public_holidays) khi đổi ngày trên modal tạo đơn
  const handleStartDateChange = (val: string) => {
    setNewRequest(prev => {
      const endDate = prev.end_date && prev.end_date >= val ? prev.end_date : val
      const analysis = analyzeLeaveDates(val, endDate, selectedTypeInfo?.type_code)
      return { ...prev, start_date: val, end_date: endDate, total_days: analysis.workingDays }
    })
  }

  const handleEndDateChange = (val: string) => {
    setNewRequest(prev => {
      const analysis = analyzeLeaveDates(prev.start_date, val, selectedTypeInfo?.type_code)
      return { ...prev, end_date: val, total_days: analysis.workingDays }
    })
  }

  const leaveLoad = useRef(0)
  const [isLoadingLeaveForm, setIsLoadingLeaveForm] = useState(true)
  const fetchLeaveData = useCallback(async () => {
    const load = ++leaveLoad.current
    setIsLoading(true)
    try {
      const requests = await leaveApi.getAll(isPersonalView ? { employee_id: user.employee_id } : undefined)
      if (load !== leaveLoad.current) return
      const leaveOnly = (requests || []).filter(req => !isResignationRecord(req))
      setLeaveRequests(isPersonalView ? leaveOnly.filter(req => req.employee_id === user.employee_id) : leaveOnly)
    } catch (err) {
      console.error('Error fetching leave requests:', err)
    } finally {
      if (load === leaveLoad.current) setIsLoading(false)
    }
    if (load !== leaveLoad.current) return

    const [balance, types, stats, holidays] = await Promise.all([
      leaveApi.getMyBalance().catch(() => null),
      leaveApi.getTypes().catch(() => [] as LeaveType[]),
      isPersonalView ? Promise.resolve(null) : leaveApi.getStats().catch(() => null),
      payrollApi.getHolidays().catch(() => [] as PublicHoliday[]),
    ])
    if (load !== leaveLoad.current) return
    setLeaveBalance(balance)
    setPublicHolidays(holidays || [])
    const leaveTypesOnly = (types || []).filter(t => t.type_code !== 'THOI_VIEC' && t.leave_type_id !== 6)
    setLeaveTypes(leaveTypesOnly)
    setLeaveStats(stats)
    if (leaveTypesOnly.length > 0) {
      setNewRequest(prev => prev.leave_type_id ? prev : { ...prev, leave_type_id: leaveTypesOnly[0].leave_type_id })
    }
    setIsLoadingLeaveForm(false)

    if (!isPersonalView) {
      setLoadingEmployees(true)
      employeeApi.getOptions({ status: 'ACTIVE' })
        .then(emps => { if (load === leaveLoad.current) setEmployeeList(emps || []) })
        .catch(err => console.error('Error fetching employees:', err))
        .finally(() => { if (load === leaveLoad.current) setLoadingEmployees(false) })
    }
  }, [isPersonalView, user.employee_id])

  // Open Create Modal and optionally preselect employee
  const handleOpenCreateModal = async (targetEmpId?: number) => {
    if (isLoadingLeaveForm) return
    let activeEmployees = employeeList
    if (!isPersonalView && employeeList.length === 0) {
      setLoadingEmployees(true)
      try {
        const emps = await employeeApi.getOptions({ status: 'ACTIVE' })
        activeEmployees = emps || []
        setEmployeeList(activeEmployees)
      } catch (err) {
        console.error('Lỗi tải danh sách nhân viên:', err)
      } finally {
        setLoadingEmployees(false)
      }
    }

    const initialEmpId = targetEmpId ?? (isPersonalView ? (user?.employee_id || null) : null)
    const todayIso = new Date().toISOString().slice(0, 10)
    const initialType = leaveTypes[0]
    const initialAnalysis = analyzeLeaveDates(todayIso, todayIso, initialType?.type_code)
    setNewRequest({
      employee_id: initialEmpId,
      leave_type_id: initialType?.leave_type_id || 1,
      start_date: todayIso,
      end_date: todayIso,
      total_days: initialAnalysis.workingDays,
      reason: '',
      attachment_url: '',
    })

    if (!isPersonalView && initialEmpId) {
      try {
        const bal = await leaveApi.getEmployeeBalance(initialEmpId)
        setSelectedEmpBalance(bal)
      } catch {
        setSelectedEmpBalance(null)
      }
    } else {
      setSelectedEmpBalance(null)
    }

    selectedProofFiles.forEach(f => {
      if (f.previewUrl) URL.revokeObjectURL(f.previewUrl)
    })
    setSelectedProofFiles([])
    setManualDriveLink('')
    if (fileInputRef.current) fileInputRef.current.value = ''
    setIsCreateModalOpen(true)
  }

  // Fetch calendar leaves when calendar tab is active or month changes
  const fetchCalendarData = useCallback(async (month: string) => {
    try {
      const data = await leaveApi.getCalendar({ month, ...(isPersonalView ? { employee_id: user.employee_id } : {}) })
      const leaveOnly = (data || []).filter(req => !isResignationRecord(req))
      setCalendarLeaves(isPersonalView ? leaveOnly.filter(req => req.employee_id === user.employee_id) : leaveOnly)
    } catch (err) {
      console.error('Error fetching calendar leaves:', err)
      setCalendarLeaves([])
    }
  }, [isPersonalView, user.employee_id])

  useEffect(() => {
    setIsLoadingLeaveForm(true)
    void fetchLeaveData()
    return () => { leaveLoad.current++ }
  }, [fetchLeaveData])

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      setOpenMenuId(null)
    }
    document.addEventListener('click', handleClickOutside)
    return () => document.removeEventListener('click', handleClickOutside)
  }, [])

  useEffect(() => {
    if (activeTab === 'calendar') {
      fetchCalendarData(calendarMonth)
    }
  }, [activeTab, calendarMonth, fetchCalendarData])

  const handlePrevMonth = () => {
    const [y, m] = calendarMonth.split('-').map(Number)
    const prevDate = new Date(y, m - 2, 1)
    const newY = prevDate.getFullYear()
    const newM = String(prevDate.getMonth() + 1).padStart(2, '0')
    setCalendarMonth(`${newY}-${newM}`)
  }

  const handleNextMonth = () => {
    const [y, m] = calendarMonth.split('-').map(Number)
    const nextDate = new Date(y, m, 1)
    const newY = nextDate.getFullYear()
    const newM = String(nextDate.getMonth() + 1).padStart(2, '0')
    setCalendarMonth(`${newY}-${newM}`)
  }

  const handleCurrentMonth = () => {
    setCalendarMonth(new Date().toISOString().slice(0, 7))
  }

  // Helper mở modal xem chi tiết đơn: luôn tải chi tiết mới nhất kèm thông tin duyệt nếu có
  const handleOpenDetailModal = useCallback(async (req: LeaveRequest) => {
    setDetailModalRequest(req)
    if (req.request_id && req.request_id > 0) {
      try {
        const fullDetail = await leaveApi.getById(req.request_id)
        if (fullDetail) {
          setDetailModalRequest((prev) => {
            if (prev && prev.request_id === req.request_id) {
              return { ...prev, ...fullDetail }
            }
            return prev
          })
        }
      } catch (err) {
        console.error('Error fetching full leave detail:', err)
      }
    }
  }, [])

  // Tự mở chi tiết đơn nghỉ phép khi nhảy deep-link từ trang Báo cáo (?request_id=...)
  useEffect(() => {
    if (!deepLinkRequestId || leaveRequests.length === 0) return
    if (handledLeaveDeepLinkRef.current === deepLinkRequestId) return
    const target = leaveRequests.find((lv) => String(lv.request_id) === deepLinkRequestId)
    if (target) {
      handledLeaveDeepLinkRef.current = deepLinkRequestId
      void handleOpenDetailModal(target)
    }
  }, [deepLinkRequestId, leaveRequests, handleOpenDetailModal])

  // Helper to determine if a record is specifically a resignation / thôi việc (nghỉ việc luôn / chấm dứt HĐLĐ)
  const isResignationRecord = (req: LeaveRequest) => {
    const typeCode = (req.leave_type_code || '').toUpperCase()
    const typeName = (req.leave_type_name || '').toLowerCase()

    // 1. TUYỆT ĐỐI KHÔNG phải là thôi việc/nghỉ luôn nếu là các loại nghỉ phép định kỳ / thông thường:
    if (
      typeCode === 'VIEC_RIENG' ||
      typeCode === 'KHONG_LUONG' ||
      typeCode === 'PHEP_NAM' ||
      typeCode === 'OM_DAU' ||
      typeCode === 'NGHI_OM' ||
      typeCode === 'THAI_SAN' ||
      typeName.includes('việc riêng') ||
      typeName.includes('phép năm') ||
      typeName.includes('ốm đau') ||
      typeName.includes('thai sản')
    ) {
      return false
    }

    // 2. CHỈ ĐƠN THÔI VIỆC / NGHỈ VIỆC HẲN (NGHỈ LUÔN / CHẤM DỨT HĐLĐ) MỚI TÍNH LÀ RESIGNATION:
    if (typeCode === 'THOI_VIEC' || req.leave_type_id === 6) {
      return true
    }
    if (typeName.includes('thôi việc') || typeName.includes('chấm dứt hợp đồng') || typeName.includes('chấm dứt hđlđ')) {
      return true
    }
    if (req.request_id < 0 && typeCode === 'THOI_VIEC') {
      return true
    }

    return false
  }

  // 3. Danh sách đơn nghỉ theo bộ lọc tìm kiếm & loại nghỉ
  const filteredCalendarLeaves = useMemo(() => {
    return calendarLeaves.filter(l => {
      if (selectedTypeFilter !== 'all' && String(l.leave_type_id) !== selectedTypeFilter) {
        return false
      }
      if (searchTerm.trim()) {
        const term = searchTerm.toLowerCase()
        const empName = l.employee_name?.toLowerCase() || ''
        const empCode = l.employee_code?.toLowerCase() || ''
        const typeName = l.leave_type_name?.toLowerCase() || ''
        const reason = l.reason?.toLowerCase() || ''
        const store = l.store_name?.toLowerCase() || ''
        if (!empName.includes(term) && !empCode.includes(term) && !typeName.includes(term) && !reason.includes(term) && !store.includes(term)) {
          return false
        }
      }
      return true
    })
  }, [calendarLeaves, selectedTypeFilter, searchTerm])

  const calendarDaysMatrix = useMemo(() => {
    const [yearStr, monthStr] = calendarMonth.split('-')
    const year = parseInt(yearStr, 10) || new Date().getFullYear()
    const month = parseInt(monthStr, 10) || (new Date().getMonth() + 1)

    // First day of month (0 = Sun, 1 = Mon, ..., 6 = Sat)
    // Convert to Monday = 0, ..., Sunday = 6
    const firstDay = new Date(year, month - 1, 1).getDay()
    const startingBlankDays = (firstDay + 6) % 7

    // Total days in current month
    const totalDaysInMonth = new Date(year, month, 0).getDate()

    // Total days in previous month
    const prevMonthDays = new Date(year, month - 1, 0).getDate()

    const days: Array<{
      dateStr: string
      dayNumber: number
      isCurrentMonth: boolean
      isToday: boolean
      leaves: LeaveRequest[]
    }> = []

    const todayStr = new Date().toISOString().slice(0, 10)

    // Pad previous month days
    for (let i = startingBlankDays - 1; i >= 0; i--) {
      const d = prevMonthDays - i
      const prevMonth = month === 1 ? 12 : month - 1
      const prevYear = month === 1 ? year - 1 : year
      const dateStr = `${prevYear}-${String(prevMonth).padStart(2, '0')}-${String(d).padStart(2, '0')}`
      days.push({
        dateStr,
        dayNumber: d,
        isCurrentMonth: false,
        isToday: dateStr === todayStr,
        leaves: filteredCalendarLeaves.filter(l => l.start_date <= dateStr && l.end_date >= dateStr),
      })
    }

    // Current month days
    for (let d = 1; d <= totalDaysInMonth; d++) {
      const dateStr = `${yearStr}-${String(month).padStart(2, '0')}-${String(d).padStart(2, '0')}`
      days.push({
        dateStr,
        dayNumber: d,
        isCurrentMonth: true,
        isToday: dateStr === todayStr,
        leaves: filteredCalendarLeaves.filter(l => l.start_date <= dateStr && l.end_date >= dateStr),
      })
    }

    // Pad next month days to fill complete rows of 7
    const remainingDays = (7 - (days.length % 7)) % 7
    for (let d = 1; d <= remainingDays; d++) {
      const nextMonth = month === 12 ? 1 : month + 1
      const nextYear = month === 12 ? year + 1 : year
      const dateStr = `${nextYear}-${String(nextMonth).padStart(2, '0')}-${String(d).padStart(2, '0')}`
      days.push({
        dateStr,
        dayNumber: d,
        isCurrentMonth: false,
        isToday: dateStr === todayStr,
        leaves: filteredCalendarLeaves.filter(l => l.start_date <= dateStr && l.end_date >= dateStr),
      })
    }

    return days
  }, [calendarMonth, filteredCalendarLeaves])

  const overdueCount = leaveRequests.filter(req => leaveDisplayStatus(req, todayVietnam) === 'OVERDUE').length

  // Filter requests
  const filteredRequests = useMemo(() => {
    return leaveRequests.filter(req => {
      // Tab filter
      if (activeTab === 'pending') {
        if (!isAwaitingLeaveApproval(req) || leaveDisplayStatus(req, todayVietnam) === 'OVERDUE') return false
      } else if (activeTab === 'overdue') {
        if (leaveDisplayStatus(req, todayVietnam) !== 'OVERDUE') return false
      } else if (activeTab === 'director_pending') {
        if (req.status !== 'PENDING') return false
        const isHrAdmin = Boolean(req.is_hr_or_admin_request || req.position_name === 'Trưởng phòng Nhân sự' || req.position_name === 'Quản trị viên')
        if (!isHrAdmin) return false
      } else if (activeTab === 'approved') {
        if (req.status !== 'HR_APPROVED') return false
      } else if (activeTab === 'rejected') {
        if (req.status !== 'REJECTED') return false
      }

      // Leave type dropdown filter
      if (selectedTypeFilter !== 'all') {
        if (String(req.leave_type_id) !== selectedTypeFilter) return false
      }

      // Deep-link filter: paid vs unpaid vs maternity leave
      if (leaveKindFilter !== 'all') {
        const lt = leaveTypes.find(t => t.leave_type_id === req.leave_type_id)
        const isMat = lt?.type_code === 'THAI_SAN' || req.leave_type_code === 'THAI_SAN' || req.leave_type_id === 3
        if (leaveKindFilter === 'maternity') {
          if (!isMat) return false
        } else if (lt) {
          if (leaveKindFilter === 'paid' && !lt.is_paid) return false
          if (leaveKindFilter === 'unpaid' && (lt.is_paid || isMat)) return false
        }
      }

      // Deep-link filter: period overlap (YYYY-MM)
      if (periodFilter && /^\d{4}-(0[1-9]|1[0-2])$/.test(periodFilter)) {
        const [yStr, mStr] = periodFilter.split('-')
        const y = Number(yStr)
        const m = Number(mStr)
        const monthStart = `${periodFilter}-01`
        const lastDay = new Date(y, m, 0).getDate()
        const monthEnd = `${periodFilter}-${String(lastDay).padStart(2, '0')}`
        const reqStart = String(req.start_date || '').slice(0, 10)
        const reqEnd = String(req.end_date || req.start_date || '').slice(0, 10)
        if (!reqStart || reqStart > monthEnd || reqEnd < monthStart) {
          return false
        }
      }

      // Deep-link filter: exact employee_id (when in management view)
      if (!isPersonalView && employeeIdFilter != null) {
        if (req.employee_id !== employeeIdFilter) return false
      }

      // Search term
      if (searchTerm.trim()) {
        const term = searchTerm.toLowerCase()
        const empName = req.employee_name?.toLowerCase() || ''
        const empCode = req.employee_code?.toLowerCase() || ''
        const typeName = req.leave_type_name?.toLowerCase() || ''
        const reason = req.reason?.toLowerCase() || ''
        const store = req.store_name?.toLowerCase() || ''
        if (!empName.includes(term) && !empCode.includes(term) && !typeName.includes(term) && !reason.includes(term) && !store.includes(term)) {
          return false
        }
      }

      return true
    })
  }, [leaveRequests, leaveTypes, activeTab, selectedTypeFilter, leaveKindFilter, periodFilter, employeeIdFilter, isPersonalView, searchTerm, todayVietnam])

  const { pageItems: pagedRequests, paginationProps } = useClientPagination(
    filteredRequests,
    `${activeTab}|${selectedTypeFilter}|${leaveKindFilter}|${periodFilter}|${employeeIdFilter ?? ''}|${searchTerm}`
  )

  const showNotification = (type: 'success' | 'error', text: string) => {
    toast[type](text)
  }

  // Action: Submit Leave Request
  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (canCreateForOthers && !newRequest.employee_id) {
      showNotification('error', 'Vui lòng chọn nhân viên cần tạo đơn nghỉ phép.')
      return
    }
    if (leaveRangeAnalysis.workingDays <= 0 || newRequest.total_days <= 0) {
      const conflictNames = leaveRangeAnalysis.overlappedOffDays.map(d => d.label).join(', ')
      showNotification(
        'error',
        conflictNames
          ? `Ngày bạn chọn trùng hoàn toàn với lịch nghỉ chung (${conflictNames}), không có ngày làm việc nào cần xin nghỉ phép.`
          : 'Số ngày xin nghỉ thực tế phải lớn hơn 0.',
      )
      return
    }
    if (maxAllowedDays > 0 && newRequest.total_days > maxAllowedDays) {
      showNotification(
        'error',
        `Loại nghỉ '${selectedTypeInfo?.type_name || ''}' chỉ được nghỉ tối đa ${maxAllowedDays} ngày theo quy định. Bạn đang chọn ${newRequest.total_days} ngày!`
      )
      return
    }
    setActionLoading(true)
    try {
      // Tải các tệp lên Cloudinary CHỈ KHI nộp đơn (tối đa 5 tệp)
      const uploadedCloudinaryUrls: string[] = []
      if (selectedProofFiles.length > 0) {
        try {
          for (const item of selectedProofFiles) {
            const uploadRes = await leaveApi.uploadProof(item.file)
            if (uploadRes?.proof_url) {
              uploadedCloudinaryUrls.push(uploadRes.proof_url)
            }
          }
        } catch (uploadErr: any) {
          showNotification('error', uploadErr.response?.data?.detail || uploadErr.message || 'Lỗi khi tải tệp minh chứng lên Cloudinary.')
          setActionLoading(false)
          return
        }
      }

      // Kết hợp các link Cloudinary và link Drive ngoài nếu có
      const cleanDrive = manualDriveLink.trim()
      const allAttachmentLinks = [...uploadedCloudinaryUrls, ...(cleanDrive ? [cleanDrive] : [])]
      const combinedAttachmentUrl: string | null = allAttachmentLinks.length > 0 ? allAttachmentLinks.join(' | ') : null

      const payload: LeaveRequestCreate = {
        ...newRequest,
        employee_id: !canCreateForOthers ? (user?.employee_id || null) : newRequest.employee_id,
        attachment_url: combinedAttachmentUrl || undefined,
        ...(selectedTypeInfo?.type_code === 'THAI_SAN' ? { maternity_details: maternityDetails } : {}),
      }
      const res = await leaveApi.create(payload)
      showNotification('success', res.message || 'Nộp đơn nghỉ phép thành công!')
      setIsCreateModalOpen(false)

      // Dọn dẹp preview và link sau khi nộp thành công
      selectedProofFiles.forEach(f => {
        if (f.previewUrl) URL.revokeObjectURL(f.previewUrl)
      })
      setSelectedProofFiles([])
      setManualDriveLink('')
      if (fileInputRef.current) fileInputRef.current.value = ''

      // Reset form
      setNewRequest({
        employee_id: isPersonalView ? (user?.employee_id || null) : null,
        leave_type_id: leaveTypes[0]?.leave_type_id || 1,
        start_date: new Date().toISOString().slice(0, 10),
        end_date: new Date().toISOString().slice(0, 10),
        total_days: 1.0,
        reason: '',
        attachment_url: '',
      })
      setSelectedEmpBalance(null)
      await fetchLeaveData()
    } catch (err: any) {
      showNotification('error', err.response?.data?.detail || err.message || 'Lỗi khi nộp đơn nghỉ phép')
    } finally {
      setActionLoading(false)
    }
  }

  // Action: Store Manager Level 1 Approve
  const handleStoreApproveSubmit = async () => {
    if (!storeApproveModalRequest) return
    setActionLoading(true)
    try {
      const res = await leaveApi.approveStore(storeApproveModalRequest.request_id, {
        note: storeManagerNote,
      })
      showNotification('success', res.message || 'Duyệt thành công!')
      setStoreApproveModalRequest(null)
      await fetchLeaveData()
    } catch (err: any) {
      showNotification('error', err.response?.data?.detail || err.message || 'Lỗi duyệt đơn')
    } finally {
      setActionLoading(false)
    }
  }

  // Action: HR Manager Level 2 Approve
  const handleHrApproveSubmit = async () => {
    if (!hrApproveModalRequest) return
    setActionLoading(true)
    try {
      const res = await leaveApi.approveHr(hrApproveModalRequest.request_id)
      showNotification('success', res.message || 'Phê duyệt chính thức thành công!')
      setHrApproveModalRequest(null)
      await fetchLeaveData()
    } catch (err: any) {
      showNotification('error', err.response?.data?.detail || err.message || 'Lỗi duyệt đơn')
    } finally {
      setActionLoading(false)
    }
  }

  // Action: Reject Leave Request
  const handleRejectSubmit = async () => {
    if (!rejectModalRequest) return
    if (!rejectionReason.trim()) {
      showNotification('error', 'Vui lòng nhập lý do từ chối đơn!')
      return
    }
    setActionLoading(true)
    try {
      const res = await leaveApi.reject(rejectModalRequest.request_id, {
        rejection_reason: rejectionReason,
      })
      showNotification('success', res.message || 'Đã từ chối đơn nghỉ phép.')
      setRejectModalRequest(null)
      setRejectionReason('')
      await fetchLeaveData()
    } catch (err: any) {
      showNotification('error', err.response?.data?.detail || err.message || 'Lỗi khi từ chối đơn')
    } finally {
      setActionLoading(false)
    }
  }

  // Action: Cancel Leave Request
  const handleCancelRequest = async (requestId: number) => {
    if (!(await confirmAction('Bạn có chắc chắn muốn hủy đơn xin nghỉ phép này?'))) return
    setActionLoading(true)
    try {
      const res = await leaveApi.cancel(requestId)
      showNotification('success', res.message || 'Đã hủy đơn thành công!')
      await fetchLeaveData()
    } catch (err: any) {
      showNotification('error', err.response?.data?.detail || err.message || 'Lỗi khi hủy đơn')
    } finally {
      setActionLoading(false)
    }
  }

  return (
    <div className="page-container">
      {/* Toast Notification */}

      {/* Page Header */}
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '16px' }}>
        <div>
          <h1 className="page-title">{isPersonalView ? 'Đơn nghỉ phép của tôi' : 'Quản lý nghỉ phép'}</h1>
          <p style={{ color: 'var(--text-secondary, #6b7280)', fontSize: '0.9rem', marginTop: '4px' }}>
            {isPersonalView ? 'Theo dõi số dư phép năm và gửi đơn xin nghỉ phép cá nhân' : 'Theo dõi và phê duyệt đơn xin nghỉ phép nhân sự TechZone'}
          </p>
        </div>
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
          <button className="btn btn-primary" disabled={isLoadingLeaveForm} onClick={() => handleOpenCreateModal()}>
            {Icons.plus}
            {isPersonalView ? 'Tạo đơn xin nghỉ phép' : 'Tạo đơn cho nhân viên'}
          </button>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="stat-grid-4">
        <StatCard
          icon={Icons.calendar}
          iconColor="blue"
          label="Phép năm còn lại"
          value={`${annualRemaining} / ${annualTotal} ngày`}
        />
        <StatCard
          icon={Icons.shield}
          iconColor="green"
          label="Nghỉ ốm đau BHXH"
          value={`${leaveBalance?.sick_leave_used || 0} ngày`}
        />
        <StatCard
          icon={Icons.clock}
          iconColor="amber"
          label={isPersonalView ? 'Đơn đang chờ duyệt' : 'Chờ CHT duyệt'}
          value={`${pendingCount} đơn`}
        />
        <StatCard
          icon={Icons.checkCircle}
          iconColor="green"
          label="Phép năm đã duyệt"
          value={`${annualUsed} ngày`}
        />
      </div>

      {/* Main Content Card */}
      <div className="card">
        {/* Banner thông báo dành cho Giám đốc khi có đơn HR / Admin chờ duyệt */}
        {isDirector && pendingDirectorCount > 0 && (
          <div
            style={{
              padding: '10px 18px',
              backgroundColor: 'var(--surface-subtle)',
              borderBottom: '1px solid var(--border-default)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: '12px',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--text-secondary)', fontSize: '0.85rem' }}>
              <span style={{ display: 'inline-flex', alignItems: 'center', color: 'var(--role-director-text)' }}>
                {Icons.shield}
              </span>
              <span>
                Có <strong style={{ color: 'var(--text-primary)' }}>{pendingDirectorCount}</strong> đơn nghỉ phép của Trưởng phòng Nhân sự / Quản trị viên chờ Giám đốc phê duyệt.
              </span>
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              style={{
                fontSize: '12px',
                padding: '4px 10px',
                gap: '6px',
              }}
              onClick={() => setActiveTab('director_pending')}
            >
              <span>Xem đơn chờ duyệt</span>
              <span
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: '10.5px',
                  fontWeight: 700,
                  padding: '0 6px',
                  borderRadius: '9999px',
                  backgroundColor: 'var(--role-director-bg)',
                  color: 'var(--role-director-text)',
                  border: '1px solid var(--role-director-border)',
                }}
              >
                {pendingDirectorCount}
              </span>
            </button>
          </div>
        )}

        {/* Card Header & Tabs (Optimized single-row layout) */}
        <div className="card-header leave-requests-header">
          {/* Tabs */}
          <div
            className="tabs"
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
              marginBottom: 0,
              borderBottom: 'none',
              padding: 0,
              flexShrink: 0,
              whiteSpace: 'nowrap',
            }}
          >
            <button
              type="button"
              className={`leave-tab-btn ${activeTab === 'all' ? 'active' : ''}`}
              onClick={() => setActiveTab('all')}
            >
              <span>Tất cả đơn</span>
              <span className="leave-tab-badge">{leaveRequests.length}</span>
            </button>
            <button
              type="button"
              className={`leave-tab-btn ${activeTab === 'pending' ? 'active' : ''}`}
              onClick={() => setActiveTab('pending')}
            >
              <span>Chờ duyệt</span>
              <span className="leave-tab-badge">
                {leaveRequests.filter(isAwaitingLeaveApproval).length - overdueCount}
              </span>
            </button>
            <button
              type="button"
              className={`leave-tab-btn ${activeTab === 'overdue' ? 'active' : ''}`}
              onClick={() => setActiveTab('overdue')}
            >
              <span>Quá hạn</span>
              <span className="leave-tab-badge">{overdueCount}</span>
            </button>
            {(isDirector || isAdmin) && (
              <button
                type="button"
                className={`leave-tab-btn ${activeTab === 'director_pending' ? 'active' : ''}`}
                onClick={() => setActiveTab('director_pending')}
              >
                <span>Chờ GĐ duyệt</span>
                <span
                  className="leave-tab-badge"
                  style={
                    pendingDirectorCount > 0
                      ? {
                          backgroundColor: 'var(--role-director-bg)',
                          color: 'var(--role-director-text)',
                          borderColor: 'var(--role-director-border)',
                        }
                      : undefined
                  }
                >
                  {pendingDirectorCount}
                </span>
              </button>
            )}
            <button
              type="button"
              className={`leave-tab-btn ${activeTab === 'approved' ? 'active' : ''}`}
              onClick={() => setActiveTab('approved')}
            >
              <span>Đã duyệt</span>
              <span className="leave-tab-badge">
                {leaveRequests.filter(r => r.status === 'HR_APPROVED').length}
              </span>
            </button>
            <button
              type="button"
              className={`leave-tab-btn ${activeTab === 'rejected' ? 'active' : ''}`}
              onClick={() => setActiveTab('rejected')}
            >
              <span>Từ chối</span>
              <span className="leave-tab-badge">
                {leaveRequests.filter(r => r.status === 'REJECTED').length}
              </span>
            </button>
            <button
              type="button"
              className={`leave-tab-btn ${activeTab === 'calendar' ? 'active' : ''}`}
              onClick={() => setActiveTab('calendar')}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center' }}>{Icons.calendar}</span>
              <span>Lịch nghỉ phép</span>
            </button>
          </div>

          {/* Search & Leave Type Dropdown (Always on the same row) */}
          <div
            style={{
              display: 'flex',
              gap: '10px',
              alignItems: 'center',
              flexShrink: 0,
              marginLeft: 'auto',
              whiteSpace: 'nowrap',
            }}
          >
            <div className="search-box" style={{ width: '220px', minWidth: '170px', position: 'relative' }}>
              <span
                className="search-icon"
                style={{
                  position: 'absolute',
                  left: '10px',
                  top: '50%',
                  transform: 'translateY(-50%)',
                  display: 'flex',
                  alignItems: 'center',
                  color: 'var(--text-muted)',
                  pointerEvents: 'none',
                }}
              >
                {Icons.search}
              </span>
              <input
                type="text"
                className="form-input"
                placeholder="Tìm nhân viên, mã..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                style={{
                  height: '34px',
                  paddingLeft: '32px',
                  paddingRight: searchTerm ? '28px' : '10px',
                  fontSize: '13px',
                  width: '100%',
                }}
              />
              {searchTerm && (
                <button
                  type="button"
                  onClick={() => setSearchTerm('')}
                  style={{
                    position: 'absolute',
                    right: '8px',
                    top: '50%',
                    transform: 'translateY(-50%)',
                    background: 'none',
                    border: 'none',
                    cursor: 'pointer',
                    color: 'var(--text-muted)',
                    fontSize: '12px',
                    padding: '2px',
                    display: 'flex',
                    alignItems: 'center',
                  }}
                  title="Xóa tìm kiếm"
                >
                  {Icons.close}
                </button>
              )}
            </div>

            <select
              className="form-select"
              value={selectedTypeFilter}
              onChange={(e) => setSelectedTypeFilter(e.target.value)}
              style={{
                height: '34px',
                width: 'auto',
                minWidth: '145px',
                maxWidth: '180px',
                fontSize: '13px',
              }}
            >
              <option value="all">Tất cả loại nghỉ</option>
              {leaveTypes.map((t) => (
                <option key={t.leave_type_id} value={String(t.leave_type_id)}>
                  {t.type_name}
                </option>
              ))}
            </select>
          </div>
        </div>

        {(periodFilter || leaveKindFilter !== 'all' || (!isPersonalView && employeeIdFilter != null)) && (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: '8px',
              padding: '8px 16px',
              background: 'rgba(37, 99, 235, 0.06)',
              borderBottom: '1px solid var(--border-default)',
              fontSize: '12.5px',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>Đang lọc đối chiếu từ Phiếu lương:</span>
              {periodFilter && (
                <span className="badge badge-blue">Kỳ {formatMonthDisplay(periodFilter)}</span>
              )}
              {leaveKindFilter !== 'all' && (
                <span
                  className={`badge ${leaveKindFilter === 'paid' ? 'active' : leaveKindFilter === 'maternity' ? '' : 'rejected'}`}
                  style={leaveKindFilter === 'maternity' ? { backgroundColor: '#fce7f3', color: '#be185d', border: '1px solid #f9a8d4' } : undefined}
                >
                  {leaveKindFilter === 'paid' ? 'Phép có lương' : leaveKindFilter === 'maternity' ? 'Nghỉ thai sản (BHXH)' : 'Nghỉ không lương'}
                </span>
              )}
              {!isPersonalView && employeeIdFilter != null && (
                <span className="badge badge-gray">
                  NV: {searchTerm || `#${employeeIdFilter}`}
                </span>
              )}
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={clearDeepLinkFilters}
              style={{ height: '26px', padding: '0 10px', fontSize: '12px' }}
            >
              Bỏ lọc đối chiếu
            </button>
          </div>
        )}

        {/* Tab 1: List Table */}
        {activeTab !== 'calendar' ? (
          isLoading ? (
            <div className="card-body" style={{ textAlign: 'center', padding: '40px' }}>
              Đang tải danh sách đơn nghỉ phép...
            </div>
          ) : (
            <div className="table-container">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>MÃ ĐƠN</th>
                    <th>NHÂN VIÊN</th>
                    <th>LOẠI NGHỈ</th>
                    <th>THỜI GIAN</th>
                    <th>SỐ NGÀY</th>
                    <th>LÝ DO</th>
                    <th>TRẠNG THÁI</th>
                    <th>CHT DUYỆT</th>
                    <th>HR / GĐ DUYỆT</th>
                    <th style={{ width: '95px', textAlign: 'center' }}>THAO TÁC</th>
                  </tr>
                </thead>
                <tbody>
                  {pagedRequests.map((req) => {
                    const isOwner = req.employee_id === user?.employee_id
                    const isRejected = req.status === 'REJECTED'
                    const wasDirectorApprovedBeforeReject = isRejected && Boolean(req.director_approved_at)
                    const wasHrApprovedBeforeReject = isRejected && Boolean(req.hr_approved_at)
                    const wasApprovedBeforeReject = wasDirectorApprovedBeforeReject || wasHrApprovedBeforeReject
                    const isApplicantStoreManager = Boolean(req.is_store_manager_request || req.position_name === 'Cửa hàng trưởng')
                    // Đơn của HR/Admin cần Giám đốc duyệt (No Self-Approval)
                    const isApplicantHrOrAdmin = Boolean(
                      req.is_hr_or_admin_request ?? (
                        req.position_name === 'Trưởng phòng Nhân sự' ||
                        req.position_name === 'Quản trị viên' ||
                        req.position_name === 'Giám đốc'
                      )
                    )

                    // Kiểm tra thời gian nghỉ phép đã qua hay chưa (theo ngày hiện tại cục bộ)
                    const now = new Date()
                    const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
                    const leaveEndDate = req.end_date || req.resignation_date || req.start_date || ''
                    const isLeavePassed = Boolean(leaveEndDate && leaveEndDate < todayStr)

                    // Kiểm tra đơn đã được phê duyệt ở bất kỳ cấp nào hay chưa (Cấp 1 CHT hoặc Cấp 2 HR)
                    const isApprovedAnyLevel = req.status === 'STORE_APPROVED' || req.status === 'HR_APPROVED' || Boolean(req.store_approved_at) || Boolean(req.hr_approved_at)

                    // Cửa hàng trưởng không thể tự duyệt đơn của mình, không duyệt đơn của CHT khác, và không duyệt đơn của HR/Admin
                    const canStoreApprove = isStoreManager && req.status === 'PENDING' && !isOwner && !isApplicantStoreManager && !isApplicantHrOrAdmin

                    // HR duyệt Cấp 2 cho Employee / Store Manager (chỉ khi KHÔNG PHẢI đơn HR/Admin, và TUÂN THỦ nguyên tắc No Self-Approval)
                    const canHrApprove = isHrManager && !isApplicantHrOrAdmin && !isOwner && (
                      req.status === 'STORE_APPROVED' || req.status === 'PENDING'
                    )

                    // DIRECTOR duyệt đơn của HR/Admin (No Self-Approval)
                    const canDirectorApprove = isDirector && !isOwner && req.status === 'PENDING' && isApplicantHrOrAdmin

                    // Từ chối đơn: tuyệt đối không được tự từ chối đơn của chính mình (No Self-Approval)
                    const canRejectPending = !isLeavePassed && !isOwner && (
                      isApplicantHrOrAdmin
                        ? (isDirector && req.status === 'PENDING')
                        : (
                            (isStoreManager && !isApplicantStoreManager && req.status === 'PENDING') ||
                            (isHrManager && (req.status === 'PENDING' || req.status === 'STORE_APPROVED'))
                          )
                    )
                    const canRevokeHrApproved = !isLeavePassed && !isOwner && req.status === 'HR_APPROVED' && (
                      isApplicantHrOrAdmin ? isDirector : isHrManager
                    )

                    // Nếu đã được duyệt bất kì cấp nào thì nhân viên cũng không được tự ý hủy đơn giữa chừng
                    const canCancel = isOwner && req.status === 'PENDING' && !isApprovedAnyLevel
                    const hasAnyAction = true

                    // Kiểm tra bước CHT có áp dụng hay không
                    const isChtStepNotApplicable = isApplicantStoreManager ||
                      isApplicantHrOrAdmin ||
                      !req.store_id ||
                      Boolean(req.hr_approved_at && !req.store_approved_at) ||
                      Boolean(isRejected && !req.store_approved_at && (req.rejected_by_role === 'Phòng Nhân sự' || req.rejected_by_role === 'Ban Giám đốc / Admin'))

                    return (
                      <tr key={req.request_id}>
                        <td>
                          <span className="table-cell-mono font-bold" style={{ cursor: 'pointer', color: 'var(--primary-color, #2563eb)' }} onClick={() => handleOpenDetailModal(req)}>
                            #{req.request_id}
                          </span>
                        </td>
                        <td>
                          <div>
                            <div style={{ fontWeight: 600 }}>{req.employee_name || `Nhân viên #${req.employee_id}`}</div>
                            <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary, #6b7280)' }}>
                              {req.employee_code || ''} {req.store_name ? `• ${req.store_name}` : ''}
                            </div>
                          </div>
                        </td>
                        <td>
                          <span style={{ fontWeight: 500, color: 'var(--text-primary)' }}>
                            {req.leave_type_name || 'N/A'}
                          </span>
                        </td>
                        <td>
                          <div className="table-cell-mono" style={{ fontSize: '0.85rem' }}>
                            {formatDate(req.start_date)} &rarr; {formatDate(req.end_date)}
                          </div>
                        </td>
                        <td>
                          {(() => {
                            const breakdown = getCrossMonthBreakdown(req.start_date, req.end_date)
                            const matchedPeriod = periodFilter
                              ? breakdown.find(b => b.period === periodFilter)
                              : null
                            return (
                              <div>
                                <span style={{ fontWeight: 600 }}>{req.total_days} ngày</span>
                                {matchedPeriod ? (
                                  <div
                                    style={{ fontSize: '11px', color: 'var(--color-primary, #2563eb)', marginTop: '2px', whiteSpace: 'nowrap' }}
                                    title={breakdown.map(b => `${b.days} ngày trong ${b.label}`).join(' · ')}
                                  >
                                    ({matchedPeriod.days} ngày trong {matchedPeriod.label})
                                  </div>
                                ) : breakdown.length > 1 ? (
                                  <div
                                    style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}
                                    title="Đơn nghỉ vắt ngang nhiều kỳ lương (đã trừ Chủ nhật & ngày Lễ)"
                                  >
                                    ({breakdown.map(b => `${b.days}n T${b.label}`).join(' · ')})
                                  </div>
                                ) : null}
                              </div>
                            )
                          })()}
                        </td>
                        <td style={{ maxWidth: '200px', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }} title={req.reason || ''}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                            {req.attachment_url && (
                              <span
                                title="Có đính kèm minh chứng"
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  color: 'var(--status-info)',
                                  flexShrink: 0,
                                }}
                              >
                                {Icons.paperclip}
                              </span>
                            )}
                            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{req.reason || '-'}</span>
                          </div>
                        </td>
                        <td>
                          <span
                            className={`status-pill ${getStatusBadgeClass(leaveDisplayStatus(req, todayVietnam))}`}
                            style={
                              isRejected
                                ? {
                                  backgroundColor: 'var(--status-error-bg)',
                                  color: 'var(--status-error)',
                                  borderColor: 'var(--status-error-border)',
                                  fontWeight: 600,
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: '5px',
                                  padding: '3px 8px',
                                }
                                : undefined
                            }
                            title={getStatusDisplayLabel(req.status, req)}
                          >
                            {isRejected && <span style={{ color: 'var(--status-error)', fontWeight: 700, fontSize: '0.85rem' }}>{Icons.x}</span>}
                            {getStatusDisplayLabel(leaveDisplayStatus(req, todayVietnam), req)}
                          </span>
                        </td>
                        <td>
                          {/* Cột CHT Duyệt */}
                          {isChtStepNotApplicable ? (
                            <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Không áp dụng</span>
                          ) : isRejected && (req.rejected_by_role === 'Cửa hàng trưởng' || (!req.store_approved_at && req.rejected_by_name && !wasHrApprovedBeforeReject && req.rejected_by_role !== 'Phòng Nhân sự')) ? (
                            <div style={{ fontSize: '0.8rem', color: 'var(--status-error)', fontWeight: 600 }}>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                                <span style={{ fontWeight: 700 }}>{Icons.x}</span>
                                <span>{req.rejected_by_name || 'Cửa hàng trưởng'}</span>
                              </div>
                              <div style={{ fontSize: '0.75rem', color: 'var(--status-error)' }}>
                                CHT từ chối {req.rejected_at ? `(${formatDate(req.rejected_at)})` : ''}
                              </div>
                            </div>
                          ) : req.store_approved_at ? (
                            <div style={{ fontSize: '0.8rem', color: 'var(--status-success)' }}>
                              <div>{Icons.check} {req.store_manager_name || 'CHT'}</div>
                              <div style={{ fontSize: '0.7rem', color: 'var(--text-secondary)' }}>{formatDate(req.store_approved_at)}</div>
                            </div>
                          ) : isRejected ? (
                            <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Không áp dụng</span>
                          ) : (
                            <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Chưa duyệt</span>
                          )}
                        </td>
                        <td>
                          {/* Cột HR / GĐ Duyệt */}
                          {wasApprovedBeforeReject ? (
                            <div style={{ fontSize: '0.8rem', color: 'var(--status-error)', fontWeight: 600 }}>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                                <span style={{ fontWeight: 700 }}>{Icons.x}</span>
                                <span>{req.rejected_by_name || (wasDirectorApprovedBeforeReject ? 'Ban Giám đốc' : 'Phòng Nhân sự')}</span>
                              </div>
                              <div style={{ fontSize: '0.75rem', fontWeight: 600 }}>
                                {wasDirectorApprovedBeforeReject ? 'GĐ đã hủy duyệt' : 'HR đã hủy duyệt'}
                              </div>
                              {req.rejected_at && (
                                <div style={{ fontSize: '0.7rem', color: 'var(--status-error)' }}>
                                  {formatDate(req.rejected_at)}
                                </div>
                              )}
                            </div>
                          ) : isRejected && (req.rejected_by_role === 'Phòng Nhân sự' || req.rejected_by_role === 'Ban Giám đốc / Admin' || req.store_approved_at || isApplicantStoreManager || isApplicantHrOrAdmin) ? (
                            <div style={{ fontSize: '0.8rem', color: 'var(--status-error)', fontWeight: 600 }}>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                                <span style={{ fontWeight: 700 }}>{Icons.x}</span>
                                <span>{req.rejected_by_name || (isApplicantHrOrAdmin ? 'Ban Giám đốc' : 'Phòng Nhân sự')}</span>
                              </div>
                              <div style={{ fontSize: '0.75rem' }}>
                                {(req.rejected_by_role === 'Ban Giám đốc / Admin' || isApplicantHrOrAdmin) ? 'GĐ từ chối' : 'HR từ chối'} {req.rejected_at ? `(${formatDate(req.rejected_at)})` : ''}
                              </div>
                            </div>
                          ) : isRejected ? (
                            <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Không áp dụng</span>
                          ) : req.director_approved_at ? (
                            <div style={{ fontSize: '0.8rem', color: 'var(--role-director-text)' }}>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '4px', fontWeight: 600 }}>
                                {Icons.check}
                                <span>{req.director_approver_name || 'Ban Giám đốc'}</span>
                              </div>
                              <div style={{ fontSize: '0.7rem', color: 'var(--text-secondary)' }}>
                                GĐ duyệt • {formatDate(req.director_approved_at)}
                              </div>
                            </div>
                          ) : req.hr_approved_at ? (
                            <div style={{ fontSize: '0.8rem', color: 'var(--status-success)' }}>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '4px', fontWeight: 600 }}>
                                {Icons.check}
                                <span>{req.hr_approver_name || 'Phòng Nhân sự'}</span>
                              </div>
                              <div style={{ fontSize: '0.7rem', color: 'var(--text-secondary)' }}>
                                HR duyệt • {formatDate(req.hr_approved_at)}
                              </div>
                            </div>
                          ) : req.status === 'STORE_APPROVED' || (req.status === 'PENDING' && isApplicantStoreManager) ? (
                            <span style={{ fontSize: '0.8rem', color: 'var(--status-info)', fontWeight: 600 }}>Chờ HR duyệt</span>
                          ) : req.status === 'PENDING' && isApplicantHrOrAdmin ? (
                            <span style={{ fontSize: '0.8rem', color: 'var(--role-director-text)', fontWeight: 600 }}>Chờ Giám đốc duyệt</span>
                          ) : (
                            <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Chờ duyệt</span>
                          )}
                        </td>
                        <td style={{ textAlign: 'center' }}>
                          <div style={{ display: 'inline-flex', gap: '4px', alignItems: 'center', position: 'relative' }}>
                            {/* Nút 1: Xem chi tiết (Mắt) */}
                            <button
                              className="btn btn-secondary btn-sm btn-icon"
                              title="Xem chi tiết đơn"
                              onClick={() => setDetailModalRequest(req)}
                            >
                              {Icons.eye}
                            </button>

                            {/* Nút Phê duyệt nhanh cho Giám đốc khi có đơn HR/Admin chờ duyệt */}
                            {canDirectorApprove && (
                              <button
                                className="btn btn-director btn-sm"
                                title="Giám đốc phê duyệt đơn này"
                                onClick={() => setHrApproveModalRequest(req)}
                              >
                                {Icons.check} Duyệt
                              </button>
                            )}

                            {/* Nút 2: Tùy chọn thao tác (Dấu 3 chấm) */}
                            <button
                              className="btn btn-secondary btn-sm btn-icon"
                              title={hasAnyAction ? "Tùy chọn thao tác" : "Không có thao tác khác"}
                              disabled={!hasAnyAction}
                              style={{
                                opacity: hasAnyAction ? 1 : 0.4,
                                cursor: hasAnyAction ? 'pointer' : 'not-allowed',
                              }}
                              onClick={(e) => {
                                if (!hasAnyAction) return
                                e.stopPropagation()
                                setOpenMenuId(openMenuId === req.request_id ? null : req.request_id)
                              }}
                            >
                              {Icons.moreVertical}
                            </button>

                            {/* Dropdown Menu thao tác */}
                            {openMenuId === req.request_id && hasAnyAction && (
                              <div
                                className="action-dropdown"
                                onClick={(e) => e.stopPropagation()}
                                style={{
                                  position: 'absolute',
                                  top: '100%',
                                  right: 0,
                                  marginTop: '4px',
                                  zIndex: 80,
                                  minWidth: '195px',
                                }}
                              >
                                <button
                                  className="action-dropdown-item"
                                  onClick={() => {
                                    setOpenMenuId(null)
                                    setPrintModalRequest(req)
                                  }}
                                >
                                  <span className="action-icon" style={{ color: 'var(--status-info)' }}>{Icons.printer}</span>
                                  <span>In đơn nghỉ phép (PDF / A4)</span>
                                </button>

                                {canCreateForOthers && (
                                  <button
                                    className="action-dropdown-item"
                                    onClick={() => {
                                      setOpenMenuId(null)
                                      handleOpenCreateModal(req.employee_id)
                                    }}
                                  >
                                    <span className="action-icon" style={{ color: 'var(--status-success)' }}>{Icons.plus}</span>
                                    <span>Tạo đơn hộ nhân viên này</span>
                                  </button>
                                )}

                                {canStoreApprove && (
                                  <button
                                    className="action-dropdown-item"
                                    onClick={() => {
                                      setOpenMenuId(null)
                                      setStoreApproveModalRequest(req)
                                    }}
                                  >
                                    <span className="action-icon icon-promote">{Icons.check}</span>
                                    <span>Duyệt cấp 1 (CHT)</span>
                                  </button>
                                )}

                                {canHrApprove && (
                                  <button
                                    className="action-dropdown-item"
                                    onClick={() => {
                                      setOpenMenuId(null)
                                      setHrApproveModalRequest(req)
                                    }}
                                  >
                                    <span className="action-icon icon-edit">{Icons.check}</span>
                                    <span>Duyệt cấp 2 (HR)</span>
                                  </button>
                                )}

                                {canDirectorApprove && (
                                  <button
                                    className="action-dropdown-item"
                                    onClick={() => {
                                      setOpenMenuId(null)
                                      setHrApproveModalRequest(req)
                                    }}
                                  >
                                    <span className="action-icon icon-edit" style={{ color: 'var(--role-director-text)' }}>{Icons.check}</span>
                                    <span>Phê duyệt (Giám đốc)</span>
                                  </button>
                                )}

                                {canRejectPending && (
                                  <button
                                    className="action-dropdown-item danger"
                                    onClick={() => {
                                      setOpenMenuId(null)
                                      setRejectModalRequest(req)
                                    }}
                                  >
                                    <span className="action-icon icon-danger">{Icons.x}</span>
                                    <span>Từ chối đơn</span>
                                  </button>
                                )}

                                {canRevokeHrApproved && (
                                  <button
                                    className="action-dropdown-item danger"
                                    onClick={() => {
                                      setOpenMenuId(null)
                                      setRejectModalRequest(req)
                                    }}
                                  >
                                    <span className="action-icon icon-danger">{Icons.x}</span>
                                    <span>Hủy duyệt & Từ chối</span>
                                  </button>
                                )}

                                {canCancel && (
                                  <button
                                    className="action-dropdown-item danger"
                                    onClick={() => {
                                      setOpenMenuId(null)
                                      handleCancelRequest(req.request_id)
                                    }}
                                  >
                                    <span className="action-icon icon-danger">{Icons.x}</span>
                                    <span>Hủy đơn xin nghỉ</span>
                                  </button>
                                )}
                              </div>
                            )}
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                  {filteredRequests.length === 0 && (
                    <tr>
                      <td colSpan={10}>
                        <EmptyState
                          icon={Icons.calendar}
                          title="Không tìm thấy đơn nghỉ phép nào"
                          description="Không có yêu cầu nghỉ phép nào phù hợp với bộ lọc tìm kiếm hiện tại."
                        />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
              <TablePagination {...paginationProps} />
            </div>
          )
        ) : (
          /* Tab 2: Calendar View */
          <div className="card-body" style={{ padding: '24px' }}>
            {/* Top Navigation & Controls */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px', flexWrap: 'wrap', gap: '16px' }}>
              <div>
                <h3 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                  Lịch Nhân Sự Nghỉ Phép Tháng {formatMonthDisplay(calendarMonth)}
                </h3>
                <p style={{ margin: '4px 0 0 0', fontSize: '0.85rem', color: 'var(--text-secondary)' }}>
                  Theo dõi trực quan lịch vắng mặt theo ngày & chi tiết từng nhân sự đã được duyệt trong tháng {formatMonthDisplay(calendarMonth)}
                </p>
              </div>

              <div style={{ display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' }}>
                {/* Nút Hôm nay đứng riêng bên trái */}
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  title="Trở về tháng hiện tại"
                  onClick={handleCurrentMonth}
                  style={{ padding: '6px 14px', fontSize: '13px', fontWeight: 600, height: '34px' }}
                >
                  Hôm nay
                </button>

                {/* Cụm chuyển tháng: nút lùi [ < ] + Dropdown chọn tháng + nút tiến [ > ] */}
                <div style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    title="Tháng trước"
                    onClick={handlePrevMonth}
                    style={{ padding: '6px 10px', height: '34px', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
                  >
                    {Icons.chevronLeft}
                  </button>

                  <DatePicker label="Tháng xem lịch nghỉ" precision="month" hideLabel
                    className="leave-calendar-month-field" value={calendarMonth}
                    onChange={value => { if (value) setCalendarMonth(value) }} />

                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    title="Tháng sau"
                    onClick={handleNextMonth}
                    style={{ padding: '6px 10px', height: '34px', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
                  >
                    {Icons.chevronRight}
                  </button>
                </div>
              </div>
            </div>

            {/* Calendar Matrix (7-day grid) */}
            <div
              style={{
                border: '1px solid var(--border-default)',
                borderRadius: 'var(--radius-md)',
                overflow: 'hidden',
                backgroundColor: 'var(--surface-card)',
                marginBottom: '28px',
                boxShadow: 'var(--shadow-card)',
              }}
            >
              {/* Day of Week Headers */}
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(7, minmax(0, 1fr))',
                  borderBottom: '1px solid var(--border-default)',
                  backgroundColor: 'var(--surface-subtle)',
                }}
              >
                {['Thứ 2', 'Thứ 3', 'Thứ 4', 'Thứ 5', 'Thứ 6', 'Thứ 7', 'Chủ Nhật'].map((dayName, idx) => (
                  <div
                    key={dayName}
                    style={{
                      padding: '10px 8px',
                      textAlign: 'center',
                      fontSize: '12px',
                      fontWeight: idx === 6 ? 800 : 600,
                      color: idx === 6 ? 'var(--status-error)' : 'var(--text-secondary)',
                      textTransform: 'uppercase',
                      letterSpacing: '0.05em',
                      borderRight: idx < 6 ? '1px solid var(--border-default)' : 'none',
                      backgroundColor: idx === 6 ? 'var(--status-error-bg)' : undefined,
                    }}
                  >
                    {dayName}
                  </div>
                ))}
              </div>

              {/* Day Cells Grid */}
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(7, minmax(0, 1fr))',
                }}
              >
                {calendarDaysMatrix.map((cell, idx) => {
                  const isSunday = (idx % 7) === 6
                  const hasLeaves = cell.leaves.length > 0

                  return (
                    <div
                      key={cell.dateStr + '-' + idx}
                      className="calendar-day-cell"
                      style={{
                        borderRight: (idx % 7) < 6 ? '1px solid var(--border-default)' : 'none',
                        borderBottom: idx < calendarDaysMatrix.length - 7 ? '1px solid var(--border-default)' : 'none',
                        backgroundColor: !cell.isCurrentMonth
                          ? 'var(--surface-subtle)'
                          : isSunday
                            ? 'rgba(239, 68, 68, 0.03)'
                            : 'var(--surface-card)',
                        opacity: cell.isCurrentMonth ? 1 : 0.45,
                      }}
                    >
                      {/* Day Header with Date Number */}
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '2px' }}>
                        <span
                          style={{
                            fontFamily: 'var(--font-mono)',
                            fontSize: '12px',
                            fontWeight: cell.isToday ? 800 : 600,
                            display: 'inline-flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            width: cell.isToday ? '24px' : 'auto',
                            height: cell.isToday ? '24px' : 'auto',
                            borderRadius: cell.isToday ? '50%' : '0',
                            backgroundColor: cell.isToday ? 'var(--action-primary)' : 'transparent',
                            color: cell.isToday
                              ? 'var(--action-primary-text)'
                              : cell.isCurrentMonth
                                ? 'var(--text-primary)'
                                : 'var(--text-muted)',
                          }}
                        >
                          {cell.dayNumber}
                        </span>

                        {hasLeaves && cell.isCurrentMonth && (
                          <button
                            type="button"
                            onClick={() => setSelectedDayLeavesModal({ dateStr: cell.dateStr, leaves: cell.leaves })}
                            title="Bấm để xem danh sách nhân sự nghỉ trong ngày"
                            style={{
                              fontSize: '10.5px',
                              fontWeight: 700,
                              fontFamily: 'var(--font-mono)',
                              color: 'var(--text-primary)',
                              padding: '1px 6px',
                              borderRadius: '4px',
                              backgroundColor: 'var(--surface-subtle)',
                              border: '1px solid var(--border-default)',
                              cursor: 'pointer',
                              display: 'inline-flex',
                              alignItems: 'center',
                              gap: '3px',
                              transition: 'all 0.15s ease',
                            }}
                          >
                            <span>{cell.leaves.length}</span>
                            <span style={{ fontSize: '9.5px', fontWeight: 600, color: 'var(--text-secondary)' }}>nghỉ</span>
                          </button>
                        )}
                      </div>

                      {/* Leaves Badges in Cell (Top 2 leaves) */}
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '3px', flex: 1, overflow: 'hidden' }}>
                        {cell.leaves.slice(0, 2).map((lv) => {
                          const isUnpaid = lv.leave_type_code === 'NGHI_KHONG_LUONG' || lv.leave_type_id === 2
                          const isPaid = lv.leave_type_code === 'PHEP_NAM' || lv.leave_type_id === 1
                          const isSick = lv.leave_type_code === 'OM_DAU' || lv.leave_type_id === 3
                          const isMaternity = lv.leave_type_code === 'THAI_SAN' || lv.leave_type_id === 4

                          let badgeBg = 'var(--status-info-bg)'
                          let badgeBorder = 'var(--status-info-border)'
                          let badgeText = 'var(--status-info)'
                          let dotColor = 'var(--status-info)'

                          if (isPaid) {
                            badgeBg = 'var(--status-success-bg)'
                            badgeBorder = 'var(--status-success-border)'
                            badgeText = 'var(--status-success)'
                            dotColor = 'var(--status-success)'
                          } else if (isUnpaid) {
                            badgeBg = 'var(--status-error-bg)'
                            badgeBorder = 'var(--status-error-border)'
                            badgeText = 'var(--status-error)'
                            dotColor = 'var(--status-error)'
                          } else if (isSick) {
                            badgeBg = 'var(--status-warning-bg)'
                            badgeBorder = 'var(--status-warning-border)'
                            badgeText = 'var(--status-warning)'
                            dotColor = 'var(--status-warning)'
                          } else if (isMaternity) {
                            badgeBg = 'var(--role-director-bg)'
                            badgeBorder = 'var(--role-director-border)'
                            badgeText = 'var(--role-director-text)'
                            dotColor = 'var(--role-director-text)'
                          }

                          return (
                            <div
                              key={'lv-badge-' + lv.request_id}
                              className="calendar-leave-chip"
                              title={`${lv.employee_name} (${lv.employee_code || ''}) - ${lv.leave_type_name}: ${formatDate(lv.start_date)} đến ${formatDate(lv.end_date)}`}
                              onClick={(e) => {
                                e.stopPropagation()
                                handleOpenDetailModal(lv)
                              }}
                              style={{
                                backgroundColor: badgeBg,
                                border: `1px solid ${badgeBorder}`,
                                color: badgeText,
                              }}
                            >
                              <span style={{ width: '6px', height: '6px', borderRadius: '50%', backgroundColor: dotColor, flexShrink: 0 }} />
                              <span style={{ fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }}>
                                {lv.employee_name}
                              </span>
                            </div>
                          )
                        })}

                        {/* Button Xem thêm nếu có nhiều hơn 2 người nghỉ */}
                        {cell.leaves.length > 2 && (
                          <div
                            className="calendar-more-chip"
                            title={`Bấm để xem toàn bộ ${cell.leaves.length} nhân sự nghỉ ngày ${cell.dayNumber}/${calendarMonth.split('-')[1]}`}
                            onClick={(e) => {
                              e.stopPropagation()
                              setSelectedDayLeavesModal({
                                dateStr: cell.dateStr,
                                leaves: cell.leaves,
                              })
                            }}
                          >
                            <span>+{cell.leaves.length - 2} nhân sự khác</span>
                            <span style={{ fontSize: '10px' }}>&rarr;</span>
                          </div>
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>

            {/* Detailed Cards List */}
            <div>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px', flexWrap: 'wrap', gap: '8px' }}>
                <div>
                  <h4 style={{ margin: 0, fontSize: '1rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                    Danh Sách Đơn Nghỉ Phép Trong Tháng {formatMonthDisplay(calendarMonth)} ({filteredCalendarLeaves.length})
                  </h4>
                  <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>
                    Hiển thị các nhân viên có lịch nghỉ được duyệt trong tháng {formatMonthDisplay(calendarMonth)}
                  </span>
                </div>
              </div>

              {filteredCalendarLeaves.length === 0 ? (
                <EmptyState
                  icon={Icons.calendar}
                  title={`Không có nhân sự nào nghỉ phép trong tháng ${formatMonthDisplay(calendarMonth)}`}
                  description="Không tìm thấy lịch nghỉ phép nào phù hợp với bộ lọc tìm kiếm hiện tại."
                />
              ) : (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(290px, 1fr))', gap: '16px' }}>
                  {filteredCalendarLeaves.map((item) => (
                    <div
                      key={item.request_id}
                      style={{
                        border: '1px solid var(--border-default)',
                        borderRadius: 'var(--radius-md)',
                        padding: '16px',
                        backgroundColor: 'var(--surface-card)',
                        boxShadow: 'var(--shadow-card)',
                        display: 'flex',
                        flexDirection: 'column',
                        justifyContent: 'space-between',
                        gap: '12px',
                        transition: 'border-color 0.15s ease',
                      }}
                    >
                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '8px' }}>
                          <span style={{ fontWeight: 500, color: 'var(--text-primary)' }}>{item.leave_type_name}</span>
                          <span style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}>
                            {item.total_days} ngày
                          </span>
                        </div>
                        <div style={{ fontWeight: 700, fontSize: '0.95rem', color: 'var(--text-primary)', marginBottom: '2px' }}>
                          {item.employee_name} <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.8rem', color: 'var(--text-secondary)', fontWeight: 500 }}>({item.employee_code})</span>
                        </div>
                        <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', marginBottom: '10px' }}>
                          {item.store_name || item.department_name || 'TechZone'}
                        </div>
                        <div style={{ fontSize: '0.8rem', backgroundColor: 'var(--surface-subtle)', border: '1px solid var(--border-subtle)', padding: '8px 10px', borderRadius: 'var(--radius-sm)', marginBottom: '8px', color: 'var(--text-primary)' }}>
                          <strong style={{ color: 'var(--text-secondary)' }}>Thời gian:</strong> <span style={{ fontFamily: 'var(--font-mono)' }}>{formatDate(item.start_date)} &rarr; {formatDate(item.end_date)}</span>
                        </div>
                        {item.reason && (
                          <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', fontStyle: 'italic' }}>
                            &ldquo;{item.reason}&rdquo;
                          </div>
                        )}
                      </div>

                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        style={{ width: '100%', justifyContent: 'center', gap: '6px' }}
                        onClick={() => handleOpenDetailModal(item)}
                      >
                        {Icons.eye} Xem chi tiết đơn
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* ========================================================================= */}
      {/* MODAL 1: TẠO ĐƠN NGHỈ PHÉP MỚI */}
      {/* ========================================================================= */}
      {isCreateModalOpen && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '16px',
          }}
        >
          <div
            className="card"
            style={{
              width: '100%',
              maxWidth: '560px',
              maxHeight: '90vh',
              overflowY: 'auto',
              margin: 0,
              boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.2)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <h3 style={{ margin: 0, fontSize: '1.2rem', fontWeight: 600 }}>
                {isPersonalView ? 'Tạo Đơn Xin Nghỉ Phép Mới' : 'Tạo Đơn Nghỉ Phép Cho Nhân Viên'}
              </h3>
              <button
                style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: '1.2rem', color: 'var(--text-muted)' }}
                onClick={() => setIsCreateModalOpen(false)}
              >
                {Icons.x}
              </button>
            </div>

            <form onSubmit={handleCreateSubmit} style={{ padding: '20px' }}>
              {/* Chọn nhân viên khi quản lý/HR/Admin tạo đơn hộ (Searchable Combobox chuẩn Vero Design System) */}
              {canCreateForOthers && (
                <div style={{ marginBottom: '16px' }}>
                  <EmployeeSearchSelect
                    employees={employeeList}
                    value={newRequest.employee_id}
                    onChange={(id, emp) => handleSelectEmployee(id, emp)}
                    label="Nhân viên xin nghỉ"
                    placeholder="Tìm theo họ tên, mã NV, chức vụ, chi nhánh..."
                    required
                  />
                  {selectedEmp && (
                    <div style={{ fontSize: '0.8rem', color: 'var(--status-success)', marginTop: '6px', display: 'flex', gap: '10px', flexWrap: 'wrap', backgroundColor: 'var(--status-success-bg)', padding: '6px 10px', borderRadius: '6px', border: '1px solid var(--status-success-border)' }}>
                      <span>Mã NV: <strong>{selectedEmp.employee_code || `#${selectedEmp.employee_id}`}</strong></span>
                      {selectedEmp.store_name && <span>Chi nhánh: <strong>{selectedEmp.store_name}</strong></span>}
                      {selectedEmp.position_name && <span>Chức vụ: <strong>{selectedEmp.position_name}</strong></span>}
                    </div>
                  )}
                </div>
              )}

              {/* Loại đơn nghỉ phép */}
              <div style={{ marginBottom: '16px' }}>
                <label style={{ display: 'block', fontWeight: 600, fontSize: '0.9rem', marginBottom: '6px' }}>
                  Loại đơn nghỉ phép <span style={{ color: 'var(--status-error)' }}>*</span>
                </label>
                <select
                  className="form-select"
                  value={newRequest.leave_type_id}
                  onChange={(e) => {
                    const newTypeId = Number(e.target.value)
                    const targetType = leaveTypes.find(t => t.leave_type_id === newTypeId)
                    setNewRequest(prev => {
                      const analysis = analyzeLeaveDates(prev.start_date, prev.end_date, targetType?.type_code)
                      return {
                        ...prev,
                        leave_type_id: newTypeId,
                        total_days: analysis.workingDays,
                      }
                    })
                  }}
                  required
                >
                  {leaveTypes.map((t) => (
                    <option key={t.leave_type_id} value={t.leave_type_id}>
                      {t.type_name} ({t.is_paid ? 'Có lương' : 'Không lương'}) - Tối đa: {t.max_days_allowed > 0 ? `${t.max_days_allowed} ngày` : 'Theo đơn'}
                    </option>
                  ))}
                </select>
                {selectedTypeInfo && (
                  <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary, #6b7280)', marginTop: '4px' }}>
                    {selectedTypeInfo.type_code === 'PHEP_NAM' && (
                      !isPersonalView && !newRequest.employee_id ? (
                        <span style={{ color: 'var(--status-warning)' }}>
                          Vui lòng chọn nhân viên ở trên để tra cứu số dư phép năm khả dụng.
                        </span>
                      ) : (
                        <span style={{ color: 'var(--status-info)' }}>
                          Số dư phép năm khả dụng: <strong>{activeAnnualRemaining} ngày</strong> (Tổng hạn mức: {activeAnnualTotal} ngày)
                        </span>
                      )
                    )}
                    {selectedTypeInfo.type_code !== 'PHEP_NAM' && selectedTypeInfo.max_days_allowed > 0 && (
                      <span style={{ color: 'var(--text-secondary)', fontWeight: 500 }}>
                        Quy định: Tối đa <strong>{selectedTypeInfo.max_days_allowed} ngày</strong> cho mỗi đợt nghỉ.
                      </span>
                    )}
                  </div>
                )}
                {selectedTypeInfo && selectedTypeInfo.type_code === 'THAI_SAN' && (
                  <div style={{ marginTop: '10px', padding: '12px', borderRadius: '8px', background: '#fdf2f8', border: '1px solid #f9a8d4', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                    <div style={{ gridColumn: '1 / -1', fontSize: '0.8rem', fontWeight: 700, color: '#be185d' }}>
                      Hồ sơ chế độ Thai sản căn cứ BHXH (Luật BHXH 2024 & NĐ 161/2026/NĐ-CP)
                    </div>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, marginBottom: '3px' }}>Loại chế độ (Điều 50)</label>
                      <select
                        className="form-select"
                        style={{ fontSize: '0.8rem', padding: '5px 8px' }}
                        value={maternityDetails.benefit_category}
                        onChange={(e) => setMaternityDetails(prev => ({ ...prev, benefit_category: e.target.value as typeof prev.benefit_category }))}
                      >
                        <option value="CHILDBIRTH_FEMALE">Nữ sinh con (Đ.53.1 — 6 tháng+)</option>
                        <option value="PATERNITY_MALE">Nam vợ sinh con (Đ.53.2 — 5/7/10/14 ngày)</option>
                        <option value="PRENATAL_CHECKUP">Khám thai (Đ.51 — chia 24)</option>
                        <option value="MISCARRIAGE_STILLBIRTH">Sảy thai / thai lưu (Đ.52 — chia 30)</option>
                        <option value="ADOPTION_UNDER_6M">Nhận nuôi con dưới 6 tháng</option>
                        <option value="POSTPARTUM_RECOVERY">Dưỡng sức sau sinh (Đ.60 — 30% MTC)</option>
                        <option value="CONTRACEPTION">Biện pháp tránh thai (Đ.57)</option>
                      </select>
                    </div>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, marginBottom: '3px' }}>Điều kiện BHXH (Điều 50)</label>
                      <select
                        className="form-select"
                        style={{ fontSize: '0.8rem', padding: '5px 8px' }}
                        value={maternityDetails.eligibility_rule}
                        onChange={(e) => setMaternityDetails(prev => ({ ...prev, eligibility_rule: e.target.value as typeof prev.eligibility_rule }))}
                      >
                        <option value="STD_6_IN_12">Chuẩn: 6 tháng / 12 tháng (K.2)</option>
                        <option value="MEDICAL_REST_3_IN_12">Dưỡng thai: 3 tháng / 12 tháng (K.3)</option>
                        <option value="INFERTILITY_6_IN_24">Điều trị vô sinh: 6 tháng / 24 tháng (K.5)</option>
                        <option value="NO_MIN_MONTHS">Không yêu cầu tối thiểu</option>
                      </select>
                    </div>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, marginBottom: '3px' }}>Số con sinh / nhận nuôi</label>
                      <input
                        type="number"
                        min={1}
                        max={6}
                        className="form-input"
                        style={{ fontSize: '0.8rem', padding: '5px 8px' }}
                        value={maternityDetails.children_count}
                        onChange={(e) => setMaternityDetails(prev => ({ ...prev, children_count: Math.max(1, Number(e.target.value) || 1) }))}
                      />
                    </div>
                    <div>
                      <label style={{ display: 'block', fontSize: '0.75rem', fontWeight: 600, marginBottom: '3px' }}>Tháng đóng BHXH đơn vị cũ</label>
                      <input
                        type="number"
                        min={0}
                        max={24}
                        className="form-input"
                        style={{ fontSize: '0.8rem', padding: '5px 8px' }}
                        value={maternityDetails.prior_bhxh_months_override}
                        onChange={(e) => setMaternityDetails(prev => ({ ...prev, prior_bhxh_months_override: Math.max(0, Number(e.target.value) || 0) }))}
                      />
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.78rem' }}>
                      <input
                        id="chk-cesarean"
                        type="checkbox"
                        checked={maternityDetails.is_cesarean_or_preterm}
                        onChange={(e) => setMaternityDetails(prev => ({ ...prev, is_cesarean_or_preterm: e.target.checked }))}
                      />
                      <label htmlFor="chk-cesarean">Sinh mổ / dưới 32 tuần tuổi</label>
                    </div>
                    <div>
                      <select
                        className="form-select"
                        style={{ fontSize: '0.78rem', padding: '4px 6px' }}
                        value={maternityDetails.payout_mode}
                        onChange={(e) => setMaternityDetails(prev => ({ ...prev, payout_mode: e.target.value as 'COMPANY_ADVANCE' | 'BHXH_DIRECT' }))}
                      >
                        <option value="COMPANY_ADVANCE">Công ty tạm ứng qua bảng lương</option>
                        <option value="BHXH_DIRECT">Cơ quan BHXH trả trực tiếp</option>
                      </select>
                    </div>
                  </div>
                )}
              </div>

              {/* Ngày bắt đầu & Ngày kết thúc */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', marginBottom: '16px' }}>
                <div>
                  <DatePicker editable label="Từ ngày"
                    value={newRequest.start_date}
                    onChange={value => handleStartDateChange(value)}
                    required
                  />
                </div>
                <div>
                  <DatePicker editable label="Đến ngày"
                    value={newRequest.end_date}
                    onChange={value => handleEndDateChange(value)}
                    required
                  />
                </div>
              </div>

              {/* Thông báo chi tiết khi khoảng ngày chọn trùng với Chủ nhật hoặc Ngày lễ trong public_holidays */}
              {leaveRangeAnalysis.overlappedOffDays.length > 0 && (
                <div
                  style={{
                    marginBottom: '16px',
                    padding: '10px 12px',
                    borderRadius: 'var(--radius-sm, 6px)',
                    background:
                      leaveRangeAnalysis.workingDays === 0
                        ? 'var(--status-error-bg, rgba(239, 68, 68, 0.08))'
                        : 'var(--status-warning-bg, rgba(245, 158, 11, 0.08))',
                    border: `1px solid ${
                      leaveRangeAnalysis.workingDays === 0
                        ? 'var(--status-error-border, rgba(239, 68, 68, 0.35))'
                        : 'var(--status-warning-border, rgba(245, 158, 11, 0.35))'
                    }`,
                    color:
                      leaveRangeAnalysis.workingDays === 0
                        ? 'var(--status-error, #dc2626)'
                        : 'var(--text-primary)',
                    fontSize: '12.5px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '8px',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'flex-start', gap: '8px', fontWeight: 600 }}>
                    <span
                      style={{
                        color:
                          leaveRangeAnalysis.workingDays === 0
                            ? 'var(--status-error, #dc2626)'
                            : 'var(--status-warning, #d97706)',
                        display: 'inline-flex',
                        alignItems: 'center',
                        marginTop: '1px',
                        flexShrink: 0,
                      }}
                    >
                      {leaveRangeAnalysis.workingDays === 0 ? Icons.alertTriangle : Icons.info}
                    </span>
                    <span>
                      {leaveRangeAnalysis.workingDays === 0
                        ? `Ngày bạn chọn trùng hoàn toàn với ${leaveRangeAnalysis.overlappedOffDays.length} ngày nghỉ chung của công ty (không có ngày làm việc nào cần xin nghỉ):`
                        : `Khoảng thời gian chọn có trùng với ${leaveRangeAnalysis.overlappedOffDays.length} ngày nghỉ chung (đã tự động trừ khỏi số ngày phép):`}
                    </span>
                  </div>

                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', paddingLeft: '24px' }}>
                    {leaveRangeAnalysis.overlappedOffDays.map((item) => (
                      <span
                        key={item.dateStr}
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '5px',
                          padding: '2px 8px',
                          borderRadius: '4px',
                          fontSize: '11.5px',
                          fontWeight: 600,
                          background: 'var(--surface-card)',
                          border: '1px solid var(--border-default)',
                          color: item.isHoliday ? 'var(--brand-primary, #2563eb)' : 'var(--status-warning, #d97706)',
                        }}
                      >
                        {Icons.calendar}
                        <span>{item.label}</span>
                      </span>
                    ))}
                  </div>

                  {leaveRangeAnalysis.workingDays > 0 && (
                    <div style={{ paddingLeft: '24px', fontSize: '12px', color: 'var(--text-secondary)' }}>
                      Tổng <strong>{leaveRangeAnalysis.calendarDays} ngày lịch</strong> &rarr; Chỉ tính{' '}
                      <strong style={{ color: 'var(--status-success)' }}>{leaveRangeAnalysis.workingDays} ngày nghỉ thực tế</strong>{' '}
                      (không trừ phép năm và không trừ lương vào ngày nghỉ chung).
                    </div>
                  )}
                </div>
              )}

              {/* Số ngày nghỉ */}
              <div style={{ marginBottom: '16px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                  <label style={{ fontWeight: 600, fontSize: '0.9rem', margin: 0 }}>
                    Tổng số ngày nghỉ thực tế <span style={{ color: 'var(--status-error)' }}>*</span>
                  </label>
                  {maxAllowedDays > 0 && maxAllowedDays < 180 && (
                    <span style={{
                      fontSize: '0.75rem',
                      padding: '2px 8px',
                      borderRadius: 'var(--radius-xs)',
                      backgroundColor: newRequest.total_days > maxAllowedDays ? 'var(--status-error-bg)' : 'var(--status-info-bg)',
                      color: newRequest.total_days > maxAllowedDays ? 'var(--status-error)' : 'var(--status-info)',
                      border: `1px solid ${newRequest.total_days > maxAllowedDays ? 'var(--status-error-border)' : 'var(--status-info-border)'}`,
                      fontWeight: 600,
                    }}>
                      Tối đa: {maxAllowedDays} ngày {selectedTypeInfo?.type_code === 'PHEP_NAM' ? '(theo phép còn lại)' : `(${selectedTypeInfo?.type_name})`}
                    </span>
                  )}
                </div>
                <input
                  type="number"
                  step="1"
                  min="0"
                  max={maxAllowedDays}
                  className="form-input"
                  readOnly
                  style={
                    newRequest.total_days > maxAllowedDays || newRequest.total_days <= 0
                      ? { borderColor: 'var(--status-error)', backgroundColor: 'var(--status-error-bg)', cursor: 'not-allowed' }
                      : { backgroundColor: 'var(--surface-subtle)', cursor: 'default' }
                  }
                  value={newRequest.total_days}
                  required
                />
                {newRequest.total_days > maxAllowedDays ? (
                  <div style={{ color: 'var(--status-error)', fontSize: '0.8rem', marginTop: '4px', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '4px' }}>
                    {Icons.alertTriangle}
                    <span>Vượt quá giới hạn cho phép! {selectedTypeInfo?.type_name} chỉ được tối đa {maxAllowedDays} ngày.</span>
                  </div>
                ) : (
                  <small style={{ color: 'var(--text-secondary)' }}>
                    Hệ thống tự động tính theo số ngày làm việc thực tế (đã loại trừ Chủ nhật và Ngày lễ của công ty).
                  </small>
                )}
              </div>

              {/* Lý do nghỉ */}
              <div style={{ marginBottom: '16px' }}>
                <label style={{ display: 'block', fontWeight: 600, fontSize: '0.9rem', marginBottom: '6px' }}>
                  Lý do xin nghỉ <span style={{ color: 'var(--status-error)' }}>*</span>
                </label>
                <textarea
                  className="form-input"
                  rows={3}
                  placeholder="Ghi rõ lý do xin nghỉ để Cửa hàng trưởng và HR thuận tiện xem xét duyệt..."
                  value={newRequest.reason}
                  onChange={(e) => setNewRequest({ ...newRequest, reason: e.target.value })}
                  required
                />
              </div>

              {/* Đính kèm minh chứng & Liên kết ngoài / Drive (Cùng 1 hàng: 85-90% ô link, icon tệp ở bên phải) */}
              <div style={{ marginBottom: '22px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                  <label style={{ fontWeight: 600, fontSize: '0.88rem', margin: 0 }}>
                    Minh chứng đính kèm / Link Drive (Tùy chọn)
                  </label>
                  {selectedProofFiles.length > 0 && (
                    <span style={{ fontSize: '0.75rem', color: 'var(--status-info)', fontWeight: 600 }}>
                      Đã chọn {selectedProofFiles.length}/5 tệp
                    </span>
                  )}
                </div>

                {/* Ẩn file input thực tế (cho phép tải tối đa 5 tệp) */}
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  accept="image/*,application/pdf"
                  style={{ display: 'none' }}
                  onChange={handleProofFilesSelect}
                />

                {/* Cùng 1 hàng: Ô link chiếm 85-90% + Icon tệp bên phải */}
                <div style={{ display: 'flex', gap: '8px', alignItems: 'stretch' }}>
                  <div style={{ flex: '1 1 88%', position: 'relative' }}>
                    <input
                      type="url"
                      className="form-input"
                      placeholder="Dán link Google Drive, OneDrive hoặc tài liệu ngoài..."
                      value={manualDriveLink}
                      onChange={(e) => setManualDriveLink(e.target.value)}
                      style={{
                        width: '100%',
                        fontSize: '0.85rem',
                        paddingRight: manualDriveLink ? '32px' : '12px',
                      }}
                    />
                    {manualDriveLink && (
                      <button
                        type="button"
                        onClick={() => setManualDriveLink('')}
                        style={{
                          position: 'absolute',
                          right: '8px',
                          top: '50%',
                          transform: 'translateY(-50%)',
                          background: 'none',
                          border: 'none',
                          cursor: 'pointer',
                          color: 'var(--text-muted)',
                          fontSize: '13px',
                          padding: '4px',
                          lineHeight: 1,
                        }}
                        title="Xóa link"
                      >
                        {Icons.x}
                      </button>
                    )}
                  </div>

                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={selectedProofFiles.length >= 5}
                    title={selectedProofFiles.length >= 5 ? 'Đã đạt tối đa 5 tệp đính kèm' : 'Chọn tệp ảnh hoặc PDF từ máy (Tối đa 5 tệp)'}
                    style={{
                      flex: '0 0 auto',
                      width: '42px',
                      height: 'auto', // stretch theo chiều cao ô input bên cạnh
                      display: 'inline-flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      padding: 0,
                      borderRadius: 'var(--radius-sm)',
                      cursor: selectedProofFiles.length >= 5 ? 'not-allowed' : 'pointer',
                      opacity: selectedProofFiles.length >= 5 ? 0.5 : 1,
                    }}
                  >
                    {Icons.paperclip}
                  </button>
                </div>

                {/* Danh sách các tệp preview đã chọn (tối đa 5 tệp, nhấp vào xem được, nút X đen trắng đơn giản) */}
                {selectedProofFiles.length > 0 && (
                  <div style={{ marginTop: '10px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                    {selectedProofFiles.map((item) => (
                      <div
                        key={item.id}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          padding: '8px 12px',
                          backgroundColor: 'var(--surface-subtle)',
                          border: '1px solid var(--border-default)',
                          borderRadius: '8px',
                          gap: '10px',
                        }}
                      >
                        {/* Nhấp vào tệp preview để mở xem trong tab mới */}
                        <div
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            gap: '10px',
                            minWidth: 0,
                            cursor: 'pointer',
                            flex: 1,
                          }}
                          onClick={() => window.open(item.previewUrl, '_blank')}
                          title="Nhấp để xem trước tệp trong tab mới"
                        >
                          {item.isImage ? (
                            <img
                              src={item.previewUrl}
                              alt={item.name}
                              style={{
                                width: '36px',
                                height: '36px',
                                objectFit: 'cover',
                                borderRadius: '4px',
                                border: '1px solid var(--border-default)',
                                flexShrink: 0,
                              }}
                            />
                          ) : (
                            <div
                              style={{
                                width: '36px',
                                height: '36px',
                                borderRadius: 'var(--radius-xs)',
                                backgroundColor: 'var(--status-error-bg)',
                                color: 'var(--status-error)',
                                border: '1px solid var(--status-error-border)',
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                                fontSize: '1.2rem',
                                flexShrink: 0,
                                fontWeight: 700,
                              }}
                            >
                              📄
                            </div>
                          )}
                          <div style={{ minWidth: 0 }}>
                            <div
                              style={{
                                fontWeight: 600,
                                fontSize: '0.84rem',
                                color: 'var(--text-primary)',
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                              }}
                            >
                              {item.name}
                            </div>
                            <div style={{ fontSize: '0.74rem', color: 'var(--text-secondary)', marginTop: '1px' }}>
                              {formatFileSize(item.size)}
                            </div>
                          </div>
                        </div>

                        {/* Nút X đơn giản */}
                        <button
                          type="button"
                          onClick={() => handleRemoveProofFile(item.id)}
                          style={{
                            background: 'none',
                            border: 'none',
                            color: 'var(--text-muted)',
                            cursor: 'pointer',
                            fontSize: '14px',
                            fontWeight: 700,
                            padding: '4px 8px',
                            borderRadius: 'var(--radius-xs)',
                            lineHeight: 1,
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            flexShrink: 0,
                          }}
                          onMouseEnter={(e) => {
                            e.currentTarget.style.backgroundColor = 'var(--surface-subtle)'
                            e.currentTarget.style.color = 'var(--text-primary)'
                          }}
                          onMouseLeave={(e) => {
                            e.currentTarget.style.backgroundColor = 'transparent'
                            e.currentTarget.style.color = 'var(--text-muted)'
                          }}
                          title="Hủy chọn tệp này"
                        >
                          {Icons.x}
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Action Buttons */}
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '12px' }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={actionLoading}
                  onClick={() => setIsCreateModalOpen(false)}
                >
                  Đóng
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={actionLoading || (!isPersonalView && !newRequest.employee_id) || leaveRangeAnalysis.workingDays <= 0}
                >
                  {actionLoading ? 'Đang gửi...' : (isPersonalView ? 'Gửi đơn phê duyệt' : 'Tạo đơn cho nhân viên')}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL 2: DUYỆT CẤP 1 (CỬA HÀNG TRƯỞNG) */}
      {/* ========================================================================= */}
      {storeApproveModalRequest && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '16px',
          }}
          onClick={() => !actionLoading && setStoreApproveModalRequest(null)}
        >
          <div
            className="card"
            style={{
              width: '100%',
              maxWidth: '500px',
              margin: 0,
              boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.2)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header">
              <h3 style={{ margin: 0, fontSize: '1.2rem', fontWeight: 600 }}>Phê Duyệt Đơn Nghỉ Phép</h3>
            </div>
            <div style={{ padding: '20px' }}>
              <div style={{ backgroundColor: 'var(--surface-subtle)', border: '1px solid var(--border-default)', padding: '14px', borderRadius: 'var(--radius-sm)', marginBottom: '16px', color: 'var(--text-primary)' }}>
                <p style={{ margin: '0 0 6px 0' }}><strong>Nhân viên:</strong> {storeApproveModalRequest.employee_name}</p>
                <p style={{ margin: '0 0 6px 0' }}><strong>Loại nghỉ:</strong> {storeApproveModalRequest.leave_type_name}</p>
                <p style={{ margin: '0 0 6px 0' }}><strong>Thời gian:</strong> {formatDate(storeApproveModalRequest.start_date)} &rarr; {formatDate(storeApproveModalRequest.end_date)} ({storeApproveModalRequest.total_days} ngày)</p>
                <p style={{ margin: 0 }}><strong>Lý do:</strong> {storeApproveModalRequest.reason}</p>
              </div>

              <div style={{ marginBottom: '20px' }}>
                <label style={{ display: 'block', fontWeight: 600, fontSize: '0.9rem', marginBottom: '6px' }}>
                  Ghi chú của Cửa hàng trưởng (sắp xếp nhân sự trực thay)
                </label>
                <textarea
                  className="form-input"
                  rows={2}
                  value={storeManagerNote}
                  onChange={(e) => setStoreManagerNote(e.target.value)}
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '12px' }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={actionLoading}
                  onClick={() => setStoreApproveModalRequest(null)}
                >
                  Hủy bỏ
                </button>
                <button
                  type="button"
                  className="btn btn-success"
                  disabled={actionLoading}
                  onClick={handleStoreApproveSubmit}
                >
                  {actionLoading ? 'Đang duyệt...' : 'Xác nhận duyệt'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL 3: DUYỆT CẤP 2 (PHÒNG NHÂN SỰ) */}
      {/* ========================================================================= */}
      {hrApproveModalRequest && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '16px',
          }}
          onClick={() => !actionLoading && setHrApproveModalRequest(null)}
        >
          <div
            className="card"
            style={{
              width: '100%',
              maxWidth: '520px',
              margin: 0,
              boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.2)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header">
              <h3 style={{ margin: 0, fontSize: '1.2rem', fontWeight: 600 }}>
                {isDirector ? 'Phê Duyệt Đơn Nghỉ Phép (Giám đốc)' : 'Phê Duyệt Đơn Nghỉ Phép (HR)'}
              </h3>
            </div>
            <div style={{ padding: '20px' }}>
              <div style={{ backgroundColor: 'var(--surface-subtle)', border: '1px solid var(--border-default)', padding: '14px', borderRadius: 'var(--radius-sm)', marginBottom: '16px', color: 'var(--text-primary)' }}>
                <p style={{ margin: '0 0 6px 0' }}><strong>Nhân viên:</strong> {hrApproveModalRequest.employee_name} ({hrApproveModalRequest.employee_code})</p>
                <p style={{ margin: '0 0 6px 0' }}><strong>Chi nhánh:</strong> {hrApproveModalRequest.store_name || 'Trụ sở chính'}</p>
                <p style={{ margin: '0 0 6px 0' }}><strong>Loại nghỉ:</strong> {hrApproveModalRequest.leave_type_name}</p>
                <p style={{ margin: '0 0 6px 0' }}><strong>Thời gian:</strong> {formatDate(hrApproveModalRequest.start_date)} &rarr; {formatDate(hrApproveModalRequest.end_date)} ({hrApproveModalRequest.total_days} ngày)</p>
                {hrApproveModalRequest.store_manager_note ? (
                  <p style={{ margin: '0 0 6px 0', color: 'var(--status-success)' }}>
                    <strong>Ý kiến CHT:</strong> {hrApproveModalRequest.store_manager_note}
                  </p>
                ) : Boolean(hrApproveModalRequest.is_hr_or_admin_request || hrApproveModalRequest.position_name === 'Trưởng phòng Nhân sự' || hrApproveModalRequest.position_name === 'Quản trị viên') ? (
                  <p style={{ margin: '0 0 6px 0', color: 'var(--role-director-text)', fontSize: '0.85rem' }}>
                    <strong>Phê duyệt Ban Giám đốc:</strong> Đơn nghỉ phép của Trưởng phòng Nhân sự / Quản trị viên do Giám đốc trực tiếp phê duyệt theo nguyên tắc No Self-Approval.
                  </p>
                ) : hrApproveModalRequest.status === 'PENDING' ? (
                  <p style={{ margin: '0 0 6px 0', color: 'var(--status-info)', fontSize: '0.85rem' }}>
                    ℹ️ <strong>Duyệt thẳng Cấp 2:</strong> Đơn đang ở trạng thái Chờ duyệt. Phòng Nhân sự có thẩm quyền phê duyệt chính thức trực tiếp mà không cần chờ Cửa hàng trưởng duyệt Cấp 1.
                  </p>
                ) : null}
                <p style={{ margin: 0 }}><strong>Lý do nghỉ:</strong> {hrApproveModalRequest.reason}</p>
              </div>

              {(hrApproveModalRequest.leave_type_code === 'THAI_SAN' || hrApproveModalRequest.leave_type_id === 3) && (
                <div style={{ backgroundColor: '#fdf2f8', border: '1px solid #f9a8d4', padding: '12px 14px', borderRadius: 'var(--radius-sm)', marginBottom: '16px', fontSize: '0.84rem', color: '#831843' }}>
                  <div style={{ fontWeight: 700, marginBottom: '6px' }}>
                    Thẩm định điều kiện hưởng BHXH (Luật BHXH 2024 & NĐ 161/2026)
                  </div>
                  {loadingMaternityPreview ? (
                    <div>Đang tra cứu lịch sử đóng BHXH...</div>
                  ) : maternityPreview ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
                      <div>• Điều kiện Đ.50: <strong style={{ color: maternityPreview.is_eligible_bhxh ? '#15803d' : '#b91c1c' }}>{maternityPreview.is_eligible_bhxh ? 'ĐỦ ĐIỀU KIỆN' : 'CHƯA ĐỦ ĐIỀU KIỆN'}</strong> ({maternityPreview.months_in_12m}/12 tháng liền kề)</div>
                      <div>• Bình quân lương đóng BHXH 6 tháng (MBQTL_6T): <strong>{Number(maternityPreview.avg_insurance_salary_6m || 0).toLocaleString('vi-VN')} đ/tháng</strong></div>
                      <div>• Dự tính trợ cấp 1 lần (Đ.58, MTC {Number(maternityPreview.bhxh_reference_level || 2530000).toLocaleString('vi-VN')} đ): <strong>{Number(maternityPreview.estimated_lump_sum || 0).toLocaleString('vi-VN')} đ</strong></div>
                      <div style={{ fontSize: '0.76rem', color: '#9d174d', marginTop: '2px' }}>Khi duyệt, hệ thống ghi chấm công <code>MATERNITY_LEAVE</code> và tự miễn đóng BHXH/BHYT/BHTN (Đ.33) nếu nghỉ ≥ 14 ngày làm việc/tháng.</div>
                    </div>
                  ) : (
                    <div>Không tải được dữ liệu dự tính BHXH.</div>
                  )}
                </div>
              )}

              {hrApproveModalRequest.leave_type_id === 6 && (
                <div style={{ backgroundColor: 'var(--status-error-bg)', border: '1px solid var(--status-error-border)', padding: '10px 14px', borderRadius: 'var(--radius-sm)', marginBottom: '16px', color: 'var(--status-error)', fontSize: '0.85rem' }}>
                  <strong>Cảnh báo nghiệp vụ:</strong> Đây là Đơn xin thôi việc. Khi bấm &ldquo;Phê duyệt chính thức&rdquo;, hệ thống sẽ tự động cập nhật trạng thái nhân sự thành <strong>RESIGNED</strong> và vô hiệu hóa tài khoản đăng nhập để bảo mật.
                </div>
              )}

              <p style={{ fontSize: '0.9rem', color: 'var(--text-secondary)', marginBottom: '20px' }}>
                Sau khi phê duyệt, số ngày phép của nhân viên sẽ tự động được khấu trừ trong số dư phép năm 2026.
              </p>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '12px' }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={actionLoading}
                  onClick={() => setHrApproveModalRequest(null)}
                >
                  Đóng
                </button>
                <button
                  type="button"
                  className={isDirector ? "btn btn-director" : "btn btn-primary"}
                  disabled={actionLoading}
                  onClick={handleHrApproveSubmit}
                >
                  {actionLoading ? 'Đang duyệt...' : isDirector ? 'Xác nhận phê duyệt (Giám đốc)' : 'Xác nhận duyệt'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL 4: TỪ CHỐI ĐƠN NGHỈ PHÉP */}
      {/* ========================================================================= */}
      {rejectModalRequest && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '16px',
          }}
          onClick={() => !actionLoading && setRejectModalRequest(null)}
        >
          <div
            className="card"
            style={{
              width: '100%',
              maxWidth: '480px',
              margin: 0,
              boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.2)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header">
              <h3 style={{ margin: 0, fontSize: '1.2rem', fontWeight: 700, color: 'var(--status-error)', display: 'flex', alignItems: 'center', gap: '6px' }}>
                <span style={{ fontWeight: 900 }}>{Icons.x}</span>
                {rejectModalRequest.status === 'HR_APPROVED'
                  ? 'Thu Hồi Phê Duyệt & Từ Chối Đơn Nghỉ Phép'
                  : 'Từ Chối Đơn Nghỉ Phép'}
              </h3>
            </div>
            <div style={{ padding: '20px' }}>
              {rejectModalRequest.status === 'HR_APPROVED' && (
                <div style={{
                  backgroundColor: 'var(--status-error-bg)',
                  border: '1px solid var(--status-error-border)',
                  borderRadius: 'var(--radius-sm)',
                  padding: '12px',
                  marginBottom: '16px',
                  fontSize: '0.85rem',
                  color: 'var(--status-error)',
                }}>
                  <div style={{ fontWeight: 700, marginBottom: '4px', display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <span>⚠️</span> CẢNH BÁO: ĐƠN ĐÃ ĐƯỢC DUYỆT CHÍNH THỨC
                  </div>
                  <div style={{ lineHeight: 1.5 }}>
                    Khi xác nhận từ chối, hệ thống sẽ:
                    <ul style={{ margin: '4px 0 0 18px', padding: 0 }}>
                      <li>Chuyển trạng thái đơn thành <strong>Đã từ chối</strong> (ghi nhận rõ người từ chối và lý do).</li>
                      <li>Tự động <strong>hoàn trả {rejectModalRequest.total_days} ngày</strong> vào số dư phép năm của nhân viên.</li>
                      {rejectModalRequest.leave_type_id === 6 && (
                        <li>Khôi phục hồ sơ nhân viên và tài khoản về trạng thái <strong>ACTIVE (Hoạt động)</strong>.</li>
                      )}
                      {rejectModalRequest.leave_type_id === 3 && (
                        <li>Khôi phục trạng thái nhân sự của nhân viên về <strong>ACTIVE</strong>.</li>
                      )}
                    </ul>
                  </div>
                </div>
              )}

              <div style={{ backgroundColor: 'var(--surface-subtle)', border: '1px solid var(--border-default)', padding: '14px', borderRadius: 'var(--radius-sm)', marginBottom: '16px', fontSize: '0.9rem', color: 'var(--text-primary)' }}>
                <p style={{ margin: '0 0 6px 0' }}><strong>Nhân viên:</strong> {rejectModalRequest.employee_name} ({rejectModalRequest.employee_code})</p>
                <p style={{ margin: '0 0 6px 0' }}><strong>Loại nghỉ:</strong> {rejectModalRequest.leave_type_name} ({rejectModalRequest.total_days} ngày)</p>
                <p style={{ margin: '0 0 6px 0' }}><strong>Thời gian:</strong> {formatDate(rejectModalRequest.start_date)} &rarr; {formatDate(rejectModalRequest.end_date)}</p>
                {rejectModalRequest.hr_approved_at && (
                  <p style={{ margin: 0, color: 'var(--status-success)', fontSize: '0.8rem' }}>
                    Đã từng được duyệt chính thức bởi: {rejectModalRequest.hr_approver_name || 'Phòng Nhân sự'} ({formatDate(rejectModalRequest.hr_approved_at)})
                  </p>
                )}
              </div>

              <div style={{ marginBottom: '20px' }}>
                <label style={{ display: 'block', fontWeight: 600, fontSize: '0.9rem', marginBottom: '6px' }}>
                  Lý do từ chối đơn <span style={{ color: 'var(--status-error)' }}>*</span>
                </label>
                <textarea
                  className="form-input"
                  rows={3}
                  placeholder={rejectModalRequest.status === 'HR_APPROVED'
                    ? "Ghi rõ lý do thu hồi phê duyệt (ví dụ: Nhân viên xin rút đơn, phát hiện sai lệch số ngày phép...)"
                    : "Ghi rõ lý do không thể duyệt (ví dụ: Thiếu nhân sự trực ca, thời gian trùng đợt cao điểm khuyến mãi...)"}
                  value={rejectionReason}
                  onChange={(e) => setRejectionReason(e.target.value)}
                  required
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '12px' }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={actionLoading}
                  onClick={() => setRejectModalRequest(null)}
                >
                  Đóng
                </button>
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={actionLoading}
                  onClick={handleRejectSubmit}
                  style={{ fontWeight: 600, display: 'inline-flex', alignItems: 'center', gap: '4px' }}
                >
                  <span style={{ fontWeight: 900 }}>{Icons.x}</span>
                  {actionLoading
                    ? 'Đang xử lý...'
                    : rejectModalRequest.status === 'HR_APPROVED'
                      ? 'Xác nhận Thu hồi & Từ chối'
                      : 'Xác nhận từ chối đơn'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL 5: XEM CHI TIẾT ĐƠN NGHỈ PHÉP */}
      {/* ========================================================================= */}
      {detailModalRequest && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '16px',
          }}
          onClick={() => setDetailModalRequest(null)}
        >
          <div
            className="card"
            style={{
              width: '100%',
              maxWidth: '600px',
              maxHeight: '90vh',
              overflowY: 'auto',
              margin: 0,
              boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.2)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <h3 style={{ margin: 0, fontSize: '1.2rem', fontWeight: 600 }}>
                {detailModalRequest.request_id > 0
                  ? `Chi Tiết Đơn Nghỉ Phép #${detailModalRequest.request_id}`
                  : `Hồ Sơ Nhân Sự Thôi Việc / Chấm Dứt HĐLĐ`}
              </h3>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => setPrintModalRequest(detailModalRequest)}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
                >
                  {Icons.printer}
                  <span>In đơn (A4)</span>
                </button>
                <button
                  style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: '1.2rem', color: 'var(--text-muted)', display: 'flex', alignItems: 'center' }}
                  onClick={() => setDetailModalRequest(null)}
                >
                  {Icons.x}
                </button>
              </div>
            </div>
            <div style={{ padding: '20px' }}>
              {/* KHỐI CẢNH BÁO TỪ CHỐI RÕ RÀNG VỚI DẤU X VÀ CHỮ MÀU ĐỎ NỔI BẬT */}
              {detailModalRequest.status === 'REJECTED' && (
                <div style={{
                  backgroundColor: 'var(--status-error-bg)',
                  border: '1px solid var(--status-error-border)',
                  borderRadius: 'var(--radius-md)',
                  padding: '16px',
                  marginBottom: '20px',
                }}>
                  <div style={{ display: 'flex', alignItems: 'flex-start', gap: '12px' }}>
                    <div style={{
                      width: '32px',
                      height: '32px',
                      borderRadius: '50%',
                      backgroundColor: 'var(--status-error-solid)',
                      color: '#fff',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      fontWeight: 900,
                      fontSize: '1.1rem',
                      flexShrink: 0
                    }}>
                      {Icons.x}
                    </div>
                    <div style={{ flex: 1 }}>
                      <div style={{ color: 'var(--status-error)', fontWeight: 700, fontSize: '1rem', textTransform: 'uppercase', marginBottom: '4px' }}>
                        {detailModalRequest.hr_approved_at
                          ? 'Đơn đã bị Hủy phê duyệt & Từ chối'
                          : 'Đơn xin nghỉ phép đã bị Từ chối'}
                      </div>
                      <div style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', marginBottom: '8px' }}>
                        Người từ chối:{' '}
                        <strong style={{ color: 'var(--text-primary)' }}>{detailModalRequest.rejected_by_name || 'Người có thẩm quyền'}</strong>
                        {detailModalRequest.rejected_by_role && (
                          <span style={{ marginLeft: '4px', backgroundColor: 'var(--surface-subtle)', color: 'var(--status-error)', border: '1px solid var(--status-error-border)', padding: '1px 6px', borderRadius: 'var(--radius-xs)', fontSize: '0.75rem', fontWeight: 600 }}>
                            {detailModalRequest.rejected_by_role}
                          </span>
                        )}
                        {detailModalRequest.rejected_at && (
                          <span style={{ marginLeft: '8px', color: 'var(--text-muted)' }}>
                            • lúc {formatDate(detailModalRequest.rejected_at)}
                          </span>
                        )}
                      </div>

                      <div style={{
                        backgroundColor: 'var(--surface-card)',
                        padding: '10px 14px',
                        borderRadius: 'var(--radius-sm)',
                        border: '1px solid var(--border-default)',
                        fontSize: '0.875rem',
                        color: 'var(--text-primary)',
                        lineHeight: 1.5
                      }}>
                        <strong>Lý do từ chối:</strong> {detailModalRequest.rejection_reason || 'Không có lý do giải trình'}
                      </div>

                      {detailModalRequest.hr_approved_at && (
                        <div style={{
                          fontSize: '0.8rem',
                          color: 'var(--status-error)',
                          marginTop: '8px',
                          display: 'flex',
                          alignItems: 'flex-start',
                          gap: '6px',
                          lineHeight: 1.4
                        }}>
                          <span>ℹ️</span>
                          <span>
                            <strong>Lịch sử:</strong> Đơn này đã từng được duyệt chính thức bởi <strong>{detailModalRequest.hr_approver_name || 'Phòng Nhân sự'}</strong> vào lúc {formatDate(detailModalRequest.hr_approved_at)}, nhưng sau đó đã bị thu hồi/từ chối. Hệ thống đã tự động hoàn trả ngày phép và khôi phục trạng thái nhân sự.
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* Thông tin hồ sơ */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', marginBottom: '16px' }}>
                <div>
                  <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary, #6b7280)', textTransform: 'uppercase', fontWeight: 600 }}>Nhân viên</label>
                  <div style={{ fontWeight: 600, fontSize: '0.95rem' }}>{detailModalRequest.employee_name}</div>
                  <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary, #6b7280)' }}>Mã NV: {detailModalRequest.employee_code || `NV-${detailModalRequest.employee_id}`}</div>
                </div>
                <div>
                  <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary, #6b7280)', textTransform: 'uppercase', fontWeight: 600 }}>Chi nhánh / Phòng ban</label>
                  <div style={{ fontWeight: 600, fontSize: '0.95rem' }}>{detailModalRequest.store_name || detailModalRequest.department_name || 'TechZone'}</div>
                  <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary, #6b7280)' }}>{detailModalRequest.position_name || 'Nhân viên'}</div>
                </div>
              </div>

              {/* Thông tin nghỉ phép */}
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', marginBottom: '16px' }}>
                <div>
                  <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary, #6b7280)', textTransform: 'uppercase', fontWeight: 600 }}>Loại đơn</label>
                  <div><span style={{ fontWeight: 500, color: 'var(--text-primary)' }}>{detailModalRequest.leave_type_name}</span></div>
                </div>
                <div>
                  <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary, #6b7280)', textTransform: 'uppercase', fontWeight: 600 }}>Trạng thái</label>
                  <div>
                    <span
                      className={`status-pill ${getStatusBadgeClass(leaveDisplayStatus(detailModalRequest, todayVietnam))}`}
                      style={detailModalRequest.status === 'REJECTED' ? {
                        backgroundColor: 'var(--status-error-bg)',
                        color: 'var(--status-error)',
                        borderColor: 'var(--status-error-border)',
                        fontWeight: 700,
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '4px'
                      } : undefined}
                    >
                      {detailModalRequest.status === 'REJECTED' && <span style={{ fontWeight: 900 }}>{Icons.x}</span>}
                      {getStatusDisplayLabel(leaveDisplayStatus(detailModalRequest, todayVietnam), detailModalRequest)}
                    </span>
                  </div>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', marginBottom: '16px' }}>
                <div>
                  <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', textTransform: 'uppercase', fontWeight: 600 }}>
                    {isResignationRecord(detailModalRequest) ? 'Ngày chính thức thôi việc' : 'Thời gian nghỉ'}
                  </label>
                  <div className="table-cell-mono font-bold">
                    {detailModalRequest.start_date === detailModalRequest.end_date || !detailModalRequest.end_date
                      ? formatDate(detailModalRequest.start_date)
                      : `${formatDate(detailModalRequest.start_date)} → ${formatDate(detailModalRequest.end_date)}`}
                  </div>
                </div>
                <div>
                  <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', textTransform: 'uppercase', fontWeight: 600 }}>Tổng số ngày</label>
                  <div style={{ fontWeight: 700, fontSize: '1rem', color: 'var(--text-primary)' }}>
                    {detailModalRequest.total_days === 0 && isResignationRecord(detailModalRequest)
                      ? 'Chấm dứt HĐLĐ'
                      : `${detailModalRequest.total_days} ngày`}
                  </div>
                  {(() => {
                    const detailBreakdown = getCrossMonthBreakdown(detailModalRequest.start_date, detailModalRequest.end_date)
                    if (detailBreakdown.length <= 1) return null
                    return (
                      <div style={{ fontSize: '0.78rem', color: 'var(--color-primary, #2563eb)', marginTop: '3px' }}>
                        Phân bổ kỳ lương: {detailBreakdown.map(b => `${b.days} ngày trong ${b.label}`).join(' · ')}
                      </div>
                    )
                  })()}
                </div>
              </div>

              <div style={{ marginBottom: '16px' }}>
                <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', textTransform: 'uppercase', fontWeight: 600 }}>Lý do xin nghỉ</label>
                <div style={{ backgroundColor: 'var(--surface-subtle)', border: '1px solid var(--border-default)', padding: '10px 12px', borderRadius: 'var(--radius-sm)', marginTop: '4px', color: 'var(--text-primary)' }}>
                  {detailModalRequest.reason || 'Không có ghi chú'}
                </div>
              </div>

              {detailModalRequest.attachment_url && (() => {
                const { cloudinaryUrls, driveUrl } = parseAttachmentUrls(detailModalRequest.attachment_url)
                if (cloudinaryUrls.length === 0 && !driveUrl) return null

                return (
                  <div style={{ marginBottom: '16px' }}>
                    <label style={{ fontSize: '0.75rem', color: 'var(--text-secondary)', textTransform: 'uppercase', fontWeight: 600, display: 'block', marginBottom: '8px' }}>
                      Tài liệu / Tệp minh chứng đính kèm ({cloudinaryUrls.length + (driveUrl ? 1 : 0)})
                    </label>

                    <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                      {/* Danh sách tệp minh chứng Cloudinary */}
                      {cloudinaryUrls.map((url, idx) => {
                        const isPdf = /\.pdf($|\?)/i.test(url)
                        const displayUrl = getCloudinaryDisplayUrl(url)
                        return (
                          <div
                            key={idx}
                            style={{
                              backgroundColor: 'var(--surface-subtle)',
                              border: '1px solid var(--border-default)',
                              borderRadius: 'var(--radius-sm)',
                              padding: '10px 14px',
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
                              <span style={{ fontSize: '0.82rem', fontWeight: 600, color: 'var(--text-primary)' }}>
                                {isPdf ? `📄 Tài liệu PDF ${cloudinaryUrls.length > 1 ? `#${idx + 1}` : ''}` : `🖼️ Ảnh minh chứng ${cloudinaryUrls.length > 1 ? `#${idx + 1}` : ''}`}
                              </span>
                              <span style={{ fontSize: '0.72rem', backgroundColor: 'var(--status-success-bg)', color: 'var(--status-success)', border: '1px solid var(--status-success-border)', padding: '1px 8px', borderRadius: 'var(--radius-xs)', fontWeight: 500 }}>
                                ✓ Cloudinary Verified
                              </span>
                            </div>

                            <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
                              {/* Thumbnail preview có thể bấm để mở tệp nguyên bản */}
                              <a
                                href={url}
                                target="_blank"
                                rel="noopener noreferrer"
                                title="Bấm để mở tệp nguyên bản"
                                style={{
                                  display: 'block',
                                  borderRadius: 'var(--radius-xs)',
                                  overflow: 'hidden',
                                  border: '1px solid var(--border-default)',
                                  flexShrink: 0,
                                  backgroundColor: 'var(--surface-card)',
                                  cursor: 'pointer',
                                  width: '56px',
                                  height: '56px',
                                }}
                              >
                                <img
                                  src={getCloudinaryDisplayUrl(url)}
                                  alt={`Minh chứng #${idx + 1}`}
                                  style={{
                                    width: '56px',
                                    height: '56px',
                                    objectFit: 'cover',
                                    display: 'block',
                                    transition: 'transform 0.2s',
                                  }}
                                  onMouseEnter={(e) => (e.currentTarget.style.transform = 'scale(1.08)')}
                                  onMouseLeave={(e) => (e.currentTarget.style.transform = 'scale(1)')}
                                />
                              </a>

                              <div style={{ flex: 1, minWidth: 0 }}>
                                <div style={{ fontSize: '0.84rem', fontWeight: 600, color: 'var(--text-primary)', marginBottom: '2px' }}>
                                  {isPdf ? 'Tài liệu PDF nguyên bản' : 'Ảnh chụp chứng từ'}
                                </div>
                                <div
                                  style={{
                                    fontSize: '0.74rem',
                                    color: 'var(--text-secondary)',
                                    overflow: 'hidden',
                                    textOverflow: 'ellipsis',
                                    whiteSpace: 'nowrap',
                                  }}
                                  title={url}
                                >
                                  {url}
                                </div>
                              </div>

                              {/* Biểu tượng kính lúp */}
                              <a
                                href={url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="btn btn-secondary btn-icon"
                                title="Mở tệp nguyên bản kích thước đầy đủ"
                                style={{
                                  width: '36px',
                                  height: '36px',
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  justifyContent: 'center',
                                  borderRadius: 'var(--radius-sm)',
                                  color: 'var(--text-primary)',
                                  backgroundColor: 'var(--surface-card)',
                                  border: '1px solid var(--border-default)',
                                  flexShrink: 0,
                                  textDecoration: 'none',
                                }}
                              >
                                {Icons.search}
                              </a>
                            </div>
                          </div>
                        )
                      })}

                      {/* Đường dẫn Google Drive / OneDrive ngoài nếu có */}
                      {driveUrl && (
                        <div style={{
                          backgroundColor: 'var(--surface-subtle)',
                          border: '1px solid var(--border-default)',
                          borderRadius: 'var(--radius-sm)',
                          padding: '10px 14px',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: '12px',
                        }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0 }}>
                            <div style={{ width: '38px', height: '38px', borderRadius: 'var(--radius-sm)', backgroundColor: 'var(--surface-card)', border: '1px solid var(--border-default)', color: 'var(--text-primary)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: '1.2rem', flexShrink: 0 }}>
                              🔗
                            </div>
                            <div style={{ minWidth: 0 }}>
                              <div style={{ fontSize: '0.84rem', fontWeight: 600, color: 'var(--text-primary)' }}>
                                Đường dẫn Drive / tài liệu ngoài
                              </div>
                              <div style={{ fontSize: '0.74rem', color: 'var(--text-secondary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={driveUrl}>
                                {driveUrl}
                              </div>
                            </div>
                          </div>
                          <a
                            href={driveUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="btn btn-secondary btn-icon"
                            title="Mở liên kết Drive / tài liệu ngoài"
                            style={{
                              width: '36px',
                              height: '36px',
                              display: 'inline-flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              borderRadius: 'var(--radius-sm)',
                              color: 'var(--text-primary)',
                              backgroundColor: 'var(--surface-card)',
                              border: '1px solid var(--border-default)',
                              flexShrink: 0,
                              textDecoration: 'none',
                            }}
                          >
                            {Icons.search}
                          </a>
                        </div>
                      )}
                    </div>
                  </div>
                )
              })()}

              {/* Approval Timeline */}
              <div style={{ borderTop: '1px solid var(--border-default)', paddingTop: '16px', marginTop: '16px' }}>
                <label style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', textTransform: 'uppercase', fontWeight: 700, display: 'block', marginBottom: '12px' }}>
                  Dòng thời gian phê duyệt & Lịch sử xử lý
                </label>

                {/* Bước 1: Gửi đơn */}
                <div style={{ display: 'flex', gap: '12px', marginBottom: '12px' }}>
                  <div style={{
                    width: '24px',
                    height: '24px',
                    borderRadius: '50%',
                    backgroundColor: 'var(--status-success-bg)',
                    color: 'var(--status-success)',
                    border: '1px solid var(--status-success-border)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontSize: '0.75rem',
                    fontWeight: 700
                  }}>
                    1
                  </div>
                  <div>
                    <div style={{ fontWeight: 600, fontSize: '0.9rem' }}>
                      {isResignationRecord(detailModalRequest) ? 'Tiếp nhận hồ sơ nhân sự thôi việc' : 'Nhân viên gửi đơn'}
                    </div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>
                      {formatDate(detailModalRequest.created_at || detailModalRequest.resignation_date || detailModalRequest.start_date)}
                    </div>
                  </div>
                </div>

                {/* Bước 2: Cửa hàng trưởng duyệt */}
                {(() => {
                  const isResignation = isResignationRecord(detailModalRequest)
                  const isDetailApplicantHrOrAdmin = Boolean(
                    detailModalRequest.is_hr_or_admin_request ?? (
                      detailModalRequest.position_name === 'Trưởng phòng Nhân sự' ||
                      detailModalRequest.position_name === 'Quản trị viên' ||
                      detailModalRequest.position_name === 'Giám đốc'
                    )
                  )
                  const isDetailApplicantCht = Boolean(
                    detailModalRequest.is_store_manager_request ||
                    detailModalRequest.position_name === 'Cửa hàng trưởng' ||
                    !detailModalRequest.store_id
                  )
                  const isHrApproved = detailModalRequest.status === 'HR_APPROVED' || Boolean(detailModalRequest.hr_approved_at || detailModalRequest.director_approved_at)

                  // Bước 2 không áp dụng khi:
                  // 1. Hồ sơ thôi việc
                  // 2. Đơn của Trưởng phòng NS / Quản trị viên (chuyển thẳng Giám đốc duyệt)
                  // 3. Nhân viên nộp là CHT hoặc Khối Trụ sở văn phòng (chuyển thẳng HR duyệt)
                  // 4. HR/Giám đốc đã duyệt Cấp 2 mà CHT chưa duyệt (Duyệt thẳng)
                  // 5. Cấp trên đã trực tiếp từ chối đơn khi CHT chưa xử lý
                  const isStoreStepNotApplicable = Boolean(
                    isResignation ||
                    isDetailApplicantHrOrAdmin ||
                    isDetailApplicantCht ||
                    (isHrApproved && !detailModalRequest.store_approved_at) ||
                    (detailModalRequest.status === 'REJECTED' && !detailModalRequest.store_approved_at && (detailModalRequest.rejected_by_role === 'Phòng Nhân sự' || detailModalRequest.rejected_by_role === 'Ban Giám đốc / Admin'))
                  )

                  const isStoreRejected = Boolean(
                    !isStoreStepNotApplicable &&
                    detailModalRequest.status === 'REJECTED' &&
                    (detailModalRequest.rejected_by_role === 'Cửa hàng trưởng' ||
                      (!detailModalRequest.store_approved_at && !detailModalRequest.hr_approved_at && !detailModalRequest.director_approved_at && detailModalRequest.rejected_by_role !== 'Phòng Nhân sự'))
                  )

                  return (
                    <div style={{ display: 'flex', gap: '12px', marginBottom: '12px' }}>
                      <div style={{
                        width: '24px',
                        height: '24px',
                        borderRadius: '50%',
                        backgroundColor: isStoreStepNotApplicable
                          ? 'var(--surface-subtle)'
                          : isStoreRejected
                            ? 'var(--status-error-bg)'
                            : detailModalRequest.store_approved_at
                              ? 'var(--status-success-bg)'
                              : 'var(--status-warning-bg)',
                        color: isStoreStepNotApplicable
                          ? 'var(--text-muted)'
                          : isStoreRejected
                            ? 'var(--status-error)'
                            : detailModalRequest.store_approved_at
                              ? 'var(--status-success)'
                              : 'var(--status-warning)',
                        border: `1px solid ${
                          isStoreStepNotApplicable
                            ? 'var(--border-default)'
                            : isStoreRejected
                              ? 'var(--status-error-border)'
                              : detailModalRequest.store_approved_at
                                ? 'var(--status-success-border)'
                                : 'var(--status-warning-border)'
                        }`,
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        fontSize: '0.75rem',
                        fontWeight: 700
                      }}>
                        {isStoreStepNotApplicable ? '—' : isStoreRejected ? '✕' : detailModalRequest.store_approved_at ? '✓' : '2'}
                      </div>
                      <div style={{ flex: 1 }}>
                        <div style={{ fontWeight: 600, fontSize: '0.9rem', color: isStoreStepNotApplicable ? 'var(--text-muted)' : undefined }}>
                          {isStoreRejected ? (
                            <span style={{ color: 'var(--status-error)' }}>Cửa hàng trưởng: Đã từ chối (Cấp 1)</span>
                          ) : (
                            'Cửa hàng trưởng duyệt sơ bộ (Cấp 1)'
                          )}
                        </div>
                        {isStoreStepNotApplicable ? (
                          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginTop: '3px' }}>
                            <span style={{
                              fontSize: '0.75rem',
                              fontWeight: 600,
                              backgroundColor: 'var(--surface-subtle)',
                              color: 'var(--text-secondary)',
                              padding: '1px 8px',
                              borderRadius: 'var(--radius-xs)',
                              border: '1px solid var(--border-default)'
                            }}>
                              Không áp dụng
                            </span>
                            <span style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>
                              {isResignation
                                ? '(Hồ sơ thôi việc do Phòng Nhân sự / Ban Giám đốc quản lý trực tiếp)'
                                : isDetailApplicantHrOrAdmin
                                  ? '(Đơn Trưởng phòng NS / Quản trị viên, chuyển thẳng Giám đốc duyệt)'
                                  : isDetailApplicantCht
                                    ? '(Đơn CHT / Khối văn phòng, chuyển thẳng HR duyệt)'
                                    : isHrApproved
                                      ? '(Phòng Nhân sự đã trực tiếp duyệt thẳng Cấp 2, bỏ qua bước CHT)'
                                      : '(Phòng Nhân sự đã trực tiếp xử lý từ chối)'}
                            </span>
                          </div>
                        ) : isStoreRejected ? (
                          <div style={{ fontSize: '0.8rem', color: 'var(--status-error)' }}>
                            Người từ chối: {detailModalRequest.rejected_by_name || 'Cửa hàng trưởng'} ({formatDate(detailModalRequest.rejected_at)})
                          </div>
                        ) : detailModalRequest.store_approved_at ? (
                          <>
                            <div style={{ fontSize: '0.8rem', color: 'var(--status-success)' }}>
                              Người duyệt: {detailModalRequest.store_manager_name || 'Cửa hàng trưởng'} ({formatDate(detailModalRequest.store_approved_at)})
                            </div>
                            {detailModalRequest.store_manager_note && (
                              <div style={{ fontSize: '0.75rem', fontStyle: 'italic', color: 'var(--text-secondary)' }}>&ldquo;{detailModalRequest.store_manager_note}&rdquo;</div>
                            )}
                          </>
                        ) : (
                          <div style={{ fontSize: '0.75rem', color: 'var(--status-warning)' }}>
                            Đang chờ Cửa hàng trưởng xem xét duyệt (hoặc HR có thể duyệt thẳng)...
                          </div>
                        )}
                      </div>
                    </div>
                  )
                })()}

                {/* Bước 3: HR hoặc Giám đốc duyệt */}
                {(() => {
                  const isResignation = isResignationRecord(detailModalRequest)
                  const isDetailApplicantHrOrAdmin = Boolean(
                    detailModalRequest.is_hr_or_admin_request ?? (
                      detailModalRequest.position_name === 'Trưởng phòng Nhân sự' ||
                      detailModalRequest.position_name === 'Quản trị viên' ||
                      detailModalRequest.position_name === 'Giám đốc'
                    )
                  )
                  const isStoreRejected = Boolean(
                    detailModalRequest.status === 'REJECTED' &&
                    (detailModalRequest.rejected_by_role === 'Cửa hàng trưởng' ||
                      (!detailModalRequest.store_approved_at && !detailModalRequest.hr_approved_at && !detailModalRequest.director_approved_at && detailModalRequest.rejected_by_role !== 'Phòng Nhân sự'))
                  )
                  const isFinalStepNotApplicable = isStoreRejected

                  const wasApprovedBeforeReject = detailModalRequest.status === 'REJECTED' && Boolean(detailModalRequest.hr_approved_at || detailModalRequest.director_approved_at)
                  const isRejectedByHigher = !isFinalStepNotApplicable && detailModalRequest.status === 'REJECTED' && (
                    detailModalRequest.rejected_by_role === 'Phòng Nhân sự' ||
                    detailModalRequest.rejected_by_role === 'Ban Giám đốc / Admin' ||
                    Boolean(detailModalRequest.rejected_by_name)
                  )
                  const isApproved = detailModalRequest.status === 'HR_APPROVED' || Boolean(detailModalRequest.hr_approved_at || detailModalRequest.director_approved_at)

                  return (
                    <div style={{ display: 'flex', gap: '12px', marginBottom: '12px' }}>
                      <div style={{
                        width: '24px',
                        height: '24px',
                        borderRadius: '50%',
                        backgroundColor: isFinalStepNotApplicable
                          ? 'var(--surface-subtle)'
                          : wasApprovedBeforeReject || isRejectedByHigher
                            ? 'var(--status-error-bg)'
                            : isApproved
                              ? 'var(--status-success-bg)'
                              : isDetailApplicantHrOrAdmin
                                ? 'var(--role-director-bg)'
                                : 'var(--status-info-bg)',
                        color: isFinalStepNotApplicable
                          ? 'var(--text-muted)'
                          : (wasApprovedBeforeReject || isRejectedByHigher)
                            ? 'var(--status-error)'
                            : isApproved
                              ? 'var(--status-success)'
                              : isDetailApplicantHrOrAdmin
                                ? 'var(--role-director-text)'
                                : 'var(--status-info)',
                        border: `1px solid ${
                          isFinalStepNotApplicable
                            ? 'var(--border-default)'
                            : (wasApprovedBeforeReject || isRejectedByHigher)
                              ? 'var(--status-error-border)'
                              : isApproved
                                ? 'var(--status-success-border)'
                                : isDetailApplicantHrOrAdmin
                                  ? 'var(--role-director-border)'
                                  : 'var(--status-info-border)'
                        }`,
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        fontSize: '0.75rem',
                        fontWeight: 700
                      }}>
                        {isFinalStepNotApplicable ? '—' : (wasApprovedBeforeReject || isRejectedByHigher) ? '✕' : isApproved ? '✓' : isDetailApplicantHrOrAdmin ? '2' : '3'}
                      </div>
                      <div style={{ flex: 1 }}>
                        <div style={{ fontWeight: 600, fontSize: '0.9rem', color: isFinalStepNotApplicable ? 'var(--text-muted)' : undefined }}>
                          {wasApprovedBeforeReject ? (
                            <span style={{ color: 'var(--status-error)' }}>
                              {isDetailApplicantHrOrAdmin ? 'Giám đốc: Đã Hủy Phê Duyệt & Từ Chối' : 'Phòng Nhân sự: Đã Hủy Phê Duyệt & Từ Chối'}
                            </span>
                          ) : isRejectedByHigher ? (
                            <span style={{ color: 'var(--status-error)' }}>
                              {isDetailApplicantHrOrAdmin ? 'Giám đốc: Đã từ chối' : 'Phòng Nhân sự: Đã từ chối (Cấp 2)'}
                            </span>
                          ) : isDetailApplicantHrOrAdmin ? (
                            <span style={{ color: isApproved ? 'var(--status-success)' : 'var(--role-director-text)' }}>
                              Giám đốc phê duyệt chính thức
                            </span>
                          ) : isResignation ? (
                            'Phòng Nhân sự phê duyệt quyết định thôi việc'
                          ) : (
                            'Phòng Nhân sự phê duyệt chính thức (Cấp 2)'
                          )}
                        </div>
                        {isFinalStepNotApplicable ? (
                          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginTop: '3px' }}>
                            <span style={{
                              fontSize: '0.75rem',
                              fontWeight: 600,
                              backgroundColor: 'var(--surface-subtle)',
                              color: 'var(--text-secondary)',
                              padding: '1px 8px',
                              borderRadius: 'var(--radius-xs)',
                              border: '1px solid var(--border-default)'
                            }}>
                              Không áp dụng
                            </span>
                            <span style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>
                              (Đơn đã dừng do Cửa hàng trưởng từ chối ở Cấp 1)
                            </span>
                          </div>
                        ) : wasApprovedBeforeReject ? (
                          <div style={{ fontSize: '0.8rem', color: 'var(--status-error)' }}>
                            <div>Người hủy & từ chối: {detailModalRequest.rejected_by_name || (isDetailApplicantHrOrAdmin ? 'Ban Giám đốc' : 'Phòng Nhân sự')} ({formatDate(detailModalRequest.rejected_at)})</div>
                            <div style={{ color: 'var(--text-secondary)', fontSize: '0.75rem', textDecoration: 'line-through' }}>
                              Từng được duyệt bởi: {detailModalRequest.director_approver_name || detailModalRequest.hr_approver_name || (isDetailApplicantHrOrAdmin ? 'Ban Giám đốc' : 'Phòng Nhân sự')} ({formatDate(detailModalRequest.director_approved_at || detailModalRequest.hr_approved_at)})
                            </div>
                          </div>
                        ) : isRejectedByHigher ? (
                          <div style={{ fontSize: '0.8rem', color: 'var(--status-error)' }}>
                            Người từ chối: {detailModalRequest.rejected_by_name || (isDetailApplicantHrOrAdmin ? 'Ban Giám đốc' : 'Phòng Nhân sự')} ({formatDate(detailModalRequest.rejected_at)})
                          </div>
                        ) : isApproved ? (
                          <div style={{ fontSize: '0.8rem', color: 'var(--status-success)' }}>
                            Người duyệt: {detailModalRequest.director_approver_name || detailModalRequest.hr_approver_name || (isDetailApplicantHrOrAdmin ? 'Giám đốc' : 'Trưởng phòng Nhân sự')}
                            {(detailModalRequest.director_approved_at || detailModalRequest.hr_approved_at) ? ` (${formatDate(detailModalRequest.director_approved_at || detailModalRequest.hr_approved_at)})` : ''}
                          </div>
                        ) : isDetailApplicantHrOrAdmin ? (
                          <div style={{ fontSize: '0.75rem', color: 'var(--role-director-text)', fontWeight: 500 }}>
                            Đang chờ Giám đốc xem xét phê duyệt (theo nguyên tắc No Self-Approval)...
                          </div>
                        ) : (
                          <div style={{ fontSize: '0.75rem', color: 'var(--status-info)' }}>
                            {detailModalRequest.status === 'STORE_APPROVED'
                              ? 'Đang chờ Phòng Nhân sự phê duyệt chính thức...'
                              : 'Chờ CHT duyệt Cấp 1 (hoặc HR có thể duyệt thẳng bất cứ lúc nào)...'}
                          </div>
                        )}
                      </div>
                    </div>
                  )
                })()}
              </div>

              {/* Modal Footer with quick approval and reject buttons */}
              {(() => {
                const isModalOwner = detailModalRequest.employee_id === user?.employee_id
                const isModalApplicantHrOrAdmin = Boolean(
                  detailModalRequest.is_hr_or_admin_request ?? (
                    detailModalRequest.position_name === 'Trưởng phòng Nhân sự' ||
                    detailModalRequest.position_name === 'Quản trị viên' ||
                    detailModalRequest.position_name === 'Giám đốc'
                  )
                )
                const isModalApplicantStoreManager = Boolean(detailModalRequest.is_store_manager_request || detailModalRequest.position_name === 'Cửa hàng trưởng')
                const canModalDirectorApprove = isDirector && !isModalOwner && detailModalRequest.status === 'PENDING' && isModalApplicantHrOrAdmin
                const canModalHrApprove = isHrManager && !isModalApplicantHrOrAdmin && !isModalOwner && (
                  detailModalRequest.status === 'STORE_APPROVED' || detailModalRequest.status === 'PENDING'
                )
                const canModalStoreApprove = isStoreManager && detailModalRequest.status === 'PENDING' && !isModalOwner && !isModalApplicantStoreManager && !isModalApplicantHrOrAdmin

                const now = new Date()
                const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
                const leaveEndDate = detailModalRequest.end_date || detailModalRequest.resignation_date || detailModalRequest.start_date || ''
                const isModalLeavePassed = Boolean(leaveEndDate && leaveEndDate < todayStr)

                const canModalReject = !isModalLeavePassed && !isModalOwner && (
                  isModalApplicantHrOrAdmin
                    ? (isDirector && detailModalRequest.status === 'PENDING')
                    : (
                        (isStoreManager && !isModalApplicantStoreManager && detailModalRequest.status === 'PENDING') ||
                        (isHrManager && (detailModalRequest.status === 'PENDING' || detailModalRequest.status === 'STORE_APPROVED'))
                      )
                )

                return (
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '20px', flexWrap: 'wrap', gap: '10px' }}>
                    <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => setPrintModalRequest(detailModalRequest)}
                        style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}
                      >
                        {Icons.printer}
                        <span>In đơn nghỉ phép (A4)</span>
                      </button>
                    </div>

                    <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
                      {canModalDirectorApprove && (
                        <button
                          type="button"
                          className="btn btn-director"
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '6px',
                            fontWeight: 600,
                            padding: '8px 16px',
                          }}
                          onClick={() => {
                            const req = detailModalRequest
                            setDetailModalRequest(null)
                            setHrApproveModalRequest(req)
                          }}
                        >
                          {Icons.check} Phê duyệt (Giám đốc)
                        </button>
                      )}

                      {canModalHrApprove && (
                        <button
                          type="button"
                          className="btn btn-primary"
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '6px',
                            fontWeight: 600,
                            padding: '8px 16px',
                          }}
                          onClick={() => {
                            const req = detailModalRequest
                            setDetailModalRequest(null)
                            setHrApproveModalRequest(req)
                          }}
                        >
                          {Icons.check} Phê duyệt (HR)
                        </button>
                      )}

                      {canModalStoreApprove && (
                        <button
                          type="button"
                          className="btn btn-primary"
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '6px',
                            fontWeight: 600,
                            padding: '8px 16px',
                          }}
                          onClick={() => {
                            const req = detailModalRequest
                            setDetailModalRequest(null)
                            setStoreApproveModalRequest(req)
                          }}
                        >
                          {Icons.check} Duyệt Cấp 1 (CHT)
                        </button>
                      )}

                      {canModalReject && (
                        <button
                          type="button"
                          className="btn btn-danger"
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '6px',
                            fontWeight: 600,
                            padding: '8px 16px',
                          }}
                          onClick={() => {
                            const req = detailModalRequest
                            setDetailModalRequest(null)
                            setRejectModalRequest(req)
                          }}
                        >
                          ✕ Từ chối đơn
                        </button>
                      )}

                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => setDetailModalRequest(null)}
                      >
                        Đóng
                      </button>
                    </div>
                  </div>
                )
              })()}
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: DANH SÁCH TẤT CẢ NHÂN SỰ NGHỈ TRONG NGÀY */}
      {/* ========================================================================= */}
      {selectedDayLeavesModal && (
        <div
          className="modal-overlay"
          onClick={() => setSelectedDayLeavesModal(null)}
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0,0,0,0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '16px',
            backdropFilter: 'blur(2px)',
          }}
        >
          <div
            className="card"
            onClick={(e) => e.stopPropagation()}
            style={{
              width: '100%',
              maxWidth: '680px',
              maxHeight: '90vh',
              display: 'flex',
              flexDirection: 'column',
              boxShadow: 'var(--shadow-lg, 0 20px 25px -5px rgba(0,0,0,0.2))',
              borderRadius: 'var(--radius-lg, 12px)',
              overflow: 'hidden',
              animation: 'modalSlideIn 0.2s ease',
            }}
          >
            {/* Modal Header */}
            <div
              className="card-header"
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                padding: '16px 20px',
                borderBottom: '1px solid var(--border-default)',
                backgroundColor: 'var(--surface-subtle)',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <span
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    width: '38px',
                    height: '38px',
                    borderRadius: '8px',
                    backgroundColor: 'var(--status-info-bg)',
                    color: 'var(--action-primary)',
                  }}
                >
                  {Icons.calendar}
                </span>
                <div>
                  <h3 style={{ margin: 0, fontSize: '1.1rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                    Nhân Sự Nghỉ Phép Ngày {formatDate(selectedDayLeavesModal.dateStr)}
                  </h3>
                  <p style={{ margin: '2px 0 0 0', fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
                    Tổng cộng {selectedDayLeavesModal.leaves.length} nhân sự vắng mặt theo lịch đã duyệt
                  </p>
                </div>
              </div>

              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setSelectedDayLeavesModal(null)}
                style={{ padding: '6px', borderRadius: '50%', width: '32px', height: '32px', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
              >
                {Icons.close}
              </button>
            </div>

            {/* Modal Body */}
            <div
              className="card-body"
              style={{
                padding: '16px 20px',
                overflowY: 'auto',
                display: 'flex',
                flexDirection: 'column',
                gap: '12px',
                maxHeight: 'calc(90vh - 140px)',
              }}
            >
              {selectedDayLeavesModal.leaves.map((lv) => (
                <div
                  key={'day-modal-lv-' + lv.request_id}
                  style={{
                    border: '1px solid var(--border-default)',
                    borderRadius: 'var(--radius-md)',
                    padding: '14px',
                    backgroundColor: 'var(--surface-card)',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: '12px',
                    flexWrap: 'wrap',
                    transition: 'border-color 0.15s ease',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '12px', minWidth: '240px', flex: 1 }}>
                    <div
                      style={{
                        width: '40px',
                        height: '40px',
                        borderRadius: '50%',
                        backgroundColor: 'var(--surface-subtle)',
                        border: '1px solid var(--border-default)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        fontWeight: 700,
                        fontSize: '14px',
                        color: 'var(--action-primary)',
                        flexShrink: 0,
                      }}
                    >
                      {lv.employee_name?.split(' ').slice(-1)[0]?.charAt(0) || 'NV'}
                    </div>
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                        <span style={{ fontWeight: 700, fontSize: '0.95rem', color: 'var(--text-primary)' }}>
                          {lv.employee_name}
                        </span>
                        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
                          ({lv.employee_code})
                        </span>
                        <span style={{ fontWeight: 600, color: 'var(--text-primary)', fontSize: '11px' }}>
                          {lv.leave_type_name}
                        </span>
                      </div>
                      <div style={{ fontSize: '0.8rem', color: 'var(--text-secondary)', marginTop: '2px' }}>
                        {lv.store_name || lv.department_name || 'TechZone'} {lv.position_name ? `• ${lv.position_name}` : ''}
                      </div>
                      <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: '2px' }}>
                        Thời gian nghỉ: <strong style={{ color: 'var(--text-primary)' }}>{formatDate(lv.start_date)}</strong> &rarr; <strong style={{ color: 'var(--text-primary)' }}>{formatDate(lv.end_date)}</strong> ({lv.total_days} ngày)
                      </div>
                      {lv.reason && (
                        <div style={{ fontSize: '0.78rem', color: 'var(--text-secondary)', fontStyle: 'italic', marginTop: '4px' }}>
                          &ldquo;{lv.reason}&rdquo;
                        </div>
                      )}
                    </div>
                  </div>

                  <div style={{ display: 'flex', gap: '8px', flexShrink: 0 }}>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ gap: '6px', fontSize: '12px' }}
                      onClick={() => {
                        setSelectedDayLeavesModal(null)
                        handleOpenDetailModal(lv)
                      }}
                    >
                      {Icons.eye} Chi tiết đơn
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Modal Footer */}
            <div
              className="card-footer"
              style={{
                display: 'flex',
                justifyContent: 'flex-end',
                padding: '12px 20px',
                borderTop: '1px solid var(--border-default)',
                backgroundColor: 'var(--surface-subtle)',
              }}
            >
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setSelectedDayLeavesModal(null)}
              >
                Đóng
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: PRINTABLE LEAVE REQUEST POPUP OVERLAY (PDF / A4)                   */}
      {/* ========================================================================= */}
      {printModalRequest && (() => {
        const isRejected = printModalRequest.status === 'REJECTED'
        const finalApprovedAt = printModalRequest.director_approved_at || printModalRequest.hr_approved_at
        const finalApproverName = printModalRequest.director_approver_name || printModalRequest.hr_approver_name
        const wasHrApprovedBeforeReject = isRejected && Boolean(finalApprovedAt)
        const isHrApproved = printModalRequest.status === 'HR_APPROVED'
        const isStoreApproved = Boolean(printModalRequest.store_approved_at)
        const isResignation = isResignationRecord(printModalRequest)
        const matchedLeaveType = leaveTypes.find(t => t.leave_type_id === printModalRequest.leave_type_id)
        const isUnpaidLeave =
          printModalRequest.is_paid === false ||
          matchedLeaveType?.is_paid === false ||
          printModalRequest.leave_type_code === 'KHONG_LUONG' ||
          printModalRequest.leave_type_code === 'NGHI_KHONG_LUONG'

        const reqDate = new Date(printModalRequest.created_at || printModalRequest.start_date)
        const dayStr = String(isNaN(reqDate.getDate()) ? new Date().getDate() : reqDate.getDate()).padStart(2, '0')
        const monthStr = String(isNaN(reqDate.getMonth()) ? new Date().getMonth() + 1 : reqDate.getMonth() + 1).padStart(2, '0')
        const yearStr = isNaN(reqDate.getFullYear()) ? new Date().getFullYear() : reqDate.getFullYear()

        return createPortal(
          <div className="modal-overlay print-active-overlay" onClick={() => setPrintModalRequest(null)}>
            <div className="modal print-modal" onClick={(e) => e.stopPropagation()} style={{ maxWidth: '860px', padding: '0', maxHeight: '94vh' }}>
              {/* Modal Header (Hidden on print) */}
              <div className="modal-header no-print">
                <h2 className="modal-title" style={{ fontSize: '15px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <span style={{ color: '#2563eb' }}>{Icons.printer}</span>
                  <span>Bản In Đơn Nghỉ Phép (Khổ A4 Chuẩn Thể Thức Hành Chính)</span>
                </h2>
                <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                  <button className="btn btn-primary btn-sm" onClick={() => window.print()}>
                    {Icons.printer}
                    <span>In đơn (A4)</span>
                  </button>
                  <button
                    className="modal-close"
                    onClick={() => setPrintModalRequest(null)}
                    title="Đóng"
                  >
                    {Icons.close || Icons.x}
                  </button>
                </div>
              </div>

              {/* A4 Sheet Body */}
              <div className="payslip-modal-body" style={{ overflowY: 'auto', padding: '20px 16px', background: 'var(--surface-ground, #f1f5f9)' }}>
                <div className="leave-a4-container">
                  {/* 1. Header 2 Cột: Đơn vị chủ quản & Quốc hiệu chuẩn Thể thức Hành chính */}
                  <div className="leave-a4-national-header">
                    <div className="leave-hdr-org">
                      <div className="leave-org-name">{company.name}</div>
                      <div className="leave-org-sub">HỆ THỐNG PHÂN PHỐI & CHUỖI BÁN LẺ TOÀN QUỐC</div>
                      {printModalRequest.store_name && (
                        <div style={{ fontSize: '10.5px', color: '#1e3a8a', fontWeight: 600, marginTop: '1px' }}>
                          Đơn vị: {printModalRequest.store_name}
                        </div>
                      )}
                      <div className="leave-doc-number">
                        Số: <strong>#LR-{printModalRequest.request_id}</strong>/ĐXNP-TZ
                      </div>
                    </div>

                    <div className="leave-hdr-motto">
                      <div className="leave-motto-country">CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</div>
                      <div className="leave-motto-subtitle">Độc lập – Tự do – Hạnh phúc</div>
                      <div className="leave-motto-line"></div>
                      <div className="leave-doc-date">
                        TP. Hồ Chí Minh, ngày {dayStr} tháng {monthStr} năm {yearStr}
                      </div>
                    </div>
                  </div>

                  {/* 2. Tiêu đề đơn */}
                  <div className="leave-a4-title-section">
                    <div className="leave-doc-main-title">
                      {isResignation ? 'ĐƠN XIN THÔI VIỆC' : 'ĐƠN XIN NGHỈ PHÉP'}
                    </div>
                    <div className="leave-doc-legal-basis">
                      (Căn cứ Bộ luật Lao động số 45/2019/QH14 và Nội quy lao động Công ty TechZone)
                    </div>
                  </div>

                  {/* 3. Kính gửi */}
                  <div className="leave-kinh-gui-box">
                    <div>
                      <span className="leave-kinh-gui-title">Kính gửi:</span>
                      <span>- Ban Giám đốc {company.name};</span>
                    </div>
                    <div style={{ paddingLeft: '55px' }}>
                      <span>- Phòng Quản lý Nhân sự;</span>
                    </div>
                    <div style={{ paddingLeft: '55px' }}>
                      <span>- Quản lý trực tiếp / Cửa hàng trưởng phụ trách đơn vị.</span>
                    </div>
                  </div>

                  {/* Cảnh báo rõ ràng đối với đơn đã từng duyệt nhưng sau đó bị hủy duyệt / thu hồi */}
                  {wasHrApprovedBeforeReject && (
                    <div
                      style={{
                        backgroundColor: '#fef2f2',
                        border: '1.5px solid #f87171',
                        borderRadius: '4px',
                        padding: '6px 10px',
                        marginBottom: '8px',
                        fontSize: '11px',
                        lineHeight: 1.35,
                      }}
                    >
                      <div style={{ fontWeight: 800, color: '#dc2626', textTransform: 'uppercase', marginBottom: '2px', fontSize: '11px' }}>
                        ✕ LƯU Ý: ĐƠN NÀY ĐÃ BỊ HỦY PHÊ DUYỆT & TỪ CHỐI
                      </div>
                      <div style={{ color: '#991b1b' }}>
                        Đơn từng được phê duyệt ngày <strong>{formatDate(finalApprovedAt)}</strong>, sau đó đã bị hủy duyệt bởi{' '}
                        <strong>{printModalRequest.rejected_by_name || 'Phòng Nhân sự'}</strong>
                        {printModalRequest.rejected_at ? ` ngày ${formatDate(printModalRequest.rejected_at)}` : ''}.
                        {printModalRequest.rejection_reason && ` (Lý do: ${printModalRequest.rejection_reason})`}
                      </div>
                    </div>
                  )}

                  {/* 4. Phần I: Thông tin người làm đơn */}
                  <div className="leave-sec-title">I. THÔNG TIN NGƯỜI LÀM ĐƠN</div>
                  <div className="leave-info-grid">
                    <div>Họ và tên nhân sự: <strong style={{ textTransform: 'uppercase' }}>{printModalRequest.employee_name || ''}</strong></div>
                    <div>Mã số nhân viên: <strong>{printModalRequest.employee_code || (`NV-${printModalRequest.employee_id}`)}</strong></div>
                    <div>Chức danh / Vị trí: <strong>{printModalRequest.position_name || 'Nhân viên'}</strong></div>
                    <div>Đơn vị công tác: <strong>{printModalRequest.store_name || printModalRequest.department_name || 'Khối Văn phòng'}</strong></div>
                  </div>

                  {/* 5. Phần II: Chi tiết nghỉ phép & bàn giao */}
                  <div className="leave-sec-title">II. NỘI DUNG ĐỀ NGHỊ {isResignation ? 'THÔI VIỆC' : 'NGHỈ PHÉP'} & BÀN GIAO</div>
                  <table className="leave-admin-table">
                    <tbody>
                      <tr>
                        <td style={{ width: '28%', fontWeight: 700, background: '#f8fafc' }}>Hình thức / Loại nghỉ:</td>
                        <td style={{ width: '72%' }}>
                          <strong style={{ color: '#1e3a8a' }}>{printModalRequest.leave_type_name || 'Nghỉ phép'}</strong>
                          <span style={{ color: '#64748b', fontSize: '10.5px', marginLeft: '8px' }}>
                            ({isUnpaidLeave ? 'Nghỉ không hưởng lương' : 'Nghỉ hưởng nguyên lương theo chế độ'})
                          </span>
                        </td>
                      </tr>
                      <tr>
                        <td style={{ fontWeight: 700, background: '#f8fafc' }}>
                          {isResignation ? 'Ngày chính thức thôi việc:' : 'Thời gian đề xuất nghỉ:'}
                        </td>
                        <td>
                          {printModalRequest.start_date === printModalRequest.end_date || !printModalRequest.end_date ? (
                            <span>Ngày <strong>{formatDate(printModalRequest.start_date)}</strong></span>
                          ) : (
                            <span>
                              Từ ngày <strong>{formatDate(printModalRequest.start_date)}</strong> đến hết ngày <strong>{formatDate(printModalRequest.end_date)}</strong>
                            </span>
                          )}
                          <strong style={{ color: '#2563eb', marginLeft: '12px' }}>({printModalRequest.total_days} ngày)</strong>
                        </td>
                      </tr>
                      <tr>
                        <td style={{ fontWeight: 700, background: '#f8fafc' }}>Lý do xin nghỉ:</td>
                        <td>{printModalRequest.reason || 'Lý do giải quyết việc cá nhân'}</td>
                      </tr>
                      <tr>
                        <td style={{ fontWeight: 700, background: '#f8fafc' }}>Bàn giao & Chứng từ:</td>
                        <td style={{ color: '#334155' }}>
                          Đã hoàn tất bàn giao ca kíp làm việc, tài sản và nhiệm vụ chuyên môn trước khi nghỉ.
                          {printModalRequest.attachment_url && (
                            <span style={{ color: '#059669', fontWeight: 600, marginLeft: '6px' }}>
                              (✓ Đã đính kèm hồ sơ minh chứng hợp lệ trên hệ thống)
                            </span>
                          )}
                        </td>
                      </tr>
                    </tbody>
                  </table>

                  {/* 6. Phần III: Cam kết của người làm đơn */}
                  <div className="leave-sec-title">III. CAM KẾT CỦA NGƯỜI LÀM ĐƠN</div>
                  <p className="leave-commit-text" style={{ margin: '0 0 6px', fontSize: '11px', lineHeight: 1.35, textIndent: '20px' }}>
                    Tôi cam kết toàn bộ thông tin trình bày là chính xác, chấp hành nghiêm túc trách nhiệm bàn giao và có mặt làm việc trở lại đúng thời gian. Nếu vi phạm, tôi xin hoàn toàn chịu trách nhiệm theo Nội quy lao động của TechZone. Kính mong Ban Giám đốc và Quản lý cấp trên xem xét, tạo điều kiện phê duyệt. Tôi xin chân thành cảm ơn!
                  </p>

                  {/* 7. Phần IV: Ý kiến phê duyệt của cấp có thẩm quyền (Đồng nhất mẫu form khi chưa duyệt và đã duyệt) */}
                  <div className="leave-sec-title">IV. Ý KIẾN PHÊ DUYỆT CỦA CẤP CÓ THẨM QUYỀN</div>
                  <table className="leave-admin-table" style={{ marginBottom: '14px' }}>
                    <tbody>
                      {/* Cấp 1: CHT / Quản lý trực tiếp */}
                      <tr>
                        <td style={{ width: '28%', fontWeight: 700, background: '#f8fafc', verticalAlign: 'top', paddingTop: '8px' }}>
                          1. Quản lý trực tiếp / CHT:
                        </td>
                        <td style={{ width: '72%', padding: '8px 10px' }}>
                          <div>
                            {/* Dòng tick chọn: Đồng ý / Không đồng ý */}
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                              <div style={{ display: 'flex', gap: '32px', alignItems: 'center', fontSize: '11.5px' }}>
                                <span>
                                  <strong style={{ fontSize: '12px' }}>[{isStoreApproved ? ' ✓ ' : '\u00A0\u00A0\u00A0'}]</strong> Đồng ý
                                </span>
                                <span>
                                  <strong style={{ fontSize: '12px' }}>[{(!isStoreApproved && isRejected && !wasHrApprovedBeforeReject) ? ' ✓ ' : '\u00A0\u00A0\u00A0'}]</strong> Không đồng ý
                                </span>
                              </div>
                              {isStoreApproved && printModalRequest.store_approved_at && (
                                <div style={{ fontSize: '10.5px', color: '#64748b', fontStyle: 'italic' }}>
                                  Ngày: {formatDate(printModalRequest.store_approved_at)}
                                </div>
                              )}
                            </div>

                            {/* Xuống hàng: 2-3 dòng chấm chừa chỗ điền ý kiến */}
                            <div style={{ fontSize: '11px', color: '#1f2937' }}>
                              <div style={{ display: 'flex', alignItems: 'flex-end', minHeight: '19px' }}>
                                <span style={{ whiteSpace: 'nowrap', marginRight: '6px' }}>Ý kiến:</span>
                                <span style={{ flex: 1, borderBottom: '1px dotted #94a3b8', paddingBottom: '1px' }}>
                                  {isStoreApproved ? (printModalRequest.store_manager_note || 'Đồng ý phê duyệt, đã sắp xếp nhân sự trực thay thế.') : ''}
                                </span>
                              </div>
                              <div style={{ borderBottom: '1px dotted #94a3b8', height: '19px' }}></div>
                              <div style={{ borderBottom: '1px dotted #94a3b8', height: '19px' }}></div>
                            </div>
                          </div>
                        </td>
                      </tr>

                      {/* Cấp 2: Phòng Nhân sự / Ban Giám đốc */}
                      <tr>
                        <td style={{ fontWeight: 700, background: '#f8fafc', verticalAlign: 'top', paddingTop: '8px' }}>
                          2. Phòng Nhân sự / BGĐ:
                        </td>
                        <td style={{ padding: '8px 10px' }}>
                          <div>
                            {/* Dòng tick chọn: Đồng ý / Không đồng ý */}
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                              <div style={{ display: 'flex', gap: '32px', alignItems: 'center', fontSize: '11.5px' }}>
                                <span>
                                  <strong style={{ fontSize: '12px' }}>[{isHrApproved ? ' ✓ ' : '\u00A0\u00A0\u00A0'}]</strong> Đồng ý
                                </span>
                                <span>
                                  <strong style={{ fontSize: '12px' }}>[{(isRejected || wasHrApprovedBeforeReject) ? ' ✓ ' : '\u00A0\u00A0\u00A0'}]</strong> Không đồng ý
                                </span>
                              </div>
                              {((isHrApproved && finalApprovedAt) || ((isRejected || wasHrApprovedBeforeReject) && printModalRequest.rejected_at)) && (
                                <div style={{ fontSize: '10.5px', color: '#64748b', fontStyle: 'italic' }}>
                                  Ngày: {formatDate(isHrApproved ? finalApprovedAt : printModalRequest.rejected_at)}
                                </div>
                              )}
                            </div>

                            {/* Xuống hàng: 2-3 dòng chấm chừa chỗ điền ý kiến */}
                            <div style={{ fontSize: '11px', color: '#1f2937' }}>
                              <div style={{ display: 'flex', alignItems: 'flex-end', minHeight: '19px' }}>
                                <span style={{ whiteSpace: 'nowrap', marginRight: '6px' }}>Ý kiến:</span>
                                <span style={{ flex: 1, borderBottom: '1px dotted #94a3b8', paddingBottom: '1px' }}>
                                  {wasHrApprovedBeforeReject
                                    ? `Đã hủy duyệt: ${printModalRequest.rejection_reason || 'Thu hồi phê duyệt'}`
                                    : isRejected
                                      ? `Không chấp thuận: ${printModalRequest.rejection_reason || 'Từ chối đơn'}`
                                      : isHrApproved
                                        ? 'Đã đối soát ngày công và phép năm. Chấp thuận giải quyết chế độ nghỉ theo quy định.'
                                        : ''}
                                </span>
                              </div>
                              <div style={{ borderBottom: '1px dotted #94a3b8', height: '19px' }}></div>
                              <div style={{ borderBottom: '1px dotted #94a3b8', height: '19px' }}></div>
                            </div>
                          </div>
                        </td>
                      </tr>
                    </tbody>
                  </table>

                  {/* 8. Phần V: Chữ ký xác nhận các bên (Tách riêng biệt, khoảng trắng để ký tay & đóng dấu) */}
                  <div className="leave-sec-title">V. CHỮ KÝ XÁC NHẬN CÁC BÊN</div>
                  <div className="leave-3col-signatures" style={{ marginTop: '10px' }}>
                    {/* Cột 1: Người làm đơn */}
                    <div>
                      <div className="leave-sign-col-title">NGƯỜI LÀM ĐƠN</div>
                      <div className="leave-sign-col-sub">(Ký, ghi rõ họ tên)</div>
                      <div className="leave-sign-space" style={{ height: '60px' }}></div>
                      <div className="leave-sign-name" style={{ textTransform: 'uppercase' }}>
                        {printModalRequest.employee_name || ''}
                      </div>
                    </div>

                    {/* Cột 2: Cửa hàng trưởng / QLTT */}
                    <div>
                      <div className="leave-sign-col-title">CỬA HÀNG TRƯỞNG / QLTT</div>
                      <div className="leave-sign-col-sub">(Ký, ghi rõ họ tên)</div>
                      <div className="leave-sign-space" style={{ height: '60px' }}></div>
                      <div className="leave-sign-name">
                        {isStoreApproved ? (printModalRequest.store_manager_name || 'Cửa hàng trưởng') : ''}
                      </div>
                    </div>

                    {/* Cột 3: Phòng Nhân sự / Ban Giám đốc */}
                    <div>
                      <div className="leave-sign-col-title">PHÒNG NHÂN SỰ / BAN GIÁM ĐỐC</div>
                      <div className="leave-sign-col-sub">(Ký tên, đóng dấu)</div>
                      <div className="leave-sign-space" style={{ height: '60px' }}></div>
                      <div className="leave-sign-name">
                        {isHrApproved ? (finalApproverName || (printModalRequest.director_approved_at ? 'Ban Giám đốc' : 'Trưởng phòng Nhân sự')) : ''}
                      </div>
                    </div>
                  </div>

                  {/* Dòng phân cách chân trang */}
                  <div style={{ marginTop: '14px', paddingTop: '6px', borderTop: '1px solid #cbd5e1', fontSize: '10px', color: '#64748b', display: 'flex', justifyContent: 'space-between' }}>
                    <div>TechZone HRM • Hệ thống Quản trị Doanh nghiệp chuẩn Thể thức Hành chính Việt Nam</div>
                    <div>Số: #LR-{printModalRequest.request_id} • In ngày: {new Date().toLocaleDateString('vi-VN')}</div>
                  </div>
                </div>
              </div>

              {/* Modal Footer (Hidden on print) */}
              <div className="modal-footer no-print" style={{ padding: '12px 20px', background: 'var(--surface-card)', display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                <button className="btn btn-secondary" onClick={() => setPrintModalRequest(null)}>
                  Đóng
                </button>
                <button className="btn btn-primary" onClick={() => window.print()}>
                  {Icons.printer}
                  <span>In đơn (A4)</span>
                </button>
              </div>
            </div>
          </div>,
          document.body
        )
      })()}
    </div>
  )
}
