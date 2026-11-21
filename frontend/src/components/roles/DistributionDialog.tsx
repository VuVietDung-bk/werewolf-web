import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { keepDialogFocus } from '../chat/dialogFocus'

export default function DistributionDialog({ title, busy, onClose, children }: {
  title: string; busy: boolean; onClose: () => void; children: ReactNode
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const trigger = document.activeElement as HTMLElement
    dialog.current?.showModal()
    return () => { dialog.current?.close(); if (trigger.isConnected) trigger.focus() }
  }, [])
  return <dialog ref={dialog} className="distribution-dialog" aria-labelledby="distribution-dialog-title" onKeyDown={keepDialogFocus}
    onCancel={event => { event.preventDefault(); if (!busy) onClose() }}>
    <header><h2 id="distribution-dialog-title">{title}</h2><button type="button" className="button-secondary" disabled={busy} aria-label="Đóng cài đặt phát role" onClick={onClose}>✕</button></header>
    {children}
  </dialog>
}
