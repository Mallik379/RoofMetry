import { useCallback, useEffect, useRef, useState } from 'react'
import { useLoad } from '../api/useLoad.ts'
import { getCompanies, switchCompany, type Me } from '../auth/api.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { Icon, RoofSign } from '../components/Icon.tsx'
import { ROLE_NAMES } from '../roles.ts'

interface Props {
  me: Me
  /** Saves the open work, then runs the change. */
  leave: (go: () => Promise<void>) => Promise<void>
}

/** The company's name. For somebody in several companies it opens the list of them. */
export function CompanyName({ me, leave }: Props) {
  const { switched } = useAuth()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  // Asked again after a change, so that the list always marks the right one.
  const company = me.company.id
  const { data } = useLoad(useCallback((s: AbortSignal) => getCompanies(company, s), [company]))

  useEffect(() => {
    if (!open) return
    const outside = (event: PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])

  if (!data || data.length < 2) {
    return (
      <div className="brand">
        <RoofSign />
        <span className="name">{me.company.name}</span>
      </div>
    )
  }
  return (
    <div
      ref={box}
      className="companies"
      onKeyDown={(event) => {
        if (event.key !== 'Escape' || !open) return
        event.stopPropagation()
        setOpen(false)
        button.current?.focus()
      }}
    >
      <button
        ref={button}
        type="button"
        className="brand"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <RoofSign />
        <span className="name">
          {me.company.name}
          <span className="hidden"> (change the company)</span>
        </span>
        <Icon name="down" size={16} />
      </button>
      {open && (
        <ul className="company-list" aria-label="Your companies">
          {data.map((one) => (
            <li key={one.id}>
              <button
                type="button"
                className="menu-item"
                aria-current={one.current || undefined}
                onClick={() => {
                  setOpen(false)
                  if (!one.current) void leave(async () => switched(await switchCompany(one.id)))
                }}
              >
                <span>
                  {one.name}
                  <small>{ROLE_NAMES[one.role]}</small>
                </span>
                {one.current && <Icon name="check" size={16} />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
