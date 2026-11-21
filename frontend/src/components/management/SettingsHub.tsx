import type { Room } from '../../api'
import { useManagementTools } from './ManagementToolsContext'
import './tools.css'
export default function SettingsHub({room}:{room:Room}){
  const open=useManagementTools()
  return <section className="management-settings-hub" aria-label="Cài đặt quản trò"><h2>Cài đặt</h2>
    <div className="management-tool-list">
      <article><div><h3>Phòng</h3><p>Tên, số ghế và nhận thành viên trước khi phát role.</p></div><button type="button" disabled={!['open','closed'].includes(room.status)} onClick={()=>open('room')}>Cài đặt phòng</button></article>
      <article><div><h3>Chat</h3><p>Quyền theo pha, người chết, slow mode và chặn gửi từng người.</p></div><button type="button" onClick={()=>open('chat')}>Cài đặt chat</button></article>
      <article><div><h3>Lịch thông báo</h3><p>Xem, sửa hoặc hủy tin sẽ đăng ở lần chuyển pha kế tiếp.</p></div><button type="button" disabled={room.status!=='playing'} onClick={()=>open('schedules')}>Mở lịch thông báo</button></article>
    </div>
  </section>
}
export function RoomSettingsButton(){const open=useManagementTools();return <button type="button" onClick={()=>open('room')}>Cài đặt phòng</button>}
