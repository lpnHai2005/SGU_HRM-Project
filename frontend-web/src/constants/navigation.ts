import type { UserRole } from '../types'
export type NavigationUser = { roles: string[]; permissions?: string[]; employee_id?: number | null; store_id?: number | null }

export const ROLE_LABELS: Record<UserRole, string> = {
  ADMIN: 'Quản trị viên', DIRECTOR: 'Giám đốc',
  HR_MANAGER: 'Trưởng phòng NS', STORE_MANAGER: 'Cửa hàng trưởng', EMPLOYEE: 'Nhân viên',
}
export const LEAVE_STATUS_LABELS: Record<string, string> = {
  PENDING: 'Chờ duyệt', STORE_APPROVED: 'Cửa hàng đã duyệt',
  HR_APPROVED: 'Đã duyệt', REJECTED: 'Từ chối', CANCELLED: 'Đã hủy',
}
export interface NavSubItemConfig {
  id: string
  path: string
  label: string
  icon?: string
  roles?: UserRole[]
}

export interface NavItemConfig {
  id: string
  path: string
  label: string
  icon: string
  section: string
  roles: UserRole[]
  hiddenFor?: UserRole[]
  requiresEmployee?: boolean
  requiresStore?: boolean
  permission?: string
  children?: NavSubItemConfig[]
}
// ADMIN không có trong app nghiệp vụ: tài khoản quản trị dùng module riêng /admin.
const managers: UserRole[] = ['DIRECTOR', 'HR_MANAGER', 'STORE_MANAGER']
const financeManagers: UserRole[] = ['DIRECTOR', 'HR_MANAGER']
const all: UserRole[] = [...managers, 'EMPLOYEE']
// Every item has a route; pages with unfinished workflows display their limits.
// The backend still enforces record-level scope.
export const NAVIGATION: NavItemConfig[] = [
  { id: 'dashboard', path: '/', label: 'Trang chủ', icon: 'dashboard', section: 'Trang chủ', roles: all },
  { id: 'employees', path: '/employees', label: 'Quản lý nhân viên', icon: 'users', section: 'Nhân sự', roles: managers },
  { id: 'contracts', path: '/contracts', label: 'Hợp đồng & Biến động nhân sự', icon: 'fileText', section: 'Nhân sự', roles: managers },
  { id: 'catalog', path: '/catalog', label: 'Danh mục chức vụ & khung lương', icon: 'briefcase', section: 'Nhân sự', roles: financeManagers },
  {
    id: 'leave',
    path: '/leave',
    label: 'Quản lý đơn từ',
    icon: 'clipboardList',
    section: 'Nhân sự',
    roles: managers,
    children: [
      { id: 'leave-requests-sub', path: '/leave', label: 'Đơn nghỉ phép', icon: 'leave' },
      { id: 'overtime-requests-sub', path: '/overtime', label: 'Đơn OT', icon: 'clock' },
      { id: 'resignations-sub', path: '/resignations', label: 'Đơn thôi việc', icon: 'clipboardList', roles: financeManagers },
      { id: 'promotions-sub', path: '/promotions', label: 'Đề xuất thăng chức', icon: 'trendingUp', roles: financeManagers },
    ],
  },
  { id: 'work-schedules', path: '/work-schedules', label: 'Quản lý lịch làm việc', icon: 'calendar', section: 'Vận hành', roles: managers },
  { id: 'attendance', path: '/attendance', label: 'Quản lý công & OT', icon: 'clock', section: 'Vận hành', roles: managers },
  { id: 'activity', path: '/activity', label: 'Nhật ký đội ngũ', icon: 'chart', section: 'Vận hành', roles: managers },
  { id: 'projects', path: '/projects', label: 'Quản lý dự án', icon: 'briefcase', section: 'Vận hành', roles: managers },
  { id: 'sales', path: '/sales', label: 'Doanh số & Hoa hồng', icon: 'trendingUp', section: 'Kinh doanh & Tài chính', roles: managers },
  { id: 'payroll-fund', path: '/payroll-fund', label: 'Quỹ lương', icon: 'dollar', section: 'Kinh doanh & Tài chính', roles: financeManagers },
  { id: 'payroll', path: '/payroll', label: 'Quản lý bảng lương', icon: 'wallet', section: 'Kinh doanh & Tài chính', roles: financeManagers },
  { id: 'settlements', path: '/settlements', label: 'Thanh toán & Đối soát', icon: 'checkCircle', section: 'Kinh doanh & Tài chính', roles: financeManagers },
  { id: 'reports', path: '/reports', label: 'Trung tâm báo cáo & KPI', icon: 'chart', section: 'Báo cáo', roles: ['DIRECTOR', 'HR_MANAGER'], hiddenFor: ['ADMIN'] },
  { id: 'my-attendance', path: '/my-attendance', label: 'Bảng công cá nhân', icon: 'clock', section: 'Cá nhân', roles: managers, requiresEmployee: true },
  { id: 'my-schedules', path: '/my-schedules', label: 'Lịch ca & Phân công', icon: 'calendar', section: 'Cá nhân', roles: managers, requiresEmployee: true },
  { id: 'my-activity', path: '/my-activity', label: 'Nhật ký làm việc', icon: 'chart', section: 'Cá nhân', roles: managers, requiresEmployee: true },
  { id: 'my-projects', path: '/my-projects', label: 'Dự án của tôi', icon: 'briefcase', section: 'Cá nhân', roles: managers },
  {
    id: 'my-requests',
    path: '/my-leave',
    label: 'Đơn từ của tôi',
    icon: 'clipboardList',
    section: 'Cá nhân',
    roles: managers,
    requiresEmployee: true,
    children: [
      { id: 'my-leave-sub', path: '/my-leave', label: 'Đơn nghỉ phép', icon: 'leave' },
      { id: 'my-overtime-sub', path: '/my-overtime', label: 'Đơn OT', icon: 'clock' },
      { id: 'my-resignation-sub', path: '/my-resignation', label: 'Đơn thôi việc', icon: 'clipboardList' },
    ],
  },
  { id: 'my-payroll', path: '/my-payroll', label: 'Lương & Hợp đồng', icon: 'wallet', section: 'Cá nhân', roles: managers, requiresEmployee: true },
  { id: 'my-attendance-staff', path: '/my-attendance', label: 'Bảng công cá nhân', icon: 'clock', section: 'Công việc của tôi', roles: ['EMPLOYEE'], requiresEmployee: true },
  { id: 'my-schedules-staff', path: '/my-schedules', label: 'Lịch ca & Phân công', icon: 'calendar', section: 'Công việc của tôi', roles: ['EMPLOYEE'], requiresEmployee: true },
  { id: 'my-activity-staff', path: '/my-activity', label: 'Nhật ký làm việc', icon: 'chart', section: 'Công việc của tôi', roles: ['EMPLOYEE'], requiresEmployee: true },
  { id: 'projects-staff', path: '/my-projects', label: 'Dự án của tôi', icon: 'briefcase', section: 'Công việc của tôi', roles: ['EMPLOYEE'] },
  {
    id: 'my-requests-staff',
    path: '/my-leave',
    label: 'Đơn từ của tôi',
    icon: 'clipboardList',
    section: 'Đơn từ',
    roles: ['EMPLOYEE'],
    requiresEmployee: true,
    children: [
      { id: 'my-leave-staff-sub', path: '/my-leave', label: 'Đơn nghỉ phép', icon: 'leave' },
      { id: 'my-overtime-staff-sub', path: '/my-overtime', label: 'Đơn OT', icon: 'clock' },
      { id: 'my-resignation-staff-sub', path: '/my-resignation', label: 'Đơn thôi việc', icon: 'clipboardList' },
    ],
  },
  { id: 'my-payroll-staff', path: '/my-payroll', label: 'Lương & Hợp đồng', icon: 'wallet', section: 'Thu nhập', roles: ['EMPLOYEE'], requiresEmployee: true },
]
export function canAccessNavigation(item: NavItemConfig, user: NavigationUser | null | undefined): boolean {
  if (!user) return false
  const userRoles = [
    (user as any)?.role,
    ...(Array.isArray(user.roles) ? user.roles : []),
  ].filter((v): v is string => typeof v === 'string').map(v => v.toUpperCase()) as UserRole[]

  // Xác định effectiveRole - DIRECTOR là role cao nhất, sau đó đến ADMIN
  const effectiveRole = (['DIRECTOR', 'ADMIN', 'HR_MANAGER', 'STORE_MANAGER', 'EMPLOYEE'] as const)
    .find(role => userRoles.includes(role)) || 'EMPLOYEE'

  // Kiểm tra hiddenFor trước tiên (ví dụ: reports ẩn hoàn toàn với ADMIN)
  if (item.hiddenFor?.includes(effectiveRole)) return false
  if (item.hiddenFor?.some(r => userRoles.includes(r))) return false

  // Kiểm tra user có vai trò phù hợp với item không
  const hasRoleAccess = item.roles.some(r => userRoles.includes(r))
  if (!hasRoleAccess) return false

  // DIRECTOR là role cao nhất - xem được tất cả trang quản lý được gán cho DIRECTOR
  if (effectiveRole === 'DIRECTOR') {
    if (item.requiresEmployee && !user.employee_id) return false
    return true
  }

  // STORE_MANAGER cần có store_id cho các trang chi nhánh
  if (effectiveRole === 'STORE_MANAGER' && !user.store_id &&
      ['/employees', '/contracts', '/work-schedules', '/attendance', '/leave', '/activity', '/projects', '/sales', '/reports'].includes(item.path)) return false

  if (item.requiresEmployee && !user.employee_id) return false
  if (item.requiresStore && !user.store_id) return false
  if (item.permission && !userRoles.includes('ADMIN') && !user.permissions?.includes(item.permission)) return false
  return true
}
function canAccessSubItem(child: NavSubItemConfig, user: NavigationUser | null | undefined): boolean {
  if (!child.roles) return true
  const userRoles = [(user as any)?.role, ...(Array.isArray(user?.roles) ? user!.roles : [])]
    .filter((v): v is string => typeof v === 'string').map(v => v.toUpperCase())
  return child.roles.some(r => userRoles.includes(r))
}
export function navigationForUser(user: NavigationUser | null | undefined): NavItemConfig[] {
  return NAVIGATION.filter(item => canAccessNavigation(item, user))
    .map(item => item.children ? { ...item, children: item.children.filter(c => canAccessSubItem(c, user)) } : item)
}
export function canAccessPath(path: string, user: NavigationUser | null | undefined): boolean {
  if (!user) return false
  const userRoles = [
    (user as any)?.role,
    ...(Array.isArray(user.roles) ? user.roles : []),
  ].filter((v): v is string => typeof v === 'string').map(v => v.toUpperCase()) as UserRole[]

  // Báo cáo & KPI: CHỈ DÀNH RIÊNG CHO GIÁM ĐỐC VÀ HR_MANAGER (ADMIN BỊ CHẶN)
  if (path === '/reports') {
    return userRoles.includes('DIRECTOR') || userRoles.includes('HR_MANAGER')
  }
  if (path === '/my-leave' || path === '/my-overtime' || path === '/my-resignation' || path === '/my-projects' || path === '/my-attendance' || path === '/my-activity' || path === '/my-schedules' || path === '/my-payroll') {
    return Boolean(user.employee_id || userRoles.includes('DIRECTOR') || userRoles.includes('HR_MANAGER') || userRoles.includes('STORE_MANAGER') || userRoles.includes('EMPLOYEE'))
  }
  if (path === '/overtime' || path === '/leave') {
    return userRoles.some(r => ['DIRECTOR', 'HR_MANAGER', 'STORE_MANAGER'].includes(r))
  }
  return NAVIGATION.some(item => {
    if (!canAccessNavigation(item, user)) return false
    if (item.path === path) return true
    if (item.children?.some(child => child.path === path && canAccessSubItem(child, user))) return true
    return false
  })
}
