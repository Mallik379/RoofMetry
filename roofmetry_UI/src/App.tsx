import { Navigate, Route, Routes } from 'react-router'
import { PlatformStaffOnly, RolesOnly, SignedInOnly, SignInPage, SignUpPage } from './auth/AuthPages.tsx'
import { AuthProvider, useAuth } from './auth/AuthProvider.tsx'
import { ForgotPasswordPage, InvitePage, NewPasswordPage } from './auth/LinkPages.tsx'
import { AccountPage } from './pages/AccountPage.tsx'
import { BillingPage, ConnectedPage } from './pages/BillingPage.tsx'
import { BrandingPage } from './pages/BrandingPage.tsx'
import { ChoosePagePage } from './pages/ChoosePagePage.tsx'
import { JobPage } from './pages/JobPage.tsx'
import { MyRequestsPage } from './pages/MyRequestsPage.tsx'
import { NewRequestPage } from './pages/NewRequestPage.tsx'
import { NewProjectPage } from './pages/NewProjectPage.tsx'
import { NotFoundPage } from './pages/NotFoundPage.tsx'
import { PartnerPage } from './pages/PartnerPage.tsx'
import { PickBuildingPage } from './pages/PickBuildingPage.tsx'
import { PickBuildingsPage } from './pages/PickBuildingsPage.tsx'
import { PlatformPage } from './pages/PlatformPage.tsx'
import { PricesPage } from './pages/PricesPage.tsx'
import { PrintPage } from './pages/PrintPage.tsx'
import { ProjectPage } from './pages/ProjectPage.tsx'
import { ProjectsPage } from './pages/ProjectsPage.tsx'
import { RequestPagePage } from './pages/RequestPagePage.tsx'
import { RequestsPage } from './pages/RequestsPage.tsx'
import { SoftwarePage } from './pages/SoftwarePage.tsx'
import { StatusPage } from './pages/StatusPage.tsx'
import { TeamPage } from './pages/TeamPage.tsx'
import { YourDataPage } from './pages/YourDataPage.tsx'
import { CUSTOMERS, homeOf, MANAGERS, OWNERS, PARTNERS, TEAM } from './roles.ts'
import { FollowPage } from './visitors/FollowPage.tsx'
import { PayPage } from './visitors/PayPage.tsx'
import { AppShell } from './shell/AppShell.tsx'

function Home() {
  const { state } = useAuth()
  return state.kind === 'in' ? <Navigate to={homeOf(state.me.user.role)} replace /> : null
}

export function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="status" element={<StatusPage />} />
        <Route path="sign-in" element={<SignInPage />} />
        <Route path="sign-up" element={<SignUpPage />} />
        <Route path="forgot-password" element={<ForgotPasswordPage />} />
        <Route path="new-password" element={<NewPasswordPage />} />
        <Route path="invite" element={<InvitePage />} />
        <Route path="o/:token" element={<FollowPage />} />
        <Route path="pay" element={<PayPage />} />
        <Route element={<SignedInOnly />}>
          <Route element={<RolesOnly roles={TEAM} />}>
            <Route path="projects/:id/print" element={<PrintPage />} />
          </Route>
          <Route element={<AppShell />}>
            <Route index element={<Home />} />
            <Route path="account" element={<AccountPage />} />
            <Route element={<RolesOnly roles={MANAGERS} />}>
              <Route path="team" element={<TeamPage />} />
              <Route path="branding" element={<BrandingPage />} />
              <Route path="request-page" element={<RequestPagePage />} />
              <Route path="prices" element={<PricesPage />} />
            </Route>
            <Route element={<RolesOnly roles={OWNERS} />}>
              <Route path="software" element={<SoftwarePage />} />
              <Route path="settings/billing" element={<BillingPage />} />
              <Route path="settings/billing/connected" element={<ConnectedPage />} />
              <Route path="settings/data" element={<YourDataPage />} />
            </Route>
            <Route element={<PlatformStaffOnly />}>
              <Route path="platform" element={<PlatformPage />} />
            </Route>
            <Route element={<RolesOnly roles={PARTNERS} />}>
              <Route path="partner" element={<PartnerPage />} />
            </Route>
            <Route element={<RolesOnly roles={CUSTOMERS} />}>
              <Route path="my-requests" element={<MyRequestsPage />} />
              <Route path="my-requests/new" element={<NewRequestPage />} />
            </Route>
            <Route element={<RolesOnly roles={TEAM} />}>
              <Route path="requests" element={<RequestsPage />} />
              <Route path="requests/:id" element={<RequestsPage />} />
              <Route path="projects" element={<ProjectsPage />} />
              <Route path="projects/new" element={<NewProjectPage />} />
              <Route path="projects/new/building" element={<PickBuildingPage />} />
              <Route path="projects/new/buildings" element={<PickBuildingsPage />} />
              <Route path="projects/jobs/:id" element={<JobPage />} />
              <Route path="projects/:id" element={<ProjectPage />} />
              <Route path="projects/:id/page" element={<ChoosePagePage />} />
            </Route>
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
      </Routes>
    </AuthProvider>
  )
}
