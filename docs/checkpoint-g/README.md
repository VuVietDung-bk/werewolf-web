# Kiểm tra G · lượt 1

Ngày kiểm tra: **2026-11-21**. **G.1 đạt** trên app thật với production build, Chromium và PostgreSQL14 tạm riêng. G.2–G.4 có thêm bằng chứng tự động; G tổng chưa hoàn thành và chưa mở pilot.

Lượt này thêm kiểm thử tích hợp, cập nhật selector kiểm tra realtime theo UX5 và ghi bằng chứng. Không sửa mã sản phẩm hoặc thêm migration.

## Kết quả chạy mới

| Phạm vi | Kết quả | Bằng chứng |
| --- | --- | --- |
| Ván qua giao diện, viewport và mất mạng | 12 nhóm, không page error | [game-results.json](game-results.json) |
| Role/modal, bàn phím, icon upload và art thiếu | 14 nhóm | [role-library-results.json](role-library-results.json) |
| Lịch sử 10.000 nguồn, DOM, anchor, phân trang và phiên hết hạn | 16 nhóm | [virtual-results.json](virtual-results.json) |
| Shared socket, HTTP recovery, scope riêng, đổi role/đội, kick và revoke session | 11 nhóm | [realtime-results.json](realtime-results.json) |
| Toàn bộ backend | 127 test đạt | [Tổng hợp](results.json) |
| Dữ liệu legacy 0027 → 0034 và export | 8 kiểm tra | [legacy-upgrade-results.json](legacy-upgrade-results.json) |
| Migration Vote, upgrade/rollback và bảo toàn công khai | 11 kiểm tra | [vote-migration-results.json](vote-migration-results.json) |
| Frontend / schema | 9 file test, TypeScript/Vite build và Alembic check đạt | [Tổng hợp](results.json) |

Tổng **53 nhóm browser chạy mới**, không lỗi JavaScript; **19 kiểm tra migration**. Không cộng kết quả cũ của UX6/F vào số này. Báo cáo/screenshot gốc của các đợt trước đã được giữ nguyên; bản chạy mới được lưu tại thư mục G.

## G.1 · Ván đầy đủ

Chỉ phiên khách được tạo bằng HTTP để chuẩn bị tài khoản. Mọi thay đổi của phòng/ván được thực hiện bằng giao diện: tạo sảnh, ba người vào và đồng ý quy định, chat ở sảnh, tạo hai custom role với mô tả/phe/kết quả Tiên Tri/đội/pha, chỉnh số bản, đóng đăng ký, xác nhận **phát ngẫu nhiên**, rồi bắt đầu Ngày 0. Lượt này chọn nhánh random; không tuyên bố chạy lại nhánh draft trong cùng ván G.1.

Ván có public vote, skip và một người không gửi phiếu; quản trò tự quyết định, không tự giết hoặc chuyển pha. Sang Đêm 1, hai Sói chat đội, gửi yêu cầu trong DM; quản trò mở queue, chọn người khác người gửi, áp hiệu ứng bằng drawer, quay lại liên kết và phản hồi đúng nguồn. Người thứ ba không thấy nội dung kín.

Quản trò giết kín người Làng trong đêm; metadata/roster của người quan sát không đổi. Hai lịch chờ gồm công bố trạng thái và tin chữ. Tạm dừng/tiếp tục không phát lịch; chuyển Ngày 1 công bố đúng một lần và cập nhật roster. Vòng secret không làm lộ lựa chọn, count hoặc unread cho người khác; quản trò tự chốt rồi kết thúc ván.

Sau trận, chat chỉ đọc và người đã đồng ý xem được DM/yêu cầu kín của người khác. JSON tải qua giao diện chứa **43 sự kiện nguồn duy nhất**, đủ hai lần chuyển pha, review và quyết định phiếu kín; outsider bị chặn. [Transcript fixture](game-transcript.json) chỉ chứa dữ liệu kiểm thử. Ván kế tiếp dùng lại mã mời/ghế/bộ role, không mang chat/nháp cũ sang; trang chủ chỉ có một thẻ sảnh, nhật ký cũ còn đọc được.

