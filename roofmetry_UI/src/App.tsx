import { Navigate, Route, Routes } from 'react-router'
import { SignedInOnly, SignInPage, SignUpPage } from './auth/AuthPages.tsx'
import { AuthProvider } from './auth/AuthProvider.tsx'
import { ChoosePagePage } from './pages/ChoosePagePage.tsx'
import { NewProjectPage } from './pages/NewProjectPage.tsx'
import { NotFoundPage } from './pages/NotFoundPage.tsx'
import { PickBuildingPage } from './pages/PickBuildingPage.tsx'
import { PrintPage } from './pages/PrintPage.tsx'
import { ProjectPage } from './pages/ProjectPage.tsx'
import { ProjectsPage } from './pages/ProjectsPage.tsx'
import { StatusPage } from './pages/StatusPage.tsx'
import { AppShell } from './shell/AppShell.tsx'

export function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="status" element={<StatusPage />} />
        <Route path="sign-in" element={<SignInPage />} />
        <Route path="sign-up" element={<SignUpPage />} />
        <Route element={<SignedInOnly />}>
          <Route path="projects/:id/print" element={<PrintPage />} />
          <Route element={<AppShell />}>
            <Route index element={<Navigate to="/projects" replace />} />
            <Route path="projects" element={<ProjectsPage />} />
            <Route path="projects/new" element={<NewProjectPage />} />
            <Route path="projects/new/building" element={<PickBuildingPage />} />
            <Route path="projects/:id" element={<ProjectPage />} />
            <Route path="projects/:id/page" element={<ChoosePagePage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
      </Routes>
    </AuthProvider>
  )
}
