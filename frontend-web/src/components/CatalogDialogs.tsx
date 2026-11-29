/**
 * Hộp thoại thêm / sửa chức vụ và phòng ban (chỉ Giám đốc; backend kiểm tra).
 */
import { useState } from 'react'
import { toast } from 'sonner'
import { Icons } from './common/Icons'
import { catalogApi } from '../services/catalogService'
import { formatCurrency } from '../utils/formatters'
import {
  PROTECTED_POSITION_CODES, roleLabel,
  type CatalogDepartment, type CatalogPosition, type CatalogRole,
} from '../types/catalog'

const ROLE_HINT = 'Role cấp cho nhân viên khi thăng chức lên chức vụ này (và gỡ khi rời chức vụ). Không đổi role của người đang giữ chức vụ.'

function Shell({ title, icon, busy, onClose, children, footer }: {
  title: string; icon: React.ReactNode; busy: boolean; onClose: () => void; children: React.ReactNode; footer: React.ReactNode
}) {
  return (
    <div className="modal-overlay" onClick={(e) => !busy && e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ maxWidth: '560px' }}>
        <div className="modal-header">
          <h3 className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span className="modal-title-icon">{icon}</span><span>{title}</span>
          </h3>
          <button type="button" className="modal-close" onClick={onClose} disabled={busy} title="Đóng">{Icons.x}</button>
        </div>
        <div className="modal-body" style={{ padding: '16px 20px', display: 'flex', flexDirection: 'column', gap: '12px' }}>{children}</div>
        <div className="modal-footer" style={{ display: 'flex', gap: '8px', justifyContent: 'flex-end', padding: '0 20px 16px' }}>{footer}</div>
      </div>
    </div>
  )
}

export function PositionDialog({ position, departments, roles, onClose, onSaved }: {
  /** Không truyền = thêm mới */
  position?: CatalogPosition
  departments: CatalogDepartment[]
  roles: CatalogRole[]
  onClose: () => void
  onSaved: (p: CatalogPosition) => void
}) {
  const editing = Boolean(position)
  const protectedPosition = position ? PROTECTED_POSITION_CODES.includes(position.position_code) : false
  const [code, setCode] = useState('')
  const [name, setName] = useState(position?.position_name ?? '')
  const [isStore, setIsStore] = useState(false)
  const [low, setLow] = useState('')
  const [high, setHigh] = useState('')
  const [role, setRole] = useState(position?.default_role_code ?? 'EMPLOYEE')
  const [active, setActive] = useState(position?.is_active ?? true)
  const [picked, setPicked] = useState<number[]>([])
  const [busy, setBusy] = useState(false)

  const roleOptions = roles.some((r) => r.role_code === role) ? roles : [...roles, { role_code: role, role_name: roleLabel(role) }]

  const save = async () => {
    setBusy(true)
    try {
      let saved: CatalogPosition
      if (position) {
        saved = await catalogApi.updatePosition(position.position_id, {
          position_name: name.trim(),
          ...(protectedPosition ? {} : { default_role_code: role, is_active: active }),
        })
      } else {
        const lo = Number(low), hi = Number(high)
        if (!code.trim() || !name.trim()) throw new Error('Vui lòng nhập mã và tên chức vụ')
        if (low === '' || high === '' || !Number.isFinite(lo) || !Number.isFinite(hi) || lo < 0 || hi < 0) throw new Error('Vui lòng nhập khung lương hợp lệ')
        if (lo > hi) throw new Error('Lương tối thiểu không được lớn hơn lương tối đa')
        saved = await catalogApi.createPosition({
          position_code: code.trim().toUpperCase(), position_name: name.trim(), is_store_role: isStore,
          base_salary_min: lo, base_salary_max: hi, default_role_code: role, department_ids: picked,
        })
      }
      toast.success(editing ? 'Đã lưu chức vụ' : 'Đã thêm chức vụ')
      onSaved(saved)
    } catch (err: any) {
      toast.error(err?.message || 'Không lưu được chức vụ')
      setBusy(false)
    }
  }

  return (
    <Shell title={editing ? `Sửa chức vụ: ${position!.position_name}` : 'Thêm chức vụ mới'} icon={Icons.briefcase}
      busy={busy} onClose={onClose}
      footer={<>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={busy}>Hủy</button>
        <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>{busy ? Icons.loader : Icons.check} Lưu</button>
      </>}>
      {!editing && (
        <div className="form-group">
          <label className="form-label">Mã chức vụ *</label>
          <input className="form-input" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="VD: ACC_LEAD" />
          <div className="cat-hint">Chữ in hoa, số, gạch dưới; không đổi được sau khi tạo.</div>
        </div>
      )}
      <div className="form-group">
        <label className="form-label">Tên chức vụ *</label>
        <input className="form-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="VD: Kế toán trưởng" />
      </div>
      {!editing && (
        <>
          <div className="form-group">
            <label className="form-label">Khối</label>
            <div className="cat-seg">
              <button type="button" aria-pressed={!isStore} onClick={() => setIsStore(false)}>Văn phòng (không gắn cửa hàng)</button>
              <button type="button" aria-pressed={isStore} onClick={() => setIsStore(true)}>Cửa hàng (bắt buộc chọn cửa hàng)</button>
            </div>
          </div>
          <div className="form-group">
            <label className="form-label">Khung lương cơ bản *</label>
            <div className="cat-band-edit" style={{ justifyContent: 'flex-start' }}>
              <input type="number" min={0} step={100000} className="form-input cat-money" value={low} onChange={(e) => setLow(e.target.value)} aria-label="Lương tối thiểu" placeholder="Tối thiểu" />
              <span>–</span>
              <input type="number" min={0} step={100000} className="form-input cat-money" value={high} onChange={(e) => setHigh(e.target.value)} aria-label="Lương tối đa" placeholder="Tối đa" />
            </div>
            {low !== '' && high !== '' && Number(low) <= Number(high) && <div className="cat-hint">{formatCurrency(Number(low))} – {formatCurrency(Number(high))}</div>}
          </div>
        </>
      )}
      <div className="form-group">
        <label className="form-label">Role mặc định khi thăng chức</label>
        <select className="form-select" value={role} onChange={(e) => setRole(e.target.value)} disabled={protectedPosition}>
          {roleOptions.map((r) => <option key={r.role_code} value={r.role_code}>{roleLabel(r.role_code)}</option>)}
        </select>
        <div className="cat-hint">{protectedPosition ? 'Chức vụ hệ thống: không đổi role mặc định.' : ROLE_HINT}</div>
      </div>
      {editing && (
        <label className="cat-pos" style={{ padding: 0 }}>
          <input type="checkbox" checked={active} disabled={protectedPosition} onChange={(e) => setActive(e.target.checked)} />
          <span>Đang sử dụng (bỏ chọn = ngừng sử dụng: không chọn mới được, người đang giữ vẫn giữ nguyên)</span>
        </label>
      )}
      {!editing && (
        <div className="form-group">
          <label className="form-label">Thuộc phòng ban</label>
          <div className="cat-pos-list" style={{ maxHeight: '160px', border: '1px solid var(--border-default)', borderRadius: 6, padding: 4 }}>
            {departments.filter((d) => d.is_active).map((d) => (
              <label key={d.department_id} className="cat-pos">
                <input type="checkbox" checked={picked.includes(d.department_id)}
                  onChange={() => setPicked((prev) => prev.includes(d.department_id) ? prev.filter((x) => x !== d.department_id) : [...prev, d.department_id])} />
                <span>{d.department_name}</span>
              </label>
            ))}
          </div>
          <div className="cat-hint">Có thể gán sau ở tab "Chức vụ theo phòng ban".</div>
        </div>
      )}
    </Shell>
  )
}

