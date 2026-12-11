import { lazy, Suspense, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, jsonBody, type Identity, type Room, type RoomMember, type RoomSummary } from './api'
import PixelAsset from './components/PixelAsset'
import HomeLayout, { type HomeJoin, type HomeCreate } from './components/home/HomeLayout'
import {withGuestSessionLock} from './guestSession'
import { useRequestIds } from './useRequestIds'
import { useConfirmation } from './useConfirmation'
import { canLeaveRoom, latestAccessibleSuccessor } from './roomSeries'
import GameResult from './components/management/GameResult'
import RoundHistoryPicker from './components/management/RoundHistoryPicker'
import RoomHelp from './components/management/RoomHelp'
import RoomLayout from './components/RoomLayout'
import SettingsHub, { RoomSettingsButton } from './components/management/SettingsHub'
import { keepDialogFocus } from './components/chat/dialogFocus'
import {adoptAnonymousLibraryDrafts} from './components/chat/drafts'
import { clearChatSession } from './components/chat/state'
import { normalizeRoute, readRoomRoute, routeHash, type RoomRoute, type View } from './roomNavigation'

const LibraryWorkspace = lazy(() => import('./components/library/LibraryWorkspace'))
const RolePanel = lazy(() => import('./components/RolePanel'))
const GameControls = lazy(() => import('./components/GameControls'))
const VotePanel = lazy(() => import('./components/VotePanel'))
const HostPlayerBoard = lazy(() => import('./components/HostPlayerBoard'))
const DeathNotices = lazy(() => import('./components/DeathNotices'))
const ChatPanel = lazy(() => import('./components/ChatPanel'))
const RoleRequestsPanel = lazy(() => import('./components/RoleRequestsPanel'))
const TranscriptPanel = lazy(() => import('./components/TranscriptPanel'))

const ROOM_KEY = 'ma-soi-active-room'
const AUTH_CHANGE_KEY='ma-soi-auth-change'
const showAssetDemo = new URLSearchParams(window.location.search).has('asset-demo')
const roomDefaultView = (_room: RoomSummary): View => 'chat'

