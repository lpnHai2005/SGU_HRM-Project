import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Icons } from '../components/common/Icons'
import { EmptyState } from '../components/common/EmptyState'
import { TablePagination } from '../components/common/TablePagination'
import { DatePicker } from '../components/common/DatePicker'
import { EmployeeWorkHistory } from '../components/EmployeeWorkHistory'
import { canAccessPath } from '../constants/navigation'
import { ContractHistory } from '../components/ContractHistory'
import { getInitials, getRoleFromUser, formatDate, formatCurrency } from '../utils/formatters'
import type { Employee, EmployeeCreate, Lookups } from '../types'
import { PromotionRequestForm } from '../components/PromotionRequestForm'
import { DepartmentPositionPicker, rangeLabel } from '../components/DepartmentPositionPicker'
import type { OrgCatalog, PositionSalaryRange, PromotionDepartment } from '../types/promotion'
import { EMPTY_ADDRESS, composeAddress, parseAddress, type AddressParts } from '../utils/address'
import {
  AdvancedSearchFilterBar,
  EmployeeAdvancedSearchModal,
  EMPLOYMENT_STATUS_OPTIONS,
  SEARCH_FIELDS,
  type SearchCondition,
  type Province,
} from '../components/EmployeeAdvancedSearchModal'
import './OvertimeApprovalsPanel.css'
import './EmployeeForm.css'

// Payload gửi backend: phép "in" gửi danh sách trong value
const toSearchPayload = (cond: SearchCondition) => ({
  join: cond.join,
  not: cond.not,
  field: cond.field,
  op: cond.op,
  value: cond.op === 'in' ? cond.values : cond.value,
  value2: cond.value2,
})
type AddressField = 'permanent_address' | 'current_address'

export interface EmployeeListPageProps {
  user: any
}

type ModalMode = 'add' | 'edit' | 'promote'
type ConfirmAction = 'add' | 'edit' | null

