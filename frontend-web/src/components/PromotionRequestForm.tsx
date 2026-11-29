/**
 * Form đề xuất thăng chức / điều chuyển / giáng chức.
 * Chọn lần lượt: Phòng ban → Chức vụ (chỉ chức vụ thuộc phòng ban) → Cửa hàng (chỉ khi chức vụ khối cửa hàng)
 * → Lương & ngày hiệu lực → Quyết định. Khung bên phải tóm tắt thay đổi và cách duyệt.
 */
import { useEffect, useState } from 'react'
import { Icons } from './common/Icons'
import { DatePicker } from './common/DatePicker'
import { DepartmentPositionPicker, rangeLabel } from './DepartmentPositionPicker'
import { promotionApi } from '../services/promotionService'
import { formatCurrency, formatDate, getInitials } from '../utils/formatters'
import {
  PROMOTION_TYPE_LABELS,
  PROMOTION_STATUS_LABELS,
  classifyPromotion,
  monthValue,
  type PositionSalaryRange,
  type PromotionCreateResult,
  type PromotionDepartment,
  type PromotionEligibility,
} from '../types/promotion'
import type { Lookups } from '../types'
import './PromotionRequestForm.css'

export interface PromotionRequestFormProps {
  employee: { employee_id: number; full_name?: string | null; employee_code?: string | null; store_name?: string | null; position_name?: string | null }
  lookups: Lookups | null
  canAssignBoard: boolean
  onCancel: () => void
  onOpenRequest: (requestId: number) => void
  onSubmitted: (result: PromotionCreateResult) => void
}

const ATTACHMENT_ACCEPT = 'application/pdf,image/jpeg,image/png'
const MONTHS_AHEAD = 12

function lastEffectiveMonth(minDate: string) {
  const [year, month] = minDate.split('-').map(Number)
  const last = new Date(Date.UTC(year, month + MONTHS_AHEAD - 2, 1))
  return Number.isNaN(last.getTime()) ? undefined : last.toISOString().slice(0, 7)
}

