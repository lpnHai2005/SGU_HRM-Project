/**
 * Khung lương theo chức vụ (positions.base_salary_min / base_salary_max) để chặn lương ngoài khung ngay lúc nhập.
 * Chỉ dùng ở màn hình của HR / Giám đốc (endpoint org-catalog cần đăng nhập). Backend vẫn kiểm tra lại.
 */
import { useEffect, useState } from 'react'
import { employeeApi } from '../services/api'
import { formatCurrency } from '../utils/formatters'
import type { PositionSalaryRange } from '../types/promotion'

export function useSalaryBands(enabled: boolean): Record<number, PositionSalaryRange> {
  const [bands, setBands] = useState<Record<number, PositionSalaryRange>>({})
  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    employeeApi.getOrgCatalog()
      .then((catalog) => {
        if (cancelled) return
        setBands(Object.fromEntries(catalog.positions.map((p) => [p.position_id, p])))
      })
      .catch(() => { /* không tải được thì để backend chặn */ })
    return () => { cancelled = true }
  }, [enabled])
  return bands
}

export const bandRangeLabel = (band?: PositionSalaryRange): string | null =>
  band && (band.base_salary_min != null || band.base_salary_max != null)
    ? `${formatCurrency(Number(band.base_salary_min ?? 0))} – ${formatCurrency(Number(band.base_salary_max ?? 0))}`
    : null

/** Thông báo lỗi nếu lương nằm ngoài khung của chức vụ, ngược lại chuỗi rỗng. */
export function salaryBandProblem(band: PositionSalaryRange | undefined, salary: number): string {
  if (!band || !Number.isFinite(salary)) return ''
  const { base_salary_min: low, base_salary_max: high } = band
  if ((low != null && salary < Number(low)) || (high != null && salary > Number(high))) {
    return `Lương ${formatCurrency(salary)} nằm ngoài khung lương của chức vụ "${band.position_name}" (${bandRangeLabel(band)})`
  }
  return ''
}