export function DepartmentDialog({ department, positions, onClose, onSaved }: {
  /** Không truyền = thêm mới */
  department?: CatalogDepartment
  positions: CatalogPosition[]
  onClose: () => void
  onSaved: (d: CatalogDepartment) => void
}) {
  const editing = Boolean(department)
  const [code, setCode] = useState('')
  const [name, setName] = useState(department?.department_name ?? '')
  const [active, setActive] = useState(department?.is_active ?? true)
  const [picked, setPicked] = useState<number[]>([])
  const [busy, setBusy] = useState(false)

  const save = async () => {
    setBusy(true)
    try {
      if (!name.trim() || (!editing && !code.trim())) throw new Error('Vui lòng nhập đủ mã và tên phòng ban')
      const saved = department
        ? await catalogApi.updateDepartment(department.department_id, { department_name: name.trim(), is_active: active })
        : await catalogApi.createDepartment({ department_code: code.trim().toUpperCase(), department_name: name.trim(), position_ids: picked })
      toast.success(editing ? 'Đã lưu phòng ban' : 'Đã thêm phòng ban')
      onSaved(saved)
    } catch (err: any) {
      toast.error(err?.message || 'Không lưu được phòng ban')
      setBusy(false)
    }
  }

  return (
    <Shell title={editing ? `Sửa phòng ban: ${department!.department_name}` : 'Thêm phòng ban mới'} icon={Icons.building}
      busy={busy} onClose={onClose}
      footer={<>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={busy}>Hủy</button>
        <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>{busy ? Icons.loader : Icons.check} Lưu</button>
      </>}>
      {!editing && (
        <div className="form-group">
          <label className="form-label">Mã phòng ban *</label>
          <input className="form-input" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="VD: LEGAL" />
          <div className="cat-hint">Chữ in hoa, số, gạch dưới; không đổi được sau khi tạo.</div>
        </div>
      )}
      <div className="form-group">
        <label className="form-label">Tên phòng ban *</label>
        <input className="form-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="VD: Phòng Pháp chế" />
      </div>
      {editing ? (
        <label className="cat-pos" style={{ padding: 0 }}>
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
          <span>Đang sử dụng (chỉ ngừng được khi không còn nhân viên thuộc phòng ban)</span>
        </label>
      ) : (
        <div className="form-group">
          <label className="form-label">Chức vụ thuộc phòng ban</label>
          <div className="cat-pos-list" style={{ maxHeight: '180px', border: '1px solid var(--border-default)', borderRadius: 6, padding: 4 }}>
            {positions.filter((p) => p.is_active).map((p) => (
              <label key={p.position_id} className="cat-pos">
                <input type="checkbox" checked={picked.includes(p.position_id)}
                  onChange={() => setPicked((prev) => prev.includes(p.position_id) ? prev.filter((x) => x !== p.position_id) : [...prev, p.position_id])} />
                <span>{p.position_name}</span>
              </label>
            ))}
          </div>
          <div className="cat-hint">Có thể gán sau ở tab "Chức vụ theo phòng ban".</div>
        </div>
      )}
    </Shell>
  )
}
