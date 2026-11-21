import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { api, jsonBody, type PlayerBoardItem, type Room, type ScheduledAnnouncement } from '../api'
import { useRequestIds } from '../useRequestIds'
import { useConfirmation } from '../useConfirmation'
import { useRoomSignal } from './RoomRealtime'
import ChatPanel from './ChatPanel'
import { useManagementTools } from './management/ManagementToolsContext'

function keepDialogFocus(event:KeyboardEvent<HTMLDialogElement>){
  if(event.key!=='Tab')return
  const controls=Array.from(event.currentTarget.querySelectorAll<HTMLElement>(
    'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]',
  )).filter(element=>element.getClientRects().length>0)
  const first=controls[0],last=controls.at(-1)
  if(!first||!last)return
  if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus()}
  else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus()}
}

export default function AnnouncementPanel({room,userId,onRoomChanged,onOpenBoard}:{
  room:Room;userId:string;onRoomChanged:()=>Promise<void>;onOpenBoard:()=>void
}){
  const openManagementTool=useManagementTools()
  const signal=useRoomSignal(['management','announcements','roles','room'])
  const [scheduled,setScheduled]=useState<ScheduledAnnouncement[]>([])
  const [players,setPlayers]=useState<PlayerBoardItem[]>([])
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [selected,setSelected]=useState('')
  const [publicText,setPublicText]=useState('')
  const [reveal,setReveal]=useState(false)
  const [timing,setTiming]=useState<'immediate'|'next_phase'>('immediate')
  const statusDialog=useRef<HTMLDialogElement>(null)
  const requestIdFor=useRequestIds()
  const {ask,confirmationDialog}=useConfirmation()
  const base=`/api/rooms/${room.id}/game`
  const currentRoom=useRef(room.id);currentRoom.current=room.id
  const loadGeneration=useRef(0)
  const pending=players.filter(player=>player.is_alive!==player.public_is_alive)
  const player=pending.find(item=>item.user_id===selected)

  async function load(){
    const generation=++loadGeneration.current
    if(!room.is_host||room.status!=='playing'){setScheduled([]);setPlayers([]);return}
    const [items,board]=await Promise.all([
      api<ScheduledAnnouncement[]>(`${base}/events/scheduled`),api<PlayerBoardItem[]>(`${base}/players`),
    ])
    if(currentRoom.current!==room.id||generation!==loadGeneration.current)return
    setScheduled(items);setPlayers(board)
  }
  useEffect(()=>{
    let active=true
    const generation=++loadGeneration.current
    if(!room.is_host||room.status!=='playing'){setScheduled([]);setPlayers([]);return}
    Promise.all([api<ScheduledAnnouncement[]>(`${base}/events/scheduled`),api<PlayerBoardItem[]>(`${base}/players`)])
      .then(([items,board])=>{if(active&&generation===loadGeneration.current){setScheduled(items);setPlayers(board)}})
      .catch(cause=>{if(active&&generation===loadGeneration.current)setError(cause instanceof Error?cause.message:'Không tải được công cụ thông báo.')})
    return()=>{active=false;if(generation===loadGeneration.current)loadGeneration.current++}
  },[base,room.is_host,room.status,signal])
  // An open dialog must not retain a command after the game finishes.
  useEffect(()=>{if(room.status!=='playing'){statusDialog.current?.close()}},[room.status])

  async function publishState(event:FormEvent){
    event.preventDefault()
    if(busy||!player)return
    const payload={publish_notice:false,public_message:publicText.trim()||null,reveal_role:reveal,
      publish_timing:timing,expected_is_alive:player.is_alive}
    const confirmed=await ask({title:timing==='next_phase'?'Hẹn công bố trạng thái':'Công bố trạng thái',
      phase:`${room.phase_type==='night'?'Đêm':'Ngày'} ${room.round_number}`,subject:player.display_name,
      audience:'Toàn phòng',publicText:`${player.is_alive?'Sống':'Đã chết'}${reveal?' · Công khai role':''}. ${publicText.trim()?`Đăng kèm: ${publicText.trim()}`:'Chỉ cập nhật danh sách người chơi, không đăng tin.'}`,
      confirmLabel:timing==='next_phase'?'Hẹn công bố':'Công bố'})
    if(!confirmed)return
    const request=requestIdFor({room_id:room.id,player_id:player.user_id,...payload})
    setBusy(true);setError('')
    try{
      await api(`${base}/players/${player.user_id}/announce`,{method:'POST',body:jsonBody({...payload,client_request_id:request.id})})
      request.acknowledge();statusDialog.current?.close();setPublicText('');setReveal(false);setSelected('')
      await Promise.all([load(),onRoomChanged()])
    }catch(cause){setError(cause instanceof Error?cause.message:'Không công bố được trạng thái.');void load().catch(()=>{})}
    finally{setBusy(false)}
  }
  const toolbar=room.is_host&&room.status==='playing'?<div className="announcement-tools">
    <button type="button" onClick={()=>{setError('');openManagementTool('schedules')}}>Lịch hẹn ({scheduled.length})</button>
    <button type="button" onClick={()=>{setError('');statusDialog.current?.showModal()}}>Công bố trạng thái ({pending.length})</button>
    <button type="button" onClick={onOpenBoard}>Bàn quản trò</button>
  </div>:undefined
  return <>
    <ChatPanel room={room} userId={userId} announcement embedded toolbar={toolbar}/>
    <dialog ref={statusDialog} className="settings-dialog announcement-dialog" onKeyDown={keepDialogFocus} aria-labelledby="announcement-status-title">
      <header className="settings-dialog-header"><h2 id="announcement-status-title">Công bố trạng thái</h2>
        <button type="button" onClick={()=>statusDialog.current?.close()} aria-label="Đóng công bố trạng thái">✕</button></header>
      <p>Cập nhật sống/chết trên danh sách công khai. Nội dung thông báo là tùy chọn.</p>
      {error&&<p role="alert" className="form-message">{error}</p>}
      {pending.length===0?<p>Không có thay đổi sống/chết chờ công bố.</p>:<form onSubmit={event=>void publishState(event)}>
        <label>Người chơi<select aria-label="Người chơi" value={selected} required onChange={event=>{setSelected(event.target.value);setPublicText('');setReveal(false)}}>
          <option value="">Chọn người chơi…</option>{pending.map(item=><option key={item.user_id} value={item.user_id}>{item.display_name} → {item.is_alive?'Sống':'Đã chết'}{item.publication_disposition==='scheduled'?' · Đã hẹn':''}</option>)}</select></label>
        <label htmlFor="status-public-message">Nội dung đăng kèm (tùy chọn)</label><textarea id="status-public-message" value={publicText} maxLength={2000} onChange={event=>setPublicText(event.target.value)}/>
        <label className="checkbox-label"><input type="checkbox" checked={reveal} onChange={event=>setReveal(event.target.checked)}/>Công khai role</label>
        <label>Thời điểm công bố<select aria-label="Thời điểm công bố" value={timing} onChange={event=>setTiming(event.target.value as 'immediate'|'next_phase')}><option value="immediate">Ngay bây giờ</option><option value="next_phase">Lần chuyển ngày/đêm tiếp theo</option></select></label>
        <button disabled={busy||!player} type="submit">{timing==='next_phase'?'Hẹn công bố…':'Công bố…'}</button>
      </form>}
    </dialog>
    {confirmationDialog}
  </>
}
