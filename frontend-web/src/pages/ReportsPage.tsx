import { useState, useEffect, useMemo, useRef, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ComposedChart,
} from 'recharts'

import { StatCard } from '../components/common/StatCard'
import { MonthPicker } from '../components/common/MonthPicker'
import {
  reportApi,
  storeApi,
  payrollApi,
} from '../services/api'
import {
  CHART_COLORS,
  PALETTE_CATEGORIES,
  formatChartCurrency,
  formatFullCurrency,
  formatChartNumber,
} from '../components/charts/chartTheme'
import { CustomChartTooltip } from '../components/charts/CustomChartTooltip'
import { ReportsPrintModal } from './ReportsPrintModal'
import { PeriodPayrollReport, type MatrixViewMode } from '../components/reports/PeriodPayrollReport'
import type { DrilldownColumn } from '../components/reports/ReportDrilldownModal'
import type { SearchFieldConfig } from '../components/common/AdvancedSearchModal'
import {
  AdvancedSearchFilterBar,
  EmployeeAdvancedSearchModal,
  type SearchCondition,
  type SearchField,
} from '../components/EmployeeAdvancedSearchModal'
import { Icons } from '../components/common/Icons'
import { canAccessPath } from '../constants/navigation'
import { fieldsWithData, matchesSearchConditions } from '../utils/searchConditions'
import { Eye, Table as TableIcon, ExternalLink } from 'lucide-react'
import type {
  DemographicsReportData,
  HeadcountTrendPoint,
  PayrollTrendPoint,
  AttendanceSummaryData,
  LeaveSummaryData,
  SalesPerformanceReportData,
  HRStatusReportData,
} from '../types'

import './ReportsPage.css'

export interface ReportsPageProps {
  user: any
}

// Phạm vi dự án HRM: Cơ cấu nhân sự, Quỹ lương, Chấm công và Bảng Ma trận Thống kê Quý/Năm
type ReportTab = 'demographics' | 'payroll' | 'attendance' | 'matrix'

// Bảng màu trầm tinh tế cho biểu đồ (nổi rõ dữ liệu trên nền trắng-đen Vero, tự tối ưu cho Light/Dark)
const MUTED_CHART_PALETTE = [
  'var(--chart-1)',
  'var(--chart-2)',
  'var(--chart-3)',
  'var(--chart-4)',
  'var(--chart-5)',
]

const reportLegendLabel = (label: string) => <span style={{ color: 'var(--text-secondary)' }}>{label}</span>

// 1. Bộ lọc cho Biểu đồ Thâm niên công tác ("Thâm niên gắn bó với TechZone")
const SENIORITY_FILTER_FIELDS: SearchFieldConfig[] = [
  { key: 'seniority_years', label: 'Số năm công tác', type: 'number', placeholder: 'vd: 2' },
  { key: 'seniority_group', label: 'Khoảng thâm niên', type: 'select', placeholder: 'Chọn khoảng thâm niên...' },
  { key: 'position_name', label: 'Chức vụ', type: 'select', placeholder: 'Chọn chức vụ...' },
  { key: 'store_name', label: 'Cơ sở / Chi nhánh', type: 'select', placeholder: 'Chọn chi nhánh...' },
  { key: 'full_name', label: 'Họ và tên nhân sự', type: 'string', placeholder: 'Họ tên nhân viên...' },
  { key: 'employee_code', label: 'Mã NV', type: 'string', placeholder: 'TZ-...' },
  { key: 'basic_salary', label: 'Lương thỏa thuận HĐ', type: 'number', placeholder: 'vd: 10000000' },
  { key: 'join_date', label: 'Ngày vào làm', type: 'date' },
]

// 2. Bộ lọc cho Biểu đồ Trình độ học vấn ("Cơ cấu trình độ học vấn")
const EDUCATION_FILTER_FIELDS: SearchFieldConfig[] = [
  { key: 'education_level', label: 'Trình độ học vấn', type: 'select', placeholder: 'Chọn trình độ học vấn...' },
  { key: 'position_name', label: 'Chức vụ', type: 'select', placeholder: 'Chọn chức vụ...' },
  { key: 'store_name', label: 'Cơ sở / Chi nhánh', type: 'select', placeholder: 'Chọn chi nhánh...' },
  { key: 'full_name', label: 'Họ và tên nhân sự', type: 'string', placeholder: 'Họ tên nhân viên...' },
  { key: 'employee_code', label: 'Mã NV', type: 'string', placeholder: 'TZ-...' },
  { key: 'seniority_years', label: 'Thâm niên (năm)', type: 'number', placeholder: 'vd: 3' },
  { key: 'basic_salary', label: 'Lương thỏa thuận HĐ', type: 'number', placeholder: 'vd: 10000000' },
]

// 3. Bộ lọc cho Biểu đồ Mức lương hợp đồng ("Phân khúc mức lương thỏa thuận theo HĐ")
const SALARY_BRACKET_FILTER_FIELDS: SearchFieldConfig[] = [
  { key: 'salary_bracket', label: 'Khung mức lương', type: 'select', placeholder: 'Chọn khung lương...' },
  { key: 'basic_salary', label: 'Lương cơ bản HĐ', type: 'number', placeholder: 'vd: 10000000' },
  { key: 'position_name', label: 'Chức vụ', type: 'select', placeholder: 'Chọn chức vụ...' },
  { key: 'store_name', label: 'Cơ sở / Chi nhánh', type: 'select', placeholder: 'Chọn chi nhánh...' },
  { key: 'full_name', label: 'Họ và tên nhân sự', type: 'string', placeholder: 'Họ tên nhân viên...' },
  { key: 'employee_code', label: 'Mã NV', type: 'string', placeholder: 'TZ-...' },
  { key: 'seniority_years', label: 'Thâm niên (năm)', type: 'number', placeholder: 'vd: 2' },
]

// 4. Bộ lọc cho Nhân sự chung & Phân bổ theo Cơ sở ("EMPLOYEE_FILTER_FIELDS")
const EMPLOYEE_FILTER_FIELDS: SearchFieldConfig[] = [
  { key: 'store_name', label: 'Cơ sở / Chi nhánh', type: 'select', placeholder: 'Chọn cửa hàng...' },
  { key: 'position_name', label: 'Chức vụ', type: 'select', placeholder: 'Chọn chức vụ...' },
  { key: 'education_level', label: 'Trình độ học vấn', type: 'select', placeholder: 'Chọn học vấn...' },
  { key: 'full_name', label: 'Họ và tên', type: 'string', placeholder: 'Họ tên nhân viên...' },
  { key: 'employee_code', label: 'Mã NV', type: 'string', placeholder: 'TZ-...' },
  { key: 'seniority_years', label: 'Thâm niên (năm)', type: 'number', placeholder: 'vd: 2' },
  { key: 'basic_salary', label: 'Lương HĐ', type: 'number', placeholder: 'vd: 10000000' },
  { key: 'join_date', label: 'Ngày vào làm', type: 'date' },
]

// 4b. Bộ lọc cho Tình hình nhân sự tháng (Đang làm, Nghỉ phép, Thôi việc)
const MONTHLY_STATUS_FILTER_FIELDS: SearchFieldConfig[] = [
  { key: 'status_label', label: 'Tình trạng nhân sự', type: 'select', placeholder: 'Chọn tình trạng (Đang làm, Thôi việc...)' },
  { key: 'store_name', label: 'Cơ sở / Chi nhánh', type: 'select', placeholder: 'Chọn chi nhánh...' },
  { key: 'position_name', label: 'Chức vụ', type: 'select', placeholder: 'Chọn chức vụ...' },
  { key: 'full_name', label: 'Họ và tên nhân sự', type: 'string', placeholder: 'Họ tên nhân viên...' },
  { key: 'employee_code', label: 'Mã NV', type: 'string', placeholder: 'TZ-...' },
  { key: 'education_level', label: 'Trình độ học vấn', type: 'select', placeholder: 'Chọn học vấn...' },
  { key: 'salary_bracket', label: 'Khung mức lương', type: 'select', placeholder: 'Chọn khung lương...' },
  { key: 'seniority_years', label: 'Thâm niên (năm)', type: 'number', placeholder: 'vd: 2' },
  { key: 'basic_salary', label: 'Lương thỏa thuận HĐ', type: 'number', placeholder: 'vd: 10000000' },
  { key: 'join_date', label: 'Ngày vào làm', type: 'date' },
  { key: 'resignation_date', label: 'Ngày thôi việc', type: 'date' },
]

// 5. Bộ lọc Nghỉ phép ("LEAVE_FILTER_FIELDS")
const LEAVE_FILTER_FIELDS: SearchFieldConfig[] = [
  { key: 'type_name', label: 'Loại nghỉ phép', type: 'select', placeholder: 'Chọn loại nghỉ...' },
  { key: 'status_label', label: 'Trạng thái duyệt', type: 'select', placeholder: 'Chọn trạng thái...' },
  { key: 'store_name', label: 'Cơ sở / Chi nhánh', type: 'select', placeholder: 'Chọn cơ sở...' },
  { key: 'total_days', label: 'Số ngày nghỉ phép', type: 'number', placeholder: 'vd: 3' },
  { key: 'employee_name', label: 'Họ và tên nhân sự', type: 'string', placeholder: 'Tên nhân sự...' },
  { key: 'employee_code', label: 'Mã NV', type: 'string', placeholder: 'TZ-...' },
  { key: 'start_date', label: 'Ngày bắt đầu nghỉ', type: 'date' },
  { key: 'end_date', label: 'Ngày kết thúc nghỉ', type: 'date' },
  { key: 'reason', label: 'Lý do xin nghỉ', type: 'string', placeholder: 'Lý do...' },
]

// 6. Bộ lọc Chấm công ("ATTENDANCE_FILTER_FIELDS")
const ATTENDANCE_FILTER_FIELDS: SearchFieldConfig[] = [
  { key: 'status_label', label: 'Trạng thái chấm công', type: 'select', placeholder: 'Chọn trạng thái...' },
  { key: 'store_name', label: 'Cơ sở / Chi nhánh', type: 'select', placeholder: 'Chọn cơ sở...' },
  { key: 'late_minutes', label: 'Số phút đi muộn', type: 'number', placeholder: 'vd: 15' },
  { key: 'early_minutes', label: 'Số phút về sớm', type: 'number', placeholder: 'vd: 10' },
  { key: 'actual_work_hours', label: 'Giờ làm thực tế', type: 'number', placeholder: 'vd: 8' },
  { key: 'overtime_hours', label: 'Giờ tăng ca (OT)', type: 'number', placeholder: 'vd: 2' },
  { key: 'work_date', label: 'Ngày công', type: 'date' },
  { key: 'employee_name', label: 'Họ và tên nhân sự', type: 'string', placeholder: 'Tên nhân sự...' },
  { key: 'employee_code', label: 'Mã NV', type: 'string', placeholder: 'TZ-...' },
]

// 7. Bộ lọc Quỹ lương ("PAYROLL_FILTER_FIELDS")
const PAYROLL_FILTER_FIELDS: SearchFieldConfig[] = [
  { key: 'payment_status', label: 'Trạng thái thanh toán', type: 'select', placeholder: 'Chọn trạng thái...' },
  { key: 'store_name', label: 'Cơ sở / Chi nhánh', type: 'select', placeholder: 'Chọn chi nhánh...' },
  { key: 'gross_income', label: 'Tổng thu nhập Gross', type: 'number', placeholder: 'vd: 15000000' },
  { key: 'net_salary', label: 'Thực lĩnh Net', type: 'number', placeholder: 'vd: 12000000' },
  { key: 'contract_salary', label: 'Lương thỏa thuận HĐ', type: 'number', placeholder: 'vd: 10000000' },
  { key: 'actual_working_days', label: 'Số ngày công thực tế', type: 'number', placeholder: 'vd: 22' },
  { key: 'total_allowances', label: 'Tổng tiền phụ cấp', type: 'number', placeholder: 'vd: 1000000' },
  { key: 'bonus_amount', label: 'Tiền khen thưởng', type: 'number', placeholder: 'vd: 2000000' },
  { key: 'total_insurance', label: 'Trích nộp BHXH', type: 'number', placeholder: 'vd: 800000' },
  { key: 'employee_name', label: 'Họ và tên nhân sự', type: 'string', placeholder: 'Tên nhân sự...' },
  { key: 'employee_code', label: 'Mã NV', type: 'string', placeholder: 'TZ-...' },
]

const PAYROLL_DRILLDOWN_COLUMNS: DrilldownColumn[] = [
  {
    key: 'employee_name',
    title: 'Nhân viên',
    render: (r: any) => (
      <div>
        <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.employee_name}</div>
        <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code} • {r.store_name}</div>
      </div>
    ),
  },
  { key: 'salary_period', title: 'Kỳ lương', align: 'center' },
  {
    key: 'actual_working_days',
    title: 'Ngày công',
    align: 'center',
    render: (r: any) => <span>{r.actual_working_days ?? '—'}</span>,
  },
  {
    key: 'gross_income',
    title: 'Tổng Gross',
    align: 'right',
    render: (r: any) => (
      <span style={{ fontFamily: 'monospace', fontWeight: 600, color: 'var(--reports-info-text)' }}>
        {formatFullCurrency(r.gross_income || 0)}
      </span>
    ),
  },
  {
    key: 'net_salary',
    title: 'Thực lĩnh Net',
    align: 'right',
    render: (r: any) => (
      <span style={{ fontFamily: 'monospace', fontWeight: 800, color: 'var(--reports-success-text)' }}>
        {formatFullCurrency(r.net_salary || 0)}
      </span>
    ),
  },
  {
    key: 'payment_status',
    title: 'Trạng thái',
    align: 'center',
    render: (r: any) => (
      <span
        className={`badge ${r.payment_status === 'PAID'
            ? 'badge-success'
            : r.payment_status === 'CONFIRMED'
              ? 'badge-primary'
              : 'badge-warning'
          }`}
        style={{ fontSize: '11px' }}
      >
        {r.payment_status === 'PAID' ? 'Đã chi trả' : r.payment_status === 'CONFIRMED' ? 'Đã duyệt' : 'Bản nháp'}
      </span>
    ),
  },
]

const MONTHLY_STATUS_DRILLDOWN_COLUMNS: DrilldownColumn[] = [
  {
    key: 'full_name',
    title: 'Nhân viên',
    render: (r: any) => (
      <div>
        <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.full_name}</div>
        <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code} • {r.position_name}</div>
      </div>
    ),
  },
  {
    key: 'status_label',
    title: 'Tình trạng trong kỳ',
    align: 'center',
    render: (r: any) => {
      const cat = r.status_category
      const isResigned = cat
        ? (cat === 'RESIGNED_IN_PERIOD' || cat === 'RESIGNED')
        : (r.employment_status === 'RESIGNED' || r.employment_status === 'TERMINATED')
      const isOnLeave = cat
        ? cat === 'ON_LEAVE'
        : r.employment_status === 'ON_LEAVE'
      const isNewHire = cat === 'NEW_HIRE'
      const isProbation = cat
        ? cat === 'PROBATION'
        : r.employment_status === 'PROBATION'

      const badgeClass = isResigned
        ? 'badge-danger'
        : isOnLeave
          ? 'badge-warning'
          : isNewHire
            ? 'badge-info'
            : isProbation
              ? 'badge-secondary'
              : 'badge-success'

      return (
        <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: '3px' }}>
          <span className={`badge ${badgeClass}`} style={{ fontSize: '11px', padding: '3px 8px', fontWeight: 600 }}>
            {r.status_label || (isResigned ? 'Thôi việc' : isOnLeave ? 'Nghỉ phép' : 'Đang làm việc')}
          </span>
          {r.status_note && (
            <span style={{ fontSize: '10.5px', color: isResigned ? 'var(--status-danger)' : 'var(--text-tertiary)', fontWeight: isResigned ? 600 : 400 }}>
              {r.status_note}
            </span>
          )}
        </div>
      )
    },
  },
  { key: 'store_name', title: 'Cơ sở / Chi nhánh' },
  {
    key: 'education_level',
    title: 'Trình độ',
    align: 'center',
    render: (r: any) => <span>{r.education_level || '—'}</span>,
  },
  {
    key: 'seniority_years',
    title: 'Thâm niên',
    align: 'center',
    render: (r: any) => (
      <span style={{ fontWeight: 600 }}>
        {r.seniority_label || (r.seniority_years ? `${r.seniority_years} năm` : 'Dưới 1 năm')}
      </span>
    ),
  },
  {
    key: 'basic_salary',
    title: 'Lương HĐ',
    align: 'right',
    render: (r: any) => (
      <span style={{ fontFamily: 'monospace', fontWeight: 600, color: 'var(--reports-info-text)' }}>
        {r.basic_salary ? formatFullCurrency(r.basic_salary) : '—'}
      </span>
    ),
  },
]

function triggerBlobDownload(blob: Blob, filename: string) {
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  setTimeout(() => {
    window.URL.revokeObjectURL(url)
    document.body.removeChild(a)
  }, 500)
}

interface ReportsData {
  dashboardStats: any
  monthlyStatusFull: any
  demographics: DemographicsReportData | null
  headcountTrend: HeadcountTrendPoint[]
  payrollTrend: PayrollTrendPoint[]
  payrollFund: any
  attendanceSummary: AttendanceSummaryData | null
  leaveSummary: LeaveSummaryData | null
  salesReport: SalesPerformanceReportData | null
}

