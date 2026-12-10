# UX5.3 · Phát và chọn role

Khu Phát role trước đây đặt toàn bộ checkbox ứng viên, tiến độ và form chọn hộ nối tiếp nhau. Bản mới giữ **Phát ngẫu nhiên / Chọn tối đa 3 role** cạnh nhau, tóm tắt ghế/kho và đưa cấu hình dài vào popup.

## Hành vi

- Trước khi phát, quản trò thấy số ghế có người, số bản hoặc số loại trong kho, trạng thái đăng ký và lý do chưa thể bắt đầu. Link đi thẳng tới Bộ role để sửa số bản hoặc Quản lý để đóng đăng ký.
- Phát ngẫu nhiên dùng số bản từng role, tổng bằng số người. Chọn tối đa 3 dùng mỗi loại ứng viên đúng một lần; không dùng số bản và không ép hạn mức phe. Cả hai đều có xác nhận tóm tắt trước khi khóa bộ role.
- **Chọn kho role** mở popup có tìm tên không dấu/lọc phe, chọn/bỏ các kết quả lọc. Hủy không thay đổi kho đã áp dụng. Lựa chọn chế độ/kho giữ qua đổi tab/reload trong phiên, theo quản trò và phòng; đăng xuất/mất quyền xóa nháp.
- Khi draft bắt đầu, header cho biết số người đã nhận, role còn lại và lượt hiện tại. Quản trò thấy người đang chọn, danh sách thứ tự, hoặc chuyển sang danh sách kho còn lại. Danh sách dài có vùng cuộn riêng.
- Role được nhận rời kho; lời mời kế tiếp chỉ gồm role còn lại. Kho còn 2 hoặc 1 thì hiện đúng 2 hoặc 1. Random của người chơi có thể rút từ toàn bộ kho còn hợp lệ, ngoài lời mời hiện tại.
- Người chơi chỉ có lời mời riêng của mình. Danh sách người đã chọn role nào và danh sách kho giảm dần theo tên chỉ hiện ở giao diện quản trò; API phân role vẫn chặn người chơi trong trận.
- **Chọn ngẫu nhiên hộ** mở popup gắn với người/lượt đã bấm, có role đang mời và lý do. Nếu người chơi tự chọn trong lúc popup còn mở, popup thông báo lượt cũ đã kết thúc và khóa xác nhận. Mở lại ở lượt khác sẽ xóa lý do cũ.
- Nếu phản hồi lệnh bị mất, client tải trạng thái thật từ server trước khi cho thao tác tiếp. Không tự gửi lại lệnh Random hộ cho lượt mới. Sau khi đủ người nhận role, quay về màn phân role và nút bắt đầu Ngày 0 hiện có. Khi vào trận, Phát role ẩn khỏi sidebar.

Bộ icon pixel dùng lại asset hiện có; không tạo hình mới cho cùng loại role.

## Chặn chọn nhầm lượt ở server

`POST /api/rooms/{id}/roles/draft/host-random` nhận thêm trường tùy chọn:

```json
{"reason": "Người chơi vắng mặt", "expected_turn_index": 2}
```

Client mới luôn gửi lượt đã mở trong popup. Server khóa hàng phòng, kiểm tra quyền/trạng thái và so sánh lượt trước khi rút role. Lượt đã đổi trả **409**, không đổi người tiếp theo. Hai lệnh cùng lượt đến đồng thời chỉ một lệnh được áp dụng. Trường vẫn tùy chọn để tương thích client cũ; client cũ không gửi trường này giữ hành vi trước đây.

Không thêm bảng hay migration. Cập nhật cả backend/frontend để có kiểm tra lượt mới. Quy tắc pool và phân role không đổi.

## Kiểm chứng

[9 nhóm browser](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/distribution-results.json") dùng Chromium, HTTP/WebSocket và PostgreSQL14 thật trên DB tạm:

| Kiểm tra | Kết quả |
| --- | --- |
| Hai chế độ cùng chỗ; đăng ký/sai tổng số bản; thay đổi cập nhật trực tiếp | Đạt |
| Hủy xác nhận không phát; xác nhận random phát đúng hai suất | Đạt |
| Vào trận ẩn Phát role, catalog chỉ đọc | Đạt |
| Popup kho 33 role, tìm/lọc/chọn hàng loạt, hủy/áp dụng/reload, 320 px | Đạt |
| Kho thiếu role chặn bắt đầu, có hướng dẫn và sửa tại chỗ | Đạt |
| Đổi mode giữ kho; draft dùng ba loại có số bản bằng 0 | Đạt |
| Ba lời mời riêng; role đầu đã nhận rời kho | Đạt |
| Hai lời mời; player Random làm popup host cũ bị khóa; API cũ lượt nhận 409 | Đạt |
| Một lời mời; Random hộ mất ACK vẫn phân đúng một lần, đủ ba role khác nhau | Đạt |

Hồi quy chạy mới: **14 nhóm thư viện/modal** trong [library-editor-results.json](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/library-editor-results.json"), **14 nhóm điều hướng** trong [distribution-shell-results.json](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/distribution-shell-results.json"), tổng **37 nhóm browser**, không có page error. **8 test backend** về role/icon/draft, gồm race/retry/lượt cũ mới bổ sung; **7 file test frontend**, TypeScript/Vite build đều đạt. Các báo cáo/screenshot UX2 gốc được giữ nguyên.

Ảnh: [tiến độ desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/distribution-progress-desktop.png"), [cấu hình 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/distribution-config-390.png"), [chọn kho 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/pool-picker-320.png"), [Random hộ 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/host-random-390.png").

Chạy lại trên DB tạm `ma_soi_ux2` ở localhost:55432 đã migrate tới head:

```bash
DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/run_ux3_browser.py --checks distribution roles shell

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/pytest backend/tests/test_draft.py backend/tests/test_roles.py backend/tests/test_icons.py -q
```

[UX5.4–UX5.5 đã hoàn thành](player-role.md): Role của tôi, badge đến lượt ở Chat và form yêu cầu. Thiết bị thật và tải 500 người của UX mới vẫn thuộc kiểm tra G.
