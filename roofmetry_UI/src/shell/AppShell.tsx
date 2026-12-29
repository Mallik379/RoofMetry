import { useState } from 'react'
import { Link, NavLink, Outlet } from 'react-router'
import { asApiError } from '../api/useLoad.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { Icon, RoofSign } from '../components/Icon.tsx'

export function AppShell() {
  const { state, signOut } = useAuth()
  const [problem, setProblem] = useState<string | null>(null)
  return (
    <div className="shell">
      <a className="skip" href="#main">
        Skip to the content
      </a>
      <header className="menu">
        <div className="brand">
          <RoofSign />
          <span>{state.kind === 'in' && state.me.company.name}</span>
        </div>
        <Link to="/projects/new" className="button yellow new">
          <Icon name="plus" />
          New project
        </Link>
        <nav aria-label="Main">
          <p className="menu-group">Work</p>
          <NavLink to="/projects" className="menu-item">
            <Icon name="projects" />
            Projects
          </NavLink>
        </nav>
        <div className="menu-end">
          {problem && <p role="alert">{problem}</p>}
          <button
            type="button"
            className="menu-item"
            onClick={() => {
              setProblem(null)
              signOut().catch((error: unknown) => setProblem(asApiError(error).message))
            }}
          >
            <Icon name="signOut" />
            Sign out
          </button>
        </div>
      </header>
      <main id="main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  )
}
