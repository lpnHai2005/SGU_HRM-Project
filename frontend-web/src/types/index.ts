// ============================================
// TypeScript Type Definitions for HRM System
// ============================================

export type UserRole = 'ADMIN' | 'DIRECTOR' | 'HR_MANAGER' | 'STORE_MANAGER' | 'EMPLOYEE';

export interface UserProfile {
  user_id: number;
  username: string;
  email: string;
  phone?: string | null;
  avatar_url?: string | null;
  is_active: boolean;
  roles: string[];
  permissions: string[];
  employee_id?: number | null;
  employee_code?: string | null;
  full_name?: string | null;
  department_name?: string | null;
  position_name?: string | null;
  store_name?: string | null;
  store_id?: number | null;
}

export interface LoginRequest {
  username: string;
  password: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user_id: number;
  username: string;
  full_name?: string | null;
  avatar_url?: string | null;
  roles: string[];
  permissions: string[];
  employee_id?: number | null;
  store_id?: number | null;
  store_name?: string | null;
}

export interface TestAccountResponse {
  username: string;
  role: string;
  name: string;
  desc: string;
}

export interface Employee {
  employee_id: number;
  employee_code?: string | null;
  first_name: string;
  last_name: string;
  full_name?: string | null;
  gender?: string | null;
  dob?: string | null;
  identity_card?: string | null;
  phone?: string | null;
  personal_email?: string | null;
  company_email?: string | null;
  permanent_address?: string | null;
  current_address?: string | null;
  store_id?: number | null;
  department_id?: number | null;
  position_id?: number | null;
  education_level_id?: number | null;
  join_date?: string | null;
  employment_status?: string | null;
  bank_account_number?: string | null;
  bank_name?: string | null;
  department_name?: string | null;
  position_name?: string | null;
  store_name?: string | null;
  education_level_name?: string | null;
  created_at?: string | null;
  basic_salary?: number;
  identity_issued_date?: string | null;
  identity_issued_place?: string | null;
  tax_code?: string | null;
  insurance_code?: string | null;
  resignation_date?: string | null;
  avatar?: string | null;
}

export interface EmployeeWorkHistoryEntry {
  history_id: number;
  effective_date: string;
  request_type: import('./promotion').PromotionType | null;
  decision_number: string | null;
  reason: string | null;
  promotion_request_id: number | null;
  position_changed: boolean;
  department_changed: boolean;
  store_changed: boolean;
  old_position_name: string | null;
  new_position_name: string | null;
  old_department_name: string | null;
  new_department_name: string | null;
  old_store_name: string | null;
  new_store_name: string | null;
}

export interface EmployeeWorkHistoryData {
  entries: EmployeeWorkHistoryEntry[];
  departure: {
    status: 'RESIGNED' | 'TERMINATED';
    date: string | null;
    reference_id: number | null;
  } | null;
}

export type EmployeeOption = Pick<Employee,
  'employee_id' | 'employee_code' | 'first_name' | 'last_name' | 'full_name' |
  'store_id' | 'store_name' | 'department_id' | 'department_name' |
  'position_id' | 'position_name' | 'employment_status'
>

export interface EmployeeCreate {
  employee_code?: string;
  first_name: string;
  last_name: string;
  gender?: string;
  dob?: string;
  identity_card?: string;
  phone?: string;
  personal_email?: string;
  company_email?: string;
  permanent_address?: string;
  current_address?: string;
  store_id?: number;
  department_id?: number;
  position_id?: number;
  education_level_id?: number;
  join_date?: string;
  employment_status?: string;
  bank_account_number?: string;
  bank_name?: string;
  basic_salary?: number;
}

export interface EmployeeUpdate {
  first_name?: string;
  last_name?: string;
  gender?: string;
  dob?: string;
  identity_card?: string;
  identity_issued_date?: string;
  identity_issued_place?: string;
  phone?: string;
  personal_email?: string;
  company_email?: string;
  permanent_address?: string;
  current_address?: string;
  avatar?: string;
  // store/department/position chỉ đổi qua quy trình đề xuất (promotionApi.create)
  education_level_id?: number;
  join_date?: string;
  resignation_date?: string;
  employment_status?: string;
  bank_account_number?: string;
  bank_name?: string;
  tax_code?: string;
  insurance_code?: string;
  basic_salary?: number;
}

