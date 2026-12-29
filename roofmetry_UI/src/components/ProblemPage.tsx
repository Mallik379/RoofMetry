import type { ApiError } from '../api/client.ts'

function BrokenHouse() {
  return (
    <svg width="112" height="76" viewBox="0 0 112 76" fill="none" aria-hidden="true">
      <g stroke="currentColor" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round">
        <path d="M4 40 57 4l53 36" />
        <path d="M18 32v39h31M96 32v39H73" />
      </g>
      <path d="m55 54 12 12m0-12L55 66" stroke="var(--red)" strokeWidth="5" strokeLinecap="round" />
    </svg>
  )
}

/** Shown in place of a screen that could not be loaded. */
export function ProblemPage({ error, onRetry }: { error: ApiError; onRetry: () => void }) {
  const noServer = error.code === 'server_unreachable'
  return (
    <section className="problem" role="alert">
      <BrokenHouse />
      <h1>{error.unreachable ? 'The server is not answering' : 'This did not work'}</h1>
      <p>
        {noServer
          ? 'Your saved projects are safe. Check your internet connection, then try again.'
          : error.message}
      </p>
      <button type="button" className="button dark" onClick={onRetry}>
        Try again
      </button>
    </section>
  )
}
