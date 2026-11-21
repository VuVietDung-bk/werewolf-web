import type { Room } from '../../api'
import type { View } from '../../roomNavigation'
import { useRoomChannels } from '../chat/ChannelContext'
import './lifecycle.css'

export default function RoomHelp({room,onNavigate}:{room:Room;onNavigate:(view:View)=>void}){
  const {context}=useRoomChannels()
  return <section className="room-help" aria-labelledby="room-help-title"><h2 id="room-help-title">Hướng dẫn trong phòng</h2>
    <article><h3>Chat và yêu cầu dùng role</h3><p>Chat có Thông báo, Vote, chat chung, đội được phép và chat riêng với quản trò. Mô tả role ghi đầy đủ cách dùng; quản trò tự xét kết quả.</p>
      <p>Mở Role của tôi hoặc chat với quản trò để gửi yêu cầu. Role bị động, sai pha hoặc đã chết có thể không được chủ động gửi; quyền hiện tại sẽ hiện ngay trong form.</p>
      {context&&<p>Quyền gửi lúc này: chat chung {context.can_send_common?'đang mở':'đang khóa'} · chat đội {context.can_send_team?'đang mở':'đang khóa'} · quản trò {context.can_send_host?'đang mở':'đang khóa'}.{context.policy.slow_mode_seconds?` Slow mode: ${context.policy.slow_mode_seconds} giây giữa hai tin của người chơi.`:''}</p>}
      <div className="room-tool-buttons"><button type="button" onClick={()=>onNavigate('chat')}>Mở Chat</button><button type="button" onClick={()=>onNavigate(room.is_host?'catalog':'assignment')}>{room.is_host?'Danh mục role':'Role của tôi'}</button></div></article>
    <article><h3>Vote và thông báo</h3><p>Quản trò mở vote ban ngày, kể cả Ngày 0. Bạn được đổi hoặc rút phiếu khi vòng còn mở và có thể bỏ qua; quản trò quyết định kết quả. Vòng công khai hiển thị lựa chọn sau khi chốt, vòng bí mật chỉ bạn và quản trò thấy trong trận.</p><p>Thông báo là nội dung quản trò đã công bố. Trạng thái chết hoặc hồi sinh kín không tự xuất hiện trước lúc quản trò công bố.</p></article>
    <article><h3>Rời phòng và ván kế tiếp</h3><p>Bạn có thể tự rời khi sảnh đang mở/đóng đăng ký hoặc sau trận. Khi đang chọn role, đã phát role hoặc đang chơi, hãy liên hệ quản trò nếu cần rời; không thể tự bỏ ghế giữa ván.</p><p>Sau trận, mở Quản lý → Kết quả & ván mới. Người còn ở sảnh được đưa sang ván mới nếu chưa tham gia phòng hoạt động khác. Bạn vẫn có thể xem các ván cũ trong Nhật ký.</p></article>
    <article><h3>Công bố sau trận và lưu trữ</h3><p>Sau trận, người đã tham gia và đồng ý quy định được xem toàn bộ chat đội, chat với quản trò, yêu cầu role, ghi chú và quyết định. Chat chuyển sang chỉ đọc; nhật ký giữ cả nội dung gốc và sửa/xóa để đối chiếu.</p><p>Phòng và nhật ký đủ hạn xóa sau 90 ngày kết thúc. Bản sao DB được giữ tối đa 7 ngày từ lúc sao lưu. Có thể tải JSON/CSV từ Nhật ký trước hạn.</p>{room.status==='finished'&&<button type="button" onClick={()=>onNavigate('transcript')}>Xem nhật ký sau trận</button>}</article>
  </section>
}
