import { useState } from 'react'
import { Link, NavLink, Outlet, useMatch } from 'react-router'
import { asApiError } from '../api/useLoad.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { saveAll } from '../editor/openStores.ts'
import { Icon, RoofSign } from '../components/Icon.tsx'

export function AppShell() {
  const { state, signOut } = useAuth()
  const [problem, setProblem] = useState<string | null>(null)
  const [unsaved, setUnsaved] = useState(false)

  async function leave() {
    setProblem(null)
    // The second click gives up what could not be saved.
    if (!unsaved && !(await saveAll())) {
      setUnsaved(true)
      setProblem('Some changes are not saved yet. Sign out again to give them up.')
      return
    }
    setUnsaved(false)
    await signOut().catch((error: unknown) => setProblem(asApiError(error).message))
  }

  const project = useMatch('/projects/:id')
  // In the editor the menu is a narrow bar with icons, so the photo keeps its room.
  const picking = useMatch('/projects/new/building') !== null
  const narrow = picking || (project !== null && project.params.id !== 'new')
  return (
    <div className={narrow ? 'shell narrow' : 'shell'}>
      <a className="skip" href="#main">
        Skip to the content
      </a>
      <header className="menu">
        <div className="brand">
          <RoofSign />
          <span className="name">{state.kind === 'in' && state.me.company.name}</span>
        </div>
        <Link to="/projects/new" className="button yellow new" title="New project">
          <Icon name="plus" />
          <span className="name">New project</span>
        </Link>
        <nav aria-label="Main">
          <p className="menu-group">Work</p>
          <NavLink to="/projects" className="menu-item" title="Projects">
            <Icon name="projects" />
            <span className="name">Projects</span>
          </NavLink>
        </nav>
        <div className="menu-end">
          {problem && <p role="alert">{problem}</p>}
          <button
            type="button"
            className="menu-item"
            title="Sign out"
            onClick={() => void leave()}
          >
            <Icon name="signOut" />
            <span className="name">Sign out</span>
          </button>
        </div>
      </header>
      <main id="main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  )
}
