import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { keepDialogFocus } from '../chat/dialogFocus'
export default function LibraryDialog({
  title,
  children,
  footer,
  onClose,
  busy = false,
}: {
  title: string
  children: ReactNode
  footer?: ReactNode
  onClose: () => void
  busy?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const trigger = document.activeElement as HTMLElement
    ref.current?.showModal()
    ref.current
      ?.querySelector<HTMLInputElement>('input:not([type=checkbox]),textarea,select')
      ?.focus()
    return () => {
      ref.current?.close()
      if (trigger?.isConnected) {
        // Closed details can still report a child's layout rectangle in Chromium.
        // Return to the visible menu toggle rather than its hidden action.
        const menu = trigger.closest('details:not([open])')
        ;(menu?.querySelector('summary') ?? trigger).focus()
      }
    }
  }, [])
  return (
    <dialog
      ref={ref}
      className="role-detail-dialog rla-dialog"
      aria-label={title}
      onKeyDown={keepDialogFocus}
      onCancel={(e) => {
        e.preventDefault()
        if (!busy) onClose()
      }}
    >
      <header>
        <h2>{title}</h2>
        <button type="button" disabled={busy} onClick={onClose} aria-label="Đóng hộp thoại">
          ✕
        </button>
      </header>
      <div className="role-detail-body">{children}</div>
      <footer>
        {footer}
        <button type="button" className="button-secondary" disabled={busy} onClick={onClose}>
          Đóng
        </button>
      </footer>
    </dialog>
  )
}
