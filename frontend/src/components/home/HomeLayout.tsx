import { DISPLAY_NAME_MAX, ROOM_NAME_MAX, nameLength, limitName } from '../../nameLimits'
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError, type Identity, type RoomSummary } from '../../api'
import { groupRoomSeries, type RoomSeries } from '../../roomSeries'
import type { View } from '../../roomNavigation'
import DemoSwitcher from '../DemoSwitcher'
import { keepDialogFocus } from '../chat/dialogFocus'
import './home.css'
import LibraryPicker from '../library/LibraryPicker'
import type {RoleSource} from '../../roleLibrary'

export type HomeJoin = { guestName: string; code: string; consent: boolean }
export type HomeCreate = { guestName: string; name: string; seats: number; roleSource?: RoleSource }
type Props = {
  identity: Identity | null; rooms: RoomSummary[]; loading: boolean; loadError: string; expired: boolean; notice: string; busy: boolean
  onLibrary: () => void; onReload: () => void; onJoin: (input: HomeJoin) => Promise<void>; onCreate: (input: HomeCreate) => Promise<void>
  onOpen: (id: string, view?: View) => void; onLogout: () => Promise<void>
  view: 'rooms' | 'history'; search: string; onHomeState: (view: 'rooms' | 'history', search: string) => void
  scrollPositions: Map<string, number>
}
type Modal = 'join' | 'create' | 'account' | 'logout' | 'help' | 'code' | 'history' | null
const stages: Record<string, string> = { open: 'Sảnh chờ', closed: 'Đã đóng đăng ký', drafting: 'Đang chọn role', assigned: 'Đã phát role', playing: 'Đang chơi', finished: 'Đã kết thúc' }
const normalize = (text: string) => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase()
const guestInfo = 'Phiên khách được giữ trên trình duyệt này tối đa 30 ngày từ lúc tạo. Đóng rồi mở lại cùng hồ sơ trình duyệt vẫn giữ phiên nếu cookie còn hạn. Đăng xuất, xóa dữ liệu hoặc đóng cửa sổ riêng tư có thể làm mất quyền vào ghế, lịch sử và bộ role đã lưu. Xuất file bộ role trước khi đổi máy. Nhập lại cùng tên không khôi phục danh tính cũ.'
export const transcriptPolicy = 'Sau trận, người từng tham gia phòng được xem toàn bộ chat đội, chat với quản trò, yêu cầu role, ghi chú và quyết định của quản trò. Phòng và nhật ký trên web đủ hạn xóa sau 90 ngày; bản sao DB giữ tối đa 7 ngày từ lúc sao lưu. Hãy xuất nhật ký trước hạn.'

