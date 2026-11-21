import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type Room, type VoteRound, type VoteReview } from '../api'
import { useRequestIds } from '../useRequestIds'
import { useConfirmation } from '../useConfirmation'
import { useRoomSignal } from './RoomRealtime'
import { keepDialogFocus } from './chat/dialogFocus'

export function OpenVoteDialog({room,latestId,onClose,onOpened}:{room:Room;latestId?:string;onClose:()=>void;onOpened:(id:string)=>Promise<void>}){
  const dialog=useRef<HTMLDialogElement>(null)
  const [visibility,setVisibility]=useState<'secret'|'public'>('secret')
  const [seconds,setSeconds]=useState(60),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const requestIdFor=useRequestIds(),{ask,confirmationDialog}=useConfirmation()
  useEffect(()=>{dialog.current?.showModal();return()=>dialog.current?.close()},[])
  async function submit(event:FormEvent){
    event.preventDefault();if(busy)return
    const mode=visibility==='public'?'công khai':'bí mật'
    const confirmed=await ask({title:'Mở vòng vote',phase:`Ngày ${room.round_number}`,subject:room.name,audience:'Toàn phòng',
      publicText:`Vote ${mode}. ${visibility==='public'?'Mọi lần chốt/đổi/bỏ qua/rút phiếu sẽ hiện ngay cho cả phòng.':'Chỉ người gửi và quản trò thấy phiếu trong trận.'} ${seconds?`Tự đóng sau ${seconds} giây.`:'Quản trò đóng thủ công.'}`,
      note:'Không đổi chế độ của vòng sau khi mở. Vote không tự giết người hoặc đổi pha.',confirmLabel:'Mở vòng vote'})
    if(!confirmed)return
    const payload={visibility,countdown_seconds:seconds||null}
    const request=requestIdFor({room_id:room.id,latest_id:latestId,open_vote:payload})
    setBusy(true);setError('')
    try{
      const result=await api<{vote_round_id:string}>(`/api/rooms/${room.id}/votes`,{method:'POST',body:jsonBody({...payload,client_request_id:request.id})})
      request.acknowledge();await onOpened(result.vote_round_id);onClose()
    }catch(cause){setError(cause instanceof Error?cause.message:'Không mở được vòng vote.')}
    finally{setBusy(false)}
  }
  return <><dialog ref={dialog} className="settings-dialog vote-tool-dialog" aria-labelledby="vote-open-title" onKeyDown={keepDialogFocus}
    onCancel={event=>{event.preventDefault();if(!busy)onClose()}}>
    <header className="settings-dialog-header"><h2 id="vote-open-title">Mở vòng vote</h2><button type="button" disabled={busy} onClick={onClose} aria-label="Đóng cài đặt vote">✕</button></header>
    {error&&<p className="form-message" role="alert">{error}</p>}
    <form onSubmit={event=>void submit(event)}>
      <label htmlFor="vote-visibility-setting">Chế độ phiếu</label>
      <select id="vote-visibility-setting" value={visibility} disabled={busy} onChange={event=>setVisibility(event.target.value as 'secret'|'public')}>
        <option value="secret">Bí mật</option><option value="public">Công khai</option>
      </select>
      <p>{visibility==='public'?'Chốt, đổi, bỏ qua và rút phiếu hiện ngay trong kênh Vote cho cả phòng.':'Phiếu chỉ hiện cho người gửi và quản trò trong trận; sau trận xem trong nhật ký.'}</p>
      <label htmlFor="vote-countdown-setting">Tự đóng sau</label>
      <select id="vote-countdown-setting" value={seconds} disabled={busy} onChange={event=>setSeconds(Number(event.target.value))}>
        <option value={0}>Không đếm ngược</option>{[10,30,60,120,300,600,900,1800,3600].map(value=><option key={value} value={value}>{value<60?`${value} giây`:`${value/60} phút`}</option>)}
      </select>
      <p>Đồng hồ theo server và vẫn chạy khi tạm dừng. Không bắt buộc mọi người gửi phiếu.</p>
      <button type="submit" disabled={busy}>Mở vòng vote…</button>
    </form>
  </dialog>{confirmationDialog}</>
}

