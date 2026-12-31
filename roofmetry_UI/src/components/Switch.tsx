import { useId } from 'react'

/** On or off, with a line that says what it means. */
export function Switch({ label, about, on, disabled, onChange }: {
  label: string
  about: string
  on: boolean
  disabled?: boolean
  onChange: (on: boolean) => void
}) {
  const id = useId()
  return (
    <div className="switch-line">
      <span>
        <label htmlFor={id} className="strong">{label}</label>
        <span className="soft" id={`${id}-about`}>{about}</span>
      </span>
      <input
        type="checkbox" role="switch" id={id} aria-describedby={`${id}-about`}
        checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)}
      />
    </div>
  )
}
