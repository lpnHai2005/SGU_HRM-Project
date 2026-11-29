import { useState, useEffect, useCallback, useRef } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { createPortal } from 'react-dom'
import { Icons } from '../components/common/Icons'
import { EmptyState } from '../components/common/EmptyState'
import { TablePagination } from '../components/common/TablePagination'
import { DatePicker } from '../components/common/DatePicker'
import { ContractHistory } from '../components/ContractHistory'
import { getInitials, getRoleFromUser, formatDate, formatCurrency } from '../utils/formatters'
import type { Employee, EmployeeCreate, Lookups, Contract } from '../types'
import { PromotionRequestForm } from '../components/PromotionRequestForm'
import { DepartmentPositionPicker, rangeLabel } from '../components/DepartmentPositionPicker'
import type { OrgCatalog, PositionSalaryRange, PromotionDepartment } from '../types/promotion'
import { EMPTY_ADDRESS, composeAddress, parseAddress, type AddressParts } from '../utils/address'
import {
  AdvancedSearchFilterBar,
  EmployeeAdvancedSearchModal,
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

type ModalMode = 'view' | 'add' | 'edit' | 'promote' | 'contract' | 'resign'
type ConfirmAction = 'add' | 'edit' | 'contract' | 'resign' | null

const isAssignableEmployeeStatus = (status: string | null | undefined) =>
  status === 'ACTIVE' || status === 'PROBATION'

const todayVietnam = () => new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Ho_Chi_Minh',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
}).format(new Date())

