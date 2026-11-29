// Danh mục chức vụ: khung lương, role mặc định và chức vụ thuộc phòng ban

export interface CatalogPosition {
  position_id: number;
  position_code: string;
  position_name: string;
  base_salary_min: number | null;
  base_salary_max: number | null;
  position_allowance: number | null;
  is_store_role: boolean;
  /** Chức vụ đã ngừng sử dụng: không chọn mới được, người đang giữ vẫn giữ nguyên */
  is_active: boolean;
  /** Role cấp cho nhân viên khi thăng chức lên chức vụ này */
  default_role_code: string;
  /** Nhân viên đang làm việc giữ chức vụ này */
  employee_count: number;
  /** Số nhân viên có lương hợp đồng hiện hành nằm ngoài khung */
  out_of_band_count: number;
  /** Số người đang giữ chức vụ nhưng tài khoản chưa có role mặc định (chỉ với role STORE_MANAGER / HR_MANAGER) */
  role_mismatch_count: number;
}

export interface CatalogDepartment {
  department_id: number;
  department_code: string;
  department_name: string;
  is_active: boolean;
  /** Nhân viên đang làm việc thuộc phòng ban */
  employee_count: number;
  position_ids: number[];
  /** position_id -> số nhân viên đang giữ cặp (phòng ban, chức vụ) này */
  holder_counts: Record<string, number>;
  /** Chỉ có sau khi lưu: nhân viên vẫn đang giữ cặp vừa bị gỡ */
  removed_still_held?: Array<{ position_id: number; employee_count: number }>;
}

export interface CatalogRole {
  role_code: string;
  role_name: string;
  description?: string | null;
}

export interface PositionCreatePayload {
  position_code: string;
  position_name: string;
  is_store_role: boolean;
  base_salary_min: number;
  base_salary_max: number;
  default_role_code: string;
  department_ids: number[];
}

export interface PositionUpdatePayload {
  position_name?: string;
  default_role_code?: string;
  is_active?: boolean;
}

import { ROLE_LABELS } from '../constants/navigation';

export const roleLabel = (code: string): string => (ROLE_LABELS as Record<string, string>)[code] || code;

/** Chức vụ hệ thống: role mặc định và trạng thái gắn với logic hệ thống nên không sửa được */
export const PROTECTED_POSITION_CODES = ['DIRECTOR', 'ADMIN_SYS', 'STORE_MGR'];
