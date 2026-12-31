import { useEffect, type CSSProperties, type ReactNode } from 'react'
import { lettersOn } from '../company/branding.ts'

/** A page of the company for people without an account: its name, logo and colour. */
export function VisitorFrame({ company, contact, colour, logo, title, children }: {
  company: string
  contact: string
  colour: string
  logo?: string | null
  title: string
  children: ReactNode
}) {
  useEffect(() => {
    const before = document.title
    document.title = `${company}: ${title}`
    return () => { document.title = before }
  }, [company, title])
  return (
    <div className="visitor" style={{ '--brand': colour, '--on-brand': lettersOn(colour) } as CSSProperties}>
      <header>
        {logo ? <img src={logo} alt={company} /> : <strong>{company}</strong>}
        {contact && <span>{contact}</span>}
      </header>
      <main id="main" tabIndex={-1}>
        <h1>{title}</h1>
        {children}
        {contact && <p>Questions? {company}, {contact}</p>}
      </main>
    </div>
  )
}

/** For links that do not work: no company is known. */
export function VisitorProblem({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="visitor">
      <main id="main">
        <h1>This page cannot be shown</h1>
        <p role="alert">{message}</p>
        {onRetry && <p><button type="button" className="button dark" onClick={onRetry}>Try again</button></p>}
      </main>
    </div>
  )
}
