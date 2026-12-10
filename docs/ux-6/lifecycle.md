# UX6.5–UX6.6 · Người chơi và các ván trong cùng sảnh

Quản lý của người chơi tập trung vào thông tin, hướng dẫn và việc rời/sang ván mới. Sau trận, quản trò và người chơi dùng các mục Kết quả và Nhật ký trong cùng ba tab Chat / Role / Quản lý.

## Giao diện và quyền

- Trước/trong trận, menu Quản lý của người chơi có **Thông tin phòng / Hướng dẫn**. Danh sách người chơi vẫn ở Chat. Các đường dẫn cũ tới Thành viên đưa về thông tin phòng; Điều hành, cài đặt và bảng quản trò không mở form host cho player.
- Hướng dẫn giải thích chat, yêu cầu role, vote công khai/bí mật, quyền rời phòng và công bố/lưu trữ sau trận. Quyền gửi hiện tại lấy từ context được server cho phép đọc; không tải bảng hay lịch kín của quản trò.
- Người chơi chỉ tự rời ở trạng thái sảnh mở/đóng đăng ký hoặc sau trận. Khi chọn role, đã phát role hoặc đang chơi, giao diện nêu rõ cần liên hệ quản trò. Đây là quy tắc hiện có của API; không đổi luật để cho bỏ ghế giữa ván.
- Sau trận, bấm Quản lý mở ngay **Kết quả & ván mới**. Từ đây có đường sang Chat chỉ đọc, nhật ký, ván kế tiếp và trang chủ. Tên và giải thích kết quả do quản trò nhập.
- Chat khóa composer, chỉnh sửa, reaction và yêu cầu ngay khi metadata phòng báo kết thúc, kể cả khi catalog quyền gửi còn là bản trước đó. Menu/emoji đang mở cũng đóng khi mất quyền. API tiếp tục là nơi chặn lệnh ghi.

## Ván mới và lịch sử

**Ván đang xem** xuất hiện trên Kết quả/Nhật ký khi có nhiều ván được phép mở trong cùng chuỗi. Chọn ván cũ mở nhật ký của ván đó; chọn ván đang hoạt động vào Chat. Tải lại giữ ván được chọn. Trang chủ tiếp tục nhóm cả chuỗi thành một thẻ sảnh, với các ván cũ trong Lịch sử.

Mở ván mới vẫn có xác nhận. Server giữ ván cũ và tạo bản ghi ván kế tiếp theo cơ chế hiện có; dùng lại mã mời, bộ role/icon và ghế đủ điều kiện. Chat, phiếu vote, role đã phát và nháp chat của ván cũ không nhập vào ván mới. Gọi lại lệnh mở ván kế tiếp trả về cùng ván, không tạo thêm phòng hoạt động.

Khi đang xem ván đã kết thúc, danh sách ván được cập nhật định kỳ lúc trang hiển thị và khi lấy lại focus. Vào/rời ván kế tiếp kiểm tra lại danh sách quyền trên server; yêu cầu mở một ID không còn được phép không âm thầm chọn phòng khác. Nút tự rời ván mới chỉ hiện ở sảnh mở/đóng đăng ký, tránh mời người chơi bấm một lệnh chắc chắn bị chặn khi đang chuẩn bị role.

Rời hoặc bị kick khỏi sảnh mới không tước quyền xem ván cũ đã đồng ý công bố. Người đã rời trước trận được xem lại khi trận đó kết thúc theo chính sách hiện có. Người ngoài tiếp tục bị chặn. Khi quản trò đóng sảnh, người đang mở sảnh trở về trang chủ, xóa trạng thái chat cũ và không thấy sảnh đã hủy trong các thẻ lịch sử.

## Nhật ký

Nhật ký có header gọn, thông tin phạm vi công bố/lưu trữ trong phần mở rộng, bộ lọc và nút xuất ở phía trên. Danh sách sự kiện cuộn riêng, nút tải thêm nằm ngoài danh sách. Các sự kiện vào/rời phòng, đóng sảnh và đổi quyền chat có nhãn tiếng Việt; dữ liệu gốc vẫn mở được để đối chiếu.

