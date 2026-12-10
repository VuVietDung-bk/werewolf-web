import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type PlayerNote, type Room, type RoomMember } from '../../api'
import type { ChatSelection, View } from '../../roomNavigation'
import type { ConfirmationDetails } from '../ConfirmationDialog'
import PlayerIdentityControls from '../PlayerIdentityControls'
import { nextPhaseLabel } from '../../gamePhase'
import { useRequestIds } from '../../useRequestIds'
import { useConfirmation } from '../../useConfirmation'
import { useRoomSignal } from '../RoomRealtime'
import { keepDialogFocus } from '../chat/dialogFocus'
import { useHostPlayers } from './HostPlayersContext'
import './management.css'

type Action='kill'|'revive'|'add_effect'|'remove_effect'|'note'
type Tab='status'|'effects'|'notes'|'identity'|'publication'
export default function HostPlayerDrawer({room,playerId,onClose,onRoomChanged,onNavigate,onKick}:{
  room:Room;playerId:string;onClose:()=>void;onRoomChanged:()=>Promise<void>
  onNavigate:(view:View,selection?:ChatSelection)=>void;onKick:(member:RoomMember)=>void
}){
  const {players,roles,scheduled,refresh,error:boardError}=useHostPlayers()
  const selected=players?.find(item=>item.user_id===playerId)
  const member=room.members.find(item=>item.user_id===playerId)
  const selectedSchedule=scheduled.find(item=>item.player_id===playerId)
  const [notes,setNotes]=useState<PlayerNote[]>([]),[notesError,setNotesError]=useState(''),[notesLoading,setNotesLoading]=useState(false)
  const [modalTab,setModalTab]=useState<Tab>('status')
  const [busy,setBusy]=useState(false),[error,setError]=useState('')
  const [reason,setReason]=useState(''),[publicationReason,setPublicationReason]=useState('')
  const [publishTiming,setPublishTiming]=useState<'immediate'|'next_phase'>('immediate')
  const [effect,setEffect]=useState(''),[note,setNote]=useState('')
  const [editingNoteId,setEditingNoteId]=useState<string|null>(null),[editNoteText,setEditNoteText]=useState('')
  const [publicCause,setPublicCause]=useState(''),[revealRole,setRevealRole]=useState(false)
  const dialog=useRef<HTMLDialogElement>(null),mounted=useRef(false),noteSequence=useRef(0)
  const signal=useRoomSignal(['management'])
  const requestIdFor=useRequestIds()
  const {ask,confirmationDialog}=useConfirmation()
  useLayoutEffect(()=>{
    mounted.current=true
    const trigger=document.activeElement as HTMLElement
    dialog.current?.showModal()
    return()=>{mounted.current=false;noteSequence.current++;dialog.current?.close();if(trigger.isConnected)trigger.focus()}
  },[])
  const loadNotes=useCallback(async()=>{
    const request=++noteSequence.current
    setNotesLoading(true)
    try{
      const items=await api<PlayerNote[]>(`/api/rooms/${room.id}/game/players/${playerId}/notes`)
      if(mounted.current&&request===noteSequence.current){setNotes(items);setNotesError('')}
    }catch(cause){if(mounted.current&&request===noteSequence.current){setNotes([]);setNotesError(cause instanceof Error?cause.message:'Không tải được ghi chú.')}}
    finally{if(mounted.current&&request===noteSequence.current)setNotesLoading(false)}
  },[room.id,playerId])
  useEffect(()=>{if(modalTab==='notes')void loadNotes()},[modalTab,room.version,signal,loadNotes])
  function close(){if(!busy)onClose()}
  async function confirmTarget(details:ConfirmationDetails){
    dialog.current?.close()
    const confirmed=await ask(details)
    if(!mounted.current)return false
    dialog.current?.showModal()
    return confirmed
  }
  function openChat(){onClose();onNavigate('chat',{channel:'host',participant:playerId})}
  async function submit(action: Action, text?: string) {
    if (!selected || busy) return
    const actualReason = action === 'note' ? null : reason.trim()
    if (action === 'kill' || action === 'revive') {
      if (!await confirmTarget({ title: action === 'kill' ? 'Đánh dấu chết' : 'Đánh dấu hồi sinh',
        phase: `${room.phase_type === 'night' ? 'Đêm' : 'Ngày'} ${room.round_number}`,
        subject: `Ghế ${selected.seat_number} · ${selected.display_name}`,
        audience: 'Chỉ quản trò trong trận',
        note: `${actualReason ? `Lý do quản trò lưu: ${actualReason}. ` : ''}Trạng thái vẫn kín đến khi quản trò công bố riêng.`,
        confirmLabel: action === 'kill' ? 'Đánh dấu chết' : 'Đánh dấu hồi sinh' })) return
    }
    setBusy(true)
    setError('')
    const payload = { action, text: text ?? null, reason: actualReason }
    const request = requestIdFor({ room_id: room.id, player_id: selected.user_id, payload })
    let sent = false
    try {
      await api(`/api/rooms/${room.id}/game/players/${selected.user_id}/actions`, {
        method: 'POST', body: jsonBody({ client_request_id: request.id, ...payload }),
      })
      sent = true
      request.acknowledge()
      if (action === 'note') {
        setNote('')
      } else {
        setReason('')
        setEffect('')
      }
      await refresh()
      if (action === 'note') {
        await loadNotes()
      }
    } catch (cause) {
      setError(sent ? 'Đã ghi thao tác nhưng chưa tải lại được bảng. Mở lại tab để kiểm tra.'
        : cause instanceof Error ? cause.message : 'Không thực hiện được thao tác.')
      if (!sent) await refresh().catch(() => {})
    } finally { setBusy(false) }
  }

  function addEffect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (effect.trim()) void submit('add_effect', effect.trim())
  }

  function addNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (note.trim()) void submit('note', note.trim())
  }

  async function changeNote(item: PlayerNote, action: 'edit' | 'delete') {
    if (!selected || busy || room.status !== 'playing') return
    const nextText = editNoteText.trim()
    if (action === 'edit' && (!nextText || nextText === item.text)) return
    if (action === 'delete' && !await confirmTarget({title:'Xóa ghi chú',phase:`${room.phase_type==='night'?'Đêm':'Ngày'} ${room.round_number}`,subject:selected.display_name,audience:'Chỉ quản trò trong trận',note:'Bản gốc và thao tác xóa vẫn được giữ để đối chiếu sau trận.',confirmLabel:'Xóa ghi chú'})) return
    const payload = { action, text: action === 'edit' ? nextText : null }
    const request = requestIdFor({ room_id: room.id, note_id: item.id, payload })
    setBusy(true)
    setError('')
    let sent = false
    try {
      await api(`/api/rooms/${room.id}/game/content/notes/${item.id}/revisions`, {
        method: 'POST', body: jsonBody({ client_request_id: request.id, ...payload }),
      })
      sent = true
      request.acknowledge()
      setEditingNoteId(null)
      setEditNoteText('')
      await Promise.all([
        refresh(),
        loadNotes(),
      ])
    } catch (cause) {
      setError(sent ? 'Đã cập nhật ghi chú nhưng chưa tải lại được. Mở lại bảng để kiểm tra.'
        : cause instanceof Error ? cause.message : 'Không cập nhật được ghi chú.')
    } finally { setBusy(false) }
  }

  async function announce(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || busy || selected.is_alive === selected.public_is_alive) return
    const status = selected.is_alive ? 'hồi sinh' : 'đã chết'
    const publicText = `Ghế ${selected.seat_number} · ${selected.display_name}: ${status}`
      + (publicCause.trim() ? `\nĐăng kèm: ${publicCause.trim()}` : '\nChỉ cập nhật danh sách công khai, không đăng tin.')
      + (revealRole ? `\nRole: ${selected.role.name}` : '')
    const deferred = publishTiming === 'next_phase'
    if (!await confirmTarget({ title: deferred ? 'Hẹn thông báo khi chuyển pha' : selected.is_alive ? 'Công bố hồi sinh' : 'Công bố người chết',
      phase: `${room.phase_type === 'night' ? 'Đêm' : 'Ngày'} ${room.round_number}`,
      subject: `Ghế ${selected.seat_number} · ${selected.display_name}`,
      audience: deferred ? `Toàn phòng khi bắt đầu ${nextPhaseLabel(room)}` : 'Toàn bộ thành viên phòng', publicText,
      previewLabel: deferred ? `Sẽ hiển thị khi bắt đầu ${nextPhaseLabel(room)}` : 'Nội dung công khai ngay',
      note: deferred
        ? 'Nội dung đăng kèm và trạng thái công khai vẫn kín cho đến khi quản trò chuyển sang ngày hoặc đêm tiếp theo. Có thể hủy lịch trước lúc đó.'
        : 'Trạng thái công khai của người chơi sẽ đổi ngay. Ghi chú lý do, nếu có, vẫn kín trong trận.',
      confirmLabel: deferred ? 'Hẹn thông báo' : 'Công bố cho toàn phòng' })) return
    setBusy(true)
    setError('')
    const payload = { moderator_reason: publicationReason.trim() || null, publish_notice:false,public_message: publicCause.trim() || null,
      expected_is_alive:selected.is_alive,reveal_role: revealRole, publish_timing: publishTiming }
    const request = requestIdFor({ room_id: room.id, player_id: selected.user_id, announce: payload })
    let sent = false
    try {
      await api(`/api/rooms/${room.id}/game/players/${selected.user_id}/announce`, {
        method: 'POST', body: jsonBody({ client_request_id: request.id, ...payload }),
      })
      sent = true
      request.acknowledge()
      setPublicationReason('')
      setPublicCause('')
      setRevealRole(false)
      setPublishTiming('immediate')
      await Promise.all([refresh(), onRoomChanged()])
    } catch (cause) {
      setError(sent ? 'Đã ghi thông báo nhưng chưa tải lại được bảng. Mở lại tab để kiểm tra.'
        : cause instanceof Error ? cause.message : 'Không ghi được thông báo trạng thái.')
      if (!sent) await refresh().catch(() => {})
    } finally { setBusy(false) }
  }

  async function decidePublication(decision: 'hold' | 'skip') {
    if (!selected || busy || !publicationReason.trim() || selected.is_alive === selected.public_is_alive) return
    const subject = `Ghế ${selected.seat_number} · ${selected.display_name}`
    const label = decision === 'hold' ? 'Giữ kín trạng thái' : 'Bỏ qua thông báo trạng thái'
    if (!await confirmTarget({ title: label,
      phase: `${room.phase_type === 'night' ? 'Đêm' : 'Ngày'} ${room.round_number}`,
      subject, audience: 'Chỉ quản trò trong trận',
      note: `Lý do lưu trong nhật ký: ${publicationReason.trim()}. Danh sách ghế và tab Thông báo của người chơi vẫn giữ trạng thái cũ. Quản trò có thể công bố riêng sau nếu đổi quyết định.`,
      confirmLabel: decision === 'hold' ? 'Giữ kín' : 'Bỏ qua thông báo' })) return
    const payload = { decision, reason: publicationReason.trim() }
    const request = requestIdFor({ room_id: room.id, player_id: selected.user_id,
      publication_disposition: payload })
    setBusy(true)
    setError('')
    let sent = false
    try {
      await api(`/api/rooms/${room.id}/game/players/${selected.user_id}/publication-disposition`, {
        method: 'POST', body: jsonBody({ client_request_id: request.id, ...payload }),
      })
      sent = true
      request.acknowledge()
      setPublicationReason('')
      await refresh()
    } catch (cause) {
      setError(sent ? 'Đã ghi quyết định nhưng chưa tải lại được bảng. Mở lại tab để kiểm tra.'
        : cause instanceof Error ? cause.message : 'Không ghi được quyết định thông báo.')
      if (!sent) await refresh().catch(() => {})
    } finally { setBusy(false) }
  }

  return <>
    <dialog ref={dialog} className="player-dialog host-player-drawer" aria-labelledby="host-player-drawer-title" onKeyDown={keepDialogFocus} onCancel={event=>{event.preventDefault();close()}}>
      <header className="host-player-drawer-header"><div><span className="eyebrow">GHẾ {member?.seat_number??selected?.seat_number}</span><h2 id="host-player-drawer-title">{member?.display_name??'Người chơi'}</h2>{selected&&<p>{selected.role.name} · {selected.role.faction_label} · {selected.is_alive?'Đang sống':'Đã chết'}</p>}</div><button type="button" disabled={busy} onClick={close} aria-label="Đóng người chơi">✕</button></header>
      {selected&&<nav className="player-dialog-tabs" aria-label="Thao tác với người chơi">{([['status','Trạng thái'],['effects','Hiệu ứng'],['notes','Ghi chú'],['identity','Role và phe'],['publication','Công bố']] as const).map(([tab,label])=><button type="button" key={tab} disabled={busy} aria-pressed={modalTab===tab} onClick={()=>setModalTab(tab)}>{label}</button>)}</nav>}
      <div className="host-player-drawer-body">
        {selected?<>
          {modalTab==='status'&&<><p>Thật: <strong>{selected.is_alive?'Đang sống':'Đã chết'}</strong> · Công khai: {selected.public_is_alive?'Đang sống':'Đã chết'}</p>
            {room.status==='playing'&&<>
          <div className="stack-form player-action-block">
            <div className="game-control-actions">
              <button type="button" disabled={busy || room.is_paused || !selected.is_alive}
                onClick={() => void submit('kill')}>Giết</button>
              <button type="button" className="button-secondary" disabled={busy || room.is_paused || selected.is_alive}
                onClick={() => void submit('revive')}>Hồi sinh</button>
            </div>
            <details className="player-optional-reason"><summary>Ghi chú lý do (tùy chọn)</summary><label htmlFor="player-action-reason">Ghi chú lý do thao tác kín (tùy chọn)</label>
            <textarea id="player-action-reason" value={reason} maxLength={1000}
              onChange={(event) => setReason(event.target.value)} placeholder="Lý do sẽ xuất hiện trong nhật ký sau trận" /></details>

          </div>
            </>}
            {selected.is_alive!==selected.public_is_alive&&<button type="button" onClick={()=>setModalTab('publication')}>Xử lý công bố trạng thái</button>}
            {room.status==='finished'&&<p>Ván đã kết thúc; bảng chỉ đọc.</p>}
          </>}
          {modalTab==='effects'&&<>{room.status==='playing'?
            <>
          <form className="stack-form player-action-block" onSubmit={addEffect}>
            <label htmlFor="player-effect">Thêm hiệu ứng</label>
            <input id="player-effect" value={effect} maxLength={80} onChange={(event) => setEffect(event.target.value)} />
            <button type="submit" disabled={busy || room.is_paused || !effect.trim()}>Thêm hiệu ứng</button>
          </form>
          {selected.effects.length > 0 && <div className="player-effects"><strong>Hiệu ứng hiện tại</strong>
            {selected.effects.map((value) => <div key={value}><span>{value}</span>
              <button type="button" className="button-secondary" disabled={busy || room.is_paused}
                onClick={() => void submit('remove_effect', value)}>Gỡ</button></div>)}</div>}
            </>:<p>{selected.effects.join(', ')||'Không có hiệu ứng.'}</p>}
          </>}
          {modalTab==='notes'&&<>
            {room.status==='playing'&&<>
          <form className="stack-form player-action-block" onSubmit={addNote}>
            <label htmlFor="player-note">Ghi chú quản trò</label>
            <textarea id="player-note" value={note} maxLength={2000}
              onChange={(event) => setNote(event.target.value)} />
            <button type="submit" className="button-secondary" disabled={busy || !note.trim()}>Lưu ghi chú</button>
          </form>
            </>}
            {notesLoading&&<p role="status">Đang tải ghi chú…</p>}{notesError&&<p role="alert">{notesError}</p>}
        <div className="player-notes"><h4>Ghi chú gần đây</h4>
          {notes.length ? <ol>{notes.map((item) => <li key={item.id} data-note-id={item.id}>
            <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString('vi-VN')}</time>
            {item.edited_at && <small> · Đã sửa</small>}
            {editingNoteId === item.id && room.status === 'playing' ? <form className="stack-form inline-edit-form"
              onSubmit={(event) => { event.preventDefault(); void changeNote(item, 'edit') }}>
              <label htmlFor={`edit-note-${item.id}`}>Sửa ghi chú</label>
              <textarea id={`edit-note-${item.id}`} maxLength={2000} value={editNoteText}
                onChange={(event) => setEditNoteText(event.target.value)} />
              <div className="inline-actions"><button disabled={busy || !editNoteText.trim() || editNoteText.trim() === item.text}>Lưu</button>
                <button type="button" className="button-secondary" onClick={() => setEditingNoteId(null)}>Hủy</button></div>
            </form> : <p>{item.text}</p>}
            {room.status === 'playing' && editingNoteId !== item.id && <div className="inline-actions">
              <button type="button" className="button-secondary" disabled={busy}
                onClick={() => { setEditingNoteId(item.id); setEditNoteText(item.text) }}>Sửa</button>
              <button type="button" className="button-secondary" disabled={busy}
                onClick={() => void changeNote(item, 'delete')}>Xóa</button>
            </div>}
          </li>)}</ol> : <p>Chưa có ghi chú.</p>}
        </div>
          </>}
          {modalTab==='identity'&&<PlayerIdentityControls key={`${selected.user_id}:${selected.role.id}:${selected.role.faction_label}:${selected.role.team_chat_label??''}`} room={room} player={selected} roles={roles} onChanged={refresh} onConfirm={confirmTarget}/>}
          {modalTab==='publication'&&<>{room.status==='playing'&&selected.is_alive!==selected.public_is_alive?<>
          {selected.is_alive !== selected.public_is_alive && <form className="stack-form player-action-block announce-form" onSubmit={(event) => void announce(event)}>
            <h4>Công bố trạng thái {selected.is_alive ? 'hồi sinh' : 'người chết'}</h4>
            <p>Người chơi khác vẫn thấy trạng thái cũ. Giữ kín hoặc bỏ qua không đăng thẻ và không đổi danh sách công khai; quản trò có thể công bố sau bằng lệnh riêng.</p>
            <p>Hiện tại: {selected.publication_disposition === 'held' ? 'đang giữ kín'
              : selected.publication_disposition === 'skipped' ? 'đã bỏ qua thông báo'
                : selected.publication_disposition === 'scheduled' ? 'đã hẹn chuyển pha' : 'chờ quyết định'}</p>
            {selectedSchedule && <p className="scheduled-inline">Sẽ công bố khi sang {selectedSchedule.target_phase_type === 'day' ? 'Ngày' : 'Đêm'} {selectedSchedule.target_round_number}. Bạn có thể hủy lịch ở tab Thông báo.</p>}
            <label htmlFor="publication-reason">Lý do xử lý thông báo (chỉ cần khi giữ kín/bỏ qua)</label>
            <textarea id="publication-reason" value={publicationReason} maxLength={1000}
              onChange={(event) => setPublicationReason(event.target.value)} />
            <label htmlFor="public-cause">Nội dung đăng kèm (tùy chọn)</label>
            <input id="public-cause" value={publicCause} maxLength={2000}
              onChange={(event) => setPublicCause(event.target.value)} />
            <label className="consent"><input type="checkbox" checked={revealRole}
              onChange={(event) => setRevealRole(event.target.checked)} />
              <span>Công bố role của người này</span></label>
            <label htmlFor="publication-timing">Thời điểm công bố</label>
            <select id="publication-timing" value={publishTiming}
              onChange={(event) => setPublishTiming(event.target.value as 'immediate' | 'next_phase')}>
              <option value="immediate">Đăng ngay</option>
              <option value="next_phase" disabled={Boolean(selectedSchedule)}>Khi chuyển ngày/đêm tiếp theo</option>
            </select>
            <div className="game-control-actions">
              <button type="button" className="button-secondary" disabled={busy || !publicationReason.trim() || selected.publication_disposition === 'held'}
                onClick={() => void decidePublication('hold')}>Giữ kín</button>
              <button type="button" className="button-secondary" disabled={busy || !publicationReason.trim() || selected.publication_disposition === 'skipped'}
                onClick={() => void decidePublication('skip')}>Bỏ qua thông báo</button>
              <button type="submit" disabled={busy || (publishTiming === 'next_phase' && Boolean(selectedSchedule))}>
                {publishTiming === 'next_phase' ? 'Hẹn thông báo' : 'Công bố cho toàn phòng'}</button>
            </div>
          </form>}
          </>:room.status==='finished'?<p>Ván đã kết thúc; phần công bố chỉ đọc.</p>:<p>Trạng thái thật và trạng thái công khai đang giống nhau.</p>}</>}
          {error&&<p className="form-message" role="alert">{error}</p>}
        </>:boardError?<div role="alert"><p>{boardError}</p><button type="button" onClick={()=>void refresh()}>Tải lại người chơi</button></div>:players===null?<p role="status">Đang tải thông tin người chơi…</p>:<p>Người chơi không còn trong phòng.</p>}
      </div>
      <footer><button type="button" disabled={busy||!member||!!room.next_room_id} onClick={()=>{if(member){onClose();onKick(member)}}}>Kick…</button><button type="button" disabled={busy||!selected} onClick={openChat}>Tin riêng</button><button type="button" disabled={busy} onClick={close}>Đóng</button></footer>
    </dialog>
    {confirmationDialog}
  </>
}
