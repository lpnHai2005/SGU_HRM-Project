export const operationToday = () =>
  new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Ho_Chi_Minh' })

export const scheduleLabels: Record<string, string> = {
  MATCHED: 'Khớp ca',
  UNSCHEDULED: 'Ngoài lịch ca',
  SHIFT_MISMATCH: 'Sai ca phân công',
  LEGACY_UNKNOWN: 'Chưa có snapshot',
}
