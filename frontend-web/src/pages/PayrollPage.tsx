import { useState, useEffect, useMemo, useCallback, useRef } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { createPortal } from 'react-dom'
import { Icons } from '../components/common/Icons'
import { canAccessPath } from '../constants/navigation'
import { useCompanyProfile } from '../hooks/useCompanyProfile'
import { StatCard } from '../components/common/StatCard'
import { EmptyState } from '../components/common/EmptyState'
import { TablePagination, useClientPagination } from '../components/common/TablePagination'
import { formatCurrency, formatDate } from '../utils/formatters'
import type { Payroll, PayrollPeriodWorkingDays, PayrollImportStatusResponse, Attendance, Employee, PayrollTimeBreakdown, PublicHoliday } from '../types'
import { PayrollImportDialog } from './PayrollImportDialog'
import { ApiHttpError, payrollApi, attendanceApi, employeeApi } from '../services/api'
import './PayslipPrint.css'
import './MyPayslipPage.css'
import {
  PayslipHoverItem,
  ActualBaseSalaryHoverItem,
  PenaltyDeductionHoverItem,
  HolidayPaidDaysStatCell,
  AttendanceViolationHoverItem,
  AbsentDaysHoverItem,
  ProjectAllowanceHoverItem,
  ManualAdjustmentRow,
  useA4PortraitPrintPage,
  buildPositionAllowanceTooltipLines,
  buildSeniorityAllowanceTooltipLines,
  buildHolidayBonusTooltip,
  buildInsuranceTooltip,
  extractInsuranceRatesSummary,
} from '../components/common/PayslipHoverItem'
import { MonthPicker } from '../components/common/MonthPicker'
import { EmployeeSearchSelect } from '../components/common/EmployeeSearchSelect'
import {
  AdvancedSearchFilterBar,
  EmployeeAdvancedSearchModal,
  type SearchCondition,
  type SearchField,
} from '../components/EmployeeAdvancedSearchModal'
import { matchesSearchConditions } from '../utils/searchConditions'
import { PayrollAdjustmentDialog } from './PayrollAdjustmentDialog'
import { PayrollRegulationDialog } from './PayrollRegulationDialog'
import { AttendanceRegulationDialog } from './AttendanceRegulationDialog'
import { PayrollReopenDialog } from './PayrollReopenDialog'
import { PayrollUnconfirmDialog } from './PayrollUnconfirmDialog'
import { toast } from 'sonner'


export interface PayrollPageProps {
  user: any
}

type PayrollAttendanceReview = Awaited<ReturnType<typeof payrollApi.getAttendanceReview>>

function AttendanceApprovalWarning({ review, onClose }: { review: PayrollAttendanceReview; onClose: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
  }, [])

  const groups = [
    { status: 'suspected', count: review.shift_count, people: review.employee_count,
      label: 'ca nghi vắng', link: 'Xem ca nghi vắng' },
    { status: 'payroll-review', count: review.review_session_count, people: review.review_employee_count,
      label: 'phiên cần kiểm tra', link: 'Xem ca cần kiểm tra' },
  ]

  return <dialog ref={dialogRef} onClose={onClose} className="no-print"
    role="alertdialog" aria-labelledby="payroll-attendance-warning-title"
    style={{
      width: 'min(540px, calc(100% - 32px))', margin: 'auto', padding: 0,
      background: 'var(--surface-card)', color: 'var(--text-primary)',
      border: '1px solid var(--border-default)', borderRadius: 'var(--radius-lg)',
    }}>
    <header className="modal-header">
      <h2 className="modal-title" id="payroll-attendance-warning-title">Chưa thể duyệt lương</h2>
    </header>
    <div className="modal-body" style={{ display: 'grid', gap: 10 }}>
      <p>Vui lòng đối soát chấm công kỳ {review.salary_period} trước khi duyệt.</p>
      {groups.filter(group => group.count > 0).map(group => (
        <div key={group.status} style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
          <span><strong>{group.count} {group.label}</strong> của {group.people} nhân viên</span>
          <Link className="btn btn-secondary btn-sm"
            style={{ width: 'min(10rem, 100%)', marginInlineStart: 'auto', justifyContent: 'center' }} onClick={onClose}
            to={`/attendance?${new URLSearchParams({ view: 'calendar', period: review.salary_period, status: group.status })}`}>
            {group.link}
          </Link>
        </div>
      ))}
    </div>
    <form className="modal-footer" method="dialog">
      <button type="submit" className="btn btn-secondary" autoFocus>Đóng</button>
    </form>
  </dialog>
}

interface PayrollPeriodCacheEntry {
  payrolls: Payroll[]
  workingDaysInfo: PayrollPeriodWorkingDays | null
  importStatus: PayrollImportStatusResponse | null
  lastCalculatedAt: string | null
  fetchedAt: number
}

// Bộ nhớ đệm phía client giúp chuyển qua lại giữa các kỳ lương vừa xem phản hồi tức thì (0ms)
const payrollPeriodCache = new Map<string, PayrollPeriodCacheEntry>()
const annualSummaryCache = new Map<string, any>()
const holidaysByYearCache = new Map<number, PublicHoliday[]>()

const VALID_PERIOD_RE = /^\d{4}-(0[1-9]|1[0-2])$/

function getCurrentMonthPeriod(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
}

function readStoredPayrollPeriod(storageKey: string): string | null {
  try {
    const val = sessionStorage.getItem(storageKey)
    return val && VALID_PERIOD_RE.test(val) ? val : null
  } catch {
    return null
  }
}

function writeStoredPayrollPeriod(storageKey: string, period: string) {
  try {
    sessionStorage.setItem(storageKey, period)
  } catch {
    // ignore storage quota/privacy errors
  }
}


function getStatusBadgeClass(status?: string): string {
  switch (status) {
    case 'NEEDS_RECALCULATION':
      return 'badge-needs-recalculation'
    case 'PAID':
      return 'badge-paid'
    case 'CONFIRMED':
      return 'badge-confirmed'
    case 'DRAFT':
    default:
      return 'badge-draft'
  }
}

function getStatusLabel(status?: string): string {
  switch (status) {
    case 'NEEDS_RECALCULATION':
      return 'Cần tính lại'
    case 'PAID':
      return 'Đã chi trả'
    case 'CONFIRMED':
      return 'Đã duyệt'
    case 'DRAFT':
    default:
      return 'Bản nháp'
  }
}

function getActualBaseSalaryFormula(payroll?: any): string | undefined {
  if (!payroll) return undefined
  if (payroll.actual_base_salary_formula) return payroll.actual_base_salary_formula

  const contractSalary = Number(payroll.contract_salary) || 0
  const stdDays = Number(payroll.standard_working_days) || 26
  const actDays = Number(payroll.actual_working_days) || 0
  const paidDays = Number(payroll.paid_leave_days) || 0
  const holDays = Number(payroll.holiday_paid_days) || 0
  const dailyPrice = stdDays > 0 ? Math.round(contractSalary / stdDays) : 0
  const timeDed = Number(payroll.time_deduction_amount) || 0

  const parts = [`${actDays} ngày làm`]
  if (paidDays > 0) parts.push(`${paidDays} phép`)
  if (holDays > 0) parts.push(`${holDays} lễ`)
  const workSummary = parts.join(' + ')

  const baseDeductItem = payroll.details?.find((d: any) => d.item_code === 'BASE_SALARY_DEDUCTION')
  if (timeDed > 0) {
    const dedFormula = baseDeductItem?.calculation_formula || ('Khấu trừ: -' + formatCurrency(timeDed))
    return 'Lương HĐ: ' + formatCurrency(contractSalary) + ' (Đơn giá ' + formatCurrency(dailyPrice) + '/ngày) | Hưởng lương: ' + workSummary + ' / ' + stdDays + ' ngày | ' + dedFormula
  }
  return 'Lương HĐ: ' + formatCurrency(contractSalary) + ' ÷ ' + stdDays + ' ngày chuẩn × (' + workSummary + ')'
}

function parsePrintDate(dateStr?: string) {
  if (dateStr) {
    if (dateStr.includes('/')) {
      const parts = dateStr.split('/')
      if (parts.length === 3) {
        return { day: parts[0], month: parts[1], year: parts[2] }
      }
    } else if (dateStr.includes('-')) {
      const parts = dateStr.split('-')
      if (parts.length === 3) {
        return { day: parts[2], month: parts[1], year: parts[0] }
      }
    }
  }
  const now = new Date()
  return {
    day: String(now.getDate()).padStart(2, '0'),
    month: String(now.getMonth() + 1).padStart(2, '0'),
    year: String(now.getFullYear()),
  }
}

