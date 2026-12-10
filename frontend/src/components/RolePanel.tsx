import { useRoomSignal } from './RoomRealtime'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, jsonBody, type Role, type RoleAssignment, type RoleCatalog, type Room } from '../api'
import { factionClass } from '../factions'
import RoleLibrary from './roles/RoleLibrary'
import RoleEditorDialog from './roles/RoleEditorDialog'
import { loadRoleDraft, roleDraftKey, storeRoleDraft } from './roles/roleDrafts'
import DraftPanel from './DraftPanel'
import RoleIcon from './RoleIcon'
import PlayerRolePanel from './roles/PlayerRolePanel'
import type { ChatSelection, View } from '../roomNavigation'

export default function RolePanel({ room, view, userId, onRoomChanged, onNavigate }: {
  room: Room; userId: string; view: 'catalog' | 'manage' | 'distribution' | 'assignment'; onRoomChanged: () => Promise<void>
  onNavigate: (view: View, selection?: ChatSelection) => void
}) {
  const [catalog, setCatalog] = useState<RoleCatalog | null>(null)
  const [assignment, setAssignment] = useState<RoleAssignment | null>(null)
  const [assignmentLoaded, setAssignmentLoaded] = useState(false)
  const [allAssignments, setAllAssignments] = useState<RoleAssignment[]>([])
  const [quantityDrafts, setQuantityDrafts] = useState<Record<string, string>>({})
  const [editor, setEditor] = useState<Role | 'new' | null>(null)
  const [setName, setSetName] = useState('')
  const roomSignal=useRoomSignal(["roles"])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const generation = useRef(0)

  useEffect(() => { if (view !== 'manage') setEditor(null) }, [view])

  async function refresh() {
    const request = ++generation.current
    const next = await api<RoleCatalog>(`/api/rooms/${room.id}/role-catalog`)
    if (request !== generation.current) return
    setCatalog(next)
    setSetName(next.name)
    if (room.is_host) {
      const items = await api<RoleAssignment[]>(`/api/rooms/${room.id}/roles/assignments`)
      if (request === generation.current) setAllAssignments(items)
    } else {
      const item = await api<RoleAssignment | null>(`/api/rooms/${room.id}/roles/my-assignment`)
      if (request === generation.current) { setAssignment(item); setAssignmentLoaded(true) }
    }
  }

  useEffect(() => {
    let alive = true
    const request = ++generation.current
    void api<RoleCatalog>(`/api/rooms/${room.id}/role-catalog`).then(async (next) => {
      if (!alive || request !== generation.current) return
      setCatalog(next)
      setSetName(next.name)
      const path = room.is_host ? 'assignments' : 'my-assignment'
      const result = await api<RoleAssignment[] | RoleAssignment | null>(`/api/rooms/${room.id}/roles/${path}`)
      if (!alive || request !== generation.current) return
      if (room.is_host) setAllAssignments(result as RoleAssignment[])
      else { setAssignment(result as RoleAssignment | null); setAssignmentLoaded(true) }
    }).catch((cause) => { if (alive && request === generation.current) setError(cause instanceof Error ? cause.message : 'Không tải được role.') })
    return () => { alive = false }
  }, [room.id, room.version, room.is_host, roomSignal])

  useEffect(() => {
    if (room.is_host || !['playing', 'finished'].includes(room.status)) return
    let active = true
    const timer = window.setInterval(() => {
      const request = ++generation.current
      void api<RoleAssignment | null>(`/api/rooms/${room.id}/roles/my-assignment`)
        .then((latest) => { if (active && request === generation.current) { setAssignment(latest); setAssignmentLoaded(true) } })
        .catch(() => {})
    }, 8000)
    return () => { active = false; window.clearInterval(timer) }
  }, [room.id, room.status, room.is_host])

  async function run(action: () => Promise<void>, success: string): Promise<boolean> {
    setBusy(true); setError(''); setNotice('')
    try {
      await action()
      setNotice(success)
      try { await refresh(); await onRoomChanged() }
      catch { setError('Đã lưu, nhưng chưa tải lại được dữ liệu. Hãy bấm “Tải lại role”.') }
      return true
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Không thực hiện được.')
      return false
    }
    finally { setBusy(false) }
  }

  function saveQuantity(event: FormEvent<HTMLFormElement>, role: Role) {
    event.preventDefault()
    const value = quantityDrafts[role.id] ?? String(role.quantity)
    const quantity = Number(value)
    if (!value || !Number.isInteger(quantity) || quantity < 0 || quantity > 30) return
    void (async () => {
      const saved = await run(async () => {
        await api<Role>(`/api/rooms/${room.id}/roles/${role.id}/quantity`, {
          method: 'PATCH', body: jsonBody({ quantity }),
        })
      }, `Đã lưu số bản của ${role.name}.`)
      if (saved) setQuantityDrafts((current) => {
        const next = { ...current }
        delete next[role.id]
        return next
      })
    })()
  }

  const total = catalog?.roles.reduce((count, role) => count + role.quantity, 0) ?? 0
  const canEdit = room.is_host && catalog !== null && !catalog.locked && ['open', 'closed'].includes(room.status)
  const editable = view === 'manage' && canEdit
  return <section className={`role-panel role-panel-${view}`} aria-label={view === 'catalog' ? 'Danh mục role' : view === 'manage' ? 'Thiết lập role' : view === 'distribution' ? 'Phát role' : 'Role đã phân'}>
    {(view === 'catalog' || view === 'manage') && <>
    <div className="role-heading">
      <div><span className="eyebrow">{view === 'manage' ? 'THIẾT LẬP ROLE' : 'DANH MỤC CÔNG KHAI'}</span><h3 id="role-panel-title">{catalog?.name ?? 'Đang tải bộ role…'}</h3></div>
      <div className="role-heading-actions">
        {catalog && <span className="role-total">{catalog.distribution_mode === 'draft' ? 'Chọn tối đa 3 role' : `Tổng số bản: ${total}/${room.members.length}`}</span>}
        {editable && <button type="button" onClick={() => setEditor('new')} disabled={busy}>+ Thêm role</button>}
        {editable && catalog?.roles.length === 0 && <button type="button" className="button-secondary" disabled={busy}
        onClick={() => void run(async () => { await api(`/api/rooms/${room.id}/role-set/sample`, { method: 'POST' }) }, 'Đã nạp bốn role mẫu; hãy điều chỉnh số bản.')}>Nạp bộ role mẫu</button>}
        <button type="button" className="button-secondary" onClick={() => void refresh().catch(cause => setError(cause instanceof Error ? cause.message : 'Không tải được role.'))} disabled={busy}>Tải lại role</button>
      </div>
    </div>
    <p>{room.status === 'finished' ? 'Danh mục role của ván đã kết thúc.' : 'Mô tả công khai; phân role giữ kín trong trận.'}</p>
    {catalog?.locked && <p className="role-notice">Bộ role đã khóa cho ván này · {catalog.distribution_mode === 'draft' ? 'chọn tối đa 3 role' : 'phát ngẫu nhiên'}.</p>}
    {editable && catalog && (() => {
      const saved = [{ id: 'new', name: 'Role mới', role: null as Role | null }, ...catalog.roles.map(role => ({ id: role.id, name: role.name, role }))]
        .filter(item => loadRoleDraft(roleDraftKey(room.host_id, room.id, item.id)))
      return saved.length ? <div className="role-editor-draft"><span>Nháp chưa lưu:</span>{saved.map(item => <button key={item.id} type="button" className="button-secondary" onClick={() => setEditor(item.role ?? 'new')}>{item.role ? item.name : 'Role mới'}</button>)}</div> : null
    })()}
    {catalog && <RoleLibrary catalog={catalog} roomId={room.id} editable={editable} busy={busy}
      quantities={quantityDrafts} onQuantity={(id, value) => setQuantityDrafts(current => ({ ...current, [id]: value }))}
      onSaveQuantity={saveQuantity} onEdit={setEditor} onDelete={role => {
        if (window.confirm(`Xóa role ${role.name}?`)) void run(async () => {
          await api<void>(`/api/rooms/${room.id}/roles/${role.id}`, { method: 'DELETE' })
          storeRoleDraft(roleDraftKey(room.host_id, room.id, role.id), null)
        }, 'Đã xóa role.')
      }} />}


    </>}

    {view === 'assignment' && !room.is_host && <PlayerRolePanel room={room} userId={userId} assignment={assignment} loading={!assignmentLoaded} catalog={catalog} onRoomChanged={onRoomChanged} onNavigate={onNavigate}/>}
    {view === 'assignment' && room.is_host && <>
    <div className="role-heading"><div><span className="eyebrow">PHÂN ROLE KÍN</span><h2>{room.is_host ? 'Phân role của quản trò' : 'Role của bạn'}</h2></div></div>
    {room.is_host && allAssignments.length > 0 && <aside className="host-assignments"><h3>Người chơi và role</h3><ul>
      {allAssignments.map((item) => <li key={item.user_id}><RoleIcon role={item.role} roomId={room.id} size={32} />{room.members.find((member) => member.user_id === item.user_id)?.display_name ?? item.user_id}: <strong>{item.role.name}</strong> <span className={`faction-badge ${factionClass(item.role.faction_label)}`}>{item.role.faction_label}</span></li>)}
    </ul></aside>}
    </>}

    {view === 'manage' && editable && <details className="role-set-settings"><summary>Cài đặt bộ role</summary><div className="role-editor">
      <form className="stack-form" onSubmit={(event) => { event.preventDefault(); void run(async () => {
        await api(`/api/rooms/${room.id}/role-set`, { method: 'PATCH', body: jsonBody({ name: setName }) })
      }, 'Đã đổi tên bộ role.') }}><label htmlFor="role-set-name">Tên bộ role</label>
        <input id="role-set-name" value={setName} maxLength={120} required onChange={(event) => setSetName(event.target.value)} />
        <button disabled={busy || !setName.trim()}>Lưu tên bộ role</button></form>

    </div></details>}
    {view === 'distribution' && catalog && (canEdit || catalog.distribution_mode === 'draft') &&
      <DraftPanel room={room} catalog={catalog} onRoomChanged={onRoomChanged} />}
    {view === 'manage' && editable && editor !== null && catalog && <RoleEditorDialog key={editor === 'new' ? 'new' : editor.id} room={room}
      role={editor === 'new' ? null : editor} roles={catalog.roles} onClose={() => setEditor(null)}
      onSaved={async () => { setNotice(editor === 'new' ? 'Đã thêm role.' : 'Đã cập nhật role.'); try { await refresh(); await onRoomChanged() } catch { setError('Đã lưu, nhưng chưa tải lại được dữ liệu. Hãy bấm “Tải lại role”.') } }} />}
    {error && <p className="form-message" role="alert">{error}</p>}
    {notice && <p className="role-notice" role="status">{notice}</p>}
    {(view === 'catalog' || view === 'manage') && <small className="role-help">Role và mô tả chỉ là dữ liệu; quản trò tự xác nhận và áp dụng hiệu ứng trong ván.</small>}
  </section>
}
