/**
 * Chọn phòng ban rồi chọn chức vụ thuộc phòng ban (bảng department_positions).
 * Dùng chung cho form thêm nhân viên và form đề xuất thăng chức / điều chuyển.
 */
import { useMemo } from 'react'
import { formatCurrency } from '../utils/formatters'
import type { PositionSalaryRange, PromotionDepartment } from '../types/promotion'
import './PromotionRequestForm.css'

export interface DepartmentPositionPickerProps {
  departments: PromotionDepartment[]
  positions: PositionSalaryRange[]
  departmentId: number | ''
  positionId: number | ''
  /** Phòng ban / chức vụ nhân viên đang giữ: gắn nhãn "Hiện tại" và luôn cho chọn lại. */
  currentDepartmentId?: number | null
  currentPositionId?: number | null
  /** Nhân viên thử việc: chỉ được giữ chức vụ hiện tại (chỉ đổi phòng ban có chứa chức vụ đó). */
  lockPosition?: boolean
  disabled?: boolean
  /** Số thứ tự của bước chọn phòng ban; bước chức vụ lấy số kế tiếp. */
  firstStep?: number
  onDepartmentChange: (department: PromotionDepartment) => void
  onPositionChange: (position: PositionSalaryRange) => void
}

export const rangeLabel = (p?: PositionSalaryRange) =>
  p && (p.base_salary_min != null || p.base_salary_max != null)
    ? `${formatCurrency(Number(p.base_salary_min ?? 0))} – ${formatCurrency(Number(p.base_salary_max ?? 0))}`
    : null

export function DepartmentPositionPicker({
  departments, positions, departmentId, positionId, currentDepartmentId = null, currentPositionId = null,
  lockPosition = false, disabled = false, firstStep = 1, onDepartmentChange, onPositionChange,
}: DepartmentPositionPickerProps) {
  const department = departments.find((d) => d.department_id === departmentId)

  const departmentSelectable = (d: PromotionDepartment) => {
    if (d.department_id === currentDepartmentId) return true
    if (lockPosition) return currentPositionId != null && d.position_ids.includes(currentPositionId)
    return d.position_ids.length > 0
  }

  // Chức vụ của phòng ban đã chọn; cặp cũ ngoài danh mục (dữ liệu cũ) vẫn thấy chức vụ hiện tại của mình
  const positionOptions = useMemo(() => {
    if (!department) return []
    const ids = new Set(department.position_ids)
    if (department.department_id === currentDepartmentId && currentPositionId != null) ids.add(currentPositionId)
    return positions
      .filter((p) => ids.has(p.position_id) && (!lockPosition || p.position_id === currentPositionId))
      .sort((a, b) => Number(b.is_store_role) - Number(a.is_store_role) || a.position_name.localeCompare(b.position_name, 'vi'))
  }, [department, positions, currentDepartmentId, currentPositionId, lockPosition])

  return (
    <>
      <div className="pr-step" data-disabled={disabled} data-done={departmentId !== ''}>
        <div className="pr-step-title"><span className="pr-step-no">{firstStep}</span>Phòng ban</div>
        <div className="pr-cards" role="radiogroup" aria-label="Phòng ban">
          {departments.map((d) => (
            <button key={d.department_id} type="button" className="pr-card" disabled={disabled || !departmentSelectable(d)}
              aria-pressed={departmentId === d.department_id} onClick={() => onDepartmentChange(d)}>
              <span className="pr-card-name">{d.department_name}</span>
              <span className="pr-card-meta">{d.position_ids.length ? `${d.position_ids.length} chức vụ` : 'Chưa có chức vụ nào'}</span>
              {d.department_id === currentDepartmentId && <span className="pr-card-tags"><span className="pr-tag current">Hiện tại</span></span>}
            </button>
          ))}
        </div>
      </div>

      <div className="pr-step" data-disabled={disabled || departmentId === ''} data-done={positionId !== ''}>
        <div className="pr-step-title"><span className="pr-step-no">{firstStep + 1}</span>Chức vụ{department ? ` trong ${department.department_name}` : ''}</div>
        {departmentId === '' ? (
          <div className="pr-empty">Chọn phòng ban trước để xem các chức vụ thuộc phòng ban đó.</div>
        ) : positionOptions.length === 0 ? (
          <div className="pr-empty">Phòng ban này chưa có chức vụ nào trong danh mục nên chưa thể xếp nhân sự vào.</div>
        ) : (
          <div className="pr-cards" role="radiogroup" aria-label="Chức vụ">
            {positionOptions.map((p) => (
              <button key={p.position_id} type="button" className="pr-card" disabled={disabled}
                aria-pressed={positionId === p.position_id} onClick={() => onPositionChange(p)}>
                <span className="pr-card-name">{p.position_name}</span>
                {rangeLabel(p) && <span className="pr-card-meta">Khung lương {rangeLabel(p)}</span>}
                <span className="pr-card-tags">
                  {p.position_id === currentPositionId && <span className="pr-tag current">Hiện tại</span>}
                  <span className={`pr-tag ${p.is_store_role ? 'store' : 'office'}`}>{p.is_store_role ? 'Khối cửa hàng' : 'Khối văn phòng'}</span>
                </span>
              </button>
            ))}
          </div>
        )}
      </div>
    </>
  )
}

export default DepartmentPositionPicker
