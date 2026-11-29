import api from './api';
import type {
  CatalogDepartment, CatalogPosition, CatalogRole, PositionCreatePayload, PositionUpdatePayload,
} from '../types/catalog';

export const catalogApi = {
  positions: (): Promise<CatalogPosition[]> => api.get<CatalogPosition[]>('/catalog/positions'),

  roles: (): Promise<CatalogRole[]> => api.get<CatalogRole[]>('/catalog/roles'),

  createPosition: (data: PositionCreatePayload): Promise<CatalogPosition> =>
    api.post<CatalogPosition>('/catalog/positions', data),

  updatePosition: (positionId: number, data: PositionUpdatePayload): Promise<CatalogPosition> =>
    api.put<CatalogPosition>(`/catalog/positions/${positionId}`, data),

  updateSalaryBand: (positionId: number, base_salary_min: number, base_salary_max: number): Promise<CatalogPosition> =>
    api.put<CatalogPosition>(`/catalog/positions/${positionId}/salary-band`, { base_salary_min, base_salary_max }),

  departments: (): Promise<CatalogDepartment[]> => api.get<CatalogDepartment[]>('/catalog/departments'),

  createDepartment: (data: { department_code: string; department_name: string; position_ids: number[] }): Promise<CatalogDepartment> =>
    api.post<CatalogDepartment>('/catalog/departments', data),

  updateDepartment: (departmentId: number, data: { department_name?: string; is_active?: boolean }): Promise<CatalogDepartment> =>
    api.put<CatalogDepartment>(`/catalog/departments/${departmentId}`, data),

  updateDepartmentPositions: (departmentId: number, position_ids: number[]): Promise<CatalogDepartment> =>
    api.put<CatalogDepartment>(`/catalog/departments/${departmentId}/positions`, { position_ids }),
};
