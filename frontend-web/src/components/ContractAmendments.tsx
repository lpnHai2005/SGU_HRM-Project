/**
 * Danh sách phụ lục của một hợp đồng (chức vụ / phòng ban / cửa hàng / lương thay đổi sau khi ký).
 * Hợp đồng đã kích hoạt là bất biến nên mọi thay đổi hiển thị ở đây.
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { Icons } from './common/Icons'
import { promotionApi } from '../services/promotionService'
import { formatCurrency, formatDate } from '../utils/formatters'
import {
  AMENDMENT_STATUS_BADGE,
  AMENDMENT_STATUS_LABELS,
  PROMOTION_TYPE_LABELS,
  type ContractAmendment,
} from '../types/promotion'

export interface ContractAmendmentsProps {
  contractId: number
  canSeeSalary?: boolean
  canViewPromotionRequests?: boolean
  appliedOnly?: boolean
}

export function ContractAmendments({
  contractId, canSeeSalary = false, canViewPromotionRequests = false, appliedOnly = false,
}: ContractAmendmentsProps) {
  const [items, setItems] = useState<ContractAmendment[] | 'error' | null>(null)

  useEffect(() => {
    let cancelled = false
    promotionApi.amendments(contractId, appliedOnly)
      .then((rows) => !cancelled && setItems(rows.filter((a) => a.status !== 'CANCELLED')))
      .catch(() => !cancelled && setItems('error'))
    return () => { cancelled = true }
  }, [contractId, appliedOnly])

  if (items === 'error') {
    return appliedOnly ? <p role="alert">Không tải được phụ lục hợp đồng. Thử tải lại trang.</p> : null
  }
  if (!items?.length) {
    return appliedOnly ? (
      <p role="status" style={{ color: 'var(--text-secondary)' }}>
        {items ? 'Hợp đồng này chưa có phụ lục đã áp dụng.' : 'Đang tải phụ lục hợp đồng…'}
      </p>
    ) : null
  }

  return (
    <div style={appliedOnly ? undefined : { marginTop: '10px', paddingTop: '10px', borderTop: '1px dashed var(--border-default)' }}>
      {!appliedOnly && (
        <div style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: '6px' }}>
          PHỤ LỤC HỢP ĐỒNG ({items.length})
        </div>
      )}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
        {items.map((a) => {
          const changes = [
            a.position_name && `Chức vụ → ${a.position_name}`,
            a.department_name && `Phòng ban → ${a.department_name}`,
            a.store_name && `Cửa hàng → ${a.store_name}`,
            canSeeSalary && a.basic_salary != null && `Lương → ${formatCurrency(Number(a.basic_salary))}`,
            appliedOnly && canSeeSalary && a.insurance_salary != null
              && `Lương đóng bảo hiểm → ${formatCurrency(Number(a.insurance_salary))}`,
          ].filter(Boolean) as string[]
          return (
            <div key={a.amendment_id} style={{ fontSize: '12px', display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
              <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600 }}>{a.amendment_number}</span>
              {!appliedOnly && (
                <span className={AMENDMENT_STATUS_BADGE[a.status]}>{AMENDMENT_STATUS_LABELS[a.status]}</span>
              )}
              <span style={{ color: 'var(--text-secondary)' }}>
                {a.request_type ? `${PROMOTION_TYPE_LABELS[a.request_type]} · ` : ''}hiệu lực {formatDate(a.effective_date)}
                {changes.length ? ` · ${changes.join(' · ')}` : ''}
              </span>
              {(!appliedOnly || !a.file_url) && (
                <button type="button" className="btn btn-secondary btn-sm" style={{ padding: '2px 8px' }}
                  aria-label={`Xem PDF phụ lục ${a.amendment_number}`}
                  onClick={() => promotionApi.openAmendmentPdf(a.amendment_id).catch((e: any) => toast.error(e?.message || 'Không mở được phụ lục'))}>
                  {Icons.printer} PDF
                </button>
              )}
              {a.file_url && (
                <a className="btn btn-secondary btn-sm" style={appliedOnly ? undefined : { padding: '2px 8px' }}
                  aria-label={`Xem bản đã ký của phụ lục ${a.amendment_number}`}
                  href={a.file_url} target="_blank" rel="noopener noreferrer">
                  {Icons.fileText} {appliedOnly ? 'Xem bản đã ký' : 'Bản ký'}
                </a>
              )}
              {canViewPromotionRequests && a.promotion_request_id != null && (
                <Link className="btn btn-secondary btn-sm" style={{ padding: '2px 8px' }}
                  aria-label={`Xem đề xuất của phụ lục ${a.amendment_number}`}
                  to={`/promotions?request=${a.promotion_request_id}`}>
                  {Icons.trendingUp} Xem đề xuất
                </Link>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default ContractAmendments
