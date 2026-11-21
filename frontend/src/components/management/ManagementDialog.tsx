import { useLayoutEffect, useRef, type ReactNode, type RefObject } from 'react'
import { keepDialogFocus } from '../chat/dialogFocus'
import './tools.css'

export default function ManagementDialog({title,id,busy,onClose,dialogRef,children}:{
  title:string;id:string;busy:boolean;onClose:()=>void;dialogRef?:RefObject<HTMLDialogElement|null>;children:ReactNode
}){
  const fallback=useRef<HTMLDialogElement>(null)
  const dialog=dialogRef??fallback
  useLayoutEffect(()=>{
    const trigger=document.activeElement as HTMLElement
    dialog.current?.showModal()
    return()=>{dialog.current?.close();if(trigger.isConnected)trigger.focus()}
  },[dialog])
  return <dialog ref={dialog} className="settings-dialog management-dialog" aria-labelledby={id} onKeyDown={keepDialogFocus}
    onCancel={event=>{event.preventDefault();if(!busy)onClose()}}>
    <header className="settings-dialog-header"><h2 id={id}>{title}</h2><button type="button" disabled={busy} onClick={onClose} aria-label={`Đóng ${title.toLowerCase()}`}>✕</button></header>
    {children}
  </dialog>
}
