import { useState, useRef, type DragEvent, type ChangeEvent } from 'react'
import { Icons } from '../components/common/Icons'
import { payrollApi } from '../services/api'
import type { PayrollImportPreviewResponse } from '../types'
import { formatCurrency } from '../utils/formatters'
import { toast } from 'sonner'
import './PayrollImportDialog.css'

interface PayrollImportDialogProps {
  period: string
  onClose: () => void
  onSuccess: () => Promise<void> | void
}

function getSourceLabel(sourceType?: string): { text: string; bg: string; color: string } {
  if (sourceType === 'PAYROLL_EXPORT') {
    return { text: 'File Xuất bảng lương (đồng bộ 1-1)', bg: 'rgba(37, 99, 235, 0.12)', color: '#1d4ed8' }
  }
  if (sourceType === 'PAYROLL_EXPORT_LEGACY') {
    return { text: 'File Xuất bảng lương (định dạng cũ)', bg: 'rgba(217, 119, 6, 0.14)', color: '#b45309' }
  }
  return { text: 'File Mẫu nhập công & bổ sung', bg: 'rgba(15, 118, 110, 0.12)', color: '#0f766e' }
}

export function PayrollImportDialog({ period, onClose, onSuccess }: PayrollImportDialogProps) {
  const [file, setFile] = useState<File | null>(null)
  const [previewData, setPreviewData] = useState<PayrollImportPreviewResponse | null>(null)
  const [loadingPreview, setLoadingPreview] = useState(false)
  const [loadingConfirm, setLoadingConfirm] = useState(false)
  const [downloadingTemplate, setDownloadingTemplate] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [isStaleStamp, setIsStaleStamp] = useState(false)
  const [isDragging, setIsDragging] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const handleDownloadTemplate = async () => {
    try {
      setDownloadingTemplate(true)
      const blob = await payrollApi.downloadImportTemplate(period)
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `Mau_Nhap_Luong_TechZone_${period}.xlsx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      window.URL.revokeObjectURL(url)
      toast.success(`Đã tải file mẫu kỳ ${period} thành công!`)
      if (isStaleStamp) {
        setIsStaleStamp(false)
        setErrorMessage(null)
      }
    } catch (err: any) {
      toast.error(`Không thể tải file mẫu: ${err.message || 'Lỗi server'}`)
    } finally {
      setDownloadingTemplate(false)
    }
  }

  const handleFileProcess = async (selectedFile: File) => {
    setErrorMessage(null)
    setIsStaleStamp(false)

    if (!selectedFile.name.toLowerCase().endsWith('.xlsx')) {
      setErrorMessage('Chỉ chấp nhận file định dạng Excel .xlsx')
      return
    }

    if (selectedFile.size > 10 * 1024 * 1024) {
      setErrorMessage('Dung lượng file vượt quá giới hạn cho phép (tối đa 10 MB)')
      return
    }

    setFile(selectedFile)
    setLoadingPreview(true)
    setPreviewData(null)

    try {
      const data = await payrollApi.previewImport(period, selectedFile)
      setPreviewData(data)
    } catch (err: any) {
      const msg = err.message || 'Không thể xem trước dữ liệu import.'
      setErrorMessage(msg)
      if (err.status === 409 || msg.includes('mốc dữ liệu') || msg.includes('thay đổi sau khi')) {
        setIsStaleStamp(true)
      }
    } finally {
      setLoadingPreview(false)
    }
  }

  const handleDragOver = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setIsDragging(true)
  }

  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setIsDragging(false)
  }

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setIsDragging(false)
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      void handleFileProcess(e.dataTransfer.files[0])
    }
  }

  const handleFileInputChange = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      void handleFileProcess(e.target.files[0])
    }
    // Reset input value so selecting the same edited file again still triggers onChange
    e.target.value = ''
  }

  const handleConfirm = async () => {
    if (!previewData || !file) return

    setLoadingConfirm(true)
    setErrorMessage(null)

    try {
      const confirmRecords = (previewData.records || []).map(r => ({
        row_index: r.row_index ?? null,
        employee_code: r.employee_code,
        actual_working_days: r.actual_working_days ?? null,
        paid_leave_days: r.paid_leave_days ?? null,
        extra_commission: r.extra_commission ?? 0,
        extra_bonus: r.extra_bonus ?? 0,
        extra_allowance: r.extra_allowance ?? 0,
        extra_penalty: r.extra_penalty ?? 0,
        note: r.note ?? null,
      }))

      const res = await payrollApi.confirmImport({
        salary_period: period,
        file_name: previewData.file_name,
        template_stamp: previewData.template_stamp,
        records: confirmRecords,
      })
      toast.success(res.message || 'Đã nạp dữ liệu bảng lương thành công!')
      await onSuccess()
      onClose()
    } catch (err: any) {
      const msg = err.message || 'Lỗi nạp dữ liệu'
      setErrorMessage(msg)
      if (err.status === 409 || msg.includes('mốc dữ liệu') || msg.includes('thay đổi sau khi') || msg.includes('stale')) {
        setIsStaleStamp(true)
      }
    } finally {
      setLoadingConfirm(false)
    }
  }

  const isBusy = loadingPreview || loadingConfirm || downloadingTemplate
  const invalidList = previewData?.invalid_records || []
  const warningsList = previewData?.warnings || []
  const changedRecords = (previewData?.records || []).filter(r => r.action && r.action !== 'UNCHANGED')
  const warningCount = previewData?.counts?.warnings ?? warningsList.length

  const canConfirm = Boolean(
    previewData &&
    previewData.counts.invalid === 0 &&
    (previewData.counts.create + previewData.counts.update + previewData.counts.delete > 0) &&
    !isBusy
  )

  const periodBefore = previewData?.period_summary_before
  const periodAfter = previewData?.period_summary
  const netDelta = periodAfter && periodBefore
    ? periodAfter.total_net - periodBefore.total_net
    : changedRecords.reduce((s, r) => s + ((r.net_after ?? 0) - (r.net_before ?? 0)), 0)
  const grossDelta = periodAfter && periodBefore
    ? periodAfter.total_gross - periodBefore.total_gross
    : changedRecords.reduce((s, r) => s + ((r.gross_after ?? 0) - (r.gross_before ?? 0)), 0)

  const sourceBadge = previewData ? getSourceLabel(previewData.source_type) : null

  return (
    <div className="modal-overlay no-print" onMouseDown={e => { if (e.target === e.currentTarget && !isBusy) onClose() }}>
      <div className="modal payroll-import-dialog" role="dialog" aria-modal="true" aria-labelledby="payroll-import-title">
        <header className="payroll-import-header">
          <div className="payroll-import-header-left">
            <span className="payroll-import-icon">{Icons.upload}</span>
            <div>
              <p>KỲ LƯƠNG {period}</p>
              <h2 id="payroll-import-title">Nhập bảng lương từ Excel</h2>
            </div>
          </div>
          <button type="button" className="btn btn-secondary btn-icon" onClick={onClose} disabled={isBusy} aria-label="Đóng">
            {Icons.close}
          </button>
        </header>

        <div className="payroll-import-body">
          {/* Step 1: Template & Upload */}
          <div className="payroll-import-step1">
            <div className="payroll-import-template-row">
              <div>
                <strong>Bước 1: Chuẩn bị file Excel (.xlsx)</strong>
                <p style={{ margin: '4px 0 0', fontSize: '12px', color: 'var(--text-secondary)' }}>
                  Hỗ trợ nạp trực tiếp <strong>File Xuất bảng lương (.xlsx)</strong> (chỉnh sửa các cột tô xanh dương) hoặc <strong>File mẫu nhập công &amp; bổ sung</strong>.
                </p>
              </div>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={handleDownloadTemplate}
                disabled={isBusy}
              >
                {Icons.download}
                <span>{downloadingTemplate ? 'Đang tải...' : 'Tải file mẫu (.xlsx)'}</span>
              </button>
            </div>

            <div
              className={`payroll-import-dropzone ${isDragging ? 'is-dragging' : ''}`}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              onClick={() => fileInputRef.current?.click()}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".xlsx"
                style={{ display: 'none' }}
                onChange={handleFileInputChange}
              />
              <div className="payroll-import-dropzone-content">
                <span style={{ color: 'var(--status-info)' }}>{Icons.upload}</span>
                <span>
                  <strong>Kéo thả file .xlsx vào đây</strong> hoặc bấm để chọn file từ máy
                </span>
                <span style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>
                  Dung lượng tối đa 10 MB • Tự động nhận diện file Xuất bảng lương và File mẫu nhập.
                </span>
              </div>
            </div>

            {file && (
              <div className="payroll-import-file-selected">
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                  <span>
                    <strong>File đã chọn:</strong> {file.name} ({(file.size / 1024).toFixed(1)} KB)
                  </span>
                  {sourceBadge && (
                    <span
                      style={{
                        fontSize: '11px',
                        fontWeight: 600,
                        padding: '2px 8px',
                        borderRadius: '999px',
                        background: sourceBadge.bg,
                        color: sourceBadge.color,
                      }}
                    >
                      {sourceBadge.text}
                    </span>
                  )}
                </div>
                {loadingPreview && <span style={{ color: 'var(--status-info)' }}>Đang phân tích và đối soát...</span>}
              </div>
            )}
          </div>

          {/* Stale Stamp Alert */}
          {isStaleStamp && (
            <div className="payroll-import-alert-error" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
              <div>
                <strong>Lệch mốc dữ liệu:</strong> Dữ liệu import của kỳ lương đã thay đổi sau khi bạn xuất/tải file. Vui lòng xuất lại bảng lương hoặc tải file mẫu mới nhất rồi nhập lại.
              </div>
              <button
                type="button"
                className="btn btn-primary"
                onClick={handleDownloadTemplate}
                disabled={downloadingTemplate}
                style={{ flexShrink: 0 }}
              >
                {Icons.download}
                <span>Tải file mẫu mới</span>
              </button>
            </div>
          )}

          {/* General Error Alert */}
          {errorMessage && !isStaleStamp && (
            <div className="payroll-import-alert-error">
              <span>{Icons.alertTriangle}</span>
              <span>{errorMessage}</span>
            </div>
          )}

          {/* Step 2: Preview & Diff */}
          {previewData && (
            <>
              {/* Metric Counts */}
              <div className="payroll-import-counts">
                <div className="payroll-import-count-card count-create">
                  <span>Thêm mới</span>
                  <strong>{previewData.counts.create}</strong>
                </div>
                <div className="payroll-import-count-card count-update">
                  <span>Cập nhật</span>
                  <strong>{previewData.counts.update}</strong>
                </div>
                <div className="payroll-import-count-card count-delete">
                  <span>Hủy bỏ</span>
                  <strong>{previewData.counts.delete}</strong>
                </div>
                <div className="payroll-import-count-card count-unchanged">
                  <span>Không đổi</span>
                  <strong>{previewData.counts.unchanged}</strong>
                </div>
                <div className="payroll-import-count-card count-invalid">
                  <span>Lỗi</span>
                  <strong>{previewData.counts.invalid}</strong>
                </div>
                <div className="payroll-import-count-card count-warnings">
                  <span>Cảnh báo</span>
                  <strong>{warningCount}</strong>
                </div>
              </div>

              {/* Warnings List */}
              {warningsList.length > 0 && (
                <div className="payroll-import-alert-warning">
                  <strong>Cảnh báo ({warningsList.length}):</strong>
                  <ul style={{ margin: '4px 0 0', paddingLeft: '18px' }}>
                    {warningsList.map((w, idx) => (
                      <li key={idx}>
                        {w.employee_code ? `[${w.employee_code}] ` : ''}{w.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Errors Table */}
              {invalidList.length > 0 && (
                <div>
                  <h4 style={{ margin: '0 0 8px', color: 'var(--status-error)', fontSize: '13px' }}>
                    Danh sách lỗi cần sửa ({invalidList.length}):
                  </h4>
                  <div className="payroll-import-table-wrapper" style={{ borderColor: 'var(--status-error-border)' }}>
                    <table className="payroll-import-table">
                      <thead>
                        <tr>
                          <th>Dòng</th>
                          <th>Mã NV</th>
                          <th>Trường</th>
                          <th>Lý do</th>
                        </tr>
                      </thead>
                      <tbody>
                        {invalidList.map((err, idx) => (
                          <tr key={idx} style={{ background: 'var(--status-error-bg)' }}>
                            <td style={{ fontWeight: 600 }}>{err.row_index ?? err.row ?? '—'}</td>
                            <td>{err.employee_code || '—'}</td>
                            <td><code>{err.field}</code></td>
                            <td style={{ color: 'var(--status-error)' }}>{err.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Changes Table */}
              {changedRecords.length > 0 ? (
                <div>
                  <h4 style={{ margin: '0 0 8px', fontSize: '13px' }}>
                    Chi tiết các nhân sự có thay đổi ({changedRecords.length}):
                  </h4>
                  <div className="payroll-import-table-wrapper">
                    <table className="payroll-import-table">
                      <thead>
                        <tr>
                          <th>Hành động</th>
                          <th>Dòng</th>
                          <th>Mã NV</th>
                          <th>Họ và tên</th>
                          <th>Chế độ công</th>
                          <th>Công TT / Phép</th>
                          <th>Khoản bổ sung &amp; Khấu trừ</th>
                          <th>Thực lĩnh trước → sau</th>
                          <th>Chênh lệch</th>
                        </tr>
                      </thead>
                      <tbody>
                        {changedRecords.map((item, idx) => {
                          const befNet = item.net_before ?? 0
                          const aftNet = item.net_after ?? befNet
                          const diff = aftNet - befNet

                          const befWork = item.actual_working_days_before != null ? item.actual_working_days_before : '—'
                          const aftWork = item.actual_working_days_after != null
                            ? item.actual_working_days_after
                            : (item.actual_working_days != null ? item.actual_working_days : befWork)

                          const befLeave = item.paid_leave_days_before != null ? item.paid_leave_days_before : '—'
                          const aftLeave = item.paid_leave_days_after != null
                            ? item.paid_leave_days_after
                            : (item.paid_leave_days != null ? item.paid_leave_days : befLeave)

                          const mpParts: string[] = []
                          if ((item.extra_commission ?? 0) > 0) mpParts.push(`HH ngoài: +${formatCurrency(item.extra_commission)}`)
                          if ((item.extra_bonus ?? 0) > 0) mpParts.push(`Thưởng BS: +${formatCurrency(item.extra_bonus)}`)
                          if ((item.extra_allowance ?? 0) > 0) mpParts.push(`PC đặc thù: +${formatCurrency(item.extra_allowance)}`)
                          if ((item.extra_penalty ?? 0) > 0) mpParts.push(`Khấu trừ: -${formatCurrency(item.extra_penalty)}`)
                          if (item.note) mpParts.push(`Ghi chú: "${item.note}"`)

                          const isAttOverride = Boolean(item.override_attendance)

                          return (
                            <tr key={idx}>
                              <td>
                                <span className={`badge-action badge-${item.action}`}>{item.action}</span>
                              </td>
                              <td>{item.row_index ?? '—'}</td>
                              <td style={{ fontWeight: 600 }}>{item.employee_code}</td>
                              <td>{item.full_name || '—'}</td>
                              <td>
                                <span
                                  style={{
                                    display: 'inline-block',
                                    fontSize: '11px',
                                    fontWeight: 600,
                                    padding: '2px 7px',
                                    borderRadius: '999px',
                                    background: isAttOverride ? 'rgba(217, 119, 6, 0.14)' : 'rgba(16, 185, 129, 0.12)',
                                    color: isAttOverride ? '#b45309' : '#047857',
                                    whiteSpace: 'nowrap',
                                  }}
                                >
                                  {isAttOverride ? 'Ghi đè công' : 'Giữ chấm công máy'}
                                </span>
                              </td>
                              <td style={{ fontSize: '12px', whiteSpace: 'nowrap' }}>
                                {isAttOverride ? (
                                  <>
                                    <div>Công: {befWork} → <strong>{aftWork}</strong></div>
                                    <div>Phép: {befLeave} → <strong>{aftLeave}</strong></div>
                                  </>
                                ) : (
                                  <span style={{ color: 'var(--text-tertiary)' }}>Theo máy ({befWork} công)</span>
                                )}
                              </td>
                              <td style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>
                                {mpParts.length > 0 ? mpParts.join(' • ') : 'Không đổi'}
                              </td>
                              <td style={{ whiteSpace: 'nowrap' }}>
                                {formatCurrency(befNet)} → <strong>{formatCurrency(aftNet)}</strong>
                              </td>
                              <td style={{ fontWeight: 600, whiteSpace: 'nowrap', color: diff > 0 ? 'var(--status-success)' : diff < 0 ? 'var(--status-error)' : 'var(--text-secondary)' }}>
                                {diff > 0 ? `+${formatCurrency(diff)}` : formatCurrency(diff)}
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                invalidList.length === 0 && (
                  <div className="payroll-import-notice">
                    <strong>Không phát hiện thay đổi:</strong> Toàn bộ {previewData.counts.unchanged} nhân sự trong file trùng khớp với dữ liệu bảng lương kỳ {period} hiện tại.
                  </div>
                )
              )}

              {/* Fixed Notice */}
              <div className="payroll-import-notice">
                <strong>Lưu ý quan trọng:</strong> Chỉ nhân viên có nhãn <em>Ghi đè công</em> mới bị cố định ngày công theo file Excel. Các nhân viên chỉ bổ sung thưởng / hoa hồng / phụ cấp / khấu trừ vẫn giữ nguyên chế độ tính công tự động từ máy chấm công và bảo toàn ngày nghỉ Lễ có lương.
              </div>

              {/* Totals Summary */}
              {periodAfter && (
                <div className="payroll-import-totals-grid">
                  <div className="payroll-import-total-box">
                    <h4>Các NV có thay đổi ({changedRecords.length})</h4>
                    <div className="payroll-import-total-row">
                      <span>Tổng chênh lệch thực lĩnh:</span>
                      <strong style={{
                        color: netDelta >= 0 ? 'var(--status-success)' : 'var(--status-error)'
                      }}>
                        {netDelta >= 0 ? '+' : ''}
                        {formatCurrency(netDelta)}
                      </strong>
                    </div>
                    <div className="payroll-import-total-row">
                      <span>Tổng chênh lệch thu nhập (Gross):</span>
                      <strong>{grossDelta >= 0 ? '+' : ''}{formatCurrency(grossDelta)}</strong>
                    </div>
                  </div>

                  <div className="payroll-import-total-box">
                    <h4>Toàn kỳ lương {period} (Dự kiến sau nạp)</h4>
                    <div className="payroll-import-total-row">
                      <span>Tổng thu nhập (Gross):</span>
                      <strong>{formatCurrency(periodAfter.total_gross)}</strong>
                    </div>
                    <div className="payroll-import-total-row">
                      <span>Tổng thực lĩnh (Net):</span>
                      <strong style={{ color: 'var(--status-info)' }}>{formatCurrency(periodAfter.total_net)}</strong>
                    </div>
                    <div className="payroll-import-total-row">
                      <span>Tổng bảo hiểm:</span>
                      <strong>{formatCurrency(periodAfter.total_insurance)}</strong>
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        <footer className="modal-footer">
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={isBusy}>
            Hủy
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleConfirm}
            disabled={!canConfirm}
            title={
              !previewData ? 'Vui lòng chọn file để xem trước' :
              previewData.counts.invalid > 0 ? 'Cần sửa hết các dòng lỗi trước khi nạp' :
              (previewData.counts.create + previewData.counts.update + previewData.counts.delete === 0) ? 'Không có thay đổi nào để nạp' :
              'Xác nhận ghi đè và tính lại bảng lương'
            }
          >
            {loadingConfirm ? 'Đang nạp...' : 'Xác nhận nạp'}
          </button>
        </footer>
      </div>
    </div>
  )
}
