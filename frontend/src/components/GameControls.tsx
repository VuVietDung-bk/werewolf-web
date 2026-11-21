import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type Room, type ScheduledAnnouncement, type VoteRound } from '../api'
import { useRequestIds } from '../useRequestIds'
import { useConfirmation } from '../useConfirmation'
import ManagementDialog from './management/ManagementDialog'
import type { ConfirmationDetails } from './ConfirmationDialog'

type Props = { room: Room; onRoomChanged: () => Promise<void> }

export default function GameControls({ room, onRoomChanged }: Props) {
  const [form,setForm]=useState<'pause'|'finish'|null>(null)
  const formDialog=useRef<HTMLDialogElement>(null),mounted=useRef(false)
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false}},[])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [pauseReason, setPauseReason] = useState('')
  const [resultLabel, setResultLabel] = useState('')
  const [resultReason, setResultReason] = useState('')
  const [openVoteDay, setOpenVoteDay] = useState<number | null>(null)
  const [voteWarning, setVoteWarning] = useState('')
  const requestIdFor = useRequestIds()
  const { ask, confirmationDialog } = useConfirmation()
  const phase = `${room.phase_type === 'night' ? 'Đêm' : 'Ngày'} ${room.round_number}`

  useEffect(() => {
    if (!room.is_host || room.status !== 'playing') return
    let active = true
    void api<VoteRound | null>(`/api/rooms/${room.id}/votes/latest`).then((latest) => {
      if (active) setOpenVoteDay(latest?.status === 'open' ? latest.day_number : null)
    }).catch(() => {})
    return () => { active = false }
  }, [room.id, room.version, room.status, room.is_host])

  async function voteClosedForTransition(): Promise<boolean> {
    try {
      const latest = await api<VoteRound | null>(`/api/rooms/${room.id}/votes/latest`)
      if (latest?.status === 'open') {
        setOpenVoteDay(latest.day_number)
        setVoteWarning('')
        return false
      }
      setOpenVoteDay(null)
      setVoteWarning('')
      return true
    } catch (cause) {
      setVoteWarning(cause instanceof Error ? cause.message : 'Không kiểm tra được vòng vote. Thử lại trước khi chuyển pha.')
      return false
    }
  }

  async function command(path: string, body?: object): Promise<boolean> {
    setBusy(true)
    setError('')
    const request = requestIdFor({ room_id: room.id, path, body: body ?? {} })
    try {
      await api<Room>(`/api/rooms/${room.id}/game/${path}`, {
        method: 'POST', body: jsonBody({ ...body, client_request_id: request.id }),
      })
      request.acknowledge()
      try {
        await onRoomChanged()
      } catch {
        setError('Lệnh đã được ghi nhưng chưa tải lại được phòng. Tải lại trang để xem trạng thái mới.')
      }
      return true
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Không thực hiện được lệnh.')
      await onRoomChanged().catch(() => {})
      return false
    } finally { setBusy(false) }
  }

  async function confirmControls(details:ConfirmationDetails){
    const reopen=!!formDialog.current?.open
    if(reopen)formDialog.current?.close()
    const ok=await ask(details)
    if(!mounted.current)return false
    if(reopen)formDialog.current?.showModal()
    return ok
  }

  async function pause(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !pauseReason.trim()) return
    const reason = pauseReason.trim()
    if (!await confirmControls({ title: 'Tạm dừng trận', phase, subject: room.name,
      audience: 'Toàn bộ thành viên phòng', publicText: `Trận tạm dừng ở ${phase}.`,
      note: `Lý do quản trò lưu: ${reason}`, confirmLabel: 'Tạm dừng' })) return
    const ok = await command('pause', { reason })
    if (ok) {setPauseReason('');setForm(null)}
  }

  async function finish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !resultLabel.trim() || !resultReason.trim()) return
    if (!await voteClosedForTransition()) return
    const label = resultLabel.trim()
    const reason = resultReason.trim()
    if (!await confirmControls({ title: 'Kết thúc trận', phase, subject: room.name,
      audience: 'Toàn bộ thành viên phòng', publicText: `${label}\n${reason}`,
      note: 'Sau khi kết thúc, quản trò không thể tiếp tục xử lý trận. Thông báo còn hẹn đến lần chuyển pha sau sẽ bị hủy.',
      confirmLabel: 'Kết thúc và công bố' })) return
    if(await command('finish', { result_label: label, result_reason: reason }))setForm(null)
  }

  if (!room.is_host || room.status !== 'playing') return null
  const next = room.phase_type === 'day' ? `Đêm ${room.round_number + 1}` : `Ngày ${room.round_number}`
  async function advance() {
    if (busy) return
    if (!await voteClosedForTransition()) return
    let scheduled: ScheduledAnnouncement[]
    try {
      scheduled = await api<ScheduledAnnouncement[]>(`/api/rooms/${room.id}/game/events/scheduled`)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Không tải được thông báo đã hẹn. Thử lại trước khi chuyển pha.')
      return
    }
    if (!await confirmControls({ title: 'Chuyển pha', phase, subject: room.name,
      audience: 'Toàn bộ thành viên phòng', publicText: `Pha hiện tại kết thúc. Trận chuyển sang ${next}.`,
      note: scheduled.length
        ? `${scheduled.length} thông báo đã hẹn sẽ được đăng ngay khi chuyển sang ${next}: ${scheduled.slice(0, 5).map((item) => item.text.slice(0, 80)).join('; ')}${scheduled.length > 5 ? '; …' : ''}`
        : 'Không có thông báo hẹn giờ đang chờ.',
      confirmLabel: `Chuyển sang ${next}` })) return
    await command('advance', {
      expected_phase_type: room.phase_type, expected_round_number: room.round_number,
    })
  }
  async function resume() {
    if (busy) return
    if (!await confirmControls({ title: 'Tiếp tục trận', phase, subject: room.name,
      audience: 'Toàn bộ thành viên phòng', publicText: `Trận tiếp tục ở ${phase}.`,
      confirmLabel: 'Tiếp tục trận' })) return
    await command('resume')
  }
  return <section className="game-controls" aria-labelledby="game-controls-title">
    <h3 id="game-controls-title">Điều khiển quản trò</h3>
    <p>Quản trò quyết định khi nào chuyển pha và kết quả trận. Mọi thay đổi được ghi vào nhật ký.</p>
    <div className="game-control-actions">
      <button type="button" disabled={busy || room.is_paused} onClick={() => void advance()}>Chuyển sang {next}</button>
      {room.is_paused && <button type="button" className="button-secondary" disabled={busy}
        onClick={() => void resume()}>Tiếp tục trận</button>}
    </div>
    {openVoteDay !== null && <p className="game-paused" role="status">Vòng vote Ngày {openVoteDay} còn mở. <a href="#vote">Đến tab Vote để đóng vòng</a> trước khi chuyển pha hoặc kết thúc trận.</p>}
    {voteWarning && <p className="form-message" role="alert">{voteWarning}</p>}
    <div className="game-control-actions">{!room.is_paused&&<button type="button" className="button-secondary" disabled={busy} onClick={()=>setForm('pause')}>Tạm dừng…</button>}<button type="button" className="button-secondary" disabled={busy} onClick={()=>setForm('finish')}>Kết thúc trận…</button></div>
    {form&&<ManagementDialog title={form==='pause'?'Tạm dừng trận':'Kết thúc trận'} id="game-command-title" busy={busy} dialogRef={formDialog} onClose={()=>setForm(null)}>
      <form onSubmit={event=>void (form==='pause'?pause(event):finish(event))}><div className="management-dialog-body stack-form">
        <p>{phase} · {room.name}</p>
        {form==='pause'?<><label htmlFor="pause-reason">Lý do tạm dừng</label><input id="pause-reason" value={pauseReason} maxLength={1000} required disabled={busy} onChange={event=>setPauseReason(event.target.value)}/></>:<>
          <label htmlFor="result-label">Bên thắng hoặc kết quả</label><input id="result-label" value={resultLabel} maxLength={120} required disabled={busy} onChange={event=>setResultLabel(event.target.value)} placeholder="Ví dụ: Phe Làng thắng"/>
          <label htmlFor="result-reason">Giải thích kết quả</label><textarea id="result-reason" value={resultReason} maxLength={2000} required disabled={busy} onChange={event=>setResultReason(event.target.value)}/>
        </>}
        {openVoteDay!==null&&<p role="status">Vòng vote Ngày {openVoteDay} còn mở. <a href="#chat/vote">Đến Vote để đóng vòng</a>.</p>}{voteWarning&&<p role="alert">{voteWarning}</p>}{error&&<p role="alert">{error}</p>}
      </div><footer><button type="button" disabled={busy} onClick={()=>setForm(null)}>Hủy</button><button disabled={busy||(form==='pause'?!pauseReason.trim():!resultLabel.trim()||!resultReason.trim())}>{form==='pause'?'Tạm dừng':'Kết thúc và công bố'}</button></footer></form>
    </ManagementDialog>}
    {error && <p className="form-message" role="alert">{error}</p>}
    {confirmationDialog}
  </section>
}
