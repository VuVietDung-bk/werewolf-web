# Dọn bằng chứng kiểm tra sinh tự động · 11/12/2026

Đã hoàn thành UXR/UXH rồi chuyển raw không cần đọc hằng ngày ra khỏi docs theo yêu cầu chủ dự án. Báo cáo sản phẩm, đặc tả, wireframe tương tác, runbook và mã kiểm tra dùng lại được giữ trong repo. [Kết quả hiện hành](ux-remediation/verification.md) và [ma trận nghiệm thu](ux-remediation/completion.md) không phụ thuộc các file JSON để đọc.

| Phần dọn | Kết quả |
| --- | --- |
| File raw | 366 file: 95 JSON kết quả/trace, 268 ảnh lặp hoặc lịch sử, 1 CSV xuất thử và 2 log build/test |
| Dung lượng | Bỏ khoảng 28,08 MiB khỏi cây docs; bản nén local khoảng 26,08 MiB |
| Ảnh giữ lại | 14 ảnh trước/sau tiêu biểu: trang chủ, tên dài, role, kick, mục tiêu request, hẹn công bố, link lịch sử và race DM |
| Liên kết | Chuyển 319 link raw trong báo cáo/kế hoạch sang trang tra cứu này, giữ đường dẫn gốc ở tiêu đề link |
| Chạy lại | Runner UXR và wireframe home ghi JSON/ảnh vào `.local/ux-evidence/latest/`, được gitignore |
| Số liệu còn cần | Giữ JSON SQL/connection hiện hành và manifest lịch sử vì assessor/các cổng 250/500 còn sử dụng; không xóa cấu hình JSON của ứng dụng hoặc dashboard vận hành |

Không sửa luật trò chơi, dữ liệu phòng hay schema khi dọn docs. Không thay nghiệm thu SQL.7/G.5 hoặc kết luận 50/100/250/500. Hai kế hoạch nội bộ tiếp tục được gitignore.

## Kiểm chứng trước khi bỏ bản gốc

Tạo bản nén từ file thường dưới docs; đọc lại toàn bộ, đối chiếu kích thước/SHA-256 từng file, tên thành viên và số lượng; kiểm tra nguồn không thay đổi trước khi xóa bản gốc. Manifest chi tiết lưu local cùng bản nén. Đợt thử khôi phục kiểm tra lại hash trên một JSON và một ảnh. Không ghi đè tài liệu đã thay đổi để khôi phục raw.

SHA-256 bản nén:

```text
f6ac24692b87e4232118552273cb04a6906ed3471900d696df8bb7d4a4619ecb
```

<a id="tra-cuu"></a>

## Tra cứu và khôi phục

Kho local trên máy hiện tại:

- `.local/ux-evidence/qa-docs-20261211.tar.gz`: raw tại đường dẫn cũ dưới docs.
- `.local/ux-evidence/qa-docs-20261211-manifest.json`: danh sách, kích thước và SHA-256 từng file.
- `.local/ux-evidence/acceptance-20261211.json`: manifest nghiệm thu cuối, đầy đủ kết quả 57 nhóm mỗi cấu hình và dấu vân tay source.

Các file local này không đi cùng Git clone/push. Các raw từng được track còn có thể tra ở lịch sử Git trước commit dọn dẹp. Báo cáo gọn và 14 ảnh vẫn ở repo để review mà không cần giải nén.

Tra tên file từ đường dẫn trong tiêu đề link:

```bash
tar -tzf .local/ux-evidence/qa-docs-20261211.tar.gz
```

Khôi phục một file từ chính bản nén đã xác minh, từ chối ghi đè file đang có:

```bash
tar --keep-old-files -xzf .local/ux-evidence/qa-docs-20261211.tar.gz docs/ux-remediation/postgres/results.json
```

Chạy lại UI xem [RUN.md](ux-remediation/RUN.md). Kho lịch sử tải lớn đã dọn từ 10/12 vẫn dùng [công cụ và manifest riêng](checkpoint-g/ARCHIVE.md), không nhập lẫn vào kho UX này.

<a id="raw-sql-lon"></a>

## Ngoại lệ raw SQL quá lớn để push

`docs/checkpoint-g/sql-7-pg1425-qualified-100-20261210-profiled.json` là raw profile100 người, **119.661.644 byte**, có trong một commit local chưa push. Nội dung được giữ nguyên ở `.local/ux-evidence/sql-7-pg1425-qualified-100-20261210-profiled.json.gz`, kèm manifest kích thước/SHA-256; đã giải nén đọc lại toàn bộ và đối chiếu hash trước khi bỏ raw khỏi docs. Các contract, assessment, báo cáo tổng hợp và raw SQL khác vẫn giữ tại đường dẫn cũ.

Nếu cần đánh giá lại chính lượt profiled này, khôi phục file từ kho local trước khi chạy assessor. Chỉ chạy lệnh sau khi xác nhận đích chưa tồn tại:

```bash
gzip -dk .local/ux-evidence/sql-7-pg1425-qualified-100-20261210-profiled.json.gz
mv -n .local/ux-evidence/sql-7-pg1425-qualified-100-20261210-profiled.json docs/checkpoint-g/
```

Để đưa repository lên GitHub, blob trên được loại khỏi riêng chuỗi commit local chưa công bố; giữ nhánh backup local trước khi đổi lịch sử. Không đổi commit đã có trên origin, không force-push, không thay số đo hoặc trạng thái nghiệm thu SQL.7/G.5. Việc này tách biệt với 366 raw UX trong bản nén QA phía trên.
