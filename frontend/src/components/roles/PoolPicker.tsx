import { useState } from 'react'
import type { Role } from '../../api'
import { factionClass } from '../../factions'
import RoleIcon from '../RoleIcon'
import DistributionDialog from './DistributionDialog'

export default function PoolPicker({ roles, selected, roomId, onClose, onApply }: {
  roles: Role[]; selected: string[]; roomId: string; onClose: () => void; onApply: (ids: string[] | null) => void
}) {
  const [draft, setDraft] = useState(() => new Set(selected))
  const [query, setQuery] = useState('')
  const [faction, setFaction] = useState('')
  const simplify = (value: string) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase()
  const visible = roles.filter(role => simplify(role.name).includes(simplify(query.trim())) && (!faction || role.faction_label === faction))
  return <DistributionDialog title="Chọn kho role" busy={false} onClose={onClose}>
    <div className="distribution-dialog-body">
      <p>Mỗi loại role được nhận một lần. Số bản chỉ dùng khi phát ngẫu nhiên.</p>
      <div className="distribution-pool-filters"><label>Tìm role<input autoFocus type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
        <label>Phe<select aria-label="Lọc phe trong kho" value={faction} onChange={event => setFaction(event.target.value)}><option value="">Tất cả phe</option>{[...new Set(roles.map(role => role.faction_label))].map(value => <option key={value}>{value}</option>)}</select></label></div>
      <div className="distribution-pool-tools"><span role="status">Đã chọn {draft.size}/{roles.length} role</span><button type="button" onClick={() => setDraft(new Set([...draft, ...visible.map(role => role.id)]))}>Chọn kết quả lọc</button><button type="button" onClick={() => setDraft(new Set([...draft].filter(id => !visible.some(role => role.id === id))))}>Bỏ kết quả lọc</button></div>
      <ul className="distribution-pool-picker">{visible.map(role => <li key={role.id}><label>
        <input type="checkbox" aria-label={`Tham gia kho: ${role.name}`} checked={draft.has(role.id)} onChange={event => setDraft(current => { const next = new Set(current); if (event.target.checked) next.add(role.id); else next.delete(role.id); return next })} />
        <RoleIcon role={role} roomId={roomId} size={32} /><span>{role.name}</span><span className={`faction-badge ${factionClass(role.faction_label)}`}>{role.faction_label}</span>
      </label></li>)}</ul>
      {!visible.length && <p>Không có role khớp bộ lọc.</p>}
    </div>
    <footer><button type="button" className="button-secondary" onClick={onClose}>Hủy</button><button type="button" onClick={() => onApply(draft.size === roles.length ? null : [...draft])}>Áp dụng kho role</button></footer>
  </DistributionDialog>
}
