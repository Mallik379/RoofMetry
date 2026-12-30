import { useEffect, useId, useRef, type ReactNode } from 'react'

interface Props {
  title: string
  children: ReactNode
  /** Escape. Without it the dialog stays until it is answered. */
  onCancel?: () => void
  wide?: boolean
}

/** A modal dialog. The browser keeps the focus inside and gives it back afterwards. */
export function Dialog({ title, children, onCancel, wide }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    // The browser picks the first field; a dialog may name a better one.
    dialog.querySelector<HTMLElement>('[data-first-focus]')?.focus()
    return () => dialog.close()
  }, [])
  return (
    <dialog
      ref={ref}
      className={wide ? 'dialog wide' : 'dialog'}
      aria-labelledby={id}
      onCancel={(event) => {
        event.preventDefault()
        onCancel?.()
      }}
      onKeyDown={(event) => {
        // Chrome closes a dialog on the second Escape even when the first was refused.
        if (event.key === 'Escape') {
          event.preventDefault()
          onCancel?.()
        }
        event.stopPropagation()
      }}
    >
      <h2 id={id}>{title}</h2>
      {children}
    </dialog>
  )
}
