# Kiểm tra G · Trạng thái hiện hành

**G.1, G.3 và G.4 đã đạt. G.2, G.5, G.6 và pilot còn mở.** Các biên bản ban đầu ghi phiên bản và phạm vi kiểm tra tại thời điểm thực hiện.

| Nội dung | Bằng chứng |
| --- | --- |
| Luồng chơi tích hợp, role, vote, nhật ký | [Kết quả UI](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/checkpoint-g/results.json"), [game](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/checkpoint-g/game-results.json"), [vote migration](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/checkpoint-g/vote-migration-results.json") |
| Restart dịch vụ, mất ACK, nhiều phiên | [Biên bản G.3](runtime.md) |
| Quyền truy cập và rollout/rollback | [Source review G.4](source-review.md) |
| Chủ dự án tự trải nghiệm | [Hướng dẫn G.6](manual-playthrough.md) |
| Điều kiện nghiệm thu tải | [G.5](load-readiness.md), [workload thực tế](sql-7-realistic-workload.md), [SQL.7](sql-7-completion-requirements-20261202.md) |

Đợt SQL/connection đã kết thúc theo giới hạn 29 giờ tổng. **50 và 100 người đã đạt trên PostgreSQL 14.25/API 8 × pool 20; 250/500/lặp 500 chưa nghiệm thu.** [Báo cáo kết quả](SQL_CONNECTION_REPORT_20261210.md) là điểm vào để xem cấu hình, độ trễ, kiểm thử và phần còn lại. [Kiểm toán cuối](sql-timebox-final-audit-20261210.json) xác minh 106 hash; raw, sidecar, contract và proof hiện hành được giữ nguyên đường dẫn.

Các lượt thử cũ, controller dùng một lần, log và ảnh chẩn đoán đã được [lưu trữ có manifest và cách khôi phục](ARCHIVE.md). Bản lưu giữ cả lượt lỗi; không dùng kết quả cũ thay prerequisite của cấu hình mới. Xem [biên bản dọn dẹp](CLEANUP.md).
