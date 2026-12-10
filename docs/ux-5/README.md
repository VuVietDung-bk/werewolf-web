# UX5 · Workspace Role

Hoàn thành **UX5.1–UX5.5** ngày 2026-11-21. [UX5.3 · Phát/chọn role](distribution.md) có khu cấu hình gọn, popup kho/Random hộ và kiểm tra lượt cũ. [UX5.4–UX5.5 · Role của tôi và yêu cầu](player-role.md) bổ sung báo đến lượt trong Chat, thẻ role đầy đủ và form yêu cầu dùng chung nháp với DM. Tiếp theo là UX6 · Quản lý.

Các mục dưới ghi phần thư viện/modal UX5.1–UX5.2. [Nghiệm thu toàn UX5](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/player-role-verification-results.json") chạy mới 57 nhóm browser; xem biên bản UX5.4–UX5.5 ở liên kết trên cho kiểm thử mới nhất.

## Thay đổi

- Danh mục dùng hàng gọn có icon pixel, tên, phe, loại và kết quả **Tiên tri soi ra**. Tìm tên có/không dấu, lọc phe tùy chỉnh và chủ động/bị động; các bộ lọc kết hợp được. Mô tả dài không kéo giãn mọi hàng.
- Bấm tên/icon để mở drawer xem mô tả đầy đủ, đội chat và quyền liên hệ. Nội dung vẫn là văn bản, kể cả chuỗi giống HTML. Quản trò có Sửa/Xóa và sửa số bản ngay tại hàng trước khi phát; người chơi chỉ đọc.
- Modal tạo/sửa có chiều cao ổn định, body cuộn riêng và footer luôn nhìn được. Mô tả cố định **180 px**, không resize khi đổi chủ động/bị động. Tiêu đề ngắn để tên role dài không đẩy form xuống.
- Lỗi tên, mô tả, phe và Tiên tri soi ra nằm tại trường; tên trùng được báo tại tên. Lỗi cấu hình quyền hoặc upload nằm cạnh nhóm tương ứng. Khi lưu/upload, các trường khóa để tránh sửa thêm trong lúc yêu cầu đang chạy.
- Đóng bằng ×/Esc giữ nháp theo quản trò + phòng + role trong phiên trình duyệt; khi trở lại có nút mở nháp. **Hủy nháp** bỏ thay đổi, Lưu thành công xóa nháp. Đổi tab hoặc reload vẫn khôi phục được. Đăng xuất/mất quyền xóa cả bộ nháp và bộ nhớ dự phòng.
- Sửa từ nháp cũ lấy số bản hiện tại của danh mục khi gửi, tránh ghi đè số bản vừa sửa tại hàng. Giữ nguyên kiểm tra quyền/khóa bộ role ở server.
- Icon mẫu dùng bộ art đã có. Upload có preview, báo giới hạn PNG/WebP/JPEG tĩnh **1 MiB, 512 × 512 px**, giữ kiểm tra server. Thiếu art có icon dự phòng.
- Đổi tên bộ role nằm trong mục **Cài đặt bộ role** thu gọn ở cuối thư viện.

Phần thư viện/modal không thay schema/API hay thêm migration. Catalog tiếp tục chỉ lấy định nghĩa công khai; endpoint phân role toàn bộ vẫn dành cho quản trò. Sau bắt đầu, danh mục dùng snapshot và khóa sửa.

## Kiểm chứng

[14 nhóm kiểm tra Role](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/library-editor-results.json"), [14 nhóm điều hướng](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/shell-results.json") và [11 nhóm yêu cầu role](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/request-results.json") đều đạt, không có lỗi JavaScript trong các phiên Chromium. Bộ fixture bắt đầu với 33 role, tạo thêm thành 34; hai người chơi, quản trò và người ngoài phòng dùng các phiên độc lập.

| Phạm vi | Bằng chứng |
| --- | --- |
| Danh mục dài, cuộn riêng, lọc kết hợp | 33–34 role, tên 80 ký tự, mô tả dài và tìm không dấu |
| Drawer | Mô tả đủ, Tiên tri soi ra, HTML hiển thị nguyên văn; Tab giữ focus, Escape trả focus |
| Modal/nháp | Active ↔ passive không đổi chiều cao; đóng/đổi tab/reload khôi phục, Hủy/Lưu xóa đúng nháp |
| Dữ liệu khi sửa | Nháp cũ không ghi đè số bản vừa được cập nhật từ phiên khác |
| Upload/lỗi | SVG, file hơn 1 MiB, ảnh rộng 513 px bị chặn; PNG 32 px được lưu và preview; lỗi 503 giữ form để thử lại |
| Quyền/snapshot | Player xem mọi mô tả/icon nhưng không có nút sửa; API sửa/phân role chặn player, outsider bị chặn catalog; đang chơi chỉ đọc |
| Mobile/art | 320/390 px không tràn ngang; textarea 180 px/footer trong viewport; art hỏng chuyển sang glyph |
| Hồi quy | Luồng sảnh → phát → Ngày 0, ba tab, chat đội, quyền, request/review/nháp/retry và sau trận |

Ngoài browser: **7 test backend** trong `test_roles.py`, `test_icons.py`, `test_draft.py`; **7 file test frontend**, TypeScript và Vite build đều đạt. Đây là kiểm tra tập trung cho thay đổi Role; bằng chứng đầy đủ trước đó ở [Checkpoint F](../checkpoint-f/README.md). Không dùng kết quả này để thay cho thiết bị thật, kiểm tra G hoặc thử tải 500 người.

Ảnh: [desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/catalog-desktop.png"), [danh mục 320](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/catalog-320.png"), [danh mục 390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/catalog-390.png"), [modal 320](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/editor-320.png"), [modal 390](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/editor-390.png").

Chạy lại với database tạm `ma_soi_ux2` tại localhost:55432 đã migrate tới head:

```bash
DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/run_ux3_browser.py --checks roles shell requests

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/pytest backend/tests/test_roles.py backend/tests/test_icons.py backend/tests/test_draft.py -q

npm test --prefix frontend
npm run build --prefix frontend
```

Runner từ chối dùng DB/cổng khác và tự dừng API/preview do nó tạo. Script Role xóa phòng/người dùng fixture sau khi chạy. Các báo cáo/screenshot UX2–UX3 gốc được giữ nguyên; bản kết quả hồi quy lần này nằm trong thư mục UX5.