export function ReportsPage({ user }: ReportsPageProps) {
  const navigate = useNavigate()
  const canOpenPayroll = useMemo(() => canAccessPath('/payroll', user), [user])
  const canOpenEmployees = useMemo(() => canAccessPath('/employees', user), [user])
  const canOpenAttendance = useMemo(() => canAccessPath('/attendance', user), [user])
  const canOpenLeave = useMemo(() => canAccessPath('/leave', user), [user])
  const [activeTab, setActiveTab] = useState<ReportTab>('demographics')
  // Mặc định lấy kỳ là tháng hiện tại khi mở trang
  const [period, setPeriod] = useState<string>(() => {
    const now = new Date()
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
  })
  const [stores, setStores] = useState<any[]>([])
  const [selectedStoreId, setSelectedStoreId] = useState<number | undefined>(undefined)
  const [isExportingExcel, setIsExportingExcel] = useState<boolean>(false)
  const [isPrintModalOpen, setIsPrintModalOpen] = useState<boolean>(false)

  // Ổn định Animation biểu đồ: Chỉ chạy hiệu ứng lần đầu khi load (900ms), sau đó giữ nguyên trạng thái
  // để khi click vào không bị giật nhấp nháy hay reset ẩn hiện nhãn (ví dụ tspan Đi muộn)
  const [isChartAnimated, setIsChartAnimated] = useState<boolean>(true)
  useEffect(() => {
    const timer = setTimeout(() => {
      setIsChartAnimated(false)
    }, 900)
    return () => clearTimeout(timer)
  }, [])

  // State quản lý Giao diện Main - Subform (Master - Detail side-by-side)
  const [isSubformOpen, setIsSubformOpen] = useState<boolean>(false)
  const [isClosingSubform, setIsClosingSubform] = useState<boolean>(false)
  const [subformConfig, setSubformConfig] = useState<{
    title: string;
    subtitle?: string;
    tag?: string;
    columns: DrilldownColumn[];
    data: any[];
    filterFields: SearchFieldConfig[];
  }>({
    title: '',
    columns: [],
    data: [],
    filterFields: [],
  })
  const [subformSearch, setSubformSearch] = useState<string>('')
  const [subformConditions, setSubformConditions] = useState<SearchCondition[]>([])
  const [subformMatchMode, setSubformMatchMode] = useState<'AND' | 'OR'>('AND')
  const [showSubformSearch, setShowSubformSearch] = useState<boolean>(false)
  // Dropdown lọc nhanh luôn cộng dồn (VÀ), tách riêng với điều kiện tìm kiếm nâng cao
  const [subformQuickFilters, setSubformQuickFilters] = useState<Record<string, string>>({})

  // State quản lý Tab 4: Báo cáo Quỹ lương theo kỳ (Pivot + Top 5 Bar Chart)
  const [matrixYear, setMatrixYear] = useState<number>(() => new Date().getFullYear())
  const [matrixViewMode, setMatrixViewMode] = useState<MatrixViewMode>('store')
  const [matrixPayroll, setMatrixPayroll] = useState<any>(null)
  const [matrixByStore, setMatrixByStore] = useState<any>(null)
  const [matrixByEmployee, setMatrixByEmployee] = useState<any>(null)
  const [isLoadingMatrix, setIsLoadingMatrix] = useState<boolean>(false)
  // Bộ nhớ đệm bảng lương theo kỳ để mở Subform siêu tốc (0ms) và tránh gọi API / toast lặp lại
  const payrollsCacheRef = useRef<Record<string, any[]>>({})

  const openSubform = (config: {
    title: string;
    subtitle?: string;
    tag?: string;
    columns: DrilldownColumn[];
    data: any[];
    filterFields?: SearchFieldConfig[];
    initialQuickFilters?: Record<string, string>;
  }) => {
    setSubformConfig({
      title: config.title,
      subtitle: config.subtitle,
      tag: config.tag,
      columns: config.columns,
      data: config.data || [],
      filterFields: config.filterFields || EMPLOYEE_FILTER_FIELDS,
    })
    setSubformSearch('')
    setSubformConditions([])
    setSubformMatchMode('AND')
    setSubformQuickFilters(config.initialQuickFilters || {})
    setIsClosingSubform(false)
    setIsSubformOpen(true)
  }

  const closeSubform = useCallback(() => {
    setIsClosingSubform(true)
    setTimeout(() => {
      setIsSubformOpen(false)
      setIsClosingSubform(false)
    }, 200)
  }, [])

  useEffect(() => {
    if (!isSubformOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !showSubformSearch) closeSubform()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [isSubformOpen, showSubformSearch, closeSubform])

  // Tự động trích xuất các lựa chọn thực tế cho trường đang chọn (hỗ trợ lấy danh sách chi nhánh đầy đủ từ DB)
  const getOptionsForField = useCallback((fieldKey: string): { label: string; value: string; count: number }[] => {
    let data = subformConfig.data || []

    // 1. Nếu là Cơ sở / Chi nhánh (store_name): Lấy toàn bộ danh sách chi nhánh trong DB có phát sinh dữ liệu
    if (fieldKey === 'store_name') {
      const counts = new Map<string, number>()
      data.forEach((row: any) => {
        const val = row.store_name
        if (val) {
          const strVal = String(val).trim()
          counts.set(strVal, (counts.get(strVal) || 0) + 1)
        }
      })

      const storeMap = new Map<string, { label: string; value: string; count: number }>()

      // Đưa các cửa hàng từ DB có phát sinh dữ liệu vào danh sách
      stores.forEach((st: any) => {
        const sName = st.store_name || ''
        if (sName) {
          const count = counts.get(sName) || 0
          if (count > 0) {
            storeMap.set(sName, {
              label: `${sName} (${count})`,
              value: sName,
              count,
            })
          }
        }
      })

      // Đưa các cơ sở khác có trong data mà chưa có trong stores (ví dụ: 'Văn phòng chính')
      counts.forEach((count, sName) => {
        if (!storeMap.has(sName) && count > 0) {
          storeMap.set(sName, {
            label: `${sName} (${count})`,
            value: sName,
            count,
          })
        }
      })

      return Array.from(storeMap.values()).sort((a, b) => {
        if (b.count !== a.count) return b.count - a.count
        return a.label.localeCompare(b.label, 'vi')
      })
    }

    // Với các trường khác (Chức vụ, Học vấn, Trạng thái):
    // Áp dụng bộ lọc store_name (nếu đang chọn 1 chi nhánh) để tính số lượng chính xác cho chi nhánh đó
    const activeStore = subformQuickFilters['store_name']
    if (activeStore) {
      data = data.filter((row: any) => String(row.store_name || '').trim() === activeStore.trim())
    }

    if (data.length === 0) return []

    const counts = new Map<string, number>()

    data.forEach((row: any) => {
      const val = row[fieldKey]
      if (val !== undefined && val !== null) {
        const strVal = String(val).trim()
        if (strVal && strVal !== '—' && strVal !== 'undefined' && strVal !== 'null') {
          counts.set(strVal, (counts.get(strVal) || 0) + 1)
        }
      }
    })

    const options: { label: string; value: string; count: number }[] = []
    counts.forEach((count, val) => {
      let displayLabel = val
      if (fieldKey === 'payment_status') {
        if (val === 'PAID') displayLabel = 'Đã chi trả'
        else if (val === 'CONFIRMED') displayLabel = 'Đã duyệt'
        else if (val === 'DRAFT') displayLabel = 'Bản nháp'
      }
      options.push({
        label: `${displayLabel} (${count})`,
        value: val,
        count,
      })
    })

    return options.sort((a, b) => b.count - a.count)
  }, [subformConfig.data, stores, subformQuickFilters])

  // Trường tìm kiếm nâng cao của Subform, danh mục lấy từ dữ liệu thực tế
  const subformSearchFields = useMemo<SearchField[]>(
    () =>
      fieldsWithData(subformConfig.filterFields, subformConfig.data || []).map((f) => ({
        key: f.key,
        label: f.label,
        type: f.type === 'string' ? 'text' : f.type,
        group: 'Tiêu chí lọc',
        placeholder: f.placeholder || '',
        options: f.type === 'select'
          ? getOptionsForField(f.key).map(({ label, value }) => ({ label: label.replace(/ \(\d+\)$/, ''), value }))
          : undefined,
      })),
    [subformConfig.filterFields, subformConfig.data, getOptionsForField]
  )

  // Trợ giúp lọc nhanh theo Dropdown danh mục
  const handleQuickDropdownFilter = (fieldKey: string, value: string) => {
    setSubformQuickFilters((prev) => ({ ...prev, [fieldKey]: value }))
  }

  const getActiveFilterValue = (fieldKey: string): string => subformQuickFilters[fieldKey] || ''

  // Tải file CSV/Excel thực tế khi nhấn Xuất dữ liệu ở Subform
  const handleExportSubformData = () => {
    if (!filteredSubformData || filteredSubformData.length === 0) {
      toast.warning('Không có bản ghi nào để xuất file.')
      return
    }

    const headers = ['STT', ...subformConfig.columns.map((c) => c.title || c.key)]
    const rows = filteredSubformData.map((row, idx) => {
      const colValues = subformConfig.columns.map((col) => {
        let val = row[col.key]
        if (val === undefined || val === null) val = ''
        if (typeof val === 'number') return val
        return `"${String(val).replace(/"/g, '""')}"`
      })
      return [idx + 1, ...colValues].join(',')
    })

    const csvContent = '\uFEFF' + [headers.map((h) => `"${h}"`).join(','), ...rows].join('\r\n')
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const sanitizedTitle = (subformConfig.title || 'Du_Lieu_Chi_Tiet')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .replace(/[^a-zA-Z0-9_-]/g, '_')
    triggerBlobDownload(blob, `${sanitizedTitle}_${period}.csv`)
    toast.success(`Đã xuất thành công ${filteredSubformData.length} bản ghi sang file CSV/Excel!`)
  }

  // Xử lý Drilldown khi nhấp vào Biểu đồ Xu hướng quỹ lương
  const handlePayrollTrendClick = async (chartEvent: any) => {
    // Recharts ComposedChart click event có thể là activeLabel, hoặc trong activePayload, hoặc trên Bar entry
    const clickedPeriod =
      chartEvent?.activeLabel ||
      chartEvent?.period ||
      chartEvent?.payload?.period ||
      chartEvent?.activePayload?.[0]?.payload?.period ||
      chartEvent?.activePayload?.[0]?.payload?.month ||
      (typeof chartEvent === 'string' ? chartEvent : null)

    if (!clickedPeriod) return

    const cacheKey = `${clickedPeriod}_${selectedStoreId || 'all'}`
    let payrolls = payrollsCacheRef.current[cacheKey]

    if (!payrolls) {
      try {
        payrolls = await payrollApi.getAll({ period: clickedPeriod, store_id: selectedStoreId })
        payrollsCacheRef.current[cacheKey] = payrolls || []
      } catch (err: any) {
        console.warn('Lỗi tải chi tiết bảng lương kỳ:', err)
        payrolls = []
      }
    }

    openSubform({
      title: `Chi tiết bảng lương: Kỳ ${clickedPeriod}`,
      subtitle: payrolls && payrolls.length > 0
        ? `Ghi nhận ${payrolls.length} nhân sự | Tổng quỹ lương: ${formatFullCurrency(payrolls.reduce((sum: number, p: any) => sum + (p.gross_income || 0), 0))}`
        : `Kỳ ${clickedPeriod} chưa phát sinh bảng lương hoặc chưa được chốt lương.`,
      tag: 'Quỹ lương kỳ',
      filterFields: PAYROLL_FILTER_FIELDS,
      columns: PAYROLL_DRILLDOWN_COLUMNS,
      data: payrolls || [],
    })
  }

  // Xử lý Drilldown khi nhấp vào Biểu đồ Cơ cấu quỹ lương tháng
  const handlePayrollBreakdownClick = async (entry: any) => {
    const sliceName = entry?.name || entry?.payload?.name
    if (!sliceName) return

    const cacheKey = `${period}_${selectedStoreId || 'all'}`
    let payrolls = payrollsCacheRef.current[cacheKey]

    if (!payrolls) {
      try {
        payrolls = await payrollApi.getAll({ period, store_id: selectedStoreId })
        payrollsCacheRef.current[cacheKey] = payrolls || []
      } catch (err: any) {
        console.warn('Lỗi tải chi tiết cấu phần lương:', err)
        payrolls = []
      }
    }

    let sorted = [...(payrolls || [])]
    if (sliceName.includes('phụ cấp') || sliceName.includes('Phụ cấp')) {
      sorted.sort((a, b) => (b.total_allowances || 0) - (a.total_allowances || 0))
    } else if (sliceName.includes('Thưởng') || sliceName.includes('hoa hồng')) {
      sorted.sort((a, b) => ((b.bonus_amount || 0) + (b.commission_amount || 0)) - ((a.bonus_amount || 0) + (a.commission_amount || 0)))
    } else if (sliceName.includes('Bảo hiểm')) {
      sorted.sort((a, b) => (b.total_insurance || 0) - (a.total_insurance || 0))
    } else {
      sorted.sort((a, b) => (b.gross_income || 0) - (a.gross_income || 0))
    }

    openSubform({
      title: `Chi tiết cơ cấu: ${sliceName}`,
      subtitle: `Kỳ ${period} - Tổng giá trị: ${formatFullCurrency(entry?.value || 0)} (${sorted.length} nhân sự)`,
      tag: 'Cơ cấu lương',
      filterFields: PAYROLL_FILTER_FIELDS,
      columns: PAYROLL_DRILLDOWN_COLUMNS,
      data: sorted,
    })
  }

  // Lọc dữ liệu hiển thị trong Subform: Kết hợp Search nhanh + Dropdown lọc nhanh + Tìm kiếm nâng cao
  const filteredSubformData = useMemo(() => {
    let result = subformConfig.data || []
    if (subformSearch.trim()) {
      const term = subformSearch.toLowerCase().trim()
      result = result.filter((row: any) =>
        Object.values(row).some((val) => String(val || '').toLowerCase().includes(term))
      )
    }
    Object.entries(subformQuickFilters).forEach(([fieldKey, value]) => {
      if (value) result = result.filter((row: any) => String(row[fieldKey] ?? '').trim() === value.trim())
    })
    return result.filter((row: any) =>
      matchesSearchConditions(row, subformConditions, subformSearchFields, subformMatchMode)
    )
  }, [subformConfig.data, subformSearch, subformQuickFilters, subformConditions, subformSearchFields, subformMatchMode])

  // Backward compatibility cho print modal
  const [drilldownConfig, setDrilldownConfig] = useState<any>({ isOpen: false, title: '', columns: [], data: [] })

  // Dữ liệu cho các tabs
  const scope = useMemo(() => ({ values: {} as Partial<ReportsData> }),
    [period, selectedStoreId, user?.user_id])
  const [loaded, setLoaded] = useState<{ scope: typeof scope; values: Partial<ReportsData> }>()
  const values = loaded?.scope === scope ? loaded.values : {}
  const {
    dashboardStats, monthlyStatusFull, demographics = null, headcountTrend = [],
    payrollTrend = [], payrollFund, attendanceSummary, leaveSummary = null, salesReport = null,
  } = values
  const monthlyStatus: HRStatusReportData[] = Array.isArray(monthlyStatusFull)
    ? monthlyStatusFull
    : monthlyStatusFull?.by_store || []
  const isLoading = activeTab === 'demographics' ? !('monthlyStatusFull' in values)
    : activeTab === 'payroll' ? !('payrollTrend' in values) || !('payrollFund' in values)
    : activeTab === 'attendance' ? !('leaveSummary' in values) || !('attendanceSummary' in values)
    : false
  const printLoading = isPrintModalOpen && [
    'dashboardStats', 'monthlyStatusFull', 'demographics', 'payrollFund',
    'attendanceSummary', 'leaveSummary', 'salesReport',
  ].some(key => !(key in values))

  useEffect(() => {
    storeApi.getAll()
      .then(data => setStores(data || []))
      .catch(err => console.warn('Không thể tải danh sách cửa hàng:', err))
  }, [])

  useEffect(() => {
    let live = true
    const load = async <K extends keyof ReportsData>(
      key: K, fetchData: () => Promise<ReportsData[K]>, fallback: ReportsData[K],
    ) => {
      if (key in scope.values) return
      let value: ReportsData[K]
      try {
        value = await fetchData()
      } catch (error) {
        console.error('Lỗi khi tải dữ liệu báo cáo:', key, error)
        value = fallback
      }
      if (!live) return
      scope.values[key] = value
      setLoaded({ scope, values: { ...scope.values } })
    }

    const loadReports = async () => {
      const primary = load('monthlyStatusFull', () => reportApi.getMonthlyStatus(period, selectedStoreId), null)
      if (activeTab === 'demographics' || isPrintModalOpen) {
        void load('demographics', async () => {
          const data = await reportApi.getDemographics(selectedStoreId, false)
          return data ? {
            ...data,
            education: data.education || data.education_distribution || [],
            salary_range: data.salary_range || data.salary_distribution || [],
            seniority: data.seniority || data.seniority_distribution || [],
            gender: data.gender || [], age_group: data.age_group || [],
          } : null
        }, null)
        void load('dashboardStats', () => reportApi.getDashboardStats(period, selectedStoreId), null)
      }
      if (activeTab === 'demographics') {
        void load('headcountTrend', async () => {
          const data = await reportApi.getHeadcountTrend(6)
          return (data || []).map((point: any) => ({
            ...point, month: point.month || point.period || '',
            hired: point.hired ?? point.new_hires ?? 0, resigned: point.resigned ?? 0,
            active_total: point.active_total ?? point.active_count ?? 0,
          }))
        }, [])
        await primary
        if (!live) return
      }

      // Both reports also supply the cards above every tab.
      void load('payrollFund', async () => {
        const data = await reportApi.getPayrollFund(period, selectedStoreId)
        return data ? {
          ...data,
          total_net_salary: data.total_net_salary ?? data.company_totals?.total_net_fund ?? 0,
          total_gross_income: data.total_gross_income ?? data.company_totals?.total_gross_fund ?? 0,
          total_insurance_deducted: data.total_insurance_deducted ?? data.company_totals?.total_insurance ?? 0,
        } : null
      }, null)
      void load('attendanceSummary', async () => {
        const data = await reportApi.getAttendanceSummary(period, selectedStoreId)
        return data ? {
          ...data, on_time_rate: data.on_time_rate ?? data.ontime_rate ?? 100,
          total_working_hours: data.total_working_hours ?? 0,
          total_ot_hours: data.total_ot_hours ?? 0,
          by_status: data.by_status || data.status_distribution || [],
        } : null
      }, null)
      if (activeTab === 'payroll') {
        void load('payrollTrend', async () => {
          const rows = await reportApi.getPayrollTrend(6)
          return (rows || []).map((point: any) => ({
            ...point, period: point.period || point.salary_period || '',
            employee_count: point.employee_count ?? 0,
            gross_total: point.gross_total ?? point.total_gross ?? 0,
            net_total: point.net_total ?? point.total_net ?? 0,
            insurance_total: point.insurance_total ?? point.total_insurance ?? 0,
            bonus_total: point.bonus_total ?? point.total_bonuses ?? 0,
          }))
        }, [])
      }
      if (activeTab === 'attendance' || isPrintModalOpen) {
        void load('leaveSummary', async () => {
          const data = await reportApi.getLeaveSummary(period, selectedStoreId)
          return data ? {
            ...data,
            by_type: (data.by_type || []).map((type: any) => ({ ...type, days: type.days ?? type.total_days ?? 0 })),
            by_status: data.by_status || [],
          } : null
        }, null)
      }
      if (isPrintModalOpen) {
        void load('salesReport', async () => {
          const data = await reportApi.getSalesPerformance({ period, store_id: selectedStoreId })
          return data ? {
            ...data,
            summary: {
              ...(data.summary || {}),
              grand_total_revenue: data.summary?.grand_total_revenue ?? data.revenue_breakdown?.grand_total_revenue ?? 0,
              avg_kpi_completion_rate: data.summary?.avg_kpi_completion_rate ?? 0,
              total_sales_employees: data.summary?.total_sales_employees ?? (data.sales_staff_details?.length || 0),
            },
            records: data.records || data.sales_staff_details || [],
          } : null
        }, null)
      }
    }

    void loadReports()
    return () => { live = false }
  }, [activeTab, isPrintModalOpen, period, scope, selectedStoreId])

  useEffect(() => {
    if (activeTab !== 'matrix') return
    let live = true
    setIsLoadingMatrix(true)
    const loaders: Record<MatrixViewMode, () => Promise<any>> = {
      payroll: () => reportApi.getQuarterlyPayrollMatrix(matrixYear),
      store: () => reportApi.getPayrollMatrixByStore(matrixYear),
      employee: () => reportApi.getPayrollMatrixByEmployee(matrixYear),
    }
    const setters = { payroll: setMatrixPayroll, store: setMatrixByStore, employee: setMatrixByEmployee }
    loaders[matrixViewMode]().then(data => {
      if (live) setters[matrixViewMode](data)
    }).catch(error => {
      if (!live) return
      setters[matrixViewMode](null)
      console.error('Lỗi khi tải bảng ma trận:', error)
      toast.error('Không thể tải dữ liệu báo cáo theo kỳ')
    }).finally(() => {
      if (live) setIsLoadingMatrix(false)
    })
    return () => { live = false }
  }, [activeTab, matrixViewMode, matrixYear])

  // Xử lý xuất Excel đa sheet
  const handleExportOverviewExcel = async () => {
    try {
      setIsExportingExcel(true)
      toast.info('Đang kết xuất báo cáo Excel đa sheet TechZone...')
      const blob = await reportApi.exportOverviewExcel(period, selectedStoreId)
      const filename = `Bao_cao_tong_hop_TechZone_${period}${selectedStoreId ? `_CN${selectedStoreId}` : ''}.xlsx`
      triggerBlobDownload(blob, filename)
      toast.success('Đã tải xuống file Excel báo cáo tổng hợp!')
    } catch (err: any) {
      console.error('Lỗi xuất Excel:', err)
      toast.error(err.message || 'Không thể xuất file Excel báo cáo')
    } finally {
      setIsExportingExcel(false)
    }
  }

  // Tính toán số lượng an toàn
  const monthlyStatusList = useMemo(() => {
    return Array.isArray(monthlyStatus) ? monthlyStatus : []
  }, [monthlyStatus])

  // Danh sách cơ sở áp dụng: bao gồm cả Văn phòng chính (HQ, store_id = 0) để đối soát khớp 100% bảng
  const availableStores = useMemo(() => {
    const base =
      Array.isArray(stores) && stores.length > 0
        ? stores
        : monthlyStatusList
            .filter((s) => s.store_id)
            .map((s) => ({
              store_id: s.store_id,
              store_name: s.store_name,
              store_code: (s as any).store_code || `TZ-CN${s.store_id}`,
            }))
    const hasHq = base.some((s: any) => s.store_id === 0 || (s.store_code || '').toUpperCase() === 'HQ')
    return hasHq
      ? base
      : [{ store_id: 0, store_name: 'Văn phòng chính', store_code: 'HQ' }, ...base]
  }, [stores, monthlyStatusList])

  const totalEmployeesCount = useMemo(() => {
    if (dashboardStats?.total_employees !== undefined) {
      return dashboardStats.total_employees
    }
    if (selectedStoreId) {
      if (demographics?.total_employees !== undefined) return demographics.total_employees
      const matched = monthlyStatusList.find((s) => s.store_id === selectedStoreId)
      if (matched) return matched.total_staff || 0
    }
    return monthlyStatusList.reduce((acc, s) => acc + (s.total_staff || 0), 0)
  }, [dashboardStats, monthlyStatusList, selectedStoreId, demographics])

  const activeEmployeesCount = useMemo(() => {
    if (dashboardStats?.active_employees !== undefined) {
      return dashboardStats.active_employees
    }
    if (selectedStoreId) {
      if (Array.isArray(demographics?.details)) {
        return demographics.details.filter((d: any) => ['ACTIVE', 'PROBATION'].includes(d.employment_status)).length
      }
      const matched = monthlyStatusList.find((s) => s.store_id === selectedStoreId)
      if (matched) return matched.active_staff || 0
    }
    return monthlyStatusList.reduce((acc, s) => acc + (s.active_staff || 0), 0)
  }, [dashboardStats, monthlyStatusList, selectedStoreId, demographics])

  // Dữ liệu cho PieChart cơ cấu thu nhập Gross (100% Gross = Lương công + OT + Phụ cấp + Hoa hồng + Thưởng)
  const payrollBreakdownData = useMemo(() => {
    if (!payrollFund || !payrollFund.total_gross_income) return []
    const ct = payrollFund.company_totals || {}
    const totalGross = Number(payrollFund.total_gross_income || 0)
    const allowances = Number(payrollFund.total_allowances ?? ct.total_allowance_fund ?? 0)
    const overtime = Number(payrollFund.total_overtime ?? ct.total_overtime_fund ?? 0)
    const commissions = Number(payrollFund.total_commission_fund ?? ct.total_commission_fund ?? 0)
    const bonuses = Number(payrollFund.total_bonuses ?? ct.total_bonus_fund ?? 0)
    const workBase = Math.max(0, Math.round(totalGross - allowances - overtime - commissions - bonuses))

    return [
      { name: 'Lương theo ngày công', value: workBase, color: 'var(--chart-1)' },
      { name: 'Phụ cấp', value: allowances, color: 'var(--chart-2)' },
      { name: 'Hoa hồng doanh số', value: commissions, color: 'var(--chart-3)' },
      { name: 'Thưởng KPI & hiệu suất', value: bonuses, color: 'var(--chart-4)' },
      { name: 'Tăng ca (OT)', value: overtime, color: 'var(--chart-5)' },
    ].filter((item) => item.value > 0)
  }, [payrollFund])

  const latestPopulatedPayrollPeriod = useMemo(() => {
    const populated = (payrollTrend || []).filter((p: any) => Number(p.gross_total || 0) > 0)
    if (populated.length === 0) return null
    return populated[populated.length - 1].period || null
  }, [payrollTrend])

  // Dữ liệu cho PieChart Chấm công (màu ngữ nghĩa trầm dễ phân biệt từng trạng thái)
  const attendancePieData = useMemo(() => {
    if (!attendanceSummary?.by_status) return []
    const colorMap: Record<string, string> = {
      NORMAL: 'var(--chart-2)',         // Đúng giờ - Xanh ngọc trầm
      PRESENT: 'var(--chart-2)',
      ANNUAL_LEAVE: 'var(--chart-1)',   // Phép năm - Xanh dương trầm
      ON_LEAVE: 'var(--chart-1)',
      LATE: 'var(--chart-4)',           // Đi muộn - Cam đất trầm
      EARLY: '#b58938',                 // Về sớm - Vàng đồng trầm
      EARLY_LEAVE: '#b58938',
      LATE_AND_EARLY: 'var(--chart-3)', // Muộn & sớm - Tím khói
      MATERNITY_LEAVE: 'var(--chart-5)',// Thai sản - Hồng mận trầm
      SICK_LEAVE: '#5c7fa3',            // Ốm đau - Xanh xám
      ABSENT: '#b83b3b',                // Vắng mặt - Đỏ trầm
      UNPAID_LEAVE: '#71717a',          // Không lương - Xám trung tính
    }
    return attendanceSummary.by_status
      .map((item) => ({
        name: item.label,
        label: item.label,
        value: item.count,
        status: item.status,
        rate: item.rate,
        color: colorMap[item.status] || '#71717a',
      }))
      .sort((a, b) => b.value - a.value)
  }, [attendanceSummary])

  // Dữ liệu cho PieChart Nghỉ phép (màu trầm tinh tế)
  const leavePieData = useMemo(() => {
    if (!leaveSummary?.by_type) return []
    return leaveSummary.by_type.map((item, index) => ({
      name: item.type_name,
      type_name: item.type_name,
      value: item.days,
      days: item.days,
      count: item.count || 1,
      color: MUTED_CHART_PALETTE[index % MUTED_CHART_PALETTE.length],
    }))
  }, [leaveSummary])

  // Dữ liệu Stacked Bar Doanh số
  const salesChartData = useMemo(() => {
    if (!salesReport?.records) return []
    return salesReport.records.map((r) => ({
      name: r.employee_name,
      phone: r.phone_revenue || 0,
      laptop: r.laptop_revenue || 0,
      accessory: r.accessory_revenue || 0,
      total: r.total_revenue || 0,
      kpiRate: r.kpi_completion_rate || 0,
    }))
  }, [salesReport])

  // Xử lý Drilldown khi nhấp vào Biểu đồ Nghỉ phép
  const handleLeavePieClick = (entry: any) => {
    if (!entry) return
    const typeName = entry.name || entry.type_name || entry.payload?.name || entry.payload?.type_name
    const detailsList = Array.isArray(leaveSummary?.details) ? leaveSummary.details : []
    const filtered = detailsList.filter((d: any) => {
      if (!typeName) return false
      return (
        d.type_name === typeName ||
        (d.type_name && typeName && (d.type_name.includes(typeName) || typeName.includes(d.type_name)))
      )
    })
    openSubform({
      title: `Chi tiết đơn nghỉ phép: ${typeName}`,
      subtitle: `Kỳ ${period} - Tổng cộng ${entry.value || entry.days || 0} ngày nghỉ (${filtered.length} đơn)`,
      tag: 'Nghỉ phép',
      filterFields: LEAVE_FILTER_FIELDS,
      columns: [
        {
          key: 'employee_name',
          title: 'Nhân viên',
          render: (r: any) => (
            <div>
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.employee_name}</div>
              <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code} • {r.store_name}</div>
            </div>
          ),
        },
        {
          key: 'time',
          title: 'Thời gian nghỉ',
          align: 'center',
          render: (r: any) => (
            <div>
              <span style={{ fontWeight: 600 }}>{r.start_date}</span>
              {r.start_date !== r.end_date && <span> → {r.end_date}</span>}
              <div style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>({r.total_days} ngày)</div>
            </div>
          ),
        },
        {
          key: 'reason',
          title: 'Lý do xin nghỉ',
          render: (r: any) => <span style={{ color: 'var(--text-secondary)' }}>{r.reason || 'Không ghi lý do'}</span>,
        },
        {
          key: 'status',
          title: 'Trạng thái',
          align: 'center',
          render: (r: any) => (
            <span
              className={`badge ${r.status === 'HR_APPROVED'
                  ? 'badge-success'
                  : r.status === 'PENDING' || r.status === 'STORE_APPROVED'
                    ? 'badge-warning'
                    : 'badge-danger'
                }`}
            >
              {r.status_label || r.status}
            </span>
          ),
        },
      ],
      data: filtered,
    })
  }

  // Xử lý Drilldown khi nhấp vào Biểu đồ Chấm công
  const handleAttendancePieClick = (entry: any) => {
    if (!entry) return
    const statusVal = entry.status || entry.payload?.status
    const statusLabel = entry.name || entry.label || entry.payload?.name || entry.payload?.label || ''
    const detailsList = Array.isArray(attendanceSummary?.details) ? attendanceSummary.details : []

    const filtered = detailsList.filter((d: any) => {
      // 1. So khớp mã trạng thái chính xác
      if (statusVal && d.status === statusVal) return true
      // 2. So khớp nhãn tiếng Việt
      if (statusLabel && (d.status_label === statusLabel || d.status === statusLabel)) return true
      // 3. Mapping dự phòng hai chiều
      if (statusLabel === 'Đúng giờ' && (d.status === 'NORMAL' || d.status === 'PRESENT')) return true
      if (statusLabel === 'Đi muộn' && (d.status === 'LATE' || d.status === 'LATE_AND_EARLY')) return true
      if (statusLabel === 'Về sớm' && d.status === 'EARLY') return true
      if (statusLabel === 'Vắng mặt' && d.status === 'ABSENT') return true
      if (statusLabel === 'Nghỉ không lương' && d.status === 'UNPAID_LEAVE') return true
      if (statusLabel === 'Nghỉ phép năm' && d.status === 'ANNUAL_LEAVE') return true
      if (statusLabel === 'Nghỉ thai sản' && d.status === 'MATERNITY_LEAVE') return true
      if (statusLabel === 'Nghỉ ốm đau' && d.status === 'SICK_LEAVE') return true
      return false
    })

    openSubform({
      title: `Chi tiết lượt chấm công: ${statusLabel || statusVal}`,
      subtitle: `Kỳ ${period} - Ghi nhận ${filtered.length} lượt công`,
      tag: 'Chấm công',
      filterFields: ATTENDANCE_FILTER_FIELDS,
      columns: [
        {
          key: 'employee_name',
          title: 'Nhân viên',
          render: (r: any) => (
            <div>
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.employee_name}</div>
              <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code} • {r.store_name}</div>
            </div>
          ),
        },
        { key: 'work_date', title: 'Ngày làm việc', align: 'center' },
        {
          key: 'shift_time',
          title: 'Check-in / Out',
          align: 'center',
          render: (r: any) => (
            <span style={{ fontFamily: 'monospace' }}>
              {r.check_in_time || '—'} - {r.check_out_time || '—'}
            </span>
          ),
        },
        {
          key: 'hours',
          title: 'Giờ làm & OT',
          align: 'center',
          render: (r: any) => (
            <span>
              {r.actual_work_hours}h {Number(r.overtime_hours) > 0 && <span style={{ color: 'var(--reports-warning-text)' }}>(OT: {r.overtime_hours}h)</span>}
            </span>
          ),
        },
        {
          key: 'late',
          title: 'Đi muộn',
          align: 'center',
          render: (r: any) => (
            <span>
              {Number(r.late_minutes) > 0 ? (
                <span style={{ color: 'var(--reports-error-text)', fontWeight: 600 }}>{r.late_minutes} phút</span>
              ) : (
                <span style={{ color: 'var(--text-tertiary)' }}>0p</span>
              )}
            </span>
          ),
        },
        {
          key: 'status',
          title: 'Trạng thái',
          align: 'center',
          render: (r: any) => (
            <span
              className={`badge ${r.status === 'NORMAL' || r.status === 'PRESENT'
                  ? 'badge-success'
                  : r.status === 'LATE' || r.status === 'EARLY' || r.status === 'LATE_AND_EARLY'
                    ? 'badge-warning'
                    : 'badge-danger'
                }`}
            >
              {r.status_label || r.status}
            </span>
          ),
        },
      ],
      data: filtered,
    })
  }

  // Xử lý Drilldown khi nhấp vào Thẻ StatCard Tổng quân số kỳ (hoặc các chip trạng thái Đang làm, Nghỉ phép, Thôi việc)
  const handleHeadcountKpiClick = (filterCategory?: string) => {
    const detailsList = Array.isArray(monthlyStatusFull?.details) ? monthlyStatusFull.details : (demographics?.details || [])
    const filtered = filterCategory
      ? detailsList.filter((d: any) => {
        const cat = d.status_category
        if (filterCategory === 'RESIGNED') {
          return cat ? (cat === 'RESIGNED_IN_PERIOD' || cat === 'RESIGNED') : false
        }
        if (filterCategory === 'ON_LEAVE') {
          return cat ? cat === 'ON_LEAVE' : false
        }
        if (filterCategory === 'ACTIVE') {
          return cat ? (cat === 'ACTIVE' || cat === 'PROBATION' || cat === 'NEW_HIRE') : true
        }
        if (filterCategory === 'NEW_HIRE') {
          return Boolean(d.is_new_hire || cat === 'NEW_HIRE')
        }
        return true
      })
      : detailsList

    const titlePrefix = filterCategory === 'RESIGNED'
      ? 'Danh sách nhân sự đã nghỉ việc'
      : filterCategory === 'ON_LEAVE'
        ? 'Danh sách nhân sự đang nghỉ phép'
        : filterCategory === 'ACTIVE'
          ? 'Danh sách nhân sự đang làm việc'
          : filterCategory === 'NEW_HIRE'
            ? 'Danh sách nhân sự tuyển mới'
            : 'Báo cáo tình hình nhân sự tháng'

    const activeCount = monthlyStatusFull?.total_active_employees ?? activeEmployeesCount
    const onLeaveCount = monthlyStatusFull?.total_on_leave_employees ?? 0
    const resignedCount = monthlyStatusFull?.total_resigned_employees ?? dashboardStats?.resigned_employees ?? 0

    openSubform({
      title: `${titlePrefix}: Kỳ ${period}`,
      subtitle: `Hiển thị ${filtered.length} nhân sự | Toàn kỳ: Đang làm ${activeCount} • Nghỉ phép ${onLeaveCount} • Nghỉ việc ${resignedCount}`,
      tag: 'Tình hình nhân sự theo tháng',
      filterFields: MONTHLY_STATUS_FILTER_FIELDS,
      columns: MONTHLY_STATUS_DRILLDOWN_COLUMNS,
      data: filtered,
    })
  }

  // Mở bảng tổng hợp thông tin nhân sự: Trình độ, Mức lương, Thâm niên
  const handleDemographicsOverviewClick = () => {
    const detailsList = Array.isArray(demographics?.details) ? demographics.details : []
    openSubform({
      title: `Thông tin nhân sự: Trình độ, Mức lương & Thâm niên`,
      subtitle: `Tổng cộng ${detailsList.length} nhân sự đang công tác | Lương HĐ TB: ${formatFullCurrency(demographics?.summary?.avg_basic_salary || 0)} • Thâm niên TB: ${demographics?.summary?.avg_seniority_years || 0} năm`,
      tag: 'Cơ cấu nhân sự',
      filterFields: EMPLOYEE_FILTER_FIELDS,
      columns: [
        {
          key: 'full_name',
          title: 'Nhân viên',
          render: (r: any) => (
            <div>
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.full_name}</div>
              <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code} • {r.position_name}</div>
            </div>
          ),
        },
        { key: 'store_name', title: 'Cơ sở / Chi nhánh' },
        {
          key: 'education_level',
          title: 'Trình độ học vấn',
          align: 'center',
          render: (r: any) => (
            <span className="badge badge-info" style={{ fontSize: '11px' }}>
              {r.education_level || '—'}
            </span>
          ),
        },
        {
          key: 'seniority_years',
          title: 'Thâm niên',
          align: 'center',
          render: (r: any) => (
            <div>
              <div style={{ fontWeight: 600 }}>
                {r.seniority_label || (r.seniority_years ? `${r.seniority_years} năm` : 'Dưới 1 năm')}
              </div>
              <div style={{ fontSize: '10.5px', color: 'var(--text-tertiary)' }}>{r.seniority_group}</div>
            </div>
          ),
        },
        {
          key: 'basic_salary',
          title: 'Mức lương HĐ',
          align: 'right',
          render: (r: any) => (
            <div>
              <div style={{ fontFamily: 'monospace', fontWeight: 700, color: 'var(--reports-info-text)' }}>
                {r.basic_salary ? formatFullCurrency(r.basic_salary) : 'Chưa có HĐ'}
              </div>
              <div style={{ fontSize: '10.5px', color: 'var(--text-tertiary)' }}>{r.salary_bracket}</div>
            </div>
          ),
        },
      ],
      data: detailsList,
    })
  }

  const handlePayrollKpiClick = () => {
    setActiveTab('payroll')
    if (payrollFund?.details && payrollFund.details.length > 0) {
      openSubform({
        title: `Chi tiết bảng lương toàn hệ thống: Kỳ ${period}`,
        subtitle: `Tổng cộng ${payrollFund.details.length} bảng lương | Quỹ Net: ${formatFullCurrency(payrollFund.total_net_salary || 0)}`,
        tag: 'Quỹ lương kỳ',
        filterFields: PAYROLL_FILTER_FIELDS,
        columns: PAYROLL_DRILLDOWN_COLUMNS,
        data: payrollFund.details,
      })
    }
  }

  const handleAttendanceKpiClick = () => {
    setActiveTab('attendance')
    if (attendanceSummary?.details && attendanceSummary.details.length > 0) {
      openSubform({
        title: `Chi tiết chấm công chuyên cần: Kỳ ${period}`,
        subtitle: `Tổng cộng ${attendanceSummary.details.length} bản ghi | Tỷ lệ đúng giờ: ${attendanceSummary.on_time_rate ? `${attendanceSummary.on_time_rate.toFixed(1)}%` : '100%'}`,
        tag: 'Chuyên cần kỳ',
        filterFields: ATTENDANCE_FILTER_FIELDS,
        columns: [
          {
            key: 'employee_name',
            title: 'Nhân viên',
            render: (r: any) => (
              <div>
                <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.employee_name}</div>
                <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code} • {r.store_name}</div>
              </div>
            ),
          },
          { key: 'work_date', title: 'Ngày công', align: 'center' },
          { key: 'status_label', title: 'Trạng thái', align: 'center' },
          { key: 'actual_work_hours', title: 'Giờ làm', align: 'center', render: (r: any) => <span>{r.actual_work_hours || 0}h</span> },
          { key: 'late_minutes', title: 'Đi muộn', align: 'center', render: (r: any) => <span>{r.late_minutes ? `${r.late_minutes}p` : '—'}</span> },
          { key: 'overtime_hours', title: 'Tăng ca', align: 'center', render: (r: any) => <span>{r.overtime_hours ? `${r.overtime_hours}h` : '—'}</span> },
        ],
        data: attendanceSummary.details,
      })
    }
  }

  // Xử lý Drilldown khi nhấp vào Biểu đồ Xu hướng quân số hệ thống
  const handleHeadcountTrendClick = (chartEvent: any) => {
    const clickedMonth = chartEvent?.activePayload?.[0]?.payload?.month || chartEvent?.month
    if (!clickedMonth) return
    const allList = Array.isArray(monthlyStatusFull?.details)
      ? monthlyStatusFull.details
      : (Array.isArray(demographics?.details) ? demographics.details : [])

    // Lọc đúng nhân sự đã gia nhập tính đến tháng được chọn và chưa thôi việc trước tháng đó
    const filteredByMonth = allList.filter((d: any) => {
      const joinMonth = d.join_date ? String(d.join_date).slice(0, 7) : ''
      const resignMonth = d.resignation_date ? String(d.resignation_date).slice(0, 7) : ''
      if (joinMonth && joinMonth > clickedMonth) return false
      if (resignMonth && resignMonth < clickedMonth) return false
      return true
    })

    const newHiresInMonth = filteredByMonth.filter(
      (d: any) => d.join_date && String(d.join_date).slice(0, 7) === clickedMonth
    ).length

    openSubform({
      title: `Danh sách quân số: Tháng ${clickedMonth}`,
      subtitle: `Ghi nhận ${filteredByMonth.length} nhân sự trong tháng ${clickedMonth} (Tuyển mới: ${newHiresInMonth} NS)`,
      tag: 'Quân số hệ thống',
      filterFields: EMPLOYEE_FILTER_FIELDS,
      columns: [
        {
          key: 'full_name',
          title: 'Họ và Tên',
          render: (r: any) => {
            const isJoinedThisMonth = r.join_date && String(r.join_date).slice(0, 7) === clickedMonth
            return (
              <div>
                <div style={{ fontWeight: 600, color: 'var(--text-primary)', display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <span>{r.full_name}</span>
                  {isJoinedThisMonth && (
                    <span className="badge badge-info" style={{ fontSize: '10px', padding: '1px 6px' }}>Mới tuyển</span>
                  )}
                </div>
                <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code}</div>
              </div>
            )
          },
        },
        { key: 'position_name', title: 'Chức vụ' },
        { key: 'store_name', title: 'Cơ sở / Chi nhánh' },
        {
          key: 'seniority_years',
          title: 'Thâm niên',
          align: 'center',
          render: (r: any) => (
            <span>{r.seniority_label || (r.seniority_years ? `${r.seniority_years} năm` : 'Dưới 1 năm')}</span>
          ),
        },
        {
          key: 'basic_salary',
          title: 'Lương HĐ',
          align: 'right',
          render: (r: any) => (
            <span style={{ fontFamily: 'monospace', fontWeight: 600, color: 'var(--reports-info-text)' }}>
              {r.basic_salary ? formatFullCurrency(r.basic_salary) : '—'}
            </span>
          ),
        },
      ],
      data: filteredByMonth,
    })
  }

  // Xử lý Drilldown khi nhấp vào Biểu đồ Học vấn
  const handleEducationBarClick = (entry: any) => {
    if (!entry) return
    const levelName = entry.level_name || entry.education_level || entry.name
    const detailsList = Array.isArray(demographics?.details) ? demographics.details : []
    const filtered = detailsList.filter((d: any) => d.education_level === levelName)
    openSubform({
      title: `Danh sách nhân sự: Trình độ ${levelName}`,
      subtitle: `Tổng cộng ${filtered.length} nhân sự có trình độ này`,
      tag: 'Trình độ học vấn',
      filterFields: EDUCATION_FILTER_FIELDS,
      columns: [
        {
          key: 'full_name',
          title: 'Họ và Tên',
          render: (r: any) => (
            <div>
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.full_name}</div>
              <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code}</div>
            </div>
          ),
        },
        { key: 'education_level', title: 'Trình độ' },
        { key: 'position_name', title: 'Chức vụ' },
        { key: 'store_name', title: 'Cơ sở / Chi nhánh' },
        {
          key: 'seniority_years',
          title: 'Thâm niên',
          align: 'center',
          render: (r: any) => (
            <span>{r.seniority_label || (r.seniority_years ? `${r.seniority_years} năm` : 'Dưới 1 năm')}</span>
          ),
        },
        {
          key: 'basic_salary',
          title: 'Lương HĐ',
          align: 'right',
          render: (r: any) => (
            <span style={{ fontFamily: 'monospace', fontWeight: 600, color: 'var(--reports-info-text)' }}>
              {r.basic_salary ? formatFullCurrency(r.basic_salary) : '—'}
            </span>
          ),
        },
      ],
      data: filtered,
    })
  }

  // Xử lý Drilldown khi nhấp vào Biểu đồ Thâm niên
  const handleSeniorityPieClick = (entry: any) => {
    if (!entry) return
    const groupName = entry.seniority_group || entry.name
    const detailsList = Array.isArray(demographics?.details) ? demographics.details : []
    const filtered = detailsList.filter((d: any) => d.seniority_group === groupName)
    openSubform({
      title: `Danh sách nhân sự: Thâm niên ${groupName}`,
      subtitle: `Tổng cộng ${filtered.length} nhân sự thuộc nhóm thâm niên này`,
      tag: 'Thâm niên công tác',
      filterFields: SENIORITY_FILTER_FIELDS,
      columns: [
        {
          key: 'full_name',
          title: 'Họ và Tên',
          render: (r: any) => (
            <div>
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.full_name}</div>
              <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code}</div>
            </div>
          ),
        },
        { key: 'position_name', title: 'Chức vụ' },
        { key: 'store_name', title: 'Cơ sở / Chi nhánh' },
        {
          key: 'seniority_years',
          title: 'Thời gian công tác',
          align: 'center',
          render: (r: any) => (
            <span style={{ fontWeight: 600 }}>
              {r.seniority_label || (r.seniority_years ? `${r.seniority_years} năm` : 'Dưới 1 năm')}
            </span>
          ),
        },
        {
          key: 'join_date',
          title: 'Ngày vào làm',
          align: 'center',
          render: (r: any) => <span>{r.join_date || '—'}</span>,
        },
        {
          key: 'basic_salary',
          title: 'Lương HĐ',
          align: 'right',
          render: (r: any) => (
            <span style={{ fontFamily: 'monospace', fontWeight: 600, color: 'var(--reports-info-text)' }}>
              {r.basic_salary ? formatFullCurrency(r.basic_salary) : '—'}
            </span>
          ),
        },
      ],
      data: filtered,
    })
  }

  // Xử lý Drilldown khi nhấp vào Biểu đồ Bậc lương HĐ
  const handleSalaryBarClick = (entry: any) => {
    if (!entry) return
    const bracketName = entry.salary_bracket || entry.salary_range || entry.name
    const detailsList = Array.isArray(demographics?.details) ? demographics.details : []
    const filtered = detailsList.filter((d: any) => d.salary_bracket === bracketName)
    openSubform({
      title: `Danh sách nhân sự: Mức lương ${bracketName}`,
      subtitle: `Tổng cộng ${filtered.length} nhân sự thuộc phân khúc lương này`,
      tag: 'Khung lương hợp đồng',
      filterFields: SALARY_BRACKET_FILTER_FIELDS,
      columns: [
        {
          key: 'full_name',
          title: 'Họ và Tên',
          render: (r: any) => (
            <div>
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.full_name}</div>
              <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code}</div>
            </div>
          ),
        },
        { key: 'position_name', title: 'Chức vụ' },
        { key: 'store_name', title: 'Cơ sở / Chi nhánh' },
        {
          key: 'basic_salary',
          title: 'Lương thỏa thuận HĐ',
          align: 'right',
          render: (r: any) => (
            <span style={{ fontFamily: 'monospace', fontWeight: 600, color: 'var(--reports-info-text)' }}>
              {r.basic_salary ? formatFullCurrency(r.basic_salary) : 'Chưa có HĐ'}
            </span>
          ),
        },
        {
          key: 'seniority_years',
          title: 'Thâm niên',
          align: 'center',
          render: (r: any) => (
            <span>{r.seniority_label || (r.seniority_years ? `${r.seniority_years} năm` : 'Dưới 1 năm')}</span>
          ),
        },
      ],
      data: filtered,
    })
  }

  // Xử lý Drilldown khi nhấp vào hàng Cơ sở ở Tab 1
  const handleStoreRowClick = (store: any) => {
    if (!store) return
    const storeName = store.store_name || ''
    const detailsList = Array.isArray(monthlyStatusFull?.details)
      ? monthlyStatusFull.details
      : (Array.isArray(demographics?.details) ? demographics.details : [])

    openSubform({
      title: `Nhân sự cơ sở: ${storeName}`,
      subtitle: `Tổng biên chế: ${store.total_staff || 0} NS (Chính thức: ${store.active_staff || 0} • Thử việc: ${store.probation_staff || 0} • Nghỉ phép: ${store.on_leave_staff || 0} • Nghỉ việc: ${store.resigned_staff || 0}) | Quỹ lương HĐ: ${formatFullCurrency(store.total_contract_salary || 0)}`,
      tag: 'Chi nhánh',
      filterFields: MONTHLY_STATUS_FILTER_FIELDS,
      columns: MONTHLY_STATUS_DRILLDOWN_COLUMNS,
      data: detailsList,
      initialQuickFilters: storeName ? { store_name: storeName } : {},
    })
  }

  // Hàm lấy thống kê chuyên cần & nghỉ phép riêng cho từng cơ sở
  const getStoreAttendanceStats = useCallback(
    (store: any) => {
      const storeId = store?.store_id || 0
      const storeName = (store?.store_name || '').trim().toLowerCase()

      // 1. Nếu backend có by_store cho attendance
      const attMatch = attendanceSummary?.by_store?.find(
        (b: any) => (storeId && b.store_id === storeId) || (b.store_name || '').trim().toLowerCase() === storeName
      )

      // 2. Nếu backend có by_store cho leave
      const leaveMatch = leaveSummary?.by_store?.find(
        (l: any) => (storeId && l.store_id === storeId) || (l.store_name || '').trim().toLowerCase() === storeName
      )

      let totalRecords = attMatch?.total_records
      let onTimeRate = attMatch?.on_time_rate
      let workingHours = attMatch?.total_working_hours
      let otHours = attMatch?.total_ot_hours
      let leaveRequests = leaveMatch?.total_requests

      // Fallback tính toán từ attendanceSummary.details nếu backend chưa có by_store
      if (totalRecords === undefined) {
        const attDetails = Array.isArray(attendanceSummary?.details) ? attendanceSummary.details : []
        const matchedAtts = attDetails.filter((d: any) => {
          if (storeId && d.store_id && d.store_id === storeId) return true
          return (d.store_name || '').trim().toLowerCase() === storeName
        })
        totalRecords = matchedAtts.length
        const onTimeCount = matchedAtts.filter((d: any) => d.status === 'NORMAL').length
        onTimeRate = totalRecords > 0 ? Math.round((onTimeCount / totalRecords) * 1000) / 10 : 0
        workingHours = Math.round(matchedAtts.reduce((sum: number, d: any) => sum + (Number(d.actual_work_hours) || 0), 0) * 100) / 100
        otHours = Math.round(matchedAtts.reduce((sum: number, d: any) => sum + (Number(d.overtime_hours) || 0), 0) * 100) / 100
      }

      // Fallback tính toán từ leaveSummary.details nếu backend chưa có by_store
      if (leaveRequests === undefined) {
        const leaveDetails = Array.isArray(leaveSummary?.details) ? leaveSummary.details : []
        const matchedLeaves = leaveDetails.filter((l: any) => {
          if (storeId && l.store_id && l.store_id === storeId) return true
          return (l.store_name || '').trim().toLowerCase() === storeName
        })
        leaveRequests = matchedLeaves.length
      }

      return {
        totalRecords: totalRecords || 0,
        onTimeRate: onTimeRate || 0,
        workingHours: workingHours || 0,
        otHours: otHours || 0,
        leaveRequests: leaveRequests || 0,
      }
    },
    [attendanceSummary, leaveSummary]
  )

  // Xử lý Drilldown khi nhấp vào hàng Cơ sở ở Tab 3 (Chấm công)
  const handleStoreAttendanceRowClick = (store: any) => {
    if (!store) return
    const storeName = store.store_name || ''
    const detailsList = Array.isArray(attendanceSummary?.details) ? attendanceSummary.details : []
    const storeAttList = detailsList.filter((d: any) => (d.store_name || '').trim().toLowerCase() === storeName.trim().toLowerCase())
    openSubform({
      title: `Chấm công cơ sở: ${storeName}`,
      subtitle: `Kỳ ${period} - Ghi nhận ${storeAttList.length} lượt chấm công`,
      tag: 'Chấm công',
      filterFields: ATTENDANCE_FILTER_FIELDS,
      columns: [
        {
          key: 'employee_name',
          title: 'Nhân viên',
          render: (r: any) => (
            <div>
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{r.employee_name}</div>
              <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{r.employee_code}</div>
            </div>
          ),
        },
        { key: 'work_date', title: 'Ngày làm việc', align: 'center' },
        {
          key: 'shift_time',
          title: 'Check-in / Out',
          align: 'center',
          render: (r: any) => (
            <span style={{ fontFamily: 'monospace' }}>
              {r.check_in_time || '—'} - {r.check_out_time || '—'}
            </span>
          ),
        },
        {
          key: 'hours',
          title: 'Giờ làm & OT',
          align: 'center',
          render: (r: any) => (
            <span>
              {r.actual_work_hours}h {Number(r.overtime_hours) > 0 && <span style={{ color: 'var(--reports-warning-text)' }}>(OT: {r.overtime_hours}h)</span>}
            </span>
          ),
        },
        {
          key: 'late',
          title: 'Đi muộn',
          align: 'center',
          render: (r: any) => (
            <span>
              {Number(r.late_minutes) > 0 ? (
                <span style={{ color: 'var(--reports-error-text)', fontWeight: 600 }}>{r.late_minutes} phút</span>
              ) : (
                <span style={{ color: 'var(--text-tertiary)' }}>0p</span>
              )}
            </span>
          ),
        },
        {
          key: 'status',
          title: 'Trạng thái',
          align: 'center',
          render: (r: any) => (
            <span
              className={`badge ${r.status === 'NORMAL' || r.status === 'PRESENT'
                  ? 'badge-success'
                  : r.status === 'LATE' || r.status === 'EARLY' || r.status === 'LATE_AND_EARLY'
                    ? 'badge-warning'
                    : 'badge-danger'
                }`}
            >
              {r.status_label || r.status}
            </span>
          ),
        },
      ],
      data: detailsList,
      initialQuickFilters: storeName ? { store_name: storeName } : {},
    })
  }

  return (
    <div className="page-container reports-page-wrapper">
      {/* Header trang */}
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
        <div>
          <h1 className="page-title">Trung tâm báo cáo & thống kê</h1>
          <p className="page-subtitle" style={{ fontSize: '13px', color: 'var(--text-secondary)', marginTop: '4px' }}>
            Hệ thống phân tích nguồn nhân lực, chi phí quỹ lương và hiệu suất chuỗi cửa hàng TechZone
          </p>
        </div>
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
          <button
            className="btn btn-secondary btn-sm"
            disabled={printLoading}
            onClick={() => setIsPrintModalOpen(true)}
            style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <polyline points="6 9 6 2 18 2 18 9" />
              <path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2" />
              <rect x="6" y="14" width="12" height="8" />
            </svg>
            {printLoading ? 'Đang tải dữ liệu…' : 'Bản in / Xuất PDF (A4)'}
          </button>
          <button
            className="btn btn-primary btn-sm"
            disabled={isExportingExcel}
            onClick={handleExportOverviewExcel}
            style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="7 10 12 15 17 10" />
              <line x1="12" y1="15" x2="12" y2="3" />
            </svg>
            {isExportingExcel ? 'Đang xuất...' : 'Xuất Excel'}
          </button>
        </div>
      </div>

      {/* Thanh chuyển đổi 4 phân hệ báo cáo */}
      <div className="reports-tab-nav" role="tablist" aria-label="Danh mục báo cáo">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'demographics'}
          className={`reports-tab-btn ${activeTab === 'demographics' ? 'active' : ''}`}
          onClick={() => setActiveTab('demographics')}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
            <circle cx="9" cy="7" r="4" />
            <path d="M23 21v-2a4 4 0 0 0-3-3.87" />
            <path d="M16 3.13a4 4 0 0 1 0 7.75" />
          </svg>
          1. Nhân sự & Cơ cấu
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'payroll'}
          className={`reports-tab-btn ${activeTab === 'payroll' ? 'active' : ''}`}
          onClick={() => setActiveTab('payroll')}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <line x1="12" y1="1" x2="12" y2="23" />
            <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
          </svg>
          2. Quỹ lương theo tháng
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'attendance'}
          className={`reports-tab-btn ${activeTab === 'attendance' ? 'active' : ''}`}
          onClick={() => setActiveTab('attendance')}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="12" cy="12" r="10" />
            <polyline points="12 6 12 12 16 14" />
          </svg>
          3. Chấm công & Nghỉ phép
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={activeTab === 'matrix'}
          className={`reports-tab-btn ${activeTab === 'matrix' ? 'active' : ''}`}
          onClick={() => setActiveTab('matrix')}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <rect x="3" y="3" width="18" height="18" rx="2" />
            <path d="M3 9h18" />
            <path d="M3 15h18" />
            <path d="M9 3v18" />
            <path d="M15 3v18" />
          </svg>
          4. Quỹ lương theo kỳ
        </button>
      </div>

      {/* Bộ lọc Tháng & Cơ sở + 3 KPI cốt lõi (chỉ hiển thị cho các báo cáo theo tháng Tab 1–3) */}
      {activeTab !== 'matrix' && (
        <>
          <div className="reports-filter-bar">
            <div className="reports-filter-left">
              <MonthPicker
                value={period}
                onChange={setPeriod}
                label="Kỳ thống kê"
                inline
              />
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <label
                  htmlFor="reports-store-filter"
                  style={{ fontSize: '13px', fontWeight: 500, color: 'var(--text-secondary)', whiteSpace: 'nowrap' }}
                >
                  Cơ sở áp dụng:
                </label>
                <select
                  id="reports-store-filter"
                  name="storeId"
                  className="form-select"
                  style={{ minWidth: 'min(240px, 100%)' }}
                  value={selectedStoreId !== undefined ? String(selectedStoreId) : ''}
                  onChange={(e) => {
                    const val = e.target.value
                    setSelectedStoreId(val === '' ? undefined : Number(val))
                  }}
                >
                  <option value="">Toàn bộ hệ thống (Tất cả cơ sở)</option>
                  {availableStores.map((s) => (
                    <option key={s.store_id} value={String(s.store_id)}>
                      {s.store_name} {s.store_code ? `(${s.store_code})` : ''}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="reports-filter-right">
              <span style={{ fontSize: '12.5px', color: 'var(--text-tertiary)' }}>
                Dữ liệu tự động cập nhật từ CSDL Supabase
              </span>
            </div>
          </div>

          <div className="stat-grid-3 kpi-hover-grid">
            <StatCard
              label={selectedStoreId !== undefined ? 'Nhân sự cơ sở đã chọn' : `Tổng biên chế kỳ (${period})`}
              value={monthlyStatusFull?.total_headcount ?? totalEmployeesCount}
              iconColor="blue"
              onClick={() => handleHeadcountKpiClick()}
              className="cursor-pointer"
              footerNote={`Đang công tác: ${monthlyStatusFull?.working_headcount ?? ((monthlyStatusFull?.total_active_employees ?? activeEmployeesCount) + (monthlyStatusFull?.total_on_leave_employees ?? 0))} (Đi làm: ${monthlyStatusFull?.total_active_employees ?? activeEmployeesCount} • Phép: ${monthlyStatusFull?.total_on_leave_employees ?? 0}) • Nghỉ việc: ${monthlyStatusFull?.total_resigned_employees ?? dashboardStats?.resigned_employees ?? 0}`}
            />
            <StatCard
              label={`Quỹ thực chi Net (${period})`}
              value={payrollFund === undefined ? '—' : formatFullCurrency(payrollFund?.total_net_salary || 0)}
              iconColor="green"
              onClick={payrollFund === undefined ? () => setActiveTab('payroll') : handlePayrollKpiClick}
              className="cursor-pointer"
              footerNote={`Tổng Gross: ${formatFullCurrency(payrollFund?.total_gross_income || 0)} • Bấm xem bảng lương`}
            />
            <StatCard
              label="Tỷ lệ chuyên cần đúng giờ"
              value={attendanceSummary === undefined ? '—' : typeof attendanceSummary?.on_time_rate === 'number' ? `${attendanceSummary.on_time_rate.toFixed(1)}%` : '100%'}
              iconColor="amber"
              onClick={attendanceSummary === undefined ? () => setActiveTab('attendance') : handleAttendanceKpiClick}
              className="cursor-pointer"
              footerNote={`Tổng giờ làm: ${(attendanceSummary?.total_working_hours || 0).toLocaleString('vi-VN')}h (OT: ${(attendanceSummary?.total_ot_hours || 0).toLocaleString('vi-VN')}h) • Bấm xem`}
            />
          </div>
        </>
      )}

      {/* NỘI DUNG CHÍNH FULL-WIDTH (Chi tiết 1-N mở dạng Slide-over Drawer không làm co bảng) */}
      <div className="mypayslip-main-pane">

          {/* Nội dung từng Tab */}
          {isLoading ? (
            <div role="status" style={{ textAlign: 'center', padding: '60px 20px', color: 'var(--text-secondary)' }}>
              <div className="spinner" style={{ margin: '0 auto 16px auto' }} />
              <span>Đang tổng hợp dữ liệu biểu đồ và thống kê...</span>
            </div>
          ) : (
            <>
              {/* ========================================================================= */}
              {/* TAB 1: NHÂN SỰ & HỌC VẤN */}
              {/* ========================================================================= */}
              {activeTab === 'demographics' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
                  {/* PHẦN 1: BÁO CÁO THỐNG KÊ TÌNH HÌNH NHÂN SỰ THEO THÁNG */}
                  <div className="card reports-summary-panel">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px', marginBottom: '14px' }}>
                      <div>
                        <h3 style={{ margin: 0, fontSize: '16px', fontWeight: 600, color: 'var(--text-primary)' }}>
                          Báo cáo thống kê tình hình nhân sự theo tháng: Kỳ {period}
                        </h3>
                        <p style={{ margin: '4px 0 0 0', fontSize: '12.5px', color: 'var(--text-secondary)' }}>
                          Thống kê nhân sự còn đang làm việc, đang nghỉ phép và đã nghỉ việc (Bấm vào từng thẻ để xem danh sách chi tiết từng người)
                        </p>
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => handleHeadcountKpiClick()}
                        style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
                      >
                        <Eye size={14} />
                        Xem toàn bộ nhân sự kỳ này ({monthlyStatusFull?.total_headcount ?? totalEmployeesCount})
                      </button>
                    </div>

                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '12px' }}>
                      <div
                        onClick={() => handleHeadcountKpiClick('ACTIVE')}
                        className="reports-summary-tile"
                        data-tone="success"
                        title="Bấm để xem danh sách nhân sự đang đi làm trong kỳ"
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <span className="reports-summary-label">Đang đi làm</span>
                          <span className="badge reports-summary-badge">ACTIVE</span>
                        </div>
                        <div className="reports-summary-count">
                          {monthlyStatusFull?.total_active_employees ?? activeEmployeesCount} <span style={{ fontSize: '12px', fontWeight: 400, color: 'var(--text-secondary)' }}>nhân sự</span>
                        </div>
                        <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                          Chính thức: {monthlyStatusFull?.total_official_employees ?? ((monthlyStatusFull?.total_active_employees || 0) - (monthlyStatusFull?.total_probation_employees || 0))} • Thử việc: {monthlyStatusFull?.total_probation_employees ?? 0} ({monthlyStatusFull?.active_percent || 0}%)
                        </div>
                      </div>

                      <div
                        onClick={() => handleHeadcountKpiClick('ON_LEAVE')}
                        className="reports-summary-tile"
                        data-tone="warning"
                        title="Bấm để xem danh sách nhân sự đang nghỉ phép trong tháng"
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <span className="reports-summary-label">Nghỉ phép trong tháng</span>
                          <span className="badge reports-summary-badge">ON_LEAVE</span>
                        </div>
                        <div className="reports-summary-count">
                          {monthlyStatusFull?.total_on_leave_employees ?? 0} <span style={{ fontSize: '12px', fontWeight: 400, color: 'var(--text-secondary)' }}>nhân sự</span>
                        </div>
                        <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                          Phép năm, thai sản, ốm đau có duyệt ({monthlyStatusFull?.on_leave_percent || 0}%)
                        </div>
                      </div>

                      <div
                        onClick={() => handleHeadcountKpiClick('RESIGNED')}
                        className="reports-summary-tile"
                        data-tone="error"
                        title="Bấm để xem danh sách nhân sự đã nghỉ việc / thôi việc"
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <span className="reports-summary-label">Nghỉ việc / Thôi việc</span>
                          <span className="badge reports-summary-badge">RESIGNED</span>
                        </div>
                        <div className="reports-summary-count">
                          {monthlyStatusFull?.total_resigned_employees ?? dashboardStats?.resigned_employees ?? 0} <span style={{ fontSize: '12px', fontWeight: 400, color: 'var(--text-secondary)' }}>nhân sự</span>
                        </div>
                        <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                          Trong kỳ: {monthlyStatusFull?.resigned_in_period_employees ?? 0} • Trước đó: {Math.max(0, (monthlyStatusFull?.total_resigned_employees || 0) - (monthlyStatusFull?.resigned_in_period_employees || 0))} ({monthlyStatusFull?.resigned_percent || 0}%)
                        </div>
                      </div>

                      <div
                        onClick={() => handleHeadcountKpiClick('NEW_HIRE')}
                        className="reports-summary-tile"
                        data-tone="info"
                        title="Bấm để xem danh sách nhân sự mới tuyển trong kỳ"
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <span className="reports-summary-label">Tuyển mới trong kỳ</span>
                          <span className="badge reports-summary-badge">NEW HIRE</span>
                        </div>
                        <div className="reports-summary-count">
                          {monthlyStatusFull?.total_new_hires ?? dashboardStats?.new_hires ?? 0} <span style={{ fontSize: '12px', fontWeight: 400, color: 'var(--text-secondary)' }}>nhân sự</span>
                        </div>
                        <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                          Tiếp nhận gia nhập mới trong tháng {period}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Thanh tiêu đề gọn cho 4 biểu đồ cơ cấu nhân sự (không lặp 3 thẻ thừa) */}
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
                    <div>
                      <h3 style={{ margin: 0, fontSize: '15.5px', fontWeight: 700, color: 'var(--text-primary)' }}>
                        Phân tích cơ cấu nhân sự đang công tác ({demographics?.total_employees || 0} nhân sự)
                      </h3>
                      <p style={{ margin: '3px 0 0 0', fontSize: '12.5px', color: 'var(--text-secondary)' }}>
                        Lương HĐ trung bình: <strong>{formatFullCurrency(demographics?.summary?.avg_basic_salary || 0)}</strong> ({formatChartCurrency(demographics?.summary?.min_basic_salary || 0)} → {formatChartCurrency(demographics?.summary?.max_basic_salary || 0)}) · Thâm niên TB: <strong>{demographics?.summary?.avg_seniority_years || 0} năm</strong> (nhóm chủ đạo: {demographics?.summary?.top_seniority_group || '—'})
                      </p>
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={handleDemographicsOverviewClick}
                      style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
                    >
                      <TableIcon size={14} />
                      Xem bảng tổng hợp nhân sự ({demographics?.total_employees || 0})
                    </button>
                  </div>

                  <div className="charts-grid-2">
                    {/* Biểu đồ 1: AreaChart Biến động quân số */}
                    <div className="chart-card">
                      <div className="chart-card-header">
                        <div>
                          <h3 className="chart-card-title">Xu hướng biến động quân số hệ thống</h3>
                          <p className="chart-card-desc">Lịch sử tiếp nhận tuyển mới và số lượng nhân sự qua các tháng (Bấm vào để xem chi tiết)</p>
                        </div>
                      </div>
                      <div className="chart-container-wrapper">
                        {headcountTrend.length === 0 ? (
                          <div className="chart-empty-state">Chưa có dữ liệu lịch sử quân số</div>
                        ) : (
                          <ResponsiveContainer width="100%" height="100%">
                            <AreaChart
                              data={headcountTrend}
                              margin={{ top: 10, right: 20, left: -10, bottom: 0 }}
                              onClick={handleHeadcountTrendClick}
                              style={{ cursor: 'pointer' }}
                            >
                              <defs>
                                <linearGradient id="colorHired" x1="0" y1="0" x2="0" y2="1">
                                  <stop offset="5%" stopColor="var(--chart-2)" stopOpacity={0.35} />
                                  <stop offset="95%" stopColor="var(--chart-2)" stopOpacity={0} />
                                </linearGradient>
                                <linearGradient id="colorActive" x1="0" y1="0" x2="0" y2="1">
                                  <stop offset="5%" stopColor="var(--chart-1)" stopOpacity={0.28} />
                                  <stop offset="95%" stopColor="var(--chart-1)" stopOpacity={0} />
                                </linearGradient>
                              </defs>
                              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle, #f1f5f9)" />
                              <XAxis dataKey="month" stroke="var(--text-tertiary)" fontSize={11} />
                              <YAxis stroke="var(--text-tertiary)" fontSize={11} allowDecimals={false} />
                              <Tooltip content={<CustomChartTooltip />} />
                              <Legend formatter={reportLegendLabel} wrapperStyle={{ fontSize: '12px', paddingTop: '10px' }} />
                              <Area
                                type="monotone"
                                dataKey="active_total"
                                name="Quân số tích luỹ"
                                stroke="var(--chart-1)"
                                strokeWidth={2}
                                fillOpacity={1}
                                fill="url(#colorActive)"
                                isAnimationActive={isChartAnimated}
                              />
                              <Area
                                type="monotone"
                                dataKey="hired"
                                name="Tuyển mới"
                                stroke="var(--chart-2)"
                                strokeWidth={2}
                                fillOpacity={1}
                                fill="url(#colorHired)"
                                isAnimationActive={isChartAnimated}
                              />
                            </AreaChart>
                          </ResponsiveContainer>
                        )}
                      </div>
                    </div>

                    {/* Biểu đồ 2: BarChart Học vấn */}
                    <div className="chart-card">
                      <div className="chart-card-header">
                        <div>
                          <h3 className="chart-card-title">Cơ cấu trình độ học vấn</h3>
                          <p className="chart-card-desc">Tỷ lệ bằng cấp của đội ngũ nhân viên đang công tác</p>
                        </div>
                      </div>
                      <div className="chart-container-wrapper">
                        {!demographics?.education || demographics.education.length === 0 ? (
                          <div className="chart-empty-state">Chưa ghi nhận dữ liệu học vấn</div>
                        ) : (
                          <ResponsiveContainer width="100%" height="100%">
                            <BarChart
                              data={demographics.education}
                              margin={{ top: 10, right: 20, left: -10, bottom: 0 }}
                            >
                              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle, #f1f5f9)" />
                              <XAxis dataKey="education_level" stroke="var(--text-tertiary)" fontSize={11} />
                              <YAxis stroke="var(--text-tertiary)" fontSize={11} allowDecimals={false} />
                              <Tooltip content={<CustomChartTooltip />} />
                              <Bar
                                dataKey="total"
                                name="Số nhân sự"
                                radius={[4, 4, 0, 0]}
                                onClick={(entry) => handleEducationBarClick(entry)}
                                style={{ cursor: 'pointer' }}
                                isAnimationActive={isChartAnimated}
                              >
                                {demographics.education.map((_, index) => (
                                  <Cell key={`edu-cell-${index}`} fill={MUTED_CHART_PALETTE[index % MUTED_CHART_PALETTE.length]} />
                                ))}
                              </Bar>
                            </BarChart>
                          </ResponsiveContainer>
                        )}
                      </div>
                    </div>

                    {/* Biểu đồ 3: BarChart Ngang Mức lương hợp đồng */}
                    <div className="chart-card">
                      <div className="chart-card-header">
                        <div>
                          <h3 className="chart-card-title">Phân khúc mức lương thỏa thuận theo HĐ</h3>
                          <p className="chart-card-desc">Thống kê mức lương cơ bản ghi nhận trên hợp đồng lao động</p>
                        </div>
                      </div>
                      <div className="chart-container-wrapper">
                        {!demographics?.salary_range || demographics.salary_range.length === 0 ? (
                          <div className="chart-empty-state">Chưa có thông tin hợp đồng</div>
                        ) : (
                          <ResponsiveContainer width="100%" height="100%">
                            <BarChart
                              layout="vertical"
                              data={demographics.salary_range}
                              margin={{ top: 10, right: 30, left: 30, bottom: 0 }}
                            >
                              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle, #f1f5f9)" />
                              <XAxis type="number" stroke="var(--text-tertiary)" fontSize={11} allowDecimals={false} />
                              <YAxis dataKey="salary_range" type="category" stroke="var(--text-tertiary)" fontSize={11} />
                              <Tooltip content={<CustomChartTooltip />} />
                              <Bar
                                dataKey="total"
                                name="Số lượng"
                                fill="var(--chart-1)"
                                radius={[0, 4, 4, 0]}
                                onClick={(entry) => handleSalaryBarClick(entry)}
                                style={{ cursor: 'pointer' }}
                                isAnimationActive={isChartAnimated}
                              />
                            </BarChart>
                          </ResponsiveContainer>
                        )}
                      </div>
                    </div>

                    {/* Biểu đồ 4: PieChart Thâm niên công tác (fix lỗi 4000% + legend sạch) */}
                    <div className="chart-card">
                      <div className="chart-card-header">
                        <div>
                          <h3 className="chart-card-title">Thâm niên gắn bó với TechZone</h3>
                          <p className="chart-card-desc">Phân bố nhân sự đang công tác theo thời gian làm việc thực tế (Bấm để xem chi tiết)</p>
                        </div>
                      </div>
                      <div className="chart-container-wrapper">
                        {!demographics?.seniority || demographics.seniority.length === 0 ? (
                          <div className="chart-empty-state">Chưa có dữ liệu thâm niên</div>
                        ) : (() => {
                          const totalSen = demographics.seniority.reduce((s: number, it: any) => s + Number(it.total || 0), 0) || 1
                          return (
                            <div className="reports-donut-split">
                              <div style={{ width: '100%', height: '240px' }}>
                                <ResponsiveContainer width="100%" height="100%">
                                  <PieChart>
                                    <Pie
                                      data={demographics.seniority}
                                      dataKey="total"
                                      nameKey="seniority_group"
                                      cx="50%"
                                      cy="50%"
                                      innerRadius={52}
                                      outerRadius={82}
                                      paddingAngle={4}
                                      label={false}
                                      onClick={(entry) => handleSeniorityPieClick(entry)}
                                      style={{ cursor: 'pointer' }}
                                      isAnimationActive={isChartAnimated}
                                    >
                                      {demographics.seniority.map((_, index) => (
                                        <Cell key={`sen-cell-${index}`} fill={MUTED_CHART_PALETTE[index % MUTED_CHART_PALETTE.length]} />
                                      ))}
                                    </Pie>
                                    <Tooltip
                                      content={
                                        <CustomChartTooltip
                                          formatter={(val: any) => `${val} nhân sự (${((Number(val || 0) / totalSen) * 100).toFixed(1)}%)`}
                                        />
                                      }
                                    />
                                  </PieChart>
                                </ResponsiveContainer>
                              </div>
                              <ul className="reports-donut-legend">
                                {demographics.seniority.map((item: any, index: number) => {
                                  const pct = ((Number(item.total || 0) / totalSen) * 100).toFixed(1)
                                  return (
                                    <li
                                      key={item.seniority_group || index}
                                      className="reports-donut-legend-item"
                                      onClick={() => handleSeniorityPieClick(item)}
                                    >
                                      <span className="reports-donut-legend-left">
                                        <span
                                          className="reports-donut-legend-swatch"
                                          style={{ backgroundColor: MUTED_CHART_PALETTE[index % MUTED_CHART_PALETTE.length] }}
                                        />
                                        <span className="reports-donut-legend-name">{item.seniority_group}</span>
                                      </span>
                                      <span className="reports-donut-legend-val">
                                        {item.total} NS
                                        <span className="reports-donut-legend-pct">({pct}%)</span>
                                      </span>
                                    </li>
                                  )
                                })}
                              </ul>
                            </div>
                          )
                        })()}
                      </div>
                    </div>
                  </div>

                  {/* Bảng phân bổ cơ sở (đồng bộ header xanh navy) */}
                  <div className="card">
                    <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <div>
                        <h3 className="card-title">Chi tiết phân bổ nhân lực & quỹ lương HĐ theo Chi nhánh / Phòng ban</h3>
                        <p style={{ margin: '2px 0 0 0', fontSize: '12px', color: 'var(--text-secondary)' }}>
                          Đối soát quân số: Tổng biên chế = Chính thức + Thử việc + Nghỉ phép + Nghỉ việc (Bấm vào từng cơ sở để xem danh sách)
                        </p>
                      </div>
                      <span className="badge badge-info" style={{ fontSize: '12px' }}>
                        {monthlyStatusList.length} Cơ sở hoạt động
                      </span>
                    </div>
                    <div className="card-body" style={{ paddingTop: '12px' }}>
                      <div className="reports-pro-table-wrap">
                        <table className="reports-pro-table">
                          <thead>
                            <tr>
                              <th style={{ textAlign: 'left' }}>Cơ sở / Đơn vị</th>
                              <th style={{ textAlign: 'center' }}>Tổng biên chế</th>
                              <th style={{ textAlign: 'center' }}>Chính thức</th>
                              <th style={{ textAlign: 'center' }}>Thử việc</th>
                              <th style={{ textAlign: 'center' }}>Nghỉ phép</th>
                              <th style={{ textAlign: 'center' }}>Nghỉ việc</th>
                              <th style={{ textAlign: 'right' }}>Quỹ lương cơ bản HĐ</th>
                            </tr>
                          </thead>
                          <tbody>
                            {monthlyStatusList.length === 0 ? (
                              <tr>
                                <td colSpan={7} style={{ textAlign: 'center', padding: '24px', color: 'var(--text-tertiary)' }}>
                                  Chưa có dữ liệu cơ sở
                                </td>
                              </tr>
                            ) : (
                              monthlyStatusList.map((s) => (
                                <tr
                                  key={s.store_id}
                                  onClick={() => handleStoreRowClick(s)}
                                  style={{ cursor: 'pointer' }}
                                  title="Bấm vào để xem danh sách nhân sự cơ sở này"
                                >
                                  <td style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                                    {s.store_name}
                                  </td>
                                  <td style={{ textAlign: 'center', fontWeight: 700 }}>{s.total_staff}</td>
                                  <td style={{ textAlign: 'center', fontWeight: 600, color: 'var(--text-primary)' }}>{s.active_staff}</td>
                                  <td style={{ textAlign: 'center', color: 'var(--text-secondary)' }}>{s.probation_staff || 0}</td>
                                  <td style={{ textAlign: 'center', color: 'var(--text-secondary)' }}>{s.on_leave_staff || 0}</td>
                                  <td style={{ textAlign: 'center', color: s.resigned_staff ? 'var(--status-error)' : 'var(--text-tertiary)', fontWeight: s.resigned_staff ? 600 : 400 }}>{s.resigned_staff || 0}</td>
                                  <td style={{ textAlign: 'right', fontWeight: 600, whiteSpace: 'nowrap' }}>
                                    {formatFullCurrency(s.total_contract_salary || 0)}
                                  </td>
                                </tr>
                              ))
                            )}
                          </tbody>
                          {monthlyStatusList.length > 0 && (
                            <tfoot>
                              <tr>
                                <td>TỔNG CỘNG TOÀN HỆ THỐNG</td>
                                <td style={{ textAlign: 'center' }}>
                                  {monthlyStatusList.reduce((acc, s) => acc + (s.total_staff || 0), 0)}
                                </td>
                                <td style={{ textAlign: 'center' }}>
                                  {monthlyStatusList.reduce((acc, s) => acc + (s.active_staff || 0), 0)}
                                </td>
                                <td style={{ textAlign: 'center' }}>
                                  {monthlyStatusList.reduce((acc, s) => acc + (s.probation_staff || 0), 0)}
                                </td>
                                <td style={{ textAlign: 'center' }}>
                                  {monthlyStatusList.reduce((acc, s) => acc + (s.on_leave_staff || 0), 0)}
                                </td>
                                <td style={{ textAlign: 'center' }}>
                                  {monthlyStatusList.reduce((acc, s) => acc + (s.resigned_staff || 0), 0)}
                                </td>
                                <td style={{ textAlign: 'right' }}>
                                  {formatFullCurrency(monthlyStatusList.reduce((acc, s) => acc + (s.total_contract_salary || 0), 0))}
                                </td>
                              </tr>
                            </tfoot>
                          )}
                        </table>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* ========================================================================= */}
              {/* TAB 2: CHI PHÍ & QUỸ LƯƠNG */}
              {/* ========================================================================= */}
              {activeTab === 'payroll' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
                  {(!payrollFund?.total_gross_income || payrollFund.total_gross_income === 0) && latestPopulatedPayrollPeriod && latestPopulatedPayrollPeriod !== period && (
                    <div className="reports-empty-period-banner">
                      <span>
                        Kỳ <strong>{period}</strong> chưa phát sinh bảng lương chi trả. Bạn có thể chuyển nhanh sang kỳ gần nhất đã chốt lương.
                      </span>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => setPeriod(latestPopulatedPayrollPeriod)}
                      >
                        Xem kỳ gần nhất ({latestPopulatedPayrollPeriod})
                      </button>
                    </div>
                  )}

                  <div className="charts-grid-2">
                    {/* Biểu đồ 1: ComposedChart Xu hướng quỹ lương */}
                    <div className="chart-card">
                      <div className="chart-card-header">
                        <div>
                          <h3 className="chart-card-title">Biến động quỹ chi trả tiền lương qua các kỳ</h3>
                          <p className="chart-card-desc">So sánh tổng thu nhập Gross, thực chi Net và trích nộp BHXH (Bấm vào cột tháng để xem phiếu lương)</p>
                        </div>
                      </div>
                      <div className="chart-container-wrapper">
                        {payrollTrend.length === 0 ? (
                          <div className="chart-empty-state">Chưa có lịch sử bảng lương</div>
                        ) : (
                          <ResponsiveContainer width="100%" height="100%">
                            <ComposedChart
                              data={payrollTrend}
                              margin={{ top: 10, right: 20, left: 10, bottom: 0 }}
                              onClick={handlePayrollTrendClick}
                              style={{ cursor: 'pointer' }}
                            >
                              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle, #f1f5f9)" />
                              <XAxis dataKey="period" interval={0} stroke="var(--text-tertiary)" fontSize={11} />
                              <YAxis
                                stroke="var(--text-tertiary)"
                                fontSize={11}
                                tickFormatter={(v) => formatChartCurrency(v)}
                              />
                              <Tooltip
                                content={
                                  <CustomChartTooltip
                                    formatter={(val) => (typeof val === 'number' ? formatFullCurrency(val) : val)}
                                  />
                                }
                              />
                              <Legend formatter={reportLegendLabel} wrapperStyle={{ fontSize: '12px', paddingTop: '10px' }} />
                              <Bar
                                dataKey="gross_total"
                                name="Tổng Gross"
                                fill="var(--chart-1)"
                                radius={[4, 4, 0, 0]}
                                isAnimationActive={isChartAnimated}
                                onClick={(entry) => handlePayrollTrendClick(entry)}
                                style={{ cursor: 'pointer' }}
                              />
                              <Bar
                                dataKey="net_total"
                                name="Thực chi Net"
                                fill="var(--chart-2)"
                                radius={[4, 4, 0, 0]}
                                isAnimationActive={isChartAnimated}
                                onClick={(entry) => handlePayrollTrendClick(entry)}
                                style={{ cursor: 'pointer' }}
                              />
                              <Line
                                type="monotone"
                                dataKey="insurance_total"
                                name="Trích nộp BHXH"
                                stroke="var(--chart-4)"
                                strokeWidth={2}
                                isAnimationActive={isChartAnimated}
                              />
                            </ComposedChart>
                          </ResponsiveContainer>
                        )}
                      </div>
                    </div>

                    {/* Biểu đồ 2: Cơ cấu thu nhập Gross (100% Gross, không trộn khấu trừ) */}
                    <div className="chart-card">
                      <div className="chart-card-header">
                        <div>
                          <h3 className="chart-card-title">Cơ cấu thu nhập Gross tháng {period}</h3>
                          <p className="chart-card-desc">Tỷ trọng cấu phần thu nhập trước khấu trừ (tổng = 100% Gross · Bấm để xem chi tiết)</p>
                        </div>
                      </div>
                      <div className="chart-container-wrapper">
                        {payrollBreakdownData.length === 0 ? (
                          <div className="chart-empty-state">Kỳ lương {period} chưa phát sinh dữ liệu chi trả</div>
                        ) : (() => {
                          const totalVal = payrollBreakdownData.reduce((s, it) => s + Number(it.value || 0), 0) || 1
                          return (
                            <div className="reports-donut-split">
                              <div style={{ width: '100%', height: '240px' }}>
                                <ResponsiveContainer width="100%" height="100%">
                                  <PieChart>
                                    <Pie
                                      data={payrollBreakdownData}
                                      dataKey="value"
                                      nameKey="name"
                                      cx="50%"
                                      cy="50%"
                                      innerRadius={52}
                                      outerRadius={82}
                                      paddingAngle={3}
                                      label={false}
                                      isAnimationActive={isChartAnimated}
                                      onClick={(entry) => handlePayrollBreakdownClick(entry)}
                                      style={{ cursor: 'pointer' }}
                                    >
                                      {payrollBreakdownData.map((entry, index) => (
                                        <Cell key={`pay-breakdown-${index}`} fill={entry.color} />
                                      ))}
                                    </Pie>
                                    <Tooltip
                                      content={
                                        <CustomChartTooltip
                                          formatter={(val) => (typeof val === 'number' ? formatFullCurrency(val) : val)}
                                        />
                                      }
                                    />
                                  </PieChart>
                                </ResponsiveContainer>
                              </div>
                              <ul className="reports-donut-legend">
                                {payrollBreakdownData.map((item) => {
                                  const pct = ((item.value / totalVal) * 100).toFixed(1)
                                  return (
                                    <li
                                      key={item.name}
                                      className="reports-donut-legend-item"
                                      onClick={() => handlePayrollBreakdownClick(item)}
                                    >
                                      <span className="reports-donut-legend-left">
                                        <span className="reports-donut-legend-swatch" style={{ backgroundColor: item.color }} />
                                        <span className="reports-donut-legend-name">{item.name}</span>
                                      </span>
                                      <span className="reports-donut-legend-val">
                                        {formatChartCurrency(item.value)}
                                        <span className="reports-donut-legend-pct">({pct}%)</span>
                                      </span>
                                    </li>
                                  )
                                })}
                              </ul>
                            </div>
                          )
                        })()}
                      </div>
                    </div>
                  </div>

                  {/* Bảng đối soát quỹ lương theo Chi nhánh / Đơn vị (khớp 100%: Gross - BHXH - TNCN - Giảm trừ khác = Net) */}
                  <div className="card">
                    <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
                      <div>
                        <h3 className="card-title">Bảng tổng hợp & đối soát quỹ lương theo đơn vị — Tháng {period}</h3>
                        <p style={{ margin: '3px 0 0 0', fontSize: '12px', color: 'var(--text-secondary)' }}>
                          Công thức đối soát: Thực lĩnh (Net) = Tổng Gross − BHXH (NLĐ) − Thuế TNCN − Giảm trừ khác (Bấm từng đơn vị để xem phiếu lương)
                        </p>
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={async () => {
                          try {
                            toast.info('Đang tải file Excel quỹ lương...')
                            const blob = await reportApi.exportPayrollSummaryExcel(period)
                            triggerBlobDownload(blob, `Quy_luong_TechZone_${period}.xlsx`)
                            toast.success('Đã tải file Excel quỹ lương!')
                          } catch (err: any) {
                            toast.error(err.message || 'Lỗi tải file')
                          }
                        }}
                      >
                        Tải bảng lương Excel
                      </button>
                    </div>
                    <div className="card-body" style={{ paddingTop: '12px' }}>
                      <div className="reports-pro-table-wrap">
                        <table className="reports-pro-table">
                          <thead>
                            <tr>
                              <th style={{ textAlign: 'left' }}>Chi nhánh / Đơn vị</th>
                              <th style={{ textAlign: 'center' }}>Số NS</th>
                              <th style={{ textAlign: 'right' }}>Tổng Gross</th>
                              <th style={{ textAlign: 'right' }}>BHXH (NLĐ)</th>
                              <th style={{ textAlign: 'right' }}>Thuế TNCN</th>
                              <th style={{ textAlign: 'right' }}>Giảm trừ khác</th>
                              <th style={{ textAlign: 'right' }}>Thực lĩnh (Net)</th>
                            </tr>
                          </thead>
                          <tbody>
                            {(!payrollFund?.by_unit || payrollFund.by_unit.length === 0) ? (
                              <tr>
                                <td colSpan={7} style={{ textAlign: 'center', padding: '28px', color: 'var(--text-tertiary)' }}>
                                  Chưa phát sinh bảng lương trong kỳ {period}
                                </td>
                              </tr>
                            ) : (
                              payrollFund.by_unit.map((u: any) => {
                                const otherDed = Number(
                                  u.other_deductions ?? Math.max(0, (u.total_gross || 0) - (u.total_net || 0) - (u.total_insurance || 0) - (u.total_tax || 0))
                                )
                                return (
                                  <tr
                                    key={u.unit_name}
                                    style={{ cursor: 'pointer' }}
                                    title="Bấm để xem phiếu lương chi tiết của đơn vị này"
                                    onClick={() => {
                                      const unitRows = (u.employees || []).map((emp: any) => ({
                                        ...emp,
                                        store_name: emp.cost_center || u.unit_name,
                                        salary_period: period,
                                      }))
                                      openSubform({
                                        title: `Bảng lương đơn vị: ${u.unit_name}`,
                                        subtitle: `Kỳ ${period} · ${u.employee_count} nhân sự · Thực lĩnh Net: ${formatFullCurrency(u.total_net || 0)}`,
                                        tag: 'Quỹ lương kỳ',
                                        filterFields: PAYROLL_FILTER_FIELDS,
                                        columns: PAYROLL_DRILLDOWN_COLUMNS,
                                        data: unitRows,
                                      })
                                    }}
                                  >
                                    <td style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{u.unit_name}</td>
                                    <td style={{ textAlign: 'center', fontWeight: 600 }}>{u.employee_count}</td>
                                    <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{formatFullCurrency(u.total_gross || 0)}</td>
                                    <td style={{ textAlign: 'right', whiteSpace: 'nowrap', color: 'var(--text-secondary)' }}>
                                      {formatFullCurrency(u.total_insurance || 0)}
                                    </td>
                                    <td style={{ textAlign: 'right', whiteSpace: 'nowrap', color: 'var(--text-secondary)' }}>{formatFullCurrency(u.total_tax || 0)}</td>
                                    <td style={{ textAlign: 'right', whiteSpace: 'nowrap', color: otherDed > 0 ? 'var(--text-primary)' : 'var(--text-tertiary)' }}>
                                      {formatFullCurrency(otherDed)}
                                    </td>
                                    <td style={{ textAlign: 'right', whiteSpace: 'nowrap', fontWeight: 700, color: 'var(--text-primary)' }}>
                                      {formatFullCurrency(u.total_net || 0)}
                                    </td>
                                  </tr>
                                )
                              })
                            )}
                          </tbody>
                          {payrollFund?.by_unit && payrollFund.by_unit.length > 0 && (
                            <tfoot>
                              <tr>
                                <td>TỔNG CỘNG TOÀN HỆ THỐNG</td>
                                <td style={{ textAlign: 'center' }}>{payrollFund.company_totals?.total_headcount || 0}</td>
                                <td style={{ textAlign: 'right' }}>{formatFullCurrency(payrollFund.total_gross_income || 0)}</td>
                                <td style={{ textAlign: 'right' }}>{formatFullCurrency(payrollFund.total_insurance_deducted || 0)}</td>
                                <td style={{ textAlign: 'right' }}>{formatFullCurrency(payrollFund.total_tax_deducted || 0)}</td>
                                <td style={{ textAlign: 'right' }}>
                                  {formatFullCurrency(
                                    payrollFund.total_other_deductions ??
                                      Math.max(
                                        0,
                                        (payrollFund.total_gross_income || 0) -
                                          (payrollFund.total_net_salary || 0) -
                                          (payrollFund.total_insurance_deducted || 0) -
                                          (payrollFund.total_tax_deducted || 0)
                                      )
                                  )}
                                </td>
                                <td style={{ textAlign: 'right' }}>{formatFullCurrency(payrollFund.total_net_salary || 0)}</td>
                              </tr>
                            </tfoot>
                          )}
                        </table>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* ========================================================================= */}
              {/* TAB 3: CHẤM CÔNG & NGHỈ PHÉP */}
              {/* ========================================================================= */}
              {activeTab === 'attendance' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
                  <div className="charts-grid-2">
                    {/* Biểu đồ 1: Donut Chấm công + Legend sạch bên phải (không chồng nhãn) */}
                    <div className="chart-card">
                      <div className="chart-card-header">
                        <div>
                          <h3 className="chart-card-title">Tỷ lệ trạng thái chấm công tháng {period}</h3>
                          <p className="chart-card-desc">Tổng {attendanceSummary?.total_records || 0} lượt chấm công (Bấm vào từng trạng thái để xem chi tiết)</p>
                        </div>
                      </div>
                      <div className="chart-container-wrapper">
                        {attendancePieData.length === 0 ? (
                          <div className="chart-empty-state">Chưa có dữ liệu chấm công kỳ này</div>
                        ) : (() => {
                          const totalAtt = attendancePieData.reduce((s, it) => s + Number(it.value || 0), 0) || 1
                          return (
                            <div className="reports-donut-split">
                              <div style={{ width: '100%', height: '240px' }}>
                                <ResponsiveContainer width="100%" height="100%">
                                  <PieChart>
                                    <Pie
                                      data={attendancePieData}
                                      dataKey="value"
                                      nameKey="name"
                                      cx="50%"
                                      cy="50%"
                                      innerRadius={52}
                                      outerRadius={82}
                                      paddingAngle={2}
                                      label={false}
                                      isAnimationActive={isChartAnimated}
                                      onClick={(entry) => handleAttendancePieClick(entry)}
                                      style={{ cursor: 'pointer' }}
                                    >
                                      {attendancePieData.map((entry, index) => (
                                        <Cell key={`att-cell-${index}`} fill={entry.color} />
                                      ))}
                                    </Pie>
                                    <Tooltip
                                      content={
                                        <CustomChartTooltip
                                          formatter={(val: any) => `${val} lượt (${((Number(val || 0) / totalAtt) * 100).toFixed(1)}%)`}
                                        />
                                      }
                                    />
                                  </PieChart>
                                </ResponsiveContainer>
                              </div>
                              <ul className="reports-donut-legend">
                                {attendancePieData.map((item) => {
                                  const pct = ((item.value / totalAtt) * 100).toFixed(1)
                                  return (
                                    <li
                                      key={item.status || item.name}
                                      className="reports-donut-legend-item"
                                      onClick={() => handleAttendancePieClick(item)}
                                    >
                                      <span className="reports-donut-legend-left">
                                        <span className="reports-donut-legend-swatch" style={{ backgroundColor: item.color }} />
                                        <span className="reports-donut-legend-name">{item.name}</span>
                                      </span>
                                      <span className="reports-donut-legend-val">
                                        {item.value}
                                        <span className="reports-donut-legend-pct">({pct}%)</span>
                                      </span>
                                    </li>
                                  )
                                })}
                              </ul>
                            </div>
                          )
                        })()}
                      </div>
                    </div>

                    {/* Biểu đồ 2: Donut Nghỉ phép + Legend sạch bên phải (không cắt chữ) */}
                    <div className="chart-card">
                      <div className="chart-card-header">
                        <div>
                          <h3 className="chart-card-title">Cơ cấu loại nghỉ phép (Số ngày nghỉ)</h3>
                          <p className="chart-card-desc">Tổng {leaveSummary?.total_requests || 0} đơn nghỉ phép trong kỳ (Bấm để xem danh sách đơn)</p>
                        </div>
                      </div>
                      <div className="chart-container-wrapper">
                        {leavePieData.length === 0 ? (
                          <div className="chart-empty-state">Không có đơn xin nghỉ phép trong kỳ</div>
                        ) : (() => {
                          const totalDays = leavePieData.reduce((s, it) => s + Number(it.value || 0), 0) || 1
                          return (
                            <div className="reports-donut-split">
                              <div style={{ width: '100%', height: '240px' }}>
                                <ResponsiveContainer width="100%" height="100%">
                                  <PieChart>
                                    <Pie
                                      data={leavePieData}
                                      dataKey="value"
                                      nameKey="name"
                                      cx="50%"
                                      cy="50%"
                                      innerRadius={52}
                                      outerRadius={82}
                                      paddingAngle={3}
                                      label={false}
                                      isAnimationActive={isChartAnimated}
                                      onClick={(entry) => handleLeavePieClick(entry)}
                                      style={{ cursor: 'pointer' }}
                                    >
                                      {leavePieData.map((entry, index) => (
                                        <Cell key={`leave-cell-${index}`} fill={entry.color} />
                                      ))}
                                    </Pie>
                                    <Tooltip
                                      content={
                                        <CustomChartTooltip
                                          formatter={(val: any, _name?: string, item?: any) => `${val} ngày nghỉ (${item?.payload?.count || 1} đơn)`}
                                        />
                                      }
                                    />
                                  </PieChart>
                                </ResponsiveContainer>
                              </div>
                              <ul className="reports-donut-legend">
                                {leavePieData.map((item) => {
                                  const pct = ((item.value / totalDays) * 100).toFixed(1)
                                  return (
                                    <li
                                      key={item.name}
                                      className="reports-donut-legend-item"
                                      onClick={() => handleLeavePieClick(item)}
                                    >
                                      <span className="reports-donut-legend-left">
                                        <span className="reports-donut-legend-swatch" style={{ backgroundColor: item.color }} />
                                        <span className="reports-donut-legend-name">{item.name}</span>
                                      </span>
                                      <span className="reports-donut-legend-val">
                                        {item.value} ngày
                                        <span className="reports-donut-legend-pct">({pct}%)</span>
                                      </span>
                                    </li>
                                  )
                                })}
                              </ul>
                            </div>
                          )
                        })()}
                      </div>
                    </div>
                  </div>

                  {/* Bảng tổng hợp chuyên cần theo điểm bán (bỏ lặp KPI đã có trên cùng, đồng bộ bảng xanh navy) */}
                  <div className="card">
                    <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
                      <div>
                        <h3 className="card-title">Chi tiết chuyên cần & nghỉ phép theo điểm bán — Tháng {period}</h3>
                        <p style={{ margin: '4px 0 0 0', fontSize: '12px', color: 'var(--text-secondary)' }}>
                          Ghi nhận <strong>{(attendanceSummary?.total_records || 0).toLocaleString('vi-VN')} lượt chấm công</strong> · <strong>{leaveSummary?.total_requests || 0} đơn nghỉ phép</strong> ({leavePieData.reduce((s, it) => s + Number(it.value || 0), 0).toLocaleString('vi-VN')} ngày nghỉ) — Bấm vào từng cơ sở để xem chi tiết
                        </p>
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={handleExportOverviewExcel}
                        disabled={isExportingExcel}
                        style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
                      >
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                          <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                          <polyline points="7 10 12 15 17 10" />
                          <line x1="12" y1="15" x2="12" y2="3" />
                        </svg>
                        {isExportingExcel ? 'Đang xuất...' : 'Xuất Excel Chấm công & Phép'}
                      </button>
                    </div>
                    <div className="card-body" style={{ paddingTop: '12px' }}>
                      <div className="reports-pro-table-wrap">
                        <table className="reports-pro-table">
                          <thead>
                            <tr>
                              <th style={{ width: '52px', textAlign: 'center' }}>STT</th>
                              <th style={{ textAlign: 'left' }}>Điểm bán / Cơ sở</th>
                              <th style={{ textAlign: 'center' }}>Quân số công tác</th>
                              <th style={{ textAlign: 'center' }}>Đúng giờ</th>
                              <th style={{ textAlign: 'right' }}>Giờ làm thực tế</th>
                              <th style={{ textAlign: 'right' }}>Giờ tăng ca (OT)</th>
                              <th style={{ textAlign: 'center' }}>Đơn nghỉ phép</th>
                            </tr>
                          </thead>
                          <tbody>
                            {monthlyStatusList.map((store, idx) => {
                              const stats = getStoreAttendanceStats(store)
                              const badgeColor = stats.totalRecords === 0
                                ? 'badge-secondary'
                                : stats.onTimeRate >= 90
                                  ? 'badge-success'
                                  : stats.onTimeRate >= 75
                                    ? 'badge-warning'
                                    : 'badge-danger'

                              return (
                                <tr
                                  key={store.store_id ?? idx}
                                  onClick={() => handleStoreAttendanceRowClick(store)}
                                  style={{ cursor: 'pointer' }}
                                  title="Bấm vào để xem danh sách chấm công của cơ sở này"
                                >
                                  <td style={{ textAlign: 'center', color: 'var(--text-tertiary)' }}>{idx + 1}</td>
                                  <td style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                                    {store.store_name}
                                  </td>
                                  <td style={{ textAlign: 'center' }}>{store.working_staff ?? store.active_staff ?? 0} NS</td>
                                  <td style={{ textAlign: 'center' }}>
                                    <span className={`badge ${badgeColor}`} style={{ fontSize: '11px' }}>
                                      {stats.totalRecords > 0 ? `${stats.onTimeRate.toFixed(1)}%` : '—'}
                                    </span>
                                  </td>
                                  <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                                    {stats.workingHours.toLocaleString('vi-VN')}h
                                  </td>
                                  <td style={{ textAlign: 'right', whiteSpace: 'nowrap', color: stats.otHours > 0 ? 'var(--reports-warning-text)' : 'var(--text-tertiary)', fontWeight: stats.otHours > 0 ? 600 : 400 }}>
                                    {stats.otHours.toLocaleString('vi-VN')}h
                                  </td>
                                  <td style={{ textAlign: 'center' }}>
                                    <span className="badge badge-info" style={{ fontSize: '11px' }}>
                                      {stats.leaveRequests} đơn
                                    </span>
                                  </td>
                                </tr>
                              )
                            })}
                          </tbody>
                          {monthlyStatusList.length > 0 && (
                            <tfoot>
                              <tr>
                                <td colSpan={2} style={{ textAlign: 'left' }}>TỔNG CỘNG / TRUNG BÌNH HỆ THỐNG</td>
                                <td style={{ textAlign: 'center' }}>
                                  {monthlyStatusList.reduce((acc, s) => acc + (s.working_staff ?? s.active_staff ?? 0), 0)} NS
                                </td>
                                <td style={{ textAlign: 'center' }}>
                                  {attendanceSummary?.on_time_rate ? `${attendanceSummary.on_time_rate.toFixed(1)}%` : '0%'}
                                </td>
                                <td style={{ textAlign: 'right' }}>
                                  {(attendanceSummary?.total_working_hours || 0).toLocaleString('vi-VN')}h
                                </td>
                                <td style={{ textAlign: 'right' }}>
                                  {(attendanceSummary?.total_ot_hours || 0).toLocaleString('vi-VN')}h
                                </td>
                                <td style={{ textAlign: 'center' }}>
                                  {leaveSummary?.total_requests || 0} đơn
                                </td>
                              </tr>
                            </tfoot>
                          )}
                        </table>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* ========================================================================= */}
              {/* TAB 4: QUỸ LƯƠNG THEO KỲ (PIVOT HEADER 2 TẦNG + TOP 5 BAR CHART)          */}
              {/* ========================================================================= */}
              {activeTab === 'matrix' && (
                <PeriodPayrollReport
                  year={matrixYear}
                  onYearChange={setMatrixYear}
                  viewMode={matrixViewMode}
                  onViewModeChange={setMatrixViewMode}
                  isLoading={isLoadingMatrix}
                  matrixPayroll={matrixPayroll}
                  matrixByStore={matrixByStore}
                  matrixByEmployee={matrixByEmployee}
                  onOpenDetail={({ title, subtitle, tag, data }) =>
                    openSubform({
                      title,
                      subtitle,
                      tag,
                      columns: PAYROLL_DRILLDOWN_COLUMNS,
                      data,
                      filterFields: PAYROLL_FILTER_FIELDS,
                    })
                  }
                />
              )}
            </>
          )}
      </div>

      {/* SLIDE-OVER DRAWER CHI TIẾT 1-N (KHÔNG LÀM CO BẢNG CHÍNH HAY CẮT TAB) */}
      {isSubformOpen && (
        <div
          className={`reports-drawer-backdrop ${isClosingSubform ? 'is-closing' : ''}`}
          onClick={(e) => {
            if (e.target === e.currentTarget) closeSubform()
          }}
        >
          <div className={`reports-drawer-panel ${isClosingSubform ? 'is-closing' : ''}`}>
            <div className="reports-subform-card">
              {/* Header Subform */}
              <div className="reports-subform-header">
                <div>
                  <h4 className="reports-subform-title">
                    {subformConfig.tag === 'Chi nhánh' && subformQuickFilters['store_name']
                      ? `Nhân sự cơ sở: ${subformQuickFilters['store_name']}`
                      : subformConfig.title}
                    {subformConfig.tag && (
                      <span className="badge badge-primary" style={{ fontSize: '11px', padding: '2px 8px' }}>
                        {subformConfig.tag}
                      </span>
                    )}
                  </h4>
                  {(() => {
                    if (subformConfig.tag === 'Chi nhánh') {
                      const activeStoreName = subformQuickFilters['store_name']
                      if (activeStoreName) {
                        const sMatch = monthlyStatusList.find(
                          (s) => (s.store_name || '').trim().toLowerCase() === activeStoreName.trim().toLowerCase()
                        )
                        if (sMatch) {
                          return (
                            <p className="reports-subform-subtitle">
                              Tổng biên chế: {filteredSubformData.length} NS (Chính thức: {sMatch.active_staff || 0} • Thử việc: {sMatch.probation_staff || 0} • Nghỉ phép: {sMatch.on_leave_staff || 0} • Nghỉ việc: {sMatch.resigned_staff || 0}) | Quỹ lương HĐ: {formatFullCurrency(sMatch.total_contract_salary || 0)}
                            </p>
                          )
                        }
                      }
                      return (
                        <p className="reports-subform-subtitle">
                          {subformConfig.subtitle || `Hiển thị ${filteredSubformData.length} nhân sự`}
                        </p>
                      )
                    }
                    return subformConfig.subtitle ? (
                      <p className="reports-subform-subtitle">{subformConfig.subtitle}</p>
                    ) : null
                  })()}
                </div>
                <button
                  type="button"
                  className="reports-subform-close"
                  onClick={closeSubform}
                  title="Đóng chi tiết (Esc)"
                >
                  {Icons.x}
                </button>
              </div>

              {/* Toolbar Tìm kiếm & Lọc nâng cao */}
              <div className="reports-subform-toolbar">
                <div className="reports-subform-search-row">
                  <div className="reports-subform-input-wrap">
                    <span className="reports-subform-search-icon">
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <circle cx="11" cy="11" r="8" />
                        <line x1="21" y1="21" x2="16.65" y2="16.65" />
                      </svg>
                    </span>
                    <input
                      id="reports-subform-search"
                      name="subformSearch"
                      type="text"
                      aria-label="Tìm nhanh trong danh sách chi tiết"
                      placeholder="Tìm nhanh theo từ khóa..."
                      value={subformSearch}
                      onChange={(e) => setSubformSearch(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className={`btn ${subformConditions.length > 0 ? 'btn-primary' : 'btn-secondary'}`}
                    onClick={() => setShowSubformSearch(true)}
                    disabled={subformSearchFields.length === 0}
                    title={subformSearchFields.length === 0 ? 'Không có dữ liệu để tìm kiếm' : 'Tìm kiếm nâng cao'}
                  >
                    {Icons.search}
                    <span>Tìm kiếm nâng cao</span>
                    {subformConditions.length > 0 && (
                      <span className="search-count-badge">{subformConditions.length}</span>
                    )}
                  </button>
                </div>

                {/* Thanh lọc nhanh theo Dropdown danh mục thực tế (Cơ sở / Chi nhánh từ DB, Chức vụ, Trạng thái...) */}
                {(() => {
                  const hasStoreField = subformConfig.filterFields.some((f) => f.key === 'store_name')
                  const storeOptions = hasStoreField ? getOptionsForField('store_name') : []

                  const hasPositionField = subformConfig.filterFields.some((f) => f.key === 'position_name')
                  const positionOptions = hasPositionField ? getOptionsForField('position_name') : []

                  const hasEduField = subformConfig.filterFields.some((f) => f.key === 'education_level')
                  const eduOptions = hasEduField ? getOptionsForField('education_level') : []

                  const statusField = subformConfig.filterFields.find((f) => f.key === 'payment_status' || f.key === 'status_label')
                  const statusOptions = statusField ? getOptionsForField(statusField.key) : []

                  const hasLeaveType = subformConfig.filterFields.some((f) => f.key === 'type_name')
                  const leaveTypeOptions = hasLeaveType ? getOptionsForField('type_name') : []

                  if (!hasStoreField && positionOptions.length <= 1 && eduOptions.length <= 1 && statusOptions.length <= 1 && leaveTypeOptions.length <= 1) {
                    return null
                  }

                  return (
                    <div className="reports-quick-dropdowns-bar">
                      {hasStoreField && (
                        <div className="reports-quick-select-wrap">
                          <span className="reports-quick-select-label">Cơ sở / Chi nhánh:</span>
                          <select
                            className={`reports-quick-select ${getActiveFilterValue('store_name') ? 'active' : ''}`}
                            value={getActiveFilterValue('store_name')}
                            onChange={(e) => handleQuickDropdownFilter('store_name', e.target.value)}
                          >
                            <option value="">
                              Tất cả chi nhánh ({subformConfig.data.length || storeOptions.reduce((acc, opt) => acc + opt.count, 0)})
                            </option>
                            {storeOptions.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}

                      {hasPositionField && positionOptions.length > 1 && (
                        <div className="reports-quick-select-wrap">
                          <span className="reports-quick-select-label">Chức vụ:</span>
                          <select
                            className={`reports-quick-select ${getActiveFilterValue('position_name') ? 'active' : ''}`}
                            value={getActiveFilterValue('position_name')}
                            onChange={(e) => handleQuickDropdownFilter('position_name', e.target.value)}
                          >
                            <option value="">Tất cả chức vụ ({positionOptions.length})</option>
                            {positionOptions.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}

                      {hasEduField && eduOptions.length > 1 && (
                        <div className="reports-quick-select-wrap">
                          <span className="reports-quick-select-label">Học vấn:</span>
                          <select
                            className={`reports-quick-select ${getActiveFilterValue('education_level') ? 'active' : ''}`}
                            value={getActiveFilterValue('education_level')}
                            onChange={(e) => handleQuickDropdownFilter('education_level', e.target.value)}
                          >
                            <option value="">Tất cả học vấn ({eduOptions.length})</option>
                            {eduOptions.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}

                      {statusField && statusOptions.length > 1 && (
                        <div className="reports-quick-select-wrap">
                          <span className="reports-quick-select-label">{statusField.label}:</span>
                          <select
                            className={`reports-quick-select ${getActiveFilterValue(statusField.key) ? 'active' : ''}`}
                            value={getActiveFilterValue(statusField.key)}
                            onChange={(e) => handleQuickDropdownFilter(statusField.key, e.target.value)}
                          >
                            <option value="">Tất cả {statusField.label.toLowerCase()} ({statusOptions.length})</option>
                            {statusOptions.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}

                      {hasLeaveType && leaveTypeOptions.length > 1 && (
                        <div className="reports-quick-select-wrap">
                          <span className="reports-quick-select-label">Loại nghỉ:</span>
                          <select
                            className={`reports-quick-select ${getActiveFilterValue('type_name') ? 'active' : ''}`}
                            value={getActiveFilterValue('type_name')}
                            onChange={(e) => handleQuickDropdownFilter('type_name', e.target.value)}
                          >
                            <option value="">Tất cả loại nghỉ ({leaveTypeOptions.length})</option>
                            {leaveTypeOptions.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}
                    </div>
                  )
                })()}

                <AdvancedSearchFilterBar
                  conditions={subformConditions}
                  matchMode={subformMatchMode}
                  fields={subformSearchFields}
                  onEdit={() => setShowSubformSearch(true)}
                  onClear={() => setSubformConditions([])}
                  style={{ margin: '8px 0 0' }}
                />

                <EmployeeAdvancedSearchModal
                  isOpen={showSubformSearch && subformSearchFields.length > 0}
                  onClose={() => setShowSubformSearch(false)}
                  onApply={(conditions, matchMode) => {
                    setSubformMatchMode(matchMode)
                    setSubformConditions(conditions)
                  }}
                  onClear={() => setSubformConditions([])}
                  initialConditions={subformConditions}
                  initialMatchMode={subformMatchMode}
                  fields={subformSearchFields}
                  title={`Tìm kiếm nâng cao: ${subformConfig.title}`}
                  entityLabel="bản ghi"
                />
              </div>

              {/* Bảng dữ liệu con (Subform Table) */}
              <div className="reports-subform-table-wrap">
                {filteredSubformData.length === 0 ? (
                  <div style={{ textAlign: 'center', padding: '36px 16px', color: 'var(--text-tertiary)' }}>
                    Không tìm thấy bản ghi nào phù hợp với điều kiện tìm kiếm.
                  </div>
                ) : (
                  <table className="reports-subform-table">
                    <thead>
                      <tr>
                        <th style={{ width: '40px', textAlign: 'center' }}>STT</th>
                        {subformConfig.columns.map((col) => (
                          <th key={col.key} style={{ textAlign: col.align || 'left', width: col.width }}>
                            {col.title}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {filteredSubformData.map((row, idx) => {
                        const ff = subformConfig.filterFields
                        let targetUrl: string | null = null
                        let linkTitle: string | undefined

                        if (ff === PAYROLL_FILTER_FIELDS && canOpenPayroll && row.employee_id) {
                          const targetPeriod = row.salary_period || period
                          const params = new URLSearchParams()
                          if (targetPeriod) params.set('period', String(targetPeriod))
                          params.set('employee_id', String(row.employee_id))
                          if (row.payroll_id) params.set('payroll_id', String(row.payroll_id))
                          params.set('open_detail', '1')
                          targetUrl = `/payroll?${params.toString()}`
                          linkTitle = `Nhấp để mở Bảng lương của ${row.employee_name || 'nhân viên'} — Kỳ ${targetPeriod}`
                        } else if (ff === ATTENDANCE_FILTER_FIELDS && canOpenAttendance && row.employee_id) {
                          const workDateIso =
                            row.work_date_iso ||
                            (typeof row.work_date === 'string' && /^\d{2}\/\d{2}\/\d{4}$/.test(row.work_date)
                              ? `${row.work_date.slice(6, 10)}-${row.work_date.slice(3, 5)}-${row.work_date.slice(0, 2)}`
                              : '')
                          const targetPeriod = workDateIso ? workDateIso.slice(0, 7) : period
                          const params = new URLSearchParams()
                          if (targetPeriod) params.set('period', targetPeriod)
                          params.set('employee_id', String(row.employee_id))
                          if (row.attendance_id) params.set('attendance_id', String(row.attendance_id))
                          if (workDateIso) params.set('work_date', workDateIso)
                          targetUrl = `/attendance?${params.toString()}`
                          linkTitle = `Nhấp để mở Chi tiết chấm công của ${row.employee_name || 'nhân viên'}${row.work_date ? ` — Ngày ${row.work_date}` : ''}`
                        } else if (ff === LEAVE_FILTER_FIELDS && canOpenLeave && (row.employee_id || row.employee_code)) {
                          const startPeriod =
                            row.start_period ||
                            (typeof row.start_date === 'string' && /^\d{2}\/\d{2}\/\d{4}$/.test(row.start_date)
                              ? `${row.start_date.slice(6, 10)}-${row.start_date.slice(3, 5)}`
                              : period)
                          const params = new URLSearchParams()
                          if (startPeriod) params.set('period', startPeriod)
                          if (row.employee_id) params.set('employee_id', String(row.employee_id))
                          else if (row.employee_code) params.set('search', String(row.employee_code))
                          if (row.request_id) params.set('request_id', String(row.request_id))
                          if (row.status === 'HR_APPROVED') params.set('tab', 'approved')
                          else if (row.status === 'PENDING' || row.status === 'STORE_APPROVED') params.set('tab', 'pending')
                          else if (row.status === 'REJECTED') params.set('tab', 'rejected')
                          targetUrl = `/leave?${params.toString()}`
                          linkTitle = `Nhấp để mở Đơn nghỉ phép của ${row.employee_name || 'nhân viên'} — Kỳ ${startPeriod}`
                        } else if (
                          canOpenEmployees &&
                          (ff === EMPLOYEE_FILTER_FIELDS ||
                            ff === MONTHLY_STATUS_FILTER_FIELDS ||
                            ff === EDUCATION_FILTER_FIELDS ||
                            ff === SALARY_BRACKET_FILTER_FIELDS ||
                            ff === SENIORITY_FILTER_FIELDS) &&
                          (row.employee_code || row.full_name)
                        ) {
                          const params = new URLSearchParams()
                          params.set('search', String(row.employee_code || row.full_name))
                          if (row.employee_id) params.set('employee_id', String(row.employee_id))
                          targetUrl = `/employees?${params.toString()}`
                          linkTitle = `Nhấp để mở Hồ sơ nhân sự của ${row.full_name || row.employee_code}`
                        }

                        const isLinkable = Boolean(targetUrl)

                        return (
                          <tr
                            key={`${row.payroll_id ?? row.attendance_id ?? row.request_id ?? row.leave_id ?? row.employee_id ?? 'row'}-${idx}`}
                            className={isLinkable ? 'reports-subform-row-linkable' : undefined}
                            onClick={isLinkable ? () => navigate(targetUrl!) : undefined}
                            title={linkTitle}
                          >
                            <td style={{ textAlign: 'center', color: 'var(--text-tertiary)' }}>{idx + 1}</td>
                            {subformConfig.columns.map((col, colIdx) => (
                              <td key={col.key} style={{ textAlign: col.align || 'left' }}>
                                {colIdx === 0 && isLinkable ? (
                                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                                    <div style={{ flex: 1, minWidth: 0 }}>
                                      {col.render ? col.render(row) : (row[col.key] ?? '—')}
                                    </div>
                                    <ExternalLink
                                      size={13}
                                      className="reports-subform-link-icon"
                                      aria-hidden="true"
                                    />
                                  </div>
                                ) : col.render ? (
                                  col.render(row)
                                ) : (
                                  (row[col.key] ?? '—')
                                )}
                              </td>
                            ))}
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                )}
              </div>

              {/* Footer Subform */}
              <div className="reports-subform-footer">
                <span>
                  Hiển thị <strong>{filteredSubformData.length}</strong> / {subformConfig.data?.length || 0} bản ghi
                  {filteredSubformData.length > 0 && (() => {
                    const ff = subformConfig.filterFields
                    const hint =
                      ff === PAYROLL_FILTER_FIELDS && canOpenPayroll
                        ? 'Nhấp vào dòng để mở bảng lương chi tiết'
                        : ff === ATTENDANCE_FILTER_FIELDS && canOpenAttendance
                          ? 'Nhấp vào dòng để mở chi tiết chấm công'
                          : ff === LEAVE_FILTER_FIELDS && canOpenLeave
                            ? 'Nhấp vào dòng để mở đơn nghỉ phép'
                            : canOpenEmployees
                              ? 'Nhấp vào dòng để mở hồ sơ nhân sự'
                              : null
                    return hint ? (
                      <span style={{ marginLeft: '8px', color: 'var(--text-tertiary)' }}>
                        · {hint}
                      </span>
                    ) : null
                  })()}
                </span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  style={{ fontSize: '11.5px', padding: '4px 10px' }}
                  onClick={handleExportSubformData}
                  title="Tải xuống toàn bộ dữ liệu chi tiết trong bảng dưới định dạng CSV/Excel"
                >
                  Xuất dữ liệu Excel (CSV)
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal In & Xuất PDF A4 */}
      <ReportsPrintModal
        isOpen={isPrintModalOpen && !printLoading}
        onClose={() => setIsPrintModalOpen(false)}
        period={period}
        stats={dashboardStats}
        demographics={demographics}
        payrollFund={payrollFund}
        attendance={attendanceSummary ?? null}
        sales={salesReport}
        monthlyStatus={monthlyStatus}
        currentUser={user}
        leaveSummary={leaveSummary}
      />
    </div>
  )
}