export interface Contract {
  contract_id: number;
  contract_number: string;
  employee_id: number;
  employee_name?: string;
  employee_code?: string;
  contract_type: string;
  start_date: string;
  end_date?: string;
  basic_salary?: number;
  insurance_salary?: number;
  salary_percentage?: number;
  working_hours_per_week?: number;
  signed_date?: string;
  status: string;
  notes?: string;
  note?: string;
  signer_name?: string;
  position_name?: string;
  department_name?: string;
  store_name?: string;
  created_at?: string;
  contract_file_url?: string;
}

export interface ContractCreate {
  employee_id: number;
  contract_number?: string;
  contract_type: string;
  start_date: string;
  end_date?: string;
  basic_salary?: number;
  insurance_salary?: number;
  salary_percentage?: number;
  working_hours_per_week?: number;
  signed_date?: string;
}

export interface ContractUpdate {
  contract_type?: string;
  start_date?: string;
  end_date?: string;
  basic_salary?: number;
  insurance_salary?: number;
  salary_percentage?: number;
  working_hours_per_week?: number;
  signed_date?: string;
  status?: string;
}

export interface Lookups {
  departments: Array<{
    department_id: number;
    department_code: string;
    department_name: string;
  }>;
  stores: Array<{
    store_id: number;
    store_code: string;
    store_name: string;
    district?: string;
    city?: string;
  }>;
  positions: Array<{
    position_id: number;
    position_code: string;
    position_name: string;
    position_allowance?: number;
  }>;
  education_levels: Array<{
    education_level_id: number;
    level_code: string;
    level_name: string;
  }>;
  work_shifts: Array<{
    shift_id: number;
    shift_code: string;
    shift_name: string;
    start_time: string;
    end_time: string;
    work_hours: number;
  }>;
}

export interface Attendance {
  attendance_id: number;
  employee_id: number;
  employee_name?: string | null;
  store_id?: number | null;
  store_name?: string | null;
  shift_id?: number | null;
  shift_name?: string | null;
  work_date: string;
  check_in_time?: string | null;
  check_out_time?: string | null;
  late_minutes?: number;
  early_minutes?: number;
  overtime_hours?: number;
  actual_work_hours?: number;
  status: string;
  notes?: string | null;
  holiday_name?: string | null;
  is_weekend?: boolean;
  is_holiday?: boolean;
}

/** Một dòng trong Danh mục ca (API /work-shifts). */
export interface WorkShiftCatalogItem {
  shift_id: number;
  shift_code: string;
  shift_name: string;
  start_time: string;
  end_time: string;
  work_hours: number;
  /** Nghỉ giữa ca không tính giờ (phút). Ca bán lẻ nghỉ luân phiên = 0. */
  break_minutes?: number | null;
  is_active?: boolean | null;
}

export interface WorkShiftUpdate {
  shift_name: string;
  start_time: string;
  end_time: string;
  work_hours: number;
  break_minutes: number;
  is_active: boolean;
}

export interface WorkShift {
  shift_id: number;
  shift_code?: string;
  shift_name: string;
  start_time: string;
  end_time: string;
  work_hours: number;
}

export interface CheckInRequest {
  employee_id?: number;
  shift_id?: number;
  notes?: string;
  note?: string;
  signer_name?: string;
  device_info?: string;
  location?: string;
}

export interface CheckOutRequest {
  attendance_id?: number;
  notes?: string;
  note?: string;
  signer_name?: string;
  location?: string;
}

export interface CheckInResponse {
  message: string;
  attendance_id: number;
  employee_name?: string;
  time: string;
  status: string;
  late_minutes: number;
  shift_name?: string;
}

export interface CheckOutResponse {
  message: string;
  attendance_id: number;
  check_out_time: string;
  actual_work_hours: number;
  overtime_hours: number;
  early_minutes: number;
  status: string;
}

export interface TodayAttendanceStatus {
  can_check_in: boolean;
  can_check_out: boolean;
  cooldown_seconds_remaining: number;
  next_check_in_at: string | null;
  work_date: string;
  has_checked_in: boolean;
  has_checked_out: boolean;
  attendance_id: number | null;
  check_in_time: string | null;
  check_out_time: string | null;
  late_minutes: number;
  early_minutes: number;
  actual_work_hours: number;
  overtime_hours: number;
  status: string;
  shift_id: number | null;
  shift_name: string | null;
  store_id?: number | null;
  store_name?: string | null;
  notes?: string | null;
}

