# Workload thực tế và đối chứng tài nguyên · 2026-12-01

Theo yêu cầu chủ dự án, baseline mới là `realistic-v1`: mỗi người chơi gửi một tin mỗi **25 giây**, nằm giữa khoảng 20–30 giây. Đây là tổng tin của một người trên các kênh, không phải tốc độ riêng cho từng kênh. Sender và phòng được giãn đều; lịch mở, không chờ phản hồi trước rồi mới phát ý định kế tiếp. `--chat-interval-seconds 20|25|30` cho phép đối chứng hai đầu khoảng; phải chốt trước mỗi cohort.

Cấu hình nghiệm thu hiện hành: PostgreSQL 14.25, API 8 × pool 20 + overflow 0, ngân sách 176/197 slot. [Báo cáo kết quả](SQL_CONNECTION_REPORT_20261210.md) xác nhận đến 100 người. Các đối chứng và số đo cũ nằm trong [kho lịch sử](ARCHIVE.md).

| Nấc | Phòng × người chơi | Chat toàn hệ thống | Khoảng đo | Tin chat dự kiến |
| --- | --- | --- | --- | --- |
| 50 | 2 × 25 | 2 tin/giây | 120 giây | 240 |
| 100 | 4 × 25 | 4 tin/giây | 180 giây | 720 |
| 250 | 10 × 25 | 10 tin/giây | 300 giây | 3.000 |
| 500 | 20 × 25 | 20 tin/giây | 600 giây | 12.000 |

Mỗi phòng thêm một quản trò; hai trang Chromium lấy mẫu được đếm riêng. Runner hỗ trợ phòng 20/25/30 người, tối đa 500 người chơi. 25 người/phòng là cấu hình đại diện, không phải giới hạn sản phẩm mới.

Các nhịp ngoài chat dưới đây là **giả định tạm để đo**, chưa phải số liệu hành vi người dùng:

| Hành động | Nhịp baseline |
| --- | --- |
| Ghi chú của quản trò | Một thao tác mỗi 15 giây/phòng, giãn thời điểm giữa các phòng; không thêm burst |
| Vote | Một cửa sổ 30 giây mỗi 120 giây/phòng, lệch nhau giữa các phòng; bắt đầu sau 30 giây |
| Người tham gia vote | Khoảng 80% người chơi; mỗi người một phiếu, có chọn người hoặc bỏ qua; nhóm nhỏ đổi phiếu tối đa một lần sau 3 giây |
| Reaction | Một lần thêm emoji mỗi 30 giây/phòng; bắt đầu sau 15 giây; không ép thêm rồi xóa ngay |
| Đọc tin / metadata / WebSocket | Do hoạt động UI và policy sản phẩm kích hoạt; giữ batching 250 ms, poll 6 giây, một socket/actor; không giảm nhịp để làm đẹp tải |

Kiểm tra target/change/skip/withdraw, retry cùng ID, thêm/gỡ reaction, DM, quyền role và khôi phục vẫn chạy trong các bước kiểm tra hành vi riêng. Trong runner này, controls, recovery, privacy và history audit nằm ngoài cửa sổ hoạt động đo chính. Đây là fixture ban ngày có chat đội được bật rõ ràng; chưa mô phỏng tỉ lệ người sống/chết hoặc chu kỳ ngày/đêm của cả ván. Khoảng đo kết thúc giữa vòng vote được giữ nguyên phần lịch đã khai báo, không nén cho đủ hành động.

## Đối chứng tài nguyên

Giữ nguyên worker/pool/hardware giữa các nấc để đo sức chứa của một cấu hình. Khi so cách phân bổ worker/pool, giữ nguồn, workload, thời lượng và tổng ngân sách; đổi một yếu tố mỗi lượt. Normal và profiler phải cùng cấu hình. Đổi nguồn/topology/runtime cần proof và prerequisite mới; không ghép các mốc đạt từ cấu hình khác nhau. Tăng pool phải tính cả outbox/runner/ops và dự phòng trong ngân sách PostgreSQL.

## Chạy và kiểm chứng

Xem contract mà không tạo dịch vụ:

```bash
PYTHONPATH=backend:scripts .venv/bin/python scripts/run_checkpoint_g_load.py \
  --workload-profile realistic-v1 --rooms 4 --players 25 --duration 180 \
  --chat-interval-seconds 25 --api-workers 8 \
  --api-pool-size 20 --api-pool-overflow 0 --describe-workload
```

`realistic-v1` tự chọn mô hình UI/kênh đang mở và từ chối `--rate`/`--burst`. Để tương thích controller lịch sử, truyền `--rate` hoặc `--burst` mà không chọn profile sẽ chọn rõ `stress-v1` trong report. Các controller cũ là lịch sử; không chạy chúng để nghiệm thu baseline mới.

Contract được ghi trước khi chạy; report hoàn chỉnh lưu manifest, hash lịch, từng hành động dự kiến/thực hiện và độ trễ phát tải. Assessor dựng lại lịch, bác thiếu/trùng/sai thời điểm và đối chiếu số HTTP write trong steady. Generator admission kiểm tra đúng profile/interval, CPU/loop/client queue/cadence; profile thực tế kiểm tra lag các thao tác được giãn thay vì áp yêu cầu burst một giây. Các gate CPU, loop, client queue và raw completeness vẫn giữ nguyên. HTTP P95 quản trò dùng `host_action` trên ghi chú và mở/đóng vote, không trộn thao tác controls/recovery.

Mục tiêu render P99 ≤2.000 ms, host P95 ≤500 ms, pool-wait P95 có điều kiện ≤50 ms và lỗi/mất/sai audience bằng 0 **chưa thay đổi**. Workload được sửa theo yêu cầu chủ dự án; không so trực tiếp latency cũ/mới để tuyên bố backend nhanh hơn.