export function VoteReviewDialog({room,vote,onClose,onChanged}:{room:Room;vote:VoteRound;onClose:()=>void;onChanged:()=>Promise<void>}){
  const dialog=useRef<HTMLDialogElement>(null),generation=useRef(0)
  const signal=useRoomSignal(['vote','room','roles'])
  const [review,setReview]=useState<VoteReview|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const [text,setText]=useState(''),[reason,setReason]=useState(''),[target,setTarget]=useState('')
  const [includeResult,setIncludeResult]=useState(true),[includeNames,setIncludeNames]=useState(false),[includeReason,setIncludeReason]=useState(false)
  const requestIdFor=useRequestIds(),{ask,confirmationDialog}=useConfirmation()
  const base=`/api/rooms/${room.id}/votes/${vote.id}`
  useEffect(()=>{dialog.current?.showModal();return()=>dialog.current?.close()},[])
  async function load(){
    const current=++generation.current
    const result=await api<VoteReview>(base+'/review')
    if(current===generation.current)setReview(result)
  }
  useEffect(()=>{
    const current=++generation.current
    void api<VoteReview>(base+'/review').then(result=>{if(current===generation.current)setReview(result)})
      .catch(cause=>{if(current===generation.current)setError(cause instanceof Error?cause.message:'Không tải được tổng hợp.')})
    return()=>{if(current===generation.current)generation.current++}
  },[base,signal,vote.status])
  async function run(path:string,payload:object){
    const request=requestIdFor({room_id:room.id,path,payload})
    setBusy(true);setError('')
    try{
      await api(path,{method:'POST',body:jsonBody({...payload,client_request_id:request.id})})
      request.acknowledge();await Promise.all([load(),onChanged()])
    }catch(cause){setError(cause instanceof Error?cause.message:'Không thực hiện được lệnh vote.')}
    finally{setBusy(false)}
  }
  const seat=(id:string|null)=>{const person=room.members.find(item=>item.user_id===id);return person?`Ghế ${person.seat_number} · ${person.display_name}`:'Người đã rời phòng'}
  async function decide(event:FormEvent){
    event.preventDefault();if(busy||!text.trim()||!reason.trim())return
    if(!await ask({title:'Chốt kết quả vote',phase:`Ngày ${vote.day_number}`,subject:target?seat(target):'Không gắn người chơi',
      audience:'Chỉ quản trò trong trận',note:`Quyết định: ${text.trim()}\nLý do: ${reason.trim()}\nKhông tự giết người hoặc đổi pha.`,confirmLabel:'Lưu quyết định'}))return
    await run(base+'/decision',{decision_text:text.trim(),reason:reason.trim(),target_user_id:target||null})
  }
  const preview=review?.decision?[`Vote Ngày ${vote.day_number}`,
    ...(includeResult?[`Kết quả: ${review.decision.decision_text}`]:[]),
    ...(includeNames?[`Đã gửi phiếu: ${review.ballots.filter(item=>['target','skip'].includes(item.choice??'')).map(item=>`ghế ${item.seat_number} · ${item.display_name}`).join(', ')||'không có ai'}`]:[]),
    ...(includeReason?[`Lý do: ${review.decision.reason}`]:[])]:[]
  async function publish(event:FormEvent){
    event.preventDefault();if(busy||!review?.decision||(!includeResult&&!includeNames&&!includeReason))return
    if(!await ask({title:'Công bố kết quả vote',phase:`Ngày ${vote.day_number}`,subject:'Kết quả vòng vote',audience:'Toàn phòng',
      publicText:preview.join('\n'),note:'Chỉ những phần đã chọn được đăng; không mở quyền xem review quản trò.',confirmLabel:'Công bố vào Thông báo'}))return
    await run(base+'/publication',{include_result:includeResult,include_voter_names:includeNames,include_reason:includeReason})
  }
  return <><dialog ref={dialog} className="settings-dialog vote-tool-dialog" aria-labelledby="vote-review-title" onKeyDown={keepDialogFocus}
    onCancel={event=>{event.preventDefault();if(!busy)onClose()}}>
    <header className="settings-dialog-header"><h2 id="vote-review-title">Tổng hợp phiếu · Ngày {vote.day_number}</h2>
      <button type="button" onClick={onClose} disabled={busy} aria-label="Đóng tổng hợp phiếu">✕</button></header>
    <p>{vote.visibility==='public'?'Phiếu đã công khai trong kênh Vote. Quyết định và lý do của quản trò chỉ công bố khi chọn đăng.':'Phiếu bí mật: chỉ quản trò thấy tổng hợp này trong trận.'}</p>
    {error&&<p className="form-message" role="alert">{error}</p>}
    {!review?<p role="status">Đang tải tổng hợp…</p>:<>
      <p>{review.tally.map(item=>`${seat(item.target_user_id)}: ${item.count}`).join(' · ')||'Chưa có phiếu chọn người.'}</p>
      <p>Bỏ qua: {review.skip_count} · Đã rút: {review.withdrawn_count} · Chưa gửi: {review.not_submitted_count}</p>
      <ul className="vote-ballots">{review.ballots.map(item=><li key={item.voter_user_id}><span>Ghế {item.seat_number} · {item.display_name}</span>
        <strong>{item.choice==='target'?`Chọn ${seat(item.target_user_id)}`:item.choice==='skip'?'Bỏ qua':item.choice==='withdrawn'?'Đã rút':'Chưa gửi'}</strong></li>)}</ul>
      {review.decision?<section><h3>Quyết định đã lưu</h3><p>{review.decision.decision_text}</p><p>Lý do: {review.decision.reason}</p></section>
        :vote.status==='closed'&&room.status==='playing'&&<form className="vote-decision-form" onSubmit={event=>void decide(event)}>
          <h3>Quản trò quyết định kết quả</h3><label htmlFor="vote-decision-text">Kết quả</label>
          <textarea id="vote-decision-text" required maxLength={2000} value={text} onChange={event=>setText(event.target.value)}/>
          <label htmlFor="vote-decision-target">Người liên quan (tùy chọn)</label><select id="vote-decision-target" value={target} onChange={event=>setTarget(event.target.value)}>
            <option value="">Không gắn người</option>{room.members.map(item=><option key={item.user_id} value={item.user_id}>{seat(item.user_id)}</option>)}</select>
          <label htmlFor="vote-decision-reason">Lý do</label><textarea id="vote-decision-reason" required maxLength={1000} value={reason} onChange={event=>setReason(event.target.value)}/>
          <p>Có thể quyết định khi thiếu phiếu hoặc khác số đông. Không tự đổi trạng thái người chơi.</p>
          <button type="submit" disabled={busy||!text.trim()||!reason.trim()}>Lưu quyết định</button>
        </form>}
      {review.decision&&(review.publication_deleted?<p>Thông báo kết quả đã xóa.</p>:review.publication_event_id?<p>Đã công bố vào <a href="#chat/announcements">Thông báo</a>.</p>
        :room.status==='playing'&&<form className="vote-publication-form" onSubmit={event=>void publish(event)}>
          <h3>Công bố kết quả (tùy chọn)</h3>
          <label className="checkbox-label"><input type="checkbox" checked={includeResult} onChange={event=>setIncludeResult(event.target.checked)}/>Kết quả</label>
          <label className="checkbox-label"><input type="checkbox" checked={includeNames} onChange={event=>setIncludeNames(event.target.checked)}/>Tên người đã gửi phiếu (không kèm lựa chọn)</label>
          <label className="checkbox-label"><input type="checkbox" checked={includeReason} onChange={event=>setIncludeReason(event.target.checked)}/>Lý do</label>
          <p className="vote-publication-preview">{preview.join('\n')}</p>
          <button type="submit" disabled={busy||(!includeResult&&!includeNames&&!includeReason)}>Công bố vào Thông báo</button>
        </form>)}
    </>}
  </dialog>{confirmationDialog}</>
}
