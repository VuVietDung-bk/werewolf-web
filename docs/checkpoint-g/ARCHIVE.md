# Lịch sử thử tải đã lưu trữ

Các lượt thử SQL/connection cũ đã chuyển ra khỏi thư mục tài liệu đang dùng. Kho lưu giữ cả lượt thành công, lượt lỗi, raw, log, ảnh và controller dùng một lần. Bộ nghiệm thu PostgreSQL 14.25 hiện hành vẫn ở đường dẫn cũ; xem [báo cáo kết quả](SQL_CONNECTION_REPORT_20261210.md).

| Thành phần | Vị trí |
| --- | --- |
| Danh mục, dung lượng và SHA-256 từng file | [HISTORY_MANIFEST.json](HISTORY_MANIFEST.json) |
| Bản nén local | `.local/checkpoint-history/checkpoint-history-20261210.tar.gz` |
| Công cụ đọc/khôi phục | [checkpoint_history.py](../../scripts/checkpoint_history.py) |
| Phạm vi dọn dẹp và kiểm chứng | [CLEANUP.md](CLEANUP.md) |

Bản nén được Git bỏ qua và chỉ có trên máy này; clone repository không mang theo lịch sử đó. Muốn giữ lịch sử trên máy khác, sao chép bản nén cùng manifest. Công cụ nhận `--archive /duong/dan/ban-nen.tar.gz` khi lưu ở nơi khác.

## Tra cứu và khôi phục

Chạy từ thư mục gốc repository, không cần khởi động API hoặc DB:

```bash
python3 scripts/checkpoint_history.py list --contains worker-pool-ABBA
python3 scripts/checkpoint_history.py list --contains sql-1-context
python3 scripts/checkpoint_history.py restore docs/checkpoint-g/sql-1-context.md
```

Để lấy lại cả nhóm bằng chứng cho một phép đo:

```bash
python3 scripts/checkpoint_history.py restore \
  --prefix docs/checkpoint-g/sql-7-worker-pool-ABBA-20261207
```

Kiểm tra toàn bộ bản nén, gồm SHA-256 từng file:

```bash
python3 scripts/checkpoint_history.py verify
```

Khôi phục kiểm tra SHA-256 bản nén và file, từ chối ghi đè nội dung đã thay đổi, đường dẫn thoát repository và symlink. Lệnh chỉ khôi phục dữ liệu, không chạy controller. Một số script chẩn đoán lịch sử cần khôi phục nhóm raw tương ứng trước khi chạy; chúng không thay bộ đo hiện hành.

Các liên kết cũ trong kế hoạch được chuyển về trang này; tiêu đề liên kết lưu đường dẫn gốc để tra trong manifest. Bản README trước dọn dẹp cũng có trong danh mục dưới `docs/checkpoint-g/history-snapshots/`.
