import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type LinkableRoleAction, type RoleRequest } from '../../api'
import type { ChatSelection, View } from '../../roomNavigation'
import { useRequestIds } from '../../useRequestIds'
import { useRoomSignal } from '../RoomRealtime'
import { requestStatus } from '../chat/RoleRequestTools'
import { useChatDraft } from '../chat/state'
import ManagementDialog from './ManagementDialog'
import { useHostPlayers } from './HostPlayersContext'
import './requests.css'

const actionName:Record<string,string>={'player.kill':'Giết','player.revive':'Hồi sinh','player.add_effect':'Thêm hiệu ứng','player.remove_effect':'Bỏ hiệu ứng','player.change_role':'Đổi role','player.change_faction':'Đổi phe','player.change_team':'Đổi đội chat'}
type Review={status:string;reply_text:string|null;linked_event_ids:string[]}
type Retry={payload:Review;id:string;acknowledge:()=>void;sent:string}
export default function RequestReviewDialog({requestId,onClose,onNavigate}:{requestId:string;onClose:()=>void;onNavigate:(view:View,selection?:ChatSelection)=>void}){
  const {room,openPlayer}=useHostPlayers(),base=`/api/rooms/${room.id}/role-requests/${requestId}`
  const [item,setItem]=useState<RoleRequest|null>(null),[actions,setActions]=useState<LinkableRoleAction[]>([])
  const [status,setStatus]=useState('in_review'),[linked,setLinked]=useState<string[]>([]),[target,setTarget]=useState('')
  const [busy,setBusy]=useState(false),[loading,setLoading]=useState(true),[error,setError]=useState(''),[loadError,setLoadError]=useState(''),[suspended,setSuspended]=useState(false)
  const [verified,setVerified]=useState(false),[retry,setRetry]=useState<Retry|null>(null)
  const [reply,setReply,ackDraft]=useChatDraft(JSON.stringify([room.host_id,room.id,requestId,'review']))
  const dialog=useRef<HTMLDialogElement>(null),mounted=useRef(false),initialized=useRef(false),flight=useRef(false)
  const refreshRef=useRef<()=>Promise<void>>(async()=>{}),requestIdFor=useRequestIds(),signal=useRoomSignal(['role_requests','management'])
  useLayoutEffect(()=>{mounted.current=true;return()=>{mounted.current=false}},[])
  useEffect(()=>{
    let active=true,fetching=false,again=false
    async function refresh(){
      if(fetching){again=true;return}
      fetching=true
      try{
        const [next,choices]=await Promise.all([api<RoleRequest>(base),api<LinkableRoleAction[]>(base+'/linkable-actions')])
        if(!active)return
        setItem(next);setActions(choices);setVerified(true);setLoadError('')
        if(!initialized.current){initialized.current=true;setStatus(next.status==='in_review'?'accepted':'in_review')}
        else if(next.status==='in_review')setStatus(current=>current==='in_review'?'accepted':current)
      }catch(cause){if(active){setVerified(false);setActions([]);setLoadError(cause instanceof Error?cause.message:'Không tải được yêu cầu; hãy tải lại.')}}
      finally{fetching=false;if(active){setLoading(false);if(again){again=false;void refresh()}}}
    }
    refreshRef.current=refresh;void refresh();const timer=setInterval(()=>void refresh(),5000)
    return()=>{active=false;clearInterval(timer);refreshRef.current=async()=>{}}
  },[base])
  useEffect(()=>{void refreshRef.current()},[signal])
  useLayoutEffect(()=>{if(suspended)dialog.current?.close();else if(!dialog.current?.open)dialog.current?.showModal()},[suspended])
  const mutable=!!item&&verified&&room.status==='playing'&&['pending','in_review'].includes(item.status)
  async function send(command:Retry){
    if(flight.current)return
    flight.current=true;setBusy(true);setError('')
    try{
      await api(base+'/review',{method:'POST',body:jsonBody({...command.payload,client_request_id:command.id})})
      command.acknowledge();ackDraft(command.sent)
      if(mounted.current)onClose()
    }catch(cause){if(mounted.current){setRetry(command);setError(cause instanceof Error?cause.message:'Không lưu được phản hồi.');void refreshRef.current()}}
    finally{flight.current=false;if(mounted.current)setBusy(false)}
  }
  function review(event:FormEvent){
    event.preventDefault();if(!mutable||busy||status!=='in_review'&&!reply.trim())return
    const payload={status,reply_text:reply.trim()||null,linked_event_ids:status==='accepted'?linked:[]}
    const request=requestIdFor({room_id:room.id,role_request_id:requestId,review:payload})
    void send({payload,...request,sent:reply})
  }
  function player(){
    if(busy||!target||!room.members.some(member=>member.user_id===target))return
    dialog.current?.close();setSuspended(true)
    openPlayer(target,()=>{if(mounted.current){setSuspended(false);void refreshRef.current()}})
  }
  function dm(){if(!item)return;onClose();onNavigate('chat',{channel:'host',participant:item.user_id})}
  return <ManagementDialog title="Xử lý yêu cầu" id="u3-review-title" dialogRef={dialog} busy={busy} onClose={onClose}>
    <form onSubmit={review}><div className="management-dialog-body stack-form">
      {loading&&<p role="status">Đang tải yêu cầu…</p>}
      {item&&<>
        <div className="request-review-source"><strong>{item.sender_name} · {item.role_name}</strong><p>{item.text}</p><small>{item.phase_type==='night'?'Đêm':'Ngày'} {item.round_number} · {requestStatus[item.status]??item.status}</small>
          {item.reply_text&&<p><strong>Phản hồi đã lưu:</strong> {item.reply_text}</p>}{!!item.linked_event_ids.length&&<small>Đã liên kết {item.linked_event_ids.length} thao tác.</small>}</div>
        <div className="request-review-actions"><button type="button" disabled={busy} onClick={dm}>Mở chat người gửi</button><button type="button" disabled={busy} onClick={()=>void refreshRef.current()}>Tải lại yêu cầu và thao tác</button></div>
        {mutable?<>
          <label htmlFor="request-review-status">Trạng thái</label><select id="request-review-status" value={status} disabled={busy} onChange={event=>setStatus(event.target.value)}>
            {item.status==='pending'&&<option value="in_review">Đang xét</option>}<option value="accepted">Chấp nhận</option><option value="rejected">Từ chối</option>
          </select>
          <label htmlFor="request-review-reply">Phản hồi cho người gửi</label><textarea id="request-review-reply" maxLength={2000} disabled={busy} value={reply} onChange={event=>setReply(event.target.value)}/>
          <small>Chấp nhận/từ chối cần phản hồi. Đóng popup giữ nháp riêng cho yêu cầu này.</small>
          <details className="request-review-context" open><summary>Thao tác với người chơi</summary><p>Tự chọn người cần tác động; không mặc định coi người gửi là mục tiêu của role. Đóng drawer để quay lại đây, liên kết thao tác rồi phản hồi.</p>
            <label htmlFor="request-action-target">Người cần thao tác</label><select id="request-action-target" value={target} disabled={busy} onChange={event=>setTarget(event.target.value)}><option value="">Chọn người cần thao tác</option>{room.members.map(member=><option key={member.user_id} value={member.user_id}>Ghế {member.seat_number} · {member.display_name}</option>)}</select>
            <button type="button" disabled={busy||!room.members.some(member=>member.user_id===target)} onClick={player}>Mở người chơi</button>
          </details>
          {status==='accepted'&&<fieldset><legend>Thao tác đã thực hiện (nếu có)</legend><small>Chỉ tạo liên kết đối chiếu, không tự áp dụng tác động lần nữa. Có thể chấp nhận yêu cầu thông tin mà không chọn thao tác.</small>
            {actions.length?actions.map(action=><label key={action.event_id} className="request-action-option"><input type="checkbox" checked={linked.includes(action.event_id)} disabled={busy||!linked.includes(action.event_id)&&linked.length>=10} onChange={event=>setLinked(current=>event.target.checked?[...current,action.event_id]:current.filter(id=>id!==action.event_id))}/><span>{actionName[action.kind]??action.kind} · {action.target_name} · {new Date(action.created_at).toLocaleTimeString('vi-VN')}</span></label>):<p>Chưa có thao tác sau yêu cầu này. Dùng drawer rồi tải lại danh sách.</p>}
            {linked.some(id=>!actions.some(action=>action.event_id===id))&&<p role="status">Một thao tác đã chọn nằm ngoài danh sách gần nhất; lựa chọn vẫn được giữ. <button type="button" onClick={()=>setLinked([])}>Bỏ mọi liên kết</button></p>}
          </fieldset>}
        </>:<p role="status">{!verified?'Chưa xác minh được trạng thái hiện tại. Tải lại trước khi xử lý.':'Yêu cầu đã đóng hoặc trận đã kết thúc; chỉ xem nội dung. Nháp phản hồi vẫn được giữ.'}</p>}
      </>}
      {(error||loadError)&&<p role="alert" className="form-message">{[error,loadError].filter(Boolean).join(' · ')}</p>}
      {!item&&!loading&&<button type="button" disabled={busy} onClick={()=>void refreshRef.current()}>Tải lại yêu cầu</button>}
      {retry&&<div className="request-review-source"><p>Lần gửi chưa nhận được xác nhận: {requestStatus[retry.payload.status]}{retry.payload.reply_text?` · ${retry.payload.reply_text}`:''}</p><button type="button" disabled={busy} onClick={()=>void send(retry)}>Thử lại lần gửi trước</button></div>}
    </div><footer><button type="button" disabled={busy} onClick={onClose}>Đóng</button><button disabled={busy||!mutable||status!=='in_review'&&!reply.trim()}>Lưu phản hồi</button></footer></form>
  </ManagementDialog>
}
