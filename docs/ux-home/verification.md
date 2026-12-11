# Kiểm tra wireframe trang chủ · 10/12/2026

**Cập nhật sau báo cáo:** giới hạn nhập mới đã đổi từ 120/80 xuống 20 cho tên phòng/người chơi; [chính sách và lượt kiểm tra mới](../ux-home/name-limits.md). Các số liệu/ảnh cũ bên dưới giữ nguyên theo lượt nghiệm thu trước thay đổi.

**19 nhóm kiểm tra đạt**, không có JavaScript page error hoặc yêu cầu HTTP/HTTPS. [Kết quả có cấu trúc](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/browser-results.json"). Chạy bằng Chromium 120.0.6099.28 trên file local, không chạy API, DB hoặc thao tác phòng thật.

## Phạm vi đã kiểm tra

| Nhóm | Kết quả |
| --- | --- |
| Layout 1440×900, 1024×768, 390×844, 320×740 | Mỗi viewport đi qua 10 trạng thái, tổng 40 tổ hợp; không tràn ngang/chiều cao toàn trang |
| Phòng hiện tại | Host/player/paused đều thấy Tiếp tục trong viewport đầu; không có form tạo/join chắc chắn bị chặn |
| Guest/join | Lỗi tên/mã/consent đặt đúng trường, mã 8 và 16 ký tự, chữ hoa, giữ dữ liệu và phiên khi vào lỗi |
| Join thành công | Mở wireframe sảnh UX1 theo vai người chơi |
| Create | Chặn 31 ghế, giữ nháp sau lỗi/đóng/mở; 30 ghế hợp lệ mở sảnh UX1 theo vai quản trò |
| Popup/keyboard | Vòng Tab trong popup, Escape đóng, focus trở về nút mở; lỗi gửi vẫn có focus trong dialog |
| Phiên khách/logout | Một popup cảnh báo, nhắc quyền quản trò nếu đang host, mặc định Giữ phiên; hủy giữ phòng |
| Lịch sử | 24 sảnh, tìm không dấu, trạng thái không có kết quả; một sảnh mở ba ván và đi tới bố cục nhật ký |
| Mã phòng | Nhãn truy cập ô mã và nút copy tách riêng; copy hoặc chọn mã thủ công nếu bị chặn |
| Lỗi/kết nối | Tải lỗi khác rỗng; Thử lại phục hồi màn; xung đột mô phỏng đưa về phòng hoạt động |
| Home → room | Tiếp tục/tạo phòng/lịch sử giữ tên phòng; menu dùng đúng tên/mã đã truyền từ trang chủ |
| Tên phòng | Bộ đếm `0/120` → `120/120`, không nhập thêm ký tự thứ 121; tạo phòng giữ nguyên tên 120 ký tự |
| Tên dài | Header rút gọn ở bốn viewport, mobile vẫn hiện tên; menu xem đủ, không tràn ngang |
| Chỉnh tên trong bản phòng | Từ chối tên chỉ có khoảng trắng; header/menu/cài đặt đồng bộ, reload giữ tên; ký tự HTML hiển thị như văn bản |

Theo phản hồi chủ dự án, bỏ tên cố định “Làng Sương Mù”/mã “SUONG” ở bản UX1. Đây là dữ liệu minh họa cũ, không phải tên mặc định cho mọi phòng. Giữ giới hạn 120 đã có trong API, thêm bộ đếm và giữ cùng tên từ home vào header/menu/cài đặt; mở UX1 trực tiếp không có ngữ cảnh dùng “Phòng mẫu”.

Trong quá trình kiểm tra đã sửa các lỗi của **bản nháp**: tên bị bóp ở paused 320 px, focus mất sau gửi lỗi và focus cảnh báo logout chưa vào Giữ phiên. Các lần chạy trước sửa được giữ ở `browser-results-before-*.json` và ảnh `before-*.png`; không phải lỗi còn tồn tại trong bản cuối.

## Ảnh để duyệt

| Màn | Desktop | Mobile |
| --- | --- | --- |
| Khách mới | [1440](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/guest-1440.png") | [390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/guest-390.png"), [320](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/guest-320.png") |
| Chưa có phòng | [1440](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/empty-1440.png") | [390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/empty-390.png") |
| Đang là quản trò | [1440](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/active-host-1440.png"), [1024](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/active-host-1024.png") | [390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/active-host-390.png"), [320](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/active-host-320.png") |
| Người chơi / paused | — | [Người chơi 390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/active-player-390.png"), [Paused 320](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/paused-320.png") |
| Lịch sử | [1440](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/history-1440.png"), [chọn ván](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/history-rounds-dialog.png") | [390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/history-390.png"), [danh sách dài 320](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/many-history-320.png") |
| Tải / lỗi / hết phiên | [Loading](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/loading-1440.png"), [lỗi](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/offline-1440.png") | [Lỗi 390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/offline-390.png"), [hết phiên](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/expired-390.png") |
| Form và tài khoản | [Join lỗi](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/guest-join-error.png"), [logout](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/logout-warning.png") | [Create 390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/create-dialog-390.png") |
| Chuyển vào phòng | [Bản khung phòng UX1](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/transition-existing-room.png") | [Tên dài trên header 320](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/room-name-header-320.png"), [menu đủ tên 390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/room-name-menu-390.png") |
| Giới hạn tên | — | [Bộ đếm 120/120 khi tạo phòng](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/screenshots/room-name-counter-390.png") |

[Số đo paused 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-home/layout-measurements.json") lưu vị trí nút Tiếp tục sau sửa. Thanh Bản nháp ở ảnh là công cụ review, không thuộc giao diện sản phẩm.

## Giới hạn

Chỉ xác minh tương tác của prototype và liên kết sang bố cục UX1. Các ván/lịch sử/phiên là dữ liệu giả; chưa chứng minh phân quyền, dữ liệu đúng ván, tạo phiên an toàn, clipboard trên mọi thiết bị hoặc hành vi mạng thật.

Chưa thay code ứng dụng, chưa thử bàn phím ảo/cảm ứng/screen reader trên thiết bị thật. Không đánh dấu UXR-04, UXH triển khai, G.2/G.5 hay SQL.7 hoàn thành. Việc áp dụng vào app phải đi qua các cổng UXH-KT1/2/3 trong checklist.
