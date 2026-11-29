import { DatePicker } from './common/DatePicker'
/**
 * Contract Form Dialog
 * Form tạo và cập nhật hợp đồng lao động chuẩn Vero Design System
 * Tự động tính ngày kết thúc cho các loại hợp đồng 1, 2, 3 năm
 * Tích hợp EmployeeSearchSelect tìm kiếm nhân viên thời gian thực
 */
import { useState, useEffect } from 'react'
import { contractApi, type ContractCreateData, type ContractUpdateData, type WorkingHoursPerWeek } from '../services/contractService'
import { type Contract, type ContractType, addDaysToDate, addYearsToContractStart, toLocalDateString } from '../types/contract'
import { Icons } from './common/Icons'
import { EmployeeSearchSelect } from './common/EmployeeSearchSelect'
import { toast } from 'sonner'
import { formatCurrency } from '../utils/formatters'
import { bandRangeLabel, salaryBandProblem, useSalaryBands } from '../hooks/useSalaryBands'

export interface ContractFormDialogProps {
  open: boolean
  contract?: Contract | null
  employees: any[]
  positions: any[]
  departments: any[]
  onClose: () => void
  onSuccess?: () => void
}

const CONTRACT_TYPE_OPTIONS = [
  { value: 'FIXED_1_YEAR', label: 'Xác định thời hạn (1 năm)', years: 1 },
  { value: 'FIXED_2_YEAR', label: 'Xác định thời hạn (2 năm)', years: 2 },
  { value: 'FIXED_3_YEAR', label: 'Xác định thời hạn (3 năm)', years: 3 },
  { value: 'PROBATION', label: 'Thử việc', years: 0 },
  { value: 'INDEFINITE', label: 'Không xác định thời hạn (Vô thời hạn)', years: 0 },
]

// 6 tháng tính theo lịch có thể dài 181-184 ngày, vượt mức tối đa 180 ngày
const PROBATION_PRESETS = [
  { days: 90, label: '3 tháng (90 ngày)' },
  { days: 180, label: '6 tháng (180 ngày)' },
]

