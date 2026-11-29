// Danh mục chức vụ: khung lương và chức vụ thuộc phòng ban

export interface CatalogPosition {
  position_id: number;
  position_code: string;
  position_name: string;
  base_salary_min: number | null;
  base_salary_max: number | null;
  position_allowance: number | null;
  is_store_role: boolean;
  /** Nhân viên đang làm việc giữ chức vụ này */
  employee_count: number;
  /** Số nhân viên có lương hợp đồng hiện hành nằm ngoài khung */
  out_of_band_count: number;
}

export interface CatalogDepartment {
  department_id: number;
  department_code: string;
  department_name: string;
  position_ids: number[];
  /** position_id -> số nhân viên đang giữ cặp (phòng ban, chức vụ) này */
  holder_counts: Record<string, number>;
  /** Chỉ có sau khi lưu: nhân viên vẫn đang giữ cặp vừa bị gỡ */
  removed_still_held?: Array<{ position_id: number; employee_count: number }>;
}
