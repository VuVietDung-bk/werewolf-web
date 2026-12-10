# UX6.3 · Hàng đợi yêu cầu và thao tác người chơi

Hàng đợi trong **Quản lý → Yêu cầu role** và nút xử lý trong DM mở cùng một popup. Quản trò có thể đọc yêu cầu, mở drawer của người cần tác động, quay lại liên kết thao tác và gửi phản hồi mà không đổi màn hoặc tìm lại người gửi.

## Luồng xử lý

1. Hàng đợi mặc định lọc **Chưa hoàn tất**, gồm chờ xử lý và đang xét. Có tìm không dấu theo người gửi/role/nội dung, lọc từng trạng thái hoặc xem tất cả. Danh sách cuộn riêng; form xử lý không nối vào từng hàng.
2. Popup hiển thị người gửi, role tại lúc gửi, pha, nội dung và phản hồi đã lưu. **Đang xét** cho phép phản hồi trống; **Chấp nhận/Từ chối** vẫn cần phản hồi theo API hiện có.
3. Chọn **Người cần thao tác → Mở người chơi** để dùng drawer hiện có: trạng thái, hiệu ứng, ghi chú, role/phe hoặc công bố. Người này có thể khác người gửi yêu cầu. Thao tác quan trọng vẫn qua xác nhận riêng.
4. Đóng drawer quay lại đúng popup, giữ trạng thái đang chọn, nháp phản hồi và các liên kết. Danh sách thao tác tải lại; quản trò chọn tối đa 10 thao tác đã thực hiện nếu cần đối chiếu.
5. Lưu phản hồi cập nhật chính yêu cầu trong DM và hàng đợi. Chấp nhận yêu cầu thông tin không cần liên kết thao tác. Liên kết chỉ ghi đối chiếu, không áp dụng tác động thêm lần nữa.

**Mở chat người gửi** dẫn về đúng DM. Nháp chat và nháp phản hồi độc lập. Nháp phản hồi lưu trong session theo quản trò/phòng/ID yêu cầu, được xóa khi gửi thành công hoặc khi đăng xuất theo cơ chế nháp chat hiện có. Đóng popup, đổi tab hoặc tải lại không chép nháp sang yêu cầu khác.

Hàng đợi đọc 50 yêu cầu gần nhất mỗi trang, có **Xem yêu cầu cũ hơn**. Bộ lọc và số chờ tính trên các yêu cầu **đã tải**, không tuyên bố là số toàn phòng khi còn trang cũ. Realtime và polling cập nhật trạng thái; bản lịch sử đến trễ không ghi đè phiên bản mới hơn.

## Đồng thời, lỗi mạng và quyền

- A đang tải nhưng đóng để mở B: phản hồi A đến muộn bị bỏ qua; form và nháp B giữ nguyên.
- Mở drawer chỉ tạm ẩn popup yêu cầu, không mở hai dialog chồng nhau. Header/footer cố định, body cuộn, có focus trap/Escape và trả focus khi đóng.
- Yêu cầu bị rút, đã chốt ở phiên khác hoặc trận kết thúc: popup cập nhật thành chỉ đọc. Server vẫn là nơi chặn lệnh cũ; giao diện không tự thay quyết định đã lưu.
- Nếu tải yêu cầu/thao tác lỗi, khóa lưu theo dữ liệu chưa xác minh; tải lại khôi phục và giữ nháp. Lỗi tải được tách khỏi lỗi gửi phản hồi.
- Mất phản hồi sau khi server đã ghi: giữ nguyên mã lệnh và payload; nút **Thử lại lần gửi trước** vẫn dùng được khi realtime đã báo yêu cầu đóng. Retry không thêm sự kiện xử lý thứ hai.
- Người chơi vào đường dẫn hàng đợi được đưa về DM của mình; không tải API chi tiết/liên kết của quản trò. Player và outsider vẫn nhận 403 khi gọi trực tiếp các API đó hoặc xử lý yêu cầu.
- Nội dung là văn bản, không render HTML. Thao tác kín và phản hồi không làm thay đổi catalog/metadata hay phát invalidation cho người chơi thứ ba không liên quan.

Không thay API/schema hoặc thêm migration. Giữ head `0034_vote_visibility`, snapshot role tại lúc gửi, quyền gửi theo role/pha/người chết và chính sách công bố sau trận hiện có. Art dùng lại bộ icon trạng thái yêu cầu.

## Bằng chứng

[12 nhóm browser mới](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/queue-results.json") chạy Chromium với HTTP/WebSocket thật và PostgreSQL14: quản trò, ba người chơi, người ngoài; desktop và giả lập 320/390 px. Bao gồm đổi A/B và phản hồi đến trễ, drawer tác động người khác người gửi, liên kết không áp lại, lost ACK, rút yêu cầu, phiên quản trò khác chốt, lỗi tải, DM/nháp, quyền và kết thúc khi đang mở popup.

Ảnh: [hàng đợi desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/request-queue-desktop.png"), [hàng đợi 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/request-queue-320.png"), [hàng đợi 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/request-queue-390.png"), [popup 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/request-review-320.png"), [popup 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/request-review-390.png").

Hồi quy mới gồm **11 nhóm request/DM + 13 drawer người chơi + 14 shell + 9 Role của tôi + 12 cài đặt/điều hành + 17 Chat + 12 Thông báo**. Cộng 12 nhóm queue là **100 nhóm browser**, không có page error. **3 test backend** tập trung và **8 file test frontend**, TypeScript/Vite build đều đạt. Hai kiểm tra unit mới bao phủ merge lịch sử trả chậm và lọc/tìm kết hợp. Kết quả chi tiết được ghi trong [báo cáo tổng hợp](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/queue-verification-results.json"). Kiểm tra này chưa thay UX6.5–UX6.6, checkpoint G, thử thiết bị thật, đo 500 người của UX mới hoặc pilot.

Chạy lại với DB tạm `ma_soi_ux2` trên localhost:55432 đã migrate tới head:

```bash
DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/run_ux3_browser.py --checks queue requests players shell player-role management chat announcements

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/pytest backend/tests/test_role_requests.py backend/tests/test_role_changes_private_messages.py \
  backend/tests/test_content_revisions.py -q --tb=short

npm test --prefix frontend
npm run build --prefix frontend
```