export function ContractFormDialog({
  open,
  contract,
  employees,
  positions,
  departments,
  onClose,
  onSuccess,
}: ContractFormDialogProps) {
  const isEdit = Boolean(contract)

  // Form State
  const [employeeId, setEmployeeId] = useState<string>('')
  const [contractType, setContractType] = useState<ContractType>('FIXED_1_YEAR')
  const [startDate, setStartDate] = useState<string>(toLocalDateString())
  const [endDate, setEndDate] = useState<string>('')
  const [basicSalary, setBasicSalary] = useState<string>('')
  const [insuranceSalary, setInsuranceSalary] = useState<string>('')
  const [workingHours, setWorkingHours] = useState<WorkingHoursPerWeek>(48)
  const [signedDate, setSignedDate] = useState<string>(toLocalDateString())
  const [positionId, setPositionId] = useState<string>('')
  const [departmentId, setDepartmentId] = useState<string>('')
  const [notes, setNotes] = useState<string>('')
  const [file, setFile] = useState<File | null>(null)
  const [loading, setLoading] = useState(false)

  // Helper: Tính ngày kết thúc tự động dựa trên ngày bắt đầu và loại HĐ 1, 2, 3 năm
  const computeEndDate = (start: string, type: string): string => {
    if (!start) return ''
    if (type === 'PROBATION') return addDaysToDate(start, PROBATION_PRESETS[0].days - 1)
    const years = CONTRACT_TYPE_OPTIONS.find((opt) => opt.value === type)?.years ?? 0
    return years > 0 ? addYearsToContractStart(start, years) : ''
  }

  const isAutoEndDate = contractType === 'FIXED_1_YEAR' || contractType === 'FIXED_2_YEAR' || contractType === 'FIXED_3_YEAR'
  const isIndefinite = contractType === 'INDEFINITE'

  useEffect(() => {
    if (open) {
      if (contract) {
        // Mode: Edit
        setEmployeeId(contract.employee_id.toString())
        setContractType(contract.contract_type)
        setStartDate(contract.start_date)
        setEndDate(contract.end_date || '')
        setBasicSalary(contract.basic_salary?.toString() || '')
        setInsuranceSalary(contract.insurance_salary?.toString() || '')
        setWorkingHours((contract.working_hours_per_week as WorkingHoursPerWeek) || 48)
        setSignedDate(contract.signed_date)
        setPositionId(contract.position_id?.toString() || '')
        setDepartmentId(contract.department_id?.toString() || '')
        setNotes(contract.notes || '')
      } else {
        // Mode: Create
        const today = toLocalDateString()
        setEmployeeId('')
        setContractType('FIXED_1_YEAR')
        setStartDate(today)
        setEndDate(computeEndDate(today, 'FIXED_1_YEAR'))
        setBasicSalary('')
        setInsuranceSalary('')
        setWorkingHours(48)
        setSignedDate(today)
        setPositionId('')
        setDepartmentId('')
        setNotes('')
      }
      setFile(null)
    }
  }, [open, contract])

  // Khi thay đổi loại hợp đồng
  const handleContractTypeChange = (newType: ContractType) => {
    setContractType(newType)
    setEndDate(computeEndDate(startDate, newType))
  }

  // Khi thay đổi ngày bắt đầu
  const handleStartDateChange = (newStart: string) => {
    setStartDate(newStart)
    if (isAutoEndDate) {
      const calculated = computeEndDate(newStart, contractType)
      setEndDate(calculated)
    } else if (contractType === 'PROBATION') {
      // Giữ nguyên độ dài thử việc đã chọn khi dời ngày bắt đầu
      const length = (Date.parse(endDate) - Date.parse(startDate)) / 86400000
      setEndDate(newStart ? addDaysToDate(newStart, length || PROBATION_PRESETS[0].days - 1) : '')
    }
  }

  // Khi chọn nhân viên (tự động gợi ý chức vụ, phòng ban và lương cơ bản hiện tại)
  const handleEmployeeChange = (empId: string, empObj?: any) => {
    setEmployeeId(empId)
    if (!isEdit && empId) {
      const selectedEmp = empObj || employees.find(e => String(e.employee_id) === String(empId))
      if (selectedEmp) {
        if (selectedEmp.position_id) setPositionId(selectedEmp.position_id.toString())
        if (selectedEmp.department_id) setDepartmentId(selectedEmp.department_id.toString())
        if (selectedEmp.basic_salary) {
          setBasicSalary(selectedEmp.basic_salary.toString())
          setInsuranceSalary(selectedEmp.basic_salary.toString())
        }
      }
    }
  }

  // Khung lương theo chức vụ của hợp đồng (chưa chọn chức vụ thì theo chức vụ hiện tại của nhân viên)
  const bands = useSalaryBands(open)
  const bandPositionId = positionId ? Number(positionId)
    : Number(employees.find(e => String(e.employee_id) === String(employeeId))?.position_id) || undefined
  const band = bandPositionId ? bands[bandPositionId] : undefined
  const bandLabel = bandRangeLabel(band)
  const bandName = band?.position_name
  const bandProblem = basicSalary ? salaryBandProblem(band, parseFloat(basicSalary)) : ''

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()

    // Validation
    if (!employeeId) {
      toast.error('Vui lòng chọn nhân viên')
      return
    }
    if (!startDate || !signedDate) {
      toast.error('Vui lòng nhập ngày bắt đầu và ngày ký')
      return
    }

    if (!isIndefinite && !endDate) {
      toast.error('Hợp đồng cần có ngày kết thúc')
      return
    }

    if (!isIndefinite && endDate && new Date(endDate) <= new Date(startDate)) {
      toast.error('Ngày kết thúc phải lớn hơn ngày bắt đầu')
      return
    }

    if (contractType === 'PROBATION') {
      const days = (new Date(endDate).getTime() - new Date(startDate).getTime()) / 86400000 + 1
      if (days < 30 || days > 180) {
        toast.error('Hợp đồng thử việc phải kéo dài từ 30 đến 180 ngày')
        return
      }
    }

    if (!basicSalary || parseFloat(basicSalary) < 0) {
      toast.error('Vui lòng nhập lương cơ bản hợp lệ')
      return
    }

    if (insuranceSalary && parseFloat(insuranceSalary) < 0) {
      toast.error('Lương đóng bảo hiểm không được âm')
      return
    }

    if (bandProblem) {
      toast.error(bandProblem)
      return
    }

    setLoading(true)
    try {
      let createdOrUpdatedId: number

      if (isEdit && contract) {
        const updateData: ContractUpdateData = {
          contract_type: contractType,
          start_date: startDate,
          end_date: isIndefinite ? null : endDate,
          basic_salary: parseFloat(basicSalary),
          insurance_salary: parseFloat(insuranceSalary || basicSalary),
          working_hours_per_week: workingHours,
          signed_date: signedDate,
          position_id: positionId ? parseInt(positionId) : undefined,
          department_id: departmentId ? parseInt(departmentId) : undefined,
          notes: notes || undefined,
        }
        await contractApi.update(contract.contract_id, updateData)
        createdOrUpdatedId = contract.contract_id
        toast.success('Cập nhật hợp đồng thành công!')
      } else {
        const createData: ContractCreateData = {
          employee_id: parseInt(employeeId),
          contract_type: contractType,
          start_date: startDate,
          end_date: isIndefinite ? null : endDate,
          basic_salary: parseFloat(basicSalary),
          insurance_salary: parseFloat(insuranceSalary || basicSalary),
          working_hours_per_week: workingHours,
          signed_date: signedDate,
          position_id: positionId ? parseInt(positionId) : undefined,
          department_id: departmentId ? parseInt(departmentId) : undefined,
          notes: notes || undefined,
        }
        const result = await contractApi.create(createData)
        createdOrUpdatedId = result.contract_id
        if (!file) {
          toast.success('Tạo hợp đồng và tự động sinh file PDF chuẩn thành công!')
        } else {
          toast.success('Tạo hợp đồng thành công!')
        }
      }

      // Upload file nếu có
      if (file) {
        try {
          await contractApi.uploadFile(createdOrUpdatedId, file)
          toast.success('Upload file PDF thành công!')
        } catch (err) {
          toast.error('Upload file thất bại')
        }
      }

      onSuccess?.()
      onClose()
    } catch (err: any) {
      toast.error(err?.message || 'Có lỗi xảy ra khi lưu hợp đồng')
    } finally {
      setLoading(false)
    }
  }

  if (!open) return null

  return (
    <div
      className="modal-overlay"
      onClick={(e) => !loading && e.target === e.currentTarget && onClose()}
    >
      <div className="modal" style={{ maxWidth: '720px', maxHeight: '90vh' }}>
        <form
          onSubmit={handleSubmit}
          style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, overflow: 'hidden' }}
        >
          {/* Header */}
          <div className="modal-header">
            <h3 className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <span className={`modal-title-icon ${isEdit ? 'icon-edit' : 'icon-add'}`}>
                {isEdit ? Icons.edit : Icons.plus}
              </span>
              <span>{isEdit ? 'Chỉnh sửa hợp đồng lao động' : 'Tạo hợp đồng lao động mới'}</span>
            </h3>
            <button
              type="button"
              className="modal-close"
              onClick={onClose}
              disabled={loading}
              title="Đóng"
            >
              {Icons.x}
            </button>
          </div>

          {/* Body */}
          <div className="modal-body" style={{ padding: '20px', flex: 1, minHeight: 0, overflowY: 'auto' }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '16px' }}>
              {/* Employee Combobox */}
              <div className="form-group" style={{ gridColumn: 'span 2' }}>
                <EmployeeSearchSelect
                  employees={employees}
                  value={employeeId}
                  onChange={(id, emp) => handleEmployeeChange(id ? String(id) : '', emp)}
                  disabled={isEdit}
                  required
                  label="Nhân viên ký hợp đồng"
                  placeholder="Tìm theo tên, mã NV, chức vụ..."
                />
              </div>

              {/* Contract Type */}
              <div className="form-group">
                <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', display: 'block', marginBottom: '6px' }}>
                  Loại hợp đồng <span style={{ color: 'var(--status-error)' }}>*</span>
                </label>
                <select
                  className="form-select"
                  value={contractType}
                  onChange={(e) => handleContractTypeChange(e.target.value as ContractType)}
                  required
                >
                  {CONTRACT_TYPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              {/* Signed Date */}
              <div className="form-group">
                <DatePicker editable label="Ngày ký hợp đồng"
                  value={signedDate}
                  onChange={value => setSignedDate(value)}
                  required
                />
              </div>

              {/* Start Date */}
              <div className="form-group">
                <DatePicker editable label="Ngày bắt đầu"
                  value={startDate}
                  onChange={value => handleStartDateChange(value)}
                  required
                />
              </div>

              {/* End Date */}
              <div className="form-group">
                <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', display: 'block', marginBottom: '6px' }}>
                  Ngày kết thúc {!isIndefinite && <span style={{ color: 'var(--status-error)' }}>*</span>}
                </label>
                {isIndefinite ? (
                  <input
                    type="text"
                    className="form-input"
                    value="Không xác định (Vô thời hạn)"
                    disabled
                    readOnly
                    style={{ background: 'var(--surface-subtle)', color: 'var(--text-tertiary)', cursor: 'not-allowed' }}
                  />
                ) : isAutoEndDate ? (
                  <div>
                    <DatePicker label="Ngày kết thúc" hideLabel
                      value={endDate} onChange={setEndDate}
                      disabled
                      required
                    />
                    <div style={{ fontSize: '11.5px', color: 'var(--status-info)', marginTop: '4px' }}>
                      ✓ Tự động tính theo ngày bắt đầu (
                      {contractType === 'FIXED_1_YEAR' ? '1 năm' : contractType === 'FIXED_2_YEAR' ? '2 năm' : '3 năm'})
                    </div>
                  </div>
                ) : (
                  <div>
                    <DatePicker editable label="Ngày kết thúc"
                      value={endDate}
                      onChange={value => setEndDate(value)}
                      min={addDaysToDate(startDate, 29)}
                      max={addDaysToDate(startDate, 179)}
                      required
                    />
                    <div style={{ display: 'flex', gap: '8px', marginTop: '6px' }}>
                      {PROBATION_PRESETS.map((preset) => {
                        const presetEnd = addDaysToDate(startDate, preset.days - 1)
                        return (
                          <button
                            key={preset.days}
                            type="button"
                            className={`btn btn-sm ${endDate === presetEnd ? 'btn-primary' : 'btn-secondary'}`}
                            onClick={() => setEndDate(presetEnd)}
                            style={{ fontSize: '12px', padding: '4px 8px' }}
                          >
                            {preset.label}
                          </button>
                        )
                      })}
                    </div>
                    <div style={{ fontSize: '11.5px', color: 'var(--text-tertiary)', marginTop: '4px' }}>
                      Thử việc từ 30 đến 180 ngày
                    </div>
                  </div>
                )}
              </div>

              {/* Basic Salary */}
              <div className="form-group">
                <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', display: 'block', marginBottom: '6px' }}>
                  Lương cơ bản (VNĐ) <span style={{ color: 'var(--status-error)' }}>*</span>
                </label>
                <input
                  type="number"
                  className="form-input"
                  value={basicSalary}
                  onChange={(e) => {
                    // Lương BH bám theo lương cơ bản cho đến khi người dùng nhập mức riêng
                    if (insuranceSalary === basicSalary) setInsuranceSalary(e.target.value)
                    setBasicSalary(e.target.value)
                  }}
                  placeholder="Ví dụ: 8000000"
                  min="0"
                  step="100000"
                  required
                  aria-invalid={Boolean(bandProblem)}
                />
                {bandLabel && (
                  <div style={{ marginTop: '4px', fontSize: '12px', color: bandProblem ? 'var(--status-error)' : 'var(--text-tertiary)' }}>
                    {bandProblem || `Khung lương chức vụ ${bandName}: ${bandLabel}`}
                  </div>
                )}
              </div>

              {/* Working hours per week - sp lương lấy giờ/ngày = giá trị này / 6 */}
              <div className="form-group">
                <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', display: 'block', marginBottom: '6px' }}>
                  Thời giờ làm việc <span style={{ color: 'var(--status-error)' }}>*</span>
                </label>
                <select
                  className="form-select"
                  value={workingHours}
                  onChange={(e) => setWorkingHours(Number(e.target.value) as WorkingHoursPerWeek)}
                  required
                >
                  <option value={48}>48 giờ/tuần</option>
                  <option value={44}>44 giờ/tuần</option>
                  <option value={40}>40 giờ/tuần</option>
                </select>
              </div>

              {/* Insurance Salary */}
              <div className="form-group" style={{ gridColumn: 'span 2' }}>
                <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', display: 'block', marginBottom: '6px' }}>
                  Lương đóng bảo hiểm (VNĐ)
                </label>
                <input
                  type="number"
                  className="form-input"
                  value={insuranceSalary}
                  onChange={(e) => setInsuranceSalary(e.target.value)}
                  placeholder="Để trống để lấy bằng lương cơ bản"
                  min="0"
                  step="100000"
                />
              </div>

              {/* Mandatory Deductions - Auto-computed */}
              {(() => {
                const autoInsuranceSalary = parseFloat(insuranceSalary || basicSalary) || 0
                const totalInsuranceDeduction = autoInsuranceSalary * 0.105
                const bhxhAmount = autoInsuranceSalary * 0.08
                const bhytAmount = autoInsuranceSalary * 0.015
                const bhtnAmount = autoInsuranceSalary * 0.01

                return (
                  <div className="form-group" style={{ gridColumn: 'span 2' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                      <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', margin: 0 }}>
                        Trích nộp Bảo hiểm Bắt buộc (10.5%)
                      </label>
                      <span style={{
                        fontSize: '11px',
                        fontWeight: 600,
                        padding: '2px 8px',
                        borderRadius: '4px',
                        backgroundColor: 'var(--surface-subtle)',
                        color: 'var(--text-secondary)',
                        border: '1px solid var(--border-default)'
                      }}>
                        Tự động tính 10.5%
                      </span>
                    </div>
                    <input
                      type="text"
                      className="form-input"
                      value={autoInsuranceSalary ? `- ${formatCurrency(totalInsuranceDeduction)}` : '0 VNĐ'}
                      readOnly
                      disabled
                      style={{
                        backgroundColor: 'var(--surface-subtle)',
                        cursor: 'not-allowed',
                        fontWeight: 600,
                        color: autoInsuranceSalary ? 'var(--status-error)' : 'var(--text-secondary)',
                        fontFamily: 'var(--font-mono)'
                      }}
                    />
                    <div style={{
                      marginTop: '8px',
                      padding: '10px 14px',
                      fontSize: '12px',
                      lineHeight: '1.6',
                      color: 'var(--text-secondary)',
                      backgroundColor: 'var(--surface-subtle)',
                      border: '1px solid var(--border-default)',
                      borderRadius: 'var(--radius-sm)'
                    }}>
                      <div style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        marginBottom: '6px',
                        borderBottom: '1px dashed var(--border-default)',
                        paddingBottom: '6px'
                      }}>
                        <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                          Mức lương làm căn cứ đóng BH:
                        </span>
                        <strong style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}>
                          {formatCurrency(autoInsuranceSalary)}
                        </strong>
                      </div>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 12px' }}>
                        <span>• BHXH (8.0%): <strong>{formatCurrency(bhxhAmount)}</strong></span>
                        <span>|</span>
                        <span>• BHYT (1.5%): <strong>{formatCurrency(bhytAmount)}</strong></span>
                        <span>|</span>
                        <span>• BHTN (1.0%): <strong>{formatCurrency(bhtnAmount)}</strong></span>
                      </div>
                    </div>
                  </div>
                )
              })()}

              {/* Position */}
              <div className="form-group">
                <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', display: 'block', marginBottom: '6px' }}>
                  Chức vụ ghi trên HĐ
                </label>
                <select
                  className="form-select"
                  value={positionId}
                  onChange={(e) => setPositionId(e.target.value)}
                >
                  <option value="">-- Mặc định theo hồ sơ nhân sự --</option>
                  {positions.map((pos) => (
                    <option key={pos.position_id} value={pos.position_id}>
                      {pos.position_name}
                    </option>
                  ))}
                </select>
              </div>

              {/* Department */}
              <div className="form-group">
                <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', display: 'block', marginBottom: '6px' }}>
                  Phòng ban ghi trên HĐ
                </label>
                <select
                  className="form-select"
                  value={departmentId}
                  onChange={(e) => setDepartmentId(e.target.value)}
                >
                  <option value="">-- Mặc định theo hồ sơ nhân sự --</option>
                  {departments.map((d) => (
                    <option key={d.department_id} value={d.department_id}>
                      {d.department_name}
                    </option>
                  ))}
                </select>
              </div>

              {/* File upload */}
              <div className="form-group" style={{ gridColumn: 'span 2' }}>
                <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', display: 'block', marginBottom: '6px' }}>
                  Tệp đính kèm bản scan hợp đồng (PDF)
                </label>
                <input
                  type="file"
                  className="form-input"
                  accept="application/pdf"
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                />
                {!file && !contract?.contract_file_url ? (
                  <div style={{ fontSize: '12px', marginTop: '6px', color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <span style={{ color: 'var(--primary-color)' }}>{Icons.fileText}</span>
                    <span>Để trống để hệ thống <strong>tự động tạo file PDF Hợp đồng lao động chuẩn Bộ luật Lao động</strong>.</span>
                  </div>
                ) : null}
                {contract?.contract_file_url && (
                  <div style={{ fontSize: '12px', marginTop: '6px', color: 'var(--text-secondary)' }}>
                    Bản hiện tại:{' '}
                    <a
                      href={contract.contract_file_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      style={{ color: 'var(--primary-color)', textDecoration: 'underline' }}
                    >
                      Xem file PDF đã đính kèm
                    </a>
                  </div>
                )}
              </div>

              {/* Notes */}
              <div className="form-group" style={{ gridColumn: 'span 2' }}>
                <label className="form-label" style={{ fontWeight: 500, fontSize: '13px', display: 'block', marginBottom: '6px' }}>
                  Ghi chú điều khoản / phụ lục
                </label>
                <textarea
                  className="form-input"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  rows={3}
                  placeholder="Nhập ghi chú thêm về hợp đồng nếu có..."
                  style={{ resize: 'vertical' }}
                />
              </div>
            </div>
          </div>

          {/* Footer with generous spacing from modal edges */}
          <div
            className="modal-footer"
            style={{
              flexShrink: 0,
              padding: '16px 20px',
              borderTop: '1px solid var(--border-default)',
              display: 'flex',
              justifyContent: 'flex-end',
              gap: '10px',
              margin: 0,
            }}
          >
            <button
              type="button"
              className="btn btn-secondary"
              onClick={onClose}
              disabled={loading}
            >
              Hủy bỏ
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={loading}
              style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
            >
              {loading ? Icons.loader : (isEdit ? Icons.edit : Icons.plus)}
              <span>{loading ? 'Đang xử lý...' : (isEdit ? 'Cập nhật hợp đồng' : 'Tạo hợp đồng')}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

export default ContractFormDialog
