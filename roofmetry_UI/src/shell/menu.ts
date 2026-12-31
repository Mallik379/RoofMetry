import type { IconName } from '../components/Icon.tsx'
import { CUSTOMERS, MANAGERS, OWNERS, TEAM, type Role } from '../roles.ts'

export interface MenuItem {
  to: string
  label: string
  icon: IconName
  roles: readonly Role[]
  /** Only while the company takes requests. */
  whenOpen?: boolean
}

/** The table of UI-13. Each module adds its line here when its page exists, so that no
 * item leads nowhere. */
const GROUPS: { name: string; items: MenuItem[] }[] = [
  {
    name: 'Your roofs',
    items: [
      { to: '/my-requests', label: 'My requests', icon: 'mail', roles: CUSTOMERS },
      { to: '/my-requests/new', label: 'New request', icon: 'plus', roles: CUSTOMERS, whenOpen: true },
    ],
  },
  {
    name: 'Work',
    items: [
      { to: '/projects', label: 'Projects', icon: 'projects', roles: TEAM },
      { to: '/requests', label: 'Requests', icon: 'mail', roles: TEAM },
    ],
  },
  {
    name: 'Customers',
    items: [
      { to: '/request-page', label: 'Request page', icon: 'globe', roles: MANAGERS },
      { to: '/prices', label: 'Prices', icon: 'price', roles: MANAGERS },
    ],
  },
  {
    name: 'Company',
    items: [
      { to: '/team', label: 'Team', icon: 'team', roles: MANAGERS },
      { to: '/branding', label: 'Branding', icon: 'branding', roles: MANAGERS },
      { to: '/software', label: 'API', icon: 'code', roles: OWNERS },
    ],
  },
]

/** The groups this role sees; a group without items is left out. */
export const menuFor = (role: Role, formOpen = true) =>
  GROUPS.map((g) => ({ ...g, items: g.items.filter((i) => i.roles.includes(role) && (formOpen || !i.whenOpen)) })).filter(
    (g) => g.items.length > 0,
  )
