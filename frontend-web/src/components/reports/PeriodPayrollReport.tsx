import { useMemo, useState } from 'react'
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from 'recharts'
import { formatChartCurrency, formatFullCurrency } from '../charts/chartTheme'

export type MatrixViewMode = 'store' | 'employee' | 'payroll'
export type MatrixGranularity = 'quarter' | 'half' | 'month'
export type MatrixMetric = 'net' | 'gross'

// Bảng 5 màu trầm tinh tế (Muted Editorial) dễ phân biệt cột & chú thích trên nền trắng-đen Vero
const RANK_COLORS = [
  'var(--chart-1)', // Top 1 - Xanh dương trầm
  'var(--chart-2)', // Top 2 - Xanh ngọc trầm
  'var(--chart-3)', // Top 3 - Tím khói trầm
  'var(--chart-4)', // Top 4 - Cam đất trầm
  'var(--chart-5)', // Top 5 - Hồng mận trầm
]

const PAYROLL_SERIES_COLORS = [
  'var(--chart-1)', // Lương ngày công & OT
  'var(--chart-2)', // Thực lĩnh Net
  'var(--chart-3)', // Phụ cấp
  'var(--chart-4)', // Thưởng & hoa hồng
  'var(--chart-5)', // Trích nộp BHXH
]

interface PeriodBucket {
  key: string
  label: string
  months: string[]
}

function buildBuckets(year: number, granularity: MatrixGranularity): PeriodBucket[] {
  const m = (n: number) => `${year}-${String(n).padStart(2, '0')}`
  if (granularity === 'half') {
    return [
      { key: 'H1', label: '6T đầu năm', months: [m(1), m(2), m(3), m(4), m(5), m(6)] },
      { key: 'H2', label: '6T cuối năm', months: [m(7), m(8), m(9), m(10), m(11), m(12)] },
    ]
  }
  if (granularity === 'month') {
    return Array.from({ length: 12 }, (_, i) => ({
      key: `M${i + 1}`,
      label: `T${i + 1}`,
      months: [m(i + 1)],
    }))
  }
  return [
    { key: 'Q1', label: 'Quý 1', months: [m(1), m(2), m(3)] },
    { key: 'Q2', label: 'Quý 2', months: [m(4), m(5), m(6)] },
    { key: 'Q3', label: 'Quý 3', months: [m(7), m(8), m(9)] },
    { key: 'Q4', label: 'Quý 4', months: [m(10), m(11), m(12)] },
  ]
}

function formatPlainMoney(val: number): string {
  return Math.round(val || 0).toLocaleString('vi-VN')
}

function shortBranchName(name: string): string {
  return name.replace(/^(?:TechZone\s*[-–—]\s*)?(Chi nhánh\s+.+?)(?:\s+\(Flagship Store\))?$/i, '$1')
}

interface PeriodPayrollReportProps {
  activeChartTitle?: string
  year: number
  onYearChange: (year: number) => void
  viewMode: MatrixViewMode
  onViewModeChange: (mode: MatrixViewMode) => void
  isLoading: boolean
  matrixPayroll: any
  matrixByStore: any
  matrixByEmployee: any
  onOpenDetail: (config: {
    title: string
    chartSource?: string
    subtitle: string
    data: any[]
    hideSalaryPeriod?: boolean
    onOpenAll?: () => void
  }) => void
}

interface NormalizedRow {
  id: string
  name: string
  subLabel?: string
  values: Record<string, number>
  total: number
  details: any[]
  isHeader?: boolean
  isSub?: boolean
  isHighlight?: boolean
  isCount?: boolean
}

