import { Navigate, Route, Routes } from 'react-router'
import { SignedInOnly, SignInPage, SignUpPage } from './auth/AuthPages.tsx'
import { AuthProvider } from './auth/AuthProvider.tsx'
import { NotFoundPage } from './pages/NotFoundPage.tsx'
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
          <Route element={<AppShell />}>
            <Route index element={<Navigate to="/projects" replace />} />
            <Route path="projects" element={<ProjectsPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
      </Routes>
    </AuthProvider>
  )
}
