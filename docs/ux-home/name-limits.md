# Giới hạn tên và hiển thị trên màn hình nhỏ · 11/12/2026

Theo yêu cầu mới sau nghiệm thu UXR/UXH, giới hạn **tên phòng và tên hiển thị người chơi đều là 20 ký tự** cho dữ liệu nhập mới. Tên phòng được kiểm tra khi tạo và khi đổi tên; tên người chơi được kiểm tra khi tạo phiên. Bộ đếm/gợi ý và API dùng cùng giới hạn.

| Loại | Giới hạn | Cách hiển thị |
| --- | --- | --- |
| Tên phòng | 20 | Header một dòng có dấu ba chấm khi thiếu chỗ; menu xem đầy đủ. Home xuống dòng khi cần, vẫn ưu tiên Tiếp tục. |
| Tên người chơi | 20 | Tên tác giả chat, kênh riêng và hàng thành viên một dòng có dấu ba chấm; title giữ tên đầy đủ, popup người chơi có toàn bộ tên. |
| Tên role / phe / đội tùy chỉnh | Giữ giới hạn hiện có | Luật role vẫn viết tự do. Tên đội ở danh sách kênh dùng cùng cách rút gọn; nội dung chi tiết được xem ở màn/popup tương ứng. |

Chọn 20 cho hai tên xuất hiện nhiều nhất trong các vùng hẹp. Giới hạn số ký tự không bảo đảm một tên luôn vừa một dòng: 20 chữ W rộng hơn 20 chữ i. Vì vậy layout vẫn cần `min-width: 0`, ellipsis ở hàng gọn và xuống dòng ở nơi xem chi tiết; không thu nhỏ font hoặc cắt dữ liệu đã lưu theo chiều rộng màn hình.

## Unicode và tương thích

- Chuẩn hóa tên sang NFC rồi đếm Unicode code point, thống nhất tiếng Việt có dấu giữa browser/API; bỏ khoảng trắng đầu/cuối khi gửi.
- Form chặn quá 20 trong controlled value, kể cả dán; không cắt giữa surrogate pair của emoji. `maxlength` native là 40 đơn vị UTF-16 để không chặn nhầm tên có 20 emoji; giá trị thực vẫn tối đa 20 code point.
- Giữ nguyên tên phòng/người chơi cũ và nhật ký. Không có migration thu hẹp cột DB hoặc tự đổi tên trong dữ liệu. Cập nhật API trước hoặc đồng thời frontend mới vì form có thể bỏ trường `name` khi không đổi tên.
- API settings cho phép bỏ `name` để giữ tên cũ khi chỉ đổi số ghế/đăng ký. Form tự bỏ trường này nếu không đổi tên; đổi sang tên mới phải tuân giới hạn 20. Replay bằng request ID vẫn được kiểm tra như trước.

## Kiểm tra

Bộ backend cuối đạt **291/291 bài**; frontend đạt **13 file test**, TypeScript và build thành công. Không đổi schema DB.

- API: từ chối 21 ký tự trước khi tạo/ghi; chấp nhận 20 chữ có dấu hoặc 20 emoji; tên ghép dấu chuẩn hóa đúng; đọc lại tên cũ 120/80 ký tự, đổi cài đặt khác và replay không làm đổi tên cũ; nhật ký còn đúng giá trị gốc.
- UI qua thao tác thật: tạo phòng và player bằng tên rộng, gửi chat, mở danh sách/popup người chơi, đổi tên thành 20 emoji và quay về home. Suite names đạt **4/4 nhóm trên từng cấu hình PostgreSQL và Redis**. Bốn viewport **1440×900, 1024×768, 390×844, 320×740**; không tràn ngang, tên tác giả/hàng thành viên gọn một dòng, menu/popup đọc đủ tên và thấy Tiếp tục.
- Chạy lại suite home/edges/mobile: **19 nhóm đạt** trên PostgreSQL, gồm bộ đếm20, paste emoji, submit lặp, ACK, đổi settings, focus/scroll và tên cũ.
- Wireframe và khung phòng liên kết đã đồng bộ chính sách; **19 nhóm prototype đạt**. Prototype là bản nháp riêng, không thay kiểm tra app.

Lệnh chạy lại trong môi trường QA riêng:

```bash
.venv/bin/python scripts/run_uxr_checks.py --mode postgres --suite names home edges mobile
.venv/bin/python scripts/run_uxr_checks.py --mode redis --suite names
npm test --prefix frontend
npm run build --prefix frontend
```

Raw JSON/ảnh được ghi vào `.local/ux-evidence/latest/`, ngoài Git. Đây là kiểm tra viewport Chromium, không thay thiết bị thật hoặc nghiệm thu tải 500.
