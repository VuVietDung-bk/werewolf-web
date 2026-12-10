# UX6 · Quản lý theo tác vụ

Đã hoàn thành **UX6.1–UX6.6**: [điều hướng/cài đặt/điều khiển trận](navigation-settings.md), bảng/drawer người chơi bên dưới, [hàng đợi yêu cầu](requests.md) và [góc nhìn người chơi/vòng đời sau trận](lifecycle.md). Quản lý có tác vụ phù hợp theo quyền; lịch sử, export và ván kế tiếp nằm trong ba tab hiện có.

Bằng chứng đợt cuối ở [lifecycle-verification-results.json](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/lifecycle-verification-results.json"). Các số liệu bên dưới ghi riêng đợt UX6.2; checkpoint G, thiết bị thật, đo 500 người của toàn bộ UX mới và pilot vẫn mở.

## Thay đổi

- Bấm thành viên trong **Chat** hoặc **Thao tác** tại bảng quản trò mở cùng drawer. Chat/kênh và nháp phía sau giữ nguyên; không chuyển tới bảng rồi tìm lại người.
- Drawer có các mục **Trạng thái / Hiệu ứng / Ghi chú / Role và phe / Công bố**. Giết/Hồi sinh ở đầu mục Trạng thái; thêm hiệu ứng và ghi chú có form riêng. Lý do thường vẫn tùy chọn, nằm trong phần thu gọn.
- Header và footer luôn nhìn thấy, body cuộn riêng. Các nút đổi mục đều có mặt trên màn hình nhỏ. Tab giữ focus trong drawer; Escape/Đóng trả focus về nút mở còn tồn tại.
- **Tin riêng** mở đúng DM quản trò–người chơi, dùng timeline/composer hiện có. Không còn hộp tin riêng một chiều riêng biệt trong drawer. Kick chuyển sang hộp xác nhận hiện có, đúng người được mở.
- Xác nhận giết/hồi sinh/công bố tạm đóng drawer rồi mở lại sau xác nhận hoặc hủy. Chỉ một dialog mở tại một thời điểm; dữ liệu đang nhập trong drawer giữ nguyên.
- Bảng dùng hàng gọn với role/phe/icon, hiệu ứng, số ghi chú/yêu cầu chờ. Có tìm theo tên không dấu, số ghế hoặc role, kết hợp lọc trạng thái/phe/hiệu ứng/yêu cầu; nút xóa bộ lọc và tải lại rõ ràng.
- Bảng và drawer dùng cùng nguồn dữ liệu quản trò. Chỉ tải khi host đang mở bảng hoặc drawer trong/sau trận; rời bảng và đóng drawer dừng lịch tải, xóa dữ liệu khỏi provider. Lỗi tải xóa hàng/controls cũ để không thao tác theo dữ liệu chưa xác minh; có nút tải lại.
- Ghi chú tải theo ID người và phiên drawer. Đóng A rồi mở B sẽ có form mới; phản hồi ghi chú A đến trễ không được đưa vào drawer B. Sửa/xóa ghi chú giữ nguyên API và nhật ký cũ.
- Người chơi thường tiếp tục có drawer thông tin công khai, không có role kín/ghi chú/nút host và không tải API bảng quản trò. Quyền server không đổi. Sau trận các form chỉnh sửa khóa.

Không thêm API, schema hoặc migration. Art dùng lại icon role, trạng thái và hiệu ứng đang có.

## Kiểm chứng

[13 nhóm browser mới](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/players-results.json") chạy PostgreSQL14 + HTTP/WebSocket thật, 30 người chơi, host và outsider:

| Phạm vi | Kết quả |
| --- | --- |
| Mở người từ Chat, đúng mục tiêu, không đổi kênh; không tải bảng kín lúc host Chat đang rảnh | Đạt |
| Giết: xác nhận/hủy/commit, chỉ một dialog, chết kín không đổi roster/invalidation người thứ ba | Đạt |
| Hiệu ứng và ghi chú: thêm/gỡ/sửa/xóa, HTML là text, không bắt lý do thường | Đạt |
| Ghi chú A trả chậm sau khi mở B, nháp A không chép sang B | Đạt |
| Đổi phe đúng người, Tin riêng vào đúng DM và giữ nháp general | Đạt |
| 30 hàng, tìm không dấu, lọc kết hợp, số yêu cầu và cùng drawer từ Quản lý | Đạt |
| 320/390 px, các mục và footer, focus trap/Escape, không tràn ngang | Đạt |
| Viewer thường không tải/xem phần host; API bảng/ghi chú trả 403 cho player/outsider | Đạt |
| Giữ kín, công bố roster không tạo tin, hồi sinh hẹn chuyển pha | Đạt |
| Lỗi tải bảng xóa hàng cũ; tải lại khôi phục | Đạt |
| Kick mở một xác nhận đúng người; hủy giữ ghế | Đạt |
| Sau trận chỉ đọc; quay về Chat dừng polling bảng kín | Đạt |

Một số dòng gom các nhóm gần nhau; JSON có đúng 13 nhóm. Hồi quy chạy mới thêm **14 shell + 11 request + 9 Role của tôi + 12 Thông báo**, tổng **59 nhóm browser**, không có page error. Xem [kết quả tổng hợp](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/verification-results.json").

**9 test backend** về game flow, role/DM, revisions, thông báo/lịch, kick và lý do tùy chọn; **7 file test frontend**, TypeScript/Vite build đạt. Đây là kiểm tra tập trung cho UX6.2; không thay nghiệm thu G, thử thiết bị thật hoặc tải 500 người của UX mới. Báo cáo/screenshot gốc UX2–UX3 và UX5 được giữ nguyên, bản hồi quy lần này nằm trong thư mục UX6.

Ảnh: [drawer từ Chat desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/player-drawer-chat-desktop.png"), [bảng desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/player-board-desktop.png"), [bảng 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/player-board-320.png"), [drawer 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/player-drawer-320.png"), [drawer 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/player-drawer-390.png").

Chạy lại với DB tạm `ma_soi_ux2` tại localhost:55432 đã migrate tới head:

```bash
DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/run_ux3_browser.py --checks players shell requests player-role announcements

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/pytest backend/tests/test_game_flow.py backend/tests/test_role_changes_private_messages.py \
  backend/tests/test_content_revisions.py backend/tests/test_public_announcements.py \
  backend/tests/test_scheduled_announcements.py backend/tests/test_optional_reasons.py backend/tests/test_kick.py -q

npm test --prefix frontend
npm run build --prefix frontend
```

[G.1, G.3 và G.4 đã đạt](../checkpoint-g/README.md); tiếp tục G.2, G.5–G.6 trước pilot. [UX6.5–UX6.6 đã hoàn tất](lifecycle.md). [Bằng chứng UX6.3](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/queue-verification-results.json") ghi đợt kiểm tra hàng đợi và hồi quy mới. Kết quả 59 nhóm phía trên ghi nhận riêng đợt UX6.2; [đợt UX6.1/UX6.4](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/tools-verification-results.json") có bằng chứng hồi quy mới.