Bài kiểm tra còn đối chiếu trạng thái qua API đọc và dọn fixture DB sau khi xong. [Danh sách đường mutation UI và đo viewport](game-results.json) giúp phân biệt setup/audit với thao tác chơi thật.

Ảnh: [custom role](screenshots/custom-roles-desktop.png), [public vote](screenshots/vote-public.png), [nhật ký sau trận](screenshots/postgame-transcript.png), [Chat 1440](screenshots/chat-1440.png), [1024](screenshots/chat-1024.png), [390](screenshots/chat-390.png), [320](screenshots/chat-320.png).

## Phần tự động của G.2–G.4

- Header đo **52 px** ở cả bốn viewport; không tràn ngang/cuộn body ở Chat, composer nằm trong viewport, đúng ba tab ngang. Bàn phím/focus modal và fallback art được chạy lại trong bộ Role. Đây là viewport giả lập, chưa phải bàn phím điện thoại hay trình đọc màn hình thật.
- Fixture 10.000 tin qua **335 trang**, DOM đo **317 node**, tối đa **30 hàng render**; mobile 390/320 px lần lượt 23/19 hàng. Heap JS sau khi nạp fixture khoảng 9,85 MB. Các số đo headless local này không chứng minh hiệu năng khi có 500 người đồng thời. [Ảnh desktop](screenshots/virtual-10000-desktop.png), [390](screenshots/virtual-10000-390.png), [320](screenshots/virtual-10000-320.png).
- Mất mạng giữ nháp, phục hồi tin đã commit và gửi lại không nhân đôi. Bộ realtime xác nhận một socket v2 qua đổi tab, fallback HTTP khi WS ngắt, token lỗi được resync, private update không đổi frame/cursor người khác, đổi role/đội cập nhật đúng scope, kick/hết phiên dọn phòng/socket/token. Chưa restart tiến trình API/Redis/worker trong lượt G này.
- DB legacy riêng được nâng từ schema 0027 lên 0034, giữ nguyên sự kiện gốc và các nguồn DM/revisions; kiểm tra consent và JSON/CSV vẫn đạt. Vote rollback bị chặn nguyên tử khi đã có public round; rollback an toàn trước public usage giữ nguồn ballot/journal. Những test này không thay review mã bảo mật hoặc diễn tập triển khai/khôi phục production.

## Còn lại

| Mục | Trạng thái sau lượt này |
| --- | --- |
| G.1 | Đạt |
| G.2 | Tự động đạt trong phạm vi đã đo; còn thiết bị thật và công nghệ hỗ trợ |
| G.3 | Mạng/realtime/quyền đã kiểm tra; còn restart API/Redis/outbox worker và hai phiên cùng user |
| G.4 | Test backend/migration/export/schema đã qua; còn review mã/quyền/bảo mật và kế hoạch tương thích/rollback triển khai |
| G.5 | Chưa đo; cần runner v2, smoke và tải mới theo [điều kiện đo](load-readiness.md) |
| G.6 | Chưa có kết quả trực tiếp của chủ dự án; có [phiếu chơi thử](manual-playthrough.md) |

## Chạy lại

DB `ma_soi_ux2` tạm ở localhost:55432 phải migrate tới head. Chạy backend suite và browser lần lượt, vì một số test legacy đếm outbox toàn database. Runner migration tạo/xóa DB riêng và không downgrade DB browser.

```bash
DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/pytest backend/tests -q --tb=short --maxfail=3

npm test --prefix frontend
npm run build --prefix frontend

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/run_ux3_browser.py --checks checkpoint-g roles virtual realtime --skip-build

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/check_checkpoint_f_legacy.py

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/check_ux4_vote_migration.py

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/alembic -c backend/alembic.ini check
```