export interface AttendanceSummary {
  period: string;
  month: number;
  year: number;
  employee_id?: number;
  employee_name?: string;
  working_days: {
    standard_days: number;
    actual_days: number;
    total_hours: number;
    payroll_time_adjustment_minutes: number;
    payroll_time_adjustment_hours: number;
    calendar_days?: number;
    sundays_count?: number;
    holidays_count?: number;
    auto_standard_days?: number;
    manual_standard_days?: number | null;
    is_manual_override?: boolean;
    is_locked?: boolean;
    reason?: string | null;
  };
  leave_quota: {
    annual_leave: number;
    used_leave: number;
    remaining_leave: number;
  };
  late_arrivals: {
    count: number;
    minutes: number;
  };
  early_departures: {
    count: number;
    minutes: number;
  };
  extra_work: {
    hours: number;
  };
  business_trips: {
    days: number;
  };
  overtime: {
    shifts_count: number;
    hours: number;
    approved_hours?: number;
    verified_hours?: number;
    unverified_outside_hours?: number;
    normal_hours?: number;
    weekend_hours?: number;
    holiday_hours?: number;
    source_available?: boolean;
  };
  compensatory_leave: {
    total: number;
  };
}

export interface ShiftSchedule {
  schedule_id: number;
  employee_id: number;
  employee_name?: string;
  store_id: number;
  store_name?: string;
  shift_id: number;
  shift_name?: string;
  work_date: string;
  notes?: string;
  note?: string;
  signer_name?: string;
}

export interface ShiftScheduleCreate {
  employee_id: number;
  store_id: number;
  shift_id: number;
  work_date: string;
  notes?: string;
  note?: string;
  signer_name?: string;
}

export interface WorkSchedule {
  schedule_id: number;
  employee_id: number;
  employee_name: string;
  employee_code?: string;
  department_id?: number | null;
  employment_status?: string | null;
  position_id?: number | null;
  position_name?: string | null;
  store_id: number;
  store_name: string;
  shift_id: number;
  shift_name: string;
  start_time: string;
  end_time: string;
  work_hours?: number;
  work_date: string;
  notes?: string | null;
  cancelled_at?: string | null;
  approved_leave?: boolean;
  fixed_rule_id?: number | null;
  /** Cảnh báo không chặn từ API phân ca (nếu có). */
  warnings?: string[];
}

export interface WorkScheduleQuery {
  position_id?: number;
  shift_id?: number;
  day: string;
  view: 'day' | 'week' | 'month';
  date_from?: string;
  date_to?: string;
  employee_id?: number;
  department_id?: number;
  store_id?: number;
  include_cancelled?: boolean;
  compact?: boolean;
}

export interface WorkScheduleWrite {
  employee_id: number;
  store_id: number;
  shift_id: number;
  work_date: string;
  notes?: string;
  note?: string;
  signer_name?: string;
  reason: string;
}

export type OvertimeRequestStatus =
  | 'DRAFT'
  | 'PENDING_EMPLOYEE_CONFIRMATION'
  | 'PENDING_HR'
  | 'APPROVED'
  | 'REJECTED'
  | 'EMPLOYEE_DECLINED'
  | 'CANCELLED'
  | 'REVOKED'
  | 'REPLACED'

export type OvertimeReconciliationStatus =
  | 'PENDING_RECONCILIATION' | 'NEEDS_REVIEW' | 'VERIFIED' | 'REJECTED'

export type OvertimeExecutionStatus =
  | 'NOT_STARTED' | 'IN_PROGRESS' | 'ENDED' | 'ATTENDANCE_INCOMPLETE'

export type OvertimeReconciliationCaseType = 'EXPLANATION' | 'REVIEW_REQUEST'
export type OvertimeReconciliationCaseStatus = 'OPEN' | 'RESPONDED' | 'CLOSED' | 'ACCEPTED' | 'DECLINED'

export interface OvertimeReconciliationCaseEvent {
  case_event_id: number
  actor_id: number
  action: string
  from_status: OvertimeReconciliationCaseStatus | null
  to_status: OvertimeReconciliationCaseStatus
  version: number
  reason?: string | null
  details: Record<string, unknown>
  created_at: string
}

