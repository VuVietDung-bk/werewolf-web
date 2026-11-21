# Quy tắc Vote

Cập nhật theo UX4 ngày 2026-11-21, thay phần mặc định chỉ có phiếu kín của bước 5.7a. Vote thu phiếu để quản trò quyết định; hệ thống không ép đủ người tham gia, không tự giết người hoặc chuyển pha. [Triển khai UX4, API và kiểm chứng](../ux-4/votes.md).

| Tình huống | Quy tắc |
| --- | --- |
| Mở vòng | Chỉ quản trò, khi đang chơi/ban ngày/không tạm dừng, kể cả Ngày 0. Một phòng chỉ có một vòng đang mở. Có thể mở vòng khác sau khi đóng. |
| Chế độ | Quản trò chọn **Công khai** hoặc **Bí mật**, mặc định bí mật. Chế độ bất biến sau khi mở; vòng cũ được migration giữ bí mật. Không thể đổi chế độ để công khai ngược các phiếu kín. |
| Người gửi/ứng viên | Người có ghế và **được công bố là sống**, kể cả chọn chính mình; quản trò không bỏ phiếu. Chết kín không làm mất quyền vote để tránh lộ thông tin. Role bị động vẫn vote được. Ngoại lệ của role do quản trò quyết định thủ công. |
| Nháp và chốt | Chọn người hoặc Bỏ qua mới là nháp, chưa gửi API. Bấm **Chốt phiếu** mới ghi. Được đổi/rút tới khi đóng; không gửi gì cũng được. Bỏ qua là phiếu đã gửi; rút không tính như Bỏ qua. |
| Công khai | Mỗi lần chốt, đổi, bỏ qua hoặc rút tạo một dòng bất biến trong kênh Vote ngay sau commit. Dòng có tác giả thực, lựa chọn hiện tại và lựa chọn trước đó nếu có. Retry cùng lệnh không thêm dòng. |
| Bí mật | Người chơi chỉ thấy phiếu hiện tại của mình; quản trò thấy toàn bộ phiếu/tổng hợp trong popup. Phiếu kín không tạo dòng công khai, count, badge, cursor hay WebSocket invalidation cho người khác. Kênh vẫn có thông tin mở/đóng vòng công khai. |
| Đồng hồ | Chọn không đếm ngược hoặc 10–3.600 giây. Server lưu deadline; giao diện dựa thời gian server và đồng hồ đơn điệu của trình duyệt. Đồng hồ vẫn chạy khi tạm dừng. Hết giờ chỉ đóng vote, không quyết định kết quả hoặc chuyển pha. |
| Đóng vòng | Quản trò được đóng sớm, khi thiếu phiếu hoặc đang tạm dừng. Phiếu mới/đổi/rút sau deadline hoặc đóng vòng bị từ chối, kể cả trình duyệt chưa cập nhật. Chỉ một sự kiện tự đóng được ghi khi API nhận ra đã hết giờ. |
| Chuyển pha/kết thúc | Phải đóng vòng đang mở trước. Không nhận phiếu khi tạm dừng, ban đêm hoặc vòng đã đóng. Server kiểm tra trạng thái/deadline/quyền sau khóa phòng. Lệnh quản trò chuyển pha/kết thúc vẫn cần xác nhận. |
| Quyết định | Sau khi đóng, quản trò nhập kết quả và lý do, có thể gắn người liên quan. Được quyết định khác số đông, hòa, thiếu phiếu hoặc không loại ai. Lưu quyết định cần xác nhận và vẫn kín cho đến khi công bố. |
| Công bố kết quả | Quản trò chọn kết quả, tên người đã gửi phiếu (không kèm lựa chọn), lý do, hoặc kết hợp; cần xác nhận. Tin được đăng vào Thông báo, tách khỏi dòng phiếu công khai. Không công bố review kín. Mỗi vòng công bố một lần; sửa/xóa tin không đổi phiếu, quyết định gốc hoặc trạng thái người chơi. |
| Lịch sử | Selector cho xem các vòng cũ, giữ đúng chế độ từng vòng. Sau trận, người từng tham gia và đã consent xem mọi lần gửi/đổi/rút, quyết định và lý do qua nhật ký, kể cả vòng bí mật. Kênh Vote giữ các diễn biến đã công khai; không có composer chat thường hoặc reaction. |

API mới để giao diện nhận biết chế độ:

- `GET /api/v2/rooms/{room}/votes`: danh mục vòng công khai tối thiểu, phân trang theo UUID vòng; không có count hoặc trạng thái quyết định kín.
- `GET /api/v2/rooms/{room}/votes/{vote}`: trạng thái vòng và phiếu của chính actor; count chỉ có giá trị với quản trò.
- `POST /api/v2/rooms/{room}/votes/{vote}/ballots`: `{client_request_id, expected_visibility, choice, target_user_id?}`. Server tự quyết định mode/quyền; `expected_visibility` chỉ xác nhận UI hiểu đúng mode. Không nhận mode mới hoặc actor tự khai.
- Timeline/changes/read dùng kênh UUID `vote` của UX3/4, nguồn `vote_activity`; có `round_id` trong query. Cursor được ràng buộc actor/phòng/kênh/vòng, không chứa ordinal công khai.

Các lệnh quản trò tiếp tục dùng `/api/rooms/{room}/votes`: mở vòng nhận thêm `visibility`, cùng `countdown_seconds`; close/review/decision/publication giữ chức năng và quyền cũ. Các endpoint phiếu cũ chỉ hỗ trợ vòng secret; player gọi `latest` hoặc gửi phiếu kiểu cũ vào vòng public nhận 426 để nâng giao diện. Nhờ đó client cũ không hiển thị sai lời nhắc rằng phiếu vẫn kín.

Mỗi lệnh có `client_request_id` và kiểm tra actor/nội dung. Phiếu hiện tại, sự kiện kín, projection công khai, delivery và outbox cùng transaction. Migration **0034_vote_visibility** thêm chế độ và projection, giữ toàn bộ vòng/phiếu cũ là secret. Sau khi có vòng public, migration từ chối downgrade: các phiếu đã công khai không thể bị biến thành dữ liệu được gắn nhãn bí mật.
