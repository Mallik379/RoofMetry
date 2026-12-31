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
  mail: <path d="M3 6h18v12H3zM3 7l9 7 9-7" />,
  card: <path d="M3 6h18v12H3zM3 10h18M7 14h4" />,
  box: <path d="m12 3 8 4.500v9L12 21l-8-4.500v-9zM4 7.500l8 4.500 8-4.500M12 12v9" />,
  code: <path d="m8 7-5 5 5 5M16 7l5 5-5 5M14 4l-4 16" />,
  globe: <path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18" />,
  price: <path d="M4 4h8l8 8-8 8-8-8zM8.500 8.500h.01" />,
  signOut: <path d="M10 4H5v16h5M10 12h10m-4-4 4 4-4 4" />,
  search: <path d="M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13Zm5-1.500 4.500 4.500" />,
  trash: <path d="M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m4 4v5m4-5v5" />,
  branding: <path d="m6 16 10-11 3 3L9 18l-4 1zM4 22h16" />,
  upload: <path d="M12 16V4M7 9l5-5 5 5M4 20h16" />,
  download: <path d="M12 4v12M7 11l5 5 5-5M4 20h16" />,
  photo: <path d="M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15.500 9h.01" />,
  drawing: <path d="M3 5h18v14H3zM3 5l5 7-5 7M21 5l-5 7 5 7M8 12h8" />,
  back: <path d="m14 5-7 7 7 7" />,
  minus: <path d="M5 12h14" />,
  fit: <path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5" />,
  sun: (
    <path d="M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM12 3v2m0 14v2M3 12h2m14 0h2M5.600 5.600 7 7m10 10 1.400 1.400M5.600 18.400 7 17M17 7l1.400-1.400" />
  ),
  check: <path d="m5 12.500 4.500 4.500L19 7.500" />,
  undo: <path d="M9 5 4 10l5 5M4 10h10a5 5 0 0 1 0 10h-3" />,
  redo: <path d="m15 5 5 5-5 5m5-5H10a5 5 0 0 0 0 10h3" />,
  select: <path d="m6 4 13 7-6 2-2 6z" />,
  section: (
    <path d="M7 8 9 17m2-11 6 2m1 2-1 7M10 19l6-1M7 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4Zm11 1a2 2 0 1 0 0-4 2 2 0 0 0 0 4Zm-9 12a2 2 0 1 0 0-4 2 2 0 0 0 0 4Zm8-1a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z" />
  ),
  move: <path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3" />,
  split: <path d="M4 5h16v14H4zM9 19l6-14" />,
  roof: <path d="m3 18 9-13 9 13" />,
  plus: <path d="M12 5v14M5 12h14" />,
  down: <path d="m6 9 6 6 6-6" />,
  menu: <path d="M4 6h16M4 12h16M4 18h16" />,
  close: <path d="m6 6 12 12M18 6 6 18" />,
  person: <path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 8v-1a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v1" />,
  team: (
    <path d="M9 11a3.500 3.500 0 1 0 0-7 3.500 3.500 0 0 0 0 7Zm-6 9v-1a4.500 4.500 0 0 1 4.500-4.500h3A4.500 4.500 0 0 1 15 19v1M15.500 4.300a3.500 3.500 0 0 1 0 6.400M18 14.900a4.500 4.500 0 0 1 3 4.100v1" />
  ),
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
