// ============================================
// Promotion / transfer requests & contract amendments API
// ============================================

import api from './api';
import type {
  ContractAmendment,
  PromotionCreatePayload,
  PromotionCreateResult,
  PromotionEligibility,
  PromotionRequest,
} from '../types/promotion';

export const promotionApi = {
  list: async (params?: { status?: string; employee_id?: number; limit?: number; offset?: number }): Promise<PromotionRequest[]> => {
    return api.get<PromotionRequest[]>('/promotions', params);
  },

  get: async (requestId: number): Promise<PromotionRequest> => {
    return api.get<PromotionRequest>(`/promotions/${requestId}`);
  },

  eligibility: async (employeeId: number, effectiveDate?: string): Promise<PromotionEligibility> => {
    return api.get<PromotionEligibility>(`/promotions/eligibility/${employeeId}`, effectiveDate ? { effective_date: effectiveDate } : undefined);
  },

  create: async (data: PromotionCreatePayload): Promise<PromotionCreateResult> => {
    return api.post<PromotionCreateResult>('/promotions', data);
  },

  uploadAttachment: async (file: File): Promise<{ file_url: string }> => {
    const form = new FormData();
    form.append('file', file);
    return api.upload<{ file_url: string }>('/promotions/attachments', form);
  },

  approve: async (requestId: number): Promise<{ request_id: number; status: string; amendment: { amendment_number: string } }> => {
    return api.post(`/promotions/${requestId}/approve`);
  },

  reject: async (requestId: number, reason: string): Promise<{ request_id: number; status: string }> => {
    return api.post(`/promotions/${requestId}/reject`, { reason });
  },

  cancel: async (requestId: number, reason?: string): Promise<{ request_id: number; status: string }> => {
    return api.post(`/promotions/${requestId}/cancel`, { reason: reason || null });
  },

  applyDue: async (): Promise<{ processed: number; applied: number }> => {
    return api.post('/promotions/cron/apply');
  },

  amendments: async (contractId: number, appliedOnly = false): Promise<ContractAmendment[]> => {
    return api.get<ContractAmendment[]>(`/contracts/${contractId}/amendments`, appliedOnly ? { applied_only: true } : undefined);
  },

  uploadSignedAmendment: async (amendmentId: number, file: File): Promise<{ message: string; file_url: string }> => {
    const form = new FormData();
    form.append('file', file);
    return api.upload(`/contracts/amendments/${amendmentId}/file`, form);
  },

  activateAmendment: async (amendmentId: number, signedDate?: string): Promise<{ amendment_id: number; status: string; applied: unknown }> => {
    return api.post(`/contracts/amendments/${amendmentId}/activate`, signedDate ? { signed_date: signedDate } : {});
  },

  /** Endpoint PDF cần Bearer token nên tải dạng blob; mở tab trước để trình duyệt không chặn popup. */
  openAmendmentPdf: async (amendmentId: number): Promise<void> => {
    const tab = window.open('', '_blank');
    try {
      const blob = await api.getBlob(`/contracts/amendments/${amendmentId}/pdf`);
      const url = URL.createObjectURL(blob);
      if (tab) tab.location.href = url;
      else window.open(url, '_blank');
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      tab?.close();
      throw err;
    }
  },
};
