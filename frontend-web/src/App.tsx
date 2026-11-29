import { toast } from 'sonner'
import { Toaster } from 'sonner'
import { ConfirmHost } from './components/common/ConfirmDialog'
import { assignedShift } from './services/assignedShift'
import { lazy, Suspense, useState, useEffect, useCallback } from 'react'
import { Routes, Route, Navigate, useSearchParams } from 'react-router-dom'
import './App.css'
import { useAuth } from './contexts/AuthContext'
import { Icons } from './components/common/Icons'
import { ErrorBoundary } from './components/common/ErrorBoundary'
import { Sidebar } from './components/layout/Sidebar'
import { Topbar } from './components/layout/Topbar'
import { BottomNav } from './components/layout/BottomNav'
import { getRoleFromUser } from './utils/formatters'
import { IDLE_LOGOUT_FLAG, watchIdle } from './utils/idleWatch'
import { canAccessPath } from './constants/navigation'

// Pages
import { LoginPage } from './pages/LoginPage'

const AiChatbotWidget = lazy(() => import('./components/ai/AiChatbotWidget').then(module => ({ default: module.AiChatbotWidget })))
const AccountPage = lazy(() => import('./pages/AccountPage').then(module => ({ default: module.AccountPage })))
const MonthlyAttendancePage = lazy(() => import('./pages/MonthlyAttendancePage').then(module => ({ default: module.MonthlyAttendancePage })))
const AdminApp = lazy(() => import('./admin/AdminApp').then(module => ({ default: module.AdminApp })))
const ActivityPage = lazy(() => import('./pages/ActivityPage').then(module => ({ default: module.ActivityPage })))
const PersonalSchedulesPage = lazy(() => import('./pages/PersonalSchedulesPage').then(module => ({ default: module.PersonalSchedulesPage })))
const SalesCommissionPage = lazy(() => import('./pages/SalesCommissionPage').then(module => ({ default: module.SalesCommissionPage })))
const MyPayslipPage = lazy(() => import('./pages/MyPayslipPage').then(module => ({ default: module.MyPayslipPage })))
const ProjectsPage = lazy(() => import('./pages/ProjectsPage').then(module => ({ default: module.ProjectsPage })))
const ContractsMovementPage = lazy(() => import('./pages/ContractsMovementPage').then(module => ({ default: module.ContractsMovementPage })))
const ContractManagementPage = lazy(() => import('./pages/ContractManagementPage').then(module => ({ default: module.ContractManagementPage })))
const ResignationManagementPage = lazy(() => import('./pages/ResignationManagementPage').then(module => ({ default: module.ResignationManagementPage })))
const PromotionRequestsPage = lazy(() => import('./pages/PromotionRequestsPage').then(module => ({ default: module.PromotionRequestsPage })))
const CatalogPage = lazy(() => import('./pages/CatalogPage').then(module => ({ default: module.CatalogPage })))
const MyResignationPage = lazy(() => import('./pages/MyResignationPage').then(module => ({ default: module.MyResignationPage })))
const PayrollFundPage = lazy(() => import('./pages/PayrollFundPage').then(module => ({ default: module.PayrollFundPage })))
const PayrollSettlementsPage = lazy(() => import('./pages/PayrollSettlementsPage').then(module => ({ default: module.PayrollSettlementsPage })))
const OverviewPage = lazy(() => import('./pages/OverviewPage').then(module => ({ default: module.OverviewPage })))
const EmployeeListPage = lazy(() => import('./pages/EmployeeListPage').then(module => ({ default: module.EmployeeListPage })))
const AttendancePage = lazy(() => import('./pages/AttendancePage').then(module => ({ default: module.AttendancePage })))
const LeaveRequestsPage = lazy(() => import('./pages/LeaveRequestsPage').then(module => ({ default: module.LeaveRequestsPage })))
const OvertimeRequestsPage = lazy(() => import('./pages/OvertimeRequestsPage').then(module => ({ default: module.OvertimeRequestsPage })))
const PayrollPage = lazy(() => import('./pages/PayrollPage').then(module => ({ default: module.PayrollPage })))
const ReportsPage = lazy(() => import('./pages/ReportsPage').then(module => ({ default: module.ReportsPage })))
const WorkSchedulesPage = lazy(() => import('./pages/WorkSchedulesPage').then(module => ({ default: module.WorkSchedulesPage })))
const pageLoading = <div className="page-container" role="status">Đang tải trang…</div>

