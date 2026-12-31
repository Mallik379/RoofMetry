import type { IconName } from '../components/Icon.tsx'
import { CUSTOMERS, MANAGERS, OWNERS, PARTNERS, TEAM, EVERYONE, type Role } from '../roles.ts'

export interface MenuItem {
  to: string
  label: string
  icon: IconName
  roles: readonly Role[]
  /** Shown only under this condition; see `Known`. */
  when?: 'formOpen' | 'billing' | 'platform'
}

/** The table of UI-13. Each module adds its line here when its page exists, so that no
 * item leads nowhere. */
const GROUPS: { name: string; items: MenuItem[] }[] = [
  {
    name: 'Your roofs',
    items: [
      { to: '/my-requests', label: 'My requests', icon: 'mail', roles: CUSTOMERS },
      { to: '/my-requests/new', label: 'New request', icon: 'plus', roles: CUSTOMERS, when: 'formOpen' },
    ],
  },
  {
    name: 'Partner',
    items: [{ to: '/partner', label: 'Companies', icon: 'team', roles: PARTNERS }],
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
      { to: '/settings/billing', label: 'Billing', icon: 'card', roles: OWNERS, when: 'billing' },
      { to: '/software', label: 'API', icon: 'code', roles: OWNERS },
      { to: '/settings/data', label: 'Your data', icon: 'box', roles: OWNERS },
    ],
  },
  {
    name: 'Platform',
    items: [{ to: '/platform', label: 'Platform', icon: 'globe', roles: EVERYONE, when: 'platform' }],
  },
]

/** What the menu has to ask the server for. */
export interface Known {
  formOpen: boolean
  /** The name of the item, or null for none. */
  billing: string | null
  /** This person helps to run the whole app. */
  platform: boolean
}

/** The groups this role sees; a group without items is left out. */
export const menuFor = (role: Role, known: Known) =>
  GROUPS.map((g) => ({
    ...g,
    items: g.items
      .filter((i) => i.roles.includes(role) && (!i.when || known[i.when]))
      .map((i) => (i.when === 'billing' ? { ...i, label: known.billing! } : i)),
  })).filter(
    (g) => g.items.length > 0,
  )
