import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiHttpError, employeeApi } from '../services/api'
import { promotionApi } from '../services/promotionService'
import type { Employee, EmployeeWorkHistoryData, EmployeeWorkHistoryEntry } from '../types'
import { PROMOTION_TYPE_LABELS } from '../types/promotion'
import { formatDate } from '../utils/formatters'
import { EmptyState } from './common/EmptyState'
import { Icons } from './common/Icons'

type HistoryEvent = {
  key: string
  date: string | null
  title: string
  change?: EmployeeWorkHistoryEntry
  detailUrl?: string
  detailLabel?: string
}

type WorkHistory = EmployeeWorkHistoryData & {
  partial: boolean
}

async function loadWorkHistory(employeeId: number, canViewDecisions: boolean): Promise<WorkHistory> {
  try {
    const data = await employeeApi.getWorkHistory(employeeId)
    return Array.isArray(data)
      ? { entries: data, departure: null, partial: false }
      : { ...data, partial: false }
  } catch (error) {
    // FastAPI returns this response when the route itself is missing.
    if (!(error instanceof ApiHttpError && error.status === 404 && error.message === 'Not Found')) throw error
  }

  if (!canViewDecisions) return { entries: [], departure: null, partial: true }

  const requests = await promotionApi.list({ employee_id: employeeId, status: 'APPLIED', limit: 500 })
  return {
    partial: true,
    departure: null,
    entries: requests.map(request => ({
      history_id: request.request_id,
      effective_date: request.appointment_date ?? request.effective_date,
      request_type: request.request_type,
      decision_number: request.decision_number,
      reason: request.reason,
      promotion_request_id: request.request_id,
      position_changed: (request.old_position_id ?? null) !== request.new_position_id,
      department_changed: (request.old_department_id ?? null) !== (request.new_department_id ?? null),
      store_changed: (request.old_store_id ?? null) !== (request.new_store_id ?? null),
      old_position_name: request.old_position_name ?? null,
      new_position_name: request.new_position_name ?? null,
      old_department_name: request.old_department_name ?? null,
      new_department_name: request.new_department_name ?? null,
      old_store_name: request.old_store_name ?? null,
      new_store_name: request.new_store_name ?? null,
    })),
  }
}

export function EmployeeWorkHistory({ employee, canViewDecisions }: { employee: Employee; canViewDecisions: boolean }) {
  const [history, setHistory] = useState<WorkHistory | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const { employee_id, join_date, resignation_date, employment_status } = employee

  useEffect(() => {
    let active = true
    loadWorkHistory(employee_id, canViewDecisions)
      .then(result => { if (active) setHistory(result) })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [employee_id, canViewDecisions, attempt])

  const reload = () => {
    setFailed(false)
    setHistory(null)
    setAttempt(current => current + 1)
  }

  if (failed) {
    return (
      <div className="alert alert-error employee-history-alert" role="alert">
        <span>Không tải được lịch sử công tác.</span>
        <button type="button" className="btn btn-secondary btn-sm" onClick={reload}>Tải lại</button>
      </div>
    )
  }

  if (!history) {
    return <p className="employee-history-note" role="status">Đang tải lịch sử công tác…</p>
  }

  const events: HistoryEvent[] = []
  const departureStatus = history.departure?.status ?? employment_status
  const hasDeparture = departureStatus === 'RESIGNED' || departureStatus === 'TERMINATED'
  if (hasDeparture) {
    const isTerminated = departureStatus === 'TERMINATED'
    const referenceId = history.departure?.reference_id
    const detailPath = isTerminated ? '/contracts?contract_id=' : '/resignations?resignation_id='
    events.push({
      key: 'left',
      date: history.departure?.date ?? resignation_date ?? null,
      title: isTerminated ? 'Hợp đồng đã chấm dứt' : 'Đã nghỉ việc',
      detailUrl: referenceId ? `${detailPath}${referenceId}` : undefined,
      detailLabel: isTerminated ? 'Xem chi tiết hợp đồng đã chấm dứt' : 'Xem chi tiết đơn thôi việc đã duyệt',
    })
  }
  for (const change of history.entries) {
    events.push({
      key: String(change.history_id),
      date: change.effective_date,
      title: change.request_type ? PROMOTION_TYPE_LABELS[change.request_type] : 'Thay đổi công tác',
      change,
    })
  }
  if (join_date) events.push({ key: 'joined', date: join_date, title: 'Vào làm' })
  events.sort((a, b) => a.date === b.date ? 0 : !a.date ? -1 : !b.date ? 1 : b.date.localeCompare(a.date))

  if (!events.length && !history.partial) {
    return <EmptyState icon={Icons.briefcase} title="Chưa có lịch sử công tác" />
  }

  return (
    <>
      {history.partial && (
        <div className="alert alert-info employee-history-alert">
          <span>{canViewDecisions
            ? 'Đang hiển thị các mốc hồ sơ và đề xuất đã áp dụng. Lịch sử đầy đủ cần bản cập nhật máy chủ.'
            : 'Đang hiển thị các mốc hồ sơ. Lịch sử đầy đủ cần bản cập nhật máy chủ.'}</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={reload}>Tải lại</button>
        </div>
      )}
      {events.length > 0 && (
        <ol className="employee-history">
          {events.map(({ key, date, title, change, detailUrl, detailLabel }) => {
            const changes = change ? [
              { label: 'Chức vụ', changed: change.position_changed, before: change.old_position_name, after: change.new_position_name },
              { label: 'Phòng ban', changed: change.department_changed, before: change.old_department_name, after: change.new_department_name },
              { label: 'Cửa hàng', changed: change.store_changed, before: change.old_store_name, after: change.new_store_name },
            ].filter(field => field.changed) : []

            return (
              <li key={key}>
                {date && <time dateTime={date}>{formatDate(date)}</time>}
                <h3>{title}</h3>
                {detailUrl && <Link to={detailUrl} aria-label={detailLabel}>Xem chi tiết</Link>}
                {changes.length > 0 && (
                  <dl>
                    {changes.map(({ label, before, after }) => (
                      <div key={label}>
                        <dt>{label}</dt>
                        <dd>
                          <span>{before || '—'}</span>
                          {Icons.chevronRight}
                          <strong>{after || '—'}</strong>
                        </dd>
                      </div>
                    ))}
                  </dl>
                )}
                {change?.reason && <p>{change.reason}</p>}
                {change?.promotion_request_id ? (
                  <Link to={`/promotions?request=${change.promotion_request_id}`}>
                    {change.decision_number ? `Quyết định ${change.decision_number}` : 'Xem đề xuất'}
                  </Link>
                ) : change?.decision_number && <p>Quyết định {change.decision_number}</p>}
              </li>
            )
          })}
        </ol>
      )}
      {!history.partial && !history.entries.length && !hasDeparture && (
        <p className="employee-history-note">Chưa ghi nhận lần thay đổi công tác nào.</p>
      )}
    </>
  )
}