export function EmployeeListPage({ user }: EmployeeListPageProps) {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const role = getRoleFromUser(user)
  const canFilterStore = role !== 'STORE_MANAGER'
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

  // Modal state
  const [showModal, setShowModal] = useState(false);


  const [modalMode, setModalMode] = useState<ModalMode>('view')
  const [selectedEmployee, setSelectedEmployee] = useState<Employee | null>(null)


  // Dropdown menu state
  const [openMenuId, setOpenMenuId] = useState<number | null>(null)
  const [menuPos, setMenuPos] = useState<{
    top?: number
    bottom?: number
    right: number
  } | null>(null)

  // Confirmation modal
  const [confirmAction, setConfirmAction] = useState<ConfirmAction>(null)
  const [confirmMessage, setConfirmMessage] = useState('')

  // Lookups for dropdowns
  const [lookups, setLookups] = useState<Lookups | null>(null)

  // Danh mục phòng ban - chức vụ - khung lương cho form thêm nhân viên
  const [orgCatalog, setOrgCatalog] = useState<OrgCatalog | null>(null)
  const [orgCatalogError, setOrgCatalogError] = useState('')

  useEffect(() => {
    if (!showModal || modalMode !== 'add') return
    let cancelled = false
    setOrgCatalog(null)
    setOrgCatalogError('')
    import('../services/api')
      .then(({ employeeApi }) => employeeApi.getOrgCatalog())
      .then((catalog) => { if (!cancelled) setOrgCatalog(catalog) })
      .catch((err: any) => { if (!cancelled) setOrgCatalogError(err?.message || 'Không tải được danh mục phòng ban, chức vụ') })
    return () => { cancelled = true }
  }, [showModal, modalMode])

  // Contracts for selected employee
  const [employeeContracts, setEmployeeContracts] = useState<Contract[]>([])
  const [contractsLoading, setContractsLoading] = useState(false)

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


  // Contract form
  const [editingContractId, setEditingContractId] = useState<number | null>(null)
  const [contractForm, setContractForm] = useState({
    contract_type: 'FIXED_1_YEAR',
    start_date: new Date().toISOString().split('T')[0],
    end_date: '',
    basic_salary: 8000000,
    insurance_salary: 5000000,
    signed_date: new Date().toISOString().split('T')[0],
    status: 'ACTIVE',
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


  // Close menu when clicking outside, scrolling, resizing, or pressing Escape
  useEffect(() => {
    if (openMenuId === null) return

    const handlePointerDown = (e: MouseEvent | TouchEvent) => {
      const target = e.target as HTMLElement | null
      if (!target) return
      // Không đóng nếu click trúng vào bên trong dropdown hoặc nút 3 chấm
      if (target.closest('.action-dropdown') || target.closest('.btn-icon')) {
        return
      }
      setOpenMenuId(null)
      setMenuPos(null)
    }

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpenMenuId(null)
        setMenuPos(null)
      }
    }

    const handleScroll = (e: Event) => {
      const target = e.target as HTMLElement | null
      if (target && target.closest?.('.action-dropdown')) return
      setOpenMenuId(null)
      setMenuPos(null)
    }

    const handleResize = () => {
      setOpenMenuId(null)
      setMenuPos(null)
    }

    // Tránh việc chính cú click mở menu kích hoạt luôn lệnh đóng
    const timer = setTimeout(() => {
      document.addEventListener('pointerdown', handlePointerDown)
      window.addEventListener('scroll', handleScroll, true)
      window.addEventListener('resize', handleResize)
      document.addEventListener('keydown', handleKeyDown)
    }, 20)

    return () => {
      clearTimeout(timer)
      document.removeEventListener('pointerdown', handlePointerDown)
      window.removeEventListener('scroll', handleScroll, true)
      window.removeEventListener('resize', handleResize)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [openMenuId])

  const [pageSize, setPageSize] = useState(20)
  const [pagination, setPagination] = useState({ key: '', page: 1 })
  const [employeeTotal, setEmployeeTotal] = useState(0)
  const [resultPage, setResultPage] = useState(1)
  const employeeLoad = useRef(0)
  const storeFilter = canFilterStore ? filterStore : null
  const filterKey = JSON.stringify([storeFilter, filterStatus, filterPosition, searchTerm, advancedSearch])
  const page = pagination.key === filterKey ? pagination.page : 1

  const fetchEmployees = useCallback(async () => {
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
      })
      if (load !== employeeLoad.current) return
      setEmployees(result.data || [])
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
    void fetchEmployees()
    return () => { employeeLoad.current++ }
  }, [fetchEmployees])

  useEffect(() => {
    void fetchLookups()
  }, [fetchLookups])

  useEffect(() => {
    setPagination(previous => previous.key === filterKey ? previous : { key: filterKey, page: 1 })
  }, [filterKey])

  useEffect(() => {
    fetch('/data/province.json')
      .then(response => { if (!response.ok) throw new Error('Không tải được dữ liệu địa chỉ'); return response.json() })
      .then((data: Province[]) => setProvinces(data))
      .catch(err => console.error('Error fetching provinces:', err))
  }, [])


  const clearAdvancedSearch = () => {
    setAdvancedSearch([])
  }



  // ADMIN chỉ xem; thêm/sửa/cho thôi việc dành cho HR và Giám đốc.
  const canView = role === 'ADMIN' || role === 'HR_MANAGER' || role === 'DIRECTOR'
  const canManage = role === 'HR_MANAGER' || role === 'DIRECTOR'
  // Chức vụ Giám đốc / phòng Ban Giám đốc: chỉ DIRECTOR được gán (backend cũng chặn)
  const canAssignBoard = role === 'DIRECTOR'

  // Modal handlers
  const openModal = (mode: ModalMode, employee?: Employee) => {
    setModalMode(mode)
    setSelectedEmployee(employee || null)
    setFormError('')
    setOpenMenuId(null)
    setMenuPos(null)
    setAddressParts({
      permanent_address: mode === 'edit' && employee ? parseAddress(employee.permanent_address) : EMPTY_ADDRESS,
      current_address: mode === 'edit' && employee ? parseAddress(employee.current_address) : EMPTY_ADDRESS,
    })

    if (mode === 'view') {
      // Load contracts for view mode
      if (employee) loadEmployeeContracts(employee.employee_id)
    }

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
    } else if (mode === 'contract' && employee) {
      setEditingContractId(null)
      loadEmployeeContracts(employee.employee_id)
      setContractForm({
        contract_type: 'FIXED_1_YEAR',
        start_date: new Date().toISOString().split('T')[0],
        end_date: '',
        basic_salary: employee.basic_salary || 8000000,
        insurance_salary: 5000000,
        signed_date: new Date().toISOString().split('T')[0],
        status: 'ACTIVE',
      })
    }

    setShowModal(true)
  }

  const closeModal = () => {
    setShowModal(false)
    setSelectedEmployee(null)
    setEditingContractId(null)
    setFormError('')
    setOpenMenuId(null)
    setMenuPos(null)
  }

  const loadEmployeeContracts = async (employeeId: number) => {
    setContractsLoading(true)
    try {
      const { employeeApi } = await import('../services/api')
      console.log('[DEBUG] Loading contracts for employee_id:', employeeId)
      const contracts = await employeeApi.getContracts(employeeId)
      console.log('[DEBUG] Contracts response:', contracts)
      console.log('[DEBUG] Contracts count:', (contracts || []).length)
      setEmployeeContracts(contracts || [])
    } catch (err) {
      console.error('[DEBUG] Error loading contracts:', err)
      setEmployeeContracts([])
      showToast('error', 'Lỗi khi tải hợp đồng')
    } finally {
      setContractsLoading(false)
    }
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


  const handleContractChange = (field: string, value: any) => {
    setContractForm(prev => ({ ...prev, [field]: value }))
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


  const handleEditContract = (contract: Contract) => {
    setEditingContractId(contract.contract_id)
    setContractForm({
      contract_type: contract.contract_type || 'FIXED_1_YEAR',
      start_date: contract.start_date ? contract.start_date.split('T')[0] : '',
      end_date: contract.end_date ? contract.end_date.split('T')[0] : '',
      basic_salary: contract.basic_salary || 8000000,
      insurance_salary: contract.insurance_salary || 5000000,
      signed_date: contract.signed_date ? contract.signed_date.split('T')[0] : '',
      status: contract.status || 'ACTIVE',
    })
  }

  const handleCancelEditContract = () => {
    setEditingContractId(null)
    setContractForm({
      contract_type: 'FIXED_1_YEAR',
      start_date: new Date().toISOString().split('T')[0],
      end_date: '',
      basic_salary: selectedEmployee?.basic_salary || 8000000,
      insurance_salary: 5000000,
      signed_date: new Date().toISOString().split('T')[0],
      status: 'ACTIVE',
    })
  }

  const executeContract = async () => {
    if (!selectedEmployee) return

    setFormLoading(true)
    setFormError('')

    try {
      const { employeeApi } = await import('../services/api')
      if (editingContractId) {
        await employeeApi.updateContract(editingContractId, {
          contract_type: contractForm.contract_type,
          start_date: contractForm.start_date || undefined,
          end_date: contractForm.end_date || undefined,
          basic_salary: contractForm.basic_salary,
          insurance_salary: contractForm.insurance_salary,
          signed_date: contractForm.signed_date || undefined,
          status: contractForm.status,
        })
        showToast('success', 'Cập nhật hợp đồng thành công!')
      } else {
        await employeeApi.createContract({
          employee_id: selectedEmployee.employee_id,
          contract_type: contractForm.contract_type,
          start_date: contractForm.start_date,
          end_date: contractForm.end_date || undefined,
          basic_salary: contractForm.basic_salary,
          insurance_salary: contractForm.insurance_salary,
          signed_date: contractForm.signed_date,
        })
        showToast('success', 'Tạo hợp đồng thành công!')
      }
      cancelConfirm()
      setEditingContractId(null)
      await loadEmployeeContracts(selectedEmployee.employee_id)
      setContractForm({
        contract_type: 'FIXED_1_YEAR',
        start_date: new Date().toISOString().split('T')[0],
        end_date: '',
        basic_salary: 8000000,
        insurance_salary: 5000000,
        signed_date: new Date().toISOString().split('T')[0],
        status: 'ACTIVE',
      })
    } catch (err: any) {
      setFormError(err.message || (editingContractId ? 'Lỗi khi cập nhật hợp đồng' : 'Lỗi khi tạo hợp đồng'))
    } finally {
      setFormLoading(false)
    }
  }

  const executeResign = async () => {
    if (!selectedEmployee) return

    setFormLoading(true)
    setFormError('')

    try {
      const { employeeApi } = await import('../services/api')
      await employeeApi.delete(selectedEmployee.employee_id)
      closeModal()
      cancelConfirm()
      fetchEmployees()
      showToast('success', 'Đã cập nhật trạng thái thôi việc!')
    } catch (err: any) {
      setFormError(err.message || 'Lỗi khi cập nhật trạng thái thôi việc')
    } finally {
      setFormLoading(false)
    }
  }

  // Chọn phòng ban trước; đổi phòng ban thì bỏ chức vụ không thuộc phòng ban mới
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


  const handleSubmitContract = () => {
    if (!selectedEmployee) return
    const msg = editingContractId
      ? `Xác nhận cập nhật hợp đồng cho "${selectedEmployee.full_name}"?`
      : `Xác nhận tạo hợp đồng mới cho "${selectedEmployee.full_name}"?`
    requestConfirm('contract', msg)
  }

  const handleResign = (emp?: Employee) => {
    const target = emp || selectedEmployee
    if (!target) return
    setSelectedEmployee(target)
    requestConfirm('resign', `Xác nhận thôi việc cho nhân viên "${target.full_name || `${target.last_name} ${target.first_name}`}"? Hành động này sẽ chấm dứt hợp đồng hiện tại.`)
  }

  const handleConfirm = () => {
    switch (confirmAction) {
      case 'add': executeAdd(); break
      case 'edit': executeEdit(); break
      case 'contract': executeContract(); break
      case 'resign': executeResign(); break
    }
  }

  const getStatusClass = (status: string | null | undefined) => {
    switch (status) {
      case 'ACTIVE': return 'running'
      case 'PROBATION': return 'paused'
      case 'ON_LEAVE': return 'info'
      case 'RESIGNED': return 'rejected'
      default: return ''
    }
  }

  const getStatusText = (status: string | null | undefined) => {
    switch (status) {
      case 'ACTIVE': return 'Đang làm việc'
      case 'PROBATION': return 'Thử việc'
      case 'ON_LEAVE': return 'Nghỉ thai sản'
      case 'RESIGNED': return 'Đã nghỉ việc'
      default: return status || 'N/A'
    }
  }

  const getContractStatusClass = (status: string) => {
    switch (status) {
      case 'ACTIVE': return 'running'
      case 'EXPIRED': return 'rejected'
      case 'TERMINATED': return 'rejected'
      default: return 'paused'
    }
  }

  // Render modal content based on mode
  const renderModalContent = () => {
    switch (modalMode) {
      case 'view': return renderViewModal()
      case 'add': return renderAddEditModal('add')
      case 'edit': return renderAddEditModal('edit')
      case 'promote': return renderPromoteModal()
      case 'contract': return renderContractModal()
      default: return null
    }
  }

  const renderViewModal = () => {
    if (!selectedEmployee) return null
    const emp = selectedEmployee

    return (
      <div className="modal-body">
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' }}>
          <div style={{ textAlign: 'center', padding: '20px', background: 'var(--surface-ground)', borderRadius: '8px' }}>
            <div style={{
              width: '80px', height: '80px', borderRadius: '50%',
              background: 'var(--primary-color)', color: 'var(--action-primary-text)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              fontSize: '24px', fontWeight: 'bold', margin: '0 auto 12px', overflow: 'hidden'
            }}>
              {emp.avatar
                ? <img src={emp.avatar} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
                : getInitials(emp.full_name)}
            </div>
            <h3 style={{ margin: '0 0 4px' }}>{emp.full_name}</h3>
            <p style={{ margin: '0', color: 'var(--text-secondary)', fontSize: '13px' }}>
              {emp.employee_code}
            </p>
            <span className={`badge-status ${getStatusClass(emp.employment_status)}`} style={{ marginTop: '8px' }}>
              {getStatusText(emp.employment_status)}
            </span>
          </div>

          <div>
            <h4 style={{ margin: '0 0 12px', fontSize: '14px', color: 'var(--text-secondary)' }}>THÔNG TIN LIÊN HỆ</h4>
            <div style={{ fontSize: '13px' }}>
              <p style={{ margin: '0 0 8px' }}><strong>Điện thoại:</strong> {emp.phone || '--'}</p>
              <p style={{ margin: '0 0 8px' }}><strong>Email cá nhân:</strong> {emp.personal_email || '--'}</p>
              <p style={{ margin: '0 0 8px' }}><strong>Email công ty:</strong> {emp.company_email || '--'}</p>
              {canView ? (
                <>
                  <p style={{ margin: '0 0 8px' }}><strong>Địa chỉ thường trú:</strong> {emp.permanent_address || '--'}</p>
                  <p style={{ margin: '0' }}><strong>Địa chỉ hiện tại:</strong> {emp.current_address || '--'}</p>
                </>
              ) : (
                <p style={{ margin: '0' }}><strong>Địa chỉ:</strong> {emp.current_address || emp.permanent_address || '--'}</p>
              )}
            </div>
          </div>
        </div>

        <div style={{ marginTop: '20px' }}>
          <h4 style={{ margin: '0 0 12px', fontSize: '14px', color: 'var(--text-secondary)' }}>THÔNG TIN CÔNG VIỆC</h4>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '12px', fontSize: '13px' }}>
            <div><strong>Cửa hàng:</strong> {emp.store_name || '--'}</div>
            <div><strong>Phòng ban:</strong> {emp.department_name || '--'}</div>
            <div><strong>Chức vụ:</strong> {emp.position_name || '--'}</div>
            <div><strong>Trình độ:</strong> {emp.education_level_name || '--'}</div>
            <div><strong>Ngày vào làm:</strong> {formatDate(emp.join_date)}</div>
            <div><strong>Ngày sinh:</strong> {formatDate(emp.dob)}</div>
            <div><strong>Giới tính:</strong> {emp.gender === 'MALE' ? 'Nam' : emp.gender === 'FEMALE' ? 'Nữ' : '--'}</div>
            <div><strong>CMND/CCCD:</strong> {emp.identity_card || '--'}</div>
            {canView && (
              <>
                <div><strong>Ngày cấp CCCD:</strong> {emp.identity_issued_date ? formatDate(emp.identity_issued_date) : '--'}</div>
                <div><strong>Nơi cấp CCCD:</strong> {emp.identity_issued_place || '--'}</div>
                <div><strong>Ngày thôi việc:</strong> {emp.resignation_date ? formatDate(emp.resignation_date) : '--'}</div>
              </>
            )}
          </div>
        </div>

        <div style={{ marginTop: '20px' }}>
          <h4 style={{ margin: '0 0 12px', fontSize: '14px', color: 'var(--text-secondary)' }}>{canView ? 'THANH TOÁN, THUẾ & BẢO HIỂM' : 'THÔNG TIN THANH TOÁN'}</h4>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '12px', fontSize: '13px' }}>
            <div><strong>Ngân hàng:</strong> {emp.bank_name || '--'}</div>
            <div><strong>Số TK:</strong> {emp.bank_account_number || '--'}</div>
            {canView && (
              <>
                <div><strong>Mã số thuế:</strong> {emp.tax_code || '--'}</div>
                <div><strong>Mã BHXH:</strong> {emp.insurance_code || '--'}</div>
              </>
            )}
          </div>
        </div>

        {/* Contract History in view mode */}
        <div style={{ marginTop: '20px' }}>
          <ContractHistory
            employeeId={emp.employee_id}
            canSeeSalary={canView}
          />
        </div>

        <div className="modal-footer" style={{ marginTop: '24px', padding: '12px 0 0', borderTop: '1px solid var(--border-default)', display: 'flex', justifyContent: 'flex-end' }}>
          <button className="btn btn-secondary" onClick={closeModal}>
            Đóng
          </button>
        </div>
      </div>
    )
  }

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
                  <option value="TERMINATED" disabled>Chấm dứt</option>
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

  const renderContractModal = () => {
    if (!selectedEmployee) return null

    return (
      <div className="modal-body">
        <div className="alert alert-info" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
          <div>
            <strong>Nhân viên:</strong> {selectedEmployee.full_name} ({selectedEmployee.employee_code})
          </div>
          {canView && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => {
                closeModal()
                navigate(`/contracts?search=${selectedEmployee.employee_code}`)
              }}
            >
              Đi tới Quản lý hợp đồng ›
            </button>
          )}
        </div>

        <ContractHistory
          employeeId={selectedEmployee.employee_id}
          canSeeSalary={canView}
        />

        <div className="modal-footer" style={{ marginTop: '24px', padding: '12px 0 0', borderTop: '1px solid var(--border-default)', display: 'flex', justifyContent: 'flex-end' }}>
          <button className="btn btn-secondary" onClick={closeModal}>
            Đóng
          </button>
        </div>
      </div>
    )
  }

  const getModalHeader = () => {
    switch (modalMode) {
      case 'view':
        return {
          icon: <span className="modal-title-icon icon-view">{Icons.eye}</span>,
          title: `Hồ sơ: ${selectedEmployee?.full_name || ''}`
        }
      case 'add':
        return {
          icon: <span className="modal-title-icon icon-add">{Icons.plus}</span>,
          title: 'Thêm nhân viên mới'
        }
      case 'edit':
        return {
          icon: <span className="modal-title-icon icon-edit">{Icons.edit}</span>,
          title: `Sửa thông tin: ${selectedEmployee?.full_name || ''}`
        }
      case 'promote':
        return {
          icon: <span className="modal-title-icon icon-promote">{Icons.trendingUp}</span>,
          title: `Đề xuất thăng chức / điều chuyển: ${selectedEmployee?.full_name || ''}`
        }
      case 'contract':
        return {
          icon: <span className="modal-title-icon icon-contract">{Icons.fileText}</span>,
          title: `Hợp đồng lao động: ${selectedEmployee?.full_name || ''}`
        }
      default:
        return { icon: null, title: '' }
    }
  }

  // Dropdown menu for actions
  const handleToggleMenu = (e: React.MouseEvent<HTMLButtonElement>, employeeId: number, index: number, total: number) => {
    e.stopPropagation()
    if (openMenuId === employeeId) {
      setOpenMenuId(null)
      setMenuPos(null)
      return
    }

    const rect = e.currentTarget.getBoundingClientRect()
    const spaceBelow = window.innerHeight - rect.bottom
    const menuEstimatedHeight = 185

    // Lật lên trên (drop-up) nếu gần đáy màn hình (< 190px) hoặc ở các dòng cuối của danh sách
    // Đảm bảo menu nổi đè lên các dòng bảng thay vì làm mở rộng bảng ra
    const isNearBottom = index >= Math.max(1, total - 2)
    const openUp = (spaceBelow < menuEstimatedHeight || isNearBottom) && rect.top > menuEstimatedHeight

    setMenuPos({
      top: openUp ? undefined : rect.bottom + 4,
      bottom: openUp ? window.innerHeight - rect.top + 4 : undefined,
      right: window.innerWidth - rect.right,
    })
    setOpenMenuId(employeeId)
  }

  // Dropdown menu for actions (rendered via Portal into document.body to overlay on top of table)
  const renderActionMenu = () => {
    if (openMenuId === null || !menuPos) return null

    const emp =
      employees.find((e) => e.employee_id === openMenuId)
    if (!emp) return null

    const isManagerOfBranch = role === 'STORE_MANAGER' && user?.store_id === emp.store_id
    if (!canView && !isManagerOfBranch) return null

    const isDropup = menuPos.bottom !== undefined

    return createPortal(
      <div
        className={`action-dropdown action-dropdown-fixed ${isDropup ? 'dropup' : 'dropdown'}`}
        onClick={(e) => e.stopPropagation()}
        style={{
          position: 'fixed',
          top: menuPos.top !== undefined ? `${menuPos.top}px` : 'auto',
          bottom: menuPos.bottom !== undefined ? `${menuPos.bottom}px` : 'auto',
          right: `${menuPos.right}px`,
          zIndex: 99999,
        }}
      >
        {canManage && (
          <>
            <button
              className="action-dropdown-item"
              onClick={() => {
                setOpenMenuId(null)
                setMenuPos(null)
                openModal('edit', emp)
              }}
            >
              <span className="action-icon icon-edit">{Icons.edit}</span>
              <span>Sửa thông tin</span>
            </button>
            <button
              className="action-dropdown-item"
              onClick={() => {
                setOpenMenuId(null)
                setMenuPos(null)
                openModal('contract', emp)
              }}
            >
              <span className="action-icon icon-contract">{Icons.fileText}</span>
              <span>Xem hợp đồng</span>
            </button>
            {emp.employee_id !== user?.employee_id && ['ACTIVE', 'PROBATION', 'ON_LEAVE'].includes(emp.employment_status || '') && (
              <button
                className="action-dropdown-item"
                onClick={() => {
                  setOpenMenuId(null)
                  setMenuPos(null)
                  openModal('promote', emp)
                }}
              >
                <span className="action-icon icon-promote">{Icons.trendingUp}</span>
                <span>Đề xuất thăng chức / điều chuyển</span>
              </button>
            )}
            <div className="action-dropdown-divider"></div>
          </>
        )}
        {(isManagerOfBranch || canView) && (
          <button
            className="action-dropdown-item"
            onClick={() => {
              setOpenMenuId(null)
              setMenuPos(null)
              navigate(`/work-schedules?employee_id=${emp.employee_id}`)
            }}
          >
            <span className="action-icon">{Icons.calendar}</span>
            <span>Xem lịch làm việc</span>
          </button>
        )}
        {canManage && (
          <button
            className="action-dropdown-item danger"
            onClick={() => {
              setOpenMenuId(null)
              setMenuPos(null)
              handleResign(emp)
            }}
          >
            <span className="action-icon icon-danger">{Icons.xCircle}</span>
            <span>Thôi việc</span>
          </button>
        )}
      </div>,
      document.body
    )
  }

  return (
    <div className="page-container">
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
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

      <div className="card">
        <div className="card-header">
          <div style={{ display: 'flex', gap: '12px', alignItems: 'center', flex: 1, flexWrap: 'wrap' }}>
            <div className="search-box" style={{ flex: 1, minWidth: '220px' }}>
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
                style={{ width: 'auto', minWidth: '160px' }}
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
              style={{ width: 'auto', minWidth: '160px' }}
            >
              <option value="all">Tất cả trạng thái</option>
              <option value="ACTIVE">Đang làm việc</option>
              <option value="PROBATION">Thử việc</option>
              <option value="ON_LEAVE">Nghỉ thai sản</option>
              <option value="RESIGNED">Đã nghỉ việc</option>
            </select>
            {/* Bộ lọc chức vụ */}
            {lookups?.positions && lookups.positions.length > 0 && (
              <select
                className="form-select"
                value={filterPosition || ''}
                onChange={(e) => setFilterPosition(e.target.value ? Number(e.target.value) : null)}
                style={{ width: 'auto', minWidth: '160px' }}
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
                    <th style={{ width: '85px' }}>MÃ NV</th>
                    <th>CHỨC VỤ</th>
                    <th>CỬA HÀNG / PHÒNG BAN</th>
                    <th style={{ width: '160px' }}>LIÊN HỆ</th>
                    <th style={{ width: '130px', textAlign: 'center' }}>TRẠNG THÁI</th>
                    <th style={{ width: '105px' }}>NGÀY VÀO</th>
                    <th style={{ width: '100px', textAlign: 'center' }}>HÀNH ĐỘNG</th>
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
                    employees.map((emp, index) => (
                      <tr key={emp.employee_id}>
                        <td>
                          <div className="table-user-cell">
                            <div className="table-user-avatar">
                              {getInitials(emp.full_name)}
                            </div>
                            <div className="table-user-details">
                              <span className="table-user-name">
                                {emp.full_name || `${emp.last_name} ${emp.first_name}`}
                              </span>
                              <span className="table-user-sub">
                                {emp.gender === 'MALE' ? 'Nam' : emp.gender === 'FEMALE' ? 'Nữ' : '--'}
                              </span>
                            </div>
                          </div>
                        </td>
                        <td>
                          <span className="table-cell-mono">
                            {emp.employee_code || `NV-${emp.employee_id}`}
                          </span>
                        </td>
                        <td>
                          <span style={{ fontSize: '12.5px', color: 'var(--text-secondary)' }}>
                            {emp.position_name || 'Nhân viên'}
                          </span>
                        </td>
                        <td>
                          <div style={{ fontSize: '12px' }}>
                            <div>{emp.store_name || 'Chưa phân công'}</div>
                            <div style={{ color: 'var(--text-secondary)' }}>{emp.department_name || ''}</div>
                          </div>
                        </td>
                        <td>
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
                        <td>
                          <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>
                            {formatDate(emp.join_date ?? undefined)}
                          </span>
                        </td>
                        <td>
                          <div style={{ display: 'flex', gap: '4px' }}>
                            <button
                              className="btn btn-secondary btn-sm btn-icon"
                              title="Xem chi tiết"
                              onClick={() => openModal('view', emp)}
                            >
                              {Icons.eye}
                            </button>
                            {/* Nút xem lịch làm việc liên kết sang Calendar */}
                            {(canView || (role === 'STORE_MANAGER' && user?.store_id === emp.store_id)) && (
                              <button
                                className="btn btn-secondary btn-sm btn-icon"
                                title="Xem lịch làm việc"
                                onClick={(e) => {
                                  e.stopPropagation()
                                  navigate(`/work-schedules?employee_id=${emp.employee_id}`)
                                }}
                              >
                                {Icons.calendar}
                              </button>
                            )}
                            {(canView || (role === 'STORE_MANAGER' && user?.store_id === emp.store_id)) && (
                              <button
                                className={`btn btn-secondary btn-sm btn-icon ${openMenuId === emp.employee_id ? 'active' : ''}`}
                                disabled={role === 'STORE_MANAGER' && emp.employee_id === user?.employee_id}
                                  title={role === 'STORE_MANAGER' && emp.employee_id === user?.employee_id ? 'Bạn không thể tự quản lý hồ sơ/phân ca của chính mình.' : 'Tùy chọn'}
                                onClick={(e) => handleToggleMenu(e, emp.employee_id, index, employees.length)}
                              >
                                {Icons.moreVertical}
                              </button>
                            )}
                          </div>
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

      {/* Floating Action Menu rendered outside table container to overlay on top of table */}
      {renderActionMenu()}

      {/* Main Modal */}
      {showModal && (
        <div className="modal-overlay" onClick={(e) => e.target === e.currentTarget && closeModal()}>
          <div className="modal" style={{ maxWidth: modalMode === 'promote' ? '1000px' : (modalMode === 'add' || modalMode === 'edit') ? '900px' : modalMode === 'view' ? '700px' : '600px' }}>
            <div className="modal-header">
              <h3 className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                {getModalHeader().icon}
                <span>{getModalHeader().title}</span>
              </h3>
              <button className="modal-close" onClick={closeModal} title="Đóng">
                {Icons.x}
              </button>
            </div>
            {renderModalContent()}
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
                  background: confirmAction === 'resign' ? 'var(--status-error-bg)' : 'var(--status-info-bg)',
                  color: confirmAction === 'resign' ? 'var(--status-error)' : 'var(--status-info)',
                  border: `1px solid ${confirmAction === 'resign' ? 'var(--status-error-border)' : 'var(--status-info-border)'}`,
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  flexShrink: 0
                }}>
                  {confirmAction === 'resign' ? Icons.alertTriangle : Icons.alertCircle}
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
                  className={confirmAction === 'resign' ? 'btn btn-danger' : 'btn btn-primary'}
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
