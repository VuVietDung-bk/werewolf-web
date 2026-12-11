# Kiểm chứng UXR / UXH · 11/12/2026

**Cập nhật sau báo cáo:** giới hạn nhập mới đã đổi từ 120/80 xuống 20 cho tên phòng/người chơi; [chính sách và lượt kiểm tra mới](../ux-home/name-limits.md). Các số liệu/ảnh cũ bên dưới giữ nguyên theo lượt nghiệm thu trước thay đổi.

**Đạt 57 nhóm UI trên từng cấu hình**, không có page error: PostgreSQL riêng và Redis + outbox worker. Mỗi lượt dùng tài khoản/phòng mới tạo qua UI; không cộng backend/unit thành số thao tác UI. [Ma trận yêu cầu](completion.md) ghi đối chiếu từng UXR, cổng KT và HOME.A1–A10.

| Suite | PostgreSQL | Redis | Phạm vi |
| --- | --- | --- | --- |
| core | 28/28 | 28/28 | Ván đầy đủ, draft/Random hộ, chat/đội/DM, request, vote, công bố, phục hồi và nhật ký |
| lifecycle | 10/10 | 10/10 | Random→draft→random cùng sảnh, upload/role, kick/rời/đóng sảnh, logout, lịch sử/Back và race DM |
| home | 7/7 | 7/7 | Tên120, form/nháp, mất ACK, hai tab xung đột, Back giữ scroll và timeout15s |
| mobile | 5/5 | 5/5 | Dialog/focus, home paused, bốn viewport, reduced motion/reflow200% giả lập |
| edges | 7/7 | 7/7 | Consent, phòng đầy/đóng, mã8–16, Enter lặp, HTTP403/429/503, cookie401, viewport ngắn |

Backend: **290 passed, 0 failed/error/skipped**, trên DB mới `ma_soi_uxr_regressions` tách riêng UI. Frontend: **12 file test đạt**, TypeScript và Vite build đạt. Alembic check: `No new upgrade operations detected.`; không cần migration mới, head giữ 0034_vote_visibility.

Cấu hình thử: PostgreSQL16 tại55432, Redis8 tại56379, API8027/Vite4177, không thay dịch vụ ứng dụng. Các lệnh và cách dựng lại nằm trong [RUN.md](RUN.md). Runner dừng các process group do mình tạo; có một lượt tổng bị TERM, không dùng lượt dở đó làm bằng chứng đạt, các suite đã được chạy riêng hoàn tất.

## Dấu vân tay source

Base Git trước đợt này: `9d57f935cf23876485d74dd6dbd58030ea5313f5`.

Tổng hợp SHA-256 của `136` file `.py/.ts/.tsx/.css` trong `backend/app` và `frontend/src`, sắp theo đường dẫn; mỗi dòng đầu vào có dạng `path + NUL + sha256(file) + newline`:

```text
2b18a8ace4ad5a4ad2170a563734bdb6019ab24d4aaf54c069e90b029736b50b
```

Manifest chi tiết, JSON kết quả, trace và log gốc giữ trong kho local ngoài Git theo yêu cầu dọn docs; xem [dọn tài liệu và khôi phục](../QA_ARCHIVE.md). Báo cáo trong repo giữ kết quả, ma trận yêu cầu và cách chạy lại, không giữ từng JSON do máy sinh.

## Giới hạn

Bốn viewport là1440×900/1024×768/390×844/320×740. Vùng nhìn ngắn/CDP reflow200% không thay điện thoại, bàn phím ảo hoặc screen reader thật. MVP không có khôi phục tài khoản sau mất cookie/đăng xuất. Không đo tải500, không thay G.2/G.5/G.6 hoặc SQL.7. Chưa phát hành production.

Sau dọn docs, đã chạy lại **7/7 nhóm edges** và **19/19 nhóm wireframe** để xác nhận output chuyển sang thư mục ignored hoạt động, không sinh JSON lại trong docs. Khôi phục thử một JSON và một ảnh từ bản nén local khớp SHA-256; kiểm tra mọi đích liên kết Markdown trong docs/README/hai kế hoạch không còn đích thiếu.

Kiểm tra staged phát hiện một dòng trống thừa cuối helper nhật ký; đã bỏ dòng đó, không đổi mã thực thi. Frontend test/build được chạy lại sau chuẩn hóa whitespace; manifest local ghi rõ thay đổi này.

Trước push, phát hiện raw SQL114 MiB trong commit local cũ vượt giới hạn file GitHub; lưu gzip ngoài Git, đọc lại toàn bộ khớp hash, rồi loại blob khỏi riêng chuỗi commit chưa push. Nhánh backup local giữ commit gốc; cây source sản phẩm và commit đã công bố trên origin giữ nguyên. Xem [chi tiết](../QA_ARCHIVE.md#raw-sql-lon).
