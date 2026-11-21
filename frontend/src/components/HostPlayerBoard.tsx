import { useState } from 'react'
import type { Room } from '../api'
import RoleIcon from './RoleIcon'
import StatusGlyph from './StatusGlyph'
import { factionClass } from '../factions'
import { useHostPlayers } from './management/HostPlayersContext'
import './management/management.css'

type StatusFilter = 'all' | 'alive' | 'dead' | 'pending_publication'
const simplify=(text:string)=>text.normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/đ/gi,'d').toLowerCase()
export default function HostPlayerBoard({room}:{room:Room}){
  const board=useHostPlayers()
  const {error,openPlayer}=board
  const players=board.players??[]
  const [query,setQuery]=useState('')
  const [filter,setFilter]=useState<StatusFilter>('all')
  const [factionFilter,setFactionFilter]=useState('')
  const [effectFilter,setEffectFilter]=useState('')
  const [pendingRequestsOnly,setPendingRequestsOnly]=useState(false)
  const factions = [...new Set(players.map((item) => item.role.faction_label))].sort((a, b) => a.localeCompare(b, 'vi'))
  const effects = [...new Set(players.flatMap((item) => item.effects))].sort((a, b) => a.localeCompare(b, 'vi'))
  const pendingPublication = players.filter((item) => item.is_alive !== item.public_is_alive).length
  const pendingRequests = players.reduce((sum, item) => sum + item.pending_request_count, 0)
  const shown = players.filter((item) => {
    const matchesStatus = filter === 'all' || (filter === 'alive' && item.is_alive)
      || (filter === 'dead' && !item.is_alive)
      || (filter === 'pending_publication' && item.is_alive !== item.public_is_alive)
    return matchesStatus && (!pendingRequestsOnly || item.pending_request_count > 0)
      && (!factionFilter || item.role.faction_label === factionFilter)
      && (!effectFilter || item.effects.includes(effectFilter))
      && (!query.trim() || simplify(`${item.display_name} ${item.seat_number} ${item.role.name}`).includes(simplify(query.trim())))
  })
  return <section className="host-board" aria-labelledby="host-board-title">
    <div className="board-heading">
      <span className="eyebrow">CHỈ QUẢN TRÒ · {room.phase_type === 'night' ? 'ĐÊM' : 'NGÀY'} {room.round_number}</span>
      <h2 id="host-board-title">Bảng người chơi</h2>
      <button type="button" onClick={()=>void board.refresh()}>Tải lại bảng</button>
    </div>
    {(query||filter!=='all'||factionFilter||effectFilter||pendingRequestsOnly)&&<button type="button" onClick={()=>{setQuery('');setFilter('all');setFactionFilter('');setEffectFilter('');setPendingRequestsOnly(false)}}>Xóa bộ lọc</button>}
    <p>Thông tin kín của quản trò · bấm Thao tác để mở người chơi.</p>
    <label className="board-search">Tìm người chơi<input type="search" value={query} placeholder="Tên, ghế hoặc role…" onChange={event=>setQuery(event.target.value)}/></label>
    <div className="board-filters" role="group" aria-label="Lọc trạng thái">
      {([['all', 'Tất cả'], ['alive', 'Đang sống'], ['dead', 'Đã chết'],
        ['pending_publication', `Chờ công bố (${pendingPublication})`]] as const).map(([value, label]) =>
        <button key={value} type="button" className={filter === value ? '' : 'button-secondary'}
          aria-pressed={filter === value} onClick={() => setFilter(value)}>{label}</button>)}
    </div>
    <div className="board-filters board-request-filter" role="group" aria-label="Lọc yêu cầu role">
      <button type="button" className={pendingRequestsOnly ? '' : 'button-secondary'}
        aria-pressed={pendingRequestsOnly} onClick={() => setPendingRequestsOnly((current) => !current)}>
        Có yêu cầu chờ ({pendingRequests})
      </button>
      <small>Gồm chờ xử lý và đang xét. Bảng tự cập nhật mỗi 5 giây.</small>
    </div>
    <div className="board-filter-selects">
      <label>Phe
        <select aria-label="Lọc phe người chơi" value={factionFilter} onChange={(event) => setFactionFilter(event.target.value)}>
          <option value="">Tất cả phe</option>
          {factions.map((value) => <option key={value} value={value}>{value}</option>)}
        </select>
      </label>
      <label>Hiệu ứng
        <select aria-label="Lọc hiệu ứng người chơi" value={effectFilter} onChange={(event) => setEffectFilter(event.target.value)}>
          <option value="">Tất cả hiệu ứng</option>
          {effects.map((value) => <option key={value} value={value}>{value}</option>)}
        </select>
      </label>
    </div>
    <p className="board-count" aria-live="polite">Hiển thị {shown.length}/{players.length} người chơi.</p>
    <ul className="board-list">{shown.map((item) => <li key={item.user_id} className="board-player">
      <div><small>GHẾ {item.seat_number.toString().padStart(2, '0')}</small><strong>{item.display_name}</strong>
        <span className={item.is_alive ? 'state-alive' : 'state-dead'}>
          {!item.is_alive && <StatusGlyph kind="dead" size={17} />}
          {item.is_alive ? 'Đang sống' : 'Đã chết'}{item.is_alive !== item.public_is_alive
            ? ` · ${item.publication_disposition === 'held' ? 'đang giữ kín'
              : item.publication_disposition === 'skipped' ? 'đã bỏ qua thông báo'
                : item.publication_disposition === 'scheduled' ? 'đã hẹn công bố' : 'chờ quyết định'}`
            : !item.is_alive ? ' · đã công bố' : ''}
        </span></div>
      <div className="board-role"><RoleIcon role={item.role} roomId={room.id} size={32} />
        <span>{item.role.name}</span><span className={`faction-badge ${factionClass(item.role.faction_label)}`}>{item.role.faction_label}</span></div>
      <div className="board-summary">{item.effects.length ? <><StatusGlyph kind="effect" size={18} />Hiệu ứng: {item.effects.join(', ')}</> : 'Không có hiệu ứng'} · {item.note_count} ghi chú
        {item.pending_request_count > 0 && <span className="board-request-count">
          {item.pending_request_count} yêu cầu role đang chờ
        </span>}
      </div>
      <button type="button" className="button-secondary" onClick={() => openPlayer(item.user_id)}>Thao tác</button>
    </li>)}</ul>
    {players.length > 0 && shown.length === 0 && <p>Không có người chơi phù hợp bộ lọc.</p>}
    {board.players===null && !error && <p role="status">Đang tải người chơi…</p>}
    {error && <p className="form-message" role="alert">{error}</p>}

  </section>
}
