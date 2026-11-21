import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type Identity, type Room, type RoomMember, type RoomSummary } from './api'
import PixelAsset from './components/PixelAsset'
import DemoSwitcher from './components/DemoSwitcher'
import { useRequestIds } from './useRequestIds'
import { useConfirmation } from './useConfirmation'
import { canLeaveRoom, groupRoomSeries, latestAccessibleSuccessor } from './roomSeries'
import GameResult from './components/management/GameResult'
import RoundHistoryPicker from './components/management/RoundHistoryPicker'
import RoomHelp from './components/management/RoomHelp'
import RoomLayout from './components/RoomLayout'
import SettingsHub, { RoomSettingsButton } from './components/management/SettingsHub'
import { clearChatSession } from './components/chat/state'
import { normalizeRoute, readRoomRoute, routeHash, type RoomRoute, type View } from './roomNavigation'

const RolePanel = lazy(() => import('./components/RolePanel'))
const GameControls = lazy(() => import('./components/GameControls'))
const VotePanel = lazy(() => import('./components/VotePanel'))
const HostPlayerBoard = lazy(() => import('./components/HostPlayerBoard'))
const DeathNotices = lazy(() => import('./components/DeathNotices'))
const ChatPanel = lazy(() => import('./components/ChatPanel'))
const RoleRequestsPanel = lazy(() => import('./components/RoleRequestsPanel'))
const TranscriptPanel = lazy(() => import('./components/TranscriptPanel'))

type ApiStatus = 'loading' | 'online' | 'offline'
const ROOM_KEY = 'ma-soi-active-room'
const showAssetDemo = new URLSearchParams(window.location.search).has('asset-demo')
const roomDefaultView = (_room: RoomSummary): View => 'chat'
const roomStageLabels: Record<string, string> = {
  open: 'Sảnh chờ', closed: 'Đã đóng đăng ký', drafting: 'Đang chọn role',
  assigned: 'Đã phát role', playing: 'Đang chơi', finished: 'Đã kết thúc',
}
const roomStageLabel = (status: string): string => roomStageLabels[status] ?? status

