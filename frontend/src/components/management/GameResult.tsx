import type { Room, RoomSummary } from '../../api'
import { canLeaveRoom } from '../../roomSeries'
import type { View } from '../../roomNavigation'
import './lifecycle.css'

export default function GameResult({room,userId,successor,activeRoom,busy,onNavigate,onNext,onEnter,onLeave,onLeaveNext,onRefresh}:{
  room:Room;userId:string;successor:RoomSummary|null;activeRoom:RoomSummary|undefined;busy:boolean
  onNavigate:(view:View)=>void;onNext:()=>void;onEnter:()=>void;onLeave:()=>void;onLeaveNext:()=>void;onRefresh:()=>void
}){
  const present=room.members.some(member=>member.user_id===userId)
  return <section className="game-result-panel" aria-labelledby="game-title"><span className="eyebrow">KẾT QUẢ TRẬN</span><h2 id="game-title">{room.result_label}</h2><p>{room.result_reason}</p>
    <p>Ván đã kết thúc. Chat chỉ đọc; các hội thoại riêng và quyết định được mở theo quy định công bố sau trận.</p>
    <div className="game-result-actions"><button type="button" onClick={()=>onNavigate('transcript')}>Xem nhật ký sau trận</button><button type="button" onClick={()=>onNavigate('chat')}>Xem lại Chat</button></div>
    <article><h3>Ván kế tiếp</h3>
      {room.is_host&&!room.next_room_id&&<><p>Ván cũ giữ trong lịch sử. Ván mới dùng lại mã mời, bộ role và ghế còn tham gia; chat, vote và role đã phát bắt đầu lại.</p><button type="button" disabled={busy||!!activeRoom} onClick={onNext}>Bắt đầu trận mới trong sảnh</button>{activeRoom&&<p role="status">Bạn đang ở một phòng hoạt động. Hãy rời hoặc kết thúc phòng đó trước khi mở ván mới.</p>}</>}
      {!room.is_host&&!room.next_room_id&&<p>Chờ quản trò mở ván mới, hoặc rời sảnh để nhường ghế.</p>}
      {successor?<><p>{successor.status==='finished'?'Đã có ván kết thúc mới hơn.':'Sảnh đã chuyển sang ván kế tiếp. Bạn có thể vào ván hiện tại.'}</p><div className="game-result-actions"><button type="button" disabled={busy} onClick={onEnter}>{successor.status==='finished'?'Xem ván mới nhất':'Vào ván hiện tại'}</button>
        {!room.is_host&&successor.status!=='finished'&&canLeaveRoom(successor.status)&&<button type="button" disabled={busy} onClick={onLeaveNext}>Rời sảnh ván mới</button>}</div>
        {!room.is_host&&!canLeaveRoom(successor.status)&&<p>Ván hiện tại đã bắt đầu chuẩn bị role hoặc đang chơi; liên hệ quản trò nếu cần rời.</p>}</>
        :room.next_room_id&&<p>Bạn không có ván kế tiếp được phép mở. Có thể bạn đã rời, bị kick hoặc đang ở phòng khác; nhật ký ván này vẫn xem được.</p>}
      {!room.is_host&&present&&!successor&&<button type="button" disabled={busy} onClick={onLeave}>Rời trận</button>}
      {!room.is_host&&!present&&!successor&&<p>Bạn đã rời sảnh. Quyền xem lịch sử ván này vẫn được giữ.</p>}
      <div className="game-result-actions"><button type="button" disabled={busy} onClick={onRefresh}>Kiểm tra ván mới</button><button type="button" onClick={()=>onNavigate('home')}>Về trang chủ</button></div>
    </article>
  </section>
}
