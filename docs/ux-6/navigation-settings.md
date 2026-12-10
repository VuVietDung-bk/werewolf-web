# UX6.1 và UX6.4 · Điều hướng, cài đặt và điều khiển trận

Đã hoàn thành hai mục này. Quản lý chia theo tác vụ và trạng thái phòng; cài đặt không còn nối dài màn Chat hoặc thông tin phòng. UX6.3, UX6.5 và UX6.6 tiếp tục mở.

## Giao diện

- Trước trận: **Thông tin phòng / Thành viên / Cài đặt**. Danh sách ghế tách khỏi thông tin phòng; chỉnh tên, số ghế và nhận người mới trong popup.
- Trong trận, quản trò có **Người chơi / Yêu cầu / Điều hành / Cài đặt** cùng thông tin phòng. Nút **Điều khiển trận** cạnh thanh điều hướng đưa thẳng đến Điều hành từ Chat/Role. Màn nhỏ dùng biểu tượng có tên truy cập bằng trình đọc màn hình.
- Điều hành giữ nút chuyển pha/tiếp tục gọn. Tạm dừng và kết thúc mở form riêng; xác nhận hiện pha, phạm vi công bố và kết quả. Chuyển pha xem trước lịch đang chờ; vòng vote còn mở chặn chuyển pha/kết thúc.
- **Cài đặt** gom phòng, quyền chat/slow mode, chặn từng người và lịch thông báo. Cài đặt phòng chỉ chỉnh trước khi phát role; lịch thông báo mở trong trận. Nút từ Chat/Thông báo mở cùng popup với Quản lý.
- Popup có header/footer cố định, nội dung cuộn riêng, giữ focus, Escape và trả focus về nút mở. Khi cần xác nhận, form tạm đóng rồi mở lại, giữ nội dung khi hủy; chỉ một dialog mở.
- Khi phòng đổi trạng thái, popup không còn phù hợp tự đóng. Sau trận ẩn cài đặt, hiện kết quả/ván mới và nhật ký; người chơi không thấy form quản trò. Đây là phần điều hướng, chưa thay nghiệm thu đầy đủ vòng đời UX6.5–UX6.6.

## Tránh ghi đè và lưu trùng

Cài đặt phòng và chính sách chat có token phiên bản UUID lấy từ sự kiện thay đổi gần nhất; không thêm bảng/cột. Chỉ quản trò nhận token, người chơi nhận `null`. Tin chat hay thao tác không liên quan không làm đổi token.

Popup giữ phiên bản tại lúc mở. Hai cửa sổ cùng sửa thì bản lưu sau bị từ chối 409 và giữ nháp; nút **Tải cài đặt mới** chủ động thay nháp bằng bản hiện tại. Chỉ cập nhật nền không tự ghi đè nội dung đang nhập. Lịch thông báo giữ cơ chế `expected_version` hiện có, dùng chung editor từ hai nơi.

Giao diện gửi `client_request_id`; mất phản hồi thì gửi lại cùng nội dung dùng lại mã trong phiên trang. Server kiểm tra lệnh đã ghi trước kiểm tra phiên bản, nên thử lại không tạo sự kiện thứ hai. Cài đặt phòng mới hỗ trợ cơ chế này; chat/lịch dùng lại cơ chế sẵn có. Token và request ID không được dùng thay quyền quản trò.

API bổ sung `settings_version`, `expected_settings_version`, `policy_version`, `expected_policy_version` và request ID tùy chọn của cài đặt phòng. Client cũ bỏ token vẫn giữ hành vi cũ, gồm retry chính sách chat; client mới luôn gửi token kể cả `null` ban đầu. Cần triển khai backend hỗ trợ các trường này trước hoặc cùng frontend mới. Không cần migration mới; head vẫn là `0034_vote_visibility`.

## Kiểm chứng

[12 nhóm browser mới](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/management-results.json") dùng PostgreSQL14 và HTTP/WebSocket thật, hai cửa sổ quản trò và tài khoản người chơi:

| Phạm vi | Kết quả |
| --- | --- |
| Tách thông tin/thành viên/cài đặt, deep link theo quyền và trạng thái | Đạt |
| Hai cửa sổ sửa phòng/chính sách, giữ nháp khi 409, tải lại chủ động | Đạt |
| Mất phản hồi phòng/chính sách: retry không thêm revision | Đạt |
| Chặn/mở chat đúng người, một dialog, hủy giữ form | Đạt |
| Popup 320/390 px, footer/focus trap/Escape, không tràn ngang | Đạt |
| Bắt đầu trận đóng popup phòng cũ, lịch dùng chung và xung đột phiên bản | Đạt |
| Tạm dừng cần lý do, tiếp tục không phát lịch, vote mở chặn chuyển pha | Đạt |
| Xem trước/chuyển pha phát lịch đúng một lần, kết thúc khóa form | Đạt |

Các dòng gộp tình huống; JSON có đủ 12 nhóm. Hồi quy mới: **14 shell + 13 drawer người chơi + 9 Role của tôi + 12 Thông báo + 13 Vote + 17 Chat**. Tổng **90 nhóm browser**, không có page error. [Kết quả tổng hợp](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/tools-verification-results.json") lưu cả các báo cáo của lần chạy này; bằng chứng lịch sử của các bước trước được giữ nguyên.

**127 test backend**, **7 file test frontend**, TypeScript/Vite build và Alembic schema/model đều đạt. Hai test backend mới kiểm tra tranh chấp đồng thời, retry/mã trùng, quyền, token riêng, thay đổi không liên quan và tương thích client cũ. Đây chưa phải checkpoint G, thử thiết bị thật, đo 500 người của UX mới hoặc pilot.

Ảnh: [Cài đặt desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/management-settings-desktop.png"), [chat 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/chat-settings-320.png"), [chat 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/chat-settings-390.png"), [kết thúc 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/finish-popup-320.png"), [kết thúc 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/finish-popup-390.png").

Chạy lại với DB tạm `ma_soi_ux2` tại localhost:55432, đã migrate tới head:

```bash
DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/run_ux3_browser.py --checks management shell players player-role announcements votes chat

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/pytest backend/tests -q --tb=short --maxfail=3

npm test --prefix frontend
npm run build --prefix frontend

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/alembic -c backend/alembic.ini check
```
