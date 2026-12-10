# Kiểm tra F — luồng tích hợp sau UX3–UX4

Ngày kiểm tra: 2026-11-21. **F.1–F.7 đạt** trên PostgreSQL14 tạm riêng, production build và Chromium. Lượt này bổ sung bộ kiểm tra tích hợp và kiểm tra dữ liệu cũ; không phát hiện lỗi sản phẩm chặn luồng trong phạm vi đã chạy.

## Kết quả

- **124 test backend** qua, gồm ba ca bổ sung: race retry/đóng vòng cho cả public và secret; chuỗi thay đổi phiếu kín không làm đổi sync/cursor/badge/version của người quan sát, cùng quyền xuất sau trận.
- **52 nhóm browser chạy trong lượt F**: 8 nhóm ván tích hợp mới, 16 nhóm lịch sử 10.000 tin, 11 nhóm reaction và 17 nhóm Chat/composer/IME/retry. Không lỗi JavaScript. Kết quả 130 nhóm của lượt UX4 được tham chiếu bổ sung, không cộng lại vào số nhóm chạy mới.
- **8 kiểm tra ván cũ** qua trong database riêng: fixture có dữ liệu thật qua các lệnh API legacy, hạ về schema **0027**, rồi nâng lên **0034**. Giữ nguyên 39 sự kiện nguồn; sau khi kết thúc có 40 sự kiện. ID/thứ tự/payload/timestamp/request ID không bị viết lại.
- **7 file test frontend**, TypeScript/production build và `alembic check` qua. Không thêm migration; head vẫn là `0034_vote_visibility`.

