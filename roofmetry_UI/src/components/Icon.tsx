import type { ReactNode } from 'react'

const PATHS = {
  projects: (
    <>
      <rect x="4" y="4" width="7" height="7" rx="1" />
      <rect x="13" y="4" width="7" height="7" rx="1" />
      <rect x="4" y="13" width="7" height="7" rx="1" />
      <rect x="13" y="13" width="7" height="7" rx="1" />
    </>
  ),
  signOut: <path d="M10 4H5v16h5M10 12h10m-4-4 4 4-4 4" />,
  plus: <path d="M12 5v14M5 12h14" />,
} satisfies Record<string, ReactNode>

export type IconName = keyof typeof PATHS

/** Always decoration: the button or link around it carries the name. */
export function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name]}
    </svg>
  )
}

/** The roof sign beside a name. */
export function RoofSign() {
  return (
    <svg width="28" height="22" viewBox="0 0 28 22" fill="none" aria-hidden="true">
      <path d="M2 13 14 3l12 10" stroke="var(--yellow)" strokeWidth="3" />
      <path d="M6 20h16" stroke="currentColor" strokeWidth="2.5" />
    </svg>
  )
}