export function PromotionRequestForm({ employee, lookups, canAssignBoard, onCancel, onOpenRequest, onSubmitted }: PromotionRequestFormProps) {
  const [info, setInfo] = useState<PromotionEligibility | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const [departmentId, setDepartmentId] = useState<number | ''>('')
  const [positionId, setPositionId] = useState<number | ''>('')
  const [storeId, setStoreId] = useState<number | ''>('')
  const [salary, setSalary] = useState('')
  const [salaryNote, setSalaryNote] = useState('')
  const [month, setMonth] = useState('')
  const [appointmentDate, setAppointmentDate] = useState('')
  const [decisionNumber, setDecisionNumber] = useState('')
  const [reason, setReason] = useState('')
  const [file, setFile] = useState<File | null>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setLoadError('')
    promotionApi.eligibility(employee.employee_id)
      .then((data) => {
        if (cancelled) return
        setInfo(data)
        setDepartmentId(data.department_id ?? '')
        setPositionId(data.position_id ?? '')
        setStoreId(data.store_id ?? '')
        setSalary(data.current_basic_salary != null ? String(Math.round(Number(data.current_basic_salary))) : '')
        setMonth(monthValue(data.min_effective_date))
        setAppointmentDate(data.min_appointment_date)
      })
      .catch((err: any) => !cancelled && setLoadError(err?.message || 'Không tải được điều kiện đề xuất'))
      .finally(() => !cancelled && setLoading(false))
    return () => { cancelled = true }
  }, [employee.employee_id])

  const currentSalary = Number(info?.current_basic_salary ?? 0)
  const transferOnly = info ? !info.can_change_position : false
  const selectedPosition = info?.positions.find((p) => p.position_id === positionId)
  const isStoreRole = Boolean(selectedPosition?.is_store_role)
  const newSalary = salary === '' ? NaN : Number(salary)

  const chooseDepartment = (d: PromotionDepartment) => {
    if (!info) return
    setDepartmentId(d.department_id)
    const keep = positionId !== '' && (d.position_ids.includes(Number(positionId))
      || (d.department_id === info.department_id && positionId === info.position_id))
    if (!keep) {
      setPositionId('')
      setStoreId(info.store_id ?? '')
      setSalary(String(Math.round(currentSalary)))
      setSalaryNote('')
    }
  }

  const choosePosition = (p: PositionSalaryRange) => {
    if (!info) return
    setPositionId(p.position_id)
    setStoreId(p.is_store_role ? (storeId === '' ? (info.store_id ?? '') : storeId) : '')
    if (p.position_id === info.position_id) {
      setSalary(String(Math.round(currentSalary)))
      setSalaryNote('')
      return
    }
    const low = p.base_salary_min != null ? Number(p.base_salary_min) : null
    const high = p.base_salary_max != null ? Number(p.base_salary_max) : null
    if (low != null && currentSalary < low) {
      setSalary(String(Math.round(low)))
      setSalaryNote(`Lương hiện tại thấp hơn khung của chức vụ mới, đã đặt về mức tối thiểu ${formatCurrency(low)}.`)
    } else if (high != null && currentSalary > high) {
      setSalary(String(Math.round(high)))
      setSalaryNote(`Lương hiện tại cao hơn khung của chức vụ mới, đã đặt về mức tối đa ${formatCurrency(high)}.`)
    } else {
      setSalary(String(Math.round(currentSalary)))
      setSalaryNote('')
    }
  }

  const requestType = info && positionId !== '' && Number.isFinite(newSalary)
    ? classifyPromotion(info.position_id, Number(positionId), currentSalary, newSalary)
    : null
  const effectiveStoreId = isStoreRole ? storeId : ''
  const unchanged = info != null && departmentId === (info.department_id ?? '') && positionId === (info.position_id ?? '')
    && effectiveStoreId === (info.store_id ?? '') && newSalary === currentSalary
  const needsAttachment = requestType === 'DEMOTION'
  const autoApproved = requestType === 'TRANSFER' || canAssignBoard
  const hasAppointment = !transferOnly && (requestType === 'PROMOTION' || unchanged || requestType === null)
  const hasTransferDate = !hasAppointment && (transferOnly || requestType === 'TRANSFER')
  const effectiveDate = hasAppointment
    ? appointmentDate && new Date(Date.UTC(Number(appointmentDate.slice(0, 4)), Number(appointmentDate.slice(5, 7)), 1)).toISOString().slice(0, 10)
    : hasTransferDate ? appointmentDate : month && `${month}-01`

  const problem = ((): string => {
    if (!info) return 'Chưa tải được điều kiện đề xuất'
    if (departmentId === '') return 'Chọn phòng ban'
    if (positionId === '') return 'Chọn chức vụ thuộc phòng ban'
    if (isStoreRole && storeId === '') return 'Chọn cửa hàng cho chức vụ khối cửa hàng'
    if (!Number.isFinite(newSalary) || newSalary < 0) return 'Nhập lương cơ bản hợp lệ'
    if (unchanged) return 'Chưa có thay đổi nào so với hiện tại'
    if (hasAppointment && (!appointmentDate || appointmentDate < info.min_appointment_date)) return 'Chọn ngày nhận chức'
    if (!effectiveDate || effectiveDate < (hasTransferDate ? info.min_appointment_date : info.min_effective_date)) return 'Chọn ngày hiệu lực hợp lệ'
    if (requestType && requestType !== 'TRANSFER' && selectedPosition) {
      const { base_salary_min: low, base_salary_max: high } = selectedPosition
      if ((low != null && newSalary < low) || (high != null && newSalary > high)) {
        return `Lương phải nằm trong khung ${rangeLabel(selectedPosition)}`
      }
    }
    if (!decisionNumber.trim()) return 'Nhập số quyết định'
    if (!reason.trim()) return 'Nhập lý do'
    if (needsAttachment && !file) return 'Đính kèm biên bản đồng ý của nhân viên'
    return ''
  })()

  const handleSubmit = async () => {
    if (problem) { setError(problem); return }
    setSubmitting(true)
    setError('')
    try {
      let attachmentUrl: string | undefined
      if (file) attachmentUrl = (await promotionApi.uploadAttachment(file)).file_url
      const result = await promotionApi.create({
        employee_id: employee.employee_id,
        new_position_id: Number(positionId),
        new_department_id: Number(departmentId),
        new_store_id: isStoreRole ? Number(storeId) : undefined,
        new_basic_salary: newSalary,
        ...(hasAppointment ? { appointment_date: appointmentDate }
          : hasTransferDate ? { transfer_date: effectiveDate } : { effective_date: effectiveDate }),
        decision_number: decisionNumber.trim(),
        reason: reason.trim(),
        attachment_url: attachmentUrl,
      })
      onSubmitted(result)
    } catch (err: any) {
      setError(err?.message || 'Không thể gửi đề xuất')
    } finally {
      setSubmitting(false)
    }
  }

  if (loading) {
    return (
      <div className="modal-body" style={{ textAlign: 'center', padding: '40px' }}>
        <div style={{ marginBottom: '12px' }}>{Icons.loader}</div>
        Đang kiểm tra điều kiện đề xuất...
      </div>
    )
  }
  if (loadError || !info) {
    return (
      <div className="modal-body">
        <div className="alert alert-error">{loadError || 'Không tải được dữ liệu'}</div>
        <div className="modal-footer"><button className="btn btn-secondary" onClick={onCancel}>Đóng</button></div>
      </div>
    )
  }

  if (info.open_request) {
    const { request_id: requestId, status, payroll_effective_date: payrollDate } = info.open_request
    return (
      <div className="modal-body pr-form">
        <div className="pr-note">
          <strong>{payrollDate ? 'Chờ áp dụng lương mới' : `Đề xuất #${requestId} đang xử lý`}</strong>
          <div>{payrollDate
            ? `Lương theo đề xuất #${requestId} có hiệu lực từ ${formatDate(payrollDate)}. Có thể lập đề xuất mới từ ngày này.`
            : PROMOTION_STATUS_LABELS[status]}</div>
        </div>
        <div className="pr-footer">
          <button type="button" className="btn btn-secondary" onClick={onCancel}>Đóng</button>
          <button type="button" className="btn btn-primary" onClick={() => onOpenRequest(requestId)}>Xem đề xuất #{requestId}</button>
        </div>
      </div>
    )
  }

  const blocked = !info.can_transfer
  const storeName = (id: number | '' | null | undefined) => lookups?.stores?.find((s) => s.store_id === id)?.store_name || ''
  const departmentName = (id: number | '' | null | undefined) => info.departments.find((d) => d.department_id === id)?.department_name || ''
  const delta = Number.isFinite(newSalary) ? newSalary - currentSalary : 0
  const deltaPct = currentSalary > 0 ? (delta / currentSalary) * 100 : 0

  const diffRow = (label: string, before: string, after: string) => (
    <div className="pr-diff-row">
      <span className="pr-diff-label">{label}</span>
      {before === after
        ? <span className="pr-diff-same">{after || '--'} <small>(giữ nguyên)</small></span>
        : <span><span className="pr-diff-from">{before || '--'}</span><span className="pr-diff-arrow">→</span><span className="pr-diff-to">{after || '--'}</span></span>}
    </div>
  )
  const check = (ok: boolean, text: string) => (
    <div className={`pr-check${ok ? ' ok' : ''}`}>{ok ? Icons.checkCircle : Icons.minusCircle}<span>{text}</span></div>
  )

  return (
    <div className="modal-body pr-form">
      <div className="pr-layout">
        <div className="pr-main">
          <div className="pr-employee">
            <div className="pr-avatar">{getInitials(info.full_name)}</div>
            <div>
              <div className="pr-employee-name">{info.full_name} <span style={{ color: 'var(--text-tertiary)', fontWeight: 400 }}>({info.employee_code})</span></div>
              <div className="pr-employee-sub">
                <span>{departmentName(info.department_id) || '--'}</span>
                <span>{info.position_name || employee.position_name || '--'}</span>
                <span>{employee.store_name || 'Không gắn cửa hàng'}</span>
                {info.contract && <span>HĐ {info.contract.contract_number}{info.contract.end_date ? ` · đến ${formatDate(info.contract.end_date)}` : ' · vô thời hạn'}</span>}
              </div>
            </div>
          </div>

          {info.blockers.length > 0 && (
            <div className="alert alert-error" style={{ margin: 0 }}>
              <strong>Chưa thể lập đề xuất:</strong>
              <ul style={{ margin: '6px 0 0 18px' }}>{info.blockers.map((b) => <li key={b}>{b}</li>)}</ul>
            </div>
          )}
          {info.can_transfer && transferOnly && (
            <div className="pr-note">{info.position_blockers.join('. ') || 'Chỉ được điều chuyển, giữ nguyên chức vụ và lương.'}</div>
          )}

          <DepartmentPositionPicker
            departments={info.departments} positions={info.positions}
            departmentId={departmentId} positionId={positionId}
            currentDepartmentId={info.department_id} currentPositionId={info.position_id}
            lockPosition={transferOnly} disabled={blocked || submitting}
            onDepartmentChange={chooseDepartment} onPositionChange={choosePosition}
          />

          <div className="pr-step" data-disabled={blocked || positionId === ''} data-done={positionId !== '' && (!isStoreRole || storeId !== '')}>
            <div className="pr-step-title"><span className="pr-step-no">3</span>Cửa hàng</div>
            {positionId === '' ? (
              <div className="pr-empty">Chọn chức vụ trước: chức vụ khối cửa hàng cần chọn cửa hàng, khối văn phòng thì không.</div>
            ) : isStoreRole ? (
                <select className="form-select" value={storeId} disabled={blocked || submitting}
                  onChange={(e) => setStoreId(e.target.value ? Number(e.target.value) : '')}>
                  <option value="">-- Chọn cửa hàng --</option>
                  {lookups?.stores?.map((s) => (
                    <option key={s.store_id} value={s.store_id}>{s.store_name}{s.store_id === info.store_id ? ' (hiện tại)' : ''}</option>
                  ))}
                </select>
            ) : (
              <div className="pr-note info">Chức vụ khối văn phòng không gắn với cửa hàng nào{info.store_id ? '; nhân viên sẽ rời cửa hàng hiện tại' : ''}.</div>
            )}
          </div>

          <div className="pr-step" data-disabled={blocked || positionId === ''}>
            <div className="pr-step-title"><span className="pr-step-no">4</span>{hasTransferDate ? 'Hiệu lực điều chuyển' : 'Lương và hiệu lực'}</div>
            <div className="pr-grid2">
              {!hasTransferDate && <div className="form-group" style={{ margin: 0 }}>
                <label className="form-label">Lương cơ bản mới (VNĐ)</label>
                <input type="number" className="form-input" min={0} step={100000} value={salary}
                  disabled={blocked || transferOnly || positionId === '' || submitting}
                  onChange={(e) => { setSalary(e.target.value); setSalaryNote('') }} />
                {Number.isFinite(newSalary) && <small className="pr-field-hint">= {formatCurrency(newSalary)}</small>}
                {rangeLabel(selectedPosition) && <small className="pr-field-hint">Khung lương chức vụ: {rangeLabel(selectedPosition)}</small>}
                {Number.isFinite(newSalary) && delta !== 0 && (
                  <span className={`pr-delta ${delta > 0 ? 'up' : 'down'}`}>
                    {delta > 0 ? Icons.trendingUp : Icons.trendingDown}
                    {delta > 0 ? '+' : ''}{formatCurrency(delta)} ({deltaPct > 0 ? '+' : ''}{deltaPct.toFixed(1)}%)
                  </span>
                )}
              </div>}
              <div className="form-group" style={{ margin: 0 }}>
                {hasAppointment ? (
                  <>
                    <DatePicker label="Ngày hiệu lực thăng chức" value={appointmentDate} min={info.min_appointment_date}
                      disabled={blocked || submitting} onChange={setAppointmentDate} />
                    <small className="pr-field-hint" aria-live="polite">
                      {effectiveDate && `Lương theo chức vụ mới từ ${formatDate(effectiveDate)}.`}
                    </small>
                  </>
                ) : hasTransferDate ? (
                  <DatePicker label="Ngày hiệu lực điều chuyển" value={appointmentDate} min={info.min_appointment_date}
                    disabled={blocked || submitting} onChange={setAppointmentDate} />
                ) : (
                  <DatePicker label="Tháng hiệu lực (từ ngày 01)" precision="month" value={month}
                    min={info.min_effective_date.slice(0, 7)} max={lastEffectiveMonth(info.min_effective_date)}
                    disabled={blocked || submitting} onChange={setMonth} />
                )}
              </div>
            </div>
            {!hasTransferDate && salaryNote && <div className="pr-note info">{salaryNote}</div>}
          </div>

          <div className="pr-step" data-disabled={blocked}>
            <div className="pr-step-title"><span className="pr-step-no">5</span>Quyết định</div>
            <div className="pr-grid2">
              <div className="form-group" style={{ margin: 0 }}>
                <label className="form-label">Số quyết định <span style={{ color: 'red' }}>*</span></label>
                <input type="text" className="form-input" maxLength={50} value={decisionNumber} disabled={blocked || submitting}
                  placeholder="VD: QĐ-NS-2026-015" onChange={(e) => setDecisionNumber(e.target.value)} />
                <small className="pr-field-hint">Không trùng quyết định đã dùng.</small>
              </div>
              <div className="form-group" style={{ margin: 0 }}>
                <label className="form-label">
                  Tệp đính kèm {needsAttachment ? <span style={{ color: 'red' }}>* biên bản đồng ý</span> : '(tuỳ chọn)'}
                </label>
                <input type="file" className="form-input" accept={ATTACHMENT_ACCEPT} disabled={blocked || submitting}
                  onChange={(e) => setFile(e.target.files?.[0] || null)} />
              </div>
            </div>
            <div className="form-group" style={{ margin: 0 }}>
              <label className="form-label">Lý do <span style={{ color: 'red' }}>*</span></label>
              <textarea className="form-input" style={{ minHeight: '64px', resize: 'vertical' }} maxLength={255} value={reason}
                disabled={blocked || submitting} placeholder="VD: Hoàn thành vượt KPI 3 quý liên tiếp"
                onChange={(e) => setReason(e.target.value)} />
            </div>
          </div>
        </div>

        <aside className="pr-side">
          <div className="pr-side-sticky">
            <div className="pr-summary">
              <div className="pr-summary-head">
                <div className="pr-summary-title">Tóm tắt đề xuất</div>
                {requestType && !unchanged ? (
                  <>
                    <div className={`pr-type ${requestType}`}>
                      {requestType === 'DEMOTION' ? Icons.trendingDown : requestType === 'PROMOTION' ? Icons.trendingUp : Icons.refresh}
                      {PROMOTION_TYPE_LABELS[requestType]}
                    </div>
                    <div className="pr-route">
                      {autoApproved
                        ? 'Được duyệt ngay khi gửi, hệ thống lập phụ lục hợp đồng để ký.'
                        : 'Gửi Giám đốc duyệt, sau đó lập phụ lục hợp đồng để ký.'}
                    </div>
                  </>
                ) : (
                  <div className="pr-route">Chọn phòng ban, chức vụ để xem tóm tắt thay đổi.</div>
                )}
              </div>
              <div className="pr-diff">
                {diffRow('Phòng ban', departmentName(info.department_id), departmentName(departmentId))}
                {diffRow('Chức vụ', info.position_name || '', selectedPosition?.position_name || '')}
                {diffRow('Cửa hàng', storeName(info.store_id) || 'Không có', positionId === '' ? '' : (isStoreRole ? storeName(storeId) : 'Không có'))}
                {diffRow('Lương', formatCurrency(currentSalary), Number.isFinite(newSalary) ? formatCurrency(newSalary) : '')}
                {hasAppointment && (
                  <div className="pr-diff-row">
                    <span className="pr-diff-label">Nhận chức và đổi quyền</span>
                    <span className="pr-diff-to">{formatDate(appointmentDate)}</span>
                  </div>
                )}
                <div className="pr-diff-row">
                  <span className="pr-diff-label">{hasAppointment ? 'Áp dụng lương mới' : 'Hiệu lực'}</span>
                  <span className="pr-diff-to">{effectiveDate ? formatDate(effectiveDate) : '--'}</span>
                </div>
              </div>
              <div className="pr-checklist">
                {check(departmentId !== '', 'Phòng ban')}
                {check(positionId !== '', 'Chức vụ thuộc phòng ban')}
                {check(positionId !== '' && (!isStoreRole || storeId !== ''), isStoreRole ? 'Cửa hàng' : 'Không cần cửa hàng')}
                {check(decisionNumber.trim() !== '', 'Số quyết định')}
                {check(reason.trim() !== '', 'Lý do')}
                {needsAttachment && check(Boolean(file), 'Biên bản đồng ý của nhân viên')}
              </div>
            </div>
          </div>
        </aside>
      </div>

      <div className="pr-footer">
        {error ? <span className="pr-footer-msg">{error}</span>
          : problem && !blocked ? <span className="pr-footer-msg" style={{ color: 'var(--text-tertiary)' }}>Cần: {problem}</span> : null}
        <button className="btn btn-secondary" onClick={onCancel} disabled={submitting}>Hủy bỏ</button>
        <button className="btn btn-primary" onClick={handleSubmit} disabled={blocked || submitting || Boolean(problem)}>
          {submitting ? 'Đang gửi...' : autoApproved ? 'Gửi và lập phụ lục' : 'Gửi Giám đốc duyệt'}
        </button>
      </div>
    </div>
  )
}

export default PromotionRequestForm
