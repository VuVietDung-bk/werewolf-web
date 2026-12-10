# Dọn dẹp repository · 2026-12-10

Đợt bổ sung 11/12 chuyển raw UI/UX không dùng hằng ngày sang [kho QA local](../QA_ARCHIVE.md). Số liệu SQL/connection hiện hành và kho lịch sử tải dưới đây được giữ riêng.

Đã gỡ lịch sử thử tải không còn dùng trực tiếp khỏi cây tài liệu, giữ bộ nghiệm thu hiện hành và công cụ dùng lại. Không thay mã ứng dụng, schema, cấu hình chạy hoặc trạng thái nghiệm thu SQL.7/G.5.

| Thay đổi | Kết quả |
| --- | --- |
| Lịch sử thử tải | 7.169 file, khoảng 9,20 GiB, chuyển vào một bản nén local 2,49 GiB; giải phóng khoảng **6,71 GiB**. |
| Controller cũ | 313 file Python dùng cho các lượt thử trước đã vào kho lịch sử cùng raw/log/ảnh tương ứng. |
| Bằng chứng giữ trực tiếp | 260 file gốc, khoảng 273 MiB; gồm bộ nghiệm thu PostgreSQL 14.25 và các biên bản tích hợp cần dùng. Manifest và hướng dẫn được thêm riêng. |
| Cache sinh tự động | Xóa 9 thư mục cache Python/test, khoảng 3,8 MiB. |
| README | Rút từ 291 xuống 96 dòng, giữ cách chạy local/demo và liên kết tài liệu hiện hành. |
| Tài liệu trạng thái | Rút gọn điểm vào G, workload, điều kiện nghiệm thu SQL.7 và G.5; lịch sử không còn lẫn với trạng thái hiện tại. |
| Liên kết cũ | Chuyển 360 đích lịch sử trong báo cáo và hai kế hoạch sang hướng dẫn lưu trữ, giữ đường dẫn gốc trong tiêu đề liên kết. |

Mã bot cũ trong `archives/`, mã ứng dụng/test, `.venv`, `node_modules`, frontend build và cache PostgreSQL/nginx đã xác minh được giữ lại. Không chạy thêm phép đo tải, migration hoặc thay đổi dịch vụ.

## Kiểm chứng

- Bản nén được đọc lại toàn bộ và đối chiếu SHA-256 từng file trước khi xóa bản gốc; không có file bị thay đổi trong lúc lưu trữ. Manifest chứa thêm 4 bản chụp tài liệu trước khi rút gọn.
- Thử khôi phục README cũ từ bản nén thật vào thư mục tạm thành công. [8 kiểm tra công cụ](../../scripts/check_checkpoint_history.py) đạt: khôi phục, file giống nhau, từ chối ghi đè thay đổi, bản nén hỏng, sai hash nội dung, đường dẫn nguy hiểm, symlink và thành viên thiếu/không xác định.
- Đối chiếu lại **106 hash** của ba assessment hiện hành: tất cả còn nguyên. Dấu vân tay backend/SDK/frontend build không đổi.
- Đánh giá lại contract **50 và 100 người** bằng assessor hiện hành: cả hai vẫn `ready_for_next_level = true`; không tạo dịch vụ hoặc lượt tải mới.
- Các liên kết Markdown trong README, tài liệu G và hai kế hoạch trỏ tới file tồn tại. `WEB_PLAN.md`/`CHECKLIST.md` tiếp tục bị Git bỏ qua và không được track; bản nén local cũng được bỏ qua.

## Tìm lại lịch sử

Xem [ARCHIVE.md](ARCHIVE.md) và [manifest](HISTORY_MANIFEST.json). Bản nén nằm tại `.local/checkpoint-history/checkpoint-history-20261210.tar.gz`, SHA-256:

```text
daef84d8091a179aa02cc5108c80c72be1f168f1b202f6a81d76536b0a9fb2da
```

Bản nén chỉ lưu trên máy hiện tại, không có trong Git. Các bản chụp kế hoạch trước khi sửa liên kết và biên bản dọn dẹp chi tiết cũng nằm trong thư mục local này. Nếu cần chuyển máy, sao chép kho lưu trữ trước.

**Trạng thái kỹ thuật giữ nguyên:** đã nghiệm thu 50/100 người; 250/500/lặp 500 và toàn bộ SQL.7/G.5 chưa hoàn thành. [Báo cáo hiện hành](SQL_CONNECTION_REPORT_20261210.md) ghi kết quả và giới hạn.
