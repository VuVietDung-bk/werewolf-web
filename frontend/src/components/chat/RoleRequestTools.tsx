import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type RoleRequestContext, type Room } from '../../api'
import { useRequestIds } from '../../useRequestIds'
import { useChatDraft } from './state'
import type { DisplayMessage } from './presentation'
import { pendingChatRequest } from './pending'
import { keepDialogFocus } from './dialogFocus'
import './requests.css'

export const requestStatus:Record<string,string>={pending:'Chờ xử lý',in_review:'Đang xét',accepted:'Đã chấp nhận',rejected:'Đã từ chối',withdrawn:'Đã rút'}
export function RoleRequestRow({item,busy,onReview,onWithdraw}:{item:DisplayMessage;busy:boolean;onReview:()=>void;onWithdraw:()=>void}){
  const request=item.original?.request
  if(!request)return null
  return <li className="u3-message u3-group-start u3-request" data-item-key={item.key}>
    <span className="u3-avatar" aria-hidden="true">{item.authorName.slice(0,1).toUpperCase()}</span>
    <div className="u3-message-content">
      <div className="u3-message-heading"><strong>{item.authorName}</strong><time dateTime={item.createdAt}>{new Date(item.createdAt).toLocaleTimeString('vi-VN',{hour:'2-digit',minute:'2-digit'})}</time></div>
      <div className="u3-request-label">Yêu cầu dùng role · {request.role_name}</div>
      <p>{item.text}</p><span className="u3-request-status">{requestStatus[request.status]??request.status}</span>
      {request.reply_text&&<p className="u3-request-reply"><strong>Quản trò:</strong> {request.reply_text}</p>}
      {request.can_review&&<button type="button" className="u3-request-action" disabled={busy} onClick={onReview}>Xử lý yêu cầu</button>}
      {request.can_withdraw&&<button type="button" className="u3-request-action" disabled={busy} onClick={onWithdraw}>Rút yêu cầu</button>}
      {item.original?.history&&<a className="u3-request-action" href={`#management/history?request=${encodeURIComponent(request.id)}`}>Lịch sử yêu cầu sau trận</a>}
    </div>
  </li>
}

export function RequestComposer({room,userId,onClose,onSent}:{room:Room;userId:string;onClose:()=>void;onSent:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null),mounted=useRef(false),focused=useRef(false),flight=useRef(false)
  const [context,setContext]=useState<RoleRequestContext|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const scope=JSON.stringify([userId,room.id,'role-request'])
  const [text,setText,ackDraft]=useChatDraft(scope)
  const requestIdFor=useRequestIds(),base=`/api/rooms/${room.id}/role-requests`
  useLayoutEffect(()=>{
    mounted.current=true
    const trigger=document.activeElement as HTMLElement
    dialog.current?.showModal()
    return()=>{mounted.current=false;dialog.current?.close();if(trigger.isConnected)trigger.focus()}
  },[])
  useEffect(()=>{
    let active=true
    setContext(null)
    const load=()=>void api<RoleRequestContext>(`${base}/context`).then(value=>{if(active)setContext(value)}).catch(cause=>{if(active){setContext(null);setError(cause instanceof Error?cause.message:'Không tải được quyền gửi yêu cầu.')}})
    load();const timer=setInterval(load,6000)
    return()=>{active=false;clearInterval(timer)}
  },[base,room.version,room.status])
  useEffect(()=>{
    if(context?.can_submit&&!focused.current){dialog.current?.querySelector<HTMLTextAreaElement>('textarea')?.focus();focused.current=true}
  },[context])
  async function send(event:FormEvent){
    event.preventDefault();if(flight.current||!context?.can_submit||!text.trim())return
    const sent=text,request=requestIdFor({user_id:userId,room_id:room.id,role_request:{text:text.trim()}})
    const pending=pendingChatRequest(scope,{role_request:{text:text.trim()}},request.id)
    flight.current=true;setBusy(true);setError('')
    try{
      await api(base,{method:'POST',body:jsonBody({client_request_id:pending.id,text:text.trim()})})
      request.acknowledge();pending.acknowledge();ackDraft(sent)
      if(mounted.current){onSent();onClose()}
    }catch(cause){if(mounted.current)setError(cause instanceof Error?cause.message:'Không gửi được yêu cầu.')}
    finally{flight.current=false;if(mounted.current)setBusy(false)}
  }
  return <dialog ref={dialog} className="settings-dialog role-request-dialog" aria-labelledby="u3-request-title" onKeyDown={keepDialogFocus} onCancel={event=>{event.preventDefault();if(!busy)onClose()}}>
    <div className="settings-dialog-header"><h2 id="u3-request-title">Yêu cầu dùng role</h2><button type="button" disabled={busy} onClick={onClose} aria-label="Đóng yêu cầu role">✕</button></div>
    <form onSubmit={event=>void send(event)}>
      <div className="role-request-dialog-body">
        <p>Yêu cầu và phản hồi nằm trong chat riêng với quản trò. Sau trận được công bố theo quy định phòng.</p>
        {context?.role_name&&<strong>{context.role_name}</strong>}
        <label htmlFor="role-request-text">Nội dung gửi quản trò</label>
        <textarea id="role-request-text" maxLength={2000} value={text} disabled={busy||!context?.can_submit} onChange={event=>setText(event.target.value)}/>
        <small>{text.length}/2000 · Đóng popup để giữ nháp.</small>
        {!context&&!error&&<p role="status">Đang kiểm tra quyền gửi yêu cầu…</p>}
        {context&&!context.can_submit&&<p role="status">{context.reason}</p>}
        {error&&<p role="alert" className="form-message">{error}</p>}
      </div>
      <footer><button type="button" disabled={busy} onClick={onClose}>Đóng</button><button disabled={busy||!context?.can_submit||!text.trim()}>{busy?'Đang gửi…':'Gửi yêu cầu'}</button></footer>
    </form>
  </dialog>
}
