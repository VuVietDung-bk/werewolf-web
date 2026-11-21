import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type Room, type VoteRound, type VoteRoundPage, type VoteRoundRef } from '../api'
import { useRoomSignal } from './RoomRealtime'
import { useConfirmation } from '../useConfirmation'
import { useRequestIds } from '../useRequestIds'
import ChatPanel from './ChatPanel'
import { OpenVoteDialog, VoteReviewDialog } from './VoteHostTools'
import { useChatDraft } from './chat/state'
import { pendingChatRequest, hasPendingChatRequest } from './chat/pending'

type Draft={choice:'target';target_user_id:string}|{choice:'skip'}
function parseDraft(text:string):Draft|null{
  try{const value=JSON.parse(text);return value?.choice==='skip'?{choice:'skip'}:value?.choice==='target'&&typeof value.target_user_id==='string'?{choice:'target',target_user_id:value.target_user_id}:null}
  catch{return null}
}

export default function VotePanel({room,userId,onRoomChanged}:{room:Room;userId:string;onRoomChanged:()=>Promise<void>}){
  const [rounds,setRounds]=useState<VoteRoundRef[]>([]),[nextBefore,setNextBefore]=useState<string|null>(null)
  const [selectedId,setSelectedId]=useState(''),[vote,setVote]=useState<VoteRound|null>(null),[loaded,setLoaded]=useState(false)
  const [opening,setOpening]=useState(false),[reviewing,setReviewing]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const [tick,setTick]=useState(performance.now())
  const clock=useRef({server:Date.now(),received:performance.now()}),generation=useRef(0),scope=useRef('')
  const olderLoaded=useRef(false)
  const signal=useRoomSignal(['vote','room','roles'])
  const requestIdFor=useRequestIds(),{ask,confirmationDialog}=useConfirmation()
  const base=`/api/v2/rooms/${room.id}/votes`,legacy=`/api/rooms/${room.id}/votes`
  const draftScope=JSON.stringify([userId,room.id,'vote-ballot',vote?.id??'none'])
  const [draftText,setDraftText,acknowledgeDraft]=useChatDraft(draftScope)
  const draft=parseDraft(draftText)
  scope.current=vote?.id??''
  useEffect(()=>{const timer=setInterval(()=>setTick(performance.now()),1000);return()=>clearInterval(timer)},[])
  async function refresh(selection=selectedId){
    const current=++generation.current
    try{
      const page=await api<VoteRoundPage>(base)
      const id=selection||page.items[0]?.id
      const result=id?await api<VoteRound>(base+'/'+id):null
      if(current!==generation.current)return
      setRounds(previous=>[...page.items,...previous.filter(item=>!page.items.some(latest=>latest.id===item.id))])
      setNextBefore(previous=>olderLoaded.current?previous:page.next_before)
      setVote(result);setLoaded(true)
      if(result)clock.current={server:Date.parse(result.server_now),received:performance.now()}
      setTick(performance.now())
    }catch(cause){if(current===generation.current){setLoaded(true);setError(cause instanceof Error?cause.message:'Không tải được vòng vote.')}}
  }
  const refreshRef=useRef(refresh);refreshRef.current=refresh
  useEffect(()=>{
    void refreshRef.current()
    const timer=setInterval(()=>void refreshRef.current(),8000)
    return()=>{generation.current++;clearInterval(timer)}
  },[base,selectedId,signal,room.status,room.is_paused])
  useEffect(()=>{setReviewing(false)},[selectedId])
  useEffect(()=>{if(room.status!=='playing')setOpening(false)},[room.status])
  const seconds=vote?.status==='open'&&vote.closes_at?Math.max(0,Math.ceil((Date.parse(vote.closes_at)-clock.current.server-(tick-clock.current.received))/1000)):null
  useEffect(()=>{
    if(seconds!==0)return
    const timer=setTimeout(()=>void refreshRef.current(),250)
    return()=>clearTimeout(timer)
  },[seconds,vote?.status,vote?.closes_at])
  async function olderRounds(){
    if(!nextBefore||busy)return
    setBusy(true);setError('')
    try{
      const page=await api<VoteRoundPage>(base+'?before='+encodeURIComponent(nextBefore))
      olderLoaded.current=true
      setRounds(previous=>[...previous,...page.items.filter(item=>!previous.some(known=>known.id===item.id))]);setNextBefore(page.next_before)
    }catch(cause){setError(cause instanceof Error?cause.message:'Không tải được vòng cũ.')}
    finally{setBusy(false)}
  }
  const candidates=room.members.filter(item=>item.public_is_alive)
  const seat=(id:string|null|undefined)=>{const person=room.members.find(item=>item.user_id===id);return person?`Ghế ${person.seat_number} · ${person.display_name}`:'Người đã rời phòng'}
  const pendingDraft=Boolean(vote&&draft&&hasPendingChatRequest(draftScope,{vote_round_id:vote.id,choice:draft.choice,...(draft.choice==='target'?{target_user_id:draft.target_user_id}:{}),expected_visibility:vote.visibility}))
  const pendingWithdrawal=Boolean(vote&&hasPendingChatRequest(draftScope,{vote_round_id:vote.id,choice:'withdraw',expected_visibility:vote.visibility}))
  const unchanged=!pendingDraft&&Boolean(vote&&draft&&(draft.choice===vote.my_choice&&(draft.choice==='skip'||draft.target_user_id===vote.my_target_user_id)))
  const validDraft=draft?.choice==='skip'||draft?.choice==='target'&&candidates.some(item=>item.user_id===draft.target_user_id)
  async function ballot(choice:'target'|'skip'|'withdraw',targetId?:string){
    if(busy||!vote?.eligible||seconds===0)return
    const round=vote,submittedDraft=draftText
    const payload={choice,...(choice==='target'?{target_user_id:targetId}:{}),expected_visibility:round.visibility}
    // Fresh intent gets a fresh ID. Only a still-pending identical command reuses
    // its ID across retries/reload; A -> B -> A must not replay the first A.
    const pending=pendingChatRequest(draftScope,{vote_round_id:round.id,...payload},crypto.randomUUID())
    setBusy(true);setError('')
    try{
      await api(base+'/'+round.id+'/ballots',{method:'POST',body:jsonBody({...payload,client_request_id:pending.id})})
      pending.acknowledge();acknowledgeDraft(submittedDraft)
      if(scope.current===round.id)await refreshRef.current()
    }catch(cause){
      if(scope.current===round.id){setError(cause instanceof Error?cause.message:'Không ghi được phiếu.');void refreshRef.current()}
    }finally{setBusy(false)}
  }
  function commit(event:FormEvent){event.preventDefault();if(!draft||!validDraft||unchanged)return;void ballot(draft.choice,draft.choice==='target'?draft.target_user_id:undefined)}
  async function close(){
    if(busy||!vote)return
    const round=vote
    if(!await ask({title:'Đóng vòng vote',phase:`Ngày ${round.day_number}`,subject:round.visibility==='public'?'Vote công khai':'Vote bí mật',audience:'Toàn phòng',
      publicText:'Vòng vote đã đóng, không nhận thêm phiếu.',note:`Đã gửi hoặc bỏ qua: ${round.submitted_count??0}. Có thể đóng dù chưa đủ phiếu. Không tự giết người hoặc đổi pha.`,confirmLabel:'Đóng vòng vote'}))return
    const request=requestIdFor({room_id:room.id,close_vote:round.id})
    setBusy(true);setError('')
    try{
      await api(legacy+'/'+round.id+'/close',{method:'POST',body:jsonBody({client_request_id:request.id})})
      request.acknowledge();await Promise.all([refreshRef.current(),onRoomChanged()])
    }catch(cause){setError(cause instanceof Error?cause.message:'Không đóng được vòng vote.');void refreshRef.current()}
    finally{setBusy(false)}
  }
  const canOpen=room.is_host&&room.status==='playing'&&room.phase_type==='day'&&!room.is_paused&&!rounds.some(item=>item.status==='open')
  const toolbar=<div className="v4-vote-controls">
    <div className="v4-round-line">
      {rounds.length>0?<><label className="sr-only" htmlFor="vote-round-select">Xem vòng vote</label><select id="vote-round-select" disabled={busy} value={vote?.id??''} onChange={event=>{setSelectedId(event.target.value);setVote(null);setLoaded(false);setError('')}}>
        {rounds.map((item,index)=><option key={item.id} value={item.id}>{index===0?'Mới nhất · ':''}Ngày {item.day_number} · {item.visibility==='public'?'Công khai':'Bí mật'} · {item.status==='open'?'đang nhận':'đã đóng'} · {new Date(item.opened_at).toLocaleTimeString('vi-VN')}</option>)}
      </select>{nextBefore&&<button type="button" disabled={busy} onClick={()=>void olderRounds()}>Vòng cũ hơn</button>}</>:<strong>Chưa có vòng vote.</strong>}
      {room.is_host&&<div className="v4-host-actions">
        {canOpen&&<button type="button" disabled={busy} onClick={()=>setOpening(true)}>Mở vòng vote…</button>}
        {vote?.status==='open'&&room.status==='playing'&&<button type="button" disabled={busy||seconds===0} onClick={()=>void close()}>Đóng vòng vote</button>}
        {vote&&<button type="button" disabled={busy} onClick={()=>setReviewing(true)}>Tổng hợp / Quyết định…</button>}
      </div>}
    </div>
    {vote&&<>
      <div className="v4-vote-state"><strong>Ngày {vote.day_number} · {vote.visibility==='public'?'Công khai':'Bí mật'}</strong><span>{vote.status==='open'?'Đang nhận phiếu':'Đã đóng'}</span>
        {seconds!==null&&<span role="timer">{seconds>0?`${Math.floor(seconds/60).toString().padStart(2,'0')}:${(seconds%60).toString().padStart(2,'0')}`:'Hết giờ · đang đồng bộ'}</span>}
      </div>
      {!room.is_host&&<p className="v4-my-ballot" role="status">Phiếu đã ghi của bạn: {vote.my_choice==='target'?`chọn ${seat(vote.my_target_user_id)}`:vote.my_choice==='skip'?'bỏ qua':vote.my_choice==='withdrawn'?'đã rút':'chưa gửi'}.</p>}
      {room.is_host&&<p className="v4-my-ballot">Đã gửi hoặc bỏ qua: {vote.submitted_count??0} · Không cần đủ phiếu.</p>}
      {!room.is_host&&vote.eligible&&seconds!==0&&<form className="v4-ballot-form" onSubmit={commit}>
        <label className="sr-only" htmlFor="vote-target">Chọn người hoặc bỏ qua</label><select id="vote-target" value={draft?.choice==='target'?draft.target_user_id:draft?.choice==='skip'?'skip':''} onChange={event=>setDraftText(event.target.value==='skip'?JSON.stringify({choice:'skip'}):event.target.value?JSON.stringify({choice:'target',target_user_id:event.target.value}):'')}>
          <option value="">Chọn người chơi…</option><option value="skip">Bỏ qua</option>{candidates.map(item=><option key={item.user_id} value={item.user_id}>{seat(item.user_id)}</option>)}</select>
        <button type="submit" disabled={busy||!validDraft||unchanged}>Chốt phiếu</button>
        {(vote.my_choice&&vote.my_choice!=='withdrawn'||pendingWithdrawal)&&<button type="button" disabled={busy} onClick={()=>void ballot('withdraw')}>Rút phiếu</button>}
      </form>}
      <p className="v4-privacy">{vote.visibility==='public'?'Mọi phiếu đã chốt/đổi/rút hiện cho cả phòng.':'Phiếu bí mật: chỉ bạn và quản trò xem trong trận.'} {vote.eligible?'Chọn mới chỉ là nháp; bấm Chốt phiếu để gửi.':''}{room.is_paused?' Trận đang tạm dừng.':''}</p>
    </>}
    {room.status==='finished'&&<p className="v4-privacy"><a href="#management/history">Xem toàn bộ phiếu và quyết định trong nhật ký sau trận</a>.</p>}
    {error&&<p role="alert" className="form-message">{error}</p>}
  </div>
  return <>
    {loaded?<ChatPanel room={room} userId={userId} embedded voteActivity voteRoundId={vote?.id} toolbar={toolbar}/>:<div className="room-skeleton" role="status" aria-label="Đang tải vòng vote"><span/><span/></div>}
    {opening&&<OpenVoteDialog room={room} latestId={rounds[0]?.id} onClose={()=>setOpening(false)} onOpened={async id=>{setSelectedId(id);await Promise.all([refresh(id),onRoomChanged()])}}/>}
    {reviewing&&vote&&<VoteReviewDialog key={vote.id} room={room} vote={vote} onClose={()=>setReviewing(false)} onChanged={async()=>{await Promise.all([refreshRef.current(),onRoomChanged()])}}/>}
    {confirmationDialog}
  </>
}
