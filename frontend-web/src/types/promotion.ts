// ============================================
// Promotion / transfer requests & contract amendments
// Quy trình: docs/specs/TECHZONE_PROMOTION_WORKFLOW.md
// ============================================

export type PromotionStatus = 'PENDING' | 'APPROVED' | 'SIGNED' | 'APPLIED' | 'REJECTED' | 'CANCELLED';
export type PromotionType = 'TRANSFER' | 'PROMOTION' | 'DEMOTION';
export type AmendmentStatus = 'DRAFT' | 'ACTIVE' | 'CANCELLED';

export const PROMOTION_STATUS_LABELS: Record<PromotionStatus, string> = {
  PENDING: 'Chờ Giám đốc duyệt',
  APPROVED: 'Đã duyệt, chờ ký phụ lục',
  SIGNED: 'Đã ký, chờ ngày hiệu lực',
  APPLIED: 'Đã áp dụng',
  REJECTED: 'Bị từ chối',
  CANCELLED: 'Đã huỷ',
};

export const PROMOTION_STATUS_BADGE: Record<PromotionStatus, string> = {
  PENDING: 'badge-status paused',
  APPROVED: 'badge-status info',
  SIGNED: 'badge-status info',
  APPLIED: 'badge-status running',
  REJECTED: 'badge-status rejected',
  CANCELLED: 'badge-status scheduled',
};

export const PROMOTION_TYPE_LABELS: Record<PromotionType, string> = {
  TRANSFER: 'Điều chuyển',
  PROMOTION: 'Thăng chức / tăng lương',
  DEMOTION: 'Giáng chức / giảm lương',
};

export const AMENDMENT_STATUS_LABELS: Record<AmendmentStatus, string> = {
  DRAFT: 'Nháp, chờ ký',
  ACTIVE: 'Đã hiệu lực',
  CANCELLED: 'Đã huỷ',
};

export const AMENDMENT_STATUS_BADGE: Record<AmendmentStatus, string> = {
  DRAFT: 'badge-status paused',
  ACTIVE: 'badge-status running',
  CANCELLED: 'badge-status scheduled',
};

export interface PromotionRequest {
  request_id: number;
  employee_id: number;
  employee_code: string;
  employee_name: string;
  contract_id: number;
  contract_number: string;
  request_type: PromotionType;
  status: PromotionStatus;
  effective_date: string;
  appointment_date?: string | null;
  decision_number: string;
  reason: string;
  attachment_url?: string | null;
  old_position_id?: number | null;
  old_position_name?: string | null;
  new_position_id: number;
  new_position_name?: string | null;
  old_department_id?: number | null;
  old_department_name?: string | null;
  new_department_id?: number | null;
  new_department_name?: string | null;
  old_store_id?: number | null;
  old_store_name?: string | null;
  new_store_id?: number | null;
  new_store_name?: string | null;
  old_basic_salary?: number | null;
  new_basic_salary: number;
  new_insurance_salary?: number | null;
  requested_by: number;
  requested_by_name?: string | null;
  requested_at: string;
  reviewed_by?: number | null;
  reviewed_by_name?: string | null;
  reviewed_at?: string | null;
  rejection_reason?: string | null;
  cancel_reason?: string | null;
  applied_at?: string | null;
  amendment_id?: number | null;
  amendment_number?: string | null;
  amendment_status?: AmendmentStatus | null;
  amendment_file_url?: string | null;
}

export interface PositionSalaryRange {
  position_id: number;
  position_code: string;
  position_name: string;
  base_salary_min?: number | null;
  base_salary_max?: number | null;
  /** true: chức vụ khối cửa hàng (bắt buộc có cửa hàng); false: khối văn phòng (không gắn cửa hàng). */
  is_store_role: boolean;
}

/** Phòng ban kèm các chức vụ thuộc phòng ban (department_positions). */
export interface PromotionDepartment {
  department_id: number;
  department_code: string;
  department_name: string;
  position_ids: number[];
}

/** Danh mục cho form nhân sự (GET /employees/metadata/org-catalog). */
export interface OrgCatalog {
  departments: PromotionDepartment[];
  positions: PositionSalaryRange[];
}

export interface PromotionEligibility {
  employee_id: number;
  employee_code: string;
  full_name: string;
  employment_status: string;
  position_id?: number | null;
  position_name?: string | null;
  department_id?: number | null;
  store_id?: number | null;
  contract: {
    contract_id: number;
    contract_number: string;
    contract_type: string;
    start_date: string;
    end_date?: string | null;
    basic_salary?: number | null;
  } | null;
  current_basic_salary?: number | null;
  min_effective_date: string;
  min_appointment_date: string;
  open_request?: { request_id: number; status: PromotionStatus; payroll_effective_date?: string } | null;
  leave_end?: string | null;
  can_transfer: boolean;
  can_change_position: boolean;
  blockers: string[];
  position_blockers: string[];
  positions: PositionSalaryRange[];
  departments: PromotionDepartment[];
  current_is_store_role?: boolean | null;
}

export interface PromotionCreatePayload {
  employee_id: number;
  new_position_id: number;
  new_department_id?: number | null;
  new_store_id?: number | null;
  new_basic_salary?: number | null;
  effective_date?: string;
  appointment_date?: string;
  transfer_date?: string;
  decision_number: string;
  reason: string;
  attachment_url?: string | null;
}

export interface PromotionCreateResult {
  request_id: number;
  request_type: PromotionType;
  status: PromotionStatus;
  auto_approved: boolean;
  amendment?: { amendment_id: number; amendment_number: string } | null;
}

export interface ContractAmendment {
  amendment_id: number;
  amendment_number: string;
  contract_id: number;
  promotion_request_id?: number | null;
  request_type?: PromotionType | null;
  decision_number?: string | null;
  position_id?: number | null;
  position_name?: string | null;
  department_id?: number | null;
  department_name?: string | null;
  store_id?: number | null;
  store_name?: string | null;
  basic_salary?: number | null;
  insurance_salary?: number | null;
  effective_date: string;
  status: AmendmentStatus;
  file_url?: string | null;
  signed_date?: string | null;
  created_at?: string | null;
  activated_at?: string | null;
}

/** Cùng quy tắc với backend (promotion_service.classify) để hiện loại đề xuất ngay trên form. */
export function classifyPromotion(
  oldPositionId: number | null | undefined,
  newPositionId: number,
  oldSalary: number,
  newSalary: number,
): PromotionType {
  if (oldPositionId === newPositionId && oldSalary === newSalary) return 'TRANSFER';
  return newSalary < oldSalary ? 'DEMOTION' : 'PROMOTION';
}

/** Lấy "yyyy-MM" từ chuỗi ngày ISO. */
export function monthValue(dateStr: string): string {
  return dateStr.slice(0, 7);
}