export function PeriodPayrollReport({
  activeChartTitle,
  year,
  onYearChange,
  viewMode,
  onViewModeChange,
  isLoading,
  matrixPayroll,
  matrixByStore,
  matrixByEmployee,
  onOpenDetail,
}: PeriodPayrollReportProps) {
  const [topLimit, setTopLimit] = useState<number>(10) // 10, 20, 0 (= all)
  const [granularity, setGranularity] = useState<MatrixGranularity>('quarter')
  const [monthGroup, setMonthGroup] = useState('0')
  const [metric, setMetric] = useState<MatrixMetric>('net')

  const buckets = useMemo(() => buildBuckets(year, granularity), [year, granularity])
  const chartBuckets = useMemo(
    () => (granularity === 'month' ? buildBuckets(year, 'quarter') : buckets),
    [granularity, year, buckets]
  )
  const tableBuckets = granularity === 'month' && monthGroup !== 'all'
    ? buckets.slice(Number(monthGroup) * 3, Number(monthGroup) * 3 + 3)
    : buckets

  // Chuẩn hóa dữ liệu bảng Pivot cho cả 3 chế độ xem & 3 kỳ báo cáo
  const allRows: NormalizedRow[] = useMemo(() => {
    const fieldName = metric === 'gross' ? 'gross_income' : 'net_salary'

    if (viewMode === 'store') {
      const raw = Array.isArray(matrixByStore?.rows) ? matrixByStore.rows : []
      return raw
        .map((row: any) => {
          const details: any[] = Array.isArray(row.details) ? row.details : []
          const values: Record<string, number> = {}
          if (granularity === 'quarter') {
            values.Q1 = Number(metric === 'gross' ? (row.q1_gross ?? 0) : (row.q1_net ?? 0))
            values.Q2 = Number(metric === 'gross' ? (row.q2_gross ?? 0) : (row.q2_net ?? 0))
            values.Q3 = Number(metric === 'gross' ? (row.q3_gross ?? 0) : (row.q3_net ?? 0))
            values.Q4 = Number(metric === 'gross' ? (row.q4_gross ?? 0) : (row.q4_net ?? 0))
          } else {
            for (const b of buckets) {
              values[b.key] = details
                .filter((p) => b.months.includes(p.salary_period))
                .reduce((sum, p) => sum + Number(p[fieldName] || 0), 0)
            }
          }
          const total = Object.values(values).reduce((a, b) => a + b, 0)
          return {
            id: `store-${row.store_id}`,
            name: row.store_name || 'Văn phòng chính',
            subLabel: `${row.store_code || 'HQ'} · ${row.employee_count || 0} NS`,
            values,
            total,
            details,
          }
        })
        .sort((a: NormalizedRow, b: NormalizedRow) => b.total - a.total)
    }

    if (viewMode === 'employee') {
      const raw = Array.isArray(matrixByEmployee?.rows) ? matrixByEmployee.rows : []
      return raw
        .map((emp: any) => {
          const details: any[] = Array.isArray(emp.payrolls) ? emp.payrolls : []
          const values: Record<string, number> = {}
          if (granularity === 'quarter') {
            values.Q1 = Number(metric === 'gross' ? (emp.q1_gross ?? 0) : (emp.q1_net ?? 0))
            values.Q2 = Number(metric === 'gross' ? (emp.q2_gross ?? 0) : (emp.q2_net ?? 0))
            values.Q3 = Number(metric === 'gross' ? (emp.q3_gross ?? 0) : (emp.q3_net ?? 0))
            values.Q4 = Number(metric === 'gross' ? (emp.q4_gross ?? 0) : (emp.q4_net ?? 0))
          } else {
            for (const b of buckets) {
              values[b.key] = details
                .filter((p) => b.months.includes(p.salary_period))
                .reduce((sum, p) => sum + Number(p[fieldName] || 0), 0)
            }
          }
          const total = Object.values(values).reduce((a, b) => a + b, 0)
          return {
            id: `emp-${emp.employee_id}`,
            name: emp.employee_name,
            subLabel: `${emp.employee_code} · ${emp.store_name}`,
            values,
            total,
            details,
          }
        })
        .sort((a: NormalizedRow, b: NormalizedRow) => b.total - a.total)
    }

    // viewMode === 'payroll' (Khoản mục chi phí lương)
    const allPayrolls: any[] = Array.isArray(matrixPayroll?.quarter_details?.ALL)
      ? matrixPayroll.quarter_details.ALL
      : []

    if (granularity === 'quarter' && Array.isArray(matrixPayroll?.indicators)) {
      return matrixPayroll.indicators.map((ind: any) => ({
        id: ind.code,
        name: ind.name,
        values: {
          Q1: Number(ind.q1 || 0),
          Q2: Number(ind.q2 || 0),
          Q3: Number(ind.q3 || 0),
          Q4: Number(ind.q4 || 0),
        },
        total: Number(ind.total || 0),
        details: allPayrolls,
        isHeader: Boolean(ind.is_header),
        isSub: Boolean(ind.is_sub),
        isHighlight: Boolean(ind.is_highlight),
        isCount: Boolean(ind.is_count),
      }))
    }

    // Tự tổng hợp theo nửa năm hoặc theo tháng từ quarter_details.ALL
    const calcBucket = (rows: any[]) => {
      const gross = rows.reduce((s, r) => s + Number(r.gross_income || 0), 0)
      const allowances = rows.reduce((s, r) => s + Number(r.total_allowances || 0), 0)
      const bonuses = rows.reduce((s, r) => s + Number(r.total_bonuses || 0), 0)
      const workBase = Math.max(0, gross - allowances - bonuses)
      const insurance = rows.reduce((s, r) => s + Number(r.total_insurance || 0), 0)
      const net = rows.reduce((s, r) => s + Number(r.net_salary || 0), 0)
      const otherDed = Math.max(0, gross - net - insurance)
      const empCount = new Set(rows.map((r) => r.employee_id)).size
      return { gross, workBase, bonuses, allowances, insurance, otherDed, net, empCount }
    }

    const bucketMetrics: Record<string, ReturnType<typeof calcBucket>> = {}
    for (const b of buckets) {
      bucketMetrics[b.key] = calcBucket(allPayrolls.filter((p) => b.months.includes(p.salary_period)))
    }
    const yearTotals = calcBucket(allPayrolls)

    const defs: Array<{
      id: string
      name: string
      key: keyof ReturnType<typeof calcBucket>
      isHeader?: boolean
      isSub?: boolean
      isHighlight?: boolean
      isCount?: boolean
    }> = [
      { id: 'gross', name: '1. Tổng thu nhập trước khấu trừ (Gross)', key: 'gross', isHeader: true },
      { id: 'basic_salary', name: '• Lương ngày công thực tế & tăng ca', key: 'workBase', isSub: true },
      { id: 'bonuses', name: '• Tiền thưởng & hoa hồng doanh số', key: 'bonuses', isSub: true },
      { id: 'allowances', name: '• Phụ cấp trách nhiệm / ăn trưa / đi lại', key: 'allowances', isSub: true },
      { id: 'insurance', name: '2. Trích nộp bảo hiểm NLĐ (BHXH, BHYT, BHTN)', key: 'insurance' },
      { id: 'deductions', name: '3. Thuế TNCN & các khoản giảm trừ khác', key: 'otherDed' },
      { id: 'net', name: '4. TỔNG THỰC LĨNH CHI TRẢ (NET = 1 − 2 − 3)', key: 'net', isHighlight: true },
      { id: 'employee_count', name: '5. Số nhân sự có phát sinh bảng lương', key: 'empCount', isCount: true },
    ]

    return defs.map((d) => {
      const values: Record<string, number> = {}
      for (const b of buckets) values[b.key] = bucketMetrics[b.key][d.key]
      return {
        id: d.id,
        name: d.name,
        values,
        total: yearTotals[d.key],
        details: allPayrolls,
        isHeader: d.isHeader,
        isSub: d.isSub,
        isHighlight: d.isHighlight,
        isCount: d.isCount,
      }
    })
  }, [viewMode, matrixByStore, matrixByEmployee, matrixPayroll, granularity, metric, buckets])

  // Cắt danh sách theo bộ lọc Top N (áp dụng cho Chi nhánh & Nhân viên)
  const displayedRows = useMemo(() => {
    if (viewMode === 'payroll' || topLimit === 0) return allRows
    return allRows.slice(0, topLimit)
  }, [allRows, viewMode, topLimit])

  // Dòng tổng cộng toàn bộ (hoặc nhóm đang hiển thị)
  const totalsRow = useMemo(() => {
    if (viewMode === 'payroll') return null
    const values: Record<string, number> = {}
    for (const b of buckets) {
      values[b.key] = allRows.reduce((s, r) => s + (r.values[b.key] || 0), 0)
    }
    const total = allRows.reduce((s, r) => s + r.total, 0)
    return { values, total }
  }, [allRows, viewMode, buckets])

  // Dữ liệu biểu đồ cột nhóm Top 5 theo từng kỳ (đúng chuẩn ảnh giảng viên duyệt)
  const top5ChartModel = useMemo(() => {
    // Với granularity === 'month', biểu đồ cột nhóm gọn nhất là gom theo 4 Quý (tránh 60 cột chật chội)
    if (viewMode === 'payroll') {
      const allPayrolls: any[] = Array.isArray(matrixPayroll?.quarter_details?.ALL)
        ? matrixPayroll.quarter_details.ALL
        : []
      const data = chartBuckets.map((b) => {
        const rows = allPayrolls.filter((p) => b.months.includes(p.salary_period))
        const gross = rows.reduce((s, r) => s + Number(r.gross_income || 0), 0)
        const allowances = rows.reduce((s, r) => s + Number(r.total_allowances || 0), 0)
        const bonuses = rows.reduce((s, r) => s + Number(r.total_bonuses || 0), 0)
        const workBase = Math.max(0, gross - allowances - bonuses)
        const insurance = rows.reduce((s, r) => s + Number(r.total_insurance || 0), 0)
        const net = rows.reduce((s, r) => s + Number(r.net_salary || 0), 0)
        return {
          periodKey: b.key,
          periodLabel: b.label,
          s0: workBase,
          s1: net,
          s2: allowances,
          s3: bonuses,
          s4: insurance,
          names: [
            'Lương ngày công & OT',
            'Thực lĩnh (Net)',
            'Phụ cấp',
            'Thưởng & hoa hồng',
            'Trích nộp BHXH',
          ],
        }
      })
      return {
        mode: 'payroll' as const,
        data,
        seriesLabels: [
          'Lương ngày công & OT',
          'Thực lĩnh (Net)',
          'Phụ cấp',
          'Thưởng & hoa hồng',
          'Trích nộp BHXH',
        ],
        perPeriodLegends: [],
      }
    }

    const fieldName = metric === 'gross' ? 'gross_income' : 'net_salary'
    const perPeriodLegends: Array<{
      periodKey: string
      periodLabel: string
      items: Array<{ rank: number; name: string; value: number; color: string; row: NormalizedRow }>
    }> = []

    const data = chartBuckets.map((b) => {
      const scored = allRows
        .map((r) => {
          const val =
            granularity === 'month'
              ? r.details
                  .filter((p) => b.months.includes(p.salary_period))
                  .reduce((s, p) => s + Number(p[fieldName] || 0), 0)
              : r.values[b.key] || 0
          return { row: r, value: val }
        })
        .filter((x) => x.value > 0)
        .sort((a, c) => c.value - a.value)
        .slice(0, 5)

      const entry: Record<string, any> = {
        periodKey: b.key,
        periodLabel: b.label,
        _ranked: scored,
      }
      scored.forEach((item, idx) => {
        entry[`rank${idx + 1}`] = item.value
        entry[`rank${idx + 1}Name`] = item.row.name
      })

      perPeriodLegends.push({
        periodKey: b.key,
        periodLabel: b.label,
        items: scored.map((item, idx) => ({
          rank: idx + 1,
          name: item.row.name,
          value: item.value,
          color: RANK_COLORS[idx % RANK_COLORS.length],
          row: item.row,
        })),
      })

      return entry
    })

    return {
      mode: 'top5' as const,
      data,
      seriesLabels: [],
      perPeriodLegends,
    }
  }, [allRows, buckets, chartBuckets, granularity, metric, viewMode, year, matrixPayroll])

  const entityLabel =
    viewMode === 'store' ? 'chi nhánh' : viewMode === 'employee' ? 'nhân viên' : 'khoản mục'

  const firstColHeader =
    viewMode === 'payroll'
      ? 'Khoản mục chi phí lương'
      : topLimit === 0 || allRows.length <= topLimit
        ? viewMode === 'store'
          ? `Tất cả ${allRows.length} chi nhánh`
          : `Tất cả ${allRows.length} nhân viên`
        : `Top ${topLimit} ${entityLabel}`

  const metricLabel = metric === 'gross' ? 'Tổng thu nhập (Gross)' : 'Thực lĩnh chi trả (Net)'

  const chartTitle = viewMode === 'payroll' ? 'Cơ cấu quỹ lương theo kỳ' : `Top 5 ${entityLabel} theo kỳ`

  const openPeriodDetail = (bucket?: PeriodBucket, chartSource?: string) => {
    const records = viewMode === 'payroll' ? allRows[0]?.details ?? [] : allRows.flatMap(row => row.details)
    const unique = [...new Map(records.map(row => [row.payroll_id ?? (row.employee_id && row.salary_period ? `${row.employee_id}:${row.salary_period}` : row), row])).values()]
    const data = bucket
      ? unique.filter((p) => bucket.months.includes(p.salary_period))
      : unique
    const fieldName = metric === 'gross' ? 'gross_income' : 'net_salary'
    const scopeLabel = bucket ? `${bucket.label} / ${year}` : `Cả năm ${year}`
    const val = bucket
      ? (totalsRow?.values[bucket.key] ?? data.reduce((sum, p) => sum + Number(p[fieldName] || 0), 0))
      : (totalsRow?.total ?? data.reduce((sum, p) => sum + Number(p[fieldName] || 0), 0))
    const allLabel =
      viewMode === 'store'
        ? 'Tất cả chi nhánh'
        : viewMode === 'employee'
          ? 'Tất cả nhân viên'
          : 'Toàn bộ phiếu lương'

    onOpenDetail({
      title: bucket ? `${allLabel} — ${scopeLabel}` : `Toàn bộ phiếu lương năm ${year}`,
      chartSource,
      subtitle: viewMode === 'payroll'
        ? `${data.length} phiếu lương`
        : `${metricLabel}: ${formatFullCurrency(val)} · ${data.length} phiếu lương`,
      data,
      hideSalaryPeriod: bucket?.months.length === 1,
      onOpenAll: bucket ? () => openPeriodDetail(undefined, chartSource) : undefined,
    })
  }

  const handleCellClick = (row: NormalizedRow, bucket?: PeriodBucket, chartSource?: string) => {
    const filtered = bucket
      ? row.details.filter((p) => bucket.months.includes(p.salary_period))
      : row.details
    const val = bucket ? row.values[bucket.key] || 0 : row.total
    const scopeLabel = bucket ? `${bucket.label} / ${year}` : `Cả năm ${year}`
    onOpenDetail({
      title: `${row.name.replace(/^\s*•\s*/, '')} — ${scopeLabel}`,
      chartSource,
      subtitle: row.isCount
        ? `${val} nhân sự phát sinh bảng lương (${filtered.length} phiếu lương)`
        : `${metricLabel}: ${formatFullCurrency(val)} · ${filtered.length} phiếu lương`,
      data: filtered,
      hideSalaryPeriod: bucket?.months.length === 1,
      onOpenAll: () => openPeriodDetail(undefined, chartSource),
    })
  }

  const nextExpandLimit =
    topLimit === 10 && allRows.length > 10
      ? Math.min(20, allRows.length)
      : topLimit === 20 && allRows.length > 20
        ? 0
        : null

  return (
    <div className="period-report-card">
      {/* Header block chuẩn thiết kế mẫu */}
      <div className="period-report-header">
        <div>
          <h2 className="period-report-title">So sánh lương theo kỳ</h2>
          <p className="period-report-subtitle">
            Tổng hợp theo kỳ lương đã phát sinh trong năm {year}, đơn vị VND. Nhấp vào ô hoặc dòng bất kỳ để đối soát danh sách phiếu lương chi tiết.
          </p>
        </div>
        {viewMode !== 'payroll' && (
          <div className="period-metric-switch" role="group" aria-label="Chọn chỉ tiêu tiền lương">
            <button
              type="button"
              className={`period-metric-btn ${metric === 'net' ? 'active' : ''}`}
              aria-pressed={metric === 'net'}
              onClick={() => setMetric('net')}
            >
              Thực lĩnh (Net)
            </button>
            <button
              type="button"
              className={`period-metric-btn ${metric === 'gross' ? 'active' : ''}`}
              aria-pressed={metric === 'gross'}
              onClick={() => setMetric('gross')}
            >
              Tổng Gross
            </button>
          </div>
        )}
      </div>

      {/* Thanh 4 bộ lọc trên 1 hàng chuẩn mẫu */}
      <div className="period-filter-box">
        <div className="period-filter-item">
          <label htmlFor="period-filter-year" className="period-filter-label">
            Năm
          </label>
          <select
            id="period-filter-year"
            name="matrixYear"
            className="period-filter-select"
            value={year}
            onChange={(e) => onYearChange(Number(e.target.value))}
          >
            <option value={2026}>2026</option>
            <option value={2025}>2025</option>
            <option value={2024}>2024</option>
          </select>
        </div>

        <div className="period-filter-item">
          <label htmlFor="period-filter-dimension" className="period-filter-label">
            Xem theo
          </label>
          <select
            id="period-filter-dimension"
            name="matrixDimension"
            className="period-filter-select"
            value={viewMode}
            onChange={(e) => {
              const next = e.target.value as MatrixViewMode
              onViewModeChange(next)
              setTopLimit(10)
            }}
          >
            <option value="store">Chi nhánh / Cơ sở</option>
            <option value="employee">Nhân viên</option>
            <option value="payroll">Khoản mục chi phí lương</option>
          </select>
        </div>

        <div className="period-filter-item">
          <label htmlFor="period-filter-limit" className="period-filter-label">
            Hiển thị
          </label>
          <select
            id="period-filter-limit"
            name="matrixLimit"
            className="period-filter-select"
            value={viewMode === 'payroll' ? 0 : topLimit}
            disabled={viewMode === 'payroll'}
            onChange={(e) => setTopLimit(Number(e.target.value))}
          >
            {viewMode === 'payroll' ? (
              <option value={0}>Đầy đủ 8 chỉ tiêu</option>
            ) : (
              <>
                <option value={10}>Top 10</option>
                <option value={20}>Top 20</option>
                <option value={0}>Tất cả ({allRows.length})</option>
              </>
            )}
          </select>
        </div>

        <div className="period-filter-item">
          <label htmlFor="period-filter-granularity" className="period-filter-label">
            Kỳ báo cáo
          </label>
          <select
            id="period-filter-granularity"
            name="matrixGranularity"
            className="period-filter-select"
            value={granularity}
            onChange={(e) => setGranularity(e.target.value as MatrixGranularity)}
          >
            <option value="quarter">Theo quý</option>
            <option value="half">Theo 6 tháng</option>
            <option value="month">Theo tháng (T1–T12)</option>
          </select>
        </div>
      </div>

      {/* Khu vực nội dung chính: Bảng Pivot (trái) + Biểu đồ cột nhóm Top 5 (phải) */}
      {isLoading ? (
        <div style={{ textAlign: 'center', padding: '56px 20px', color: 'var(--text-secondary)' }}>
          <div className="spinner" style={{ margin: '0 auto 12px auto' }} />
          <span>Đang tổng hợp dữ liệu quỹ lương năm {year}...</span>
        </div>
      ) : (
        <div className={`period-split-grid ${granularity === 'month' ? 'is-stacked' : ''}`}>
          {/* CỘT TRÁI: BẢNG PIVOT HEADER 2 TẦNG */}
          <div className="period-table-panel">
            {granularity === 'month' && (
              <label className="reports-table-view">
                Tháng trong bảng
                <select className="form-select" value={monthGroup} onChange={event => setMonthGroup(event.target.value)}>
                  <option value="0">Tháng 1–3</option>
                  <option value="1">Tháng 4–6</option>
                  <option value="2">Tháng 7–9</option>
                  <option value="3">Tháng 10–12</option>
                  <option value="all">Cả 12 tháng</option>
                </select>
              </label>
            )}
            <div className="period-table-scroll">
              <table className="period-pivot-table">
                <thead>
                  <tr className="period-th-top">
                    <th rowSpan={2} className="period-th-entity">
                      {firstColHeader}
                    </th>
                    <th colSpan={tableBuckets.length + 1} className="period-th-year">
                      Năm {year}
                    </th>
                  </tr>
                  <tr className="period-th-sub">
                    {tableBuckets.map((b) => (
                      <th key={b.key} className="period-th-num">
                        <button
                          type="button"
                          className="period-th-btn"
                          onClick={() => openPeriodDetail(b)}
                          title={`Nhấp xem toàn bộ phiếu lương ${b.label}/${year}`}
                        >
                          {b.label}
                        </button>
                      </th>
                    ))}
                    <th className="period-th-num period-th-total">
                      <button
                        type="button"
                        className="period-th-btn"
                        onClick={() => openPeriodDetail()}
                        title={`Nhấp xem toàn bộ phiếu lương năm ${year}`}
                      >
                        {granularity === 'month' && monthGroup !== 'all' ? 'Cả năm' : 'Tổng cộng'}
                      </button>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {displayedRows.length === 0 ? (
                    <tr>
                      <td
                        colSpan={tableBuckets.length + 2}
                        style={{ textAlign: 'center', padding: '36px', color: 'var(--text-tertiary)' }}
                      >
                        Chưa phát sinh bảng lương trong năm {year}
                      </td>
                    </tr>
                  ) : (
                    displayedRows.map((row) => {
                      const rowCls = [
                        row.isHeader ? 'period-row-header' : '',
                        row.isSub ? 'period-row-sub' : '',
                        row.isHighlight ? 'period-row-highlight' : '',
                      ]
                        .filter(Boolean)
                        .join(' ')

                      return (
                        <tr key={row.id} className={rowCls}>
                          <td className="period-td-entity">
                            <button type="button" className="period-cell-button" onClick={() => handleCellClick(row)}>
                              <span className="period-entity-name">{row.name}</span>
                              {row.subLabel && <span className="period-entity-sub">{row.subLabel}</span>}
                            </button>
                          </td>
                          {tableBuckets.map((b) => {
                            const val = row.values[b.key] || 0
                            return (
                              <td key={b.key} className="period-td-num">
                                <button type="button" className="period-cell-button" onClick={() => handleCellClick(row, b)}
                                  aria-label={`${row.name.trim()}, ${b.label} ${year}: ${row.isCount ? `${val} nhân sự` : `${formatPlainMoney(val)} đồng`}`}>
                                  {row.isCount ? `${val} NS` : formatPlainMoney(val)}
                                </button>
                              </td>
                            )
                          })}
                          <td className="period-td-num period-td-total">
                            <button type="button" className="period-cell-button" onClick={() => handleCellClick(row)}
                              aria-label={`${row.name.trim()}, cả năm ${year}: ${row.isCount ? `${row.total} nhân sự` : `${formatPlainMoney(row.total)} đồng`}`}>
                              {row.isCount ? `${row.total} NS` : `${formatPlainMoney(row.total)} đ`}
                            </button>
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
                {totalsRow && displayedRows.length > 0 && (
                  <tfoot>
                    <tr className="period-tfoot-row">
                      <td className="period-td-entity">
                        <button type="button" className="period-cell-button" onClick={() => openPeriodDetail()}>
                          Tổng {metric === 'gross' ? 'Gross' : 'thực lĩnh'} toàn hệ thống
                        </button>
                      </td>
                      {tableBuckets.map((b) => (
                        <td key={b.key} className="period-td-num">
                          <button type="button" className="period-cell-button" onClick={() => openPeriodDetail(b)}
                            aria-label={`Tổng toàn hệ thống, ${b.label} ${year}: ${formatPlainMoney(totalsRow.values[b.key] || 0)} đồng`}>
                            {formatPlainMoney(totalsRow.values[b.key] || 0)}
                          </button>
                        </td>
                      ))}
                      <td className="period-td-num period-td-total">
                        <button type="button" className="period-cell-button" onClick={() => openPeriodDetail()}
                          aria-label={`Tổng toàn hệ thống, cả năm ${year}: ${formatPlainMoney(totalsRow.total)} đồng`}>
                          {formatPlainMoney(totalsRow.total)} đ
                        </button>
                      </td>
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>

            {/* Ghi chú trạng thái lọc + nút Xem thêm giống ảnh mẫu */}
            {viewMode !== 'payroll' && allRows.length > 0 && (
              <div className="period-table-footer-meta">
                <p className="period-table-footnote">
                  {displayedRows.length < allRows.length
                    ? `Đang hiển thị ${displayedRows.length} ${entityLabel} dẫn đầu trên tổng số ${allRows.length} ${entityLabel} theo bộ lọc Top ${topLimit}.`
                    : `Đang hiển thị toàn bộ ${allRows.length} ${entityLabel} phát sinh lương trong năm ${year}.`}
                </p>
                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                  {nextExpandLimit !== null && (
                    <button
                      type="button"
                      className="period-expand-btn"
                      onClick={() => setTopLimit(nextExpandLimit)}
                    >
                      {nextExpandLimit === 0
                        ? `Xem tất cả (${allRows.length})`
                        : `Xem thêm - Top ${nextExpandLimit}`}
                    </button>
                  )}
                  {topLimit !== 10 && allRows.length > 10 && (
                    <button
                      type="button"
                      className="period-expand-btn"
                      onClick={() => setTopLimit(10)}
                    >
                      Thu gọn - Top 10
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* CỘT PHẢI: BIỂU ĐỒ CỘT NHÓM TOP 5 THEO TỪNG KỲ + LEGEND TÁCH KỲ */}
          <div className="period-chart-panel" data-active-chart={activeChartTitle === chartTitle || undefined}>
            <div className="period-chart-header">
              <h3 className="period-chart-title">{chartTitle}</h3>
              <p className="period-chart-subtitle">
                {viewMode === 'payroll'
                  ? 'So sánh các khoản mục chính trong từng kỳ · Đơn vị VND'
                  : `Xếp theo ${metric === 'gross' ? 'tổng Gross' : 'thực lĩnh Net'} trong từng kỳ · Đơn vị VND`}
                {granularity === 'month' ? ' (gom theo quý)' : ''}
              </p>
            </div>

            {allRows.length === 0 ? (
              <div className="chart-empty-state">Chưa có dữ liệu biểu đồ cho năm {year}</div>
            ) : (
              <>
                <div className="period-chart-canvas">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={top5ChartModel.data}
                      margin={{ top: 10, right: 12, left: 4, bottom: 4 }}
                      barGap={2}
                      barCategoryGap="24%"
                    >
                      <CartesianGrid
                        strokeDasharray="3 3"
                        vertical={false}
                        stroke="var(--border-subtle, #e2e8f0)"
                      />
                      <XAxis
                        dataKey="periodLabel"
                        axisLine={{ stroke: 'var(--border-default, #cbd5e1)' }}
                        tickLine={false}
                        tick={(tickProps: any) => {
                          const { x, y, payload } = tickProps
                          const label = String(payload?.value ?? '')
                          const targetBucket = chartBuckets.find((b) => b.label === label)
                          return (
                            <g transform={`translate(${x},${y})`}>
                              <text
                                x={0}
                                y={0}
                                dy={14}
                                textAnchor="middle"
                                fill="var(--text-secondary)"
                                fontSize={12}
                                style={{ cursor: targetBucket ? 'pointer' : 'default' }}
                                onClick={() => targetBucket && openPeriodDetail(targetBucket, chartTitle)}
                              >
                                <title>{targetBucket ? `Nhấp xem toàn bộ ${label}/${year}` : label}</title>
                                {label}
                              </text>
                            </g>
                          )
                        }}
                      />
                      <YAxis
                        axisLine={false}
                        tickLine={false}
                        width={62}
                        tick={{ fontSize: 11, fill: 'var(--text-tertiary)' }}
                        tickFormatter={(v) => formatChartCurrency(v)}
                      />
                      <Tooltip
                        cursor={{ fill: 'rgba(9, 9, 11, 0.05)' }}
                        content={({ active, payload, label }) => {
                          if (!active || !payload || payload.length === 0) return null
                          const rawEntry = payload[0]?.payload
                          return (
                            <div className="period-chart-tooltip">
                              <div className="period-chart-tooltip-title">
                                {label} / {year}
                              </div>
                              {top5ChartModel.mode === 'top5'
                                ? (rawEntry?._ranked || []).map((item: any, idx: number) => (
                                    <div key={idx} className="period-chart-tooltip-row">
                                      <span
                                        className="period-legend-dot"
                                        style={{ backgroundColor: RANK_COLORS[idx % RANK_COLORS.length] }}
                                      />
                                      <span className="period-chart-tooltip-name" title={item.row.name}>
                                        {viewMode === 'store' ? shortBranchName(item.row.name) : item.row.name}
                                      </span>
                                      <span className="period-chart-tooltip-val">
                                        {formatFullCurrency(item.value)}
                                      </span>
                                    </div>
                                  ))
                                : payload.map((p: any, idx: number) => (
                                    <div key={idx} className="period-chart-tooltip-row">
                                      <span
                                        className="period-legend-dot"
                                        style={{ backgroundColor: p.color }}
                                      />
                                      <span className="period-chart-tooltip-name">{p.name}</span>
                                      <span className="period-chart-tooltip-val">
                                        {formatFullCurrency(Number(p.value || 0))}
                                      </span>
                                    </div>
                                  ))}
                            </div>
                          )
                        }}
                      />

                      {top5ChartModel.mode === 'top5'
                        ? [0, 1, 2, 3, 4].map((idx) => (
                            <Bar
                              key={`rank-${idx + 1}`}
                              dataKey={`rank${idx + 1}`}
                              name={`Hạng ${idx + 1}`}
                              fill={RANK_COLORS[idx]}
                              radius={[3, 3, 0, 0]}
                              maxBarSize={22}
                              isAnimationActive={false}
                              style={{ cursor: 'pointer' }}
                              onClick={(barData: any) => {
                                const ranked = barData?.payload?._ranked
                                const picked = ranked?.[idx]
                                const targetBucket = chartBuckets.find((b) => b.key === barData?.payload?.periodKey)
                                if (picked?.row) {
                                  handleCellClick(picked.row, targetBucket, chartTitle)
                                }
                              }}
                            />
                          ))
                        : top5ChartModel.seriesLabels.map((label, idx) => (
                            <Bar
                              key={`s-${idx}`}
                              dataKey={`s${idx}`}
                              name={label}
                              fill={PAYROLL_SERIES_COLORS[idx]}
                              radius={[3, 3, 0, 0]}
                              maxBarSize={22}
                              isAnimationActive={false}
                              style={{ cursor: 'pointer' }}
                              onClick={(barData: any) => {
                                const targetBucket = chartBuckets.find((b) => b.key === barData?.payload?.periodKey)
                                if (targetBucket) openPeriodDetail(targetBucket, chartTitle)
                              }}
                            />
                          ))}
                    </BarChart>
                  </ResponsiveContainer>
                </div>

                {/* Chú thích (Legend) tách theo từng kỳ y hệt thiết kế mẫu */}
                {top5ChartModel.mode === 'top5' ? (
                  <div
                    className="period-legend-grid"
                    style={{
                      gridTemplateColumns: `repeat(${Math.min(top5ChartModel.perPeriodLegends.length, 4)}, minmax(0, 1fr))`,
                    }}
                  >
                    {top5ChartModel.perPeriodLegends.map((col) => {
                      const colBucket = chartBuckets.find((b) => b.key === col.periodKey)
                      return (
                      <div key={col.periodKey} className="period-legend-col">
                        <button
                          type="button"
                          className="period-legend-col-btn"
                          onClick={() => colBucket && openPeriodDetail(colBucket, chartTitle)}
                          title={`Nhấp xem toàn bộ ${col.periodLabel}/${year}`}
                        >
                          {col.periodLabel}
                        </button>
                        {col.items.length === 0 ? (
                          <div className="period-legend-empty">Chưa có dữ liệu</div>
                        ) : (
                          <ul className="period-legend-list">
                            {col.items.map((item) => (
                              <li
                                key={`${col.periodKey}-${item.rank}`}
                                className="period-legend-item"
                                onClick={() => handleCellClick(item.row, colBucket, chartTitle)}
                                title={`${item.name}: ${formatFullCurrency(item.value)}`}
                              >
                                <span
                                  className="period-legend-dot"
                                  style={{ backgroundColor: item.color }}
                                />
                                <span className="period-legend-text">
                                  {viewMode === 'store' ? shortBranchName(item.name) : item.name}
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                      )
                    })}
                  </div>
                ) : (
                  <div className="period-legend-inline">
                    {top5ChartModel.seriesLabels.map((lbl, idx) => (
                      <div key={lbl} className="period-legend-inline-item">
                        <span
                          className="period-legend-dot"
                          style={{ backgroundColor: PAYROLL_SERIES_COLORS[idx] }}
                        />
                        <span>{lbl}</span>
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
