# Thư viện role · vận hành và tương thích

Triển khai migration0035–0036 và API mới trước hoặc cùng frontend. API này giữ endpoint mẫu4 role và8 alias v1; bộ mẫu chính mới là `core24`. Bộ đã lưu có revision bất biến, giữ10 revision gần nhất. Thư viện gắn với danh tính khách, không phải tên hiển thị và không tự chuyển sang máy khác; dùng Xuất ZIP trước khi đổi hồ sơ trình duyệt/đăng xuất.

Không downgrade schema khi đã có bộ/icon cá nhân hoặc tùy chọn/icon phòng mới. Migration sẽ từ chối thay vì làm mất dữ liệu. Khi cần rollback giao diện, giữ API/schema mới và dữ liệu; không quay API về phiên bản chỉ biết8 icon. Snapshot/ảnh v1 và bản copy vào phòng giữ nguyên. Chạy `alembic check` sau upgrade trong môi trường triển khai.

Sao lưu PostgreSQL toàn DB bằng quy trình [backup/restore](../step-9/backup-restore.md) hiện có: cả năm bảng `user_role_*`, bytes icon, revision và receipt nằm trong archive. Giữ backup tối đa7 ngày như chính sách đã chốt. Không exclude các bảng mới. Diễn tập mới: `.venv/bin/python scripts/check_rla_storage.py`; script chỉ dùng container QA có label và DB tạm do chính nó tạo, không dùng DB sản phẩm.

Phòng đủ90 ngày bị xóa theo lịch hiện tại; thư viện cá nhân không theo lịch này. Xóa bộ là tombstone để retry không tạo lại, revisions của bộ đã xóa được xóa trong cùng transaction; ảnh chỉ xóa khi không revision còn giữ nào tham chiếu và upload đã hơn7 ngày. Nháp form trong trình duyệt cần lưu bộ trong khoảng này để giữ icon riêng. Không xóa ảnh phòng còn dùng bởi sự kiện/snapshot khi thay bộ; quota phòng tính cả lịch sử, có tái sử dụng ảnh cùng nội dung trong cùng phòng.

Bảo trì riêng, thử preview trước:

```sh
DATABASE_URL=postgresql+psycopg:///?service=ma_soi_prod .venv/bin/python -m app.role_library_maintenance --all
DATABASE_URL=postgresql+psycopg:///?service=ma_soi_prod .venv/bin/python -m app.role_library_maintenance --apply --all
```

Mỗi batch tối đa100 owner/100 stage hết hạn, khóa owner cùng thứ tự với writer; `--all` tiếp tục bằng cursor, có trần10000 batch mỗi lần chạy. Preview không ghi. Khóa writer theo account → session → bộ/phòng; phiên và revision được xác minh lại sau giải mã. Stage15 phút, một stage/người, tổng bytes lưu xem trước256 MiB; preview/commit/đọc file/export/copy ảnh có một slot mỗi worker, quá tải trả429 và Retry-After2s. Parse/normalize chạy thread, không giữ DB lease trong lúc đọc body hoặc giải mã; copy dữ liệu đã chuẩn hóa vẫn dùng transaction để đảm bảo nguyên tử. Theo dõi429, thời gian file, RAM và pool trên cấu hình triển khai; không tăng worker mà bỏ qua tổng ngân sách connection/RAM.

[Ví dụ reverse proxy](../../deploy/nginx-role-library.conf.example) chỉ nâng body limit cho preview ZIP34 MiB và icon1 MiB; không đổi giới hạn chat/vote. Cấu hình timeout ở proxy nên cho phép upload/decode nhưng không chờ vô hạn. Proxy của môi trường triển khai phải cho phép đường dẫn mới, chuyển cookie/Origin và giữ `private, no-store` cho thư viện cá nhân. Static v1/v2 được cache immutable qua mẫu cấu hình hiện có; không đổi byte file đã công bố cùng URL.

`deploy/maintenance.cron.example` có dòng GC riêng. Đây là mẫu để vận hành cài đặt, chưa tự cài cron trên máy hiện tại. Dùng libpq service ngoài repo, không ghi mật khẩu vào cron hoặc báo cáo. Receipt/tombstone là định danh thao tác đã ghi; không xóa rồi chấp nhận lại request ID cũ. Metadata nhỏ này không bị gom vào hạn90 ngày của phòng.

## Giám sát file và ngân sách tiến trình

`GET /internal/metrics` vẫn yêu cầu `METRICS_TOKEN`. Gauge `ma_soi_role_library_file_jobs` trả0/1 cho chính worker đang được scrape, không chứa user/file ID và không chiếm slot file. Tổng hợp theo instance/worker khi triển khai; scrape một cổng cân bằng tải không đủ để suy toàn bộ occupancy. Đối chiếu cùng HTTP429, thời gian request file, RSS/HWM, checkout/wait của pool và heartbeat outbox.

Probe local với một API worker, pool4/overflow0, bộ50×100 role và ZIP31,5 MiB đã chạy tám vòng preview→commit→export. Ở lượt PostgreSQL sau các ca UI, HWM khoảng725 MiB; RSS sau export ổn định gần600 MiB ở vòng6–8. Các vòng đầu có tăng RAM, không lấy số đo một vòng làm ngân sách. Python/Pillow/driver có thể giữ allocator sau tác vụ, không kỳ vọng RSS quay về baseline. Đây là fixture ảnh nhiễu gần quota, không phải art build128px thông thường. Xem số đo cuối và cấu hình cụ thể trong [biên bản](verification.md#tài-nguyên).

Dành khoảng1 GiB RAM mỗi API worker nhận file làm điểm khởi đầu trên staging, rồi đo lại với giới hạn container và tải thực tế. Không coi đây là bảo đảm cho tổng500 người. Ví dụ bốn API worker có thể nhận bốn file cùng lúc: phải cộng RAM cho cả bốn, DB, Redis và outbox; connection budget là tổng `workers × (pool + overflow)` của API, cộng worker/maintenance/giám sát. Slot một file chỉ giới hạn trong từng tiến trình, staging256 MiB mới được kiểm toàn DB. Không tự tăng connection/instance từ kết quả probe nhỏ này.