export interface OvertimeReconciliationCase {
  case_id: number
  request_id: number
  reconciliation_version: number
  case_type: OvertimeReconciliationCaseType
  status: OvertimeReconciliationCaseStatus
  version: number
  opened_by: number
  reason: string
  employee_response?: string | null
  responded_by?: number | null
  responded_at?: string | null
  resolved_by?: number | null
  resolved_at?: string | null
  resolution_reason?: string | null
  created_at: string
  updated_at: string
  events: OvertimeReconciliationCaseEvent[]
}

export interface OvertimeReconciliation {
  request_id: number
  request_status: OvertimeRequestStatus
  request_eligible?: boolean
  status: OvertimeReconciliationStatus
  effective_status: OvertimeReconciliationStatus
  display_status?: OvertimeReconciliationStatus
  execution_status?: OvertimeExecutionStatus
  reconciliation_window_open?: boolean
  version: number
  proposed_microseconds: number
  verified_microseconds: number | null
  payable_microseconds: number
  actual_microseconds: number
  source_current: boolean
  attendance_ids: number[]
  attendance_sources: Array<{
    attendance_id: number
    store_id: number | null
    check_in_time: string
    check_out_time: string | null
    overlap_starts_at: string | null
    overlap_ends_at: string | null
    schedule_status: string | null
    planned_starts_at: string | null
    planned_ends_at: string | null
  }>
  eligible_intervals: Array<{ starts_at: string; ends_at: string }>
  review_issues: string[]
  decision_reason?: string | null
  reviewed_by?: number | null
  reviewed_at?: string | null
  events: Array<{
    event_id: number
    actor_id: number
    action: string
    from_status: OvertimeReconciliationStatus | null
    to_status: OvertimeReconciliationStatus
    version: number
    reason: string | null
    old_values: Record<string, unknown> | null
    new_values: Record<string, unknown>
    created_at: string
  }>
  exception_workflow_available?: boolean
  exception_cases?: OvertimeReconciliationCase[]
}

export interface OvertimeRequest {
  request_id: number
  employee_id: number
  employee_name: string
  employee_code?: string | null
  store_id: number
  store_name: string
  work_date: string
  starts_at: string
  ends_at: string
  reason: string
  notes?: string | null
  status: OvertimeRequestStatus
  request_type?: 'STANDARD' | 'AMENDMENT'
  parent_request_id?: number | null
  replaced_by_request_id?: number | null
  created_by: number
  created_at?: string | null
  creator_username?: string | null
  reviewer_username?: string | null
  reviewed_by?: number | null
  reviewed_at?: string | null
  employee_confirmed_at?: string | null
  rejection_reason?: string | null
  revoke_requested_by?: number | null
  revoke_requested_at?: string | null
  revoke_reason?: string | null
  revoke_decided_by?: number | null
  revoke_decided_at?: string | null
  revoke_decision?: 'APPROVED' | 'REJECTED' | null
  revoke_decision_reason?: string | null
  revoked_by?: number | null
  revoked_at?: string | null
  revocation_reason?: string | null
  is_overdue?: boolean
  overdue_state?: string | null
  lifecycle?: {
    eligible: boolean
    attendance_linked: boolean
    blocking_attendance_id?: number | null
    revocation_pending: boolean
  }
  related_requests?: Array<{
    request_id: number
    request_type: 'STANDARD' | 'AMENDMENT'
    parent_request_id?: number | null
    replaced_by_request_id?: number | null
    status: OvertimeRequestStatus
    work_date: string
    starts_at: string
    ends_at: string
    reason: string
    created_by: number
    created_at: string
  }>
  updated_at?: string | null
  events?: Array<{
    event_id: number
    actor_id: number
    actor_username?: string | null
    action: string
    from_status?: string | null
    to_status: string
    reason?: string | null
    created_at: string
  }>
  approval_context?: {
    related_schedules: Array<{
      schedule_id: number
      work_date: string
      shift_name: string
      starts_at: string
      ends_at: string
      overlaps_overtime: boolean
    }>
    conflicts: Array<{
      code: string
      message: string
      schedule_id?: number
      request_id?: number
      leave_request_id?: number
    }>
  }
}

export interface LeaveType {
  leave_type_id: number;
  type_code: string;
  type_name: string;
  is_paid: boolean;
  max_days_allowed: number;
  requires_attachment?: boolean;
}

