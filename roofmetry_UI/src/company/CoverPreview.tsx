import { formatDay } from '../dates.ts'
import { lettersOn } from './branding.ts'

interface Props {
  name: string
  contact: string
  colour: string
  logo: string | null
}

/** The first page of the PDF as this company's customers will see it, with a made-up roof.
 * The layout follows `cover` in app/reports/roof.py. */
export function CoverPreview({ name, contact, colour, logo }: Props) {
  return (
    <figure className="cover-preview">
      <figcaption>Your next reports look like this</figcaption>
      <div className="cover" data-colour={colour}>
        <div className="cover-top">
          <p>
            <strong>Prepared for</strong>
            <br />
            Your customer
          </p>
          <div className="cover-company">
            {logo ? <img src={logo} alt={`Logo of ${name}`} /> : <strong style={{ color: colour }}>{name}</strong>}
            {contact && <span>{contact}</span>}
          </div>
        </div>
        <p>Report 1, {formatDay(new Date().toISOString())}</p>
        <p className="cover-title" style={{ background: colour, color: lettersOn(colour) }}>
          ROOF REPORT
        </p>
        <div className="cover-body">
          <dl>
            <div><dt>Total roof area</dt><dd>1,503 sq ft</dd></div>
            <div><dt>Squares</dt><dd>15.03</dd></div>
            <div><dt>Main pitch</dt><dd>6:12</dd></div>
          </dl>
          <svg viewBox="0 0 300 150" aria-hidden="true" style={{ borderColor: colour }}>
            <rect width="300" height="150" fill="#8a9a68" />
            <path d="M60 25h180v50H60z" fill="#a39c94" />
            <path d="M60 75h180v50H60z" fill="#7d7670" />
            <path d="M60 25h180v100H60zM60 75h180" fill="none" stroke="#fff" strokeWidth="2.5" />
          </svg>
        </div>
        <p className="cover-address">Address: 18 Example Lane</p>
      </div>
    </figure>
  )
}
