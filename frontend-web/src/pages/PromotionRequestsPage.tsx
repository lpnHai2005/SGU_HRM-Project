/**
 * Đề xuất thăng chức / điều chuyển / giáng chức
 * HR lập đề xuất ở màn Quản lý nhân viên; trang này để Giám đốc duyệt và HR theo dõi, ký phụ lục.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { Icons } from '../components/common/Icons'
import { StatCard } from '../components/common/StatCard'
import { EmptyState } from '../components/common/EmptyState'
import { PromotionDetailDialog } from '../components/PromotionDetailDialog'
import { promotionApi } from '../services/promotionService'
import { formatCurrency, formatDate, getInitials } from '../utils/formatters'
import {
  PROMOTION_STATUS_BADGE,
  PROMOTION_STATUS_LABELS,
  PROMOTION_TYPE_LABELS,
  type PromotionRequest,
  type PromotionStatus,
} from '../types/promotion'

export interface PromotionRequestsPageProps {
  user: any
}

const FILTERS: Array<{ value: '' | PromotionStatus; label: string }> = [
  { value: '', label: 'Tất cả trạng thái' },
  { value: 'PENDING', label: 'Chờ Giám đốc duyệt' },
  { value: 'APPROVED', label: 'Đã duyệt, chờ ký phụ lục' },
  { value: 'SIGNED', label: 'Đã ký, chờ ngày hiệu lực' },
  { value: 'APPLIED', label: 'Đã áp dụng' },
  { value: 'REJECTED', label: 'Bị từ chối' },
  { value: 'CANCELLED', label: 'Đã huỷ' },
]

function changeSummary(r: PromotionRequest): string[] {
  const parts: string[] = []
  if (r.old_position_id !== r.new_position_id) parts.push(`Chức vụ: ${r.old_position_name || '--'} → ${r.new_position_name || '--'}`)
  if ((r.old_department_id ?? null) !== (r.new_department_id ?? null)) parts.push(`Phòng ban: ${r.old_department_name || '--'} → ${r.new_department_name || '--'}`)
  if ((r.old_store_id ?? null) !== (r.new_store_id ?? null)) parts.push(`Cửa hàng: ${r.old_store_name || '--'} → ${r.new_store_name || '--'}`)
  if (Number(r.old_basic_salary ?? 0) !== Number(r.new_basic_salary)) {
    parts.push(`Lương: ${formatCurrency(Number(r.old_basic_salary ?? 0))} → ${formatCurrency(Number(r.new_basic_salary))}`)
  }
  return parts
}

export function PromotionRequestsPage({ user }: PromotionRequestsPageProps) {
  const [searchParams, setSearchParams] = useSearchParams()
  const requestId = Number(searchParams.get('request'))
  const [requests, setRequests] = useState<PromotionRequest[]>([])
  const [loading, setLoading] = useState(true)
  const [statusFilter, setStatusFilter] = useState<'' | PromotionStatus>('')
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<PromotionRequest | null>(null)
  const [applying, setApplying] = useState(false)

  const isDirector = Boolean(user?.roles?.includes('DIRECTOR'))

  const fetchRequests = useCallback(async () => {
    setLoading(true)
    try {
      setRequests(await promotionApi.list({ limit: 500 }))
    } catch (err: any) {
      toast.error(err?.message || 'Không tải được danh sách đề xuất')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { fetchRequests() }, [fetchRequests])

  useEffect(() => {
    if (!Number.isSafeInteger(requestId) || requestId <= 0) return
    let cancelled = false
    promotionApi.get(requestId)
      .then((request) => { if (!cancelled) setSelected(request) })
      .catch((err) => { if (!cancelled) toast.error(err?.message || 'Không tải được chi tiết đề xuất') })
    return () => { cancelled = true }
  }, [requestId])

  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    requests.forEach((r) => { c[r.status] = (c[r.status] || 0) + 1 })
    return c
  }, [requests])

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase()
    return requests.filter((r) =>
      (!statusFilter || r.status === statusFilter) &&
      (!q || [r.employee_name, r.employee_code, r.decision_number, r.amendment_number, String(r.request_id)]
        .some((v) => (v || '').toLowerCase().includes(q))))
  }, [requests, statusFilter, search])

  const handleApplyDue = async () => {
    setApplying(true)
    try {
      const res = await promotionApi.applyDue()
      toast.success(res.applied ? `Đã áp dụng ${res.applied} đề xuất tới ngày hiệu lực` : 'Chưa có đề xuất nào tới ngày hiệu lực')
      fetchRequests()
    } catch (err: any) {
      toast.error(err?.message || 'Không áp dụng được')
    } finally {
      setApplying(false)
    }
  }

  const stat = (status: PromotionStatus) => () => setStatusFilter((prev) => (prev === status ? '' : status))

  return (
    <div className="page-container">
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1 className="page-title">Đề xuất thăng chức & điều chuyển</h1>
          <p className="page-subtitle">
            Thăng chức, giáng chức cần Giám đốc duyệt. Điều chuyển do HR duyệt. Với đề xuất thăng chức mới, lương áp dụng từ đầu tháng sau ngày nhận chức.
          </p>
        </div>
        <div style={{ display: 'flex', gap: '8px' }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={handleApplyDue} disabled={applying}
            title="Áp dụng các đề xuất đã ký phụ lục và tới ngày hiệu lực (hệ thống cũng tự chạy hằng ngày)">
            {applying ? Icons.loader : Icons.check} Áp dụng đề xuất tới hạn
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={fetchRequests}>{Icons.refresh} Làm mới</button>
        </div>
      </div>

      <div className="stats-grid" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '12px', marginBottom: '20px' }}>
        <StatCard label={isDirector ? 'Chờ bạn duyệt' : 'Chờ Giám đốc duyệt'} value={counts.PENDING || 0} icon={Icons.clock} iconColor="amber"
          onClick={stat('PENDING')} active={statusFilter === 'PENDING'} />
        <StatCard label="Chờ ký phụ lục" value={counts.APPROVED || 0} icon={Icons.fileText} iconColor="blue"
          onClick={stat('APPROVED')} active={statusFilter === 'APPROVED'} />
        <StatCard label="Chờ ngày hiệu lực" value={counts.SIGNED || 0} icon={Icons.calendar} iconColor="blue"
          onClick={stat('SIGNED')} active={statusFilter === 'SIGNED'} />
        <StatCard label="Đã áp dụng" value={counts.APPLIED || 0} icon={Icons.checkCircle} iconColor="green"
          onClick={stat('APPLIED')} active={statusFilter === 'APPLIED'} />
      </div>

      <div className="card">
        <div className="card-header">
          <div style={{ display: 'flex', gap: '10px', alignItems: 'center', flex: 1, flexWrap: 'wrap' }}>
            <div className="search-box" style={{ flex: 1, minWidth: '240px' }}>
              <span className="search-icon">{Icons.search}</span>
              <input type="text" className="form-input" placeholder="Tìm tên NV, mã NV, số quyết định, số phụ lục..."
                value={search} onChange={(e) => setSearch(e.target.value)} />
            </div>
            <select className="form-select" value={statusFilter} style={{ width: 'auto', minWidth: '200px' }}
              onChange={(e) => setStatusFilter(e.target.value as '' | PromotionStatus)}>
              {FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
          </div>
        </div>

        {loading ? (
          <div className="card-body" style={{ textAlign: 'center', padding: '40px' }}>
            <div style={{ marginBottom: '12px' }}>{Icons.loader}</div>
            Đang tải danh sách đề xuất...
          </div>
        ) : visible.length === 0 ? (
          <div className="card-body" style={{ padding: '40px 16px', textAlign: 'center' }}>
            <EmptyState icon={Icons.trendingUp} title="Chưa có đề xuất nào"
              description={requests.length ? 'Không có đề xuất nào khớp bộ lọc.' : 'Lập đề xuất từ menu thao tác của nhân viên ở trang Quản lý nhân viên.'} />
          </div>
        ) : (
          <div className="table-container">
            <table className="data-table">
              <thead>
                <tr>
                  <th style={{ width: '70px' }}>MÃ</th>
                  <th>NHÂN SỰ</th>
                  <th style={{ width: '170px' }}>LOẠI</th>
                  <th>THAY ĐỔI</th>
                  <th style={{ width: '120px' }}>HIỆU LỰC</th>
                  <th style={{ width: '130px' }}>SỐ QĐ</th>
                  <th style={{ width: '190px', textAlign: 'center' }}>TRẠNG THÁI</th>
                  <th style={{ width: '80px', textAlign: 'center' }}>XEM</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((r) => (
                  <tr key={r.request_id} style={{ cursor: 'pointer' }} onClick={() => setSelected(r)}>
                    <td><span className="table-cell-mono" style={{ color: 'var(--brand-primary)', fontWeight: 600 }}>#{r.request_id}</span></td>
                    <td>
                      <div className="table-user-cell">
                        <div className="table-user-avatar">{getInitials(r.employee_name)}</div>
                        <div className="table-user-details">
                          <span className="table-user-name">{r.employee_name}</span>
                          <span className="table-user-sub">{r.employee_code}</span>
                        </div>
                      </div>
                    </td>
                    <td style={{ fontSize: '12.5px' }}>{PROMOTION_TYPE_LABELS[r.request_type]}</td>
                    <td style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>
                      {changeSummary(r).map((line) => <div key={line}>{line}</div>)}
                    </td>
                    <td style={{ fontSize: '12.5px' }}>
                      {r.appointment_date ? (
                        <>
                          <div>Nhận chức {formatDate(r.appointment_date)}</div>
                          <div>Lương từ {formatDate(r.effective_date)}</div>
                        </>
                      ) : formatDate(r.effective_date)}
                    </td>
                    <td style={{ fontSize: '12.5px' }}>{r.decision_number}</td>
                    <td style={{ textAlign: 'center' }}>
                      <span className={PROMOTION_STATUS_BADGE[r.status]}>{PROMOTION_STATUS_LABELS[r.status]}</span>
                    </td>
                    <td style={{ textAlign: 'center' }}>
                      <button type="button" className="btn btn-secondary btn-sm btn-icon" title="Xem chi tiết"
                        onClick={(e) => { e.stopPropagation(); setSelected(r) }}>{Icons.eye}</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <PromotionDetailDialog
        request={selected}
        user={user}
        onClose={() => {
          setSelected(null)
          if (searchParams.has('request')) {
            const next = new URLSearchParams(searchParams)
            next.delete('request')
            setSearchParams(next, { replace: true })
          }
        }}
        onChanged={fetchRequests}
      />
    </div>
  )
}

export default PromotionRequestsPage