export function EmployeeListPage({ user }: EmployeeListPageProps) {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const role = getRoleFromUser(user)
  const canFilterStore = role !== 'STORE_MANAGER'
  const canViewAttendance = canAccessPath('/attendance', user)
  const canViewPayroll = canAccessPath('/payroll', user)
  const [employees, setEmployees] = useState<Employee[]>([])
  const [searchTerm, setSearchTerm] = useState(() => searchParams.get('search') || '')
  const [filterStatus, setFilterStatus] = useState('all')
  const [filterStore, setFilterStore] = useState<number | null>(() => {
    const value = Number(searchParams.get('store_id'))
    return Number.isSafeInteger(value) && value > 0 ? value : null
  })
  const [filterPosition, setFilterPosition] = useState<number | null>(null)
  const [advancedSearch, setAdvancedSearch] = useState<SearchCondition[]>([])
  const [searchMatchMode, setSearchMatchMode] = useState<'AND' | 'OR'>('AND')
  const [showAdvancedModal, setShowAdvancedModal] = useState(false)
  const [provinces, setProvinces] = useState<Province[]>([])
  const [addressParts, setAddressParts] = useState<Record<AddressField, AddressParts>>({
    permanent_address: EMPTY_ADDRESS,
    current_address: EMPTY_ADDRESS,
  })
  const [isLoading, setIsLoading] = useState(true)

  const [profileId, setProfileId] = useState<number | null>(null)
  const [profileSection, setProfileSection] = useState<'profile' | 'contracts' | 'history'>('profile')
  const deepLinkEmployeeId = Number(searchParams.get('employee_id'))
  const urlEmployeeId = Number.isSafeInteger(deepLinkEmployeeId) && deepLinkEmployeeId > 0 ? deepLinkEmployeeId : null
  const handledEmpDeepLinkRef = useRef<number | null>(null)
  const profileEmployee = employees.find(emp => emp.employee_id === profileId)
  const profileHeadingRef = useRef<HTMLHeadingElement>(null)
  const profileContentRef = useRef<HTMLDivElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const returnFocusRef = useRef<number | null>(null)
  const [modalMode, setModalMode] = useState<ModalMode | null>(null)
  const [selectedEmployee, setSelectedEmployee] = useState<Employee | null>(null)

  useEffect(() => {
    if (profileId !== null) {
      profileHeadingRef.current?.focus({ preventScroll: true })
      profileHeadingRef.current?.scrollIntoView({ block: 'nearest' })
    } else if (returnFocusRef.current !== null) {
      listRef.current?.querySelector<HTMLElement>(`[data-profile-trigger="${returnFocusRef.current}"]`)?.focus()
      returnFocusRef.current = null
    }
  }, [profileId])

  useEffect(() => {
    profileContentRef.current?.scrollTo({ top: 0 })
  }, [profileId, profileSection])

  // Tự mở Subform hồ sơ nhân viên khi nhảy deep-link từ trang Báo cáo (?employee_id=...)
  useEffect(() => {
    if (!urlEmployeeId || isLoading || employees.length === 0) return
    if (handledEmpDeepLinkRef.current === urlEmployeeId) return
    const target = employees.find(emp => emp.employee_id === urlEmployeeId)
    if (target) {
      handledEmpDeepLinkRef.current = urlEmployeeId
      setProfileSection('profile')
      setProfileId(target.employee_id)
    }
  }, [urlEmployeeId, isLoading, employees])

  // Confirmation modal
  const [confirmAction, setConfirmAction] = useState<ConfirmAction>(null)
  const [confirmMessage, setConfirmMessage] = useState('')

  // Lookups for dropdowns
  const [lookups, setLookups] = useState<Lookups | null>(null)
  const advancedSearchFields = useMemo(() => SEARCH_FIELDS.map(field => {
    if (field.key === 'department_code') {
      const options = lookups?.departments.map(department => ({
        value: department.department_code,
        label: department.department_name,
      }))
      return { ...field, options }
    }
    if (field.key === 'position_code') {
      const options = lookups?.positions.map(position => ({
        value: position.position_code,
        label: position.position_name,
      }))
      return { ...field, options }
    }
    return field
  }), [lookups])

  // Danh mục phòng ban - chức vụ - khung lương cho form thêm nhân viên
  const [orgCatalog, setOrgCatalog] = useState<OrgCatalog | null>(null)
  const [orgCatalogError, setOrgCatalogError] = useState('')

  useEffect(() => {
    if (modalMode !== 'add') return
    let cancelled = false
    setOrgCatalog(null)
    setOrgCatalogError('')
    import('../services/api')
      .then(({ employeeApi }) => employeeApi.getOrgCatalog())
      .then((catalog) => { if (!cancelled) setOrgCatalog(catalog) })
      .catch((err: any) => { if (!cancelled) setOrgCatalogError(err?.message || 'Không tải được danh mục phòng ban, chức vụ') })
    return () => { cancelled = true }
  }, [modalMode])

  // Form state
  const [formData, setFormData] = useState<EmployeeCreate>({
    first_name: '',
    last_name: '',
    gender: 'MALE',
    dob: '',
    identity_card: '',
    phone: '',
    personal_email: '',
    company_email: '',
    permanent_address: '',
    current_address: '',
    store_id: undefined,
    department_id: undefined,
    position_id: undefined,
    education_level_id: undefined,
    join_date: new Date().toISOString().split('T')[0],
    employment_status: 'PROBATION',
    bank_account_number: '',
    bank_name: '',
    basic_salary: undefined,
  })


  // Error and loading states for forms
  const [formError, setFormError] = useState('')
  const [formLoading, setFormLoading] = useState(false)

  // Toast notification
  const [toast, setToast] = useState<{ type: 'success' | 'error'; message: string } | null>(null)
  const toastTimeoutRef = useRef<number | null>(null)

  const showToast = useCallback((type: 'success' | 'error', message: string) => {
    if (toastTimeoutRef.current) clearTimeout(toastTimeoutRef.current)
    setToast({ type, message })
    toastTimeoutRef.current = window.setTimeout(() => setToast(null), 3000)
  }, [])


  const [pageSize, setPageSize] = useState(20)
  const [pagination, setPagination] = useState({ key: '', page: 1 })
  const [employeeTotal, setEmployeeTotal] = useState(0)
  const [resultPage, setResultPage] = useState(1)
  const employeeLoad = useRef(0)
  const storeFilter = canFilterStore ? filterStore : null
  const filterKey = JSON.stringify([storeFilter, filterStatus, filterPosition, searchTerm, advancedSearch])
  const page = pagination.key === filterKey ? pagination.page : 1

  const fetchEmployees = useCallback(async (sharePending = false) => {
    const load = ++employeeLoad.current
    setIsLoading(true)
    try {
      const { employeeApi } = await import('../services/api')
      const result = await employeeApi.getPage({
        page, page_size: pageSize,
        store_id: storeFilter || undefined,
        status: filterStatus === 'all' ? undefined : filterStatus,
        position_id: filterPosition || undefined,
        search: searchTerm || undefined,
        conditions: advancedSearch.length ? JSON.stringify(advancedSearch.map(toSearchPayload)) : undefined,
      }, sharePending)
      if (load !== employeeLoad.current) return
      const nextEmployees = result.data || []
      setEmployees(nextEmployees)
      setProfileId(current => nextEmployees.some(emp => emp.employee_id === current) ? current : null)
      setEmployeeTotal(result.total)
      setResultPage(result.page)
    } catch (err: any) {
      if (load !== employeeLoad.current) return
      console.error('Error fetching employees:', err)
      setEmployees([])
      setEmployeeTotal(0)
      setResultPage(1)
      if (advancedSearch.length) showToast('error', err?.message || 'Điều kiện tìm kiếm nâng cao không hợp lệ')
    } finally {
      if (load === employeeLoad.current) setIsLoading(false)
    }
  }, [page, pageSize, storeFilter, filterStatus, filterPosition, searchTerm, advancedSearch, showToast])

  const fetchLookups = useCallback(async () => {
    try {
      const { employeeApi } = await import('../services/api')
      const data = await employeeApi.getLookups()
      setLookups(data)
    } catch (err) {
      console.error('Error fetching lookups:', err)
    }
  }, [])

  useEffect(() => {
    void fetchEmployees(true)
    return () => { employeeLoad.current++ }
  }, [fetchEmployees])

  useEffect(() => {
    void fetchLookups()
  }, [fetchLookups])

  useEffect(() => {
    setPagination(previous => previous.key === filterKey ? previous : { key: filterKey, page: 1 })
  }, [filterKey])

  useEffect(() => {
    const needsAddressOptions = showAdvancedModal || modalMode === 'add' || modalMode === 'edit'
    if (!needsAddressOptions || provinces.length) return
    fetch('/data/province.json')
      .then(response => { if (!response.ok) throw new Error('Không tải được dữ liệu địa chỉ'); return response.json() })
      .then((data: Province[]) => setProvinces(data))
      .catch(err => console.error('Error fetching provinces:', err))
  }, [showAdvancedModal, modalMode, provinces.length])


  const clearAdvancedSearch = () => {
    setAdvancedSearch([])
  }



  // ADMIN chỉ xem; thêm/sửa/cho thôi việc dành cho HR và Giám đốc.
  const canView = role === 'ADMIN' || role === 'HR_MANAGER' || role === 'DIRECTOR'
  const canManage = role === 'HR_MANAGER' || role === 'DIRECTOR'
  // Chức vụ Giám đốc / phòng Ban Giám đốc: chỉ DIRECTOR được gán (backend cũng chặn)
  const canAssignBoard = role === 'DIRECTOR'

  const openProfile = (employeeId: number) => {
    if (employeeId === profileId) {
      profileHeadingRef.current?.focus()
      return
    }
    setProfileSection('profile')
    setProfileId(employeeId)
  }

  const closeProfile = () => {
    returnFocusRef.current = profileId
    setProfileId(null)
  }

  // Modal handlers
  const openModal = (mode: ModalMode, employee?: Employee) => {
    setModalMode(mode)
    setSelectedEmployee(employee || null)
    setFormError('')
    setAddressParts({
      permanent_address: mode === 'edit' && employee ? parseAddress(employee.permanent_address) : EMPTY_ADDRESS,
      current_address: mode === 'edit' && employee ? parseAddress(employee.current_address) : EMPTY_ADDRESS,
    })

    if (mode === 'add') {
      setFormData({
        first_name: '',
        last_name: '',
        gender: 'MALE',
        dob: '',
        identity_card: '',
        phone: '',
        personal_email: '',
        company_email: '',
        permanent_address: '',
        current_address: '',
        store_id: user?.store_id || undefined,
        department_id: undefined,
        position_id: undefined,
        education_level_id: undefined,
        join_date: new Date().toISOString().split('T')[0],
        employment_status: 'PROBATION',
        bank_account_number: '',
        bank_name: '',
        basic_salary: undefined,
      })
    } else if (mode === 'edit' && employee) {
      setFormData({
        first_name: employee.first_name,
        last_name: employee.last_name,
        gender: employee.gender || 'MALE',
        dob: employee.dob || '',
        identity_card: employee.identity_card || '',
        phone: employee.phone || '',
        personal_email: employee.personal_email || '',
        company_email: employee.company_email || '',
        permanent_address: employee.permanent_address || '',
        current_address: employee.current_address || '',
        store_id: employee.store_id || undefined,
        department_id: employee.department_id || undefined,
        position_id: employee.position_id || undefined,
        education_level_id: employee.education_level_id || undefined,
        join_date: employee.join_date || '',
        employment_status: employee.employment_status || 'ACTIVE',
        bank_account_number: employee.bank_account_number || '',
        bank_name: employee.bank_name || '',
        basic_salary: employee.basic_salary || 8000000,
      })
    }
  }

  const closeModal = () => {
    setModalMode(null)
    setSelectedEmployee(null)
    setFormError('')
    profileHeadingRef.current?.focus({ preventScroll: true })
  }

  // Confirmation handlers
  const requestConfirm = (action: ConfirmAction, message: string) => {
    setConfirmAction(action)
    setConfirmMessage(message)
  }

  const cancelConfirm = () => {
    setConfirmAction(null)
    setConfirmMessage('')
  }

  // Form handlers
  const handleInputChange = (field: keyof EmployeeCreate, value: any) => {
    setFormData(prev => ({ ...prev, [field]: value }))
  }

  const updateAddress = (field: AddressField, patch: Partial<AddressParts>) => {
    const next = { ...addressParts[field], ...patch }
    setAddressParts(prev => ({ ...prev, [field]: next }))
    handleInputChange(field, composeAddress(next))
  }

  // Trả về thông báo lỗi nếu địa chỉ không khớp danh mục province.json
  const getAddressError = (field: AddressField, label: string, required: boolean) => {
    const address = addressParts[field]
    if (!required && !address.street.trim() && !address.ward && !address.province) return ''
    if (!provinces.length) return 'Chưa tải được danh mục tỉnh/phường, vui lòng tải lại trang'
    const province = provinces.find(item => item.name === address.province)
    if (!province) return `Vui lòng chọn Tỉnh/Thành phố cho ${label}`
    if (!province.wards.some(ward => ward.name === address.ward)) return `Vui lòng chọn Phường/Xã cho ${label}`
    return ''
  }

  const validateAddresses = () =>
    getAddressError('permanent_address', 'địa chỉ thường trú', false) ||
    getAddressError('current_address', 'địa chỉ hiện tại', true)

  const renderAddressFields = (field: AddressField, label: string, required: boolean) => {
    const address = addressParts[field]
    const selectedProvince = provinces.find(item => item.name === address.province)
    const wards = selectedProvince?.wards || []
    return (
      <div className="form-group">
        <label className="form-label">
          {label} {required && <span style={{ color: 'red' }}>*</span>}
        </label>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
          <select
            className="form-select"
            aria-label={`${label} - Tỉnh/Thành phố`}
            value={address.province}
            onChange={(e) => updateAddress(field, { province: e.target.value, ward: '' })}
          >
            <option value="">-- Tỉnh/Thành phố --</option>
            {address.province && !selectedProvince && <option value={address.province}>{address.province} (không hợp lệ)</option>}
            {provinces.map(item => <option key={item.code} value={item.name}>{item.name}</option>)}
          </select>
          <select
            className="form-select"
            aria-label={`${label} - Phường/Xã`}
            value={address.ward}
            disabled={!selectedProvince}
            onChange={(e) => updateAddress(field, { ward: e.target.value })}
          >
            <option value="">-- Phường/Xã --</option>
            {address.ward && !wards.some(ward => ward.name === address.ward) && <option value={address.ward}>{address.ward} (không hợp lệ)</option>}
            {wards.map(ward => <option key={ward.code} value={ward.name}>{ward.name}</option>)}
          </select>
        </div>
        <input
          type="text"
          className="form-input"
          style={{ marginTop: '8px' }}
          aria-label={`${label} - Số nhà, tên đường`}
          value={address.street}
          onChange={(e) => updateAddress(field, { street: e.target.value })}
          placeholder="Số nhà, tên đường (VD: 123 Nguyễn Huệ)"
        />
      </div>
    )
  }


  // Direct submit (called after confirmation)
  const executeAdd = async () => {
    setFormLoading(true)
    setFormError('')

    try {
      const { employeeApi } = await import('../services/api')
      await employeeApi.create(formData)
      closeModal()
      cancelConfirm()
      fetchEmployees()
      showToast('success', 'Thêm nhân viên thành công!')
    } catch (err: any) {
      setFormError(err.message || 'Lỗi khi thêm nhân viên')
    } finally {
      setFormLoading(false)
    }
  }

  const executeEdit = async () => {
    if (!selectedEmployee) return

    setFormLoading(true)
    setFormError('')

    try {
      const { employeeApi } = await import('../services/api')
      const cleanedData: any = { ...formData }
      delete cleanedData.basic_salary
      if (!cleanedData.dob) delete cleanedData.dob
      if (!cleanedData.join_date) delete cleanedData.join_date
      // Chức vụ / phòng ban / cửa hàng chỉ đổi qua "Thăng chức / Điều chuyển"
      delete cleanedData.store_id
      delete cleanedData.department_id
      delete cleanedData.position_id
      if (!cleanedData.education_level_id) delete cleanedData.education_level_id

      console.log('[DEBUG] PUT /employees/', selectedEmployee.employee_id)
      console.log('[DEBUG] Update payload:', cleanedData)
      await employeeApi.update(selectedEmployee.employee_id, cleanedData)
      console.log('[DEBUG] Update success')
      closeModal()
      cancelConfirm()
      fetchEmployees()
      showToast('success', 'Cập nhật nhân viên thành công!')
    } catch (err: any) {
      console.error('[DEBUG] Update error:', err)
      setFormError(err.message || 'Lỗi khi cập nhật nhân viên')
    } finally {
      setFormLoading(false)
    }
  }


  const pickDepartment = (department: PromotionDepartment) => {
    setFormData(prev => {
      const keep = prev.position_id != null && department.position_ids.includes(prev.position_id)
      return keep
        ? { ...prev, department_id: department.department_id }
        : { ...prev, department_id: department.department_id, position_id: undefined, store_id: undefined, basic_salary: undefined }
    })
  }

  // Chọn chức vụ: khối văn phòng không gắn cửa hàng; lương mặc định = mức tối thiểu của khung
  const pickPosition = (position: PositionSalaryRange) => {
    setFormData(prev => ({
      ...prev,
      position_id: position.position_id,
      store_id: position.is_store_role ? prev.store_id : undefined,
      basic_salary: position.base_salary_min != null ? Number(position.base_salary_min) : prev.basic_salary,
    }))
  }

  const validateEmployeeForm = (mode: 'add' | 'edit'): string => {
    if (!formData.last_name?.trim() || !formData.first_name?.trim()) return 'Vui lòng nhập họ và tên'
    if (!formData.dob) return 'Vui lòng nhập ngày sinh'
    if (!formData.identity_card?.trim()) return 'Vui lòng nhập số CCCD'
    if (!formData.phone?.trim()) return 'Vui lòng nhập số điện thoại'
    if (!formData.company_email?.trim()) return 'Vui lòng nhập email công ty'
    const addressError = validateAddresses()
    if (addressError) return addressError
    if (!formData.education_level_id) return 'Vui lòng chọn trình độ'
    if (!formData.join_date) return 'Vui lòng nhập ngày vào làm'
    if (mode === 'add') {
      const position = orgCatalog?.positions.find(p => p.position_id === formData.position_id)
      if (!formData.department_id) return 'Vui lòng chọn phòng ban'
      if (!position) return 'Vui lòng chọn chức vụ thuộc phòng ban'
      if (position.is_store_role && !formData.store_id) return 'Chức vụ khối cửa hàng cần chọn cửa hàng'
      const salary = formData.basic_salary
      if (salary == null || !Number.isFinite(salary) || salary < 0) return 'Vui lòng nhập lương cơ bản của hợp đồng đầu tiên'
      const { base_salary_min: low, base_salary_max: high } = position
      if ((low != null && salary < Number(low)) || (high != null && salary > Number(high))) {
        return `Lương phải nằm trong khung lương của chức vụ: ${rangeLabel(position)}`
      }
    }
    return ''
  }

  // Triggers that show confirm dialog first
  const handleSubmitAdd = () => {
    const problem = validateEmployeeForm('add')
    if (problem) {
      setFormError(problem)
      return
    }
    requestConfirm('add', `Xác nhận thêm nhân viên mới "${formData.last_name} ${formData.first_name}"?`)
  }

  const handleSubmitEdit = () => {
    if (!selectedEmployee) return
    const problem = validateEmployeeForm('edit')
    if (problem) {
      setFormError(problem)
      return
    }
    requestConfirm('edit', `Xác nhận cập nhật thông tin nhân viên "${selectedEmployee.full_name}"?`)
  }


  const handleConfirm = () => {
    switch (confirmAction) {
      case 'add': executeAdd(); break
      case 'edit': executeEdit(); break
    }
  }

  const getStatusClass = (status: string | null | undefined) => {
    switch (status) {
      case 'ACTIVE': return 'running'
      case 'PROBATION': return 'paused'
      case 'ON_LEAVE': return 'info'
      case 'TERMINATED': return 'rejected'
      case 'RESIGNED': return 'rejected'
      default: return ''
    }
  }

  const getStatusText = (status: string | null | undefined) =>
    EMPLOYMENT_STATUS_OPTIONS.find(option => option.value === status)?.label ?? (status || 'N/A')

  const renderAddEditModal = (mode: 'add' | 'edit') => {
    const isEdit = mode === 'edit'
    const selectedPosition = orgCatalog?.positions.find(p => p.position_id === formData.position_id)
    const isStoreRole = Boolean(selectedPosition?.is_store_role)
    const salaryRange = rangeLabel(selectedPosition)
    const canProposeChange = isEdit && ['ACTIVE', 'PROBATION', 'ON_LEAVE'].includes(selectedEmployee?.employment_status || '')
    const req = <span className="ef-req">*</span>

    return (
      <div className="modal-body ef-form">
        {formError && (
          <div className="alert alert-error">
            {formError}
          </div>
        )}

        <section className="ef-section">
          <h4 className="ef-section-title">{Icons.user} Thông tin cá nhân</h4>
          <div className="ef-grid">
            <div className="form-group">
              <label className="form-label">Họ {req}</label>
              <input type="text" className="form-input" value={formData.last_name}
                onChange={(e) => handleInputChange('last_name', e.target.value)} placeholder="VD: Nguyễn" />
            </div>
            <div className="form-group">
              <label className="form-label">Tên đệm và tên {req}</label>
              <input type="text" className="form-input" value={formData.first_name}
                onChange={(e) => handleInputChange('first_name', e.target.value)} placeholder="VD: Văn An" />
            </div>
          </div>
          <div className="ef-section-sub">
            {formData.last_name?.trim() && formData.first_name?.trim()
              ? <>Họ tên đầy đủ: <strong>{`${formData.last_name.trim()} ${formData.first_name.trim()}`}</strong></>
              : 'Họ chỉ nhập họ (VD: Nguyễn); tên đệm nhập cùng tên (VD: Văn An).'}
          </div>
          <div className="ef-grid">
            <div className="form-group">
              <label className="form-label">Giới tính</label>
              <div className="ef-seg" role="radiogroup" aria-label="Giới tính">
                {[['MALE', 'Nam'], ['FEMALE', 'Nữ']].map(([value, label]) => (
                  <button key={value} type="button" aria-pressed={(formData.gender || 'MALE') === value}
                    onClick={() => handleInputChange('gender', value)}>{label}</button>
                ))}
              </div>
            </div>
            <div className="form-group">
              <DatePicker editable label="Ngày sinh" required value={formData.dob || ''}
                onChange={value => handleInputChange('dob', value)} />
            </div>
            <div className="form-group">
              <label className="form-label">Số CCCD {req}</label>
              <input type="text" className="form-input" value={formData.identity_card || ''}
                onChange={(e) => handleInputChange('identity_card', e.target.value)} placeholder="012345678901" />
            </div>
          </div>
          <div className="ef-grid">
            <div className="form-group">
              <label className="form-label">Số điện thoại {req}</label>
              <input type="tel" className="form-input" value={formData.phone || ''}
                onChange={(e) => handleInputChange('phone', e.target.value)} placeholder="0901234567" />
            </div>
            <div className="form-group">
              <label className="form-label">Email cá nhân</label>
              <input type="email" className="form-input" value={formData.personal_email || ''}
                onChange={(e) => handleInputChange('personal_email', e.target.value)} placeholder="email@gmail.com" />
            </div>
          </div>
        </section>

        <section className="ef-section">
          <h4 className="ef-section-title">{Icons.mapPin} Địa chỉ</h4>
          {renderAddressFields('permanent_address', 'Địa chỉ thường trú', false)}
          {renderAddressFields('current_address', 'Địa chỉ hiện tại', true)}
        </section>

        <section className="ef-section">
          <h4 className="ef-section-title">{Icons.briefcase} Vị trí công việc</h4>
          {isEdit ? (
            <div className="ef-org">
              <div className="ef-current">
                <div className="ef-chip"><small>Phòng ban</small><strong>{selectedEmployee?.department_name || '--'}</strong></div>
                <div className="ef-chip"><small>Chức vụ</small><strong>{selectedEmployee?.position_name || '--'}</strong></div>
                <div className="ef-chip"><small>Cửa hàng</small><strong>{selectedEmployee?.store_name || 'Không gắn cửa hàng'}</strong></div>
              </div>
              <div className="ef-org-actions">
                <span>Phòng ban, chức vụ, cửa hàng và lương chỉ thay đổi qua đề xuất để có số quyết định, phụ lục hợp đồng và lịch sử.</span>
                {canProposeChange && selectedEmployee && (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => openModal('promote', selectedEmployee)}>
                    {Icons.trendingUp} Lập đề xuất thăng chức / điều chuyển
                  </button>
                )}
              </div>
            </div>
          ) : orgCatalogError ? (
            <div className="alert alert-error" style={{ margin: 0 }}>{orgCatalogError}</div>
          ) : !orgCatalog ? (
            <div className="pr-empty">Đang tải danh mục phòng ban và chức vụ...</div>
          ) : (
            <div className="ef-org">
              <DepartmentPositionPicker
                departments={orgCatalog.departments} positions={orgCatalog.positions}
                departmentId={formData.department_id ?? ''} positionId={formData.position_id ?? ''}
                disabled={formLoading} onDepartmentChange={pickDepartment} onPositionChange={pickPosition}
              />
              <div className="pr-step" data-disabled={!formData.position_id} data-done={Boolean(formData.position_id) && (!isStoreRole || Boolean(formData.store_id))}>
                <div className="pr-step-title"><span className="pr-step-no">3</span>Cửa hàng {isStoreRole && req}</div>
                {!formData.position_id ? (
                  <div className="pr-empty">Chọn chức vụ trước: chức vụ khối cửa hàng cần chọn cửa hàng, khối văn phòng thì không.</div>
                ) : isStoreRole ? (
                  <select className="form-select" value={formData.store_id || ''}
                    onChange={(e) => handleInputChange('store_id', e.target.value ? Number(e.target.value) : undefined)}>
                    <option value="">-- Chọn cửa hàng --</option>
                    {lookups?.stores?.map(store => (
                      <option key={store.store_id} value={store.store_id}>{store.store_name} ({store.district})</option>
                    ))}
                  </select>
                ) : (
                  <div className="pr-note info">Chức vụ khối văn phòng không gắn với cửa hàng nào.</div>
                )}
              </div>
              <div className="pr-step" data-disabled={!formData.position_id}>
                <div className="pr-step-title"><span className="pr-step-no">4</span>Lương cơ bản hợp đồng đầu tiên (VNĐ) {req}</div>
                <input type="number" className="form-input" min={0} step={100000} value={formData.basic_salary ?? ''}
                  disabled={!formData.position_id}
                  onChange={(e) => handleInputChange('basic_salary', e.target.value === '' ? undefined : Number(e.target.value))} />
                {formData.basic_salary != null && <small className="pr-field-hint">= {formatCurrency(formData.basic_salary)}</small>}
                {salaryRange && <small className="pr-field-hint">Khung lương chức vụ: {salaryRange}</small>}
                <span className="ef-contract-note">Hệ thống tự tạo hợp đồng nháp (thời hạn 1 năm) với mức lương này để HR rà soát và kích hoạt.</span>
              </div>
            </div>
          )}
        </section>

        <section className="ef-section">
          <h4 className="ef-section-title">{Icons.clipboardList} Hồ sơ công việc</h4>
          <div className="ef-grid">
            <div className="form-group">
              <label className="form-label">Trình độ {req}</label>
              <select className="form-select" value={formData.education_level_id || ''}
                onChange={(e) => handleInputChange('education_level_id', e.target.value ? Number(e.target.value) : undefined)}>
                <option value="">-- Chọn trình độ --</option>
                {lookups?.education_levels?.map(edu => (
                  <option key={edu.education_level_id} value={edu.education_level_id}>{edu.level_name}</option>
                ))}
              </select>
            </div>
            <div className="form-group">
              <DatePicker editable label="Ngày vào làm" required value={formData.join_date || ''}
                onChange={value => handleInputChange('join_date', value)} />
            </div>
            <div className="form-group">
              <label className="form-label">Trạng thái</label>
              <select className="form-select" value={formData.employment_status || 'PROBATION'}
                onChange={(e) => handleInputChange('employment_status', e.target.value)}
                disabled={isEdit && ['RESIGNED', 'TERMINATED'].includes(selectedEmployee?.employment_status || '')}>
                <option value="PROBATION">Thử việc</option>
                <option value="ACTIVE">Đang làm việc</option>
                {isEdit && <>
                  <option value="ON_LEAVE">Nghỉ thai sản</option>
                  {/* Thôi việc đi qua quy trình nghỉ việc; chỉ hiển thị khi hồ sơ đã ở trạng thái này */}
                  <option value="RESIGNED" disabled>Đã nghỉ việc</option>
                  <option value="TERMINATED" disabled>{getStatusText('TERMINATED')}</option>
                </>}
              </select>
            </div>
          </div>
          <div className="form-group">
            <label className="form-label">Email công ty {req}</label>
            <input type="email" className="form-input" value={formData.company_email || ''}
              onChange={(e) => handleInputChange('company_email', e.target.value)} placeholder="nv.so@techzone.vn" />
          </div>
        </section>

        <section className="ef-section">
          <h4 className="ef-section-title">{Icons.wallet} Tài khoản ngân hàng</h4>
          <div className="ef-grid">
            <div className="form-group">
              <label className="form-label">Ngân hàng</label>
              <input type="text" className="form-input" value={formData.bank_name || ''}
                onChange={(e) => handleInputChange('bank_name', e.target.value)} placeholder="Vietcombank" />
            </div>
            <div className="form-group">
              <label className="form-label">Số tài khoản</label>
              <input type="text" className="form-input" value={formData.bank_account_number || ''}
                onChange={(e) => handleInputChange('bank_account_number', e.target.value)} placeholder="1234567890" />
            </div>
          </div>
        </section>

        <div className="modal-footer">
          <button className="btn btn-secondary" onClick={closeModal}>
            Hủy bỏ
          </button>
          <button
            className="btn btn-primary"
            onClick={isEdit ? handleSubmitEdit : handleSubmitAdd}
            disabled={formLoading}
          >
            Tiếp tục
          </button>
        </div>
      </div>
    )
  }

  const renderPromoteModal = () => {
    if (!selectedEmployee) return null

    return (
      <PromotionRequestForm
        employee={selectedEmployee}
        lookups={lookups}
        canAssignBoard={canAssignBoard}
        onCancel={closeModal}
        onOpenRequest={(requestId) => {
          closeModal()
          navigate(`/promotions?request=${requestId}`)
        }}
        onSubmitted={(result) => {
          closeModal()
          fetchEmployees()
          showToast(
            'success',
            result.auto_approved
              ? 'Đã gửi đề xuất và lập phụ lục hợp đồng. Vào "Đề xuất thăng chức" để in, ký và kích hoạt phụ lục.'
              : 'Đã gửi đề xuất, chờ Giám đốc duyệt.'
          )
        }}
      />
    )
  }

  const renderProfile = (emp: Employee) => {
    const canViewWork = canView || (role === 'STORE_MANAGER' && user?.store_id === emp.store_id)
    const canPromote = canManage && emp.employee_id !== user?.employee_id &&
      ['ACTIVE', 'PROBATION', 'ON_LEAVE'].includes(emp.employment_status || '')
    const canIntakeResignation = canManage && !['RESIGNED', 'TERMINATED'].includes(emp.employment_status || '')
    const fullName = emp.full_name || `${emp.last_name} ${emp.first_name}`
    const sectionLabel = {
      profile: 'Thông tin nhân viên',
      contracts: 'Hợp đồng lao động',
      history: 'Lịch sử công tác',
    }[profileSection]
    const groups: { title: string; fields: { label: string; value?: string | null; wide?: boolean }[] }[] = [
      {
        title: 'Công việc',
        fields: [
          { label: 'Cửa hàng', value: emp.store_name },
          { label: 'Phòng ban', value: emp.department_name },
          { label: 'Chức vụ', value: emp.position_name },
          { label: 'Ngày vào làm', value: formatDate(emp.join_date) },
          { label: 'Trình độ', value: emp.education_level_name },
          ...(canView && emp.resignation_date ? [{ label: 'Ngày thôi việc', value: formatDate(emp.resignation_date) }] : []),
        ],
      },
      {
        title: 'Liên hệ',
        fields: [
          { label: 'Điện thoại', value: emp.phone },
          { label: 'Email công ty', value: emp.company_email },
          { label: 'Email cá nhân', value: emp.personal_email },
          ...(canView
            ? [
                { label: 'Địa chỉ thường trú', value: emp.permanent_address, wide: true },
                { label: 'Địa chỉ hiện tại', value: emp.current_address, wide: true },
              ]
            : [{ label: 'Địa chỉ', value: emp.current_address || emp.permanent_address, wide: true }]),
        ],
      },
      {
        title: 'Thông tin cá nhân',
        fields: [
          { label: 'Ngày sinh', value: formatDate(emp.dob) },
          { label: 'Giới tính', value: emp.gender === 'MALE' ? 'Nam' : emp.gender === 'FEMALE' ? 'Nữ' : null },
          { label: 'CMND/CCCD', value: emp.identity_card },
          ...(canView ? [
            { label: 'Ngày cấp CCCD', value: formatDate(emp.identity_issued_date) },
            { label: 'Nơi cấp CCCD', value: emp.identity_issued_place },
          ] : []),
        ],
      },
      {
        title: canView ? 'Thanh toán, thuế và bảo hiểm' : 'Thanh toán',
        fields: [
          { label: 'Ngân hàng', value: emp.bank_name },
          { label: 'Số tài khoản', value: emp.bank_account_number },
          ...(canView ? [
            { label: 'Mã số thuế', value: emp.tax_code },
            { label: 'Mã BHXH', value: emp.insurance_code },
          ] : []),
        ],
      },
    ]

    return (
      <section id="employee-profile" className="card employee-profile" aria-labelledby="employee-profile-title">
        <header className="employee-profile-header">
          <button type="button" className="btn btn-secondary employee-profile-back" onClick={closeProfile}>
            {Icons.chevronLeft} Danh sách nhân viên
          </button>
          <div className="employee-profile-identity">
            <div className="table-user-avatar employee-profile-avatar" aria-hidden="true">
              {emp.avatar ? <img src={emp.avatar} alt="" /> : getInitials(fullName)}
            </div>
            <div className="employee-profile-person">
              <h2 id="employee-profile-title" ref={profileHeadingRef} tabIndex={-1}>{fullName}</h2>
              <div className="employee-profile-meta">
                <span className="table-cell-mono">{emp.employee_code || `NV-${emp.employee_id}`}</span>
                <span className={`badge-status ${getStatusClass(emp.employment_status)}`}>
                  {getStatusText(emp.employment_status)}
                </span>
              </div>
            </div>
            <button type="button" className="btn btn-secondary btn-icon employee-profile-close"
              onClick={closeProfile} aria-label="Đóng hồ sơ" title="Đóng hồ sơ">
              {Icons.x}
            </button>
          </div>
          {(canManage || canViewWork) && (
            <div className="employee-profile-actions">
              {canManage && (
                <button type="button" className="btn btn-primary btn-sm" onClick={() => openModal('edit', emp)}>
                  {Icons.edit} Sửa thông tin
                </button>
              )}
              {canPromote && (
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => openModal('promote', emp)}>
                  {Icons.trendingUp} Thăng chức / điều chuyển
                </button>
              )}
              {canViewWork && (
                <Link className="btn btn-secondary btn-sm" to={`/work-schedules?employee_id=${emp.employee_id}`}>
                  {Icons.calendar} Lịch làm việc
                </Link>
              )}
              {canViewWork && canViewAttendance && (
                <Link className="btn btn-secondary btn-sm" to={`/attendance?employee_id=${emp.employee_id}`}>
                  {Icons.clock} Bảng công
                </Link>
              )}
              {canViewWork && canViewPayroll && (
                <Link className="btn btn-secondary btn-sm" to={`/payroll?employee_id=${emp.employee_id}`}>
                  {Icons.wallet} Bảng lương
                </Link>
              )}
              {canIntakeResignation && (
                <Link className="btn btn-secondary btn-sm employee-profile-resignation" to="/resignations" state={{
                  intakeEmployee: {
                    employee_id: emp.employee_id,
                    employee_code: emp.employee_code,
                    full_name: emp.full_name,
                    last_name: emp.last_name,
                    first_name: emp.first_name,
                  },
                }}>
                  {Icons.clipboardList} Tiếp nhận đơn thôi việc
                </Link>
              )}
            </div>
          )}
        </header>

        <div className="employee-profile-sections" role="group" aria-label="Nội dung hồ sơ">
          <button type="button" aria-pressed={profileSection === 'profile'} aria-controls="employee-profile-content"
            onClick={() => setProfileSection('profile')}>{Icons.user} Thông tin</button>
          <button type="button" aria-pressed={profileSection === 'contracts'} aria-controls="employee-profile-content"
            onClick={() => setProfileSection('contracts')}>{Icons.fileText} Hợp đồng</button>
          <button type="button" aria-pressed={profileSection === 'history'} aria-controls="employee-profile-content"
            onClick={() => setProfileSection('history')}>{Icons.briefcase} Lịch sử công tác</button>
        </div>

        <div id="employee-profile-content" className="employee-profile-content" ref={profileContentRef}
          tabIndex={0} role="region" aria-label={sectionLabel}>
          {profileSection === 'profile' && groups.map(({ title, fields }) => (
            <section className="employee-profile-group" key={title}>
              <h3>{title}</h3>
              <dl>
                {fields.map(({ label, value, wide }) => (
                  <div key={label} className={wide ? 'employee-profile-address' : undefined}>
                    <dt>{label}</dt>
                    <dd>{value || '--'}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
          {profileSection === 'contracts' && (
            <>
              {canManage && (
                <Link className="btn btn-secondary btn-sm" to={`/contracts?search=${encodeURIComponent(emp.employee_code || '')}`}>
                  {Icons.fileText} Quản lý hợp đồng {Icons.chevronRight}
                </Link>
              )}
              <ContractHistory key={emp.employee_id} employeeId={emp.employee_id} canSeeSalary={canView} />
            </>
          )}
          {profileSection === 'history' && (
            <EmployeeWorkHistory key={emp.employee_id} employee={emp} canViewDecisions={canManage} />
          )}
        </div>
      </section>
    )
  }

  return (
    <div className="page-container">
      <div className={`employees-page${profileEmployee ? ' has-profile' : ''}`}>
        <div className="page-header employees-page-header">
          <div>
            <h1 className="page-title">Hồ sơ nhân sự</h1>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            <button className="btn btn-secondary btn-sm" onClick={() => fetchEmployees()}>
              {Icons.refresh} Làm mới
            </button>
            {canManage && (
              <button className="btn btn-primary btn-sm" onClick={() => openModal('add')}>
                {Icons.plus} Thêm nhân viên
              </button>
            )}
          </div>
        </div>

        <div className="employees-layout">
          <div ref={listRef} className="card employees-list">
            <div className="card-header">
              <div className="employees-filters">
                <div className="search-box">
                  <span className="search-icon">{Icons.search}</span>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="Tìm kiếm họ tên, mã NV, SĐT..."
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                  />
                </div>
                {canFilterStore && lookups?.stores && lookups.stores.length > 0 && (
                  <select
                    className="form-select"
                    value={filterStore || ''}
                    onChange={(e) => setFilterStore(e.target.value ? Number(e.target.value) : null)}
                    aria-label="Lọc theo cửa hàng"
                  >
                    <option value="">Tất cả cửa hàng</option>
                    {lookups.stores.map(store => (
                      <option key={store.store_id} value={store.store_id}>
                        {store.store_name}
                      </option>
                    ))}
                  </select>
                )}
                <select
                  className="form-select"
                  value={filterStatus}
                  onChange={(e) => setFilterStatus(e.target.value)}
                  aria-label="Lọc theo trạng thái"
                >
                  <option value="all">Tất cả trạng thái</option>
                  {EMPLOYMENT_STATUS_OPTIONS.map(({ value, label }) => (
                    <option key={value} value={value}>{label}</option>
                  ))}
                </select>
                {/* Bộ lọc chức vụ */}
                {lookups?.positions && lookups.positions.length > 0 && (
                  <select
                    className="form-select"
                    value={filterPosition || ''}
                    onChange={(e) => setFilterPosition(e.target.value ? Number(e.target.value) : null)}
                    aria-label="Lọc theo chức vụ"
                  >
                    <option value="">Tất cả chức vụ</option>
                    {lookups.positions.map(pos => (
                      <option key={pos.position_id} value={pos.position_id}>
                        {pos.position_name}
                      </option>
                    ))}
                  </select>
                )}
                <button
                  type="button"
                  className={`btn ${advancedSearch.length > 0 ? 'btn-primary' : 'btn-secondary'}`}
                  onClick={() => setShowAdvancedModal(true)}
                  title="Tìm kiếm nâng cao"
                >
                  {Icons.search}
                  <span>Tìm kiếm nâng cao</span>
                  {advancedSearch.length > 0 && (
                    <span className="search-count-badge">
                      {advancedSearch.length}
                    </span>
                  )}
                </button>
              </div>
            </div>

            <AdvancedSearchFilterBar
              conditions={advancedSearch}
              matchMode={searchMatchMode}
              fields={advancedSearchFields}
              onEdit={() => setShowAdvancedModal(true)}
              onClear={clearAdvancedSearch}
            />

            {isLoading ? (
              <div className="card-body" style={{ textAlign: 'center', padding: '40px' }}>
                <div style={{ marginBottom: '12px' }}>{Icons.loader}</div>
                Đang tải dữ liệu nhân sự...
              </div>
            ) : (
              <>
                <div className="table-container">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>NHÂN SỰ</th>
                        <th className="employees-table-extra" style={{ width: '85px' }}>MÃ NV</th>
                        <th className="employees-table-position">CHỨC VỤ</th>
                        <th className="employees-table-extra">CỬA HÀNG / PHÒNG BAN</th>
                        <th className="employees-table-extra" style={{ width: '160px' }}>LIÊN HỆ</th>
                        <th style={{ width: '130px', textAlign: 'center' }}>TRẠNG THÁI</th>
                        <th className="employees-table-extra" style={{ width: '105px' }}>NGÀY VÀO</th>
                        <th className="employees-table-chevron" aria-label="Mở hồ sơ" />
                      </tr>
                    </thead>
                    <tbody>
                      {employees.length === 0 ? (
                        <tr>
                          <td colSpan={8} style={{ padding: '36px 16px', textAlign: 'center' }}>
                            <EmptyState
                              icon={Icons.users}
                              title="Không tìm thấy nhân sự nào"
                              description="Không có bản ghi nhân sự nào khớp với điều kiện tìm kiếm hoặc trong cơ sở dữ liệu."
                            />
                          </td>
                        </tr>
                      ) : (
                        employees.map(emp => (
                          <tr key={emp.employee_id} className="employee-row" data-selected={profileId === emp.employee_id}
                            onClick={() => openProfile(emp.employee_id)}>
                            <td>
                              <button type="button" className="table-user-cell employee-row-trigger"
                                data-profile-trigger={emp.employee_id}
                                aria-expanded={profileId === emp.employee_id}
                                aria-controls={profileId === emp.employee_id ? 'employee-profile' : undefined}
                                onClick={event => {
                                  event.stopPropagation()
                                  openProfile(emp.employee_id)
                                }}>
                                <span className="table-user-avatar" aria-hidden="true">
                                  {getInitials(emp.full_name)}
                                </span>
                                <span className="table-user-details">
                                  <span className="table-user-name">
                                    {emp.full_name || `${emp.last_name} ${emp.first_name}`}
                                  </span>
                                  <span className="table-user-sub employees-table-extra">
                                    {emp.gender === 'MALE' ? 'Nam' : emp.gender === 'FEMALE' ? 'Nữ' : '--'}
                                  </span>
                                  <span className="table-user-sub employees-row-code">
                                    {emp.employee_code || `NV-${emp.employee_id}`}
                                  </span>
                                </span>
                              </button>
                            </td>
                            <td className="employees-table-extra">
                              <span className="table-cell-mono">
                                {emp.employee_code || `NV-${emp.employee_id}`}
                              </span>
                            </td>
                            <td className="employees-table-position">
                              <span style={{ fontSize: '12.5px', color: 'var(--text-secondary)' }}>
                                {emp.position_name || 'Nhân viên'}
                              </span>
                            </td>
                            <td className="employees-table-extra">
                              <div style={{ fontSize: '12px' }}>
                                <div>{emp.store_name || 'Chưa phân công'}</div>
                                <div style={{ color: 'var(--text-secondary)' }}>{emp.department_name || ''}</div>
                              </div>
                            </td>
                            <td className="employees-table-extra">
                              <div style={{ fontSize: '12px' }}>
                                <div>{emp.phone || '--'}</div>
                                <div style={{ color: 'var(--text-secondary)' }}>
                                  {emp.company_email || emp.personal_email || '--'}
                                </div>
                              </div>
                            </td>
                            <td style={{ textAlign: 'center', whiteSpace: 'nowrap' }}>
                              <span className={`badge-status ${getStatusClass(emp.employment_status)}`}>
                                {getStatusText(emp.employment_status)}
                              </span>
                            </td>
                            <td className="employees-table-extra">
                              <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>
                                {formatDate(emp.join_date ?? undefined)}
                              </span>
                            </td>
                            <td className="employees-table-chevron" aria-hidden="true">
                              {Icons.chevronRight}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
                <TablePagination
                  page={resultPage}
                  pageSize={pageSize}
                  total={employeeTotal}
                  onPageChange={next => setPagination({ key: filterKey, page: next })}
                  onPageSizeChange={size => { setPageSize(size); setPagination({ key: filterKey, page: 1 }) }}
                />
              </>
            )}
          </div>
          {profileEmployee && renderProfile(profileEmployee)}
        </div>
      </div>

      {modalMode && (
        <div className="modal-overlay" onClick={(e) => e.target === e.currentTarget && closeModal()}>
          <div className="modal" style={{ maxWidth: modalMode === 'promote' ? '1000px' : '900px' }}>
            <div className="modal-header">
              <h3 className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                {modalMode === 'add' && <><span className="modal-title-icon icon-add">{Icons.plus}</span> Thêm nhân viên mới</>}
                {modalMode === 'edit' && <><span className="modal-title-icon icon-edit">{Icons.edit}</span> Sửa thông tin: {selectedEmployee?.full_name}</>}
                {modalMode === 'promote' && <><span className="modal-title-icon icon-promote">{Icons.trendingUp}</span> Đề xuất thăng chức / điều chuyển: {selectedEmployee?.full_name}</>}
              </h3>
              <button className="modal-close" onClick={closeModal} title="Đóng">
                {Icons.x}
              </button>
            </div>
            {modalMode === 'promote' ? renderPromoteModal() : renderAddEditModal(modalMode)}
          </div>
        </div>
      )}


      {/* Confirmation Modal */}
      {confirmAction && (
        <div className="modal-overlay" onClick={(e) => e.target === e.currentTarget && cancelConfirm()}>
          <div className="modal" style={{ maxWidth: '450px' }}>
            <div className="modal-header">
              <h3 className="modal-title">Xác nhận hành động</h3>
              <button className="modal-close" onClick={cancelConfirm}>
                {Icons.x}
              </button>
            </div>
            <div className="modal-body">
              <div style={{ display: 'flex', gap: '16px', alignItems: 'flex-start' }}>
                <div style={{
                  width: '48px', height: '48px', borderRadius: '50%',
                  background: 'var(--status-info-bg)',
                  color: 'var(--status-info)',
                  border: '1px solid var(--status-info-border)',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  flexShrink: 0
                }}>
                  {Icons.alertCircle}
                </div>
                <div style={{ flex: 1 }}>
                  <p style={{ margin: '0', fontSize: '14px', lineHeight: '1.5' }}>
                    {confirmMessage}
                  </p>
                </div>
              </div>

              {formError && (
                <div className="alert alert-error" style={{ marginTop: '16px' }}>
                  {formError}
                </div>
              )}

              <div className="modal-footer">
                <button className="btn btn-secondary" onClick={cancelConfirm} disabled={formLoading}>
                  Hủy bỏ
                </button>
                <button
                  className="btn btn-primary"
                  onClick={handleConfirm}
                  disabled={formLoading}
                >
                  {formLoading ? 'Đang xử lý...' : 'Xác nhận'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Advanced Search Modal */}
      <EmployeeAdvancedSearchModal
        isOpen={showAdvancedModal}
        onClose={() => setShowAdvancedModal(false)}
        onApply={(conditions, matchMode) => {
          setSearchMatchMode(matchMode)
          setAdvancedSearch(conditions)
        }}
        onClear={clearAdvancedSearch}
        initialConditions={advancedSearch}
        initialMatchMode={searchMatchMode}
        fields={advancedSearchFields}
        provinces={provinces}
        canManage={canView}
      />

      {/* Toast notification */}
      {toast && (
        <div className={`toast toast-${toast.type}`}>
          {toast.type === 'success' ? Icons.checkCircle : Icons.alertCircle}
          <span>{toast.message}</span>
        </div>
      )}
    </div>
  )
}