export interface LeaveBalance {
  employee_id: number;
  employee_name?: string | null;
  annual_leave_total: number;
  annual_leave_used: number;
  annual_leave_remaining: number;
  sick_leave_used: number;
  pending_leave_days?: number;
  maternity_leave_used?: number;
  unpaid_leave_used?: number;
  seniority_bonus_days?: number;
}

export interface LeaveRequest {
  request_id: number;
  employee_id: number;
  employee_code?: string | null;
  employee_name?: string | null;
  store_id?: number | null;
  store_name?: string | null;
  department_name?: string | null;
  position_name?: string | null;
  leave_type_id: number;
  leave_type_name?: string | null;
  leave_type_code?: string | null;
  is_paid?: boolean | null;
  start_date: string;
  end_date: string;
  total_days?: number;
  reason?: string | null;
  status: string;
  attachment_url?: string | null;
  store_manager_id?: number | null;
  store_manager_name?: string | null;
  store_approved_at?: string | null;
  store_manager_note?: string | null;
  hr_approver_id?: number | null;
  hr_approver_name?: string | null;
  hr_approved_at?: string | null;
  director_approver_id?: number | null;
  director_approver_name?: string | null;
  director_approved_at?: string | null;
  rejection_reason?: string | null;
  rejected_by_id?: number | null;
  rejected_by_name?: string | null;
  rejected_by_role?: string | null;
  rejected_at?: string | null;
  is_store_manager_request?: boolean | null;
  is_hr_or_admin_request?: boolean | null;
  employment_status?: string | null;
  resignation_date?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface MaternityDetailsInput {
  benefit_category:
    | 'CHILDBIRTH_FEMALE'
    | 'PATERNITY_MALE'
    | 'PRENATAL_CHECKUP'
    | 'MISCARRIAGE_STILLBIRTH'
    | 'ADOPTION_UNDER_6M'
    | 'CONTRACEPTION'
    | 'POSTPARTUM_RECOVERY';
  eligibility_rule:
    | 'STD_6_IN_12'
    | 'MEDICAL_REST_3_IN_12'
    | 'INFERTILITY_6_IN_24'
    | 'NO_MIN_MONTHS';
  prior_bhxh_months_override?: number;
  delivery_date?: string | null;
  children_count?: number;
  is_cesarean_or_preterm?: boolean;
  early_return_date?: string | null;
  lump_sum_period?: string | null;
  payout_mode?: 'COMPANY_ADVANCE' | 'BHXH_DIRECT';
  notes?: string | null;
}

export interface LeaveRequestCreate {
  employee_id?: number | null;
  leave_type_id: number;
  start_date: string;
  end_date: string;
  total_days: number;
  reason: string;
  attachment_url?: string;
  maternity_details?: MaternityDetailsInput;
}

export interface LeaveApproveRequest {
  note?: string;
}

export interface LeaveRejectRequest {
  rejection_reason: string;
}

export interface PayrollDetail {
  detail_id: number;
  item_code: string;
  item_name: string;
  item_type: string;
  calculation_formula?: string | null;
  amount?: number;
  notes?: string | null;
}

export interface PayrollProjectAllowanceItem {
  project_id: number;
  project_code?: string | null;
  project_name: string;
  project_role: string;
  project_role_name?: string | null;
  project_status?: string | null;
  eff_start?: string | null;
  eff_end?: string | null;
  active_days: number;
  month_days: number;
  tier_pct: number;
  monthly_allowance: number;
  earned_amount: number;
}

export interface Payroll {
  payroll_id: number;
  employee_id: number;
  employee_code?: string | null;
  employee_name?: string | null;
  store_name?: string | null;
  position_name?: string | null;
  join_date?: string | null;
  salary_period: string;
  standard_working_days?: number;
  actual_working_days?: number;
  paid_leave_days?: number;
  holiday_paid_days?: number;
  unpaid_leave_days?: number;
  absent_days?: number;
  resignation_date?: string | null;
  confirmed_absent_days?: number;
  confirmed_absent_dates?: string[];
  pre_join_days?: number;
  post_resign_days?: number;            // Số ngày vắng mặt không phép
  daily_standard_hours?: number;   // Định mức giờ làm việc chuẩn mỗi ngày
  unworked_hours?: number;
  time_deduction_amount?: number;
  contract_salary?: number;
  total_earnings?: number;
  total_allowances?: number;
  total_bonuses?: number;
  total_deductions?: number;
  actual_base_salary?: number;
  actual_base_salary_formula?: string | null;
  overtime_salary?: number;
  position_allowance?: number;
  seniority_allowance?: number;
  project_allowance?: number;
  meal_transport_allowance?: number;
  commission_amount?: number;
  bonus_amount?: number;
  holiday_bonus?: number;
  productivity_bonus?: number;
  gross_income?: number;
  bhxh_amount?: number;
  bhyt_amount?: number;
  bhtn_amount?: number;
  total_insurance?: number;
  personal_income_tax?: number;
  penalty_deduction?: number;
  absent_penalty_deduction?: number;
  total_deduction?: number;
  net_salary?: number;
  attendance_actual_days?: number;
  attendance_hours?: number;
  attendance_late_minutes?: number;
  attendance_early_minutes?: number;
  attendance_actual_overtime_hours?: number;
  attendance_approved_overtime_hours?: number;
  manual_addition?: number;
  manual_deduction?: number;
  adjustment_reason?: string | null;
  extra_allowance_amount?: number;
  extra_penalty_amount?: number;
  payment_status?: string;
  payment_date?: string | null;
  maternity_leave_days?: number;
  maternity_calendar_days?: number;
  maternity_bhxh_benefit?: number;
  maternity_bhxh_monthly?: number;
  maternity_bhxh_lump_sum?: number;
  maternity_bhxh_recovery?: number;
  maternity_company_support?: number;
  bhxh_payout_mode?: 'COMPANY_ADVANCE' | 'BHXH_DIRECT' | string;
  is_insurance_exempt?: boolean;
  details?: PayrollDetail[];
  project_allowance_items?: PayrollProjectAllowanceItem[];
}

export interface SalesRecordCreate {
  employee_id: number;
  store_id: number;
  salary_period?: string;
  phone_revenue?: number;
  laptop_revenue?: number;
  accessory_revenue?: number;
  target_kpi?: number;
}

export interface Role {
  role_id: number;
  role_code: string;
  role_name: string;
  description?: string | null;
  permissions?: string[];
}

export interface Permission {
  permission_id: number;
  permission_code: string;
  permission_name: string;
  module: string;
}

export interface RBACMatrixItem {
  permission_code: string;
  permission_name: string;
  module: string;
  roles: Record<string, boolean>;
}

export interface User {
  user_id: number;
  username: string;
  email: string;
  phone?: string | null;
  avatar_url?: string | null;
  is_active: boolean;
  last_login?: string | null;
  employee_id?: number | null;
  employee_code?: string | null;
  full_name?: string | null;
  department_name?: string | null;
  store_name?: string | null;
  roles: string[];
  created_at?: string | null;
}

export interface UserCreate {
  username: string;
  password: string;
  email: string;
  phone?: string;
  employee_id?: number | null;
  role_id?: number;
  role_ids?: number[];
}

export interface UserUpdate {
  email?: string;
  phone?: string | null;
  employee_id?: number | null;
  is_active?: boolean;
  role_id?: number;
  role_ids?: number[];
  password?: string;
}

export interface AuditLog {
  log_id: number;
  user_id?: number | null;
  username?: string | null;
  action: string;
  entity_name: string;
  entity_id?: string | number | null;
  old_values?: any;
  new_values?: any;
  ip_address?: string | null;
  created_at: string;
}

// ============================================
// Report & Dashboard Types
// ============================================

export interface DemographicsGroupItem {
  [key: string]: string | number;
  total: number;
}

export interface DemographicsReportData {
  total_employees?: number;
  summary?: {
    total_employees: number;
    avg_basic_salary: number;
    min_basic_salary: number;
    max_basic_salary: number;
    avg_seniority_years: number;
    top_education: string;
    top_salary_bracket: string;
    top_seniority_group: string;
  };
  education: Array<{ education_level: string; total: number; percent?: number }>;
  salary_range: Array<{ salary_range: string; total: number; percent?: number }>;
  seniority: Array<{ seniority_group: string; total: number; percent?: number }>;
  gender?: Array<{ gender: string; total: number }>;
  age_group?: Array<{ age_group: string; total: number }>;
  details?: any[];
}

export interface HeadcountTrendPoint {
  month: string;
  hired: number;
  resigned: number;
  active_total: number;
}

export interface PayrollTrendPoint {
  period: string;
  employee_count: number;
  gross_total: number;
  net_total: number;
  insurance_total: number;
  bonus_total: number;
}

export interface AttendanceSummaryData {
  period: string;
  total_records: number;
  by_status: Array<{
    status: string;
    label: string;
    count: number;
    rate: number;
  }>;
  total_working_hours: number;
  total_ot_hours: number;
  total_late_minutes: number;
  on_time_rate: number;
  details?: any[];
  by_store?: Array<{
    store_id: number;
    store_name: string;
    total_records: number;
    on_time_count: number;
    on_time_rate: number;
    total_working_hours: number;
    total_ot_hours: number;
  }>;
}

export interface LeaveSummaryData {
  period: string;
  total_requests: number;
  by_type: Array<{
    type_name: string;
    count: number;
    days: number;
  }>;
  by_status: Array<{
    status: string;
    label: string;
    count: number;
  }>;
  details?: any[];
  by_store?: Array<{
    store_id: number;
    store_name: string;
    total_requests: number;
  }>;
}

export interface SalesPerformanceReportData {
  records: Array<{
    employee_id: number;
    employee_code?: string;
    employee_name: string;
    store_name?: string;
    salary_period: string;
    phone_revenue: number;
    laptop_revenue: number;
    accessory_revenue: number;
    total_revenue: number;
    target_kpi: number;
    kpi_completion_rate: number;
    commission_amount: number;
  }>;
  summary: {
    total_sales_employees: number;
    total_phone_revenue: number;
    total_laptop_revenue: number;
    total_accessory_revenue: number;
    grand_total_revenue: number;
    total_target_kpi: number;
    avg_kpi_completion_rate: number;
    total_commission_paid: number;
  };
}

export interface HRStatusReportData {
  store_id: number;
  store_name: string;
  total_staff: number;
  working_staff?: number;
  active_staff: number;
  probation_staff: number;
  on_leave_staff?: number;
  resigned_staff: number;
  new_hire_staff?: number;
  total_contract_salary: number;
}

export interface ProjectRole {
  role_code: string;
  role_name: string;
  description?: string | null;
  display_order?: number;
  is_active?: boolean;
  created_at?: string;
  contract_file_url?: string;
}

export interface ProjectRoleAllowance {
  id?: number;
  project_id: number;
  role_code: string;
  role_name?: string | null;
  allowance_amount: number;
  notes?: string | null;
  created_at?: string;
  contract_file_url?: string;
  updated_at?: string;
}

export interface ProjectMember {
  project_member_id: number;
  project_id: number;
  employee_id: number;
  employee_code?: string;
  employee_name: string;
  position_name?: string;
  project_role: string;
  project_allowance: number;
  joined_date: string;
  left_date?: string | null;
  is_active: boolean;
}

export interface Project {
  project_id: number;
  project_code: string;
  project_name: string;
  description?: string | null;
  start_date: string;
  end_date?: string | null;
  status: string;
  budget?: number | null;
  role_allowances?: ProjectRoleAllowance[];
  members: ProjectMember[];
}

export interface PositionAllowance {
  position_id: number;
  position_name: string;
  position_allowance: number;
  position_coefficient?: number;
}

export interface PayrollPolicySetting {
  setting_id: number;
  setting_key: string;
  setting_name: string;
  setting_group: string;
  numeric_value: number;
  unit?: string;
  description?: string | null;
  is_active: boolean;
  updated_at?: string;
}

export interface PayrollPeriodBonus {
  bonus_id: number;
  salary_period: string;
  bonus_code: string;
  bonus_name: string;
  calculation_type: 'FIXED_AMOUNT' | 'COEFFICIENT' | 'CONTRACT_SALARY' | string;
  base_amount: number;
  applies_to?: string;
  is_recurring?: boolean;
  is_active: boolean;
  created_at?: string;
  contract_file_url?: string;
  updated_at?: string;
}


export interface PublicHoliday {
  holiday_id: number;
  holiday_date: string;
  holiday_name: string;
  notes?: string | null;
  created_by?: number | null;
  created_at?: string;
  warning?: string | null;
  adjusted_leaves_count?: number | null;
}

export interface PayrollPeriodWorkingDays {
  salary_period: string;
  calendar_days: number;
  sundays_count: number;
  holidays_count: number;
  auto_standard_days: number;
  manual_standard_days?: number | null;
  locked_standard_days?: number | null;
  applied_standard_days: number;
  is_manual_override: boolean;
  is_locked: boolean;
  reason?: string | null;
  updated_at?: string | null;
  is_sync_needed?: boolean;
  draft_standard_days?: number | null;
}


// ============================================
// Payroll Excel Import Types
// ============================================

export interface PayrollImportRecord {
  row_index?: number | null;
  employee_code: string;
  full_name?: string | null;
  action?: 'CREATE' | 'UPDATE' | 'DELETE' | 'UNCHANGED';
  override_attendance?: boolean;
  actual_working_days?: number | null;
  paid_leave_days?: number | null;
  actual_working_days_before?: number | null;
  paid_leave_days_before?: number | null;
  actual_working_days_after?: number | null;
  paid_leave_days_after?: number | null;
  holiday_paid_days?: number;
  extra_commission: number;
  extra_bonus: number;
  extra_allowance: number;
  extra_penalty: number;
  note?: string | null;
  net_before?: number | null;
  net_after?: number | null;
  gross_before?: number | null;
  gross_after?: number | null;
}

export interface PayrollImportError {
  row_index?: number;
  row?: number;
  employee_code?: string;
  field: string;
  reason: string;
}

export interface PayrollImportWarning {
  employee_code?: string;
  type: string;
  message: string;
}

export interface PayrollImportSummaryTotals {
  employees: number;
  total_gross: number;
  total_insurance: number;
  total_net: number;
}

export interface PayrollImportPreviewResponse {
  salary_period: string;
  file_name: string;
  source_type?: 'PAYROLL_EXPORT' | 'PAYROLL_EXPORT_LEGACY' | 'IMPORT_TEMPLATE' | string;
  standard_working_days: number;
  template_stamp: string;
  counts: {
    create: number;
    update: number;
    delete: number;
    unchanged: number;
    invalid: number;
    warnings?: number;
  };
  invalid_records: PayrollImportError[];
  warnings: PayrollImportWarning[];
  records: PayrollImportRecord[];
  import_summary: PayrollImportSummaryTotals;
  period_summary_before?: PayrollImportSummaryTotals;
  period_summary: PayrollImportSummaryTotals;
}

export interface PayrollImportConfirmRequest {
  salary_period: string;
  file_name: string;
  template_stamp: string;
  records: Array<{
    row_index?: number | null;
    employee_code: string;
    actual_working_days?: number | null;
    paid_leave_days?: number | null;
    extra_commission: number;
    extra_bonus: number;
    extra_allowance: number;
    extra_penalty: number;
    note?: string | null;
  }>;
}

export interface PayrollImportConfirmResponse {
  message: string;
  batch_id: number;
  salary_period: string;
  total_records: number;
  counts: {
    create: number;
    update: number;
    delete: number;
    unchanged: number;
  };
  totals: {
    gross: number;
    net: number;
    insurance: number;
  };
}

export interface PayrollImportStatusBatch {
  batch_id: number;
  salary_period: string;
  file_name: string;
  total_records: number;
  status: string;
  total_gross?: number;
  total_net?: number;
  total_insurance?: number;
  created_at?: string;
  imported_by_name?: string;
}

export interface PayrollImportStatusResponse {
  salary_period: string;
  override_count: number;
  batches: PayrollImportStatusBatch[];
}

/** Giải trình giờ được tính lương từng ca (API /payrolls/{id}/time-breakdown). */
export interface PayrollTimeSession {
  attendance_id: number;
  work_date: string;
  shift_name?: string | null;
  scheduled_start?: string | null;
  scheduled_end?: string | null;
  shift_hours?: number | null;
  break_minutes: number;
  check_in_time?: string | null;
  check_out_time?: string | null;
  late_minutes: number;
  early_minutes: number;
  present_hours?: number | null;
  in_shift_hours?: number | null;
  outside_schedule_hours?: number;
  break_deducted_hours: number;
  grace_credit_hours: number;
  ot_paid_hours: number;
  over_cap_hours: number;
  payable_hours: number;
  short_hours: number;
  is_excluded: boolean;
  payroll_hold: boolean;
  is_holiday?: boolean;
  holiday_name?: string | null;
}

export interface PayrollTimeBreakdown {
  payroll_id: number;
  late_tolerance_minutes: number;
  holiday_paid_days?: number;
  required_hours: number;
  payable_hours: number;
  present_hours: number;
  unworked_hours: number;
  in_shift_short_hours: number;
  sessions: PayrollTimeSession[];
}