export default function HomeLayout({identity, rooms, loading, loadError, expired, notice, busy: parentBusy, onLibrary, onReload, onJoin, onCreate, onOpen, onLogout, view, search, onHomeState, scrollPositions}: Props) {
  const [picker,setPicker]=useState(false),[roleSource,setRoleSource]=useState<RoleSource|undefined>(undefined),[sourceName,setSourceName]=useState('Để trống · thêm role sau')
  useEffect(()=>{
    if(loading)return
    try{const raw=sessionStorage.getItem('ma-soi-create-role-source');if(raw){
      const value=JSON.parse(raw),source=value.source
      if(source&&typeof source.id==='string'&&typeof source.revision==='string'&&typeof value.name==='string'&&(source.kind==='builtin'||(source.kind==='saved'&&identity?.id===value.owner_id))){setRoleSource(source);setSourceName(value.name);setModal('create')}
      sessionStorage.removeItem('ma-soi-create-role-source')
    }}catch{/* no valid stored selection */}
  },[identity?.id,loading])
  const [modal, setModal] = useState<Modal>(null), [history, setHistory] = useState<RoomSeries | null>(null)
  const [guestName, setGuestName] = useState(''), [code, setCode] = useState(''), [consent, setConsent] = useState(false)
  const [roomName, setRoomName] = useState(''), [seats, setSeats] = useState('12'), [guestEntryStarted, setGuestEntryStarted] = useState(false)
  const [sending, setSending] = useState(false), [errors, setErrors] = useState<Record<string, string>>({}), [copyFeedback, setCopyFeedback] = useState('')
  const dialog = useRef<HTMLDialogElement>(null), main = useRef<HTMLElement>(null), trigger = useRef<HTMLElement | null>(null), flight = useRef(false)
  const previousIdentity=useRef(identity?.id)
  useLayoutEffect(()=>{
    if(previousIdentity.current&&previousIdentity.current!==identity?.id){setPicker(false);setModal(null);setRoleSource(undefined);setSourceName('Để trống · thêm role sau');setGuestName('');setCode('');setConsent(false);setHistory(null);setErrors({});setGuestEntryStarted(false);setRoomName('')}
    previousIdentity.current=identity?.id
  },[identity?.id])
  const busy = parentBusy || sending, active = rooms.find(item => !['finished', 'cancelled'].includes(item.status))
  const groups = groupRoomSeries(rooms), oldGroups = groups.filter(group => group.history.length || group.latest.status === 'finished')
  const filtered = oldGroups.filter(group => normalize(group.latest.name).includes(normalize(search)))
  const currentGroup = groups.find(group => group.latest.id === active?.id)
  const inlineGuest = !identity || guestEntryStarted
  useLayoutEffect(() => {
    const element = main.current
    if (!element || loading || loadError) return
    const key = JSON.stringify([view, search])
    element.scrollTop = scrollPositions.get(key) ?? 0
    const remember = () => scrollPositions.set(key, element.scrollTop)
    element.addEventListener('scroll', remember)
    return () => { remember(); element.removeEventListener('scroll', remember) }
  }, [view, search, loading, loadError, scrollPositions])
  useEffect(() => { if (identity && !guestName) setGuestName(identity.display_name) }, [identity, guestName])
  useLayoutEffect(() => {
    const element = dialog.current
    if (!element) return
    if (modal) {
      if (!element.open) { trigger.current = document.activeElement as HTMLElement; element.showModal() }
      if (modal === 'logout') element.querySelector<HTMLButtonElement>('[data-keep-session]')?.focus()
    } else if (element.open) { element.close(); if (trigger.current?.isConnected) trigger.current.focus() }
  }, [modal])
  useEffect(() => { if (active && (modal === 'join' || modal === 'create') && !sending) setModal(null) }, [active?.id, modal, sending])
  function open(next: Modal) { if (busy) return; setErrors({}); setCopyFeedback(''); setModal(next) }
  function close() { if (!busy) setModal(null) }
  function switchView(next: 'rooms' | 'history') { onHomeState(next,search); main.current?.focus() }
  function fail(form: HTMLFormElement, field: string, text: string) {
    setErrors({[field]: text}); form.querySelector<HTMLElement>(`[name="${field}"]`)?.focus()
  }
  async function submit(event: FormEvent<HTMLFormElement>, intent: 'join' | 'create') {
    event.preventDefault(); if (flight.current || active) return
    const form = event.currentTarget
    if (!identity && (!guestName.trim() || nameLength(guestName.trim()) > DISPLAY_NAME_MAX)) { fail(form, 'guest', `Nhập tên hiển thị từ 1 đến ${DISPLAY_NAME_MAX} ký tự.`); return }
    if (intent === 'join') {
      if (code.trim().length < 8 || code.trim().length > 16) { fail(form, 'code', 'Mã phòng có từ 8 đến 16 ký tự.'); return }
      if (!consent) { fail(form, 'consent', 'Cần đồng ý quy định công bố sau trận để vào phòng.'); return }
    } else {
      if (!roomName.trim() || nameLength(roomName.trim()) > ROOM_NAME_MAX) { fail(form, 'room', `Nhập tên phòng từ 1 đến ${ROOM_NAME_MAX} ký tự.`); return }
      if (!seats || !Number.isInteger(Number(seats)) || Number(seats) < 2 || Number(seats) > 30) { fail(form, 'seats', 'Số ghế phải là số nguyên từ 2 đến 30.'); return }
    }
    if (!identity && intent === 'join' && !modal) setGuestEntryStarted(true)
    flight.current = true; setSending(true); setErrors({})
    try {
      if (intent === 'join') await onJoin({guestName: guestName.trim(), code: code.trim().toUpperCase(), consent})
      else await onCreate({guestName: guestName.trim(), name: roomName.trim(), seats: Number(seats), roleSource})
      setModal(null)
    } catch (cause) {
      setErrors({server: cause instanceof Error ? cause.message : 'Chưa kết nối được. Thông tin đã nhập vẫn được giữ.'})
      if (cause instanceof ApiError && [401, 403, 409].includes(cause.status)) onReload()
      // Keep focus in the dialog even while its submit button is disabled.
      window.setTimeout(() => form.querySelector<HTMLElement>('[data-server-error]')?.focus(), 0)
    } finally { flight.current = false; setSending(false) }
  }
  const nameField = (prefix: string) => <div className="field"><label htmlFor={`${prefix}-guest`}>Tên hiển thị</label><input id={`${prefix}-guest`} name="guest" maxLength={DISPLAY_NAME_MAX * 2} autoComplete="nickname" value={identity?.display_name ?? guestName} readOnly={!!identity} disabled={busy} onChange={event => setGuestName(limitName(event.target.value, DISPLAY_NAME_MAX))} aria-invalid={!!errors.guest} aria-describedby={`${prefix}-guest-help ${prefix}-guest-error`}/><small id={`${prefix}-guest-help`} className="helper">{identity ? `Phiên ${identity.display_name} đã được tạo; bạn có thể thử lại mã phòng.` : `Tối đa ${DISPLAY_NAME_MAX} ký tự. Phiên khách chỉ dùng trên trình duyệt này; cùng tên không khôi phục phiên cũ.`}</small><span id={`${prefix}-guest-error`} className="error">{errors.guest}</span></div>
  const policy = <details className="policy"><summary>Quy định công bố và lưu trữ</summary><p>{transcriptPolicy}</p></details>
  const guestHelp = <details className="policy"><summary>Phiên khách là gì?</summary><p>{guestInfo}</p></details>
  const serverError = <p className="error server-error" role="alert" tabIndex={-1} data-server-error>{errors.server}</p>
  function joinFields(prefix: string) {
    return <>{(inlineGuest || !identity) && nameField(prefix)}<div className="field"><label htmlFor={`${prefix}-code`}>Mã phòng</label><input id={`${prefix}-code`} name="code" minLength={8} maxLength={16} autoComplete="off" autoCapitalize="characters" value={code} disabled={busy} placeholder="Mã quản trò gửi" onChange={event => setCode(event.target.value.toUpperCase())} aria-invalid={!!errors.code} aria-describedby={`${prefix}-code-error`}/><span className="error" id={`${prefix}-code-error`}>{errors.code}</span></div>
      <label className="consent"><input type="checkbox" name="consent" checked={consent} disabled={busy} onChange={event => setConsent(event.target.checked)} aria-invalid={!!errors.consent} aria-describedby={`${prefix}-consent-error`}/><span>Tôi đồng ý công bố toàn bộ nội dung phòng cho người đã tham gia sau trận.</span></label><span className="error" id={`${prefix}-consent-error`}>{errors.consent}</span>{policy}{inlineGuest && guestHelp}{serverError}</>
  }
  function openHistory(group: RoomSeries) { setHistory(group); open('history') }
  const nav = <><button type="button" className={`nav-item ${view === 'rooms' ? 'active' : ''}`} aria-current={view === 'rooms' ? 'page' : undefined} onClick={() => switchView('rooms')}><span aria-hidden="true">⌂</span><span>Phòng của tôi</span></button><button type="button" className="nav-item" onClick={onLibrary}><span aria-hidden="true">▤</span><span>Bộ role</span></button><button type="button" className={`nav-item ${view === 'history' ? 'active' : ''}`} aria-current={view === 'history' ? 'page' : undefined} onClick={() => switchView('history')}><span aria-hidden="true">◷</span><span>Lịch sử</span></button></>
  const account = (mobile = false) => <button type="button" className={mobile ? 'mobile-account' : 'account'} onClick={() => open(identity ? 'account' : 'help')} aria-label={identity ? `Tài khoản: ${identity.display_name}` : 'Thông tin phiên khách'}><span className="avatar" aria-hidden="true">{(identity?.display_name ?? '?').slice(0, 1).toUpperCase()}</span><span className={mobile ? 'account-name' : 'account-copy'}><strong>{identity?.display_name ?? 'Khách mới'}</strong>{!mobile && <small>Phiên khách · trên trình duyệt này</small>}</span></button>
  const titles: Record<Exclude<Modal, null>, string> = {join: 'Vào bằng mã', create: 'Tạo phòng', account: 'Phiên khách của bạn', logout: 'Đăng xuất phiên khách?', help: 'Vào làng và giữ phiên', code: 'Mã phòng', history: history?.latest.name ?? 'Lịch sử phòng'}
  return <div className="home-ui">
    <DemoSwitcher identity={identity}/>
    <header className="topbar"><div className="brand"><img src="/assets/v1/role-wolf-v1-128.png" alt="" onError={event => {event.currentTarget.style.visibility='hidden'}}/><span>Ma Sói</span></div><span className="top-title">{view === 'rooms' ? 'Phòng của tôi' : 'Lịch sử phòng'}</span><button type="button" className="help-button" onClick={() => open('help')}>Hướng dẫn</button>{account(true)}</header>
    <div className="workspace"><aside className="sidebar"><nav className="navigation" aria-label="Điều hướng trang chủ">{nav}</nav><p className="sidebar-note">Tạo phòng hoặc nhập mã quản trò gửi để cùng chơi.</p><div className="sidebar-footer"><button type="button" className="sidebar-help" onClick={() => open('help')}>Hướng dẫn và phiên khách</button>{account()}</div></aside><nav className="mobile-nav" aria-label="Điều hướng trang chủ trên điện thoại">{nav}</nav>
      <main className="main" ref={main} tabIndex={-1}><div className="content">
        {notice && <p className="inline-notice" role="alert">{notice}</p>}
        {loading ? <><h1>Đang tải phòng của bạn…</h1><div className="skeleton" role="status"><span/><p>Đang xác minh phiên và danh sách phòng.</p></div></> : loadError ? <><h1>Chưa tải được phòng</h1><p className="inline-notice" role="alert">{loadError}</p><button type="button" className="button primary" onClick={onReload}>Thử lại</button></> : view === 'history' ? <>
          <div className="section-heading"><div className="grow"><h1>Lịch sử phòng</h1><p>Mỗi sảnh một dòng. Chọn phòng để xem các ván đã kết thúc.</p></div></div><div className="search"><label>Tìm phòng<input type="search" value={search} maxLength={120} onChange={event => onHomeState(view,event.target.value)} placeholder="Tìm theo tên phòng"/></label><span className="count">{filtered.length} phòng</span></div>
          {filtered.length ? filtered.map(group => <div className="room-row" key={group.latest.id} data-room-series><div className="room-copy"><h3>{group.latest.name}</h3><p>{group.history.length + Number(group.latest.status === 'finished')} ván đã kết thúc</p></div><button type="button" className="button secondary" onClick={() => openHistory(group)}>Xem lịch sử<span className="sr-only"> {group.latest.name}</span></button></div>) : <p className="no-results">{search ? 'Không có phòng phù hợp.' : 'Chưa có ván đã kết thúc.'}</p>}
        </> : active ? <>
          <div className="section-heading"><div className="grow"><h1>Phòng hiện tại</h1><p>Bạn có một phòng đang hoạt động.</p></div></div><section className="current-room"><div className="room-line"><span className="room-symbol" aria-hidden="true">☾</span><div className="room-copy"><h2>{active.name}</h2><p>{active.is_host ? 'Quản trò' : 'Người chơi'} · Tối đa {active.seat_limit} người</p></div><span className={`phase ${active.is_paused ? 'paused' : ''}`}>{active.is_paused ? 'Tạm dừng' : active.status === 'playing' ? `${active.phase_type === 'night' ? 'Đêm' : 'Ngày'} ${active.round_number}` : stages[active.status]}</span></div><p className="room-note">{active.is_host ? 'Tiếp tục chuẩn bị hoặc điều hành phòng của bạn.' : 'Tiếp tục trò chuyện và theo dõi ván đấu.'}</p><div className="actions"><button type="button" className="button primary" disabled={busy} onClick={() => onOpen(active.id)}>Tiếp tục</button><button type="button" className="text-button" onClick={() => open('code')}>Xem mã phòng</button>{!!currentGroup?.history.length && <button type="button" className="text-button" onClick={() => openHistory(currentGroup)}>Lịch sử sảnh</button>}</div></section><p className="muted small">Mỗi tài khoản có một phòng đang hoạt động. Các ván cũ nằm trong Lịch sử.</p>
        </> : inlineGuest ? <section className="entry"><h1>{expired ? 'Phiên trước đã hết hạn' : 'Vào phòng cùng bạn bè'}</h1><p>{expired ? 'Tạo phiên mới không lấy lại ghế hoặc lịch sử của phiên cũ.' : 'Nhập tên hiển thị và mã phòng quản trò gửi.'}</p><form className="entry-form" noValidate onSubmit={event => void submit(event, 'join')}>{joinFields('entry')}<button className="button primary" disabled={busy}>{sending ? 'Đang vào phòng…' : 'Vào phòng'}</button></form><div className="switch-task"><span>Bạn là quản trò?</span><button type="button" className="text-button" disabled={busy} onClick={() => open('create')}>Tạo phòng</button></div></section> : <>
          <div className="section-heading"><div className="grow"><h1>Bạn chưa có phòng đang hoạt động</h1><p>Vào bằng mã mời hoặc tạo phòng để làm quản trò.</p></div></div><div className="actions"><button type="button" className="button primary" onClick={() => open('join')}>Vào bằng mã</button><button type="button" className="button secondary" onClick={() => open('create')}>Tạo phòng</button></div>{oldGroups.length > 0 && <section className="history-section"><h2>Các phòng trước</h2>{oldGroups.slice(0, 5).map(group => <div className="room-row" key={group.latest.id} data-room-series><div className="room-copy"><h3>{group.latest.name}</h3><p>{group.history.length + Number(group.latest.status === 'finished')} ván đã kết thúc</p></div><button type="button" className="button secondary" onClick={() => openHistory(group)}>Xem lịch sử<span className="sr-only"> {group.latest.name}</span></button></div>)}{oldGroups.length > 5 && <button type="button" className="text-button" onClick={() => switchView('history')}>Xem toàn bộ lịch sử</button>}</section>}
        </>}
      </div></main>
    </div>
    <dialog ref={dialog} className="dialog" aria-labelledby="home-dialog-title" onKeyDown={keepDialogFocus} onCancel={event => {event.preventDefault();close()}}><header className="dialog-head"><h2 id="home-dialog-title">{modal ? titles[modal] : ''}</h2><button type="button" className="icon-button" disabled={busy} onClick={close} aria-label="Đóng">✕</button></header>
      {modal === 'join' || modal === 'create' ? <form className="dialog-form" noValidate onSubmit={event => void submit(event, modal)}><div className="dialog-body entry-form">{modal === 'join' ? joinFields('join') : <>
        {!identity && nameField('create')}<div className="field"><div className="field-heading"><label htmlFor="create-room">Tên phòng</label><span className="character-count" aria-hidden="true">{nameLength(roomName)}/{ROOM_NAME_MAX}</span></div><input id="create-room" name="room" maxLength={ROOM_NAME_MAX * 2} value={roomName} disabled={busy} onChange={event => setRoomName(limitName(event.target.value, ROOM_NAME_MAX))} aria-invalid={!!errors.room} aria-describedby="create-room-limit create-room-error" placeholder="Ví dụ: Phòng của Linh"/><span id="create-room-limit" className="helper">Tối đa {ROOM_NAME_MAX} ký tự.</span><span id="create-room-error" className="error">{errors.room}</span></div><div className="field"><label htmlFor="create-seats">Số ghế người chơi</label><input id="create-seats" name="seats" type="number" min={2} max={30} value={seats} disabled={busy} onChange={event => setSeats(event.target.value)} aria-invalid={!!errors.seats} aria-describedby="create-seats-error"/><span className="helper">Từ 2 đến 30. Quản trò không chiếm ghế.</span><span id="create-seats-error" className="error">{errors.seats}</span></div><div className="field"><span>Bộ role khởi đầu</span><button type="button" className="button secondary" disabled={busy} onClick={()=>setPicker(true)}>{sourceName} · Chọn/đổi</button>{roleSource&&<button type="button" className="text-button" disabled={busy} onClick={()=>{setRoleSource(undefined);setSourceName('Để trống · thêm role sau')}}>Để trống</button>}</div><p className="muted small">Bạn sẽ là quản trò và tự điều khiển kết quả ván.</p>{policy}{!identity && guestHelp}{serverError}
      </>}</div><footer className="dialog-footer"><button type="button" className="button secondary" disabled={busy} onClick={close}>Đóng</button><button className="button primary" disabled={busy}>{sending ? 'Đang gửi…' : modal === 'join' ? 'Vào phòng' : 'Tạo phòng'}</button></footer></form> : <>
        <div className="dialog-body">
          {modal === 'help' && <><p>Nhập mã quản trò gửi để tham gia; hoặc tạo phòng, chuẩn bị role rồi mời bạn bè.</p><p>{guestInfo}</p><p>{transcriptPolicy}</p></>}
          {modal === 'account' && <><p><strong>{identity?.display_name}</strong></p><p>{guestInfo}</p><button type="button" className="button secondary danger" onClick={() => setModal('logout')}>Đăng xuất…</button></>}
          {modal === 'logout' && <><p>{active ? `${active.is_host ? 'Quyền quản trò' : 'Ghế người chơi'} tại “${active.name}” và quyền xem lịch sử vẫn gắn với danh tính cũ.` : 'Các ghế, bộ role và quyền xem lịch sử vẫn gắn với danh tính cũ.'}</p><p>Đăng xuất sẽ thu hồi phiên khách này. Hiện chưa có cách lấy lại bằng tên hiển thị. Chọn Giữ phiên để tiếp tục dùng danh tính hiện tại.</p>{serverError}</>}
          {modal === 'history' && history && [...history.history, ...(history.latest.status === 'finished' ? [history.latest] : [])].map((item, index) => ({item, number: index + 1})).reverse().map(({item, number}) => <div className="room-row" key={item.id}><div className="room-copy"><h3>Ván {number}</h3><p>{item.result_label ?? 'Đã kết thúc'}{item.ended_at ? ` · ${new Date(item.ended_at).toLocaleDateString('vi-VN')}` : ''}</p></div><button type="button" className="button secondary" disabled={busy} onClick={() => onOpen(item.id, 'transcript')}>Xem nhật ký<span className="sr-only"> ván {number}</span></button></div>)}
          {modal === 'code' && active && <><p>{active.name}</p><label htmlFor="home-room-code">Mã phòng</label><div className="copy-row"><input id="home-room-code" readOnly value={active.code}/><button type="button" className="button secondary" aria-label="Sao chép mã phòng" onClick={() => {void navigator.clipboard?.writeText(active.code).then(() => setCopyFeedback('Đã sao chép mã phòng.')).catch(() => {dialog.current?.querySelector<HTMLInputElement>('#home-room-code')?.select();setCopyFeedback('Chọn mã và sao chép thủ công trên thiết bị này.')});if(!navigator.clipboard){dialog.current?.querySelector<HTMLInputElement>('#home-room-code')?.select();setCopyFeedback('Chọn mã và sao chép thủ công trên thiết bị này.')}}}>Sao chép</button></div><p className="copy-feedback" role="status">{copyFeedback}</p></>}
        </div><footer className="dialog-footer"><button type="button" className="button secondary" data-keep-session disabled={busy} onClick={close}>{modal === 'logout' ? 'Giữ phiên' : 'Đóng'}</button>{modal === 'logout' && <button type="button" className="button primary" disabled={busy} onClick={() => {if(flight.current)return;flight.current=true;setSending(true);setErrors({});void onLogout().then(() => {setGuestEntryStarted(false);setGuestName('');setModal(null)}).catch(cause => setErrors({server:cause instanceof Error ? cause.message : 'Chưa đăng xuất được. Phiên vẫn được giữ.'})).finally(() => {flight.current=false;setSending(false)})}}>Đăng xuất phiên khách</button>}</footer>
      </>}
    </dialog>
    {picker&&<LibraryPicker identity={identity} onClose={()=>setPicker(false)} onPick={(source,detail)=>{setRoleSource(source);setSourceName(detail.document.name);setPicker(false)}}/>}
  </div>
}