// ProtectedRoute: chặn EMPLOYEE truy cập các trang quản lý
function ProtectedRoute({ children, path }: { children: React.ReactNode; path: string }) {
  const { user } = useAuth()
  if (!canAccessPath(path, user)) {
    return (
      <div style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        minHeight: '60vh',
        gap: '16px',
        padding: '24px',
        textAlign: 'center',
      }}>
        <div>{Icons.lock}</div>
        <h2 style={{ margin: 0, fontSize: '20px' }}>Không có quyền truy cập</h2>
        <p style={{ margin: 0, color: 'var(--text-secondary)' }}>
          Bạn không có quyền truy cập trang này. Vui lòng liên hệ quản trị viên.
        </p>
      </div>
    )
  }
  return <>{children}</>
}

export function App() {
  const { user, isAuthenticated, isLoading, logout } = useAuth()
  const [routeSearchParams] = useSearchParams()
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  const [attendanceLoading, setAttendanceLoading] = useState(false)
  const [hasOpenedAi, setHasOpenedAi] = useState(false)
  const [isAiOpen, setIsAiOpen] = useState(false)
  const roles: string[] = user?.roles || []
  const isStandaloneEmployee = roles.includes('EMPLOYEE')
    && !roles.some(role => ['ADMIN', 'HR_MANAGER', 'STORE_MANAGER', 'DIRECTOR'].includes(role))
  const legacyOvertimeDeepLink = routeSearchParams.get('tab') === 'overtime'
  const legacyOvertimeRequestId = routeSearchParams.get('request_id')
  const legacyOvertimeCaseId = routeSearchParams.get('case_id')
  const legacyOvertimeTarget = (personal: boolean) => {
    const path = personal || isStandaloneEmployee ? '/my-overtime' : '/overtime'
    const params = new URLSearchParams()
    if (legacyOvertimeRequestId) params.set('request_id', legacyOvertimeRequestId)
    if (legacyOvertimeCaseId) params.set('case_id', legacyOvertimeCaseId)
    return `${path}${params.size ? `?${params.toString()}` : ''}`
  }

  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    return (localStorage.getItem('techzone_theme') as 'light' | 'dark') || 'light'
  })

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('techzone_theme', theme)
  }, [theme])

  const toggleTheme = () => {
    setTheme(prev => (prev === 'dark' ? 'light' : 'dark'))
  }

  const handleLogin = () => {
    // Handled automatically by AuthProvider state
  }

  const handleLogout = useCallback(async () => {
    try {
      sessionStorage.removeItem('greeting_shown')
    } catch {}
    await logout()
  }, [logout])

  useEffect(() => {
    if (!isAuthenticated) return
    return watchIdle(window, () => {
      sessionStorage.setItem(IDLE_LOGOUT_FLAG, '1')
      handleLogout().catch(() => {}) // AuthContext đã xóa phiên kể cả khi gọi API thất bại
    }, warn => {
      if (warn) toast.warning('Bạn sắp bị đăng xuất do không hoạt động. Di chuột hoặc nhấn phím để tiếp tục làm việc.', { id: 'idle-warning', duration: Infinity })
      else toast.dismiss('idle-warning')
    })
  }, [isAuthenticated, handleLogout])

  const handleCheckIn = async () => {
    setAttendanceLoading(true)
    try {
      const { attendanceApi } = await import('./services/api')
      const shift = await assignedShift()
      if (!shift) throw new Error('Chưa có ca được phân công phù hợp. Liên hệ quản lý.')
      const result = await attendanceApi.checkIn({ shift_id: shift.shift_id })
      toast(result.message)
    } catch (err: any) {
      toast(err.message || 'Check-in thất bại')
    } finally {
      setAttendanceLoading(false)
    }
  }

  const handleCheckOut = async () => {
    setAttendanceLoading(true)
    try {
      const { attendanceApi } = await import('./services/api')
      const result = await attendanceApi.checkOut({})
      toast(result.message)
    } catch (err: any) {
      toast(err.message || 'Check-out thất bại')
    } finally {
      setAttendanceLoading(false)
    }
  }

  if (isLoading) {
    return (
      <div className="login-page">
        <div className="login-container">
          <div style={{ textAlign: 'center', padding: '60px' }}>
            <div style={{ fontSize: '32px', marginBottom: '16px' }}>{Icons.techzone}</div>
            <p>Đang tải hệ thống TechZone...</p>
          </div>
        </div>
      </div>
    )
  }

  if (!isAuthenticated) {
    return (
      <Routes>
        <Route path="/login" element={<LoginPage onLogin={handleLogin} />} />
        <Route path="/admin/login" element={<LoginPage onLogin={handleLogin} portal="admin" />} />
        <Route path="/admin/*" element={<Navigate to="/admin/login" replace />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    )
  }

  // ADMIN chỉ dùng module quản trị riêng, không thấy giao diện nghiệp vụ.
  if (user?.roles.includes('ADMIN')) {
    return (
      <ErrorBoundary>
        <Suspense fallback={pageLoading}>
          <AdminApp user={user} onLogout={handleLogout} theme={theme} onToggleTheme={toggleTheme}
            onCheckIn={handleCheckIn} onCheckOut={handleCheckOut} attendanceLoading={attendanceLoading} />
        </Suspense>
      </ErrorBoundary>
    )
  }

  const userRole = getRoleFromUser(user)

  return (
    <div className="app-layout"><Toaster richColors closeButton theme={theme} position="top-right" /><ConfirmHost />
      <Sidebar
        collapsed={sidebarCollapsed}
        onToggle={() => setSidebarCollapsed(!sidebarCollapsed)}
        role={userRole}
        user={user}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
      />
      <Topbar
        user={user}
        onLogout={handleLogout}
        theme={theme}
        onToggleTheme={toggleTheme}
        onToggleMobileMenu={() => setMobileMenuOpen(prev => !prev)}
        onOpenAi={() => { setHasOpenedAi(true); setIsAiOpen(true) }}
      />
      <main className="main-content">
        <ErrorBoundary>
          <Suspense fallback={pageLoading}>
          <Routes>
            <Route
              path="/"
              element={
                <OverviewPage
                  user={user}
                  onCheckIn={handleCheckIn}
                  onCheckOut={handleCheckOut}
                  attendanceLoading={attendanceLoading}
                />
              }
            />
            <Route path="/dashboard" element={<Navigate to="/" replace />} />
            <Route path="/account" element={<AccountPage user={user}/>} />
            <Route path="/employees" element={<ProtectedRoute path="/employees"><EmployeeListPage user={user} /></ProtectedRoute>} />
            <Route path="/contracts" element={<ProtectedRoute path="/contracts"><ContractManagementPage user={user} /></ProtectedRoute>} />
            <Route path="/resignations" element={<ProtectedRoute path="/resignations"><ResignationManagementPage user={user} /></ProtectedRoute>} />
            <Route path="/catalog" element={<ProtectedRoute path="/catalog"><CatalogPage user={user} /></ProtectedRoute>} />
            <Route path="/promotions" element={<ProtectedRoute path="/promotions"><PromotionRequestsPage user={user} /></ProtectedRoute>} />
            <Route path="/activity" element={<ProtectedRoute path="/activity"><ActivityPage user={user} /></ProtectedRoute>} />
            <Route path="/my-activity" element={<ProtectedRoute path="/my-activity"><ActivityPage user={user} personal /></ProtectedRoute>} />
            <Route path="/my-schedules" element={<ProtectedRoute path="/my-schedules"><PersonalSchedulesPage /></ProtectedRoute>} />
            <Route path="/my-attendance" element={<ProtectedRoute path="/my-attendance"><AttendancePage key="personal" user={user} personal /></ProtectedRoute>} />
            <Route path="/attendance" element={<ProtectedRoute path="/attendance"><MonthlyAttendancePage user={user}/></ProtectedRoute>} />
            <Route path="/work-schedules" element={<ProtectedRoute path="/work-schedules"><WorkSchedulesPage user={user} /></ProtectedRoute>} />
            <Route path="/leave" element={legacyOvertimeDeepLink
              ? <Navigate to={legacyOvertimeTarget(false)} replace />
              : <ProtectedRoute path="/leave"><LeaveRequestsPage user={user} /></ProtectedRoute>} />
            <Route path="/my-leave" element={legacyOvertimeDeepLink
              ? <Navigate to={legacyOvertimeTarget(true)} replace />
              : <ProtectedRoute path="/my-leave"><LeaveRequestsPage user={user} personal /></ProtectedRoute>} />
            <Route path="/my-resignation" element={<ProtectedRoute path="/my-resignation"><MyResignationPage /></ProtectedRoute>} />
            <Route path="/overtime" element={<ProtectedRoute path="/overtime"><OvertimeRequestsPage user={user} /></ProtectedRoute>} />
            <Route path="/my-overtime" element={<ProtectedRoute path="/my-overtime"><OvertimeRequestsPage user={user} personal /></ProtectedRoute>} />
            <Route path="/payroll" element={<ProtectedRoute path="/payroll"><PayrollPage user={user} /></ProtectedRoute>} />
            <Route path="/payroll-fund" element={<ProtectedRoute path="/payroll-fund"><PayrollFundPage key={userRole === 'STORE_MANAGER' ? `store:${user?.store_id ?? 'unknown'}` : 'company:common'} budgetScopeKey={userRole === 'STORE_MANAGER' ? `store:${user?.store_id ?? 'unknown'}` : 'company:common'} branch={userRole === 'STORE_MANAGER'} canConfirm={userRole === 'HR_MANAGER' || userRole === 'DIRECTOR'} canManageBudget={userRole === 'HR_MANAGER' || userRole === 'DIRECTOR'} /></ProtectedRoute>} />
            <Route path="/settlements" element={<ProtectedRoute path="/settlements"><PayrollSettlementsPage /></ProtectedRoute>} />
            <Route path="/my-payroll" element={<ProtectedRoute path="/my-payroll"><MyPayslipPage user={user} employeeId={user?.employee_id || undefined} /></ProtectedRoute>} />
            <Route path="/my-contracts" element={<Navigate to="/my-payroll?tab=contracts" replace />} />
            <Route path="/sales" element={<ProtectedRoute path="/sales"><SalesCommissionPage /></ProtectedRoute>} />
            <Route path="/projects" element={<ProtectedRoute path="/projects"><ProjectsPage /></ProtectedRoute>} />
            <Route path="/my-projects" element={<ProtectedRoute path="/my-projects"><ProjectsPage personal /></ProtectedRoute>} />
            <Route path="/reports" element={<ProtectedRoute path="/reports"><ReportsPage user={user} /></ProtectedRoute>} />
            <Route path="/login" element={<Navigate to="/" replace />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
          </Suspense>
        </ErrorBoundary>
      </main>
      <BottomNav
        onOpenMenu={() => setMobileMenuOpen(true)}
        user={user}
      />
      {hasOpenedAi && (
        <ErrorBoundary>
          <Suspense fallback={null}>
            <AiChatbotWidget isOpen={isAiOpen} onClose={() => setIsAiOpen(false)} user={user} />
          </Suspense>
        </ErrorBoundary>
      )}
    </div>
  )
}

export default App
