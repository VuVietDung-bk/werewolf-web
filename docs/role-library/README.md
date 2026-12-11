# Bộ role ở trang chủ

Mở **Bộ role** trong thanh bên trang vào làng. Bạn có thể chuẩn bị bộ trước khi mở phòng, hoặc mở thư viện ở tab khác trong lúc đang chơi. Thư viện dùng HTTP khi cần, không mở thêm socket của trận.

1. **Mẫu của game** có bộ cơ bản24 role và bộ khởi đầu4 role. Mở role để đọc đủ luật/quyền; chọn **Sao chép để chỉnh** để có bản riêng. Toàn bộ role mẫu có số bản0: tự đặt số bản ở từng hàng và chọn cách phát Ngẫu nhiên hoặc Chọn1–3.
2. Đặt tên bộ (tối đa40 ký tự), mô tả và chỉnh role bằng popup. Mô tả role chứa điều kiện, giới hạn, ví dụ và ngoại lệ; quản trò thực hiện kết quả bằng tay. Quyền ngày/đêm/bị động/liên hệ quản trò là cấu hình được hệ thống kiểm soát. Icon có thể chọn sẵn hoặc tải ảnh tĩnh PNG/WebP/JPEG, tối đa1 MiB và512×512.
3. Bấm **Lưu bộ**. Nếu chưa có phiên, nhập tên hiển thị ngay tại đây; không cần tạo phòng. Trạng thái **Chưa lưu** là nháp của tab, không phải bộ đã lưu server. Reload có thể tiếp tục nháp; xung đột hai tab không tự ghi đè.
4. **Bộ của tôi** tìm kiếm và tải20 bộ mỗi trang, tối đa50 bộ,100 loại role/bộ. Menu **Các thao tác khác** có sao chép, xuất file, xóa và tạo phòng với bộ đang xem. Bộ có icon riêng nên xuất ZIP để mang đủ ảnh sang máy/phiên khác.
5. **Nhập từ file** → chọn JSON/ZIP → **Kiểm tra và xem trước**. Chưa có bộ/icon nào được ghi ở bước này. Lưu thành bộ mới, hoặc chọn rõ một bộ của mình để thay, xem diff và xác nhận. Tên trùng không tự thay bộ. Preview còn15 phút; đóng/reload rồi mở lại để tiếp tục. [Định dạng file và giới hạn](FILE_FORMAT.md).
6. **Tạo phòng với bộ này**, hoặc chọn bộ trong popup tạo phòng. Ở sảnh, quản trò dùng Role → Bộ role → **Nạp bộ role…** để thay hoặc thêm các role chọn, xem khác biệt rồi xác nhận; **Lưu bộ về thư viện…** mang cấu hình sảnh về thư viện. Trong lúc phân role hoặc đang chơi, không thể áp dụng lại bộ.

Mỗi lần áp dụng tạo bản copy riêng của role, ảnh và tùy chọn phát. Sửa/xóa bộ nguồn không đổi phòng hoặc ván đã dùng. Tên phòng/người chơi tối đa20 ký tự; tên bộ tối đa40, tên role tối đa80 và có popup đọc đủ.

Phiên khách gắn với cookie, tối đa30 ngày. Đăng xuất/mất cookie không thể khôi phục bằng cùng tên hiển thị; hãy xuất ZIP trước khi đổi hồ sơ trình duyệt. Logout xóa nháp/dữ liệu riêng trong client, không xóa thư viện server. Thư viện cá nhân không theo hạn xóa phòng90 ngày. Giữ10 revision gần nhất; ảnh upload chưa được lưu vào bộ có thể bị dọn sau7 ngày. Tổng icon tối đa64 MiB/người,32 MiB/bộ; quota ảnh phòng gồm cả ảnh lịch sử.

Khi mất kết nối sau gửi lệnh, giữ nguyên nháp/lệnh đang chờ và kiểm tra kết quả hoặc thử lại. Client tra xác nhận server và giữ request ID, tránh nhân bộ/phòng sau mất ACK. Nếu server báo revision đã đổi, xem lại bản mới trước khi áp dụng; không tự ghép hoặc cộng số bản.

[Dữ liệu/quyền/API](CONTRACT.md), [vận hành/rollback](OPERATIONS.md), [nguồn art](../art-source/v2/README.md), [biên bản kiểm thử](verification.md).
