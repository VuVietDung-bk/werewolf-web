# Báo cáo kết thúc đợt tối ưu SQL/connection

Ghi chú dọn docs 11/12: riêng raw profiled100 người 114 MiB đã chuyển sang [kho local có hash](../QA_ARCHIVE.md#raw-sql-lon) để repository có thể push; khôi phục file trước khi chạy lại assessor cho lượt đó. Contract/assessment và các kết luận bên dưới giữ nguyên.

Đợt tự động đã kết thúc theo giới hạn **29 giờ tổng thời gian đã chạy** do người dùng chốt. Đã nghiệm thu đến **100 người** trên cấu hình đo hiện hành. **Toàn bộ SQL.7/B4-C/G.5 và mục tiêu500 người chưa hoàn thành.**

Controller dừng trước lượt250: còn162 giây, trong khi riêng lượt đó cần300 giây đo và180 giây dự phòng cleanup/báo cáo. Các cửa sổ bắt buộc còn lại cho250,500 và lặp500 cần tối thiểu2400 giây, chưa tính setup/kiểm toán. Không mở lượt đo dở hoặc đánh dấu500 đạt để kết thúc goal.

## Kết quả đã xác minh

Cấu hình hiện hành: backend `241db6`, SDK `8fb1`, UI `254`; PostgreSQL **14.25**, API **8 worker ×pool20 +overflow0**, tổng160 connection API, ngân sách176/197 slot PostgreSQL. HTTP generator8 process/20 shard,800max/400keepalive; WebSocket room-hash, parent uvloop.

Nhịp cố định **1 tin/người/25 giây**,25 người/phòng. Note15s/phòng, reaction30s/phòng, vote120s/cửa sổ30s/80% tham gia là giả định đo đã công khai.

| Nấc | Phòng/người | Khoảng đo mỗi mode | Render P99 lượt thường | Quản trò HTTP P95 lượt thường | Chờ pool P95 profiler | Kết quả |
| --- | --- | --- | --- | --- | --- | --- |
| [50](sql-7-pg1425-qualified-50-20261210-assessment.json) |2×25|120s|370,989ms|21,931ms|27,931ms;1838lần chờ|Đạt |
| [100](sql-7-pg1425-qualified-100-20261210-assessment.json) |4×25|180s|443,145ms|50,281ms|29,823ms;5053lần chờ|Đạt |
|250/500/lặp500|Chưa mở đo hiện hành|—|—|—|—|Chưa nghiệm thu |

Mỗi nấc đã đạt cả hai mode với12 nhóm hành vi, đúng source/audience, không mất/trùng, current-generator, full raw/cost/actual exit0/cleanup. [Sáu prerequisite mới](sql-6-pg1425-qualified-20261210-assessment.json) cũng đạt; hai profiler không phát sinh chờ (P95null). Không trung bình percentile và không lấy latency profiler thay SLO thường.

Gate giữ nguyên: render P99≤2000ms, quản trò P95≤500ms, conditional chờ pool P95≤50ms hoặcN0; CPU/loop/clientqueue/lịch phát của từng generator phải đạt riêng; raw không truncation, cap1m/PID. Đây là chờ lấy connection trong pool, có cả thời gian được event loop đánh thức, không phải toàn bộ thời gian thực thi SQL.

## Mã nguồn và công cụ đã cải thiện

- Các đợt SQL trước đã gộp query metadata/unread, tái sử dụng SQL typed, gom ACK/metadata250ms và trả connection trước khi chờ mạng. [Nhật ký SQL đã lưu trữ](ARCHIVE.md) giữ bằng chứng từng đợt.
- Context đọc live dùng cached engine configuration view trên **cùng pool**, mỗi lần vẫn là session và query mới. GET read-state dùng AUTOCOMMIT; ACK/snapshotRR giữ transaction. Không cache quyền hoặc kết quả người dùng. [Source review](sql-7-live-context-bind-source-review-20261207.json).
- Đã đối chứng **16×10 và8×20 cùng trần160** bằng ABBA, giữ mọi lượt. Hai profiler A trượt54,527/58,068ms; hai B đạt47,649/49,776ms, rồi hai normal B đạt. B được chọn để nghiệm thu; không đổi tài nguyên giữa normal và profiler. [ABBA](ARCHIVE.md#tra-cuu-va-khoi-phuc "Lưu trữ: docs/checkpoint-g/sql-7-worker-pool-ABBA-20261207.json").
- Bộ phát giữ nhịp thực tế, khai rõ routing/loop/HTTPbudget, theo dõi chi phí PG/Redis, PID/exit/raw đầy đủ; forecast khi tăng cỡ phòng có tính fanout và margin2×.
- Sửa bộ đánh giá offline để tự từ chối sai/mất PGversion/settings và generator reference sai phiên bản. [10 runtimeguard và source review](sql-7-PG-runtime-guard-review-20261210.json), [13 exitguard](sql-7-pg1425-required-exit-gate-tests-20261210.json) đạt; các phép tính/gate cũ giữ nguyên.

Trên14.25 đã chạy toàn bộ **290 test backend**, trong đó6guard chuyên biệt cũng chạy riêng; schema đạt, không skip/error/failure. Proof mới gồm21 nhóm phục hồi,19 nhóm Chromium và30 kiểm tra tính hợp lệ proof. [Validation](sql-7-pg1425-validation-20261210.json), [proof](sql-7-pg1425-proof-20261210.json).

## Kiểm toán, giới hạn và phần còn lại

[Kiểm toán cuối](sql-timebox-final-audit-20261210.json) xác minh lại **106 hash** của cohort hiện hành và tính lại gate50/100 bằng code hiện tại. Controller exit0 là dừng sạch theo timebox, không phải toàn bộ500 đã đạt. [Fixture đã dừng](sql-timebox-fixture-cleanup-20261210.json), các cổng benchmark đóng; raw/cache giữ nguyên, dịch vụ khác không bị tác động. WEB_PLAN.md/CHECKLIST.md vẫn gitignored và không được track.

Epoch14.24 giữ riêng: six/50 đã qua revalidation83hash; lượt100 bị mất môi trường chỉ còn contract/log, không có raw/exit nên chưa xác nhận. Không dùng14.24 làm prerequisite14.25. [R21 chi tiết](ARCHIVE.md#tra-cuu-va-khoi-phuc "Lưu trữ: docs/checkpoint-g/sql-7-R21-progress-20261210.md").

Đã cache gói14.25 theo SHA256 apt; ba binarypostgres/initdb/pg_ctl khớp bản đang đo, giúp restore cùng bản ở lần sau, không cài/downgrade hệ thống. [Cache đã xác minh](sql-7-PG1425-verified-cache-20261210.json).

Còn phải thực hiện250,500, normal500 lặp lại, admission/retention và kiểm toán DOM/heap/socket/CPU/RSS/FD tương ứng. Máy đo có affinity20 CPU, hai Chromium thật và các protocol client; không suy ra máy4 CPU,500 trình duyệt thật, pilot hoặc không rò rỉ dài hạn. Chưa đủ bằng chứng để kết luận phục vụ ổn định500 người. Các gate chưa đạt/thiếu vẫn mở trong checklist; chỉ đợt tự động có thời hạn được đóng theo yêu cầu.

Sau khi kết thúc đợt đo, [lượt dọn dẹp theo yêu cầu](CLEANUP.md) đã lưu trữ lịch sử cũ ngoài Git. Bộ bằng chứng nghiệm thu hiện hành giữ nguyên đường dẫn và hash; các liên kết lịch sử dẫn tới hướng dẫn khôi phục.
