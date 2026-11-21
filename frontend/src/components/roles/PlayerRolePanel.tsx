import { useEffect, useState } from 'react'
import { api, type RoleAssignment, type RoleCatalog, type RoleRequestContext, type Room } from '../../api'
import { factionClass } from '../../factions'
import type { ChatSelection, View } from '../../roomNavigation'
import DraftPanel from '../DraftPanel'
import RoleIcon from '../RoleIcon'
import { useRoomSignal } from '../RoomRealtime'
import { useRoomChannels } from '../chat/ChannelContext'
import { forgetPosition } from '../chat/positions'
import { RequestComposer } from '../chat/RoleRequestTools'
import './player-role.css'

const phases = (values: string[]) => values.map(value => value === 'day' ? 'ngày' : 'đêm').join(', ')

export default function PlayerRolePanel({room,userId,assignment,loading,catalog,onRoomChanged,onNavigate}:{
  room:Room;userId:string;assignment:RoleAssignment|null;loading:boolean;catalog:RoleCatalog|null;onRoomChanged:()=>Promise<void>
  onNavigate:(view:View,selection?:ChatSelection)=>void
}) {
  const signal = useRoomSignal(['roles','room'])
  const [context,setContext] = useState<RoleRequestContext|null>(null)
  const [error,setError] = useState('')
  const [open,setOpen] = useState(false)
  const channels = useRoomChannels()
  useEffect(() => {
    let active = true
    setContext(null);setError('')
    if(room.status !== 'playing') return
    const load = () => void api<RoleRequestContext>(`/api/rooms/${room.id}/role-requests/context`)
      .then(value => {if(active){setContext(value);setError('')}})
      .catch(cause => {if(active){setContext(null);setError(cause instanceof Error ? cause.message : 'Không tải được quyền gửi yêu cầu.')}})
    load();const timer = window.setInterval(load,6000)
    return () => {active=false;window.clearInterval(timer)}
  },[room.id,room.status,room.version,signal])
  const role = assignment?.role
  function sent() {
    const dm = channels.catalog?.channels.find(item => item.kind === 'moderator_dm' && item.participant_user_id === userId)
    if(dm)forgetPosition(JSON.stringify([userId,room.id,dm.id]))
    onNavigate('chat',{channel:'host'})
  }
  return <section className="player-role-workspace" aria-label="Role của tôi">
    <div className="player-role-heading"><h2>Role của tôi</h2><a href="#role/catalog">Xem danh mục mọi role</a></div>
    {role ? <article className={`player-role-card ${factionClass(role.faction_label)}`}>
      <div className="player-role-identity"><RoleIcon role={role} roomId={room.id} size={64}/><div><h3>{role.name}</h3><span className={`faction-badge ${factionClass(role.faction_label)}`}>{role.faction_label}</span></div></div>
      <dl><div><dt>Tiên tri soi ra</dt><dd>{role.seer_result}</dd></div><div><dt>Loại role</dt><dd>{role.role_kind === 'active' ? 'Chủ động' : 'Bị động'}</dd></div><div><dt>Đội chat</dt><dd>{role.team_chat_label || 'Không có'}</dd></div></dl>
      <div className="player-role-actions"><button type="button" disabled={!context?.can_submit || room.status !== 'playing'} onClick={() => setOpen(true)}>Yêu cầu dùng role…</button><a href="#chat/dm">Chat riêng với quản trò</a></div>
      <p className="player-role-request-state" role="status">{room.status === 'finished' ? 'Ván đã kết thúc; yêu cầu và phản hồi được xem trong chat riêng.' : room.status !== 'playing' ? 'Yêu cầu dùng role mở khi quản trò bắt đầu ván.' : error || context?.reason || (context ? 'Có thể gửi yêu cầu cho quản trò ở pha hiện tại.' : 'Đang kiểm tra quyền gửi yêu cầu…')}</p>
      <h4>Mô tả đầy đủ</h4><p className="player-role-description">{role.description}</p>
      <details className="player-role-permissions"><summary>Quyền liên hệ của role</summary><p>Yêu cầu: {phases(role.request_phases) || 'không chủ động'}{role.request_when_dead ? ' · được gửi khi chết' : ''}.</p><p>Chat quản trò: {role.host_contact.can_initiate ? `tự mở vào ${phases(role.host_contact.initiate_phases)}` : 'không tự mở'}{role.host_contact.reply_allowed ? ' · được trả lời khi quản trò mở' : ''}{role.host_contact.when_dead ? ' · được liên hệ khi chết' : ''}.</p></details>
    </article> : room.status !== 'drafting' && <p>{loading ? 'Đang tải role của bạn…' : 'Bạn chưa được phát role. Trong lúc chờ, bạn có thể xem danh mục hoặc trò chuyện cùng phòng.'}</p>}
    {room.status === 'drafting' && catalog && <DraftPanel room={room} catalog={catalog} onRoomChanged={onRoomChanged}/>}
    {open && <RequestComposer room={room} userId={userId} onClose={() => setOpen(false)} onSent={sent}/>}
  </section>
}