export function PayrollPage({ user }: PayrollPageProps) {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const filterEmployeeId = Number(searchParams.get('employee_id'))
  const selectedFilterEmployeeId = Number.isSafeInteger(filterEmployeeId) && filterEmployeeId > 0 ? filterEmployeeId : null
  const deepLinkPayrollId = Number(searchParams.get('payroll_id'))
  const urlPayrollId = Number.isSafeInteger(deepLinkPayrollId) && deepLinkPayrollId > 0 ? deepLinkPayrollId : null
  const urlOpenDetail = searchParams.get('open_detail') === '1'
  const handledPayrollDeepLinkRef = useRef<string | null>(null)
  const company = useCompanyProfile()
  const periodStorageKey = `techzone_payroll_selected_period:${user?.user_id || 'default'}`
  const urlPeriodParam = searchParams.get('period')
  const [payrolls, setPayrolls] = useState<Payroll[]>([])
  const [selectedPeriod, setSelectedPeriod] = useState<string>(() => {
    if (urlPeriodParam && VALID_PERIOD_RE.test(urlPeriodParam)) return urlPeriodParam
    return readStoredPayrollPeriod(periodStorageKey) || getCurrentMonthPeriod()
  })
  const [publicHolidays, setPublicHolidays] = useState<PublicHoliday[]>([])
  const [selectedYear, setSelectedYear] = useState<string>(() => String(new Date().getFullYear()))

  // Giữ đồng bộ kỳ lương vừa chủ động xem vào sessionStorage + URL (hỗ trợ cả nút Back lẫn chuyển menu quay lại)
  const handleSelectPeriod = useCallback((nextPeriod: string) => {
    if (!VALID_PERIOD_RE.test(nextPeriod)) return
    setSelectedPeriod(nextPeriod)
    writeStoredPayrollPeriod(periodStorageKey, nextPeriod)
    setSelectedPayroll(null)
    setSkippedEmployees([])
    const next = new URLSearchParams(searchParams)
    next.set('period', nextPeriod)
    setSearchParams(next, { replace: true })
  }, [periodStorageKey, searchParams, setSearchParams])

  // Đồng bộ khi bấm Back/Forward trình duyệt hoặc deep-link đổi ?period= trên URL
  useEffect(() => {
    if (urlPeriodParam && VALID_PERIOD_RE.test(urlPeriodParam)) {
      setSelectedPeriod((prev) => (prev === urlPeriodParam ? prev : urlPeriodParam))
      writeStoredPayrollPeriod(periodStorageKey, urlPeriodParam)
    }
  }, [urlPeriodParam, periodStorageKey])

  // Tải danh sách ngày nghỉ Lễ/Tết theo năm của kỳ lương đang xem (có cache theo năm)
  const fetchHolidaysForYear = useCallback(async (yearNum: number, force = false) => {
    if (!Number.isFinite(yearNum)) return
    if (!force && holidaysByYearCache.has(yearNum)) {
      setPublicHolidays(holidaysByYearCache.get(yearNum) || [])
      return
    }
    try {
      const list = (await payrollApi.getHolidays(yearNum)) || []
      holidaysByYearCache.set(yearNum, list)
      setPublicHolidays(list)
    } catch {
      setPublicHolidays([])
    }
  }, [])

  useEffect(() => {
    const yearNum = Number(selectedPeriod.slice(0, 4))
    void fetchHolidaysForYear(yearNum)
  }, [selectedPeriod, fetchHolidaysForYear])
  const [isLoading, setIsLoading] = useState(true)
  const [actionLoading, setActionLoading] = useState(false)
  const [attendanceBlock, setAttendanceBlock] = useState<PayrollAttendanceReview | null>(null)
  const [feedbackMessage, setFeedbackMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null)
  const [confirmation,setConfirmation]=useState<{message:string;action:()=>Promise<void>}|null>(null)

  // 2 Balanced Tabs: 'monthly' (Theo Tháng) vs 'annual' (Theo Năm)
  const [activeTab, setActiveTab] = useState<'monthly' | 'annual'>('monthly')
  const [searchTerm, setSearchTerm] = useState('')
  const [storeFilter, setStoreFilter] = useState<string>('all')
  const [positionFilter, setPositionFilter] = useState<string>('all')
  const [statusFilter, setStatusFilter] = useState<'all' | 'DRAFT' | 'NEEDS_RECALCULATION' | 'CONFIRMED' | 'PAID'>('all')
  const [advancedSearch, setAdvancedSearch] = useState<SearchCondition[]>([])
  const [searchMatchMode, setSearchMatchMode] = useState<'AND' | 'OR'>('AND')
  const [showAdvancedModal, setShowAdvancedModal] = useState(false)

  // Selected item for details & print
  const [selectedPayroll, setSelectedPayroll] = useState<Payroll | null>(null)
  const [isClosingPayroll, setIsClosingPayroll] = useState(false)
  const subformPaneRef = useRef<HTMLDivElement | null>(null)
  const [adjustmentPayroll, setAdjustmentPayroll] = useState<Payroll | null>(null)
  const [reopenDialogOpen, setReopenDialogOpen] = useState(false)
  const [importStatus, setImportStatus] = useState<PayrollImportStatusResponse | null>(null)
  const [importDialogOpen, setImportDialogOpen] = useState(false)
  const [unconfirmPayroll, setUnconfirmPayroll] = useState<Payroll | null>(null)
  const [selectedAnnualEmployeeId, setSelectedAnnualEmployeeId] = useState<number>(() => user?.employee_id || 0)
  const [annualEmployees, setAnnualEmployees] = useState<Employee[]>([])
  const [loadingAnnualEmployees, setLoadingAnnualEmployees] = useState(false)
  const [annualData, setAnnualData] = useState<any>(null)
  const [annualLoading, setAnnualLoading] = useState(false)
  const [lateAttendances, setLateAttendances] = useState<Attendance[]>([])
  const [timeBreakdown, setTimeBreakdown] = useState<PayrollTimeBreakdown | null>(null)
  const [lastCalculatedAt, setLastCalculatedAt] = useState<string | null>(null)
  const [skippedEmployees, setSkippedEmployees] = useState<any[]>([])

  // Giải trình giờ được tính lương từng ca (cùng hàm SQL với bảng lương)
  useEffect(() => {
    setTimeBreakdown(null)
    if (!selectedPayroll?.payroll_id) return
    let active = true
    payrollApi.getTimeBreakdown(selectedPayroll.payroll_id)
      .then(r => { if (active) setTimeBreakdown(r) })
      .catch(() => { /* không có quyền / lỗi: tooltip dùng số tổng */ })
    return () => { active = false }
  }, [selectedPayroll?.payroll_id])

  // Load late attendances when selectedPayroll changes
  useEffect(() => {
    if (!selectedPayroll) {
      setLateAttendances([])
      return
    }
    let active = true
    const loadLate = async () => {
      try {
        const period = selectedPayroll.salary_period
        const empId = selectedPayroll.employee_id
        const atts = await attendanceApi.getAll({ period, employee_id: empId }).catch(() => [])
        if (active) {
          const lates = (atts || []).filter(a => (a.late_minutes || 0) > 0 || (a.early_minutes || 0) > 0)
          setLateAttendances(lates)
        }
      } catch {
        if (active) setLateAttendances([])
      }
    }
    loadLate()
    return () => { active = false }
  }, [selectedPayroll?.payroll_id, selectedPayroll?.salary_period, selectedPayroll?.employee_id])

  // Subform close and select handlers with slide animation
  const handleClosePayrollDetail = () => {
    if (isClosingPayroll || !selectedPayroll) return
    setIsClosingPayroll(true)
    setTimeout(() => {
      setSelectedPayroll(null)
      setIsClosingPayroll(false)
    }, 220)
  }

  const handleSelectPayroll = (payroll: Payroll) => {
    setIsClosingPayroll(false)
    setSelectedPayroll(payroll)
    setTimeout(() => {
      if (subformPaneRef.current) {
        const rect = subformPaneRef.current.getBoundingClientRect()
        if (rect.top < 80) {
          subformPaneRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' })
        }
      }
    }, 60)
  }

  // Tự mở Subform chi tiết phiếu lương khi nhảy deep-link từ trang Báo cáo (?payroll_id=... hoặc ?open_detail=1)
  useEffect(() => {
    if (!urlPayrollId && !urlOpenDetail) return
    if (isLoading || payrolls.length === 0) return
    if (urlPeriodParam && urlPeriodParam !== selectedPeriod) return

    const deepKey = `${selectedPeriod}|${urlPayrollId || ''}|${selectedFilterEmployeeId || ''}|${urlOpenDetail ? '1' : '0'}`
    if (handledPayrollDeepLinkRef.current === deepKey) return

    const target =
      (urlPayrollId ? payrolls.find((p) => p.payroll_id === urlPayrollId) : undefined) ||
      (selectedFilterEmployeeId ? payrolls.find((p) => p.employee_id === selectedFilterEmployeeId) : undefined)

    if (target) {
      handledPayrollDeepLinkRef.current = deepKey
      handleSelectPayroll(target)
    }
  }, [isLoading, payrolls, selectedPeriod, urlPeriodParam, urlPayrollId, selectedFilterEmployeeId, urlOpenDetail])

  const isDetailOpen = Boolean(selectedPayroll || isClosingPayroll)

  const handleOpenAdvancedSearch = useCallback(() => {
    if (selectedPayroll || isClosingPayroll) {
      setSelectedPayroll(null)
      setIsClosingPayroll(false)
    }
    setShowAdvancedModal(true)
  }, [selectedPayroll, isClosingPayroll])

  // Action dropdown menu state (rendered via Portal)
  const [openMenuId, setOpenMenuId] = useState<number | null>(null)
  const [menuPos, setMenuPos] = useState<{ top?: number; bottom?: number; right: number } | null>(null)

  useEffect(() => {
    const handleClickOutside = () => {
      setOpenMenuId(null)
      setMenuPos(null)
    }
    const handleScroll = () => {
      setOpenMenuId(null)
      setMenuPos(null)
    }
    document.addEventListener('click', handleClickOutside)
    window.addEventListener('scroll', handleScroll, true)
    return () => {
      document.removeEventListener('click', handleClickOutside)
      window.removeEventListener('scroll', handleScroll, true)
    }
  }, [])

  const handleToggleMenu = (e: React.MouseEvent<HTMLButtonElement>, payrollId: number, index: number, total: number) => {
    e.stopPropagation()
    if (openMenuId === payrollId) {
      setOpenMenuId(null)
      setMenuPos(null)
      return
    }

    const rect = e.currentTarget.getBoundingClientRect()
    const spaceBelow = window.innerHeight - rect.bottom
    const menuEstimatedHeight = 190

    const isNearBottom = index >= Math.max(1, total - 2)
    const openUp = (spaceBelow < menuEstimatedHeight || isNearBottom) && rect.top > menuEstimatedHeight

    setMenuPos({
      top: openUp ? undefined : rect.bottom + 4,
      bottom: openUp ? window.innerHeight - rect.top + 4 : undefined,
      right: window.innerWidth - rect.right,
    })
    setOpenMenuId(payrollId)
  }

  const renderActionMenu = () => {
    if (openMenuId === null || !menuPos) return null

    const pr = filteredPayrolls.find((p) => p.payroll_id === openMenuId) || payrolls.find((p) => p.payroll_id === openMenuId)
    if (!pr) return null

    const isDropup = menuPos.bottom !== undefined
    const canPrint = ['CONFIRMED', 'PAID'].includes(pr.payment_status || '')

    return createPortal(
      <div
        className={`action-dropdown action-dropdown-fixed ${isDropup ? 'dropup' : 'dropdown'}`}
        onClick={(e) => e.stopPropagation()}
        style={{
          position: 'fixed',
          top: menuPos.top !== undefined ? `${menuPos.top}px` : 'auto',
          bottom: menuPos.bottom !== undefined ? `${menuPos.bottom}px` : 'auto',
          right: `${menuPos.right}px`,
          zIndex: 99999,
          minWidth: '205px',
        }}
      >
        {/* In phiếu lương PDF */}
        <button
          type="button"
          className="action-dropdown-item"
          disabled={!canPrint}
          onClick={() => {
            setOpenMenuId(null)
            setMenuPos(null)
            handleOpenMonthlyPrint(pr)
          }}
          title={pr.payment_status === 'DRAFT' ? 'Chỉ in sau khi duyệt' : 'Xem & In phiếu lương (PDF / A4)'}
        >
          <span className="action-icon" style={{ color: 'var(--status-info, #0284c7)' }}>{Icons.printer}</span>
          <span>In phiếu lương (PDF)</span>
        </button>

        {/* Tính lại lương nhân viên này */}
        {canRunPayroll && ['DRAFT', 'NEEDS_RECALCULATION'].includes(pr.payment_status || '') && (
          <button
            type="button"
            className="action-dropdown-item"
            disabled={actionLoading}
            onClick={() => {
              setOpenMenuId(null)
              setMenuPos(null)
              handleRecalculateSingle(pr)
            }}
          >
            <span className="action-icon" style={{ color: 'var(--primary-color, #2563eb)' }}>{Icons.refresh}</span>
            <span>Tính lại lương nhân viên này</span>
          </button>
        )}

        {/* Điều chỉnh lương nháp */}
        {canRunPayroll && pr.payment_status === 'DRAFT' && (
          <button
            type="button"
            className="action-dropdown-item"
            onClick={() => {
              setOpenMenuId(null)
              setMenuPos(null)
              setAdjustmentPayroll(pr)
            }}
          >
            <span className="action-icon" style={{ color: 'var(--text-secondary)' }}>{Icons.edit}</span>
            <span>Điều chỉnh lương nháp</span>
          </button>
        )}

        {/* Duyệt phiếu lương */}
        {canRunPayroll && pr.payment_status === 'DRAFT' && (
          <button
            type="button"
            className="action-dropdown-item"
            disabled={actionLoading}
            onClick={() => {
              setOpenMenuId(null)
              setMenuPos(null)
              handleUpdateSingleStatus(pr.payroll_id, 'CONFIRMED')
            }}
            title="Duyệt phiếu lương"
          >
            <span className="action-icon" style={{ color: 'var(--primary-color, #2563eb)' }}>{Icons.check}</span>
            <span>Duyệt phiếu lương</span>
          </button>
        )}

        {/* Xác nhận chi trả */}
        {canRunPayroll && pr.payment_status === 'CONFIRMED' && (
          <button
            type="button"
            className="action-dropdown-item"
            onClick={() => {
              setOpenMenuId(null)
              setMenuPos(null)
              handleUpdateSingleStatus(pr.payroll_id, 'PAID')
            }}
          >
            <span className="action-icon" style={{ color: 'var(--status-success, #16a34a)' }}>{Icons.dollar}</span>
            <span>Xác nhận chi trả</span>
          </button>
        )}

        {/* Hoàn tác duyệt */}
        {canRunPayroll && pr.payment_status === 'CONFIRMED' && (
          <>
            <div className="action-dropdown-divider" />
            <button
              type="button"
              className="action-dropdown-item danger"
              onClick={() => {
                setOpenMenuId(null)
                setMenuPos(null)
                setUnconfirmPayroll(pr)
              }}
            >
              <span className="action-icon" style={{ color: 'var(--status-error, #dc2626)' }}>{Icons.undo}</span>
              <span>Hoàn tác về bản nháp</span>
            </button>
          </>
        )}
      </div>,
      document.body
    )
  }

  // Modals state
  const [isPayrollRegulationOpen, setIsPayrollRegulationOpen] = useState(false)
  const [payrollRegulationInitialTab, setPayrollRegulationInitialTab] = useState<'settings' | 'bonuses' | 'holidays_working_days' | 'attendance' | 'guide'>('settings')
  const [isAttendanceRulesOpen, setIsAttendanceRulesOpen] = useState(false)
  const [isMonthlyPrintModalOpen, setIsMonthlyPrintModalOpen] = useState(false)
  const [isAnnualPrintModalOpen, setIsAnnualPrintModalOpen] = useState(false)
  useA4PortraitPrintPage(isMonthlyPrintModalOpen || isAnnualPrintModalOpen)
  const [monthlyPrintData, setMonthlyPrintData] = useState<any>(null)

  const printableEarnings = useMemo(() => {
    if (!monthlyPrintData?.earnings) return []
    return monthlyPrintData.earnings.map((e: any) => {
      if (e.item_code === 'CONTRACT_SALARY') {
        const contractSalary = Number(monthlyPrintData.summary?.contract_salary) || 0
        const stdDays = Number(monthlyPrintData.attendance?.standard_working_days ?? 26)
        const actDays = Number(monthlyPrintData.attendance?.actual_working_days ?? 0)
        const paidDays = Number(monthlyPrintData.attendance?.paid_leave_days ?? 0)
        const holDays = Number(monthlyPrintData.attendance?.holiday_paid_days ?? 0)
        const dailyPrice = stdDays > 0 ? Math.round(contractSalary / stdDays) : 0
        const earnedTotal = Math.round((actDays + paidDays + holDays) * dailyPrice)
        const timeDed = Number(monthlyPrintData.summary?.time_deduction_amount) || 0
        const actualBase = Number(monthlyPrintData.summary?.actual_base_salary ?? e.amount)

        const parts = [`${actDays} ngày làm`]
        if (paidDays > 0) parts.push(`${paidDays} phép`)
        if (holDays > 0) parts.push(`${holDays} lễ`)
        const workSummary = parts.join(' + ')

        let formula = ''
        if (timeDed > 0) {
          formula = 'Lương theo công: ' + formatCurrency(earnedTotal) + ' (' + workSummary + ') | Trừ thời gian: -' + formatCurrency(timeDed)
        } else {
          formula = 'Lương HĐ: ' + formatCurrency(contractSalary) + ' ÷ ' + stdDays + ' ngày chuẩn × (' + workSummary + ')'
        }

        return {
          ...e,
          item_name: 'Lương cơ bản theo ngày công thực tế',
          name: 'Lương cơ bản theo ngày công thực tế',
          amount: actualBase,
          calculation_formula: formula,
        }
      }
      return e
    })
  }, [monthlyPrintData])

  const printableDeductions = useMemo(() => {
    if (!monthlyPrintData?.deductions) return []
    return monthlyPrintData.deductions.filter((d: any) => d.item_code !== 'BASE_SALARY_DEDUCTION')
  }, [monthlyPrintData])
  const [workingDaysInfo, setWorkingDaysInfo] = useState<PayrollPeriodWorkingDays | null>(null)

  const fetchWorkingDays = useCallback(async (period: string) => {
    try {
      const data = await payrollApi.getWorkingDays(period)
      setWorkingDaysInfo(data)
    } catch (err) {
      console.warn('Could not fetch working days info:', err)
      setWorkingDaysInfo(null)
    }
  }, [])

  // Xác định số ngày công chuẩn của các phiếu lương nháp hiện tại
  const draftStandardDays = useMemo(() => {
    const draftPayrolls = payrolls.filter(p => p.payment_status === 'DRAFT' || p.payment_status === 'NEEDS_RECALCULATION')
    if (draftPayrolls.length === 0) return null
    return Number(draftPayrolls[0].standard_working_days)
  }, [payrolls])

  // Cảnh báo lệch công chuẩn: Đối chiếu giữa ngày công quy chế và các phiếu lương nháp thực tế trên giao diện
  const isSyncNeeded = useMemo(() => {
    if (!workingDaysInfo) return false
    const draftPayrolls = payrolls.filter(p => p.payment_status === 'DRAFT' || p.payment_status === 'NEEDS_RECALCULATION')
    if (draftPayrolls.length === 0) return false
    return draftPayrolls.some(p => Number(p.standard_working_days) !== Number(workingDaysInfo.applied_standard_days))
  }, [workingDaysInfo, payrolls])

  // Roles determination
  const userRoles = useMemo(() => user?.roles || [], [user])
  const isAdmin = userRoles.includes('ADMIN')
  const isDirector = userRoles.includes('DIRECTOR')
  const isHrManager = userRoles.includes('HR_MANAGER')
  const isStoreManager = userRoles.includes('STORE_MANAGER')
  const canManage = isAdmin || isDirector || isHrManager || isStoreManager
  const canRunPayroll = isDirector || isHrManager  // ADMIN chỉ xem bảng lương

  const fetchImportStatus = useCallback(async () => {
    if (!canRunPayroll) return
    try {
      const res = await payrollApi.getImportStatus(selectedPeriod)
      setImportStatus(res)
    } catch {
      setImportStatus(null)
    }
  }, [selectedPeriod, canRunPayroll])

  const handleRevertImport = async () => {
    try {
      setActionLoading(true)
      const res = await payrollApi.revertImport(selectedPeriod)
      toast.success(res.message || 'Đã khôi phục chấm công gốc thành công!')
      await fetchPayrolls()
      await fetchImportStatus()
    } catch (err: any) {
      toast.error(`Lỗi khôi phục: ${err.message || 'Lỗi server'}`)
    } finally {
      setActionLoading(false)
    }
  }

  const fetchCalculationRun = useCallback(async (period: string) => {
    try {
      const res = await payrollApi.getCalculationRun(period)
      setLastCalculatedAt(res?.calculated_at || null)
    } catch {
      setLastCalculatedAt(null)
    }
  }, [])

  const payrollLoad = useRef(0)
  const payrollScope = JSON.stringify([user?.user_id, user?.roles, canRunPayroll])
  const fetchPayrolls = useCallback(async (forceRefresh = true): Promise<Payroll[]> => {
    const load = ++payrollLoad.current
    const cacheKey = `${payrollScope}:${selectedPeriod}`
    const cached = payrollPeriodCache.get(cacheKey)
    if (!forceRefresh || !cached) {
      setPayrolls(cached?.payrolls || [])
      setWorkingDaysInfo(cached?.workingDaysInfo || null)
      setImportStatus(cached?.importStatus || null)
      setLastCalculatedAt(cached?.lastCalculatedAt || null)
    }
    setIsLoading(!cached)
    if (!forceRefresh && cached && Date.now() - cached.fetchedAt < 45_000) {
      return cached.payrolls
    }

    let rows: Payroll[]
    try {
      rows = (await payrollApi.getAll({ period: selectedPeriod })) || []
    } catch (err: any) {
      if (load === payrollLoad.current) {
        console.error('Error fetching payrolls:', err)
        setFeedbackMessage({ type: 'error', text: err.message || 'Lỗi khi tải danh sách bảng lương' })
        setIsLoading(false)
      }
      return cached?.payrolls || []
    }
    if (load !== payrollLoad.current) return rows

    setPayrolls(rows)
    setSelectedPayroll(prev => prev
      ? rows.find(p => p.payroll_id === prev.payroll_id) ||
        rows.find(p => p.employee_id === prev.employee_id && p.salary_period === prev.salary_period) || null
      : null)
    setIsLoading(false)

    const [workingDaysInfo, importStatus, calcRun] = await Promise.all([
      payrollApi.getWorkingDays(selectedPeriod).catch(() => null),
      canRunPayroll ? payrollApi.getImportStatus(selectedPeriod).catch(() => null) : Promise.resolve(null),
      payrollApi.getCalculationRun(selectedPeriod).catch(() => null),
    ])
    if (load === payrollLoad.current) {
      const lastCalculatedAt = calcRun?.calculated_at || null
      setWorkingDaysInfo(workingDaysInfo)
      setImportStatus(importStatus)
      setLastCalculatedAt(lastCalculatedAt)
      payrollPeriodCache.set(cacheKey, { payrolls: rows, workingDaysInfo, importStatus, lastCalculatedAt, fetchedAt: Date.now() })
    }
    return rows
  }, [selectedPeriod, canRunPayroll, payrollScope])

  useEffect(() => {
    void fetchPayrolls(false)
    return () => { payrollLoad.current++ }
  }, [fetchPayrolls])

  const fetchAnnualSummary = useCallback(async (empId: number, year: string) => {
    const cacheKey = `${empId}:${year}`
    const cached = annualSummaryCache.get(cacheKey)
    if (cached) {
      setAnnualData(cached)
      setAnnualLoading(false)
    } else {
      setAnnualLoading(true)
    }
    try {
      const data = await payrollApi.getAnnualSummary(empId, year)
      annualSummaryCache.set(cacheKey, data)
      setAnnualData(data)
    } catch (err: any) {
      console.error('Error fetching annual salary:', err)
      if (!cached) {
        setFeedbackMessage({ type: 'error', text: err.message || 'Lỗi khi tải bảng lương năm' })
      }
    } finally {
      setAnnualLoading(false)
    }
  }, [])

  useEffect(() => {
    if (activeTab === 'annual') {
      const targetEmpId = selectedAnnualEmployeeId || selectedPayroll?.employee_id || user?.employee_id
      if (targetEmpId) fetchAnnualSummary(targetEmpId, selectedYear)
    }
  }, [activeTab, selectedAnnualEmployeeId, selectedPayroll?.employee_id, user?.employee_id, selectedYear, fetchAnnualSummary])

  // Tải danh sách nhân sự cho Bảng lương năm độc lập hoàn toàn với dữ liệu các kỳ lương tháng
  useEffect(() => {
    if (!canManage) return
    let active = true
    setLoadingAnnualEmployees(true)
    const storeId = isStoreManager && !isAdmin && !isDirector && !isHrManager && user?.store_id
      ? Number(user.store_id)
      : undefined

    employeeApi.getAll({ store_id: storeId })
      .then((res) => {
        if (!active) return
        const list = res || []
        setAnnualEmployees(list)
        // Nếu selectedAnnualEmployeeId hiện tại chưa hợp lệ hoặc là 0, ưu tiên user hiện tại hoặc nhân viên đầu tiên
        setSelectedAnnualEmployeeId((prev) => {
          if (prev && list.some((e) => e.employee_id === prev)) {
            return prev
          }
          if (user?.employee_id && list.some((e) => e.employee_id === user.employee_id)) {
            return user.employee_id
          }
          if (list.length > 0) {
            return list[0].employee_id
          }
          return prev
        })
      })
      .catch((err) => {
        console.error('Error loading employees for annual payroll:', err)
      })
      .finally(() => {
        if (active) setLoadingAnnualEmployees(false)
      })

    return () => {
      active = false
    }
  }, [canManage, isStoreManager, isAdmin, isDirector, isHrManager, user?.store_id, user?.employee_id])

  // Handle auto-clear feedback message
  useEffect(() => {
    if (feedbackMessage) {
      toast[feedbackMessage.type](feedbackMessage.text)
      const timer = setTimeout(() => setFeedbackMessage(null), 5000)
      return () => clearTimeout(timer)
    }
  }, [feedbackMessage])

  // 1. RUN PAYROLL (Chốt công và tự động tính bảng lương)
  const handleRunPayroll = async () => {
    setActionLoading(true)
    try {
      const res = await payrollApi.calculate(selectedPeriod)
      if (res.calculated_at) {
        setLastCalculatedAt(res.calculated_at)
      }
      if (res.skipped_employees && res.skipped_employees.length > 0) {
        setSkippedEmployees(res.skipped_employees)
        setFeedbackMessage({
          type: 'success',
          text: `✓ ${res.message} (Đã tính ${res.total_employees_calculated} nhân sự. Bỏ qua ${res.skipped_employees.length} nhân sự chưa có HĐ hiệu lực | Thực chi: ${formatCurrency(res.total_net_salary)})`,
        })
      } else {
        setSkippedEmployees([])
        setFeedbackMessage({
          type: 'success',
          text: `✓ ${res.message} (Đã tính ${res.total_employees_calculated} nhân sự | Quỹ lương: ${formatCurrency(res.total_gross_income)} | Thực chi: ${formatCurrency(res.total_net_salary)})`,
        })
      }
      await fetchPayrolls()
      await fetchWorkingDays(selectedPeriod)
    } catch (err: any) {
      setFeedbackMessage({ type: 'error', text: `Lỗi tính bảng lương: ${err.message}` })
    } finally {
      setActionLoading(false)
    }
  }

  // 1b. RECALCULATE SINGLE EMPLOYEE (Tính lại lương cho 1 nhân viên)
  const handleRecalculateSingle = async (pr: Payroll) => {
    setActionLoading(true)
    try {
      const res = await payrollApi.recalculateSingle(pr.payroll_id)
      toast.success(res.message || `Đã tính lại lương cho nhân viên ${pr.employee_name} thành công`)
      const updated = await fetchPayrolls()
      if (statusFilter === 'NEEDS_RECALCULATION' && !updated.some(p => p.payment_status === 'NEEDS_RECALCULATION')) {
        setStatusFilter('all')
      }
    } catch (err: any) {
      toast.error(`Lỗi tính lại lương: ${err.message}`)
    } finally {
      setActionLoading(false)
    }
  }

  const showAttendanceBlock = async () => {
    const review = await payrollApi.getAttendanceReview(selectedPeriod)
    if (!review.shift_count && !review.review_session_count) return false
    setAttendanceBlock(review)
    return true
  }

  const showAttendanceBlockOnConflict = (error: unknown) =>
    error instanceof ApiHttpError && error.status === 409
      ? showAttendanceBlock().catch(() => false)
      : Promise.resolve(false)

  const requestConfirmAll = async () => {
    setActionLoading(true)
    try {
      if (await showAttendanceBlock()) return
      if (metrics.needsRecalculationCount > 0) {
        toast.error(`Có ${metrics.needsRecalculationCount} nhân viên cần tính lại lương trước khi duyệt toàn bộ.`)
        return
      }
      setConfirmation({ message: `Duyệt chính thức các phiếu nháp kỳ ${selectedPeriod}?`, action: handleConfirmAll })
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Không kiểm tra được dữ liệu chấm công.')
    } finally {
      setActionLoading(false)
    }
  }

  // 2. CONFIRM ALL (Duyệt chốt toàn bộ bảng lương trong kỳ)
  const handleConfirmAll = async () => {
    setActionLoading(true)
    try {
      const res = await payrollApi.confirmAll(selectedPeriod)
      setFeedbackMessage({
        type: 'success',
        text: `✓ ${res.message}`,
      })
      await fetchPayrolls()
    } catch (err: any) {
      if (!(await showAttendanceBlockOnConflict(err))) {
        setFeedbackMessage({ type: 'error', text: `Lỗi duyệt bảng lương: ${err.message}` })
      }
    } finally {
      setActionLoading(false)
    }
  }

  // 3. PAY ALL (Xác nhận chi trả toàn bộ bảng lương)
  const handlePayAll = async () => {
    setActionLoading(true)
    try {
      const res = await payrollApi.payAll(selectedPeriod)
      setFeedbackMessage({
        type: 'success',
        text: `✓ ${res.message}`,
      })
      await fetchPayrolls()
    } catch (err: any) {
      setFeedbackMessage({ type: 'error', text: `Lỗi chi trả bảng lương: ${err.message}` })
    } finally {
      setActionLoading(false)
    }
  }

  // 4. Update individual payroll status
  const handleUpdateSingleStatus = async (payrollId: number, newStatus: string) => {
    setActionLoading(true)
    try {
      if (newStatus === 'CONFIRMED' && await showAttendanceBlock()) return
      await payrollApi.updateStatus(payrollId, newStatus)
      setFeedbackMessage({
        type: 'success',
        text: `✓ Đã cập nhật trạng thái phiếu lương #${payrollId} sang ${getStatusLabel(newStatus)}!`,
      })
      await fetchPayrolls()
    } catch (err: any) {
      if (newStatus !== 'CONFIRMED' || !(await showAttendanceBlockOnConflict(err))) {
        setFeedbackMessage({ type: 'error', text: `Lỗi cập nhật trạng thái: ${err.message}` })
      }
    } finally {
      setActionLoading(false)
    }
  }

  const handleSaveAdjustment = async (addition:number,deduction:number,reason:string) => {
    if(!adjustmentPayroll)return
    setActionLoading(true)
    try {
      await payrollApi.adjustDraft(adjustmentPayroll.payroll_id,addition,deduction,reason)
      setAdjustmentPayroll(null)
      setFeedbackMessage({type:'success',text:'Đã lưu điều chỉnh lương nháp, lý do đã được ghi audit.'})
      await fetchPayrolls()
    } catch(err:any) {
      setFeedbackMessage({type:'error',text:`Không thể lưu điều chỉnh: ${err.message}`})
    } finally { setActionLoading(false) }
  }

  const handleReopenPeriod = async (reason:string) => {
    setActionLoading(true)
    try {
      const result=await payrollApi.reopenPeriod(selectedPeriod,reason)
      setReopenDialogOpen(false)
      setFeedbackMessage({type:'success',text:result.message})
      await fetchPayrolls()
    } catch(err:any) {
      setFeedbackMessage({type:'error',text:`Không thể mở lại kỳ lương: ${err.message}`})
    } finally { setActionLoading(false) }
  }

  const handleUnconfirmPayroll = async (reason:string) => {
    if (!unconfirmPayroll) return
    setActionLoading(true)
    try {
      const result = await payrollApi.unconfirm(unconfirmPayroll.payroll_id, reason)
      setUnconfirmPayroll(null)
      setFeedbackMessage({ type: 'success', text: result.message })
      await fetchPayrolls()
    } catch (err: any) {
      setFeedbackMessage({ type: 'error', text: `Không thể hoàn tác duyệt phiếu: ${err.message}` })
    } finally {
      setActionLoading(false)
    }
  }

  // 5. Open Printable Monthly Payslip (Popup Overlay)
  const handleOpenMonthlyPrint = async (payroll: Payroll) => {
    if (!['CONFIRMED', 'PAID'].includes(payroll.payment_status || '')) {
      setFeedbackMessage({ type: 'error', text: 'Chỉ in phiếu lương sau khi đã duyệt.' })
      return
    }
    setSelectedPayroll(payroll)
    setActionLoading(true)
    try {
      const printData = await payrollApi.getPayslip(payroll.payroll_id)
      if (printData && printData.attendance) {
        let lateCount = printData.attendance.late_count ?? 0
        let penCount = printData.attendance.penalized_late_count ?? 0
        if (!lateCount && (printData.attendance.late_minutes || 0) > 0) {
          try {
            const atts = await attendanceApi.getAll({ period: payroll.salary_period, employee_id: payroll.employee_id })
            const lates = (atts || []).filter(a => (a.late_minutes || 0) > 0)
            lateCount = lates.length
            penCount = lates.filter(a => (a.late_minutes || 0) > 15).length
          } catch {
            penCount = Math.round((payroll.penalty_deduction || 0) / 50000)
            lateCount = penCount || (printData.attendance.late_minutes > 0 ? 1 : 0)
          }
        }
        printData.attendance.late_count = lateCount
        printData.attendance.penalized_late_count = penCount
      }

      setMonthlyPrintData(printData)
      setIsMonthlyPrintModalOpen(true)
    } catch (err: any) {
      setFeedbackMessage({ type: 'error', text: `Lỗi tải dữ liệu in phiếu lương: ${err.message}` })
    } finally {
      setActionLoading(false)
    }
  }

  // 6. Open Printable Annual Payslip (Popup Overlay)
  const handleOpenAnnualPrint = async (empId: number) => {
    setActionLoading(true)
    try {
      const data = await payrollApi.getAnnualSummary(empId, selectedYear)
      setAnnualData(data)
      setIsAnnualPrintModalOpen(true)
    } catch (err: any) {
      setFeedbackMessage({ type: 'error', text: `Lỗi tải dữ liệu in bảng lương năm: ${err.message}` })
    } finally {
      setActionLoading(false)
    }
  }

  // Helper: Client-side CSV export fallback
  const exportPayrollsToCsv = (data: Payroll[], period: string) => {
    const headers = [
      'Mã NV', 'Họ và Tên', 'Cửa hàng', 'Chức vụ', 'Kỳ lương',
      'Công chuẩn', 'Công thực tế', 'Phép có lương', 'Nghỉ Lễ có lương', 'Lương HĐ', 'Trừ thời gian', 'Lương CB thực',
      'PC Chức vụ', 'PC Thâm niên', 'PC Dự án', 'PC Cơm xe',
      'Hoa hồng', 'Tổng thưởng', 'Tổng Gross', 'Bảo hiểm (10.5%)', 'Phạt trễ', 'Phạt vắng K.P', 'Tổng giảm trừ', 'Thực lĩnh (NET)', 'Trạng thái'
    ]
    const rows = data.map(p => [
      p.employee_code || '',
      `"${(p.employee_name || '').replace(/"/g, '""')}"`,
      `"${(p.store_name || '').replace(/"/g, '""')}"`,
      `"${(p.position_name || '').replace(/"/g, '""')}"`,
      p.salary_period || period,
      p.standard_working_days ?? 0,
      p.actual_working_days ?? 0,
      p.paid_leave_days ?? 0,
      p.holiday_paid_days ?? 0,
      p.contract_salary ?? 0,
      p.time_deduction_amount ?? 0,
      p.actual_base_salary ?? 0,
      p.position_allowance ?? 0,
      p.seniority_allowance ?? 0,
      p.project_allowance ?? 0,
      p.meal_transport_allowance ?? 0,
      p.commission_amount ?? 0,
      p.bonus_amount ?? 0,
      p.gross_income ?? 0,
      p.total_insurance ?? 0,
      p.penalty_deduction ?? 0,
      p.absent_penalty_deduction ?? 0,
      p.total_deduction ?? 0,
      p.net_salary ?? 0,
      `"${getStatusLabel(p.payment_status)}"`
    ])
    const csvContent = '\uFEFF' + [headers.join(','), ...rows.map(r => r.join(','))].join('\r\n')
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `Bang_Luong_TechZone_${period}.csv`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  // 7. Export Excel
  const handleExportExcel = async () => {
    try {
      const blob = await payrollApi.exportExcel(selectedPeriod)
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `Bang_Luong_TechZone_${selectedPeriod}.xlsx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      window.URL.revokeObjectURL(url)
      setFeedbackMessage({ type: 'success', text: `✓ Đã xuất file Excel bảng lương kỳ ${selectedPeriod} thành công!` })
    } catch (err: any) {
      try {
        exportPayrollsToCsv(filteredPayrolls.length > 0 ? filteredPayrolls : payrolls, selectedPeriod)
        setFeedbackMessage({ type: 'success', text: `✓ Đã xuất dữ liệu bảng lương kỳ ${selectedPeriod} (định dạng CSV) thành công!` })
      } catch (fallbackErr: any) {
        setFeedbackMessage({ type: 'error', text: `Lỗi xuất file: ${err.message}` })
      }
    }
  }

  // 8. Export CSV
  const handleExportCsv = async () => {
    try {
      const blob = await payrollApi.exportCsv(selectedPeriod)
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `Bang_Luong_TechZone_${selectedPeriod}.csv`
      document.body.appendChild(a)
      a.click()
      a.remove()
      window.URL.revokeObjectURL(url)
      setFeedbackMessage({ type: 'success', text: `✓ Đã xuất file CSV bảng lương kỳ ${selectedPeriod} thành công!` })
    } catch (err: any) {
      try {
        exportPayrollsToCsv(filteredPayrolls.length > 0 ? filteredPayrolls : payrolls, selectedPeriod)
        setFeedbackMessage({ type: 'success', text: `✓ Đã xuất file CSV bảng lương kỳ ${selectedPeriod} thành công!` })
      } catch (fallbackErr: any) {
        setFeedbackMessage({ type: 'error', text: `Lỗi xuất file CSV: ${err.message}` })
      }
    }
  }

  // 9. Export Annual Excel
  const handleExportAnnualExcel = async () => {
    try {
      const empId = selectedAnnualEmployeeId || selectedPayroll?.employee_id || user?.employee_id
      const blob = await payrollApi.exportAnnualExcel(selectedYear, empId || undefined)
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      const empCode = annualData?.employee?.employee_code || (empId ? `NV${empId}` : 'Toan_Chuoi')
      a.download = `Bang_Luong_Nam_${selectedYear}_${empCode}.xlsx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      window.URL.revokeObjectURL(url)
      setFeedbackMessage({ type: 'success', text: `✓ Đã xuất file Excel bảng lương năm ${selectedYear} thành công!` })
    } catch (err: any) {
      setFeedbackMessage({ type: 'error', text: `Lỗi xuất file Excel năm: ${err.message}` })
    }
  }

  // Danh sách nhân viên cho combobox tìm kiếm & chọn nhanh ở Bảng lương tháng
  const employeeLookupMap = useMemo(
    () => new Map(annualEmployees.map(e => [e.employee_id, e])),
    [annualEmployees],
  )

  const setSelectedFilterEmployeeId = (id: number | null) => {
    const next = new URLSearchParams(searchParams)
    if (id === null) next.delete('employee_id')
    else next.set('employee_id', String(id))
    setSearchParams(next, { replace: true })
  }

  const monthlyEmployeeOptions = useMemo(() => {
    if (payrolls.length > 0) {
      return payrolls.map(p => {
        const emp = employeeLookupMap.get(p.employee_id)
        return {
          employee_id: p.employee_id,
          employee_code: p.employee_code || emp?.employee_code || `NV-${p.employee_id}`,
          full_name: p.employee_name || emp?.full_name || '',
          department_name: emp?.department_name || p.store_name || 'Trụ sở',
          position_name: p.position_name || emp?.position_name || 'Nhân viên',
          store_name: p.store_name || emp?.store_name || '',
          phone: emp?.phone || '',
          payment_status: p.payment_status,
        }
      })
    }
    return annualEmployees
  }, [payrolls, annualEmployees, employeeLookupMap])

  const storeOptions = useMemo(() => {
    const set = new Set<string>()
    payrolls.forEach(p => {
      if (p.store_name) set.add(p.store_name)
    })
    return Array.from(set).sort((a, b) => a.localeCompare(b, 'vi'))
  }, [payrolls])

  const positionOptions = useMemo(() => {
    const set = new Set<string>()
    payrolls.forEach(p => {
      if (p.position_name) set.add(p.position_name)
    })
    return Array.from(set).sort((a, b) => a.localeCompare(b, 'vi'))
  }, [payrolls])

  const payrollSearchFields = useMemo<SearchField[]>(() => [
    { key: 'employee_name', label: 'Họ và tên nhân viên', type: 'text', group: 'Thông tin nhân sự', placeholder: 'VD: Trần Thị Bình' },
    { key: 'employee_code', label: 'Mã nhân viên', type: 'text', group: 'Thông tin nhân sự', placeholder: 'VD: TZ-002' },
    {
      key: 'store_name',
      label: 'Cửa hàng / Chi nhánh',
      type: storeOptions.length > 0 ? 'select' : 'text',
      group: 'Thông tin nhân sự',
      placeholder: 'VD: TechZone Quận 1',
      options: storeOptions.map(s => ({ label: s, value: s })),
    },
    {
      key: 'position_name',
      label: 'Chức vụ',
      type: positionOptions.length > 0 ? 'select' : 'text',
      group: 'Thông tin nhân sự',
      placeholder: 'VD: Nhân viên bán hàng',
      options: positionOptions.map(pos => ({ label: pos, value: pos })),
    },
    { key: 'department_name', label: 'Phòng ban', type: 'text', group: 'Thông tin nhân sự', placeholder: 'VD: Kinh doanh' },
    { key: 'actual_working_days', label: 'Ngày công thực tế', type: 'number', group: 'Ngày công & Chấm công', placeholder: 'VD: 24' },
    { key: 'paid_leave_days', label: 'Ngày nghỉ phép có lương', type: 'number', group: 'Ngày công & Chấm công', placeholder: 'VD: 2' },
    {
      key: 'has_maternity_leave',
      label: 'Nghỉ thai sản (BHXH)',
      type: 'select',
      group: 'Ngày công & Chấm công',
      placeholder: '',
      options: [
        { label: 'Có nghỉ thai sản', value: 'YES' },
        { label: 'Không nghỉ thai sản', value: 'NO' },
      ],
    },
    { key: 'maternity_leave_days', label: 'Số ngày nghỉ thai sản', type: 'number', group: 'Ngày công & Chấm công', placeholder: 'VD: 14' },
    { key: 'unpaid_leave_days', label: 'Ngày nghỉ không lương', type: 'number', group: 'Ngày công & Chấm công', placeholder: 'VD: 1' },
    { key: 'absent_days', label: 'Ngày vắng không phép', type: 'number', group: 'Ngày công & Chấm công', placeholder: 'VD: 0' },
    { key: 'unworked_hours', label: 'Số giờ thiếu công', type: 'number', group: 'Ngày công & Chấm công', placeholder: 'VD: 8' },
    { key: 'attendance_approved_overtime_hours', label: 'Số giờ OT đã duyệt', type: 'number', group: 'Ngày công & Chấm công', placeholder: 'VD: 4' },
    { key: 'contract_salary', label: 'Lương hợp đồng', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 10000000' },
    { key: 'actual_base_salary', label: 'Lương cơ bản thực tế', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 9000000' },
    { key: 'gross_income', label: 'Tổng thu nhập (GROSS)', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 15000000' },
    { key: 'net_salary', label: 'Thực lĩnh (NET)', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 13500000' },
    { key: 'total_allowances', label: 'Tổng phụ cấp', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 1500000' },
    { key: 'bonus_amount', label: 'Tổng tiền thưởng', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 2000000' },
    { key: 'commission_amount', label: 'Hoa hồng doanh số', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 1000000' },
    { key: 'overtime_salary', label: 'Tiền lương tăng ca (OT)', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 500000' },
    { key: 'maternity_bhxh_benefit', label: 'Trợ cấp thai sản (BHXH)', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 8700000' },
    { key: 'total_insurance', label: 'Trích nộp bảo hiểm (10.5%)', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 1050000' },
    { key: 'penalty_deduction', label: 'Tiền phạt đi trễ', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 50000' },
  { key: 'absent_penalty_deduction', label: 'Tiền phạt vắng không phép', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 100000' },
    { key: 'total_deduction', label: 'Tổng giảm trừ', type: 'number', group: 'Thu nhập & Khấu trừ (VNĐ)', placeholder: 'VD: 1200000' },
    {
      key: 'payment_status',
      label: 'Trạng thái phiếu lương',
      type: 'select',
      group: 'Trạng thái',
      placeholder: '',
      options: [
        { label: 'Bản nháp (DRAFT)', value: 'DRAFT' },
        { label: 'Cần tính lại', value: 'NEEDS_RECALCULATION' },
        { label: 'Đã duyệt (CONFIRMED)', value: 'CONFIRMED' },
        { label: 'Đã chi trả (PAID)', value: 'PAID' },
      ],
    },
  ], [storeOptions, positionOptions])

  // Filtered payrolls
  const filteredPayrolls = useMemo(() => {
    return payrolls.filter(p => {
      const matchSelectedEmployee = selectedFilterEmployeeId
        ? p.employee_id === selectedFilterEmployeeId
        : true

      const matchSearch = searchTerm
        ? (p.employee_name?.toLowerCase().includes(searchTerm.toLowerCase()) ||
           p.employee_code?.toLowerCase().includes(searchTerm.toLowerCase()) ||
           p.store_name?.toLowerCase().includes(searchTerm.toLowerCase()))
        : true

      const matchStore = storeFilter === 'all' ? true : p.store_name === storeFilter
      const matchPosition = positionFilter === 'all' ? true : p.position_name === positionFilter
      const matchStatus = statusFilter === 'all' ? true : p.payment_status === statusFilter

      if (!matchSelectedEmployee || !matchSearch || !matchStore || !matchPosition || !matchStatus) {
        return false
      }

      if (advancedSearch.length > 0) {
        const emp = employeeLookupMap.get(p.employee_id)
        const enrichedRow: Record<string, unknown> = {
          ...p,
          department_name: emp?.department_name || '',
          has_maternity_leave: ((p.maternity_leave_days || 0) > 0 || (p.maternity_bhxh_benefit || 0) > 0) ? 'YES' : 'NO',
        }
        return matchesSearchConditions(enrichedRow, advancedSearch, payrollSearchFields, searchMatchMode)
      }

      return true
    })
  }, [
    payrolls,
    selectedFilterEmployeeId,
    searchTerm,
    storeFilter,
    positionFilter,
    statusFilter,
    advancedSearch,
    searchMatchMode,
    payrollSearchFields,
    employeeLookupMap,
  ])
  const { pageItems: pagedPayrolls, paginationProps } = useClientPagination(
    filteredPayrolls,
    `${selectedPeriod}|${selectedFilterEmployeeId}|${searchTerm}|${storeFilter}|${positionFilter}|${statusFilter}|${searchMatchMode}|${JSON.stringify(advancedSearch)}`,
  )

  // Quick Metrics
  const metrics = useMemo(() => {
    const totalGross = payrolls.reduce((sum, p) => sum + (p.gross_income || 0), 0)
    const totalNet = payrolls.reduce((sum, p) => sum + (p.net_salary || 0), 0)
    const totalInsurance = payrolls.reduce((sum, p) => sum + (p.total_insurance || 0), 0)
    const paidCount = payrolls.filter(p => p.payment_status === 'PAID').length
    const confirmedCount = payrolls.filter(p => p.payment_status === 'CONFIRMED').length
    const draftCount = payrolls.filter(p => p.payment_status === 'DRAFT').length
    const needsRecalculationCount = payrolls.filter(p => p.payment_status === 'NEEDS_RECALCULATION').length
    const totalEmployees = payrolls.length

    return {
      totalGross,
      totalNet,
      totalInsurance,
      paidCount,
      confirmedCount,
      draftCount,
      needsRecalculationCount,
      totalEmployees,
      completionRate: totalEmployees > 0 ? Math.round((paidCount / totalEmployees) * 100) : 0,
    }
  }, [payrolls])

  // Current active employee's personal payroll for non-manager view
  const myPayroll = useMemo(() => {
    return payrolls.find(p => p.employee_id === user?.employee_id) || payrolls[0] || null
  }, [payrolls, user?.employee_id])

  const insuranceRatesSummary = useMemo(() => extractInsuranceRatesSummary(payrolls), [payrolls])

  return (
    <div className="page-container">
      {/* Toast Feedback */}
      {feedbackMessage && (
        <div
          className={`alert ${feedbackMessage.type === 'success' ? 'alert-success' : 'alert-danger'}`}
          style={{ marginBottom: '16px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            {feedbackMessage.type === 'success' ? Icons.checkCircle : Icons.alertCircle}
            <span>{feedbackMessage.text}</span>
          </div>
          <button
            className="modal-close"
            onClick={() => setFeedbackMessage(null)}
            title="Đóng thông báo"
            style={{ padding: '4px' }}
          >
            {Icons.close}
          </button>
        </div>
      )}

      {/* Page Header Synchronized with System Standards */}
      <div className="page-header no-print" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '16px' }}>
        <div>
          <h1 className="page-title">Quản lý bảng lương</h1>
          <p style={{ color: 'var(--text-secondary)', fontSize: '0.9rem', marginTop: '4px' }}>
            Tính lương tự động, trích nộp bảo hiểm 10.5% và khấu trừ nghỉ phép toàn chuỗi cửa hàng
          </p>
        </div>

        {/* 2 Centered Balanced Tabs: Tháng & Năm */}
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
          <div className="payroll-segmented-tabs" style={{ margin: 0 }}>
            <button
              type="button"
              className={`payroll-tab-button ${activeTab === 'monthly' ? 'active' : ''}`}
              onClick={() => setActiveTab('monthly')}
            >
              {Icons.calendar}
              <span>Bảng lương tháng</span>
            </button>
            <button
              type="button"
              className={`payroll-tab-button ${activeTab === 'annual' ? 'active' : ''}`}
              onClick={() => {
                setActiveTab('annual')
                if (selectedPayroll?.employee_id) {
                  setSelectedAnnualEmployeeId(selectedPayroll.employee_id)
                }
              }}
            >
              {Icons.chart}
              <span>Bảng lương năm</span>
            </button>
          </div>
        </div>
      </div>

      {/* ========================================================================= */}
      {/* TAB 1: BẢNG LƯƠNG THÁNG */}
      {/* ========================================================================= */}
      {activeTab === 'monthly' && (
        <div className="no-print" style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
          {/* Sub Toolbar: Month Selector & Batch Actions */}
          <div className="card" style={{ padding: '12px 18px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
            {/* Left Zone: Period Selector & Regulation Settings */}
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
              <MonthPicker
                value={selectedPeriod}
                label="Kỳ tính lương"
                inline
                onChange={handleSelectPeriod}
              />

              {lastCalculatedAt ? (
                <div
                  title="Thời gian tính lương toàn kỳ gần nhất"
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '5px',
                    fontSize: '12px',
                    color: 'var(--text-secondary)',
                    backgroundColor: 'var(--surface-subtle)',
                    padding: '4px 8px',
                    borderRadius: '6px',
                    border: '1px solid var(--border-subtle)',
                  }}
                >
                  <span style={{ color: 'var(--status-success)', fontSize: '10px' }}>●</span>
                  <span>Tính gần nhất: <strong>{new Date(lastCalculatedAt).toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', second: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric' })}</strong></span>
                </div>
              ) : (
                <span style={{ fontSize: '12px', color: 'var(--text-tertiary)', fontStyle: 'italic' }}>
                  (Chưa tính kỳ này)
                </span>
              )}

              <button
                type="button"
                className="btn btn-secondary btn-icon"
                onClick={() => {
                  setPayrollRegulationInitialTab('settings')
                  setIsPayrollRegulationOpen(true)
                }}
                title="Quy chế & Cài đặt lương (Tham số, Thưởng, Công chuẩn, Chấm công)"
                aria-label="Quy chế & Cài đặt lương"
              >
                {Icons.settings}
              </button>

              {importStatus && importStatus.override_count > 0 && (
                <div
                  title="Kỳ lương đang áp dụng dữ liệu nhập đè từ file Excel"
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                    padding: '4px 10px',
                    borderRadius: '8px',
                    backgroundColor: 'var(--status-info-bg)',
                    border: '1px solid var(--status-info-border)',
                    color: 'var(--status-info)',
                    fontSize: '12px',
                    fontWeight: 500,
                  }}
                >
                  <span style={{ display: 'inline-flex', alignItems: 'center' }}>{Icons.info}</span>
                  <span>
                    Đang áp dụng dữ liệu import · <strong>{importStatus.override_count} NV</strong>
                    {importStatus.batches && importStatus.batches.length > 0 && (
                      <> · đợt #{importStatus.batches[0].batch_id}{importStatus.batches[0].created_at ? ` lúc ${new Date(importStatus.batches[0].created_at).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })}` : ''}</>
                    )}
                  </span>
                </div>
              )}
            </div>

            {/* Right Zone: Core Actions & Utilities */}
            <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
              {canRunPayroll && (
                <div style={{ display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' }}>
                  <button
                    className="btn btn-primary"
                    onClick={() => setConfirmation({ message: `Tính bảng lương kỳ ${selectedPeriod} theo OT đã duyệt?`, action: handleRunPayroll })}
                    disabled={actionLoading}
                    title="Tính bảng lương nháp theo dữ liệu chấm công và OT"
                  >
                    {Icons.clock}
                    <span>{actionLoading ? 'Đang tính...' : 'Tính lương nháp'}</span>
                  </button>

                  <button
                    className="btn btn-secondary"
                    onClick={requestConfirmAll}
                    disabled={actionLoading || (metrics.draftCount === 0 && metrics.needsRecalculationCount === 0)}
                    title="Kiểm tra và duyệt bảng lương"
                  >
                    {Icons.check}
                    <span>Duyệt</span>
                  </button>

                  <button
                    className="btn btn-secondary"
                    onClick={() => setConfirmation({ message: `Xác nhận đã chi trả các phiếu được duyệt kỳ ${selectedPeriod}?`, action: handlePayAll })}
                    disabled={actionLoading || metrics.confirmedCount === 0}
                    title={metrics.confirmedCount === 0 ? 'Cần có phiếu lương đã duyệt để chi trả' : 'Xác nhận đã chi trả chuyển khoản'}
                  >
                    {Icons.dollar}
                    <span>Chi trả</span>
                  </button>

                  <button
                    className="btn btn-secondary btn-icon"
                    onClick={() => setReopenDialogOpen(true)}
                    disabled={actionLoading || (metrics.paidCount === 0 && metrics.confirmedCount === 0)}
                    title={`Mở lại toàn kỳ ${selectedPeriod} để rà soát Attendance và tính lại`}
                    aria-label="Mở lại kỳ lương"
                  >
                    {Icons.undo}
                  </button>

                  {!(metrics.confirmedCount > 0 || metrics.paidCount > 0) && (
                    <>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => setImportDialogOpen(true)}
                        disabled={actionLoading}
                        title="Nhập công thực tế và các khoản phụ cấp/thưởng/phạt bổ sung từ file Excel"
                      >
                        {Icons.upload}
                        <span>Nhập Excel</span>
                      </button>

                      {importStatus && importStatus.override_count > 0 && (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ color: 'var(--status-warning)', borderColor: 'var(--status-warning-border)' }}
                          onClick={() => setConfirmation({
                            message: `Khôi phục chấm công gốc kỳ ${selectedPeriod}? Toàn bộ ${importStatus.override_count} nhân viên đang áp dụng dữ liệu import sẽ được chuyển về chấm công máy và tính lại bảng lương.`,
                            action: handleRevertImport,
                          })}
                          disabled={actionLoading}
                          title="Hủy dữ liệu import và tính lại bảng lương theo chấm công máy"
                        >
                          {Icons.undo}
                          <span>Khôi phục gốc</span>
                        </button>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Visual Divider */}
              <div style={{ width: '1px', height: '22px', backgroundColor: 'var(--border-default)', margin: '0 2px' }} />

              {/* Export Utilities (Clean Icon Buttons) */}
              <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                <button
                  className="btn btn-secondary btn-icon"
                  onClick={handleExportExcel}
                  title="Xuất bảng lương tháng ra file Excel (.xlsx)"
                  aria-label="Xuất file Excel"
                >
                  {Icons.fileText}
                </button>
                <button
                  className="btn btn-secondary btn-icon"
                  onClick={handleExportCsv}
                  title="Xuất bảng lương ra file CSV"
                  aria-label="Xuất file CSV"
                  style={{ fontSize: '11px', fontWeight: 700, letterSpacing: '-0.3px' }}
                >
                  CSV
                </button>
              </div>
            </div>
          </div>

          {skippedEmployees.length > 0 && (
            <div
              style={{
                background: 'var(--status-warning-bg, rgba(245, 158, 11, 0.08))',
                border: '1px solid var(--status-warning-border, rgba(245, 158, 11, 0.35))',
                borderLeft: '4px solid var(--status-warning, #f59e0b)',
                borderRadius: 'var(--radius-md, 8px)',
                padding: '14px 16px',
                display: 'flex',
                flexDirection: 'column',
                gap: '10px',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '10px', color: 'var(--text-primary)', fontWeight: 600, fontSize: '13.5px' }}>
                  <span
                    style={{
                      width: '28px',
                      height: '28px',
                      borderRadius: '6px',
                      background: 'var(--surface-card)',
                      border: '1px solid var(--status-warning-border, rgba(245, 158, 11, 0.35))',
                      color: 'var(--status-warning, #d97706)',
                      display: 'inline-flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      flexShrink: 0,
                    }}
                  >
                    {Icons.alertTriangle}
                  </span>
                  <span>
                    Bỏ qua <strong>{skippedEmployees.length}</strong> nhân sự do chưa có hợp đồng lao động hiệu lực trong kỳ:
                  </span>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary btn-icon btn-sm"
                  onClick={() => setSkippedEmployees([])}
                  title="Đóng cảnh báo"
                  aria-label="Đóng cảnh báo"
                  style={{ width: '28px', height: '28px', flexShrink: 0 }}
                >
                  {Icons.close}
                </button>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                {skippedEmployees.map((emp, i) => {
                  const empSearchUrl = `/employees?search=${encodeURIComponent(emp.employee_code || emp.employee_name || '')}`
                  const contractUrl = emp.employee_id
                    ? `/contracts?employee_id=${emp.employee_id}${emp.employee_code ? `&search=${encodeURIComponent(emp.employee_code)}` : ''}`
                    : `/contracts${emp.employee_code ? `?search=${encodeURIComponent(emp.employee_code)}` : ''}`

                  return (
                    <div
                      key={emp.employee_id || i}
                      onClick={() => navigate(empSearchUrl)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          navigate(empSearchUrl)
                        }
                      }}
                      title={`Nhấn để chuyển đến trang Hồ sơ nhân sự của ${emp.employee_name}`}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        flexWrap: 'wrap',
                        gap: '8px',
                        padding: '8px 12px',
                        borderRadius: 'var(--radius-sm, 6px)',
                        background: 'var(--surface-card)',
                        border: '1px solid var(--border-default)',
                        fontSize: '12.5px',
                        cursor: 'pointer',
                        transition: 'border-color 0.15s ease, background-color 0.15s ease',
                      }}
                      onMouseEnter={(e) => {
                        e.currentTarget.style.borderColor = 'var(--brand-primary, #2563eb)'
                        e.currentTarget.style.backgroundColor = 'var(--surface-subtle)'
                      }}
                      onMouseLeave={(e) => {
                        e.currentTarget.style.borderColor = 'var(--border-default)'
                        e.currentTarget.style.backgroundColor = 'var(--surface-card)'
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                        <span style={{ color: 'var(--brand-primary, #2563eb)', display: 'inline-flex', alignItems: 'center' }}>
                          {Icons.user}
                        </span>
                        <span
                          style={{
                            fontFamily: 'var(--font-mono)',
                            fontSize: '11.5px',
                            fontWeight: 700,
                            padding: '2px 6px',
                            borderRadius: '4px',
                            background: 'var(--surface-subtle)',
                            border: '1px solid var(--border-default)',
                            color: 'var(--brand-primary, #2563eb)',
                          }}
                        >
                          {emp.employee_code}
                        </span>
                        <strong style={{ color: 'var(--text-primary)', textDecoration: 'underline', textUnderlineOffset: '3px' }}>
                          {emp.employee_name}
                        </strong>
                        <span style={{ color: 'var(--text-secondary)' }}>
                          ({emp.position_name || 'Nhân viên'})
                        </span>
                      </div>

                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          navigate(contractUrl)
                        }}
                        title={`Nhấn để chuyển đến trang Quản lý hợp đồng của ${emp.employee_name}`}
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '6px',
                          fontSize: '12px',
                          fontWeight: 600,
                          color: 'var(--status-warning, #d97706)',
                          background: 'var(--status-warning-bg, rgba(245, 158, 11, 0.1))',
                          border: '1px solid var(--status-warning-border, rgba(245, 158, 11, 0.35))',
                          borderRadius: '6px',
                          padding: '3px 9px',
                          cursor: 'pointer',
                          textDecoration: 'underline',
                          textUnderlineOffset: '2px',
                        }}
                      >
                        <span style={{ display: 'inline-flex', alignItems: 'center' }}>{Icons.fileText}</span>
                        <span>{emp.error_reason || emp.reason || 'Chưa có hợp đồng hiệu lực'}</span>
                      </button>
                    </div>
                  )
                })}
              </div>

              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  fontSize: '12.5px',
                  color: 'var(--text-secondary)',
                  paddingTop: '2px',
                }}
              >
                <span style={{ color: 'var(--status-warning, #d97706)', display: 'inline-flex', alignItems: 'center', flexShrink: 0 }}>
                  {Icons.info}
                </span>
                <span>
                  <strong>Gợi ý:</strong> Vui lòng vào trang{' '}
                  <button
                    type="button"
                    onClick={() =>
                      navigate(
                        skippedEmployees.length === 1 && skippedEmployees[0]?.employee_code
                          ? `/employees?search=${encodeURIComponent(skippedEmployees[0].employee_code)}`
                          : '/employees'
                      )
                    }
                    style={{
                      background: 'none',
                      border: 'none',
                      padding: 0,
                      color: 'var(--brand-primary, #2563eb)',
                      fontWeight: 700,
                      textDecoration: 'underline',
                      cursor: 'pointer',
                      fontSize: 'inherit',
                      fontFamily: 'inherit',
                    }}
                  >
                    Hồ sơ nhân sự
                  </button>
                  {' / '}
                  <button
                    type="button"
                    onClick={() =>
                      navigate(
                        skippedEmployees.length === 1 && skippedEmployees[0]?.employee_id
                          ? `/contracts?employee_id=${skippedEmployees[0].employee_id}`
                          : '/contracts'
                      )
                    }
                    style={{
                      background: 'none',
                      border: 'none',
                      padding: 0,
                      color: 'var(--brand-primary, #2563eb)',
                      fontWeight: 700,
                      textDecoration: 'underline',
                      cursor: 'pointer',
                      fontSize: 'inherit',
                      fontFamily: 'inherit',
                    }}
                  >
                    Quản lý hợp đồng
                  </button>
                  {' '}để ký hoặc kích hoạt{' '}
                  <button
                    type="button"
                    onClick={() =>
                      navigate(
                        skippedEmployees.length === 1 && skippedEmployees[0]?.employee_id
                          ? `/contracts?employee_id=${skippedEmployees[0].employee_id}`
                          : '/contracts'
                      )
                    }
                    style={{
                      background: 'none',
                      border: 'none',
                      padding: 0,
                      color: 'var(--brand-primary, #2563eb)',
                      fontWeight: 600,
                      textDecoration: 'underline',
                      cursor: 'pointer',
                      fontSize: 'inherit',
                      fontFamily: 'inherit',
                    }}
                  >
                    hợp đồng
                  </button>
                  {' '}cho nhân viên, sau đó bấm <strong>Tính lại</strong> hoặc chạy lại kỳ lương.
                </span>
              </div>
            </div>
          )}

          {isSyncNeeded && (
            <div style={{
              background: 'var(--surface-subtle)',
              border: '1px solid var(--border-subtle)',
              borderRadius: 'var(--radius-md, 6px)',
              padding: '10px 14px',
              margin: '12px 0',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '12px'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--text-primary)', fontSize: '12.5px' }}>
                <span style={{ color: 'var(--status-warning, #d97706)', display: 'flex', alignItems: 'center' }}>
                  {Icons.alertTriangle}
                </span>
                <div>
                  <strong>Cảnh báo lệch công chuẩn:</strong> Quy chế hiện tại là <strong>{workingDaysInfo?.applied_standard_days} ngày</strong>, các phiếu lương nháp đang tính theo <strong>{draftStandardDays ?? workingDaysInfo?.draft_standard_days} ngày</strong>. Vui lòng tính lại để đồng bộ.
                </div>
              </div>
              {canRunPayroll && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setConfirmation({
                    message: `Tính lại bảng lương kỳ ${selectedPeriod} để đồng bộ công chuẩn (${workingDaysInfo?.applied_standard_days} ngày)?`,
                    action: handleRunPayroll
                  })}
                  disabled={actionLoading}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px',
                    height: '28px',
                    fontSize: '11.5px',
                    whiteSpace: 'nowrap'
                  }}
                >
                  {Icons.refresh}
                  Tính lại
                </button>
              )}
            </div>
          )}


          {/* 4 Balanced Stat Cards for the Month */}
          <div className="stat-grid-4">
            <StatCard
              icon={Icons.wallet}
              iconColor="blue"
              label="Tổng quỹ lương GROSS"
              value={formatCurrency(metrics.totalGross)}
              footerNote={`Kỳ ${selectedPeriod} (${metrics.totalEmployees} nhân sự)`}
            />
            <StatCard
              icon={Icons.dollar}
              iconColor="green"
              label="Tổng thực chi NET"
              value={formatCurrency(metrics.totalNet)}
              footerNote={`Tỷ lệ chi trả: ${metrics.completionRate}% hoàn tất`}
            />
            <StatCard
              icon={Icons.shield}
              iconColor="amber"
              label={insuranceRatesSummary.label}
              value={formatCurrency(metrics.totalInsurance)}
              footerNote={insuranceRatesSummary.footerNote}
            />
            <StatCard
              icon={Icons.users}
              iconColor="blue"
              label="Tiến độ duyệt & chi trả"
              value={`${metrics.paidCount + metrics.confirmedCount} / ${metrics.totalEmployees}`}
              footerNote={`Nháp: ${metrics.draftCount} | Cần tính lại: ${metrics.needsRecalculationCount} | Duyệt: ${metrics.confirmedCount} | Trả: ${metrics.paidCount}`}
            />
          </div>

          {/* MAIN VIEW: MANAGER/HR TABLE OR REGULAR EMPLOYEE SUMMARY CARD */}
          {canManage ? (
            <div className={`mypayslip-layout ${isDetailOpen ? 'has-subform' : 'is-full-width'}`}>
              {/* CỘT TRÁI (MAIN PANE): BẢNG QUẢN LÝ LƯƠNG NHÂN SỰ */}
              <div className="mypayslip-main-pane">
                <div className="card" style={{ overflow: 'hidden' }}>
                  {/* Search & Filter Toolbar (Adaptive for Full-Width & Split Main-Subform) */}
                  <div
                    className="card-header"
                    style={{
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '10px',
                      padding: isDetailOpen ? '12px 14px' : '14px 18px',
                    }}
                  >
                    {/* Dòng 1: Thanh công cụ phẳng trên cùng 1 hàng, không bị rớt dòng lệch lạc */}
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: '8px',
                        flexWrap: isDetailOpen ? 'nowrap' : 'wrap',
                        width: '100%',
                      }}
                    >
                      {/* Combobox vừa tìm kiếm vừa chọn nhân viên giống Bảng lương năm */}
                      <div
                        style={{
                          flex: isDetailOpen ? '1 1 180px' : '0 1 250px',
                          width: isDetailOpen ? undefined : '250px',
                          minWidth: '180px',
                        }}
                      >
                        <EmployeeSearchSelect
                          employees={monthlyEmployeeOptions}
                          value={selectedFilterEmployeeId}
                          onChange={setSelectedFilterEmployeeId}
                          fallbackEmployee={selectedFilterEmployeeId === null ? undefined : employeeLookupMap.get(selectedFilterEmployeeId)}
                          placeholder={
                            loadingAnnualEmployees && payrolls.length === 0
                              ? 'Đang tải nhân sự...'
                              : 'Tìm & chọn nhân sự (tên, mã NV...)'
                          }
                          clearable={true}
                          compact={true}
                          clearOptionLabel="Tất cả nhân sự trong kỳ"
                          getItemBadge={(emp) => {
                            if (!emp.payment_status) return null
                            return {
                              text: getStatusLabel(emp.payment_status),
                              color:
                                emp.payment_status === 'PAID'
                                  ? 'var(--status-success)'
                                  : emp.payment_status === 'CONFIRMED'
                                    ? 'var(--status-info)'
                                    : emp.payment_status === 'NEEDS_RECALCULATION'
                                      ? 'var(--status-warning)'
                                      : 'var(--text-secondary)',
                              backgroundColor:
                                emp.payment_status === 'PAID'
                                  ? 'var(--status-success-bg)'
                                  : emp.payment_status === 'CONFIRMED'
                                    ? 'var(--status-info-bg)'
                                    : emp.payment_status === 'NEEDS_RECALCULATION'
                                      ? 'var(--status-warning-bg)'
                                      : 'var(--surface-ground)',
                            }
                          }}
                        />
                      </div>

                      {!isDetailOpen && storeOptions.length > 1 && (
                        <select
                          className="form-select"
                          value={storeFilter}
                          onChange={(e) => setStoreFilter(e.target.value)}
                          style={{
                            width: '160px',
                            maxWidth: '165px',
                            flex: '0 1 160px',
                            height: '36px',
                            fontSize: '13px',
                            padding: '0 28px 0 10px',
                            textOverflow: 'ellipsis',
                            overflow: 'hidden',
                            whiteSpace: 'nowrap',
                          }}
                          aria-label="Lọc theo cửa hàng"
                        >
                          <option value="all">Tất cả cửa hàng</option>
                          {storeOptions.map(store => (
                            <option key={store} value={store}>
                              {store}
                            </option>
                          ))}
                        </select>
                      )}

                      {!isDetailOpen && positionOptions.length > 1 && (
                        <select
                          className="form-select"
                          value={positionFilter}
                          onChange={(e) => setPositionFilter(e.target.value)}
                          style={{
                            width: '155px',
                            maxWidth: '160px',
                            flex: '0 1 155px',
                            height: '36px',
                            fontSize: '13px',
                            padding: '0 28px 0 10px',
                            textOverflow: 'ellipsis',
                            overflow: 'hidden',
                            whiteSpace: 'nowrap',
                          }}
                          aria-label="Lọc theo chức vụ"
                        >
                          <option value="all">Tất cả chức vụ</option>
                          {positionOptions.map(pos => (
                            <option key={pos} value={pos}>
                              {pos}
                            </option>
                          ))}
                        </select>
                      )}

                      {!isDetailOpen && (
                        <select
                          className="form-select"
                          value={statusFilter}
                          onChange={(e) => setStatusFilter(e.target.value as any)}
                          style={{
                            width: '155px',
                            maxWidth: '160px',
                            flex: '0 1 155px',
                            height: '36px',
                            fontSize: '13px',
                            padding: '0 28px 0 10px',
                            textOverflow: 'ellipsis',
                            overflow: 'hidden',
                            whiteSpace: 'nowrap',
                          }}
                          aria-label="Lọc theo trạng thái phiếu lương"
                        >
                          <option value="all">Tất cả trạng thái</option>
                          <option value="DRAFT">Bản nháp (DRAFT)</option>
                          <option value="NEEDS_RECALCULATION">Cần tính lại</option>
                          <option value="CONFIRMED">Đã duyệt (CONFIRMED)</option>
                          <option value="PAID">Đã chi trả (PAID)</option>
                        </select>
                      )}

                      <button
                        type="button"
                        className={`btn ${advancedSearch.length > 0 ? 'btn-primary' : 'btn-secondary'}`}
                        onClick={handleOpenAdvancedSearch}
                        title="Tìm kiếm & lọc nâng cao bảng lương (tự động đóng chi tiết đang mở)"
                        style={{ height: '36px', padding: '0 12px', fontSize: '12.5px', flexShrink: 0 }}
                      >
                        {Icons.filter}
                        <span>Lọc nâng cao</span>
                        {advancedSearch.length > 0 && (
                          <span className="search-count-badge">
                            {advancedSearch.length}
                          </span>
                        )}
                      </button>

                      {(selectedFilterEmployeeId !== null || searchTerm || storeFilter !== 'all' || positionFilter !== 'all' || statusFilter !== 'all' || advancedSearch.length > 0) && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => {
                            setSelectedFilterEmployeeId(null)
                            setSearchTerm('')
                            setStoreFilter('all')
                            setPositionFilter('all')
                            setStatusFilter('all')
                            setAdvancedSearch([])
                          }}
                          title="Đặt lại toàn bộ bộ lọc"
                          style={{ height: '36px', padding: '0 10px', fontSize: '12.5px', flexShrink: 0 }}
                        >
                          {Icons.undo}
                          {!isDetailOpen && <span>Đặt lại</span>}
                        </button>
                      )}

                      <div
                        style={{
                          fontSize: '12.5px',
                          color: 'var(--text-secondary)',
                          whiteSpace: 'nowrap',
                          marginLeft: 'auto',
                          paddingLeft: '8px',
                          borderLeft: '1px solid var(--border-default)',
                          flexShrink: 0,
                        }}
                      >
                        Hiển thị <strong>{filteredPayrolls.length}</strong> / {payrolls.length} {!isDetailOpen && 'nhân sự'}
                      </div>
                    </div>

                    {/* Dòng 2 (Chỉ hiển thị khi đang mở Main-Subform: chia 3 cột đều nhau 100% cân đối) */}
                    {isDetailOpen && (
                      <div
                        style={{
                          display: 'grid',
                          gridTemplateColumns: `repeat(${(storeOptions.length > 1 ? 1 : 0) + (positionOptions.length > 1 ? 1 : 0) + 1}, minmax(0, 1fr))`,
                          gap: '8px',
                          width: '100%',
                        }}
                      >
                        {storeOptions.length > 1 && (
                          <select
                            className="form-select"
                            value={storeFilter}
                            onChange={(e) => setStoreFilter(e.target.value)}
                            style={{
                              width: '100%',
                              minWidth: 0,
                              height: '34px',
                              fontSize: '12.5px',
                              padding: '0 24px 0 8px',
                              textOverflow: 'ellipsis',
                              overflow: 'hidden',
                              whiteSpace: 'nowrap',
                            }}
                            aria-label="Lọc theo cửa hàng"
                          >
                            <option value="all">Tất cả cửa hàng</option>
                            {storeOptions.map(store => (
                              <option key={store} value={store}>
                                {store}
                              </option>
                            ))}
                          </select>
                        )}

                        {positionOptions.length > 1 && (
                          <select
                            className="form-select"
                            value={positionFilter}
                            onChange={(e) => setPositionFilter(e.target.value)}
                            style={{
                              width: '100%',
                              minWidth: 0,
                              height: '34px',
                              fontSize: '12.5px',
                              padding: '0 24px 0 8px',
                              textOverflow: 'ellipsis',
                              overflow: 'hidden',
                              whiteSpace: 'nowrap',
                            }}
                            aria-label="Lọc theo chức vụ"
                          >
                            <option value="all">Tất cả chức vụ</option>
                            {positionOptions.map(pos => (
                              <option key={pos} value={pos}>
                                {pos}
                              </option>
                            ))}
                          </select>
                        )}

                        <select
                          className="form-select"
                          value={statusFilter}
                          onChange={(e) => setStatusFilter(e.target.value as any)}
                          style={{
                            width: '100%',
                            minWidth: 0,
                            height: '34px',
                            fontSize: '12.5px',
                            padding: '0 24px 0 8px',
                            textOverflow: 'ellipsis',
                            overflow: 'hidden',
                            whiteSpace: 'nowrap',
                          }}
                          aria-label="Lọc theo trạng thái phiếu lương"
                        >
                          <option value="all">Tất cả trạng thái</option>
                          <option value="DRAFT">Bản nháp (DRAFT)</option>
                          <option value="NEEDS_RECALCULATION">Cần tính lại</option>
                          <option value="CONFIRMED">Đã duyệt (CONFIRMED)</option>
                          <option value="PAID">Đã chi trả (PAID)</option>
                        </select>
                      </div>
                    )}
                  </div>

                  <AdvancedSearchFilterBar
                    conditions={advancedSearch}
                    matchMode={searchMatchMode}
                    fields={payrollSearchFields}
                    onEdit={handleOpenAdvancedSearch}
                    onClear={() => setAdvancedSearch([])}
                  />

                  {/* Table with Dynamic Columns (Compact when Subform is Open, Full when Closed) */}
                  <div style={{ overflowX: 'auto' }}>
                    {isLoading ? (
                      <div style={{ textAlign: 'center', padding: '48px', color: 'var(--text-secondary)' }}>
                        Đang tải dữ liệu bảng lương kỳ {selectedPeriod}...
                      </div>
                    ) : filteredPayrolls.length === 0 ? (
                      <div style={{ padding: '48px 24px' }}>
                        <EmptyState
                          icon={Icons.fileText}
                          title={payrolls.length > 0 ? 'Không có nhân sự phù hợp bộ lọc' : 'Chưa có dữ liệu bảng lương'}
                          description={
                            payrolls.length > 0
                              ? 'Không tìm thấy phiếu lương nào khớp với từ khóa hoặc bộ lọc trạng thái hiện tại.'
                              : `Kỳ ${selectedPeriod} chưa có bản ghi phù hợp. Chọn 'Tính lương nháp' để tạo bảng lương.`
                          }
                        />
                      </div>
                    ) : (
                      <table className="table mypayslip-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px' }}>
                        <thead>
                          <tr style={{ background: 'var(--surface-subtle)', borderBottom: '1px solid var(--border-default)' }}>
                            <th style={{ padding: '12px 14px', textAlign: 'left' }}>Nhân viên</th>
                            <th style={{ padding: '12px 10px', textAlign: 'center' }}>Ngày công</th>
                            {!isDetailOpen && (
                              <th style={{ padding: '12px 12px', textAlign: 'right' }}>Lương HĐ</th>
                            )}
                            {!isDetailOpen && (
                              <th style={{ padding: '12px 12px', textAlign: 'right', color: 'var(--status-error)', fontWeight: 700 }}>Tổng giảm trừ</th>
                            )}
                            <th style={{ padding: '12px 14px', textAlign: 'right', fontWeight: 800, color: 'var(--status-success)' }}>THỰC LĨNH (NET)</th>
                            <th style={{ padding: '12px 10px', textAlign: 'center' }}>Trạng thái</th>
                            <th style={{ padding: '12px 14px', textAlign: 'center', width: '90px' }}>Thao tác</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pagedPayrolls.map((pr, idx) => {
                            const isSelected = selectedPayroll?.payroll_id === pr.payroll_id
                            return (
                              <tr
                                key={pr.payroll_id}
                                style={{
                                  borderBottom: '1px solid var(--border-subtle)',
                                  transition: 'background-color 0.15s ease',
                                }}
                                className={`table-row-hover mypayslip-row ${isSelected ? 'is-selected' : ''}`}
                                onClick={() => handleSelectPayroll(pr)}
                              >
                                {/* Nhân viên - Chỉ hiển thị tên theo yêu cầu */}
                                <td style={{ padding: '12px 14px' }}>
                                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                                    <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '4px 6px', minWidth: 0, flex: 1 }}>
                                      <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{pr.employee_name}</span>
                                      {((pr.maternity_leave_days || 0) > 0 || (pr.maternity_bhxh_benefit || 0) > 0) && (
                                        <span
                                          style={{
                                            fontSize: '10px',
                                            fontWeight: 600,
                                            padding: '1px 6px',
                                            borderRadius: '999px',
                                            backgroundColor: '#fce7f3',
                                            color: '#be185d',
                                            border: '1px solid #fbcfe8',
                                            whiteSpace: 'nowrap',
                                          }}
                                          title="Nhân sự hưởng chế độ thai sản căn cứ BHXH (Luật BHXH 2024)"
                                        >
                                          Thai sản BHXH
                                        </span>
                                      )}
                                    </div>
                                    {isSelected && (
                                      <span
                                        title="Đang xem chi tiết nhân sự này"
                                        style={{
                                          flexShrink: 0,
                                          display: 'inline-flex',
                                          alignItems: 'center',
                                          justifyContent: 'center',
                                          color: 'var(--primary-color, #2563eb)',
                                        }}
                                      >
                                        {Icons.eye}
                                      </span>
                                    )}
                                  </div>
                                </td>

                                {/* Ngày công */}
                                <td style={{ padding: '12px 10px', textAlign: 'center', fontFamily: 'var(--font-mono)' }}>
                                  <div>
                                    <strong>{pr.actual_working_days ?? '—'}</strong> / {pr.standard_working_days ?? '—'}
                                  </div>
                                  {((pr.paid_leave_days || 0) + (pr.holiday_paid_days || 0) + (pr.maternity_leave_days || 0)) > 0 && (
                                    <div style={{ fontSize: '10.5px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                                      {[
                                        (pr.paid_leave_days || 0) > 0 ? `+${pr.paid_leave_days} phép` : null,
                                        (pr.holiday_paid_days || 0) > 0 ? `+${pr.holiday_paid_days} lễ` : null,
                                        (pr.maternity_leave_days || 0) > 0 ? `+${pr.maternity_leave_days} TS` : null,
                                      ].filter(Boolean).join(' ')}
                                    </div>
                                  )}
                                </td>

                                {/* Lương HĐ (ẩn khi mở subform) */}
                                {!isDetailOpen && (
                                  <td style={{ padding: '12px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                    {formatCurrency(pr.contract_salary)}
                                  </td>
                                )}


                                {/* Tổng giảm trừ (ẩn khi mở subform) */}
                                {!isDetailOpen && (
                                  <td style={{ padding: '12px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)', color: 'var(--status-error)', fontWeight: 600 }}>
                                    -{formatCurrency(pr.total_deduction)}
                                  </td>
                                )}

                                {/* Thực lĩnh NET */}
                                <td style={{ padding: '12px 14px', textAlign: 'right', fontWeight: 800, color: 'var(--status-success)', fontSize: '13.5px', fontFamily: 'var(--font-mono)' }}>
                                  {formatCurrency(pr.net_salary)}
                                </td>

                                {/* Trạng thái */}
                                <td style={{ padding: '12px 10px', textAlign: 'center' }}>
                                  <span className={`badge ${getStatusBadgeClass(pr.payment_status)}`}>
                                    {getStatusLabel(pr.payment_status)}
                                  </span>
                                </td>

                                {/* Thao tác: Nút xem chi tiết icon con mắt + Nút dấu 3 chấm dọc mở menu gộp */}
                                <td style={{ padding: '12px 14px', textAlign: 'center', width: '90px' }}>
                                  <div style={{ display: 'flex', gap: '6px', justifyContent: 'center', alignItems: 'center' }}>
                                    {/* Nút xem chi tiết Subform */}
                                    <button
                                      type="button"
                                      className={`btn btn-icon btn-sm ${isSelected ? 'btn-primary' : 'btn-secondary'}`}
                                      onClick={(e) => {
                                        e.stopPropagation()
                                        if (isSelected) {
                                          handleClosePayrollDetail()
                                        } else {
                                          handleSelectPayroll(pr)
                                        }
                                      }}
                                      title={isSelected ? 'Đóng xem chi tiết' : 'Xem chi tiết phiếu lương'}
                                      aria-label="Xem chi tiết phiếu lương"
                                    >
                                      {Icons.eye}
                                    </button>

                                    {/* Nút dấu 3 chấm dọc gộp các thao tác (In, Điều chỉnh, Duyệt, Chi trả, Hoàn tác) */}
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-icon btn-sm"
                                      onClick={(e) => handleToggleMenu(e, pr.payroll_id, idx, pagedPayrolls.length)}
                                      title="Tùy chọn thao tác"
                                      aria-label="Tùy chọn thao tác"
                                    >
                                      {Icons.moreVertical}
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    )}
                  </div>
                  {!isLoading && filteredPayrolls.length > 0 && <TablePagination {...paginationProps} />}
                </div>
              </div>

              {/* CỘT PHẢI (SUBFORM PANE): CHI TIẾT BẢNG LƯƠNG NHÂN SỰ ĐANG CHỌN */}
              {isDetailOpen && selectedPayroll && (
                <div ref={subformPaneRef} className={`mypayslip-subform-pane ${isClosingPayroll ? 'is-closing' : ''}`}>
                  <div className="mypayslip-detail-card">
                    {/* Góc trên bên phải: Nút X đóng chi tiết với slide animation */}
                    <button
                      type="button"
                      className="mypayslip-corner-close-btn"
                      onClick={handleClosePayrollDetail}
                      title="Đóng xem chi tiết phiếu lương (quay về bảng đầy đủ)"
                      aria-label="Đóng chi tiết"
                    >
                      {Icons.x}
                    </button>

                    {/* Header Info */}
                    <div className="mypayslip-detail-header">
                      <div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <h3 style={{ margin: 0, fontSize: '16px', fontWeight: 700 }}>
                            Chi Tiết Lương Kỳ {selectedPayroll.salary_period}
                          </h3>
                        </div>
                        <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '3px' }}>
                          Nhân viên: <strong>{selectedPayroll.employee_name}</strong> ({selectedPayroll.employee_code}) · <strong>{selectedPayroll.position_name || 'Nhân viên'}</strong> · {selectedPayroll.store_name || 'Trụ sở'}
                        </div>
                      </div>

                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <span className={`badge ${getStatusBadgeClass(selectedPayroll.payment_status)}`}>
                          {getStatusLabel(selectedPayroll.payment_status)}
                        </span>
                        {canRunPayroll && ['DRAFT', 'NEEDS_RECALCULATION'].includes(selectedPayroll.payment_status || '') && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            disabled={actionLoading}
                            onClick={() => handleRecalculateSingle(selectedPayroll)}
                            title="Tính lại bảng lương cho nhân viên này"
                            style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}
                          >
                            <span style={{ display: 'inline-flex', alignItems: 'center' }}>{Icons.refresh}</span>
                            <span>Tính lại</span>
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => handleOpenMonthlyPrint(selectedPayroll)}
                          disabled={!['CONFIRMED', 'PAID'].includes(selectedPayroll.payment_status || '')}
                          title={selectedPayroll.payment_status === 'DRAFT' ? 'Chỉ in sau khi duyệt' : 'Mở bản in A4 xem toàn trang'}
                          style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}
                        >
                          {Icons.printer}
                          <span>Bản in A4</span>
                        </button>
                      </div>
                    </div>

                    <div className="mypayslip-detail-body">
                      {/* Thống kê ngày công & Chấm công Callout */}
                      {(() => {
                        const canOpenAttMgmt = canAccessPath('/attendance', user)
                        const canOpenAttPersonal = canAccessPath('/my-attendance', user)
                        const canJumpAtt = canOpenAttMgmt || canOpenAttPersonal
                        const attTargetLabel = canOpenAttMgmt ? 'Quản lý công' : 'Bảng công cá nhân'

                        const canOpenLeaveMgmt = canAccessPath('/leave', user)
                        const canOpenLeavePersonal = canAccessPath('/my-leave', user)
                        const canJumpLeave = canOpenLeaveMgmt || canOpenLeavePersonal
                        const leaveTargetLabel = canOpenLeaveMgmt ? 'Quản lý nghỉ phép' : 'Nghỉ phép cá nhân'

                        const canOpenOtMgmt = canAccessPath('/overtime', user)
                        const canOpenOtPersonal = canAccessPath('/my-overtime', user)
                        const canJumpOt = canOpenOtMgmt || canOpenOtPersonal
                        const otTargetLabel = canOpenOtMgmt ? 'Quản lý đơn OT' : 'Đơn OT cá nhân'

                        const canOpenContractMgmt = canAccessPath('/contracts', user)
                        const canOpenContractPersonal = canAccessPath('/my-payroll', user)
                        const canJumpContract = canOpenContractMgmt || canOpenContractPersonal
                        const contractTargetLabel = canOpenContractMgmt ? 'Quản lý hợp đồng' : 'Hợp đồng cá nhân'

                        const periodVal = selectedPayroll.salary_period || selectedPeriod

                        const jumpToAttendance = () => {
                          if (!canJumpAtt) return
                          const params = new URLSearchParams()
                          if (periodVal) params.set('period', periodVal)
                          if (canOpenAttMgmt && selectedPayroll.employee_id) {
                            params.set('employee_id', String(selectedPayroll.employee_id))
                          }
                          setSelectedPayroll(null)
                          navigate(`${canOpenAttMgmt ? '/attendance' : '/my-attendance'}?${params.toString()}`)
                        }

                        const jumpToLeave = (kind: 'paid' | 'unpaid' | 'maternity') => {
                          if (!canJumpLeave) return
                          const params = new URLSearchParams()
                          if (periodVal) params.set('period', periodVal)
                          params.set('leave_kind', kind)
                          params.set('tab', 'approved')
                          if (canOpenLeaveMgmt && selectedPayroll.employee_id) {
                            params.set('employee_id', String(selectedPayroll.employee_id))
                            if (selectedPayroll.employee_code) {
                              params.set('search', selectedPayroll.employee_code)
                            }
                          }
                          setSelectedPayroll(null)
                          navigate(`${canOpenLeaveMgmt ? '/leave' : '/my-leave'}?${params.toString()}`)
                        }

                        const jumpToOvertime = () => {
                          if (!canJumpOt) return
                          const params = new URLSearchParams()
                          if (periodVal) params.set('period', periodVal)
                          params.set('verified', '1')
                          if (canOpenOtMgmt) {
                            if (isAdmin || isDirector || isHrManager) {
                              params.set('tab', 'reconciliation')
                            }
                            if (selectedPayroll.employee_id) {
                              params.set('employee_id', String(selectedPayroll.employee_id))
                            }
                            if (selectedPayroll.employee_code) {
                              params.set('search', selectedPayroll.employee_code)
                            }
                          }
                          setSelectedPayroll(null)
                          navigate(`${canOpenOtMgmt ? '/overtime' : '/my-overtime'}?${params.toString()}`)
                        }

                        const jumpToContract = () => {
                          if (!canJumpContract) return
                          setSelectedPayroll(null)
                          if (canOpenContractMgmt) {
                            const params = new URLSearchParams()
                            if (selectedPayroll.employee_id) {
                              params.set('employee_id', String(selectedPayroll.employee_id))
                            }
                            if (selectedPayroll.employee_code) {
                              params.set('search', selectedPayroll.employee_code)
                            }
                            navigate(`/contracts?${params.toString()}`)
                          } else {
                            navigate('/my-payroll?tab=contracts')
                          }
                        }

                        const otHours = Number(selectedPayroll.attendance_approved_overtime_hours || 0)

                        return (
                          <div className="payslip-stats-card">
                            <div className="payslip-stats-header">
                              <span className="payslip-stats-title">Thống kê ngày công &amp; Chấm công</span>
                              <div className="payslip-stats-contract-chip">
                                {canJumpContract ? (
                                  <button
                                    type="button"
                                    className="payslip-stat-link"
                                    onClick={jumpToContract}
                                    title={`Bấm để xem hợp đồng lao động của ${selectedPayroll.employee_name || 'nhân sự'} tại ${contractTargetLabel}`}
                                  >
                                    <span>Lương hợp đồng:</span>
                                    <strong style={{ color: 'var(--color-primary, #2563eb)', fontFamily: 'var(--font-mono)' }}>
                                      {formatCurrency(selectedPayroll.contract_salary)}
                                    </strong>
                                    <span className="payslip-stats-cell-arrow" aria-hidden="true">↗</span>
                                  </button>
                                ) : (
                                  <>
                                    <span>Lương hợp đồng:</span>
                                    <strong style={{ color: 'var(--color-primary, #2563eb)', fontFamily: 'var(--font-mono)' }}>
                                      {formatCurrency(selectedPayroll.contract_salary)}
                                    </strong>
                                  </>
                                )}
                              </div>
                            </div>

                            <div className="payslip-stats-grid">
                              {/* Công chuẩn */}
                              <div className="payslip-stats-cell">
                                <span className="payslip-stats-cell-label">Công chuẩn</span>
                                <span className="payslip-stats-cell-value">
                                  {selectedPayroll.standard_working_days ?? 26}{' '}
                                  <span className="payslip-stats-cell-unit">ngày · {selectedPayroll.daily_standard_hours ?? 8}h/ca</span>
                                </span>
                              </div>

                              {/* Ô #2: Công thực tế — thay thế / gộp rõ khi có nghỉ Thai sản (BHXH) để giữ đúng 6 ô */}
                              {(() => {
                                const actDays = Number(selectedPayroll.actual_working_days || 0)
                                const matDays = Number(selectedPayroll.maternity_leave_days || 0)
                                if (matDays > 0) {
                                  const isFullMat = actDays === 0
                                  const labelText = isFullMat ? 'Thai sản (BHXH)' : 'Công & Thai sản'
                                  const tipText = isFullMat
                                    ? `Nghỉ thai sản cả kỳ (${matDays} ngày làm việc, 0 công đi làm). Bấm để xem đơn nghỉ thai sản tại ${leaveTargetLabel} (Kỳ ${periodVal})`
                                    : `Đi làm ${actDays} ngày + Nghỉ thai sản ${matDays} ngày làm việc. Bấm để xem đơn nghỉ thai sản tại ${leaveTargetLabel} (Kỳ ${periodVal})`
                                  const inner = (
                                    <>
                                      <span className="payslip-stats-cell-label">
                                        <span>{labelText}</span>
                                        {canJumpLeave && <span className="payslip-stats-cell-arrow" aria-hidden="true">↗</span>}
                                      </span>
                                      {isFullMat ? (
                                        <span className="payslip-stats-cell-value" style={{ color: '#be185d' }}>
                                          {matDays} <span className="payslip-stats-cell-unit">ngày · 0 công</span>
                                        </span>
                                      ) : (
                                        <span className="payslip-stats-cell-value" style={{ fontSize: '12.5px', display: 'flex', alignItems: 'baseline', gap: '4px', flexWrap: 'wrap' }}>
                                          <span style={{ color: 'var(--status-success)' }}>{actDays} công</span>
                                          <span style={{ color: 'var(--text-tertiary)' }}>+</span>
                                          <span style={{ color: '#be185d' }}>{matDays} TS</span>
                                        </span>
                                      )}
                                    </>
                                  )
                                  return canJumpLeave ? (
                                    <button
                                      type="button"
                                      className="payslip-stats-cell is-clickable"
                                      onClick={() => jumpToLeave('maternity')}
                                      title={tipText}
                                    >
                                      {inner}
                                    </button>
                                  ) : (
                                    <div className="payslip-stats-cell" title={tipText}>
                                      {inner}
                                    </div>
                                  )
                                }
                                return canJumpAtt ? (
                                  <button
                                    type="button"
                                    className="payslip-stats-cell is-clickable"
                                    onClick={jumpToAttendance}
                                    title={`Bấm để xem bảng công thực tế tại ${attTargetLabel} (Kỳ ${periodVal})`}
                                  >
                                    <span className="payslip-stats-cell-label">
                                      <span>Công thực tế</span>
                                      <span className="payslip-stats-cell-arrow" aria-hidden="true">↗</span>
                                    </span>
                                    <span className="payslip-stats-cell-value" style={{ color: 'var(--status-success)' }}>
                                      {selectedPayroll.actual_working_days ?? 0} <span className="payslip-stats-cell-unit">ngày</span>
                                    </span>
                                  </button>
                                ) : (
                                  <div className="payslip-stats-cell">
                                    <span className="payslip-stats-cell-label">Công thực tế</span>
                                    <span className="payslip-stats-cell-value" style={{ color: 'var(--status-success)' }}>
                                      {selectedPayroll.actual_working_days ?? 0} <span className="payslip-stats-cell-unit">ngày</span>
                                    </span>
                                  </div>
                                )
                              })()}

                              {/* OT duyệt -> Quản lý OT */}
                              {canJumpOt ? (
                                <button
                                  type="button"
                                  className="payslip-stats-cell is-clickable"
                                  onClick={jumpToOvertime}
                                  title={`Bấm để xem giờ OT đã duyệt tại ${otTargetLabel} (Kỳ ${periodVal})`}
                                >
                                  <span className="payslip-stats-cell-label">
                                    <span>OT duyệt</span>
                                    <span className="payslip-stats-cell-arrow" aria-hidden="true">↗</span>
                                  </span>
                                  <span
                                    className="payslip-stats-cell-value"
                                    style={{ color: otHours > 0 ? 'var(--primary-color, #2563eb)' : 'inherit' }}
                                  >
                                    {otHours.toFixed(1)} <span className="payslip-stats-cell-unit">giờ</span>
                                  </span>
                                </button>
                              ) : (
                                <div className="payslip-stats-cell">
                                  <span className="payslip-stats-cell-label">OT duyệt</span>
                                  <span
                                    className="payslip-stats-cell-value"
                                    style={{ color: otHours > 0 ? 'var(--primary-color, #2563eb)' : 'inherit' }}
                                  >
                                    {otHours.toFixed(1)} <span className="payslip-stats-cell-unit">giờ</span>
                                  </span>
                                </div>
                              )}

                              {/* Phép có lương -> Nghỉ phép */}
                              {canJumpLeave ? (
                                <button
                                  type="button"
                                  className="payslip-stats-cell is-clickable"
                                  onClick={() => jumpToLeave('paid')}
                                  title={`Bấm để xem đơn nghỉ phép có lương tại ${leaveTargetLabel} (Kỳ ${periodVal})`}
                                >
                                  <span className="payslip-stats-cell-label">
                                    <span>Phép có lương</span>
                                    <span className="payslip-stats-cell-arrow" aria-hidden="true">↗</span>
                                  </span>
                                  <span className="payslip-stats-cell-value">
                                    {selectedPayroll.paid_leave_days ?? 0} <span className="payslip-stats-cell-unit">ngày</span>
                                  </span>
                                </button>
                              ) : (
                                <div className="payslip-stats-cell">
                                  <span className="payslip-stats-cell-label">Phép có lương</span>
                                  <span className="payslip-stats-cell-value">
                                    {selectedPayroll.paid_leave_days ?? 0} <span className="payslip-stats-cell-unit">ngày</span>
                                  </span>
                                </div>
                              )}

                              {/* Nghỉ không lương -> Nghỉ phép */}
                              {canJumpLeave ? (
                                <button
                                  type="button"
                                  className="payslip-stats-cell is-clickable"
                                  onClick={() => jumpToLeave('unpaid')}
                                  title={`Bấm để xem đơn nghỉ không lương tại ${leaveTargetLabel} (Kỳ ${periodVal})`}
                                >
                                  <span className="payslip-stats-cell-label">
                                    <span>Nghỉ không lương</span>
                                    <span className="payslip-stats-cell-arrow" aria-hidden="true">↗</span>
                                  </span>
                                  <span
                                    className="payslip-stats-cell-value"
                                    style={{ color: (selectedPayroll.unpaid_leave_days || 0) > 0 ? 'var(--status-error)' : 'inherit' }}
                                  >
                                    {selectedPayroll.unpaid_leave_days ?? 0} <span className="payslip-stats-cell-unit">ngày</span>
                                  </span>
                                </button>
                              ) : (
                                <div className="payslip-stats-cell">
                                  <span className="payslip-stats-cell-label">Nghỉ không lương</span>
                                  <span
                                    className="payslip-stats-cell-value"
                                    style={{ color: (selectedPayroll.unpaid_leave_days || 0) > 0 ? 'var(--status-error)' : 'inherit' }}
                                  >
                                    {selectedPayroll.unpaid_leave_days ?? 0} <span className="payslip-stats-cell-unit">ngày</span>
                                  </span>
                                </div>
                              )}

                              {/* Nghỉ Lễ/Tết có lương (hiển thị tên ngày lễ & ngày nghỉ cụ thể) */}
                              <HolidayPaidDaysStatCell
                                salaryPeriod={periodVal}
                                holidayPaidDays={selectedPayroll.holiday_paid_days}
                                holidays={publicHolidays}
                                joinDate={selectedPayroll.join_date || employeeLookupMap.get(selectedPayroll.employee_id)?.join_date}
                              />
                            </div>

                            <div className="payslip-stats-footer">
                              <AbsentDaysHoverItem payroll={selectedPayroll} />
                              <span className="payslip-stats-footer-item">
                                {timeBreakdown?.payroll_id === selectedPayroll.payroll_id ? (
                                  <>
                                    <span>Giờ tính lương:</span>
                                    <strong>{timeBreakdown.payable_hours}h</strong>
                                    <span>/ {timeBreakdown.required_hours}h (có mặt {timeBreakdown.present_hours}h)</span>
                                  </>
                                ) : (
                                  <>
                                    <span>Giờ có mặt:</span>
                                    <strong>{Number(selectedPayroll.attendance_hours || 0).toFixed(2)}h</strong>
                                  </>
                                )}
                              </span>
                              <AttendanceViolationHoverItem
                                kind="late"
                                payroll={selectedPayroll}
                                lateRecords={lateAttendances}
                                timeBreakdown={timeBreakdown}
                                delayMs={1000}
                              />
                              <AttendanceViolationHoverItem
                                kind="early"
                                payroll={selectedPayroll}
                                lateRecords={lateAttendances}
                                timeBreakdown={timeBreakdown}
                                delayMs={1000}
                              />
                              {(selectedPayroll.unworked_hours || 0) > 0 && (
                                <span className="payslip-stats-footer-item">
                                  <span>Giờ thiếu:</span>
                                  <strong style={{ color: 'var(--status-error)' }}>{selectedPayroll.unworked_hours}h</strong>
                                </span>
                              )}
                            </div>
                          </div>
                        )
                      })()}



                      {/* Thu nhập & Khấu trừ Breakdown Grid */}
                      <div className="mypayslip-breakdown-grid">
                        {/* I. Thu nhập Gross */}
                        <div className="mypayslip-section-box">
                          <div className="mypayslip-section-title">
                            <span>I. CÁC KHOẢN THU NHẬP (GROSS)</span>
                            <span className="mypayslip-val-mono" style={{ color: 'var(--text-primary)' }}>{formatCurrency(selectedPayroll.gross_income)}</span>
                          </div>
                          <table className="table" style={{ width: '100%', fontSize: '12.5px', margin: 0 }}>
                            <tbody>
                                <tr>
                                  <td style={{ padding: '8px 12px' }}>
                                    {canAccessPath('/contracts', user) || canAccessPath('/my-payroll', user) ? (
                                      <button
                                        type="button"
                                        className="payslip-stat-link"
                                        onClick={() => {
                                          setSelectedPayroll(null)
                                          if (canAccessPath('/contracts', user)) {
                                            const params = new URLSearchParams()
                                            if (selectedPayroll.employee_id) params.set('employee_id', String(selectedPayroll.employee_id))
                                            if (selectedPayroll.employee_code) params.set('search', selectedPayroll.employee_code)
                                            navigate(`/contracts?${params.toString()}`)
                                          } else {
                                            navigate('/my-payroll?tab=contracts')
                                          }
                                        }}
                                        title="Bấm để xem hợp đồng lao động thực tế"
                                      >
                                        <span>Lương hợp đồng (thỏa thuận)</span>
                                        <span className="payslip-stats-cell-arrow" aria-hidden="true">↗</span>
                                      </button>
                                    ) : (
                                      'Lương hợp đồng (thỏa thuận)'
                                    )}
                                  </td>
                                  <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                    {formatCurrency(selectedPayroll.contract_salary)}
                                  </td>
                                </tr>
                                <tr>
                                  <td style={{ padding: '8px 12px' }}>
                                    <ActualBaseSalaryHoverItem payroll={selectedPayroll} lateRecords={lateAttendances} timeBreakdown={timeBreakdown} />
                                  </td>
                                  <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: 600 }}>
                                    {(selectedPayroll.actual_base_salary || 0) > 0 ? ('+' + formatCurrency(selectedPayroll.actual_base_salary)) : formatCurrency(0)}
                                  </td>
                                </tr>
                                {(selectedPayroll.position_allowance || 0) > 0 && (
                                  <tr>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label="Phụ cấp chức vụ"
                                        tooltipTitle="Phụ cấp trách nhiệm chức vụ"
                                        tooltipLines={buildPositionAllowanceTooltipLines(selectedPayroll)}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                      +{formatCurrency(selectedPayroll.position_allowance)}
                                    </td>
                                  </tr>
                                )}
                                {(selectedPayroll.seniority_allowance || 0) > 0 && (
                                  <tr>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label="Phụ cấp thâm niên"
                                        tooltipTitle="Phụ cấp thâm niên công tác"
                                        tooltipLines={buildSeniorityAllowanceTooltipLines(
                                          selectedPayroll,
                                          employeeLookupMap.get(selectedPayroll.employee_id)?.join_date,
                                        )}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                      +{formatCurrency(selectedPayroll.seniority_allowance)}
                                    </td>
                                  </tr>
                                )}
                                {(selectedPayroll.project_allowance || 0) > 0 && (
                                  <tr>
                                    <td style={{ padding: '8px 12px' }}>
                                      <ProjectAllowanceHoverItem payroll={selectedPayroll} />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                      +{formatCurrency(selectedPayroll.project_allowance)}
                                    </td>
                                  </tr>
                                )}
                                {(selectedPayroll.meal_transport_allowance || 0) > 0 && (
                                  <tr>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label="Phụ cấp ăn trưa & đi lại"
                                        tooltipTitle="Chế độ phúc lợi cố định"
                                        tooltipLines={[
                                          { label: 'Căn cứ:', value: 'Chế độ phụ cấp cơm trưa & xăng xe toàn chuỗi' },
                                          { label: 'Mức phụ cấp:', value: '+' + formatCurrency(selectedPayroll.meal_transport_allowance), isHighlight: true, color: 'var(--status-success)' }
                                        ]}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                      +{formatCurrency(selectedPayroll.meal_transport_allowance)}
                                    </td>
                                  </tr>
                                )}
                                {(selectedPayroll.maternity_company_support || 0) > 0 && (
                                  <tr>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label="Hỗ trợ thêm thai sản (Công ty)"
                                        tooltipTitle="Phúc lợi hỗ trợ thai sản tự nguyện"
                                        tooltipLines={[
                                          { label: 'Căn cứ:', value: 'Chính sách hỗ trợ thêm ngoài chế độ BHXH của doanh nghiệp (tính vào TCOW)' },
                                          { label: 'Mức hỗ trợ:', value: '+' + formatCurrency(selectedPayroll.maternity_company_support), isHighlight: true, color: 'var(--status-success)' }
                                        ]}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                      +{formatCurrency(selectedPayroll.maternity_company_support)}
                                    </td>
                                  </tr>
                                )}
                                {(selectedPayroll.productivity_bonus || 0) > 0 && (
                                  <tr>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label="Thưởng năng suất hoàn thành vượt KPI"
                                        tooltipTitle="Thưởng nóng chỉ tiêu KPI"
                                        tooltipLines={[
                                          { label: 'Căn cứ:', value: 'Đạt hoặc vượt chỉ tiêu định mức doanh số KPI' },
                                          { label: 'Mức thưởng:', value: '+' + formatCurrency(selectedPayroll.productivity_bonus), isHighlight: true, color: 'var(--status-success)' }
                                        ]}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                      +{formatCurrency(selectedPayroll.productivity_bonus)}
                                    </td>
                                  </tr>
                                )}
                                {(selectedPayroll.commission_amount || 0) > 0 && (
                                  <tr>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label="Hoa hồng bán lẻ thiết bị"
                                        tooltipTitle="Hoa hồng doanh số bán lẻ POS"
                                        tooltipLines={[
                                          { label: 'Công thức:', value: '1% Doanh số Phone & Laptop + 3% Phụ kiện' },
                                          { label: 'Tiền hoa hồng:', value: '+' + formatCurrency(selectedPayroll.commission_amount), isHighlight: true, color: 'var(--status-success)' }
                                        ]}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                      +{formatCurrency(selectedPayroll.commission_amount)}
                                    </td>
                                  </tr>
                                )}
                                {(selectedPayroll.overtime_salary || 0) > 0 && (
                                  <tr>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label="Làm thêm giờ (OT)"
                                        tooltipTitle="Tiền lương làm thêm giờ (Overtime)"
                                        tooltipLines={[
                                          { label: 'Công thức:', value: 'Giờ OT duyệt × Đơn giá giờ × Hệ số làm thêm' },
                                          { label: 'Tiền lương OT:', value: '+' + formatCurrency(selectedPayroll.overtime_salary), isHighlight: true, color: 'var(--status-success)' }
                                        ]}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                      +{formatCurrency(selectedPayroll.overtime_salary)}
                                    </td>
                                  </tr>
                                )}
                                {(selectedPayroll.holiday_bonus || 0) > 0 && (() => {
                                  const holidayTooltip = buildHolidayBonusTooltip(selectedPayroll)
                                  return (
                                    <tr>
                                      <td style={{ padding: '8px 12px' }}>
                                        <PayslipHoverItem
                                          label="Thưởng Lễ / Tết"
                                          tooltipTitle={holidayTooltip.tooltipTitle}
                                          tooltipLines={holidayTooltip.tooltipLines}
                                        />
                                      </td>
                                      <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                                        +{formatCurrency(selectedPayroll.holiday_bonus)}
                                      </td>
                                    </tr>
                                  )
                                })()}
                                <ManualAdjustmentRow
                                  kind="addition"
                                  amount={selectedPayroll.manual_addition}
                                  reason={selectedPayroll.adjustment_reason}
                                />
                              </tbody>
                          </table>
                        </div>

                        {/* II. Khấu trừ Deductions */}
                        <div className="mypayslip-section-box">
                          <div className="mypayslip-section-title" style={{ color: 'var(--status-error)' }}>
                            <span>II. CÁC KHOẢN GIẢM TRỪ (DEDUCTIONS)</span>
                            <span className="mypayslip-val-mono">-{formatCurrency(selectedPayroll.total_deduction)}</span>
                          </div>
                          <table className="table" style={{ width: '100%', fontSize: '12.5px', margin: 0 }}>
                            <tbody>
                              {selectedPayroll.is_insurance_exempt ? (
                                <tr>
                                  <td colSpan={2} style={{ padding: '10px 12px', fontSize: '12px', color: '#0369a1', background: '#f0f9ff' }}>
                                    <strong>Miễn đóng BHXH/BHYT/BHTN (0 đ)</strong> — Nghỉ thai sản ≥ 14 ngày làm việc/tháng (Điều 33 Luật BHXH 2024 & Điểm b K.1 Đ.1 Luật BHYT 51/2024/QH15). Quỹ BHXH đóng thay BHYT.
                                  </td>
                                </tr>
                              ) : (['BHXH', 'BHYT', 'BHTN'] as const).map((code) => {
                                const info = buildInsuranceTooltip(selectedPayroll, code)
                                return (
                                  <tr key={code}>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label={info.label}
                                        tooltipTitle={info.tooltipTitle}
                                        tooltipLines={info.tooltipLines}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)', color: 'var(--status-error)' }}>
                                      -{formatCurrency(info.amount)}
                                    </td>
                                  </tr>
                                )
                              })}
                              {(selectedPayroll.personal_income_tax || 0) > 0 && (
                                <tr>
                                  <td style={{ padding: '8px 12px' }}>
                                    <PayslipHoverItem
                                      label="Thuế thu nhập cá nhân (TNCN)"
                                      tooltipTitle="Thuế TNCN tạm khấu trừ"
                                      tooltipLines={[
                                        { label: 'Căn cứ:', value: 'Biểu thuế lũy tiến từng phần Luật Thuế TNCN' },
                                        { label: 'Mức khấu trừ:', value: '-' + formatCurrency(selectedPayroll.personal_income_tax), isHighlight: true, color: 'var(--status-error)' }
                                      ]}
                                    />
                                  </td>
                                  <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)', color: 'var(--status-error)' }}>
                                    -{formatCurrency(selectedPayroll.personal_income_tax)}
                                  </td>
                                </tr>
                              )}
                              {(selectedPayroll.penalty_deduction || 0) > 0 && (
                                <tr>
                                  <td style={{ padding: '8px 12px' }}>
                                    <PenaltyDeductionHoverItem
                                      payroll={selectedPayroll}
                                      lateRecords={lateAttendances}
                                      timeBreakdown={timeBreakdown}
                                    />
                                  </td>
                                  <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)', color: 'var(--status-error)' }}>
                                    -{formatCurrency(selectedPayroll.penalty_deduction)}
                                  </td>
                                </tr>
                              )}
                              {(selectedPayroll.absent_penalty_deduction || 0) > 0 && (() => {
                                const absDetail = (selectedPayroll.details || []).find((d) => d.item_code === 'ABSENT_PENALTY')
                                return (
                                  <tr>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label="Phạt vắng mặt không phép"
                                        tooltipTitle="Phạt vi phạm vắng mặt không phép"
                                        tooltipLines={[
                                          { label: 'Công thức:', value: absDetail?.calculation_formula || 'Số ngày vắng không phép (ABSENT) × mức phạt quy chế' },
                                          { label: 'Phân biệt:', value: 'Nghỉ có phép không lương chỉ trừ ngày công (0 đ phạt); vắng không phép bị trừ ngày công + phạt riêng' },
                                          { label: 'Tiền phạt:', value: '-' + formatCurrency(selectedPayroll.absent_penalty_deduction), isHighlight: true, color: 'var(--status-error)' },
                                        ]}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)', color: 'var(--status-error)' }}>
                                      -{formatCurrency(selectedPayroll.absent_penalty_deduction)}
                                    </td>
                                  </tr>
                                )
                              })()}
                              <ManualAdjustmentRow
                                kind="deduction"
                                amount={selectedPayroll.manual_deduction}
                                reason={selectedPayroll.adjustment_reason}
                              />
                            </tbody>
                          </table>
                        </div>
                      </div>

                      {/* III. Chế độ thai sản căn cứ BHXH (Miễn thuế TNCN) */}
                      {((selectedPayroll.maternity_bhxh_benefit || 0) > 0 || (selectedPayroll.maternity_leave_days || 0) > 0) && (() => {
                        const bhxhItems = (selectedPayroll.details || []).filter((d) => d.item_type === 'BHXH_BENEFIT')
                        const isDirect = selectedPayroll.bhxh_payout_mode === 'BHXH_DIRECT'
                        return (
                          <div className="mypayslip-section-box" style={{ marginTop: '12px', borderColor: '#f9a8d4' }}>
                            <div className="mypayslip-section-title" style={{ color: '#be185d', background: '#fdf2f8' }}>
                              <span>III. CHẾ ĐỘ THAI SẢN CĂN CỨ BHXH (LUẬT BHXH 2024 — MIỄN THUẾ TNCN)</span>
                              <span className="mypayslip-val-mono">+{formatCurrency(selectedPayroll.maternity_bhxh_benefit || 0)}</span>
                            </div>
                            <table className="table" style={{ width: '100%', fontSize: '12.5px', margin: 0 }}>
                              <tbody>
                                {bhxhItems.length > 0 ? bhxhItems.map((item) => (
                                  <tr key={item.detail_id}>
                                    <td style={{ padding: '8px 12px' }}>
                                      <PayslipHoverItem
                                        label={item.item_name}
                                        tooltipTitle="Chế độ thai sản do Quỹ BHXH đảm bảo"
                                        tooltipLines={[
                                          { label: 'Công thức / Căn cứ:', value: item.calculation_formula || 'Theo Luật BHXH 2024' },
                                          { label: 'Thuế TNCN:', value: item.notes || 'Miễn thuế TNCN (Điểm b K.2 Đ.2 TT 111/2013/TT-BTC)' },
                                          { label: 'Hình thức chi:', value: isDirect ? 'Cơ quan BHXH chuyển thẳng NLĐ (không cộng NET)' : 'Công ty tạm ứng / chi hộ qua bảng lương (cộng NET)' },
                                          { label: 'Mức hưởng:', value: '+' + formatCurrency(item.amount || 0), isHighlight: true, color: '#be185d' },
                                        ]}
                                      />
                                    </td>
                                    <td style={{ padding: '8px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: 700, color: '#be185d' }}>
                                      +{formatCurrency(item.amount || 0)}
                                    </td>
                                  </tr>
                                )) : (
                                  <tr>
                                    <td colSpan={2} style={{ padding: '8px 12px', fontSize: '12px', color: 'var(--text-secondary)' }}>
                                      Chưa phát sinh tiền trợ cấp BHXH trong kỳ (kiểm tra điều kiện Điều 50 Luật BHXH 2024 tại hồ sơ đơn nghỉ phép).
                                    </td>
                                  </tr>
                                )}
                              </tbody>
                            </table>
                          </div>
                        )
                      })()}

                      {/* Net Highlight Box */}
                      <div className="mypayslip-net-banner">
                        <div>
                          <div style={{ fontSize: '11.5px', fontWeight: 700, color: 'var(--status-success)', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                            THỰC LĨNH CHUYỂN KHOẢN (NET)
                          </div>
                          <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                            {(selectedPayroll.maternity_bhxh_benefit || 0) > 0
                              ? (selectedPayroll.bhxh_payout_mode === 'BHXH_DIRECT'
                                  ? 'Gross CTy − Giảm trừ (trợ cấp BHXH do cơ quan BHXH chuyển thẳng)'
                                  : 'Gross CTy − Giảm trừ + Trợ cấp thai sản BHXH (Công ty tạm ứng / chi hộ)')
                              : 'Số tiền thực chi sau bảo hiểm & thuế'}
                          </div>
                        </div>
                        <div style={{ fontSize: '22px', fontWeight: 900, color: 'var(--status-success)', fontFamily: 'var(--font-mono)' }}>
                          {formatCurrency(selectedPayroll.net_salary)}
                        </div>
                      </div>

                      {/* Subform Action Buttons */}
                      <div className="mypayslip-subform-actions">
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => handleOpenMonthlyPrint(selectedPayroll)}
                          disabled={!['CONFIRMED', 'PAID'].includes(selectedPayroll.payment_status || '')}
                          style={{ flex: 1, padding: '9px 16px', fontSize: '13px' }}
                          title={selectedPayroll.payment_status === 'DRAFT' ? 'Chỉ in sau khi duyệt' : 'Mở bản in A4'}
                        >
                          {Icons.printer}
                          In Phiếu Lương (PDF)
                        </button>

                        {canRunPayroll && selectedPayroll.payment_status === 'DRAFT' && (
                          <>
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() => setAdjustmentPayroll(selectedPayroll)}
                              title="Điều chỉnh lương nháp"
                            >
                              {Icons.edit}
                              Điều chỉnh
                            </button>
                            <button
                              type="button"
                              className="btn"
                              style={{ backgroundColor: 'var(--status-info-bg)', color: 'var(--status-info)', border: '1px solid var(--status-info-border)' }}
                              onClick={() => handleUpdateSingleStatus(selectedPayroll.payroll_id, 'CONFIRMED')}
                              disabled={actionLoading}
                              title="Duyệt phiếu lương"
                            >
                              {Icons.check}
                              Duyệt
                            </button>
                          </>
                        )}

                        {canRunPayroll && selectedPayroll.payment_status === 'CONFIRMED' && (
                          <>
                            <button
                              type="button"
                              className="btn"
                              style={{ backgroundColor: 'var(--status-success-bg)', color: 'var(--status-success)', border: '1px solid var(--status-success-border)' }}
                              onClick={() => handleUpdateSingleStatus(selectedPayroll.payroll_id, 'PAID')}
                              title="Xác nhận chi trả"
                            >
                              {Icons.dollar}
                              Chi trả
                            </button>
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() => setUnconfirmPayroll(selectedPayroll)}
                              title="Hoàn tác duyệt phiếu về DRAFT"
                            >
                              {Icons.undo}
                              Hoàn tác
                            </button>
                          </>
                        )}

                        <button
                          type="button"
                          className="btn-info-icon"
                          onClick={() => setIsPayrollRegulationOpen(true)}
                          title="Xem quy chế & công thức tính lương TechZone Retail"
                          aria-label="Xem quy chế tính lương"
                          style={{ width: '38px', height: '38px', flexShrink: 0 }}
                        >
                          <span style={{ fontStyle: 'italic', fontWeight: 700, fontFamily: 'serif', fontSize: '15px' }}>i</span>
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          ) : (
            /* Regular Employee Personal Monthly View */
            <div className="card" style={{ maxWidth: '780px', margin: '0 auto', width: '100%', overflow: 'hidden' }}>
              {myPayroll ? (
                <div>
                  <div style={{ background: 'var(--role-admin-bg)', color: '#ffffff', padding: '24px 28px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '16px' }}>
                      <div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <span style={{ fontSize: '12px', textTransform: 'uppercase', letterSpacing: '1px', opacity: 0.9, fontWeight: 700 }}>
                            {company.name}
                          </span>
                          <button
                            type="button"
                            onClick={() => setIsPayrollRegulationOpen(true)}
                            title="Xem chi tiết cách tính lương"
                            style={{
                              width: '20px',
                              height: '20px',
                              borderRadius: '50%',
                              background: 'rgba(255, 255, 255, 0.22)',
                              border: '1px solid rgba(255, 255, 255, 0.5)',
                              color: '#ffffff',
                              display: 'inline-flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              cursor: 'pointer',
                              padding: 0,
                              fontSize: '11px',
                              fontWeight: 700,
                              fontStyle: 'italic',
                              fontFamily: 'serif',
                              lineHeight: 1,
                              boxShadow: '0 1px 3px rgba(0,0,0,0.15)',
                              transition: 'all 0.2s ease',
                            }}
                            onMouseEnter={(e) => {
                              e.currentTarget.style.background = 'rgba(255, 255, 255, 0.45)'
                              e.currentTarget.style.transform = 'scale(1.1)'
                            }}
                            onMouseLeave={(e) => {
                              e.currentTarget.style.background = 'rgba(255, 255, 255, 0.22)'
                              e.currentTarget.style.transform = 'scale(1)'
                            }}
                          >
                            i
                          </button>
                        </div>
                        <div style={{ fontSize: '20px', fontWeight: 800, marginTop: '4px' }}>Phiếu Lương Kỳ {selectedPeriod}</div>
                        <div style={{ fontSize: '13px', opacity: 0.9, marginTop: '4px' }}>
                          Nhân viên: <strong>{myPayroll.employee_name}</strong> ({myPayroll.employee_code})
                        </div>
                      </div>
                      <div style={{ textAlign: 'right' }}>
                        <span className={`badge ${getStatusBadgeClass(myPayroll.payment_status)}`} style={{ padding: '6px 14px' }}>
                          {getStatusLabel(myPayroll.payment_status)}
                        </span>
                      </div>
                    </div>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', padding: '20px', gap: '16px', background: 'var(--surface-subtle)', borderBottom: '1px solid var(--border-default)' }}>
                    <div>
                      <div style={{ fontSize: '12px', color: 'var(--text-tertiary)', textTransform: 'uppercase' }}>TỔNG GROSS</div>
                      <div style={{ fontSize: '20px', fontWeight: 800, fontFamily: 'var(--font-mono)' }}>{formatCurrency(myPayroll.gross_income)}</div>
                    </div>
                    <div>
                      <div style={{ fontSize: '12px', color: 'var(--text-tertiary)', textTransform: 'uppercase' }}>GIẢM TRỪ & BẢO HIỂM</div>
                      <div style={{ fontSize: '20px', fontWeight: 800, color: 'var(--status-error)', fontFamily: 'var(--font-mono)' }}>-{formatCurrency(myPayroll.total_deduction)}</div>
                    </div>
                    <div style={{ background: 'var(--status-success-bg)', border: '1px solid var(--status-success-border)', padding: '8px 12px', borderRadius: 'var(--radius-sm)' }}>
                      <div style={{ fontSize: '12px', color: 'var(--status-success)', fontWeight: 700, textTransform: 'uppercase' }}>THỰC LĨNH (NET)</div>
                      <div style={{ fontSize: '22px', fontWeight: 900, color: 'var(--status-success)', fontFamily: 'var(--font-mono)' }}>{formatCurrency(myPayroll.net_salary)}</div>
                    </div>
                  </div>

                  <div style={{ padding: '20px', display: 'flex', justifyContent: 'center' }}>
                    <button
                      className="btn btn-primary"
                      onClick={() => handleOpenMonthlyPrint(myPayroll)}
                      style={{ padding: '10px 24px', fontSize: '14px' }}
                    >
                      {Icons.printer}
                      Xem Chi Tiết & In Phiếu Lương (PDF)
                    </button>
                  </div>
                </div>
              ) : (
                <div style={{ padding: '48px', textAlign: 'center' }}>
                  <EmptyState
                    icon={Icons.fileText}
                    title="Chưa có phiếu lương"
                    description={`Chưa có dữ liệu bảng lương cho kỳ ${selectedPeriod}. Vui lòng liên hệ Phòng Nhân sự.`}
                  />
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 2: BẢNG LƯƠNG NĂM (ANNUAL SUMMARY) */}
      {/* ========================================================================= */}
      {activeTab === 'annual' && (
        <div className="no-print" style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
          {/* Annual Controls Toolbar */}
          <div className="card" style={{ padding: '14px 18px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
            <div style={{ display: 'flex', gap: '14px', alignItems: 'center', flexWrap: 'wrap' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span className="text-secondary" style={{ fontSize: '13px', fontWeight: 600 }}>Năm báo cáo:</span>
                <select
                  className="form-select"
                  value={selectedYear}
                  onChange={(e) => setSelectedYear(e.target.value)}
                  style={{ width: 'auto', minWidth: '110px' }}
                >
                  {['2026', '2025', '2024'].map(yr => (
                    <option key={yr} value={yr}>Năm {yr}</option>
                  ))}
                </select>
              </div>

              {/* If Manager, allow choosing employee via searchable combobox */}
              {canManage && (
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <span className="text-secondary" style={{ fontSize: '13px', fontWeight: 600, whiteSpace: 'nowrap' }}>Nhân sự:</span>
                  <div style={{ width: '340px', minWidth: '240px' }}>
                    <EmployeeSearchSelect
                      employees={annualEmployees}
                      value={selectedAnnualEmployeeId}
                      onChange={(id) => {
                        if (id) {
                          setSelectedAnnualEmployeeId(Number(id))
                        }
                      }}
                      fallbackEmployee={annualData?.employee}
                      placeholder={loadingAnnualEmployees ? 'Đang tải nhân sự...' : 'Tìm theo tên, mã NV, chức vụ...'}
                      clearable={false}
                    />
                  </div>
                </div>
              )}
            </div>

            <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
              <button
                className="btn btn-secondary"
                onClick={handleExportAnnualExcel}
                disabled={annualLoading || !annualData}
                title="Xuất bảng tổng hợp thu nhập năm ra file Excel"
                style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
              >
                {Icons.fileText}
                Xuất Excel Năm
              </button>
              <button
                className="btn btn-primary"
                onClick={() => handleOpenAnnualPrint(selectedAnnualEmployeeId || selectedPayroll?.employee_id || user?.employee_id)}
                disabled={annualLoading || !annualData || !(selectedAnnualEmployeeId || selectedPayroll?.employee_id || user?.employee_id)}
                style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
              >
                {Icons.printer}
                In Bảng Lương Năm (PDF)
              </button>
            </div>
          </div>

          {annualLoading ? (
            <div className="card" style={{ padding: '48px', textAlign: 'center', color: 'var(--text-secondary)' }}>
              Đang tổng hợp thu nhập năm {selectedYear}...
            </div>
          ) : annualData ? (
            <>
              {/* 4 Annual Stat Cards */}
              <div className="stat-grid-4">
                <StatCard
                  icon={Icons.wallet}
                  iconColor="blue"
                  label="Tổng GROSS cả năm"
                  value={formatCurrency(annualData.total_gross_income_year)}
                  footerNote={`Đã chốt ${annualData.total_paid_months || annualData.monthly_records?.length || 0} tháng`}
                />
                <StatCard
                  icon={Icons.dollar}
                  iconColor="green"
                  label="Tổng thực lĩnh cả năm (NET)"
                  value={formatCurrency(annualData.total_net_salary_year)}
                  footerNote="Thu nhập thực tế chuyển khoản"
                />
                <StatCard
                  icon={Icons.trendingUp}
                  iconColor="blue"
                  label="Thu nhập trung bình / tháng"
                  value={formatCurrency(
                    annualData.total_paid_months > 0
                      ? Math.round(annualData.total_net_salary_year / annualData.total_paid_months)
                      : 0
                  )}
                  footerNote="Tính theo các tháng đã thanh toán"
                />
                <StatCard
                  icon={Icons.shield}
                  iconColor="amber"
                  label="Bảo hiểm trích nộp cả năm"
                  value={formatCurrency(annualData.total_insurance_deducted_year)}
                  footerNote="10.5% (BHXH 8%, BHYT 1.5%, BHTN 1%)"
                />
              </div>

              {/* 12-Month Table Breakdown */}
              <div className="card" style={{ overflow: 'hidden' }}>
                <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <h3 className="card-title" style={{ margin: 0, fontSize: '15px' }}>
                    Chi tiết thu nhập 12 tháng năm {selectedYear}
                    {annualData.employee && (
                      <span style={{ fontWeight: 400, color: 'var(--text-secondary)', marginLeft: '8px' }}>
                        — {annualData.employee.full_name} ({annualData.employee.employee_code})
                      </span>
                    )}
                  </h3>
                </div>

                <div style={{ overflowX: 'auto' }}>
                  <table className="table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px' }}>
                    <thead>
                      <tr style={{ background: 'var(--surface-subtle)', borderBottom: '1px solid var(--border-default)' }}>
                        <th style={{ padding: '12px 14px' }}>Kỳ tháng</th>
                        <th style={{ padding: '12px 10px', textAlign: 'center' }}>Công thực</th>
                        <th style={{ padding: '12px 12px', textAlign: 'right' }}>Lương CB thực</th>
                        <th style={{ padding: '12px 12px', textAlign: 'right' }}>Phụ cấp</th>
                        <th style={{ padding: '12px 12px', textAlign: 'right' }}>Hoa hồng</th>
                        <th style={{ padding: '12px 12px', textAlign: 'right' }}>Thưởng</th>
                        <th style={{ padding: '12px 12px', textAlign: 'right', fontWeight: 700 }}>Tổng Gross</th>
                        <th style={{ padding: '12px 12px', textAlign: 'right' }}>Bảo hiểm (10.5%)</th>
                        <th style={{ padding: '12px 14px', textAlign: 'right', fontWeight: 800, color: 'var(--status-success)' }}>THỰC LĨNH NET</th>
                        <th style={{ padding: '12px 10px', textAlign: 'center' }}>Trạng thái</th>
                      </tr>
                    </thead>
                    <tbody>
                      {annualData.monthly_records && annualData.monthly_records.length > 0 ? (
                        annualData.monthly_records.map((rec: any, idx: number) => {
                          const gross = rec.gross_income ?? 0
                          const net = rec.net_salary ?? 0
                          const ins = rec.total_insurance ?? 0
                          const base = rec.actual_base_salary ?? 0
                          const allowances = (rec.position_allowance || 0) + (rec.seniority_allowance || 0) + (rec.project_allowance || 0) + (rec.meal_transport_allowance || 0)

                          return (
                            <tr key={idx} style={{ borderBottom: '1px solid var(--border-subtle)' }} className="table-row-hover">
                              <td style={{ padding: '12px 14px', fontWeight: 600 }}>
                                {rec.salary_period ? `Tháng ${parseInt(rec.salary_period.split('-')[1], 10)}/${rec.salary_period.split('-')[0]}` : rec.month_name || `Kỳ ${idx + 1}`}
                              </td>
                              <td style={{ padding: '12px 10px', textAlign: 'center' }}>{rec.actual_working_days ?? '-'}</td>
                              <td style={{ padding: '12px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>{formatCurrency(base)}</td>
                              <td style={{ padding: '12px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>{formatCurrency(allowances)}</td>
                              <td style={{ padding: '12px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>{formatCurrency(rec.commission_amount)}</td>
                              <td style={{ padding: '12px 12px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>{formatCurrency(rec.bonus_amount)}</td>
                              <td style={{ padding: '12px 12px', textAlign: 'right', fontWeight: 700, fontFamily: 'var(--font-mono)' }}>{formatCurrency(gross)}</td>
                              <td style={{ padding: '12px 12px', textAlign: 'right', color: 'var(--status-error)', fontWeight: 600, fontFamily: 'var(--font-mono)' }}>-{formatCurrency(ins)}</td>
                              <td style={{ padding: '12px 14px', textAlign: 'right', fontWeight: 800, color: 'var(--status-success)', fontFamily: 'var(--font-mono)' }}>{formatCurrency(net)}</td>
                              <td style={{ padding: '12px 10px', textAlign: 'center' }}>
                                <span className={`badge ${getStatusBadgeClass(rec.payment_status)}`}>
                                  {getStatusLabel(rec.payment_status)}
                                </span>
                              </td>
                            </tr>
                          )
                        })
                      ) : (
                        <tr>
                          <td colSpan={10} style={{ padding: '36px', textAlign: 'center', color: 'var(--text-secondary)' }}>
                            Chưa có dữ liệu bảng lương trong năm {selectedYear}
                          </td>
                        </tr>
                      )}
                    </tbody>
                    {/* Annual Summary Row */}
                    {annualData.monthly_records && annualData.monthly_records.length > 0 && (
                      <tfoot>
                        <tr style={{ background: 'var(--surface-subtle)', fontWeight: 800, borderTop: '2px solid var(--border-default)' }}>
                          <td style={{ padding: '14px' }}>TỔNG CỘNG ({selectedYear})</td>
                          <td style={{ padding: '14px', textAlign: 'center' }}>-</td>
                          <td style={{ padding: '14px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>-</td>
                          <td style={{ padding: '14px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>-</td>
                          <td style={{ padding: '14px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>{formatCurrency(annualData.total_commission_year)}</td>
                          <td style={{ padding: '14px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>{formatCurrency(annualData.total_bonus_year)}</td>
                          <td style={{ padding: '14px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>{formatCurrency(annualData.total_gross_income_year)}</td>
                          <td style={{ padding: '14px', textAlign: 'right', color: 'var(--status-error)', fontWeight: 700, fontFamily: 'var(--font-mono)' }}>-{formatCurrency(annualData.total_insurance_deducted_year)}</td>
                          <td style={{ padding: '14px', textAlign: 'right', color: 'var(--status-success)', fontSize: '15px', fontWeight: 800, fontFamily: 'var(--font-mono)' }}>{formatCurrency(annualData.total_net_salary_year)}</td>
                          <td style={{ padding: '14px', textAlign: 'center' }}>✓</td>
                        </tr>
                      </tfoot>
                    )}
                  </table>
                </div>
              </div>
            </>
          ) : (
            <div className="card" style={{ padding: '48px', textAlign: 'center' }}>
              <EmptyState
                icon={Icons.chart}
                title="Chưa có dữ liệu năm"
                description={`Không tìm thấy bản ghi thu nhập năm ${selectedYear}. Vui lòng chọn năm khác hoặc chọn nhân sự khác.`}
              />
            </div>
          )}
        </div>
      )}

      {/* ========================================================================= */}
      {/* Modal quy định chấm công và quy chế tính lương */}
      {/* ========================================================================= */}
      {attendanceBlock && <AttendanceApprovalWarning review={attendanceBlock} onClose={() => setAttendanceBlock(null)} />}
      {confirmation&&<div className="modal-overlay no-print"><div className="modal" role="alertdialog" aria-modal="true" aria-label="Xác nhận thao tác bảng lương" style={{maxWidth:440,padding:24}}><h2>Xác nhận bảng lương</h2><p>{confirmation.message}</p><div className="modal-footer"><button className="btn btn-secondary" onClick={()=>setConfirmation(null)}>Hủy</button><button className="btn btn-primary" onClick={()=>{const action=confirmation.action;setConfirmation(null);void action()}}>Xác nhận</button></div></div></div>}
      {reopenDialogOpen&&<PayrollReopenDialog period={selectedPeriod} busy={actionLoading} onClose={()=>setReopenDialogOpen(false)} onSubmit={handleReopenPeriod}/>}
      {importDialogOpen && (
        <PayrollImportDialog
          period={selectedPeriod}
          onClose={() => setImportDialogOpen(false)}
          onSuccess={async () => {
            await fetchPayrolls()
            await fetchImportStatus()
          }}
        />
      )}
      {unconfirmPayroll&&<PayrollUnconfirmDialog payroll={unconfirmPayroll} busy={actionLoading} onClose={()=>setUnconfirmPayroll(null)} onSubmit={handleUnconfirmPayroll}/>}
      {adjustmentPayroll&&<PayrollAdjustmentDialog payroll={adjustmentPayroll} busy={actionLoading} onClose={()=>setAdjustmentPayroll(null)} onSave={handleSaveAdjustment}/>}
      {isAttendanceRulesOpen && (
        <PayrollRegulationDialog
          initialTab="attendance"
          onClose={() => {
            setIsAttendanceRulesOpen(false)
            fetchPayrolls()
            fetchWorkingDays(selectedPeriod)
          }}
        />
      )}
      {isPayrollRegulationOpen && (
        <PayrollRegulationDialog
          initialTab={payrollRegulationInitialTab}
          onClose={() => {
            setIsPayrollRegulationOpen(false)
            fetchPayrolls()
            fetchWorkingDays(selectedPeriod)
            void fetchHolidaysForYear(Number(selectedPeriod.slice(0, 4)), true)
          }}
        />
      )}

      {/* ========================================================================= */}
      {/* RENDER ACTION DROPDOWN PORTAL */}
      {renderActionMenu()}

      {/* MODAL 2: PRINTABLE MONTHLY PAYSLIP POPUP OVERLAY (PDF / A4) */}
      {/* ========================================================================= */}
      {/* ========================================================================= */}
      {/* MODAL 2: PRINTABLE MONTHLY PAYSLIP POPUP OVERLAY (PDF / A4) */}
      {/* ========================================================================= */}
      {isMonthlyPrintModalOpen && monthlyPrintData && (() => {
        const printDate = parsePrintDate(monthlyPrintData.generated_date)
        const grossIncome = monthlyPrintData.summary?.gross_income ?? selectedPayroll?.gross_income
        const totalDeduction = monthlyPrintData.summary?.total_deduction ?? selectedPayroll?.total_deduction
        const netSalary = monthlyPrintData.summary?.net_salary ?? selectedPayroll?.net_salary
        const netInWords = monthlyPrintData.summary?.net_salary_in_words ?? (selectedPayroll as any)?.net_salary_in_words

        return createPortal(
          <div className="modal-overlay print-active-overlay" onClick={() => setIsMonthlyPrintModalOpen(false)}>
            <div className="modal print-modal" onClick={(e) => e.stopPropagation()} style={{ maxWidth: '880px', padding: 0, maxHeight: '92vh' }}>
              {/* Modal Header */}
              <div className="modal-header no-print">
                <h2 className="modal-title" style={{ fontSize: '16px' }}>
                  Bản In Phiếu Lương Tháng (Khổ A4)
                </h2>
                <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                  <button className="btn btn-primary btn-sm" onClick={() => window.print()}>
                    {Icons.printer}
                    In phiếu lương (PDF)
                  </button>
                  <button
                    className="modal-close"
                    onClick={() => setIsMonthlyPrintModalOpen(false)}
                    title="Đóng"
                  >
                    {Icons.close}
                  </button>
                </div>
              </div>

              {/* A4 Sheet Body */}
              <div className="payslip-modal-body" style={{ overflowY: 'auto', padding: '16px', background: 'var(--surface-ground)' }}>
                <div className="payslip-a4-modal">
                  {/* 1. Header 2 cột Quốc hiệu - Tên cơ quan */}
                  <div className="payslip-a4-national-header">
                    <div className="payslip-hdr-org">
                      <div className="payslip-org-name">{monthlyPrintData.company?.name}</div>
                      <div className="payslip-org-sub">HỆ THỐNG PHÂN PHỐI & CHUỖI BÁN LẺ TOÀN QUỐC</div>
                      <div style={{ fontSize: '10.5px', color: '#1e3a8a', fontWeight: 600, marginTop: '1px' }}>
                        Đơn vị: {monthlyPrintData.employee?.store_name || 'Hệ thống TechZone'}
                      </div>
                      <div className="payslip-doc-number">
                        Số: <strong>#{monthlyPrintData.payroll_code || 'PLT'}</strong>/PL-TZ
                      </div>
                    </div>

                    <div className="payslip-hdr-motto">
                      <div className="payslip-motto-country">CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</div>
                      <div className="payslip-motto-subtitle">Độc lập – Tự do – Hạnh phúc</div>
                      <div className="payslip-motto-line"></div>
                      <div className="payslip-doc-date">
                        TP. Hồ Chí Minh, ngày {printDate.day} tháng {printDate.month} năm {printDate.year}
                      </div>
                    </div>
                  </div>

                  {/* 2. Tiêu đề văn bản */}
                  <div className="payslip-a4-title-section">
                    <div className="payslip-doc-main-title">
                      {monthlyPrintData.payslip_title || 'PHIẾU THANH TOÁN TIỀN LƯƠNG'}
                    </div>
                    <div style={{ fontWeight: 600, fontSize: '12px', color: '#1e3a8a', marginBottom: '2px' }}>
                      Kỳ chi trả: {monthlyPrintData.salary_period} • Đơn vị tính: Việt Nam Đồng (VNĐ)
                    </div>
                    <div className="payslip-doc-legal-basis">
                      (Căn cứ Bộ luật Lao động số 45/2019/QH14 và Quy chế trả lương, trả thưởng nội bộ TechZone)
                    </div>
                  </div>

                  {/* 3. Phần I: Thông tin nhân sự */}
                  <div className="payslip-sec-title">I. THÔNG TIN NHÂN SỰ THỤ HƯỞNG</div>
                  <div className="payslip-a4-info-grid">
                    <div>Họ và tên nhân viên: <strong style={{ textTransform: 'uppercase' }}>{monthlyPrintData.employee?.full_name}</strong></div>
                    <div>Mã số nhân viên: <strong>{monthlyPrintData.employee?.employee_code}</strong></div>
                    <div>Chức danh / Vị trí: <strong>{monthlyPrintData.employee?.position_name}</strong></div>
                    <div>Đơn vị / Chi nhánh: <strong>{monthlyPrintData.employee?.store_name}</strong></div>
                    <div>Lương hợp đồng: <strong style={{ color: '#1e3a8a' }}>{formatCurrency(monthlyPrintData.summary?.contract_salary ?? selectedPayroll?.contract_salary)}</strong></div>
                    <div>Tài khoản ngân hàng: <strong>{monthlyPrintData.employee?.bank_account_no || monthlyPrintData.employee?.bank_account || 'Chưa cập nhật'}</strong></div>
                    <div>Ngân hàng thụ hưởng: <strong>{monthlyPrintData.employee?.bank_name || 'Chưa cập nhật'}</strong></div>
                  </div>

                  {/* 4. Phần II: Thống kê ngày công & chế độ nghỉ phép */}
                  <div className="payslip-sec-title">II. THỐNG KÊ NGÀY CÔNG & CHẾ ĐỘ NGHỈ PHÉP</div>
                  <div className="payslip-a4-attendance-grid">
                    <div>Công chuẩn: <strong>{monthlyPrintData.attendance?.standard_working_days ?? selectedPayroll?.standard_working_days ?? 26} ngày</strong></div>
                    <div>Công thực tế: <strong>{monthlyPrintData.attendance?.actual_working_days ?? selectedPayroll?.actual_working_days ?? 0} ngày</strong></div>
                    <div>Phép năm có lương: <strong>{monthlyPrintData.attendance?.paid_leave_days ?? selectedPayroll?.paid_leave_days ?? 0} ngày</strong></div>
                    <div>Nghỉ Lễ/Tết có lương: <strong>{monthlyPrintData.attendance?.holiday_paid_days ?? selectedPayroll?.holiday_paid_days ?? 0} ngày</strong></div>
                    <div>Nghỉ không lương: <strong>{monthlyPrintData.attendance?.unpaid_leave_days ?? selectedPayroll?.unpaid_leave_days ?? 0} ngày</strong></div>
                    {(monthlyPrintData.attendance?.maternity_leave_days ?? selectedPayroll?.maternity_leave_days ?? 0) > 0 && (
                      <div>Nghỉ thai sản (BHXH): <strong style={{ color: '#be185d' }}>{monthlyPrintData.attendance?.maternity_leave_days ?? selectedPayroll?.maternity_leave_days} ngày làm</strong></div>
                    )}
                    <div>
                      Vắng không phép: <strong>{monthlyPrintData.attendance?.confirmed_absent_days ?? selectedPayroll?.confirmed_absent_days ?? 0} ngày</strong>
                      {(monthlyPrintData.attendance?.pre_join_days ?? selectedPayroll?.pre_join_days ?? 0) > 0 && (
                        <span style={{ fontSize: '10px', color: '#64748b', marginLeft: '4px' }}>
                          (vào làm {formatDate(monthlyPrintData.attendance?.join_date ?? selectedPayroll?.join_date)}, {monthlyPrintData.attendance?.pre_join_days ?? selectedPayroll?.pre_join_days} ngày chưa tính công)
                        </span>
                      )}
                      {(monthlyPrintData.attendance?.post_resign_days ?? selectedPayroll?.post_resign_days ?? 0) > 0 && (
                        <span style={{ fontSize: '10px', color: '#64748b', marginLeft: '4px' }}>
                          (nghỉ việc {formatDate(monthlyPrintData.attendance?.resignation_date ?? selectedPayroll?.resignation_date)}, {monthlyPrintData.attendance?.post_resign_days ?? selectedPayroll?.post_resign_days} ngày sau nghỉ)
                        </span>
                      )}
                    </div>
                    <div>Định mức ca: <strong>{monthlyPrintData.attendance?.daily_standard_hours ?? selectedPayroll?.daily_standard_hours ?? 8}h/ngày</strong></div>
                    <div>Giờ công thực: <strong>{monthlyPrintData.attendance?.actual_work_hours ?? 0} giờ</strong></div>
                    <div>Đi trễ: <strong>{monthlyPrintData.attendance?.late_count ?? (monthlyPrintData.attendance?.late_minutes ? 1 : 0)} lần</strong></div>
                    <div>OT làm thêm: <strong>{monthlyPrintData.attendance?.approved_overtime_hours ?? monthlyPrintData.attendance?.actual_overtime_hours ?? 0} giờ</strong></div>
                    {(monthlyPrintData.attendance?.unworked_hours ?? selectedPayroll?.unworked_hours ?? 0) > 0 && (
                      <div style={{ gridColumn: 'span 2' }}>
                        Giờ trễ / thiếu: <strong>{monthlyPrintData.attendance?.unworked_hours ?? selectedPayroll?.unworked_hours} giờ</strong>
                      </div>
                    )}
                  </div>

                  {/* 5. Phần III: Các khoản thu nhập & khấu trừ */}
                  <div className="payslip-sec-title">III. CHI TIẾT THU NHẬP & CÁC KHOẢN KHẤU TRỪ</div>
                  <div className="payslip-columns">
                    {/* Cột 1: Thu nhập GROSS */}
                    <div>
                      <table className="payslip-a4-table">
                        <thead>
                          <tr>
                            <th style={{ width: '60%' }}>1. CÁC KHOẢN THU NHẬP (GROSS)</th>
                            <th style={{ textAlign: 'right', width: '40%' }}>Số tiền (VNĐ)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {printableEarnings?.map((e: any, idx: number) => (
                            <tr key={idx}>
                              <td>
                                <div style={{ fontWeight: 600 }}>{e.item_name || e.name}</div>
                                {e.calculation_formula && (
                                  <div style={{ fontSize: '10px', color: '#64748b', fontStyle: 'italic' }}>
                                    {e.calculation_formula}
                                  </div>
                                )}
                              </td>
                              <td style={{ textAlign: 'right', fontWeight: 600 }}>
                                {e.amount > 0 ? ("+" + formatCurrency(e.amount)) : formatCurrency(e.amount)}
                              </td>
                            </tr>
                          ))}
                          <tr className="payslip-a4-total-row">
                            <td style={{ fontWeight: 700, color: '#1e3a8a' }}>TỔNG THU NHẬP (GROSS)</td>
                            <td style={{ textAlign: 'right', color: '#1e3a8a', fontSize: '12px', fontWeight: 700 }}>
                              {formatCurrency(grossIncome)}
                            </td>
                          </tr>
                        </tbody>
                      </table>
                    </div>

                    {/* Cột 2: Khấu trừ */}
                    <div>
                      <table className="payslip-a4-table">
                        <thead>
                          <tr>
                            <th style={{ width: '60%' }}>2. CÁC KHOẢN GIẢM TRỪ (DEDUCTIONS)</th>
                            <th style={{ textAlign: 'right', width: '40%' }}>Số tiền (VNĐ)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {printableDeductions?.map((d: any, idx: number) => {
                            const isPenalty = d.item_code === 'PENALTY'
                            const penCount = monthlyPrintData?.attendance?.penalized_late_count || (monthlyPrintData?.attendance?.late_count) || Math.round(Number(d.amount) / 50000)
                            const displayName = isPenalty && penCount > 0 ? `Phạt vi phạm quy chế chấm công (${penCount} lần đi muộn > 15 phút)` : (d.item_name || d.name)
                            return (
                            <tr key={idx}>
                              <td>
                                <div style={{ fontWeight: 600, color: '#991b1b' }}>{displayName}</div>
                                {d.calculation_formula && (
                                  <div style={{ fontSize: '10px', color: '#64748b', fontStyle: 'italic' }}>
                                    {d.calculation_formula}
                                  </div>
                                )}
                              </td>
                              <td style={{ textAlign: 'right', color: '#dc2626', fontWeight: 600 }}>
                                -{formatCurrency(d.amount)}
                              </td>
                            </tr>
                          )})}
                          <tr className="payslip-a4-total-row">
                            <td style={{ fontWeight: 700, color: '#991b1b' }}>TỔNG GIẢM TRỪ</td>
                            <td style={{ textAlign: 'right', color: '#dc2626', fontSize: '12px', fontWeight: 700 }}>
                              -{formatCurrency(totalDeduction)}
                            </td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* 3. Chế độ thai sản BHXH (nếu có) */}
                  {(monthlyPrintData.bhxh_benefits?.length || 0) > 0 && (
                    <table className="payslip-a4-table" style={{ marginTop: '10px' }}>
                      <thead>
                        <tr>
                          <th style={{ width: '65%', color: '#be185d' }}>3. CHẾ ĐỘ THAI SẢN CĂN CỨ BHXH (LUẬT BHXH 2024 — MIỄN THUẾ TNCN)</th>
                          <th style={{ textAlign: 'right', width: '35%', color: '#be185d' }}>Số tiền (VNĐ)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {monthlyPrintData.bhxh_benefits.map((b: any, idx: number) => (
                          <tr key={idx}>
                            <td>
                              <div style={{ fontWeight: 600, color: '#9d174d' }}>{b.item_name || b.name}</div>
                              {b.calculation_formula && (
                                <div style={{ fontSize: '10px', color: '#64748b', fontStyle: 'italic' }}>{b.calculation_formula}</div>
                              )}
                            </td>
                            <td style={{ textAlign: 'right', fontWeight: 600, color: '#be185d' }}>+{formatCurrency(b.amount)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}

                  {/* Thực lĩnh NET */}
                  <div className="payslip-a4-highlight-box">
                    <div className="payslip-a4-net-label">THỰC LĨNH CHUYỂN KHOẢN (NET):</div>
                    <div className="payslip-a4-net-amount">{formatCurrency(netSalary)}</div>
                  </div>

                  {netInWords && (
                    <div className="payslip-a4-words">
                      Số tiền bằng chữ: <strong>{netInWords}</strong>
                    </div>
                  )}

                  {/* 6. Phần IV: Xác nhận & Chữ ký các bên */}
                  <div className="payslip-sec-title">IV. XÁC NHẬN & CHỮ KÝ CÁC BÊN</div>
                  <div className="payslip-a4-signatures">
                    <div>
                      <div className="payslip-a4-sign-title">NGƯỜI NHẬN LƯƠNG</div>
                      <div className="payslip-a4-sign-note">(Ký, ghi rõ họ tên)</div>
                      <div className="payslip-a4-sign-space"></div>
                      <div className="payslip-a4-sign-name" style={{ textTransform: 'uppercase' }}>
                        {monthlyPrintData.employee?.full_name || ''}
                      </div>
                    </div>
                    <div>
                      <div className="payslip-a4-sign-title">KẾ TOÁN TIỀN LƯƠNG</div>
                      <div className="payslip-a4-sign-note">(Ký, ghi rõ họ tên)</div>
                      <div className="payslip-a4-sign-space"></div>
                      <div className="payslip-a4-sign-name">Người lập biểu</div>
                    </div>
                    <div>
                      <div className="payslip-a4-sign-title">KẾ TOÁN TRƯỞNG</div>
                      <div className="payslip-a4-sign-note">(Ký, ghi rõ họ tên)</div>
                      <div className="payslip-a4-sign-space"></div>
                      <div className="payslip-a4-sign-name">Ban Tài chính - Kế toán</div>
                    </div>
                    <div>
                      <div className="payslip-a4-sign-title">GIÁM ĐỐC ĐIỀU HÀNH</div>
                      <div className="payslip-a4-sign-note">(Ký, đóng dấu)</div>
                      <div className="payslip-a4-sign-space"></div>
                      <div className="payslip-a4-sign-name">Đại diện pháp luật</div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Modal Footer */}
              <div className="modal-footer no-print" style={{ padding: '14px 20px', background: 'var(--surface-card)' }}>
                <button className="btn btn-secondary" onClick={() => setIsMonthlyPrintModalOpen(false)}>
                  Đóng
                </button>
                <button className="btn btn-primary" onClick={() => window.print()}>
                  {Icons.printer}
                  In phiếu lương (PDF)
                </button>
              </div>
            </div>
          </div>,
          document.body
        )
      })()}

      {/* ========================================================================= */}
      {/* MODAL 3: PRINTABLE ANNUAL SALARY SHEET POPUP OVERLAY (PDF / A4) */}
      {/* ========================================================================= */}
      {isAnnualPrintModalOpen && annualData && (() => {
        const printDate = parsePrintDate(annualData.generated_date)
        const salaryYear = annualData.salary_year || selectedYear

        return createPortal(
          <div className="modal-overlay print-active-overlay" onClick={() => setIsAnnualPrintModalOpen(false)}>
            <div className="modal print-modal" onClick={(e) => e.stopPropagation()} style={{ maxWidth: '900px', padding: 0, maxHeight: '92vh' }}>
              {/* Header */}
              <div className="modal-header no-print">
                <h2 className="modal-title" style={{ fontSize: '16px' }}>
                  Bản In Bảng Lương Năm {salaryYear} (Khổ A4)
                </h2>
                <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                  <button className="btn btn-primary btn-sm" onClick={() => window.print()}>
                    {Icons.printer}
                    In bảng lương năm (PDF)
                  </button>
                  <button
                    className="modal-close"
                    onClick={() => setIsAnnualPrintModalOpen(false)}
                    title="Đóng"
                  >
                    {Icons.close}
                  </button>
                </div>
              </div>

              {/* A4 Sheet Body */}
              <div className="payslip-modal-body" style={{ overflowY: 'auto', padding: '16px', background: 'var(--surface-ground)' }}>
                <div className="payslip-a4-modal">
                  {/* 1. Header 2 cột Quốc hiệu - Tên cơ quan */}
                  <div className="payslip-a4-national-header">
                    <div className="payslip-hdr-org">
                      <div className="payslip-org-name">{annualData.company?.name}</div>
                      <div className="payslip-org-sub">HỆ THỐNG PHÂN PHỐI & CHUỖI BÁN LẺ TOÀN QUỐC</div>
                      <div style={{ fontSize: '10.5px', color: '#1e3a8a', fontWeight: 600, marginTop: '1px' }}>
                        Đơn vị: {annualData.employee?.store_name || 'Hệ thống TechZone'}
                      </div>
                      <div className="payslip-doc-number">
                        Số: <strong>#{salaryYear}</strong>/BTTN-TZ
                      </div>
                    </div>

                    <div className="payslip-hdr-motto">
                      <div className="payslip-motto-country">CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</div>
                      <div className="payslip-motto-subtitle">Độc lập – Tự do – Hạnh phúc</div>
                      <div className="payslip-motto-line"></div>
                      <div className="payslip-doc-date">
                        TP. Hồ Chí Minh, ngày {printDate.day} tháng {printDate.month} năm {printDate.year}
                      </div>
                    </div>
                  </div>

                  {/* 2. Tiêu đề văn bản */}
                  <div className="payslip-a4-title-section">
                    <div className="payslip-doc-main-title">
                      BẢNG TỔNG HỢP THU NHẬP NĂM {salaryYear}
                    </div>
                    <div className="payslip-doc-legal-basis">
                      (Phục vụ quyết toán thuế TNCN, đối soát bảo hiểm xã hội và lưu trữ hồ sơ nhân sự TechZone)
                    </div>
                  </div>

                  {/* 3. Phần I: Thông tin nhân sự */}
                  <div className="payslip-sec-title">I. THÔNG TIN NHÂN SỰ</div>
                  <div className="payslip-a4-info-grid">
                    <div>Họ và tên nhân viên: <strong style={{ textTransform: 'uppercase' }}>{annualData.employee?.full_name}</strong></div>
                    <div>Mã số nhân viên: <strong>{annualData.employee?.employee_code}</strong></div>
                    <div>Chức danh / Vị trí: <strong>{annualData.employee?.position || annualData.employee?.position_name || 'Nhân viên'}</strong></div>
                    <div>Đơn vị / Chi nhánh: <strong>{annualData.employee?.store_name || annualData.company?.name}</strong></div>
                    <div>Số CMND / CCCD: <strong>{annualData.employee?.id_card_number || '—'}</strong></div>
                    <div>Mã số thuế cá nhân: <strong>{annualData.employee?.tax_code || '—'}</strong></div>
                  </div>

                  {/* 4. Phần II: Bảng chi tiết 12 tháng */}
                  <div className="payslip-sec-title">II. BẢNG CHI TIẾT CÁC KỲ THU NHẬP TRONG NĂM</div>
                  <table className="payslip-a4-table" style={{ fontSize: '10.5px' }}>
                    <thead>
                      <tr>
                        <th style={{ width: '12%' }}>Kỳ tháng</th>
                        <th style={{ textAlign: 'center', width: '7%' }}>Công</th>
                        <th style={{ textAlign: 'right', width: '12%' }}>Lương CB</th>
                        <th style={{ textAlign: 'right', width: '11%' }}>Phụ cấp</th>
                        <th style={{ textAlign: 'right', width: '11%' }}>Hoa hồng</th>
                        <th style={{ textAlign: 'right', width: '11%' }}>Thưởng</th>
                        <th style={{ textAlign: 'right', width: '12%' }}>Tổng Gross</th>
                        <th style={{ textAlign: 'right', width: '11%' }}>Bảo hiểm</th>
                        <th style={{ textAlign: 'right', width: '13%' }}>Thực lĩnh NET</th>
                      </tr>
                    </thead>
                    <tbody>
                      {annualData.monthly_records?.map((rec: any, idx: number) => {
                        const allowances = (rec.position_allowance || 0) + (rec.seniority_allowance || 0) + (rec.project_allowance || 0) + (rec.meal_transport_allowance || 0)
                        return (
                          <tr key={idx}>
                            <td style={{ fontWeight: 600 }}>
                              {rec.salary_period ? `Tháng ${parseInt(rec.salary_period.split('-')[1], 10)}/${rec.salary_period.split('-')[0]}` : rec.month_name || `Kỳ ${idx + 1}`}
                            </td>
                            <td style={{ textAlign: 'center' }}>{rec.actual_working_days ?? '—'}</td>
                            <td style={{ textAlign: 'right' }}>{formatCurrency(rec.actual_base_salary)}</td>
                            <td style={{ textAlign: 'right' }}>{formatCurrency(allowances)}</td>
                            <td style={{ textAlign: 'right' }}>{formatCurrency(rec.commission_amount)}</td>
                            <td style={{ textAlign: 'right' }}>{formatCurrency(rec.bonus_amount)}</td>
                            <td style={{ textAlign: 'right', fontWeight: 600 }}>{formatCurrency(rec.gross_income)}</td>
                            <td style={{ textAlign: 'right', color: '#dc2626' }}>-{formatCurrency(rec.total_insurance)}</td>
                            <td style={{ textAlign: 'right', fontWeight: 700, color: '#15803d' }}>{formatCurrency(rec.net_salary)}</td>
                          </tr>
                        )
                      })}
                      <tr className="payslip-a4-total-row" style={{ fontSize: '11px' }}>
                        <td colSpan={2} style={{ fontWeight: 700 }}>TỔNG CẢ NĂM</td>
                        <td colSpan={2} style={{ textAlign: 'center' }}>—</td>
                        <td style={{ textAlign: 'right' }}>{formatCurrency(annualData.total_commission_year)}</td>
                        <td style={{ textAlign: 'right' }}>{formatCurrency(annualData.total_bonus_year)}</td>
                        <td style={{ textAlign: 'right', color: '#1e3a8a', fontWeight: 700 }}>{formatCurrency(annualData.total_gross_income_year)}</td>
                        <td style={{ textAlign: 'right', color: '#dc2626', fontWeight: 700 }}>-{formatCurrency(annualData.total_insurance_deducted_year)}</td>
                        <td style={{ textAlign: 'right', color: '#15803d', fontSize: '12px', fontWeight: 700 }}>{formatCurrency(annualData.total_net_salary_year)}</td>
                      </tr>
                    </tbody>
                  </table>

                  {/* Hộp thực lĩnh cả năm */}
                  <div className="payslip-a4-highlight-box">
                    <div className="payslip-a4-net-label">TỔNG THU NHẬP THỰC NHẬN CẢ NĂM (NET):</div>
                    <div className="payslip-a4-net-amount">{formatCurrency(annualData.total_net_salary_year)}</div>
                  </div>

                  {annualData.net_salary_in_words && (
                    <div className="payslip-a4-words">
                      Số tiền bằng chữ: <strong>{annualData.net_salary_in_words}</strong>
                    </div>
                  )}

                  {/* 5. Phần III: Xác nhận & Chữ ký các bên */}
                  <div className="payslip-sec-title">III. XÁC NHẬN & CHỮ KÝ CÁC BÊN</div>
                  <div className="payslip-a4-signatures">
                    <div>
                      <div className="payslip-a4-sign-title">NGƯỜI LAO ĐỘNG</div>
                      <div className="payslip-a4-sign-note">(Ký, ghi rõ họ tên)</div>
                      <div className="payslip-a4-sign-space"></div>
                      <div className="payslip-a4-sign-name" style={{ textTransform: 'uppercase' }}>
                        {annualData.employee?.full_name || ''}
                      </div>
                    </div>
                    <div>
                      <div className="payslip-a4-sign-title">KẾ TOÁN LẬP BẢNG</div>
                      <div className="payslip-a4-sign-note">(Ký, ghi rõ họ tên)</div>
                      <div className="payslip-a4-sign-space"></div>
                      <div className="payslip-a4-sign-name">Người lập biểu</div>
                    </div>
                    <div>
                      <div className="payslip-a4-sign-title">KẾ TOÁN TRƯỞNG</div>
                      <div className="payslip-a4-sign-note">(Ký, ghi rõ họ tên)</div>
                      <div className="payslip-a4-sign-space"></div>
                      <div className="payslip-a4-sign-name">Ban Tài chính - Kế toán</div>
                    </div>
                    <div>
                      <div className="payslip-a4-sign-title">GIÁM ĐỐC ĐIỀU HÀNH</div>
                      <div className="payslip-a4-sign-note">(Ký, đóng dấu)</div>
                      <div className="payslip-a4-sign-space"></div>
                      <div className="payslip-a4-sign-name">Đại diện pháp luật</div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Modal Footer */}
              <div className="modal-footer no-print" style={{ padding: '14px 20px', background: 'var(--surface-card)' }}>
                <button className="btn btn-secondary" onClick={() => setIsAnnualPrintModalOpen(false)}>
                  Đóng
                </button>
                <button className="btn btn-primary" onClick={() => window.print()}>
                  {Icons.printer}
                  In bảng lương năm (PDF)
                </button>
              </div>
            </div>
          </div>,
          document.body
        )
      })()}

      {/* Modal Lọc & Tìm kiếm nâng cao Bảng lương */}
      <EmployeeAdvancedSearchModal
        isOpen={showAdvancedModal}
        onClose={() => setShowAdvancedModal(false)}
        onApply={(conditions, matchMode) => {
          setSearchMatchMode(matchMode)
          setAdvancedSearch(conditions)
        }}
        onClear={() => setAdvancedSearch([])}
        initialConditions={advancedSearch}
        initialMatchMode={searchMatchMode}
        fields={payrollSearchFields}
        title="Lọc & tìm kiếm bảng lương nâng cao"
        entityLabel="phiếu lương"
      />
    </div>
  )
}