export default function App() {
  const requestIdFor = useRequestIds()
  const { ask, confirmationDialog } = useConfirmation()
  const [identity, setIdentity] = useState<Identity | null>(null)
  const homeScrollPositions = useMemo(() => new Map<string, number>(), [identity?.id])
  const [rooms, setRooms] = useState<RoomSummary[]>([])
  const [room, setRoom] = useState<Room | null>(null)
  const [homeError, setHomeError] = useState('')
  const [sessionExpired, setSessionExpired] = useState(false)
  const [restoreEpoch, setRestoreEpoch] = useState(0)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [kickTarget, setKickTarget] = useState<RoomMember | null>(null)
  const [kickReason, setKickReason] = useState('')
  const [route, setRoute] = useState<RoomRoute>(readRoomRoute)
  const view = route.view
  const inRoom = Boolean(room && !['home','library'].includes(view))
  const [ready, setReady] = useState(false)
  const kickDialogRef = useRef<HTMLDialogElement>(null)
  const refreshRoomRef = useRef<() => void>(() => {})
  const roomReadEpoch = useRef(0)
  const sessionReset=useRef(0),authEpoch=useRef(0),guestFlight=useRef<Promise<Identity>|null>(null)

  function navigate(next: View, replace = false, selection?: RoomRoute['selection'], targetRoom = room) {
    const value = targetRoom ? normalizeRoute({ view: next, selection }, targetRoom) : { view: next, selection }
    const hash = routeHash(value)
    if (replace) window.history.replaceState(null, '', hash)
    else if (window.location.hash !== hash) window.location.hash = hash
    setRoute(value)
  }

  async function loadRooms(preferredId?: string): Promise<Room | null> {
    const epoch = ++roomReadEpoch.current
    const list = await api<RoomSummary[]>('/api/rooms/mine')
    if(epoch!==roomReadEpoch.current)return null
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
    if(epoch!==roomReadEpoch.current)return null
    setRoom(detail)
    localStorage.setItem(ROOM_KEY, selected.id)
    return detail
  }

  useEffect(()=>{
    const changed=(event:StorageEvent)=>{
      if(event.key!==AUTH_CHANGE_KEY)return
      let next:{user_id?:string|null;kind?:string}={}
      try{next=JSON.parse(event.newValue??'{}')}catch{/* legacy notification */}
      if(next.user_id&&next.user_id===identity?.id)return
      if(identity||next.kind!=='created'){authEpoch.current++;sessionReset.current++}
      roomReadEpoch.current++;clearChatSession(!identity&&next.kind==='created')
      if(!identity&&next.user_id)adoptAnonymousLibraryDrafts(next.user_id)
      setIdentity(null);setRoom(null);setRooms([]);setReady(false);setRestoreEpoch(value=>value+1)
    }
    window.addEventListener('storage',changed);return()=>window.removeEventListener('storage',changed)
  },[identity?.id])

  useEffect(() => {
    const syncView = () => setRoute(readRoomRoute())
    window.addEventListener('hashchange', syncView)
    return () => window.removeEventListener('hashchange', syncView)
  }, [])

  useEffect(() => {
    let alive = true
    const generation=authEpoch.current
    async function restore() {
      setReady(false);setHomeError('')
      let user: Identity
      try { user = await api<Identity>('/api/auth/me') }
      catch (cause) {
        if (!alive||generation!==authEpoch.current) return
        if(cause instanceof ApiError && cause.status===401){
          setSessionExpired(Boolean(localStorage.getItem(ROOM_KEY)));setIdentity(null);setRooms([]);setRoom(null)
          clearChatSession(true);localStorage.removeItem(ROOM_KEY)
        } else setHomeError(cause instanceof Error ? cause.message : 'Không xác minh được phiên. Hãy thử lại.')
        setReady(true);return
      }
      if (!alive||generation!==authEpoch.current) return
      adoptAnonymousLibraryDrafts(user.id);setIdentity(user)
      try { await loadRooms() }
      catch (cause) { if (alive&&generation===authEpoch.current) setHomeError(cause instanceof Error ? cause.message : 'Không tải được danh sách phòng.') }
      if (alive&&generation===authEpoch.current) setReady(true)
    }
    void restore()
    return () => { alive = false;roomReadEpoch.current++ }
  }, [restoreEpoch])

  useEffect(() => {
    if (!ready || ['home','library'].includes(view)) return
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
    if (!room || !inRoom) return
    const roomId = room.id
    let active = true
    let fetching = false
    let again = false
    const refresh = () => {
      if(fetching){again=true;return}
      fetching=true
      const epoch=roomReadEpoch.current
      void api<Room>(`/api/rooms/${roomId}`).then((latest) => {
        if (!active || epoch!==roomReadEpoch.current) return
        if(latest.status==='cancelled'){
          clearChatSession();setRoom(null);setRooms(current=>current.filter(item=>item.id!==roomId))
          localStorage.removeItem(ROOM_KEY);setMessage('Quản trò đã đóng sảnh này. Bạn có thể vào phòng khác.');navigate('home');return
        }
        // A player's version counts public journal events only. Draft/random
        // transitions are visible in this authorized snapshot without changing
        // that counter; accepting equal versions must not reveal private events.
        setRoom((current) => current?.id === roomId && latest.version >= current.version && JSON.stringify(latest)!==JSON.stringify(current) ? latest : current)
        setRooms((current) => current.map((item) => item.id === roomId
          ? { ...item, name: latest.name, status: latest.status, phase_type: latest.phase_type,
            round_number: latest.round_number, is_paused: latest.is_paused,
            result_label: latest.result_label, result_reason: latest.result_reason,
            ended_at: latest.ended_at, next_room_id: latest.next_room_id } : item))
      }).catch(() => {
        if (!active || epoch!==roomReadEpoch.current) return
        void api<RoomSummary[]>('/api/rooms/mine').then((list) => {
          if (!active || epoch!==roomReadEpoch.current || list.some((item) => item.id === roomId)) return
          clearChatSession()
          setRooms(list)
          setRoom(null)
          localStorage.removeItem(ROOM_KEY)
          setMessage('Bạn không còn ở phòng này. Quản trò có thể đã loại bạn khỏi phòng.')
          navigate('home')
        }).catch(() => {})
      }).finally(()=>{fetching=false;if(active&&again){again=false;refresh()}})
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
  }, [room?.id,inRoom])

  useEffect(() => {
    if (room?.status!=='finished'||!inRoom) return
    let active=true
    const refresh=()=>void api<RoomSummary[]>('/api/rooms/mine').then(list=>{if(active)setRooms(list)}).catch(()=>{})
    const visible=()=>{if(!document.hidden)refresh()}
    refresh();const timer=window.setInterval(visible,6000)
    window.addEventListener('focus',visible)
    return()=>{active=false;window.clearInterval(timer);window.removeEventListener('focus',visible)}
  }, [room?.id,room?.status,room?.next_room_id,inRoom])

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setMessage('')
    try { await action() }
    catch (error) { setMessage(error instanceof Error ? error.message : 'Có lỗi kết nối.') }
    finally { setBusy(false) }
  }

  async function ensureGuest(name: string):Promise<Identity> {
    if(identity)return identity
    if(guestFlight.current)return guestFlight.current
    const generation=authEpoch.current
    const operation=withGuestSessionLock(async()=>{
      if(generation!==authEpoch.current)throw new Error('Phiên vừa thay đổi; kiểm tra lại trước khi lưu.')
      let user:Identity,created=false
      try{user=await api<Identity>('/api/auth/me')}
      catch(cause){
        if(!(cause instanceof ApiError&&cause.status===401))throw cause
        try{user=await api<Identity>('/api/auth/guest',{method:'POST',body:jsonBody({display_name:name})})}
        catch(writeError){try{user=await api<Identity>('/api/auth/me')}catch{throw writeError}}
        created=true
      }
      if(generation!==authEpoch.current)throw new Error('Phiên vừa thay đổi; kiểm tra lại trước khi lưu.')
      authEpoch.current++;adoptAnonymousLibraryDrafts(user.id);setIdentity(user);setSessionExpired(false);setHomeError('');setRestoreEpoch(value=>value+1)
      try{if(created)localStorage.setItem(AUTH_CHANGE_KEY,JSON.stringify({user_id:user.id,kind:'created',nonce:crypto.randomUUID()}))}catch{/* unavailable */}
      return user
    })
    guestFlight.current=operation
    try{return await operation}finally{if(guestFlight.current===operation)guestFlight.current=null}
  }

  async function enterRoom(path:string,payload:object):Promise<Room> {
    try { return await api<Room>(path,{method:'POST',body:jsonBody(payload)}) }
    catch(cause){
      if(!(cause instanceof ApiError)||cause.status>=500||cause.status===409){
        // Read authoritative membership after an ambiguous write. Never replay
        // the POST: account locking on the server remains the final guard.
        try {
          const list=await api<RoomSummary[]>('/api/rooms/mine');setRooms(list)
          const current=list.find(item=>!['finished','cancelled'].includes(item.status))
          if(current){
            const verified=await api<Room>(`/api/rooms/${current.id}`)
            setMessage('Đã xác minh và mở lại phòng hiện tại của bạn.')
            return verified
          }
        } catch { /* Keep the original error and drafts if reconciliation fails. */ }
      }
      throw cause
    }
  }

  async function leaveAccount() {
    authEpoch.current++
    await withGuestSessionLock(async()=>{
      try{await api<void>('/api/auth/logout',{method:'POST'})}
      catch(cause){
        if(cause instanceof ApiError&&cause.status===401)return
        try{await api('/api/auth/me')}catch(check){if(check instanceof ApiError&&check.status===401)return}
        throw cause
      }
    })
    try{localStorage.setItem(AUTH_CHANGE_KEY,JSON.stringify({user_id:null,kind:'logout',nonce:crypto.randomUUID()}));sessionStorage.removeItem('ma-soi-create-role-source')}catch{/* unavailable */}
    sessionReset.current++;roomReadEpoch.current++;clearChatSession();setIdentity(null);setRooms([]);setRoom(null)
    setHomeError('');setMessage('');localStorage.removeItem(ROOM_KEY);navigate('home')
  }

  function accessLost(code:number) {
    clearChatSession()
    setRoom(null)
    localStorage.removeItem(ROOM_KEY)
    if(code===4401){authEpoch.current++;sessionReset.current++;setIdentity(null);setRooms([]);setSessionExpired(true);setMessage('Phiên khách đã hết hạn. Tạo phiên mới không khôi phục ghế hoặc lịch sử cũ.')}
    else {
      setMessage('Bạn không còn quyền vào phòng này.')
      void api<RoomSummary[]>('/api/rooms/mine').then(setRooms).catch(()=>{})
    }
    navigate('home')
  }

  async function createRoom(input: HomeCreate) {
    setMessage('');await ensureGuest(input.guestName)
    const actor=identity??await api<Identity>('/api/auth/me')
    const payload={name:input.name,seat_limit:input.seats,role_source:input.roleSource??null}
    const command=requestIdFor({owner:actor.id,createRoom:payload})
    const created = await enterRoom('/api/rooms',{...payload,client_request_id:command.id})
    command.acknowledge()
    const selected=await loadRooms(created.id)
    if(selected)navigate('chat',false,undefined,selected)
  }

  async function joinRoom(input: HomeJoin) {
    setMessage('');await ensureGuest(input.guestName)
    const joined = await enterRoom('/api/rooms/join',{code:input.code,accept_postgame_transcript:input.consent})
    const selected=await loadRooms(joined.id)
    if(selected)navigate('chat',false,undefined,selected)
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
    setMessage('');setKickReason('')
    setKickTarget(member)
    kickDialogRef.current?.showModal()
  }

  function submitKick(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!room || !kickTarget || busy || !kickReason.trim()) return
    const target = kickTarget
    const source = room
    const reason = kickReason.trim()
    void run(async () => {
      const request = requestIdFor({room_id:source.id, action:'kick', player_id:target.user_id, reason})
      await api<Room>(`/api/rooms/${source.id}/players/${target.user_id}/kick`, {method:'POST', body:jsonBody({reason,client_request_id:request.id})})
      request.acknowledge();kickDialogRef.current?.close();setKickTarget(null)
      await loadRooms(source.id)
    })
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
      if (selected) navigate(preferredView ?? roomDefaultView(selected),false,undefined,selected)
    })
  }

  const seats = room ? Array.from({ length: room.seat_limit }, (_, index) => {
    const number = index + 1
    return { number, member: room.members.find((item) => item.seat_number === number) }
  }) : []
  const activeRoom = rooms.find((item) => !['finished', 'cancelled'].includes(item.status))
  const latestNextRoom = room ? latestAccessibleSuccessor(room, rooms) : null
  return <div className={inRoom ? 'shell shell-room' : 'shell home-shell'}>
    {view === 'home' && <HomeLayout identity={identity} rooms={rooms} loading={!ready} loadError={homeError} expired={sessionExpired} notice={message} busy={busy} scrollPositions={homeScrollPositions}
      view={route.homeView??'rooms'} search={route.homeSearch??''} onHomeState={(homeView,homeSearch)=>{
        const next:RoomRoute={view:'home',...(homeView==='history'?{homeView:'history'}:{}),...(homeSearch?{homeSearch}:{})}
        window.history.replaceState(null,'',routeHash(next));setRoute(next)
      }}
      onLibrary={()=>{window.location.hash='library/templates'}} onReload={()=>setRestoreEpoch(value=>value+1)} onJoin={joinRoom} onCreate={createRoom} onOpen={selectRoom} onLogout={leaveAccount}/>}

    {view === 'library' && <Suspense fallback={<p role="status">Đang mở thư viện…</p>}><LibraryWorkspace identity={identity} ensureGuest={ensureGuest} activeRoomName={activeRoom?.name} sessionReset={sessionReset.current} sessionReady={ready}
      onHome={history=>{window.location.hash=history?'home?view=history':'home'}}
      onCreate={(source,detail)=>{sessionStorage.setItem('ma-soi-create-role-source',JSON.stringify({source,name:detail.document.name,owner_id:identity?.id??null}));navigate('home')}}/></Suspense>}

    {room && identity && !['home','library'].includes(view) && <RoomLayout key={`${room.id}:${identity.id}`} room={room} userId={identity.id} route={route}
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
      {view === 'transcript' && room.status === 'finished' && <TranscriptPanel key={`${room.id}:${route.historyRequest??''}`} room={room} requestId={route.historyRequest} />}
      </Suspense>

    </RoomLayout>}

    {message && !kickTarget && view!=='home' && <p className="form-message global-message" role="alert">{message}</p>}
    {showAssetDemo && <details className="asset-demo" open><summary>Thử asset và ảnh dự phòng</summary>
      <div className="asset-grid">
        <article className="asset-card"><PixelAsset src="/assets/v1/seer-concept.webp" alt="Chân dung Tiên Tri" baseWidth={64} baseHeight={64} scale={3} />
          <h3>WebP · bản concept</h3><p>Khung 64 × 64, nhân 3 lần.</p></article>
        <article className="asset-card"><PixelAsset src="/assets/v1/missing-icon.webp" alt="Icon role mặc định" baseWidth={64} baseHeight={64} scale={3} />
          <h3>Ảnh thiếu</h3><p>Nhãn vẫn hiện khi file lỗi hoặc vắng mặt.</p></article>
      </div>
    </details>}
    <dialog ref={kickDialogRef} className="confirmation-dialog" onKeyDown={keepDialogFocus} onCancel={event=>{if(busy)event.preventDefault()}} aria-labelledby="kick-title"
      onClose={() => setKickTarget(null)}>
      {kickTarget && <form onSubmit={submitKick}>
        <div className="confirmation-body">
          <span className="eyebrow">QUẢN LÝ THÀNH VIÊN</span>
          <h2 id="kick-title">Kick {kickTarget.display_name}</h2>
          <p>Ghế {kickTarget.seat_number} sẽ trống. Người này mất quyền vào phòng ngay; lý do được lưu trong nhật ký.</p>
          {room?.status === 'open' && <p>Đăng ký đang mở: người này vẫn có thể vào lại bằng mã mời. Đóng đăng ký nếu cần.</p>}
          {message&&<p className="form-message" role="alert">{message}</p>}
          <label>Lý do kick
            <textarea value={kickReason} maxLength={1000} required
              onChange={(event) => setKickReason(event.target.value)} />
          </label>
        </div>
        <div className="confirmation-actions">
          <button type="button" className="button-secondary" disabled={busy} onClick={() => kickDialogRef.current?.close()}>Hủy</button>
          <button disabled={busy || !kickReason.trim()}>Xác nhận kick</button>
        </div>
      </form>}
    </dialog>
    {confirmationDialog}
  </div>
}