export default function App() {
  const requestIdFor = useRequestIds()
  const { ask, confirmationDialog } = useConfirmation()
  const [apiStatus, setApiStatus] = useState<ApiStatus>('loading')
  const [identity, setIdentity] = useState<Identity | null>(null)
  const [rooms, setRooms] = useState<RoomSummary[]>([])
  const [room, setRoom] = useState<Room | null>(null)
  const [guestName, setGuestName] = useState('')
  const [newRoomName, setNewRoomName] = useState('')
  const [newRoomSeats, setNewRoomSeats] = useState(12)
  const [joinCode, setJoinCode] = useState('')
  const [consented, setConsented] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [kickTarget, setKickTarget] = useState<RoomMember | null>(null)
  const [kickReason, setKickReason] = useState('')
  const [route, setRoute] = useState<RoomRoute>(readRoomRoute)
  const view = route.view
  const inRoom = Boolean(room && view !== 'home')
  const [ready, setReady] = useState(false)
  const kickDialogRef = useRef<HTMLDialogElement>(null)
  const refreshRoomRef = useRef<() => void>(() => {})

  function navigate(next: View, replace = false, selection?: RoomRoute['selection']) {
    const value = room ? normalizeRoute({ view: next, selection }, room) : { view: next, selection }
    const hash = routeHash(value)
    if (replace) window.history.replaceState(null, '', hash)
    else if (window.location.hash !== hash) window.location.hash = hash
    setRoute(value)
  }

  async function loadRooms(preferredId?: string): Promise<Room | null> {
    const list = await api<RoomSummary[]>('/api/rooms/mine')
    setRooms(list)
    const remembered = preferredId ?? localStorage.getItem(ROOM_KEY)
    const selected = list.find((item) => item.id === remembered) ?? (preferredId ? undefined : list[0])
    if(preferredId&&!selected)throw new Error('Bạn không còn quyền vào ván này. Hãy chọn một ván trong danh sách hiện tại.')
    if (!selected) {
      setRoom(null)
      localStorage.removeItem(ROOM_KEY)
      return null
    }
    const detail = await api<Room>(`/api/rooms/${selected.id}`)
    setRoom(detail)
    localStorage.setItem(ROOM_KEY, selected.id)
    return detail
  }

  useEffect(() => {
    const syncView = () => setRoute(readRoomRoute())
    window.addEventListener('hashchange', syncView)
    return () => window.removeEventListener('hashchange', syncView)
  }, [])

  useEffect(() => {
    let alive = true
    async function restore() {
      try {
        const response = await fetch('/api/health/live')
        if (alive) setApiStatus(response.ok ? 'online' : 'offline')
      } catch {
        if (alive) setApiStatus('offline')
      }
      let user: Identity
      try { user = await api<Identity>('/api/auth/me') }
      catch { if (alive) setReady(true); return } // A missing or expired cookie is normal before guest login.
      if (!alive) return
      setIdentity(user)
      try { await loadRooms() }
      catch (error) {
        if (alive) setMessage(error instanceof Error ? error.message : 'Không tải được danh sách phòng.')
      }
      if (alive) setReady(true)
    }
    void restore()
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (!ready || view === 'home') return
    if (!room) { navigate('home', true); return }
    const normalized = normalizeRoute(route, room)
    const hash = routeHash(normalized)
    if (window.location.hash !== hash) window.history.replaceState(null, '', hash)
    if (routeHash(route) !== hash) setRoute(normalized)
  }, [ready, room?.id, room?.status, room?.is_host, route])

  useEffect(() => {
    document.body.classList.toggle('in-room', inRoom)
    return () => document.body.classList.remove('in-room')
  }, [inRoom])

  useEffect(() => {
    if (!room) return
    const roomId = room.id
    let active = true
    const refresh = () => {
      void api<Room>(`/api/rooms/${roomId}`).then((latest) => {
        if (!active) return
        if(latest.status==='cancelled'){
          clearChatSession();setRoom(null);setRooms(current=>current.filter(item=>item.id!==roomId))
          localStorage.removeItem(ROOM_KEY);setMessage('Quản trò đã đóng sảnh này. Bạn có thể vào phòng khác.');navigate('home');return
        }
        setRoom((current) => current?.id === roomId && latest.version > current.version ? latest : current)
        setRooms((current) => current.map((item) => item.id === roomId && latest.version > (room?.version ?? 0)
          ? { ...item, name: latest.name, status: latest.status, phase_type: latest.phase_type,
            round_number: latest.round_number, is_paused: latest.is_paused,
            result_label: latest.result_label, result_reason: latest.result_reason,
            ended_at: latest.ended_at, next_room_id: latest.next_room_id } : item))
      }).catch(() => {
        if (!active) return
        void api<RoomSummary[]>('/api/rooms/mine').then((list) => {
          if (!active || list.some((item) => item.id === roomId)) return
          clearChatSession()
          setRooms(list)
          setRoom(null)
          localStorage.removeItem(ROOM_KEY)
          setMessage('Bạn không còn ở phòng này. Quản trò có thể đã loại bạn khỏi phòng.')
          navigate('home')
        }).catch(() => {})
      })
    }
    const refreshWhenVisible = () => { if (!document.hidden) refresh() }
    refreshRoomRef.current = refresh
    const timer = window.setInterval(refresh, 8000)
    window.addEventListener('focus', refreshWhenVisible)
    document.addEventListener('visibilitychange', refreshWhenVisible)
    return () => {
      active = false
      window.clearInterval(timer)
      window.removeEventListener('focus', refreshWhenVisible)
      document.removeEventListener('visibilitychange', refreshWhenVisible)
      refreshRoomRef.current = () => {}
    }
  }, [room?.id, room?.version])

  useEffect(() => {
    if (room?.status!=='finished') return
    let active=true
    const refresh=()=>void api<RoomSummary[]>('/api/rooms/mine').then(list=>{if(active)setRooms(list)}).catch(()=>{})
    const visible=()=>{if(!document.hidden)refresh()}
    refresh();const timer=window.setInterval(visible,6000)
    window.addEventListener('focus',visible)
    return()=>{active=false;window.clearInterval(timer);window.removeEventListener('focus',visible)}
  }, [room?.id,room?.status,room?.next_room_id])

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setMessage('')
    try { await action() }
    catch (error) { setMessage(error instanceof Error ? error.message : 'Có lỗi kết nối.') }
    finally { setBusy(false) }
  }

  function enter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => {
      const user = await api<Identity>('/api/auth/guest', {
        method: 'POST', body: jsonBody({ display_name: guestName.trim() }),
      })
      setIdentity(user)
      await loadRooms()
    })
  }

  function leaveAccount() {
    void run(async () => {
      await api<void>('/api/auth/logout', { method: 'POST' })
      clearChatSession()
      setIdentity(null)
      setRooms([])
      setRoom(null)
      localStorage.removeItem(ROOM_KEY)
      navigate('home')
    })
  }

  function accessLost(code:number) {
    clearChatSession()
    setRoom(null)
    localStorage.removeItem(ROOM_KEY)
    if(code===4401){setIdentity(null);setRooms([]);setMessage('Phiên đăng nhập đã hết hạn. Vui lòng vào lại.')}
    else {
      setMessage('Bạn không còn quyền vào phòng này.')
      void api<RoomSummary[]>('/api/rooms/mine').then(setRooms).catch(()=>{})
    }
    navigate('home')
  }

  function createRoom(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => {
      const created = await api<Room>('/api/rooms', {
        method: 'POST', body: jsonBody({ name: newRoomName.trim(), seat_limit: newRoomSeats }),
      })
      setNewRoomName('')
      await loadRooms(created.id)
      navigate('chat')
    })
  }

  function joinRoom(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => {
      const joined = await api<Room>('/api/rooms/join', {
        method: 'POST', body: jsonBody({ code: joinCode.trim(), accept_postgame_transcript: consented }),
      })
      setJoinCode('')
      setConsented(false)
      await loadRooms(joined.id)
      navigate('chat')
    })
  }

  function leaveRoom() {
    if (!room) return
    void run(async () => {
      await api<void>(`/api/rooms/${room.id}/leave`, { method: 'POST' })
      await loadRooms()
      navigate('home')
    })
  }

  function openKick(member: RoomMember) {
    setKickReason('')
    setKickTarget(member)
    kickDialogRef.current?.showModal()
  }

  function submitKick(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!room || !kickTarget || busy || !kickReason.trim()) return
    const target = kickTarget
    const source = room
    const reason = kickReason.trim()
    kickDialogRef.current?.close()
    setKickTarget(null)
    void (async () => {
      if (!await ask({ title: 'Kick người chơi khỏi phòng',
        phase: source.status === 'playing' ? `${source.phase_type === 'night' ? 'Đêm' : 'Ngày'} ${source.round_number}` : 'Sảnh chờ',
        subject: `Ghế ${target.seat_number} · ${target.display_name}`,
        audience: 'Ghế trống ngay; toàn bộ sự kiện được ghi vào nhật ký',
        note: `Lý do: ${reason}. Người bị kick mất quyền vào phòng hiện tại ngay. Nếu trận đã kết thúc, họ vẫn có quyền xem nhật ký cũ.${source.status === 'open' ? ' Đăng ký đang mở nên họ có thể vào lại bằng mã mời.' : ''}`,
        confirmLabel: 'Xác nhận kick' })) return
      void run(async () => {
        const request = requestIdFor({ room_id: source.id, action: 'kick',
          player_id: target.user_id, reason })
        await api<Room>(`/api/rooms/${source.id}/players/${target.user_id}/kick`, {
          method: 'POST', body: jsonBody({ reason, client_request_id: request.id }),
        })
        request.acknowledge()
        await loadRooms(source.id)
      })
    })()
  }

  async function openNextGame() {
    if (!room || busy) return
    const previous = room
    if (!await ask({ title: 'Bắt đầu ván mới', phase: 'Sau trận',
      subject: previous.name, audience: 'Những người chơi còn ở sảnh',
      publicText: 'Ván cũ và nhật ký vẫn xem được trong Lịch sử. Ván mới dùng lại mã mời, bộ role và các ghế còn tham gia; role sẽ được phát lại.',
      confirmLabel: 'Bắt đầu ván mới' })) return
    void run(async () => {
      const next = await api<Room>(`/api/rooms/${previous.id}/game/next`, { method: 'POST' })
      await loadRooms(next.id)
      navigate('chat')
    })
  }

  async function cancelLobby() {
    if (!room || busy) return
    const target = room
    if (!await ask({ title: 'Đóng sảnh', phase: 'Trước trận', subject: target.name,
      audience: 'Toàn bộ thành viên phòng',
      publicText: 'Sảnh này sẽ đóng và mã mời hết hiệu lực. Bạn có thể tạo sảnh khác.',
      confirmLabel: 'Đóng sảnh' })) return
    void run(async () => {
      await api<void>(`/api/rooms/${target.id}/cancel`, { method: 'POST' })
      await loadRooms()
      navigate('home')
    })
  }

  function enterNextRoom() {
    if (!room?.next_room_id) return
    const source = room
    void run(async () => {
      const list = await api<RoomSummary[]>('/api/rooms/mine')
      setRooms(list)
      const latest = latestAccessibleSuccessor(source, list)
      if (!latest) throw new Error('Bạn không còn quyền vào ván mới.')
      await loadRooms(latest.id)
      navigate(roomDefaultView(latest))
    })
  }

  function leaveNextRoom() {
    if (!room) return
    const source=room
    void run(async () => {
      const list=await api<RoomSummary[]>('/api/rooms/mine')
      setRooms(list)
      const latest=latestAccessibleSuccessor(source,list)
      if(!latest||latest.status==='finished'||!canLeaveRoom(latest.status))throw new Error('Ván hiện tại không còn là sảnh có thể tự rời. Hãy kiểm tra lại hoặc liên hệ quản trò.')
      await api<void>(`/api/rooms/${latest.id}/leave`, { method: 'POST' })
      await loadRooms(source.id)
      navigate('home')
    })
  }

  function refreshRoom() {
    if (!room) return
    void run(async () => { await loadRooms(room.id) })
  }

  async function startGame() {
    if (!room || busy) return
    if (!await ask({
      title: 'Bắt đầu trận', phase: 'Trước Ngày 0', subject: room.name,
      audience: 'Toàn bộ thành viên phòng',
      publicText: 'Trận bắt đầu ở Ngày 0. Sảnh chờ đóng; mỗi người xem role được phát cho mình.',
      note: 'Kiểm tra danh sách người chơi và role đã phát trước khi bắt đầu.',
      confirmLabel: 'Bắt đầu Ngày 0',
    })) return
    void run(async () => {
      const request = requestIdFor({ room_id: room.id, action: 'start' })
      await api<Room>(`/api/rooms/${room.id}/game/start`, { method: 'POST',
        body: jsonBody({ client_request_id: request.id }) })
      request.acknowledge()
      await loadRooms(room.id)
      navigate('game')
    })
  }

  function selectRoom(id: string, preferredView?: View) {
    void run(async () => {
      const selected = await loadRooms(id)
      if (selected) navigate(preferredView ?? roomDefaultView(selected))
    })
  }

  const seats = room ? Array.from({ length: room.seat_limit }, (_, index) => {
    const number = index + 1
    return { number, member: room.members.find((item) => item.seat_number === number) }
  }) : []
  const activeRoom = rooms.find((item) => !['finished', 'cancelled'].includes(item.status))
  const roomGroups = groupRoomSeries(rooms)
  const latestNextRoom = room ? latestAccessibleSuccessor(room, rooms) : null
  return <main className={inRoom ? 'shell shell-room' : 'shell'}>
    {!inRoom && <header className="masthead">
      <span className="brand">MA SÓI · HỒ SƠ LÀNG</span>
      <span className="edition">Bản thử nghiệm · Ma Sói do quản trò điều hành</span>
    </header>}
    {!inRoom && <DemoSwitcher identity={identity} />}

    {view === 'home' && <>
    <section className="hero" aria-labelledby="page-title">
      <div className="hero-copy">
        <span className="eyebrow">MỘT VÁN CHƠI DO QUẢN TRÒ DẪN DẮT</span>
        <h1 id="page-title">Câu chuyện của ngôi làng bắt đầu ở đây.</h1>
        <p>Tạo sảnh, mời người chơi và chuẩn bị cho đêm đầu tiên.</p>
        <div className="status" role="status">
          <span className={`status-dot ${apiStatus}`} aria-hidden="true" />
          API: {apiStatus === 'loading' ? 'đang kiểm tra' : apiStatus === 'online' ? 'đang hoạt động' : 'chưa kết nối'}
        </div>
      </div>
    </section>

    <section className="identity-panel" aria-labelledby="identity-title">
      <div>
        <span className="eyebrow">DANH TÍNH</span>
        <h2 id="identity-title">{identity ? `Chào ${identity.display_name}` : 'Vào làng bằng phiên khách'}</h2>
        <p>{identity ? 'Phiên của bạn được khôi phục khi tải lại trang.' : 'Nhập tên hiển thị để tạo phòng hoặc nhận lời mời.'}</p>
      </div>
      {identity ? <button type="button" className="button-secondary" onClick={leaveAccount} disabled={busy}>Đăng xuất</button> :
        <form onSubmit={enter} className="stack-form">
          <label htmlFor="guest-name">Tên hiển thị</label>
          <input id="guest-name" value={guestName} maxLength={80} required onChange={(event) => setGuestName(event.target.value)} />
          <button disabled={busy || !guestName.trim()}>Tiếp tục</button>
        </form>}
    </section>

    {identity && <>
      {activeRoom && <p className="form-message">Bạn đang ở phòng “{activeRoom.name}”. Hãy rời phòng hoặc kết thúc trận trước khi tạo/vào phòng khác.</p>}
      <section className="room-actions" aria-label="Tạo hoặc vào phòng">
        <form className="panel stack-form" onSubmit={createRoom}>
          <span className="eyebrow">QUẢN TRÒ</span><h2>Tạo phòng</h2>
          <label htmlFor="room-name">Tên phòng</label>
          <input id="room-name" value={newRoomName} maxLength={120} required
            onChange={(event) => setNewRoomName(event.target.value)} placeholder="Ví dụ: Thôn Sương" />
          <label htmlFor="room-seats">Số ghế người chơi</label>
          <input id="room-seats" type="number" min={2} max={30} value={newRoomSeats}
            onChange={(event) => setNewRoomSeats(Number(event.target.value))} />
          <button disabled={busy || Boolean(activeRoom) || !newRoomName.trim()}>Tạo sảnh</button>
        </form>
        <form className="panel stack-form" onSubmit={joinRoom}>
          <span className="eyebrow">NGƯỜI CHƠI</span><h2>Vào phòng</h2>
          <label htmlFor="join-code">Mã mời</label>
          <input id="join-code" value={joinCode} minLength={8} maxLength={16} required
            onChange={(event) => setJoinCode(event.target.value.toUpperCase())} placeholder="12 ký tự" />
          <label className="consent"><input type="checkbox" checked={consented}
            onChange={(event) => setConsented(event.target.checked)} />
            <span>Tôi đồng ý rằng sau trận, người từng tham gia phòng được xem toàn bộ chat đội, chat với quản trò, yêu cầu role, ghi chú và quyết định của quản trò. Phòng và nhật ký trên web đủ hạn xóa sau 90 ngày; bản sao DB được giữ tối đa 7 ngày từ lúc sao lưu. Hãy xuất nhật ký trước hạn.</span>
          </label>
          <button disabled={busy || Boolean(activeRoom) || !consented || joinCode.trim().length < 8}>Vào sảnh</button>
        </form>
      </section>

      {rooms.length > 0 && <nav className="room-switcher" aria-label="Phòng của tôi">
        <span>Phòng của tôi</span>
        {roomGroups.map((group) => <div className="room-series" key={group.latest.id}>
          <button type="button" disabled={busy}
            className={room?.id === group.latest.id ? 'room-tab active' : 'room-tab'}
            onClick={() => selectRoom(group.latest.id)}>
            <strong>{group.latest.name}</strong>
            <small>{group.history.length ? `Ván ${group.history.length + 1} · ` : ''}{roomStageLabel(group.latest.status)}</small>
          </button>
          {group.history.length > 0 && <details className="room-history"
            open={group.history.some((item) => item.id === room?.id) || undefined}>
            <summary>Lịch sử ({group.history.length})</summary>
            <div className="room-history-list">{group.history.map((item, index) =>
              <button key={item.id} type="button" disabled={busy}
                className={room?.id === item.id ? 'room-tab active' : 'room-tab'}
                onClick={() => selectRoom(item.id, 'transcript')}>
                <strong>Ván {index + 1}</strong><small>{roomStageLabel(item.status)} · Xem nhật ký</small>
              </button>)}</div>
          </details>}
        </div>)}
      </nav>}

    </>}
    </>}

    {room && identity && view !== 'home' && <RoomLayout key={`${room.id}:${identity.id}`} room={room} userId={identity.id} route={route}
      onNavigate={(next, selection) => navigate(next, false, selection)} onRefresh={refreshRoom} onKick={openKick} onAccessLost={accessLost} onRealtimeRefresh={()=>refreshRoomRef.current()}>
      <Suspense fallback={<div className="room-skeleton" role="status" aria-label="Đang tải màn hình"><span /><span /><span /></div>}>
      {view === 'lobby' && room.status === 'finished' && <p><button type="button" onClick={() => navigate('game')}>Kết quả, rời phòng hoặc mở ván mới</button></p>}
      {view === 'settings' && room.is_host && <SettingsHub room={room}/>}
      {view === 'help' && <RoomHelp room={room} onNavigate={navigate}/>}
      {['game','transcript'].includes(view)&&room.status==='finished'&&<RoundHistoryPicker room={room} rooms={rooms} busy={busy} onSelect={selectRoom}/>}
      {(view === 'lobby'||view==='members') && <section className="lobby" aria-labelledby="lobby-title">
        <h2 id="lobby-title">{view==='members'?'Thành viên':'Thông tin phòng'}</h2>
        <div className="invite-line"><span>{room.status==='finished'?'Mã ván':'Mã mời'}</span><strong>{room.code}</strong>
          <span>{room.status==='finished'?'Ván đã kết thúc. Dùng mã mời của ván hiện tại để vào sảnh mới.':'Chia sẻ mã này cho người chơi. Quản trò không chiếm ghế.'}</span></div>
        {view==='lobby'&&<><p>{room.members.length}/{room.seat_limit} ghế có người · {room.status==='open'?'Đang nhận người chơi':room.status==='closed'?'Đã đóng đăng ký':room.status==='playing'?'Ván đang diễn ra':room.status==='finished'?'Ván đã kết thúc':'Đang chuẩn bị role'}</p><div className="room-tool-buttons"><button type="button" onClick={()=>navigate(room.is_host&&room.status==='playing'?'control':room.is_host&&room.status!=='finished'?'members':'chat')}>{room.is_host&&room.status!=='finished'?'Danh sách thành viên':'Mở Chat và danh sách người chơi'}</button>{room.is_host&&['open','closed'].includes(room.status)&&<RoomSettingsButton/>}</div></>}
        {view==='members'&&<ol className="seat-grid" aria-label="Danh sách ghế">
          {seats.map(({ number, member }) => <li key={number} className={member ? 'seat occupied' : 'seat empty'}>
            <span className="seat-avatar" aria-hidden="true">{member ? '◆' : '·'}</span>
            <span className="seat-text"><small>GHẾ {number.toString().padStart(2, '0')}</small>
              <strong>{member?.display_name ?? 'Đang chờ'}</strong></span>
            {room.is_host && member && ['open', 'closed', 'drafting', 'assigned'].includes(room.status) &&
              <button type="button" className="button-secondary seat-kick" disabled={busy}
                onClick={() => openKick(member)}>Kick</button>}
          </li>)}
        </ol>}
        {room.is_host && room.status === 'assigned' && <div className="start-game-box">
          <p>Mọi người đã có role.</p>
          <button type="button" onClick={() => navigate('assignment')}>Xem phân role và bắt đầu</button>
        </div>}
        {room.is_host && ['open', 'closed'].includes(room.status) ? <button type="button" className="button-secondary" onClick={() => void cancelLobby()} disabled={busy}>Đóng sảnh</button> : room.is_host && ['drafting', 'assigned'].includes(room.status) ?
          <button type="button" className="button-secondary leave-room" onClick={() => void cancelLobby()} disabled={busy}>Đóng sảnh</button>
          : !room.is_host && ['open', 'closed'].includes(room.status) ? <button type="button" className="button-secondary leave-room" onClick={leaveRoom} disabled={busy}>Rời phòng</button> : null}
        {!room.is_host&&!['open','closed','finished'].includes(room.status)&&<p>Không thể tự rời khi đã bắt đầu chuẩn bị role hoặc đang chơi. Liên hệ quản trò nếu cần rời phòng.</p>}
      </section>}
      {view === 'assignment' && room.is_host && room.status === 'assigned' && <div className="start-game-box">
        <p>Mọi người đã có role. Kiểm tra phân role rồi bắt đầu ngày 0.</p>
        <button type="button" disabled={busy} onClick={() => void startGame()}>Bắt đầu ngày 0</button>
      </div>}
      {(['catalog', 'manage', 'distribution', 'assignment'] as View[]).includes(view) &&
        <RolePanel key={room.id} view={view as 'catalog' | 'manage' | 'distribution' | 'assignment'} room={room} userId={identity.id}
          onNavigate={(next, selection) => navigate(next, false, selection)}
          onRoomChanged={async () => { await loadRooms(room.id) }} />}
      {view === 'game' && (room.status==='finished'?<GameResult room={room} userId={identity.id} successor={latestNextRoom} activeRoom={activeRoom} busy={busy}
        onNavigate={navigate} onNext={()=>void openNextGame()} onEnter={enterNextRoom} onLeave={leaveRoom} onLeaveNext={leaveNextRoom} onRefresh={refreshRoom}/>
        :room.is_host&&room.status==='playing'&&<section className="game-screen" aria-labelledby="game-title"><h2 id="game-title">Điều hành trận</h2>
          <p>{room.phase_type==='night'?'Đêm':'Ngày'} {room.round_number}{room.is_paused?' · Trận đang tạm dừng.':''}</p>
          <GameControls room={room} onRoomChanged={async()=>{await loadRooms(room.id)}}/>
          <button type="button" onClick={()=>navigate('control')}>Mở bảng người chơi</button>
        </section>)}
      {view === 'vote' && (['playing', 'finished'].includes(room.status) && identity ? <VotePanel key={`${room.id}:${identity.id}`} room={room} userId={identity.id} onRoomChanged={async () => { await loadRooms(room.id) }} /> : <p className="room-empty">Chưa có vòng vote. Quản trò có thể mở vote khi bắt đầu Ngày 0.</p>)}
      {view === 'chat' && identity && <ChatPanel key={`${room.id}:${identity.id}`} room={room} userId={identity.id} selection={route.selection ?? { channel: 'common' }} embedded />}
      {view === 'requests' && <RoleRequestsPanel key={room.id} room={room} />}
      {view === 'dead' && identity && <DeathNotices key={`${room.id}:${identity.id}`} room={room} userId={identity.id} onRoomChanged={async () => { await loadRooms(room.id) }}
        onOpenBoard={() => navigate('control')} />}
      {view === 'control' && room.is_host && <HostPlayerBoard key={room.id} room={room} />}
      {view === 'transcript' && room.status === 'finished' && <TranscriptPanel key={room.id} room={room} />}
      </Suspense>

    </RoomLayout>}

    {message && <p className="form-message global-message" role="alert">{message}</p>}
    {showAssetDemo && <details className="asset-demo" open><summary>Thử asset và ảnh dự phòng</summary>
      <div className="asset-grid">
        <article className="asset-card"><PixelAsset src="/assets/v1/seer-concept.webp" alt="Chân dung Tiên Tri" baseWidth={64} baseHeight={64} scale={3} />
          <h3>WebP · bản concept</h3><p>Khung 64 × 64, nhân 3 lần.</p></article>
        <article className="asset-card"><PixelAsset src="/assets/v1/missing-icon.webp" alt="Icon role mặc định" baseWidth={64} baseHeight={64} scale={3} />
          <h3>Ảnh thiếu</h3><p>Nhãn vẫn hiện khi file lỗi hoặc vắng mặt.</p></article>
      </div>
    </details>}
    {!inRoom && <p className="footnote">Ma Sói do quản trò điều hành.</p>}
    <dialog ref={kickDialogRef} className="confirmation-dialog" aria-labelledby="kick-title"
      onClose={() => setKickTarget(null)}>
      {kickTarget && <form onSubmit={submitKick}>
        <div className="confirmation-body">
          <span className="eyebrow">QUẢN LÝ THÀNH VIÊN</span>
          <h2 id="kick-title">Kick {kickTarget.display_name}</h2>
          <p>Ghế {kickTarget.seat_number} sẽ trống. Người này mất quyền vào phòng ngay; lý do được lưu trong nhật ký.</p>
          {room?.status === 'open' && <p>Đăng ký đang mở: người này vẫn có thể vào lại bằng mã mời. Đóng đăng ký nếu cần.</p>}
          <label>Lý do kick
            <textarea value={kickReason} maxLength={1000} required
              onChange={(event) => setKickReason(event.target.value)} />
          </label>
        </div>
        <div className="confirmation-actions">
          <button type="button" className="button-secondary" onClick={() => kickDialogRef.current?.close()}>Hủy</button>
          <button disabled={busy || !kickReason.trim()}>Tiếp tục</button>
        </div>
      </form>}
    </dialog>
    {confirmationDialog}
  </main>
}
