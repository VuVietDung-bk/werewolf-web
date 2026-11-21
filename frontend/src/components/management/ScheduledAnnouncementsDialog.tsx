import { useCallback, useEffect, useRef, useState } from 'react'
import { api, jsonBody, type Room, type ScheduledAnnouncement } from '../../api'
import { useRequestIds } from '../../useRequestIds'
import { useRoomSignal } from '../RoomRealtime'
import ManagementDialog from './ManagementDialog'

export default function ScheduledAnnouncementsDialog({room,onClose}:{room:Room;onClose:()=>void}){
  const [items,setItems]=useState<ScheduledAnnouncement[]>([]),[editing,setEditing]=useState<ScheduledAnnouncement|null>(null)
  const [text,setText]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  const active=useRef(false),sequence=useRef(0),requestIdFor=useRequestIds(),signal=useRoomSignal(['announcements','room'])
  const base=`/api/rooms/${room.id}/game/events/scheduled`
  const load=useCallback(async()=>{const request=++sequence.current;try{const next=await api<ScheduledAnnouncement[]>(base);if(active.current&&request===sequence.current)setItems(next)}catch(cause){if(active.current&&request===sequence.current)setError(cause instanceof Error?cause.message:'Không tải được lịch.')}},[base])
  useEffect(()=>{active.current=true;void load();const timer=window.setInterval(()=>void load(),6000);return()=>{active.current=false;sequence.current++;window.clearInterval(timer)}},[load])
  useEffect(()=>{void load()},[signal,load])
  async function change(item:ScheduledAnnouncement,action:'edit'|'cancel'){
    if(busy||room.status!=='playing')return
    const body={expected_version:item.version,...(action==='edit'?{text:text.trim()}:{})},request=requestIdFor({room_id:room.id,scheduled_id:item.id,action,...body})
    setBusy(true);setError('')
    try{await api(base+'/'+item.id+(action==='cancel'?'/cancel':''),{method:action==='cancel'?'POST':'PATCH',body:jsonBody({...body,client_request_id:request.id})});request.acknowledge();setEditing(null);await load()}
    catch(cause){setError(cause instanceof Error?cause.message:'Không đổi được lịch.');await load()}
    finally{setBusy(false)}
  }
  return <ManagementDialog title="Lịch thông báo" id="announcement-schedules-title" busy={busy} onClose={onClose}>
    <div className="management-dialog-body"><p>Chỉ quản trò thấy. Tin đăng một lần ở chuyển pha tiếp theo; pause không đăng, kết thúc hủy lịch còn lại.</p>{error&&<p className="form-message" role="alert">{error}</p>}
      {!items.length?<p>Không có lịch hẹn.</p>:<ul className="announcement-schedules">{items.map(item=><li key={item.id}><small>{item.target_phase_type==='night'?'Đêm':'Ngày'} {item.target_round_number}{item.kind==='status'?' · Cập nhật trạng thái':''}</small><p>{item.text}</p>{item.kind==='status'&&<p>{item.message||'Không có nội dung đăng kèm.'}</p>}
      {editing?.id===item.id?<form onSubmit={event=>{event.preventDefault();void change(editing,'edit')}}><label htmlFor={`scheduled-text-${item.id}`}>Nội dung hẹn</label><textarea id={`scheduled-text-${item.id}`} value={text} maxLength={2000} disabled={busy} onChange={event=>setText(event.target.value)}/><button disabled={busy||item.kind!=='status'&&!text.trim()} type="submit">Lưu lịch</button><button disabled={busy} type="button" onClick={()=>setEditing(null)}>Hủy sửa</button></form>:<button disabled={busy||room.status!=='playing'} type="button" onClick={()=>{setEditing(item);setText(item.message)}}>Sửa lịch</button>}
      <button disabled={busy||room.status!=='playing'} type="button" onClick={()=>void change(item,'cancel')}>Hủy lịch</button></li>)}</ul>}
    </div><footer><button type="button" disabled={busy} onClick={onClose}>Đóng</button></footer>
  </ManagementDialog>
}
