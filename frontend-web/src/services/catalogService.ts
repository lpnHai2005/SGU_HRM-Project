import api from './api';
import type { CatalogDepartment, CatalogPosition } from '../types/catalog';

export const catalogApi = {
  positions: (): Promise<CatalogPosition[]> => api.get<CatalogPosition[]>('/catalog/positions'),

  updateSalaryBand: (positionId: number, base_salary_min: number, base_salary_max: number): Promise<CatalogPosition> =>
    api.put<CatalogPosition>(`/catalog/positions/${positionId}/salary-band`, { base_salary_min, base_salary_max }),

  departments: (): Promise<CatalogDepartment[]> => api.get<CatalogDepartment[]>('/catalog/departments'),

  updateDepartmentPositions: (departmentId: number, position_ids: number[]): Promise<CatalogDepartment> =>
    api.put<CatalogDepartment>(`/catalog/departments/${departmentId}/positions`, { position_ids }),
};
