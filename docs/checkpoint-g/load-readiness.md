# G.5 · Điều kiện nghiệm thu tải

**G.5 chưa hoàn thành.** Đã nghiệm thu 50/100 người trên cấu hình hiện hành; 250/500/lặp 500 còn mở. [Báo cáo mới nhất](SQL_CONNECTION_REPORT_20261210.md) và [điều kiện SQL.7](sql-7-completion-requirements-20261202.md) ghi rõ các gate. Kết quả bước 9 cũ không thay thế kiểm chứng UX mới. Các phép đo chẩn đoán trước đây nằm trong [lịch sử](ARCHIVE.md).

## Khoảng trống của runner cũ

`scripts/load_step_9_5.py` mở WS `/api/rooms/{id}/live?after_sequence=0` và gửi chat theo route cũ. Player hiện dùng sync/live v2 với cursor opaque; đường live numeric cũ bị đóng. Vì vậy không chạy lại nguyên script đó rồi coi kết quả là kiểm chứng UX mới. Cơ chế tạo fixture, thống kê percentile và kiểm đếm DB có thể được dùng lại sau khi sửa adapter giao thức.

## Workload cần triển khai · realistic-v1 theo chủ dự án 2026-12-01

| Thành phần | Yêu cầu |
| --- | --- |
| Dữ liệu | DB tạm riêng; từ chối seed/cleanup ngoài DB và cổng thử được chỉ định. Ghi rõ schema head, cấu hình API/pool/Redis/worker và tài nguyên máy. |
| Kết nối | 20 phòng × 25 player = 500 player đang kết nối; thêm 20 host. Ghi riêng số kết nối của các trang Chromium lấy mẫu. |
| Giao thức | Snapshot `/api/v2/rooms/{id}/channels/snapshot` +read-state; discovery cũ giữ tương thích; recovery `/sync`; WS `/live` v2 dùng cursor được server trả. Gửi tới UUID kênh, không dùng sequence numeric cho player. |
| Chat nền | Một tin/người/25 giây:500 người =20 tin/giây toàn hệ thống,600 giây/12.000 tin; actor/phòng giãn đều, Unicode/emoji, chat chung/đội. Có đối chứng20/30s được chốt trước. Không đổi poll/ACK để giảm tải. |
| Nguồn mới | Reaction qua API v2 đúng nguồn/quyền; public vote với commit/đổi/skip/rút; tách thống kê chat, reaction, vote và host command. |
| Nhịp thao tác | Note GM15s/phòng; vote120s/cửa sổ30s với khoảng80% tham gia, nhóm nhỏ đổi một lần; thêm reaction30s/phòng. Đây là giả định tạm ngoài nhịp chat do chủ dự án cung cấp. Burst cũ là stress-v1, không thuộc baseline mới. |
| Phục hồi | Ngắt/nối lại một nhóm socket, đọc hết trang recovery, kiểm đếm không mất hoặc nhân đôi sự kiện commit. Mốc phục hồi phải gắn đúng tài khoản/phòng. |
| Render | Trang Chromium lấy mẫu ở các phòng, ghi số dòng/DOM, heap, socket và thời gian nguồn tin xuất hiện trong viewport. WS báo invalidation chưa được tính là tin đã hiển thị. |
| Đối chiếu | ID nguồn đã ACK phải có trong DB và nhận đủ bởi các recipient đúng quyền. Phiếu kín/thao tác kín không làm thay đổi payload/metadata của người không liên quan. |

[Contract mới và đối chứng tài nguyên](sql-7-realistic-workload.md): tốc độ cũ5chat/s/100người là tổng hệ thống, tức1tin/người/20s. Mọi kết quả lịch sử giữ nguyên, không coi đã đạt baseline mới. Runner mặc định derive profile thực tế; explicit --rate/--burst vẫn chọn stress-v1 để controller lịch sử không đổi ý nghĩa.

## Tiêu chí và cách báo cáo

- p99 chat hiển thị ≤2 giây; p95 lệnh host hoàn tất ≤500 ms; không mất sự kiện đã commit. Nếu chưa đạt thì lưu số đo thực và điều tra, không tick G.5.
- Tách HTTP ACK, invalidation WS, nguồn được tải qua timeline/changes và render thật. Mẫu render trên một số trình duyệt không chứng minh độ trễ giao diện của toàn bộ 500 thiết bị.
- Báo cáo HTTP status/429, lỗi socket/reconnect, queue outbox, RAM/CPU/DB pool và DOM theo thời gian. Ghi số người/kết nối thực tế, không chỉ số được yêu cầu tạo.
- Chạy smoke 2 phòng trước; sau khi đúng protocol/quyền/đếm nguồn mới chạy 20 phòng/10 phút. So sánh trước/sau chỉ trên cùng cấu hình và workload.
- Lượt local là số đo local. TLS/proxy/mạng ngoài máy và thiết bị thật cần môi trường staging hoặc diễn tập tương ứng trước khi cam kết vận hành.

G.5-A đã đạt về giao thức/quyền/đếm nguồn trong smoke; các tiêu chí tải/render/tài nguyên trên vẫn thuộc G.5-B, chưa có kết quả nghiệm thu.
