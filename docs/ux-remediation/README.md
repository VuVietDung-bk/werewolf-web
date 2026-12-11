# Xử lý UXR và triển khai trang chủ · 11/12/2026

**Cập nhật sau báo cáo:** giới hạn nhập mới đã đổi từ 120/80 xuống 20 cho tên phòng/người chơi; [chính sách và lượt kiểm tra mới](../ux-home/name-limits.md). Các số liệu/ảnh cũ bên dưới giữ nguyên theo lượt nghiệm thu trước thay đổi.

Đợt này sửa các phát hiện trong [lượt đánh giá UX](../ux-review-20261210/README.md) và đưa [thiết kế trang chủ đã duyệt](../ux-home/PLAN.md) vào ứng dụng. Đã nghiệm thu UXR và UXH qua 57 nhóm UI trên mỗi cấu hình; không có page error. Trạng thái từng cổng nằm trong [ma trận nghiệm thu](completion.md).

## Thay đổi trong sản phẩm

| Phát hiện | Hành vi sau sửa |
| --- | --- |
| UXR-01a/b · Phiên khách | Giải thích cookie tối đa 30 ngày và việc quay lại bằng cùng hồ sơ trình duyệt. Đăng xuất có một cảnh báo, mặc định **Giữ phiên**. MVP chưa hỗ trợ lấy lại danh tính sau mất cookie/đăng xuất; nhập lại tên không lấy lại ghế hoặc lịch sử. Mất quyền truy cập không có nghĩa dữ liệu DB đã bị xóa. |
| UXR-02 · Đồng bộ trước trận | Header, quyền, tiến độ chọn role và role đã nhận cùng cập nhật khi phát ngẫu nhiên hoặc chọn lần lượt. Nhận snapshot được cấp quyền dù bộ đếm sự kiện công khai không tăng; tuần tự hóa refresh và bỏ response thuộc lần chọn phòng trước. Không thay bộ đếm công khai bằng số lượng sự kiện kín. |
| UXR-03 · Mục tiêu yêu cầu | Popup xét yêu cầu để trống người cần thao tác. Quản trò chọn rõ người trước khi mở drawer; không đoán mục tiêu từ nội dung người gửi. |
| UXR-04 / UXH · Trang chủ | Dùng nền xám, thanh bên và kiểu chữ của phòng; phòng hiện tại/Tiếp tục ở đầu. Tạo/vào bằng popup, lịch sử một dòng mỗi sảnh, tìm không dấu và chọn đúng ván. Back giữ tab, truy vấn và vị trí cuộn trong lần mở app. |
| UXR-05 · Công bố | Composer và preview ghi đúng Đăng ngay hoặc pha kế tiếp, gồm Đêm → Ngày. Trạng thái kín không tự xuất hiện công khai. |
| UXR-06 · Xác nhận | Form kick/mở vote/tạm dừng/kết thúc là xác nhận cuối, không hỏi cùng quyết định hai lần. Đổi role/phe/đội và xóa ghi chú dùng confirm của app. Chuyển pha, giết/hồi sinh và công bố vẫn cần xác nhận. |
| UXR-07a/b · Soạn role | Nạp bộ mẫu cạnh Thêm role khi thư viện trống. Luật/phe/soi ra/quyền đứng trước phần icon thu gọn có preview; mô tả giữ 180 px khi đổi loại. Giữ upload có giới hạn và nháp khi đóng popup. |
| UXR-08 · Link | Normal/visited `#bdc5ff`, hover `#e0e4ff`, underline và focus bàn phím. Tương phản trên nền `#313338`: **7,58:1** và **10,06:1**, vượt mục tiêu 4,5:1. Visited cùng màu theo CSS; không đọc trạng thái lịch sử duyệt web bằng JavaScript. |
| UXR-09 · Tra yêu cầu | Link mang ID request; API/JSON/CSV lọc đúng nguồn gửi, xét/rút và thao tác liên kết. Dùng được cả khi nguồn nằm sau 50 sự kiện đầu. Back về đúng DM/vị trí đọc. Kiểm tra quyền ván kết thúc trước khi đọc request. |
| UXR-10 · Nhật ký | Tiêu đề tiếng Việt; số bản, role, sửa/xóa có tóm tắt trước/sau. Nhóm những sự kiện liên quan liền nhau để mở xem; giữ nguyên toàn bộ nguồn, sequence và export. Role được sửa từ bản này có snapshot trước/sau; event cũ không bị viết lại hoặc suy diễn lịch sử thiếu. |
| UXR-11 · Lỗi và phục hồi | Phân biệt offline, lỗi tải quyền HTTP và kết nối trực tiếp. Giữ nháp/nội dung đã được phép đọc, chặn gửi khi quyền chưa xác minh, có retry. HTTP JSON có hạn 15 giây, upload Blob 60 giây; timeout ghi rõ khả năng thao tác đã được lưu, không tự phát lại POST. |
| UXR-12 · Slow mode | Countdown tính từ thời gian hiện tại, không bắt đầu 3/11 khi đặt 2/10 giây. Enter lúc chờ giữ nháp và không gửi thêm; quản trò được miễn. |
| UXR.N1 · DM sau trận | Đã tái hiện hai mục cùng active bằng cách trì hoãn response phòng khi catalog sau trận tới trước. Giữ participant trong định danh route và mặc định DM của chính người chơi; sau sửa chỉ một mục active, không đổi nhầm hội thoại. [Đối chứng](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-remediation/postgres/sidebar-before-fix.json"), [ảnh trước](postgres/screenshots/legacy-postgame-duplicate-active.png), [ảnh sau](postgres/screenshots/postgame-late-room-single-DM.png). |

Tên phòng ở home/header/menu/cài đặt lấy dữ liệu thật từ quản trò, tối đa **120 ký tự**, có bộ đếm khi tạo/sửa. Header rút gọn; menu xuống dòng để xem đủ tên, kể cả mobile. “Làng Sương Mù” chỉ từng là tên minh họa trong wireframe.

## Cách kiểm tra và bằng chứng

Tài khoản, phòng, role, tin, yêu cầu, vote và kết quả được tạo bằng thao tác Chromium/Playwright trên UI thật. Không gọi hàm trong source, không seed nghiệp vụ bằng SQL/API. Các bài backend/unit chạy riêng để kiểm tra quyền, giao dịch và nhánh dữ liệu khó quan sát bằng mắt; không được tính thành thao tác UI.

Các fault injection được ghi rõ: offline trình duyệt; lỗi HTTP 403/429/503 trên request UI thực sự phát; giữ hoặc làm mất ACK sau commit; response phòng tới trễ; xóa cookie để server trả 401 thật. Đóng/mở browser dùng hồ sơ trình duyệt persistent thực sự. Bản đối chứng N1 được lưu riêng; runner hiện tại không sửa source để giả lập phiên bản cũ.

| Nhóm | PostgreSQL | Redis + worker | Chạy lại |
| --- | --- | --- | --- |
| Tích hợp ván đầy đủ | [28 nhóm](verification.md) | [28 nhóm](verification.md) | `--suite core` |
| Vòng đời, ba ván/sảnh, role và danh tính | [Kết quả](verification.md) | [Kết quả](verification.md) | `--suite lifecycle` |
| Trang chủ, ACK, tên dài và timeout | [Kết quả](verification.md) | [Kết quả](verification.md) | `--suite home` |
| Dialog, focus, reflow | [5 nhóm](verification.md) | [5 nhóm](verification.md) | `--suite mobile` |
| Biên form, quyền, tải chậm và hết phiên | [Kết quả](verification.md) | [Kết quả](verification.md) | `--suite edges` |
| Backend trên DB mới | [290 bài, không lỗi](verification.md) | Không cộng lại thành số UI | `.venv/bin/pytest backend/tests -q` |
| Frontend | [12 file test](verification.md), [TypeScript/build](verification.md) | Cùng source | `npm test --prefix frontend` và `npm run build --prefix frontend` |

Cấu hình thử: PostgreSQL 16 riêng tại `127.0.0.1:55432`, DB UI `ma_soi_uxr`; Redis 8 riêng tại `56379`; API `8027`, Vite `4177`. DB backend sạch tách riêng `ma_soi_uxr_regressions`. Runner sở hữu API/Vite/worker và dừng các tiến trình đó khi xong; từ chối khởi động nếu cổng app đã có dịch vụ. Không dùng DB ứng dụng đang phát triển.

```bash
.venv/bin/python scripts/run_uxr_checks.py --mode postgres --suite core lifecycle home mobile edges
.venv/bin/python scripts/run_uxr_checks.py --mode redis --suite core lifecycle home mobile edges
```

Cần chuẩn bị PostgreSQL/Redis thử và migration 0034 trước khi chạy; xem [cách dựng môi trường và chạy lại](RUN.md). Script không tự xóa DB hoặc dừng dịch vụ có sẵn. Xem [biên bản kiểm chứng](verification.md) để đối chiếu source và kết quả cuối.

## Triển khai và giới hạn

Không đổi schema; Alembic check trên DB sạch không có thay đổi cần migration. Cập nhật API và frontend cùng đợt để filter `request_id` có hiệu lực. Guest vẫn là phiên khách, không có nút khôi phục giả. Không đổi luật role, quyền kín, chính sách công bố hay hạ tầng production.

Bốn viewport là **1440×900, 1024×768, 390×844, 320×740**. Có kiểm tra vùng nhìn ngắn và CDP 720×450 CSS px/DPR 2 tương đương reflow 200% trên màn 1440×900, reduced motion và bàn phím. Đây là giả lập Chromium; không thay máy iOS/Android thật, bàn phím ảo thật, screen reader hoặc zoom bằng thanh trình duyệt. G.2 vẫn mở.

Đợt này không đo tải 500 người, DOM/heap dưới tải hoặc pilot. G.5/SQL.7 và G.6 giữ trạng thái riêng. `CHECKLIST.md` và `WEB_PLAN.md` vẫn được gitignore, không đưa vào commit.

## Ảnh giữ để review

- Trang chủ desktop1440: [trước sửa](../ux-review-20261210/screenshots/109-home-active-room.png), [sau sửa](postgres/screenshots/active-host-1440.png).
- [Home320 có Tiếp tục](postgres/screenshots/active-host-320.png), [tên phòng120 ký tự](postgres/home/screenshots/long-room-name-320.png).
- [Popup kick320](postgres/screenshots/kick-final-dialog-320.png), [editor role320](postgres/screenshots/role-editor-rules-320.png), [chọn rõ mục tiêu](postgres/screenshots/request-explicit-target.png).
- [Preview công bố đúng pha](postgres/screenshots/scheduled-death-correct-preview.png), [link nhật ký320](postgres/screenshots/transcript-links-320.png).

Theo yêu cầu dọn docs, JSON/log/ảnh lặp được giữ ngoài Git trong [kho QA local](../QA_ARCHIVE.md). Các số liệu SQL/connection hiện hành vẫn giữ vì còn phục vụ cổng tải chưa hoàn thành.
