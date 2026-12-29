import { NavLink, Outlet } from 'react-router'
import { Icon, RoofSign } from '../components/Icon.tsx'
import { PRODUCT_NAME } from '../product.ts'

export function AppShell() {
  return (
    <div className="shell">
      <a className="skip" href="#main">
        Skip to the content
      </a>
      <header className="menu">
        <div className="brand">
          <RoofSign />
          <span>{PRODUCT_NAME}</span>
        </div>
        <nav aria-label="Main">
          <p className="menu-group">Work</p>
          <NavLink to="/projects" className="menu-item">
            <Icon name="projects" />
            Projects
          </NavLink>
        </nav>
      </header>
      <main id="main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  )
}
