# G.5 · Điều kiện trước lượt đo mới

**Chưa chạy tải 500 người trên UX mới.** Kết quả bước 9 cũ không được dùng thay G.5. Runner mới cho protocol v2 còn cần triển khai và chạy smoke trước lượt đo chính.

## Khoảng trống của runner cũ

`scripts/load_step_9_5.py` mở WS `/api/rooms/{id}/live?after_sequence=0` và gửi chat theo route cũ. Player hiện dùng sync/live v2 với cursor opaque; đường live numeric cũ bị đóng. Vì vậy không chạy lại nguyên script đó rồi coi kết quả là kiểm chứng UX mới. Cơ chế tạo fixture, thống kê percentile và kiểm đếm DB có thể được dùng lại sau khi sửa adapter giao thức.

## Workload cần triển khai

| Thành phần | Yêu cầu |
| --- | --- |
| Dữ liệu | DB tạm riêng; từ chối seed/cleanup ngoài DB và cổng thử được chỉ định. Ghi rõ schema head, cấu hình API/pool/Redis/worker và tài nguyên máy. |
| Kết nối | 20 phòng × 25 player = 500 player đang kết nối; thêm 20 host. Ghi riêng số kết nối của các trang Chromium lấy mẫu. |
| Giao thức | Discovery `/api/v2/rooms/{id}/channels`; recovery `/sync`; WS `/live` v2 dùng cursor được server trả. Gửi tới UUID kênh, không dùng sequence numeric cho player. |
| Chat nền | 25 tin/giây toàn hệ thống trong 600 giây, chia đều phòng và sender; có Unicode/emoji, chat chung và đội theo quyền. Không vô tình đo toàn lỗi 429 của cùng một sender. |
| Nguồn mới | Reaction qua API v2 đúng nguồn/quyền; public vote với commit/đổi/skip/rút; tách thống kê chat, reaction, vote và host command. |
| Burst | 50 lệnh host trong một giây trên nhiều phòng; request ID riêng cho ý định mới, cùng ID khi retry một ý định. |
| Phục hồi | Ngắt/nối lại một nhóm socket, đọc hết trang recovery, kiểm đếm không mất hoặc nhân đôi sự kiện commit. Mốc phục hồi phải gắn đúng tài khoản/phòng. |
| Render | Trang Chromium lấy mẫu ở các phòng, ghi số dòng/DOM, heap, socket và thời gian nguồn tin xuất hiện trong viewport. WS báo invalidation chưa được tính là tin đã hiển thị. |
| Đối chiếu | ID nguồn đã ACK phải có trong DB và nhận đủ bởi các recipient đúng quyền. Phiếu kín/thao tác kín không làm thay đổi payload/metadata của người không liên quan. |

## Tiêu chí và cách báo cáo

- p99 chat hiển thị ≤2 giây; p95 lệnh host hoàn tất ≤500 ms; không mất sự kiện đã commit. Nếu chưa đạt thì lưu số đo thực và điều tra, không tick G.5.
- Tách HTTP ACK, invalidation WS, nguồn được tải qua timeline/changes và render thật. Mẫu render trên một số trình duyệt không chứng minh độ trễ giao diện của toàn bộ 500 thiết bị.
- Báo cáo HTTP status/429, lỗi socket/reconnect, queue outbox, RAM/CPU/DB pool và DOM theo thời gian. Ghi số người/kết nối thực tế, không chỉ số được yêu cầu tạo.
- Chạy smoke 2 phòng trước; sau khi đúng protocol/quyền/đếm nguồn mới chạy 20 phòng/10 phút. So sánh trước/sau chỉ trên cùng cấu hình và workload.
- Lượt local là số đo local. TLS/proxy/mạng ngoài máy và thiết bị thật cần môi trường staging hoặc diễn tập tương ứng trước khi cam kết vận hành.

Các mục trên là phần việc còn lại của G.5, không phải kết quả đã đạt.