Mỗi truy vấn/phòng có một phiên tải riêng. Đổi bộ lọc, đổi ván hoặc tháo màn hình sẽ hủy request cũ; phản hồi tải thêm đến muộn không được nối vào kết quả mới. Đồng thời chặn gửi trùng một trang, bỏ sự kiện trùng ID và cung cấp **Tải lại nhật ký** khi lỗi. Nhãn lỗi không còn hiển thị như đang tải vô hạn. JSON/CSV dùng bộ lọc đang áp dụng và quyền export hiện có.

Không thay API, schema hoặc thêm migration; head vẫn là `0034_vote_visibility`. Không thay chính sách công bố toàn bộ cho người từng tham gia đã đồng ý, thời hạn phòng 90 ngày và backup tối đa 7 ngày. Art dùng lại icon yêu cầu/thông báo/trạng thái đang có.

## Kiểm chứng

[16 nhóm browser mới](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/lifecycle-results.json") dùng PostgreSQL14 và HTTP/WebSocket thật: host, hai người chơi, người đã rời, người ngoài; ba ván liên tiếp và một phòng khác để kiểm tra giới hạn tài khoản.

| Phạm vi | Kết quả |
| --- | --- |
| Menu player, Hướng dẫn, reload/Back/Forward, deep link và không tải dữ liệu host | Đạt |
| Rời sảnh trước trận; chặn tự rời sau phát role/đang chơi; API host trả 403 | Đạt |
| Kết thúc với quyền gửi cũ trong cache: Chat khóa ngay, server chặn ghi | Đạt |
| Người từng rời xem chat đội/DM sau trận; outsider không xem/export được | Đạt |
| Lọc và tải JSON/CSV; nội dung giống HTML chỉ là text | Đạt |
| Tải thêm trả muộn khi đổi bộ lọc hoặc ván; lỗi tải và thử lại | Đạt |
| Xác nhận ván mới, giữ mã mời/lịch sử, retry không tạo thêm ván, không mang nháp chat cũ | Đạt |
| Bộ chọn ba ván và một thẻ sảnh; reload; 320/390 px và cuộn riêng | Đạt |
| Rời/kick ván kế tiếp giữ quyền lịch sử; chỉ một phòng hoạt động; đóng sảnh trở về home | Đạt |

Các dòng gộp các ca gần nhau; JSON có đủ 16 nhóm. Hồi quy mới gồm **12 queue + 12 cài đặt/điều hành + 13 drawer người chơi + 14 shell + 9 Role của tôi + 11 request/DM + 12 Thông báo + 13 Vote + 17 Chat**. Tổng **129 nhóm browser**, không có page error. **6 test backend** tập trung, **9 file test frontend** và TypeScript/Vite build đạt. [Báo cáo tổng hợp](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/lifecycle-verification-results.json") giữ nguyên dữ liệu của lần chạy này; các bằng chứng lịch sử được khôi phục sau khi lưu.

Ảnh: [Nhật ký desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/history-desktop.png"), [320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/history-320.png"), [390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/history-390.png"), [Kết quả 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/result-320.png"), [Kết quả 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-6/screenshots/result-390.png").

Các kiểm tra dùng Chromium desktop và viewport giả lập, chưa thay kiểm tra G, thiết bị thật, đo 500 người của UX mới hoặc chủ dự án chơi thử/pilot.

Chạy lại với DB tạm `ma_soi_ux2` tại localhost:55432 đã migrate tới head:

```bash
DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/run_ux3_browser.py --checks lifecycle queue management players shell announcements votes chat player-role requests

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/pytest backend/tests/test_room_replay.py backend/tests/test_kick.py backend/tests/test_transcript.py \
  backend/tests/test_rooms.py backend/tests/test_game_flow.py -q --tb=short

npm test --prefix frontend
npm run build --prefix frontend
```
