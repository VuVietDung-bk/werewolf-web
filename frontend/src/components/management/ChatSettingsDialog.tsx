import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type ChatContext, type ChatPolicy, type Room } from '../../api'
import { useRequestIds } from '../../useRequestIds'
import { useConfirmation } from '../../useConfirmation'
import type { ConfirmationDetails } from '../ConfirmationDialog'
import { useRoomChannels } from '../chat/ChannelContext'
import ManagementDialog from './ManagementDialog'

export default function ChatSettingsDialog({room,onClose}:{room:Room;onClose:()=>void}){
  const {context,refresh}=useRoomChannels()
  const [tab,setTab]=useState<'policy'|'mute'>('policy')
  const [draft,setDraft]=useState<ChatPolicy|null>(context?.policy??null)
  const [base,setBase]=useState<{policy:ChatPolicy;version:string|null}|null>(context?{policy:context.policy,version:context.policy_version??null}:null)
  const [reason,setReason]=useState(''),[player,setPlayer]=useState(room.members[0]?.user_id??''),[muteReason,setMuteReason]=useState('')
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('')
  const dialog=useRef<HTMLDialogElement>(null),mounted=useRef(false),flight=useRef(false)
  const requestIdFor=useRequestIds(),{ask,confirmationDialog}=useConfirmation(),path=`/api/rooms/${room.id}/chat`
  useLayoutEffect(()=>{mounted.current=true;return()=>{mounted.current=false}},[])
  useEffect(()=>{if(!base&&context){setBase({policy:context.policy,version:context.policy_version??null});setDraft(context.policy)}},[context,base])
  async function loadLatest(){
    const next=await api<ChatContext>(path+'/context')
    if(mounted.current){setBase({policy:next.policy,version:next.policy_version??null});setDraft(next.policy)}
    await refresh()
  }
  async function reload(){if(busy)return;setBusy(true);setError('');setNotice('');try{await loadLatest()}catch(cause){setError(cause instanceof Error?cause.message:'Không tải được cài đặt.')}finally{setBusy(false)}}
  async function confirm(details:ConfirmationDetails){dialog.current?.close();const accepted=await ask(details);if(!mounted.current)return false;dialog.current?.showModal();return accepted}
  async function savePolicy(event:FormEvent){
    event.preventDefault();if(!draft||!base||flight.current)return
    flight.current=true;setBusy(true);setError('');setNotice('')
    try{
      const summary=[`Chat chung ban đêm: ${draft.common_send_at_night?'cho gửi':'chỉ đọc'}`,`Chat đội ban ngày: ${draft.team_send_in_day?'cho gửi':'chỉ đọc'}`,`Người chết gửi chat chung: ${draft.dead_common_send?'có':'không'}`,`Người chết gửi chat đội: ${draft.dead_team_send?'có':'không'}`,`Slow mode: ${draft.slow_mode_seconds?draft.slow_mode_seconds+' giây':'tắt'}`].join(' · ')
      if(!await confirm({title:'Đổi quyền chat',phase:room.status==='playing'?`${room.phase_type==='night'?'Đêm':'Ngày'} ${room.round_number}`:'Trước trận',subject:room.name,audience:'Toàn phòng',publicText:summary,note:reason.trim()?`Lý do: ${reason.trim()}`:undefined,confirmLabel:'Lưu quyền chat'}))return
      const payload={...draft,reason:reason.trim()||null,expected_policy_version:base.version}
      const request=requestIdFor({room_id:room.id,policy:payload})
      await api(path+'/policy',{method:'PATCH',body:jsonBody({...payload,client_request_id:request.id})});request.acknowledge()
      setReason('');setNotice('Đã lưu quyền chat.');await loadLatest()
    }catch(cause){if(mounted.current)setError(cause instanceof Error?cause.message:'Không lưu được; nháp vẫn được giữ.')}finally{flight.current=false;if(mounted.current)setBusy(false)}
  }
  async function changeMute(event:FormEvent){
    event.preventDefault();if(flight.current||!context||!player||!muteReason.trim())return
    const target=player,muted=!context.muted_players.some(item=>item.user_id===target)
    flight.current=true;setBusy(true);setError('');setNotice('')
    try{
      if(!await confirm({title:muted?'Chặn gửi chat':'Mở lại chat',phase:room.status==='playing'?`${room.phase_type==='night'?'Đêm':'Ngày'} ${room.round_number}`:'Trước trận',subject:room.members.find(item=>item.user_id===target)?.display_name??'Người chơi',audience:'Quản trò và người chơi này',publicText:muted?'Người chơi tạm thời chỉ đọc chat.':'Người chơi có thể gửi chat theo quyền role và pha.',note:`Lý do: ${muteReason.trim()}`,confirmLabel:muted?'Chặn gửi chat':'Mở lại chat'}))return
      const payload={muted,reason:muteReason.trim()},request=requestIdFor({room_id:room.id,mute_player_id:target,...payload})
      await api(path+'/players/'+target+'/mute',{method:'PATCH',body:jsonBody({...payload,client_request_id:request.id})});request.acknowledge();setMuteReason('');setNotice('Đã cập nhật quyền gửi của người chơi.');await refresh()
    }catch(cause){if(mounted.current)setError(cause instanceof Error?cause.message:'Không đổi được quyền chat.')}finally{flight.current=false;if(mounted.current)setBusy(false)}
  }
  const feedback=<>{!context&&<p role="status">Chưa tải được quyền chat. Hãy tải cài đặt mới.</p>}{error&&<p role="alert" className="form-message">{error}</p>}{notice&&<p role="status">{notice}</p>}</>
  return <><ManagementDialog title="Cài đặt chat" id="chat-settings-title" dialogRef={dialog} busy={busy} onClose={onClose}>
    <nav className="management-dialog-tabs" aria-label="Cài đặt chat"><button type="button" disabled={busy} aria-pressed={tab==='policy'} onClick={()=>setTab('policy')}>Quyền và slow mode</button><button type="button" disabled={busy} aria-pressed={tab==='mute'} onClick={()=>setTab('mute')}>Chặn từng người</button></nav>
    {tab==='policy'?<form onSubmit={event=>void savePolicy(event)}><div className="management-dialog-body stack-form">
      <p>Tạm dừng luôn chặn gửi. Quyền nhắn quản trò vẫn do role quyết định.</p>
      {draft&&<fieldset disabled={busy||!context}>{([['common_send_at_night','Cho gửi chat chung ban đêm'],['team_send_in_day','Cho gửi chat đội ban ngày'],['dead_common_send','Cho người chết gửi chat chung'],['dead_team_send','Cho người chết gửi và nhận tin đội mới']] as [Exclude<keyof ChatPolicy,'slow_mode_seconds'>,string][]).map(([key,label])=><label key={key} className="consent"><input type="checkbox" checked={draft[key]} onChange={event=>setDraft({...draft,[key]:event.target.checked})}/>{label}</label>)}
      <label htmlFor="chat-slow-mode">Slow mode cho người chơi</label><select id="chat-slow-mode" value={draft.slow_mode_seconds} onChange={event=>setDraft({...draft,slow_mode_seconds:Number(event.target.value)})}><option value={0}>Tắt</option>{Array.from({length:9},(_,i)=>i+2).map(value=><option key={value} value={value}>{value} giây</option>)}</select>
      <small>Khoảng cách giữa hai tin của cùng người chơi trên mọi kênh; quản trò được miễn.</small>
      <label htmlFor="chat-policy-reason">Lý do thay đổi (tùy chọn)</label><input id="chat-policy-reason" value={reason} maxLength={1000} onChange={event=>setReason(event.target.value)}/></fieldset>}
      {feedback}<button type="button" disabled={busy} onClick={()=>void reload()}>Tải cài đặt mới</button>
    </div><footer><button type="button" disabled={busy} onClick={onClose}>Đóng</button><button disabled={busy||!context||!draft||JSON.stringify(draft)===JSON.stringify(base?.policy)||room.status==='finished'}>Lưu chính sách</button></footer></form>
    :<form onSubmit={event=>void changeMute(event)}><div className="management-dialog-body stack-form"><p>Chặn và mở lại cần lý do. Người bị chặn vẫn đọc kênh có quyền xem.</p>
      <label htmlFor="chat-mute-player">Người chơi</label><select id="chat-mute-player" value={player} disabled={busy} onChange={event=>{setPlayer(event.target.value);setMuteReason('')}}>{room.members.map(item=><option key={item.user_id} value={item.user_id}>{item.display_name}</option>)}</select>
      {context?.muted_players.find(item=>item.user_id===player)&&<p>Đang bị chặn: {context.muted_players.find(item=>item.user_id===player)?.reason}</p>}
      <label htmlFor="chat-mute-reason">Lý do</label><input id="chat-mute-reason" value={muteReason} maxLength={1000} required disabled={busy} onChange={event=>setMuteReason(event.target.value)}/>{feedback}
    </div><footer><button type="button" disabled={busy} onClick={onClose}>Đóng</button><button disabled={busy||!context||!player||!muteReason.trim()||room.status==='finished'}>{context?.muted_players.some(item=>item.user_id===player)?'Mở lại chat':'Chặn gửi chat'}</button></footer></form>}
  </ManagementDialog>{confirmationDialog}</>
}
