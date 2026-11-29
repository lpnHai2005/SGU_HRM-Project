/**
 * Chi tiết đề xuất thăng chức / điều chuyển + thao tác theo vai trò:
 * Giám đốc duyệt / từ chối; HR huỷ, in phụ lục, tải bản đã ký và kích hoạt phụ lục.
 */
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Icons } from './common/Icons'
import { promotionApi } from '../services/promotionService'
import { formatCurrency, formatDate, formatDateTime } from '../utils/formatters'
import {
  AMENDMENT_STATUS_BADGE,
  AMENDMENT_STATUS_LABELS,
  PROMOTION_STATUS_BADGE,
  PROMOTION_STATUS_LABELS,
  PROMOTION_TYPE_LABELS,
  type PromotionRequest,
} from '../types/promotion'

export interface PromotionDetailDialogProps {
  request: PromotionRequest | null
  user: { user_id?: number; roles?: string[] } | null
  onClose: () => void
  onChanged: () => void
}

type Mode = null | 'reject' | 'cancel'

export function PromotionDetailDialog({ request, user, onClose, onChanged }: PromotionDetailDialogProps) {
  const [detail, setDetail] = useState<PromotionRequest | null>(request)
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState<Mode>(null)
  const [note, setNote] = useState('')
  const [signedFile, setSignedFile] = useState<File | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    setDetail(request)
    setMode(null)
    setNote('')
    setSignedFile(null)
  }, [request])

  if (!detail) return null

  const roles = user?.roles || []
  const isDirector = roles.includes('DIRECTOR')
  const canManage = isDirector || roles.includes('HR_MANAGER')
  const isOwner = user?.user_id != null && detail.requested_by === user.user_id
  const canApprove = isDirector && detail.status === 'PENDING'
  const canCancel = (isDirector || isOwner) && ['PENDING', 'APPROVED'].includes(detail.status)
  const draftAmendment = detail.amendment_id != null && detail.amendment_status === 'DRAFT'

  const run = async (action: () => Promise<unknown>, success: string) => {
    setBusy(true)
    try {
      await action()
      toast.success(success)
      setMode(null)
      setNote('')
      setSignedFile(null)
      if (fileInput.current) fileInput.current.value = ''
      setDetail(await promotionApi.get(detail.request_id))
      onChanged()
    } catch (err: any) {
      toast.error(err?.message || 'Thao tác không thành công')
    } finally {
      setBusy(false)
    }
  }

  const row = (label: string, before: string | null | undefined, after: string | null | undefined) => {
    const changed = (before || '') !== (after || '')
    return (
      <tr>
        <td style={{ color: 'var(--text-secondary)' }}>{label}</td>
        <td>{before || '--'}</td>
        <td style={{ fontWeight: changed ? 600 : 400, color: changed ? 'var(--brand-primary)' : 'var(--text-secondary)' }}>{after || '--'}</td>
      </tr>
    )
  }

  return (
    <div className="modal-overlay" onClick={(e) => !busy && e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ maxWidth: '760px' }}>
        <div className="modal-header">
          <h3 className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span className="modal-title-icon">{Icons.trendingUp}</span>
            <span>Đề xuất #{detail.request_id} · {detail.employee_name}</span>
          </h3>
          <button type="button" className="modal-close" onClick={onClose} disabled={busy} title="Đóng">{Icons.x}</button>
        </div>

        <div className="modal-body" style={{ padding: '20px' }}>
          <div style={{ display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap', marginBottom: '14px' }}>
            <span className={PROMOTION_STATUS_BADGE[detail.status]}>{PROMOTION_STATUS_LABELS[detail.status]}</span>
            <strong>{PROMOTION_TYPE_LABELS[detail.request_type]}</strong>
            <span style={{ color: 'var(--text-secondary)', fontSize: '13px' }}>
              {detail.appointment_date
                ? `Nhận chức và đổi quyền ${formatDate(detail.appointment_date)} · Lương mới từ ${formatDate(detail.effective_date)}`
                : `Hiệu lực từ ${formatDate(detail.effective_date)}`}
              {' · '}QĐ {detail.decision_number} · HĐ {detail.contract_number}
            </span>
          </div>

          <table className="data-table" style={{ fontSize: '13px', marginBottom: '14px' }}>
            <thead><tr><th></th><th>Hiện tại</th><th>Đề xuất</th></tr></thead>
            <tbody>
              {row('Chức vụ', detail.old_position_name, detail.new_position_name)}
              {row('Phòng ban', detail.old_department_name, detail.new_department_name)}
              {row('Cửa hàng', detail.old_store_name, detail.new_store_name)}
              {row('Lương cơ bản', detail.old_basic_salary != null ? formatCurrency(Number(detail.old_basic_salary)) : '', formatCurrency(Number(detail.new_basic_salary)))}
            </tbody>
          </table>

          <div style={{ fontSize: '13px', lineHeight: 1.7, marginBottom: '14px' }}>
            <div><strong>Lý do:</strong> {detail.reason}</div>
            <div><strong>Người lập:</strong> {detail.requested_by_name || '--'} · {formatDateTime(detail.requested_at)}</div>
            {detail.reviewed_at && (
              <div><strong>{detail.status === 'REJECTED' ? 'Người từ chối' : 'Người duyệt'}:</strong> {detail.reviewed_by_name || '--'} · {formatDateTime(detail.reviewed_at)}</div>
            )}
            {detail.rejection_reason && <div style={{ color: 'var(--status-error)' }}><strong>Lý do từ chối:</strong> {detail.rejection_reason}</div>}
            {detail.cancel_reason && <div style={{ color: 'var(--text-secondary)' }}><strong>Lý do huỷ:</strong> {detail.cancel_reason}</div>}
            {detail.applied_at && <div style={{ color: 'var(--status-success)' }}><strong>Đã áp dụng vào hồ sơ:</strong> {formatDateTime(detail.applied_at)}</div>}
            {detail.attachment_url && (
              <div>
                <a href={detail.attachment_url} target="_blank" rel="noopener noreferrer">{Icons.paperclip} Xem tệp đính kèm</a>
              </div>
            )}
          </div>

          {detail.amendment_id != null && (
            <div style={{ border: '1px solid var(--border-default)', borderRadius: 'var(--radius-md)', padding: '12px 14px', background: 'var(--surface-subtle)', marginBottom: '14px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '8px', flexWrap: 'wrap' }}>
                <strong>Phụ lục hợp đồng {detail.amendment_number}</strong>
                {detail.amendment_status && <span className={AMENDMENT_STATUS_BADGE[detail.amendment_status]}>{AMENDMENT_STATUS_LABELS[detail.amendment_status]}</span>}
              </div>
              <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
                <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                  onClick={() => promotionApi.openAmendmentPdf(detail.amendment_id!).catch((e: any) => toast.error(e?.message || 'Không mở được phụ lục'))}>
                  {Icons.printer} Xem / In phụ lục
                </button>
                {detail.amendment_file_url && (
                  <a className="btn btn-secondary btn-sm" href={detail.amendment_file_url} target="_blank" rel="noopener noreferrer">
                    {Icons.fileText} Bản đã ký
                  </a>
                )}
              </div>
              {canManage && draftAmendment && (
                <div style={{ marginTop: '10px', display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
                  <input ref={fileInput} type="file" accept="application/pdf" className="form-input" style={{ maxWidth: '280px' }}
                    onChange={(e) => setSignedFile(e.target.files?.[0] || null)} />
                  <button type="button" className="btn btn-secondary btn-sm" disabled={busy || !signedFile}
                    onClick={() => run(() => promotionApi.uploadSignedAmendment(detail.amendment_id!, signedFile!), 'Đã tải bản phụ lục đã ký')}>
                    {Icons.upload} Tải bản đã ký (PDF)
                  </button>
                  <button type="button" className="btn btn-primary btn-sm" disabled={busy || !detail.amendment_file_url}
                    title={detail.amendment_file_url ? '' : 'Cần tải bản đã ký trước'}
                    onClick={() => run(() => promotionApi.activateAmendment(detail.amendment_id!), 'Đã kích hoạt phụ lục')}>
                    {Icons.check} Kích hoạt phụ lục
                  </button>
                </div>
              )}
              {draftAmendment && (
                <small style={{ display: 'block', marginTop: '8px', color: 'var(--text-tertiary)' }}>
                  In phụ lục, hai bên ký, tải bản scan lên rồi kích hoạt. {detail.request_type === 'PROMOTION'
                    ? `Hạn kích hoạt là hết ngày ${formatDate(detail.appointment_date || detail.effective_date)}. Đề xuất sẽ tự hủy nếu quá hạn.`
                    : 'Có thể kích hoạt đến hết tháng hiệu lực. Hệ thống tự cập nhật hồ sơ khi đến hạn.'}
                </small>
              )}
            </div>
          )}

          {mode && (
            <div className="form-group">
              <label className="form-label">
                {mode === 'reject' ? <>Lý do từ chối <span style={{ color: 'red' }}>*</span></> : 'Lý do huỷ (tuỳ chọn)'}
              </label>
              <textarea className="form-input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
          )}
        </div>

        <div className="modal-footer" style={{ display: 'flex', gap: '8px', justifyContent: 'flex-end', padding: '16px 20px', flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={busy}>Đóng</button>
          {canCancel && mode !== 'cancel' && mode !== 'reject' && (
            <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => setMode('cancel')}>Huỷ đề xuất</button>
          )}
          {canApprove && mode !== 'reject' && mode !== 'cancel' && (
            <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => setMode('reject')}>Từ chối</button>
          )}
          {canApprove && !mode && (
            <button type="button" className="btn btn-primary" disabled={busy}
              onClick={() => run(() => promotionApi.approve(detail.request_id), 'Đã duyệt, hệ thống đã lập phụ lục hợp đồng')}>
              {Icons.check} Duyệt đề xuất
            </button>
          )}
          {mode === 'reject' && (
            <button type="button" className="btn btn-primary" disabled={busy || !note.trim()}
              onClick={() => run(() => promotionApi.reject(detail.request_id, note.trim()), 'Đã từ chối đề xuất')}>
              Xác nhận từ chối
            </button>
          )}
          {mode === 'cancel' && (
            <button type="button" className="btn btn-primary" disabled={busy}
              onClick={() => run(() => promotionApi.cancel(detail.request_id, note.trim()), 'Đã huỷ đề xuất')}>
              Xác nhận huỷ
            </button>
          )}
          {mode && <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => { setMode(null); setNote('') }}>Quay lại</button>}
        </div>
      </div>
    </div>
  )
}

export default PromotionDetailDialog
