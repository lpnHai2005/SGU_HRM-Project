/**
 * Danh mục chức vụ: chỉnh khung lương từng chức vụ và chọn chức vụ thuộc từng phòng ban.
 * Khung lương giới hạn mức lương khi tuyển người / đề xuất; chức vụ theo phòng ban quyết định lựa chọn ở form nhân sự.
 * Chỉ HR và Giám đốc; chức vụ Giám đốc và Ban Giám đốc chỉ Giám đốc sửa (backend kiểm tra).
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { Icons } from '../components/common/Icons'
import { confirmAction } from '../components/common/ConfirmDialog'
import { catalogApi } from '../services/catalogService'
import { DepartmentDialog, PositionDialog } from '../components/CatalogDialogs'
import { formatCurrency } from '../utils/formatters'
import { PROTECTED_POSITION_CODES, roleLabel, type CatalogDepartment, type CatalogPosition, type CatalogRole } from '../types/catalog'
import './CatalogPage.css'

type Tab = 'bands' | 'departments'
const BOARD_DEPARTMENT_CODES = ['BOD', 'BGD']
const BOARD_POSITION_CODES = ['DIRECTOR']

export function CatalogPage({ user }: { user: any }) {
  const isDirector = Boolean(user?.roles?.includes('DIRECTOR'))
  const [tab, setTab] = useState<Tab>('bands')
  const [positions, setPositions] = useState<CatalogPosition[]>([])
  const [departments, setDepartments] = useState<CatalogDepartment[]>([])
  const [roles, setRoles] = useState<CatalogRole[]>([])
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  // Hộp thoại: thêm / sửa chức vụ hoặc phòng ban (chỉ Giám đốc)
  const [positionDialog, setPositionDialog] = useState<{ position?: CatalogPosition } | null>(null)
  const [departmentDialog, setDepartmentDialog] = useState<{ department?: CatalogDepartment } | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [p, d, r] = await Promise.all([catalogApi.positions(), catalogApi.departments(), catalogApi.roles()])
      setPositions(p)
      setDepartments(d)
      setRoles(r)
    } catch (err: any) {
      toast.error(err?.message || 'Không tải được danh mục chức vụ')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const lockedForHr = (p: CatalogPosition) => !isDirector && BOARD_POSITION_CODES.includes(p.position_code)

  return (
    <div className="page-container">
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h1 className="page-title">Danh mục chức vụ & khung lương</h1>
          <p className="page-subtitle">
            Khung lương giới hạn mức lương khi tuyển người và đề xuất; chức vụ theo phòng ban quyết định lựa chọn ở form nhân sự.
            Thay đổi chỉ áp dụng cho lần tuyển / đề xuất sau, không đổi hợp đồng đang có.
          </p>
        </div>
        <div style={{ display: 'flex', gap: '8px' }}>
          {isDirector && tab === 'bands' && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setPositionDialog({})}>{Icons.plus} Thêm chức vụ</button>
          )}
          {isDirector && tab === 'departments' && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setDepartmentDialog({})}>{Icons.plus} Thêm phòng ban</button>
          )}
          <button type="button" className="btn btn-secondary btn-sm" onClick={load}>{Icons.refresh} Làm mới</button>
        </div>
      </div>

      <div className="cat-tabs" role="tablist">
        <button type="button" aria-pressed={tab === 'bands'} onClick={() => setTab('bands')}>Khung lương chức vụ</button>
        <button type="button" aria-pressed={tab === 'departments'} onClick={() => setTab('departments')}>Chức vụ theo phòng ban</button>
      </div>

      {loading ? (
        <div className="card"><div className="card-body" style={{ textAlign: 'center', padding: '40px' }}>
          <div style={{ marginBottom: '12px' }}>{Icons.loader}</div>Đang tải danh mục...
        </div></div>
      ) : tab === 'bands' ? (
        <SalaryBands positions={positions} search={search} onSearch={setSearch} locked={lockedForHr} isDirector={isDirector}
          onEdit={(position) => setPositionDialog({ position })}
          onSaved={(updated) => setPositions((prev) => prev.map((p) => (p.position_id === updated.position_id ? updated : p)))} />
      ) : (
        <DepartmentPositions departments={departments} positions={positions} isDirector={isDirector}
          onEdit={(department) => setDepartmentDialog({ department })}
          onSaved={(updated) => setDepartments((prev) => prev.map((d) => (d.department_id === updated.department_id ? updated : d)))} />
      )}

      {positionDialog && (
        <PositionDialog position={positionDialog.position} departments={departments} roles={roles}
          onClose={() => setPositionDialog(null)}
          onSaved={() => { setPositionDialog(null); load() }} />
      )}
      {departmentDialog && (
        <DepartmentDialog department={departmentDialog.department} positions={positions}
          onClose={() => setDepartmentDialog(null)}
          onSaved={() => { setDepartmentDialog(null); load() }} />
      )}
    </div>
  )
}

function SalaryBands({ positions, search, onSearch, locked, isDirector, onEdit, onSaved }: {
  positions: CatalogPosition[]
  isDirector: boolean
  onEdit: (p: CatalogPosition) => void
  search: string
  onSearch: (v: string) => void
  locked: (p: CatalogPosition) => boolean
  onSaved: (p: CatalogPosition) => void
}) {
  const [editingId, setEditingId] = useState<number | null>(null)
  const [low, setLow] = useState('')
  const [high, setHigh] = useState('')
  const [saving, setSaving] = useState(false)

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase()
    return positions.filter((p) => !q || p.position_name.toLowerCase().includes(q) || p.position_code.toLowerCase().includes(q))
  }, [positions, search])

  const startEdit = (p: CatalogPosition) => {
    setEditingId(p.position_id)
    setLow(String(Number(p.base_salary_min ?? 0)))
    setHigh(String(Number(p.base_salary_max ?? 0)))
  }

  const save = async (p: CatalogPosition) => {
    const lo = Number(low), hi = Number(high)
    if (low === '' || high === '' || !Number.isFinite(lo) || !Number.isFinite(hi)) return toast.error('Vui lòng nhập đủ lương tối thiểu và tối đa')
    if (lo < 0 || hi < 0) return toast.error('Lương không được âm')
    if (lo > hi) return toast.error('Lương tối thiểu không được lớn hơn lương tối đa')
    if (lo === Number(p.base_salary_min ?? 0) && hi === Number(p.base_salary_max ?? 0)) return setEditingId(null)
    if (!await confirmAction(`Đổi khung lương "${p.position_name}" thành ${formatCurrency(lo)} – ${formatCurrency(hi)}?`)) return
    setSaving(true)
    try {
      const updated = await catalogApi.updateSalaryBand(p.position_id, lo, hi)
      onSaved(updated)
      setEditingId(null)
      toast.success(updated.out_of_band_count
        ? `Đã lưu. ${updated.out_of_band_count} nhân viên đang có lương ngoài khung mới`
        : 'Đã lưu khung lương')
    } catch (err: any) {
      toast.error(err?.message || 'Không lưu được khung lương')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="card">
      <div className="card-header">
        <div className="search-box" style={{ flex: 1, minWidth: '240px' }}>
          <span className="search-icon">{Icons.search}</span>
          <input type="text" className="form-input" placeholder="Tìm tên hoặc mã chức vụ..." value={search} onChange={(e) => onSearch(e.target.value)} />
        </div>
      </div>
      <div className="table-container">
        <table className="data-table">
          <thead>
            <tr>
              <th>CHỨC VỤ</th>
              <th style={{ width: '100px' }}>KHỐI</th>
              <th style={{ width: '170px' }}>ROLE MẶC ĐỊNH</th>
              <th style={{ width: '110px', textAlign: 'center' }}>NHÂN VIÊN</th>
              <th style={{ width: '360px', textAlign: 'right' }}>KHUNG LƯƠNG CƠ BẢN</th>
              <th style={{ width: '110px', textAlign: 'center' }}>THAO TÁC</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((p) => {
              const editing = editingId === p.position_id
              return (
                <tr key={p.position_id} className={p.is_active ? undefined : 'cat-off'}>
                  <td>
                    <div style={{ fontWeight: 600 }}>{p.position_name}{!p.is_active && <span className="cat-badge" style={{ marginLeft: 8 }}>Ngừng sử dụng</span>}</div>
                    <div className="cat-hint">{p.position_code}</div>
                  </td>
                  <td style={{ fontSize: '12.5px' }}>{p.is_store_role ? 'Cửa hàng' : 'Văn phòng'}</td>
                  <td style={{ fontSize: '12.5px' }}>
                    {roleLabel(p.default_role_code)}
                    {p.role_mismatch_count > 0 && (
                      <div className="cat-warn" title="Đổi role mặc định không đổi role của người đang giữ; vào Quản lý tài khoản để gán nếu cần">
                        {Icons.alertTriangle} {p.role_mismatch_count} người đang giữ chưa có role này
                      </div>
                    )}
                  </td>
                  <td style={{ textAlign: 'center' }}>{p.employee_count}</td>
                  <td style={{ textAlign: 'right' }}>
                    {editing ? (
                      <div className="cat-band-edit">
                        <input type="number" min={0} step={100000} className="form-input cat-money" value={low} onChange={(e) => setLow(e.target.value)} aria-label="Lương tối thiểu" />
                        <span>–</span>
                        <input type="number" min={0} step={100000} className="form-input cat-money" value={high} onChange={(e) => setHigh(e.target.value)} aria-label="Lương tối đa" />
                      </div>
                    ) : (
                      <>
                        <div>{p.base_salary_min == null && p.base_salary_max == null ? '--'
                          : `${formatCurrency(Number(p.base_salary_min ?? 0))} – ${formatCurrency(Number(p.base_salary_max ?? 0))}`}</div>
                        {p.out_of_band_count > 0 && (
                          <div className="cat-warn" title="Hợp đồng hiện hành có lương nằm ngoài khung; hợp đồng không bị đổi, chỉ lần đề xuất lương sau phải nằm trong khung">
                            {Icons.alertTriangle} {p.out_of_band_count} nhân viên đang có lương ngoài khung
                          </div>
                        )}
                      </>
                    )}
                  </td>
                  <td style={{ textAlign: 'center' }}>
                    {editing ? (
                      <div style={{ display: 'inline-flex', gap: '4px' }}>
                        <button type="button" className="btn btn-primary btn-sm btn-icon" title="Lưu" disabled={saving} onClick={() => save(p)}>{saving ? Icons.loader : Icons.check}</button>
                        <button type="button" className="btn btn-secondary btn-sm btn-icon" title="Huỷ" disabled={saving} onClick={() => setEditingId(null)}>{Icons.x}</button>
                      </div>
                    ) : (
                      <div style={{ display: 'inline-flex', gap: '4px' }}>
                        <button type="button" className="btn btn-secondary btn-sm btn-icon" disabled={locked(p) || editingId != null}
                          title={locked(p) ? 'Chỉ Giám đốc được sửa khung lương chức vụ này' : 'Sửa khung lương'} onClick={() => startEdit(p)}>{Icons.edit}</button>
                        {isDirector && (
                          <button type="button" className="btn btn-secondary btn-sm btn-icon" disabled={editingId != null}
                            title={PROTECTED_POSITION_CODES.includes(p.position_code) ? 'Sửa tên chức vụ (chức vụ hệ thống: giữ nguyên role mặc định)' : 'Sửa tên, role mặc định, trạng thái'} onClick={() => onEdit(p)}>{Icons.settings}</button>
                        )}
                      </div>
                    )}
                  </td>
                </tr>
              )
            })}
            {visible.length === 0 && (
              <tr><td colSpan={6} style={{ textAlign: 'center', padding: '24px', color: 'var(--text-tertiary)' }}>Không có chức vụ nào khớp</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function DepartmentPositions({ departments, positions, isDirector, onEdit, onSaved }: {
  departments: CatalogDepartment[]
  onEdit: (d: CatalogDepartment) => void
  positions: CatalogPosition[]
  isDirector: boolean
  onSaved: (d: CatalogDepartment) => void
}) {
  // Lựa chọn dở dang theo phòng ban; chưa có khoá nghĩa là chưa sửa
  const [drafts, setDrafts] = useState<Record<number, number[]>>({})
  const [savingId, setSavingId] = useState<number | null>(null)

  const discard = (d: CatalogDepartment) => setDrafts((prev) => {
    const rest = { ...prev }
    delete rest[d.department_id]
    return rest
  })

  const toggle = (d: CatalogDepartment, positionId: number) => {
    const current = drafts[d.department_id] ?? d.position_ids
    const next = current.includes(positionId) ? current.filter((id) => id !== positionId) : [...current, positionId]
    const same = next.length === d.position_ids.length && next.every((id) => d.position_ids.includes(id))
    if (same) discard(d)
    else setDrafts((prev) => ({ ...prev, [d.department_id]: next }))
  }

  const save = async (d: CatalogDepartment) => {
    const next = drafts[d.department_id]
    if (!next) return
    const removed = d.position_ids.filter((id) => !next.includes(id))
    const heldRemoved = removed.filter((id) => (d.holder_counts[String(id)] ?? 0) > 0)
    const names = (ids: number[]) => ids.map((id) => positions.find((p) => p.position_id === id)?.position_name || `#${id}`).join(', ')
    const warning = heldRemoved.length
      ? `\n\nĐang có nhân viên giữ: ${names(heldRemoved)}. Hồ sơ của họ giữ nguyên, nhưng khi đề xuất đổi phòng ban / chức vụ sẽ phải chọn theo danh mục mới.`
      : ''
    if (!await confirmAction(`Lưu danh sách chức vụ của "${d.department_name}"?${warning}`)) return
    setSavingId(d.department_id)
    try {
      const updated = await catalogApi.updateDepartmentPositions(d.department_id, next)
      onSaved(updated)
      discard(d)
      toast.success('Đã lưu chức vụ của phòng ban')
    } catch (err: any) {
      toast.error(err?.message || 'Không lưu được')
    } finally {
      setSavingId(null)
    }
  }

  return (
    <div className="cat-dept-grid">
      {departments.map((d) => {
        const selected = drafts[d.department_id] ?? d.position_ids
        const dirty = d.department_id in drafts
        const boardLocked = !isDirector && BOARD_DEPARTMENT_CODES.includes(d.department_code)
        return (
          <section key={d.department_id} className={`cat-dept${d.is_active ? '' : ' cat-off'}`}>
            <div className="cat-dept-head">
              <h3>{d.department_name}{!d.is_active && <span className="cat-badge" style={{ marginLeft: 8 }}>Ngừng sử dụng</span>}</h3>
              <small style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                {selected.length} chức vụ · {d.employee_count} nhân viên
                {isDirector && <button type="button" className="btn btn-secondary btn-sm btn-icon" title="Đổi tên / ngừng sử dụng" onClick={() => onEdit(d)}>{Icons.settings}</button>}
              </small>
            </div>
            {boardLocked && <div className="cat-hint">Chỉ Giám đốc được sửa chức vụ của Ban Giám đốc.</div>}
            <div className="cat-pos-list">
              {positions.filter((p) => p.is_active || selected.includes(p.position_id)).map((p) => {
                const locked = boardLocked || (!isDirector && BOARD_POSITION_CODES.includes(p.position_code))
                const held = d.holder_counts[String(p.position_id)] ?? 0
                return (
                  <label key={p.position_id} className="cat-pos" style={locked ? { opacity: 0.6, cursor: 'not-allowed' } : undefined}>
                    <input type="checkbox" checked={selected.includes(p.position_id)} disabled={locked || savingId != null || !d.is_active}
                      onChange={() => toggle(d, p.position_id)} />
                    <span>{p.position_name}</span>
                    {held > 0 && <span className="cat-pos-count">{held} nhân viên</span>}
                  </label>
                )
              })}
            </div>
            {dirty && (
              <div className="cat-dept-actions">
                <button type="button" className="btn btn-secondary btn-sm" disabled={savingId != null} onClick={() => discard(d)}>Bỏ thay đổi</button>
                <button type="button" className="btn btn-primary btn-sm" disabled={savingId != null} onClick={() => save(d)}>
                  {savingId === d.department_id ? Icons.loader : Icons.check} Lưu
                </button>
              </div>
            )}
          </section>
        )
      })}
    </div>
  )
}
