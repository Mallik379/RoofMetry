import { useEffect, useId, useState, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation, useMatch } from 'react-router'
import { useAuth } from '../auth/AuthProvider.tsx'
import type { Me } from '../auth/api.ts'
import { Icon, RoofSign, type IconName } from '../components/Icon.tsx'
import { useBillingMenu } from '../billing/useBillingMenu.ts'
import { useFormOpen } from '../customer/useFormOpen.ts'
import { homeOf, TEAM } from '../roles.ts'
import { useNewRequests } from '../requests/useNewRequests.ts'
import { PRODUCT_NAME } from '../product.ts'
import { CompanyName } from './CompanyName.tsx'
import { menuFor } from './menu.ts'
import { useFold } from './useFold.ts'
import { useLeave } from './useLeave.ts'

function Item({ to, icon, count, children }: { to: string; icon: IconName; count?: number | null; children: ReactNode }) {
  return (
    <NavLink to={to} end={to === '/my-requests'} className="menu-item">
      <Icon name={icon} />
      <span className="name">{children}</span>
      {count ? <span className="count">{count}<span className="hidden"> new</span></span> : null}
    </NavLink>
  )
}

function Shell({ me }: { me: Me }) {
  const { signOut } = useAuth()
  const { leave, problem } = useLeave()
  const { role } = me.user
  const fresh = useNewRequests(TEAM.includes(role))
  const formOpen = useFormOpen(role === 'customer') === true
  const billing = useBillingMenu(role === 'owner')
  const project = useMatch('/projects/:id')
  // That page is about the whole app, not about this company.
  const platform = useMatch('/platform') !== null
  // Beside a photo the menu starts as a narrow bar with icons, so the photo keeps its room.
  const picking = useMatch('/projects/new/building') !== null
  const beside = picking || (project !== null && project.params.id !== 'new')
  const [folded, fold] = useFold(beside ? 'editor' : 'pages')

  // On a phone the menu stays closed until its button is pressed, and closes at the next page.
  const [open, setOpen] = useState(false)
  const { key } = useLocation()
  useEffect(() => setOpen(false), [key])
  const body = useId()
  const foldName = folded ? 'Open the menu' : 'Fold the menu'

  return (
    <div className={`shell${folded ? ' narrow' : ''}${open ? ' opened' : ''}`}>
      <a className="skip" href="#main">
        Skip to the content
      </a>
      <header
        className="menu"
        onKeyDown={(event) => {
          if (event.key !== 'Escape' || !open) return
          setOpen(false)
          event.currentTarget.querySelector<HTMLElement>('.menu-button')?.focus()
        }}
      >
        {platform ? (
          <div className="brand"><RoofSign /><span className="name">{PRODUCT_NAME}</span></div>
        ) : <CompanyName me={me} leave={leave} />}
        <button
          type="button"
          className="menu-button"
          aria-expanded={open}
          aria-controls={body}
          onClick={() => setOpen(!open)}
        >
          <Icon name={open ? 'close' : 'menu'} />
          Menu
        </button>
        <div className="menu-body" id={body}>
          {TEAM.includes(role) && !platform && (
            <Link to="/projects/new" className="button yellow new">
              <Icon name="plus" />
              <span className="name">New project</span>
            </Link>
          )}
          <nav aria-label="Main">
                        {menuFor(role, { formOpen, billing, platform: me.user.platform_staff })
              .filter((group) => !platform || group.name === 'Platform').map((group) => (
              <div key={group.name} role="group" aria-label={group.name}>
                <p className="menu-group" aria-hidden="true">
                  {group.name}
                </p>
                {group.items.map((item) => (
                  <Item key={item.to} to={item.to} icon={item.icon} count={item.to === '/requests' ? fresh : null}>
                    {item.label}
                  </Item>
                ))}
              </div>
            ))}
            {platform && <Item to={homeOf(role)} icon="back">Back to {me.company.name}</Item>}
          </nav>
          <div className="menu-end">
            {problem && <p role="alert">{problem}</p>}
            <button type="button" className="menu-item fold" onClick={fold}>
              <Icon name="menu" />
              <span className="name">{foldName}</span>
            </button>
            <Item to="/account" icon="person">
              Your account
            </Item>
            <button type="button" className="menu-item" onClick={() => void leave(() => signOut())}>
              <Icon name="signOut" />
              <span className="name">Sign out</span>
            </button>
          </div>
        </div>
      </header>
      <main id="main" tabIndex={-1}>
        {/* Another company or person: every page starts anew and loads its own data. */}
        <Outlet key={`${me.company.id} ${me.user.id}`} />
      </main>
    </div>
  )
}

export function AppShell() {
  const { state } = useAuth()
  return state.kind === 'in' ? <Shell me={state.me} /> : null
}