[Báo cáo máy đọc được](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/checkpoint-f/results.json"), [ván tích hợp](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/checkpoint-f/browser-results.json"), [dữ liệu cũ và export](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/checkpoint-f/legacy-results.json"), [ảnh audit DM sau trận](screenshots/postgame-dm-audit.png).

## Ma trận nghiệm thu

| Mục | Kiểm chứng | Bằng chứng |
| --- | --- | --- |
| F.1 | General ở sảnh/Ngày 0; hai đội khóa ban ngày và gửi đêm; hai DM độc lập; bị động chỉ trả lời khi GM mở; request chủ động đúng pha; đổi đội giữ lịch sử theo recipient; mute; chết kín/công khai. | 8 nhóm tích hợp + toàn bộ backend. |
| F.2 | Tải 10.000 nguồn qua 335 trang; DOM hữu hạn; giữ anchor khi tin mới/sửa/reaction; tải trước/sau; đổi tab, reload và session revoke; mất ACK/retry không trùng, không mất nháp. | 16 nhóm virtual + 17 nhóm Chat. |
| F.3 | Emoji Unicode/ZWJ ở DM và các kênh được phép; picker/focus/IME, XSS dạng văn bản; reaction sai nguồn/đội cũ/người không nhận bị chặn. | 11 nhóm reaction + 17 nhóm Chat + ván tích hợp. |
| F.4 | Nháp không gửi; chốt/đổi/skip/rút; cùng ID chỉ một mutation; đóng đồng thời chỉ cho giao dịch hợp lệ commit, không tự giết/chuyển pha. | Backend parametrized public + [browser Vote UX4](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/vote-browser-results.json") + ván tích hợp. |
| F.5 | Secret cũng chịu lock/deadline/retry; đổi/skip/rút không đổi sync/cursor/badge/version của người khác; actor khác không tái dùng ID; mode vòng bất biến, vòng mới khác mode không trộn history. | Backend secret/export + ván tích hợp + [kiểm chứng UX4](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/vote-verification-results.json"). |
| F.6 | Tin thường không đổi roster; công bố trạng thái không ép tin; hẹn/sửa/hủy/xóa; skip “nuốt” một lịch đã hẹn, không phát khi chuyển pha; hồi sinh hẹn kèm chữ phát đúng một lần kể cả retry chuyển pha. | Ván tích hợp + [12 nhóm Thông báo UX4](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/announcement-browser-results.json") + backend thông báo. |
| F.7 | DB schema 0027 nâng 0034; ba nguồn DM, UUID trùng giữa bảng, bản gốc/sửa/xóa/request reply, structured notice và secret vote cũ; JSON/CSV cùng thứ tự, UTC và cell an toàn; chỉ mở đúng lúc/consent. | 8 kiểm tra legacy; export và DM sau trận trong ván tích hợp. |

## Ván tích hợp mới

Bốn người chơi được phát ngẫu nhiên hai role Sói chủ động, một Làng chủ động và một Làng bị động, thuộc hai đội. Các trang theo vai trò thực tế được xác định sau khi phát, không ép role bằng sửa DB.

Ván đi từ sảnh tới Ngày 0, Đêm 1, Ngày 1, Đêm 2 rồi kết thúc. Có hai DM, trả lời role bị động, request/review trong DM, đổi Sói sang đội Làng, chặn gửi ở đội cũ, mute/unmute, giết kín, hẹn công bố rồi skip để nuốt lịch, một vòng public và một vòng secret. Người chết kín còn được vote theo trạng thái sống công khai để không lộ tin. Sau đó công bố chết không kèm chữ, đăng tin chữ không đổi trạng thái, hồi sinh hẹn kèm chữ và retry chuyển pha.

Cuối ván, sửa rồi xóa tin riêng của GM; sau kết thúc, người tham gia khác xem được cả bản gốc/bản sửa trong DM theo consent. JSON/CSV có cùng thứ tự ID, giữ các quyết định kín, thay đội, mute, skip và các nguồn vote.

## Dữ liệu cũ sau migration

Fixture được tạo qua các API legacy hiện tại, chuyển về **schema 0027 thật** khi không có API/worker đang chạy trên database đó, rồi nâng lại lên 0034. Đây là diễn tập bằng fixture, không phải bản sao database production.

Có tin một chiều của quản trò đã sửa/xóa, chat hai chiều, request đã review, chat đội, thông báo chết có nguyên nhân đã sửa, thông báo tùy chỉnh đã xóa và kết quả secret vote. Test cố ý dùng cùng UUID cho một `ChatMessage` và một `PrivateMessage` để kiểm tra key gồm loại nguồn + ID.

Trước khi trận kết thúc, player B không thể mở DM của A và export đầy đủ bị chặn 409; người ngoài bị chặn 403. Sau trận, host và mọi thành viên consent xuất JSON giống nhau, CSV giữ thứ tự tương ứng, Unicode/dòng mới/ngoặc kép được giữ và tên bắt đầu `=` được bảo vệ khỏi công thức bảng tính. Consent obsolete vẫn bị chặn. Các bản gốc và mọi lần sửa/xóa không bị mất.

Một review role lịch sử có thể giữ badge Mới nếu checkpoint cũ chưa bao phủ lần cập nhật đó: đây là [chính sách UX3 đã ghi](../ux-3/completion.md), không tự đánh dấu review kín là đã đọc. Test đọc nguồn với receipt đúng actor/phiên bản, ACK rồi xác minh badge được xóa.

## Tái lập

Chuẩn bị database thử nghiệm `ma_soi_ux2` ở localhost:55432. Các runner từ chối URL khác; script legacy tạo và xóa database riêng, không downgrade database chính của bộ test.

```bash
export APP_ENV=local PYTHONPATH=backend
# Đặt DATABASE_URL của database thử nghiệm.
.venv/bin/alembic -c backend/alembic.ini upgrade head
.venv/bin/pytest backend/tests -q --tb=short
npm run build --prefix frontend
npm test --prefix frontend
.venv/bin/python scripts/check_checkpoint_f_legacy.py
.venv/bin/python scripts/run_ux3_browser.py --checks checkpoint-f virtual reactions chat --skip-build
.venv/bin/alembic -c backend/alembic.ini check
```

Chạy backend suite và browser suite lần lượt vì một số test legacy đếm outbox toàn database. API/preview thử nghiệm được runner dọn; database legacy riêng được xóa sau kiểm tra. Kết quả chạy lại UX3 được đóng gói trong `results.json`, giữ nguyên ảnh/metrics của báo cáo lịch sử UX3.

Tiếp theo là **UX5: workspace Role**. Kiểm tra G, thiết bị thật, pilot và tải 500 người cho toàn bộ UX mới còn mở; kết quả F không thay thế các mục đó.
