import { useRef, useState, type FormEvent } from 'react'
import type { Role, RoleCatalog } from '../../api'
import { factionClass } from '../../factions'
import { keepDialogFocus } from '../chat/dialogFocus'
import RoleIcon from '../RoleIcon'
import './roles.css'

const phaseName = (phase: string) => phase === 'day' ? 'ngày' : 'đêm'
const searchable = (text: string) => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLocaleLowerCase('vi')

export default function RoleLibrary({ catalog, roomId, editable, busy, quantities, onQuantity, onSaveQuantity, onEdit, onDelete, iconUrl }: {
  catalog: RoleCatalog; roomId?: string; iconUrl?: (role: Role) => string; editable: boolean; busy: boolean
  quantities: Record<string, string>; onQuantity: (id: string, value: string) => void
  onSaveQuantity: (event: FormEvent<HTMLFormElement>, role: Role) => void
  onEdit: (role: Role) => void; onDelete: (role: Role) => void
}) {
  const [query, setQuery] = useState('')
  const [faction, setFaction] = useState('')
  const [kind, setKind] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLElement | null>(null)
  const selected = catalog.roles.find(role => role.id === selectedId)
  const factions = [...new Set(catalog.roles.map(role => role.faction_label))].sort((a, b) => a.localeCompare(b, 'vi'))
  const filtered = catalog.roles.filter(role => searchable(role.name).includes(searchable(query.trim())) &&
    (!faction || role.faction_label === faction) && (!kind || role.role_kind === kind))
  function inspect(role: Role) {
    trigger.current = document.activeElement as HTMLElement
    setSelectedId(role.id)
    dialog.current?.showModal()
  }
  function close() { dialog.current?.close() }
  return <>
    <div className="role-library-filters" role="search" aria-label="Lọc danh mục role">
      <label>Tìm role<input type="search" placeholder="Tên role, có hoặc không dấu…" value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label>Phe<select aria-label="Phe" value={faction} onChange={event => setFaction(event.target.value)}><option value="">Tất cả phe</option>{factions.map(value => <option key={value}>{value}</option>)}</select></label>
      <label>Loại<select aria-label="Loại" value={kind} onChange={event => setKind(event.target.value)}><option value="">Tất cả loại</option><option value="active">Chủ động</option><option value="passive">Bị động</option></select></label>
      <span role="status">{filtered.length}/{catalog.roles.length} role</span>
      {(query || faction || kind) && <button type="button" className="button-secondary" onClick={() => { setQuery(''); setFaction(''); setKind('') }}>Xóa bộ lọc</button>}
    </div>
    <ul className="role-library-list" aria-label="Danh sách role">{filtered.map(role => {
      const quantity = quantities[role.id] ?? String(role.quantity)
      return <li className={`role-library-row ${factionClass(role.faction_label)}`} key={role.id}>
        <button type="button" className="role-library-open" onClick={() => inspect(role)} aria-label={`Chi tiết ${role.name}`}>
          <RoleIcon role={role} roomId={roomId} srcOverride={iconUrl?.(role)} size={40} />
          <span className="role-library-summary"><strong>{role.name}</strong><small>{role.role_kind === 'active' ? 'Chủ động' : 'Bị động'} · Tiên tri soi ra: {role.seer_result}</small></span>
        </button>
        <span className={`faction-badge ${factionClass(role.faction_label)}`}>{role.faction_label}</span>
        {editable ? <form className="role-quantity" onSubmit={event => onSaveQuantity(event, role)}>
          <label htmlFor={`role-quantity-${role.id}`}>Số bản</label>
          <input id={`role-quantity-${role.id}`} aria-label={`Số bản ${role.name}`} type="number" inputMode="numeric" min={0} max={30} required value={quantity} disabled={busy}
            onChange={event => onQuantity(role.id, event.target.value)} />
          <button type="submit" disabled={busy || quantity === '' || !Number.isInteger(Number(quantity)) || Number(quantity) < 0 || Number(quantity) > 30 || Number(quantity) === role.quantity}>Lưu số bản</button>
        </form> : <small className="role-library-quantity">{catalog.distribution_mode === 'draft' ? catalog.draft_config?.candidate_role_ids.includes(role.id) ? 'Trong kho chọn' : 'Ngoài kho chọn' : `${role.quantity} bản`}</small>}
        {editable && <div className="role-library-actions"><button type="button" className="button-secondary" disabled={busy} onClick={() => onEdit(role)} aria-label={`Sửa ${role.name}`}>Sửa</button><button type="button" className="button-secondary" disabled={busy} onClick={() => onDelete(role)} aria-label={`Xóa ${role.name}`}>Xóa</button></div>}
      </li>
    })}</ul>
    {!filtered.length && <p>{catalog.roles.length ? 'Không có role khớp bộ lọc.' : 'Chưa có role nào. Quản trò có thể thêm role hoặc nạp bộ mẫu.'}</p>}
    <dialog ref={dialog} className="role-detail-dialog" aria-labelledby="role-detail-title" onKeyDown={keepDialogFocus}
      onClose={() => { setSelectedId(null); trigger.current?.focus() }}>
      <header><h2 id="role-detail-title">{selected?.name ?? 'Chi tiết role'}</h2><button type="button" className="button-secondary" onClick={close} aria-label="Đóng chi tiết role">✕</button></header>
      <div className="role-detail-body">{selected ? <>
        <div className="role-detail-identity"><RoleIcon role={selected} roomId={roomId} srcOverride={iconUrl?.(selected)} size={64} /><span className={`faction-badge ${factionClass(selected.faction_label)}`}>{selected.faction_label}</span></div>
        <dl><dt>Loại role</dt><dd>{selected.role_kind === 'active' ? 'Chủ động' : 'Bị động'}</dd><dt>Tiên tri soi ra</dt><dd>{selected.seer_result}</dd><dt>Đội chat</dt><dd>{selected.team_chat_label || 'Không có'}</dd></dl>
        <h3>Mô tả đầy đủ</h3><p className="role-detail-description">{selected.description}</p>
        <h3>Quyền liên hệ</h3><p>Yêu cầu: {selected.request_phases.length ? selected.request_phases.map(phaseName).join(', ') : 'không chủ động'}{selected.request_when_dead ? ' · được gửi khi chết' : ''}.</p>
        <p>Chat quản trò: {selected.host_contact.can_initiate ? `mở lúc ${selected.host_contact.initiate_phases.map(phaseName).join(', ')}` : 'không tự mở'}{selected.host_contact.reply_allowed ? ' · được trả lời khi quản trò mở' : ''}{selected.host_contact.when_dead ? ' · được liên hệ khi chết' : ''}.</p>
      </> : <p>Role này không còn trong danh mục. Hãy đóng để chọn role khác.</p>}</div>
      <footer>{editable && selected && <button type="button" disabled={busy} onClick={() => { close(); onEdit(selected) }}>Sửa role</button>}<button type="button" className="button-secondary" onClick={close}>Đóng</button></footer>
    </dialog>
  </>
}
