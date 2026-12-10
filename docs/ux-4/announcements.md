# UX4 — Kênh Thông báo

Phần Vote triển khai tiếp và migration hiện tại được ghi tại [UX4 Vote](votes.md); báo cáo dưới đây giữ phạm vi lượt Thông báo.

Ngày thực hiện: 2026-11-21. Phạm vi lượt này: UX4.1–4.4 và phần Thông báo của UX4.11. Vote public/secret, phần read/unread Vote và nghiệm thu F/G tiếp tục ở lượt sau.

## Hành vi trong ứng dụng

- Thông báo dùng cùng timeline, nhóm tác giả, mốc ngày/pha, emoji, phân trang, cửa sổ render và giữ vị trí đọc của Chat. Composer nằm ở cuối; ba vùng màn hình cuộn riêng. Kênh có từ sảnh chờ.
- Quản trò nhập văn bản rồi gửi, không chọn loại sự kiện, người liên quan, nguồn gây ra hoặc lý do; gửi/sửa tin thường không có confirm. Menu từng tin có Sửa/Xóa; xóa vẫn cần xác nhận. Nội dung được hiển thị như văn bản, không thực thi HTML.
- Người chơi đọc và dùng reaction khi có quyền gửi chat chung. Quy tắc này áp dụng cả pha, sống/chết, mute và tạm dừng; quản trò vẫn gửi thông báo trong lúc tạm dừng. Sau trận, tất cả chỉ đọc và xem bản gốc/lịch sử sửa/xóa, kể cả tin đã xóa.
- Quản trò chọn **Gửi ngay** hoặc **Lần chuyển ngày/đêm tiếp theo**. Popup **Lịch hẹn** cho sửa nội dung/hủy. Lịch kín với người chơi. Tạm dừng không kích hoạt lịch; kết thúc hủy lịch. Lịch không phải bộ hẹn giờ theo đồng hồ.
- Popup **Công bố trạng thái** và Bàn quản trò cho cập nhật danh sách sống/chết mà không tự đăng tên người chết. Nội dung đăng kèm là tùy chọn, có thể hẹn cùng lần chuyển pha. Công bố trạng thái vẫn cần xác nhận. Giết/hồi sinh kín chưa tự công bố; xóa tin không đổi trạng thái.
- Badge Thông báo dùng mốc đọc trên server, chỉ nhận tin tạo mới từ người khác đã được giao tới tài khoản. ACK theo tin thực sự hiện trong viewport; sửa/reaction/lịch hẹn kín và công bố chỉ đổi trạng thái không tạo badge. Lịch sử có trước khi nâng cấp được khởi tạo là đã đọc.

## Dữ liệu và API

Migration **0033_notice_timeline** thêm `notice_messages`, một projection văn bản có nguồn là sự kiện công khai bất biến. ID bằng ID sự kiện gốc. Có chỉ mục theo phòng/thứ tự tạo và phòng/lần cập nhật. Bản gốc và nội dung hiện tại được giữ riêng. `content_revisions` giữ trạng thái sửa/xóa; nhật ký sự kiện giữ mọi phiên bản. Projection được ghi cùng transaction với sự kiện, outbox và delivery.

Backfill gồm thông báo tùy chỉnh, chết/hồi sinh, đính chính và kết quả vote cũ. Tên/role/nguyên nhân/metadata đã công khai được chuyển thành văn bản. Sửa nguyên nhân từ API cũ được diễn giải theo định dạng cũ; sửa toàn tin từ v2 được lưu với `full_notice`. Không suy thêm dữ liệu kín. Lịch chờ và sự kiện chỉ đổi trạng thái không thành tin. GET không tạo projection/delivery.

| API | Hành vi |
| --- | --- |
| `GET /api/v2/rooms/{room}/channels` | Kênh `announcement` có UUID ổn định, capability gửi/reaction và unread từ server. |
| `GET .../channels/{channel}/timeline`, `/changes` | Dùng hợp đồng timeline UX3; nguồn `announcement:{UUID}`, cursor AEAD theo actor/phòng/kênh. Không trả ordinal sự kiện cho player. Có before/after/around, tombstone trong changes và bản gốc sau trận. |
| `POST .../channels/{channel}/messages` | `{client_request_id,text,publish_timing?}`; timing `immediate` mặc định hoặc `next_phase`. ACK có `source_kind=announcement` hoặc `scheduled_announcement`. Chỉ quản trò gửi; hẹn pha chỉ khi đang chơi. Gửi trực tiếp được từ sảnh chờ. |
| `POST .../items/announcement/{id}/revisions` | `{client_request_id,action,text?}`; sửa toàn văn, xóa không đổi roster. |
| `POST .../channels/{channel}/read` | `{visible_item_id:"announcement:{UUID}"}`; chỉ đánh dấu creation được giao cho actor, không nhận receipt của role request. |
| `PUT/DELETE .../items/announcement/{id}/reactions` | Dùng bộ Unicode, giới hạn, idempotency và read gate UX3. Audience công khai, server kiểm tra quyền hiện tại dưới room lock. |
| `GET /api/rooms/{room}/game/events/scheduled` | Chỉ quản trò; thêm `version` và `message` để sửa đúng phiên bản. `text` giữ tóm tắt cũ cho client cũ. |
| `PATCH .../events/scheduled/{id}` | `{client_request_id,expected_version,text}`; phiên bản cũ nhận 409, lịch đã phát/hủy nhận 404. Không đổi đích khỏi lần chuyển pha tiếp theo. |
| `POST .../events/scheduled/{id}/cancel` | Thêm `expected_version`; UI mới luôn gửi. Client cũ vẫn hủy không có version để giữ tương thích. |
| `POST .../players/{player}/announce` | UI mới gửi `publish_notice:false, expected_is_alive, public_message?, reveal_role, publish_timing`. Không có `public_message` thì chỉ đổi roster. API cũ mặc định `publish_notice:true` để giữ hành vi của client cũ. |

Mọi lệnh mới kiểm tra request ID với actor/nội dung, lấy room lock và ghi quyết định trong nhật ký. Lịch có version bắt đầu từ 1; sửa tăng version. Chuyển pha, sửa/hủy lịch và kết thúc cùng khóa phòng: chỉ một kết quả được commit. Gửi lại đúng lệnh đã thành công trả ACK cũ, kể cả sau khi lịch đã phát hoặc trận kết thúc; không dựng lại lịch.

## Triển khai và rollback

1. Sao lưu theo quy trình hiện có. Dừng API/worker và các tác vụ ghi dữ liệu phòng.
2. Đặt đúng `DATABASE_URL`, chạy `.venv/bin/alembic -c backend/alembic.ini upgrade head`. Head hiện tại là **0034_vote_visibility**, bao gồm `0033_notice_timeline` của lượt Thông báo này; áp dụng thêm [quy trình hiện tại và guard rollback G.4](../checkpoint-g/source-review.md#quyết-định-rollback).
3. Triển khai lại API và frontend cùng phiên bản, rồi khởi động dịch vụ.
4. Kiểm tra gửi thông báo ở sảnh, quyền player, sửa/xóa, lịch chuyển pha và badge bằng hai tài khoản.

Backfill chạy trong transaction; dùng các batch 500 dòng để giới hạn bộ nhớ. Cần đo thời gian trên bản sao dữ liệu thật trước triển khai lớn. Khóa cursor và dependency không đổi.

Rollback phần Thông báo từ schema 0033 về `0032_message_reactions` cần dừng toàn bộ writer, hạ schema rồi mới khởi động artifact tương thích. **Nếu DB đã ở 0034 và có vòng vote public thì không được hạ qua 0033:** guard vote từ chối nguyên tử; giữ schema và sửa tiến. Artifact rollback phải giữ quyền/giao thức v2 và bản sửa chat G.4, không khởi động binary cũ tùy ý. Downgrade 0033 bỏ projection/mốc đọc Thông báo và cột version; không xóa sự kiện, revision, lịch hay dữ liệu người chơi. Nâng lại dựng được cùng projection, bao gồm sửa toàn văn. UI cũ vẫn diễn giải tin có cấu trúc theo định dạng cũ, nên có thể không hiển thị toàn văn đã sửa giống UI mới; nhật ký vẫn giữ nội dung đầy đủ. Không coi rollback là hoàn nguyên các quyết định công khai đã xảy ra.

## Kiểm chứng

- **112 test backend** qua, gồm 9 test mới: source/cursor/ACL, live revision và lịch sử sau trận; read/unread/reaction; version/retry/cancel/pause/finish; công bố roster độc lập; nguồn legacy; sảnh; race sửa lịch/chuyển pha; rollback projection/delivery; mute/chết/pha và nguồn trái kênh.
- **7 file test frontend**, TypeScript và production build qua.
- **117 nhóm browser** qua trên Chromium thật: 12 nhóm Thông báo mới và 105 nhóm UX2/UX3 hồi quy. Ba phiên dùng API/WebSocket/PostgreSQL thật. Có mất ACK + reload giữ mode/nháp và cùng request ID, popup 320 px/Tab focus, roster kín/công khai, reaction/read giữa các phiên, và lịch sử sau trận. Hồi quy gồm cả 10.000 nguồn chat, DM, đội, request/review, cursor, session revoke và shell.
- **8 kiểm tra migration 0033** qua trong DB tạm riêng rồi xóa: backfill 5 loại nguồn, text/metadata/revision/deletion, baseline read không tạo event, version lịch, downgrade/re-upgrade và cascade. `alembic check` không có thay đổi schema còn thiếu.
- Browser phát hiện và đã sửa việc công cụ quản trò chưa nhận ngay hồi sinh kín; thêm scope `roles/room` và generation guard chống phản hồi tải cũ. Nhãn form có ID rõ ràng, Tab ở lại trong popup. Gửi hẹn giữ lựa chọn qua reload để không biến retry thành tin gửi ngay.

[Số liệu toàn lượt](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/verification-results.json"), [12 nhóm browser mới](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/announcement-browser-results.json"), [migration](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/notice-migration-results.json"), [desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/screenshots/announcements-desktop.png"), [mobile](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/screenshots/announcements-mobile.png"), [popup mobile](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/screenshots/schedule-popup-mobile.png"). Kết quả hồi quy được lưu trong thư mục UX4 để giữ nguyên bằng chứng lịch sử UX2/UX3.

Tái lập trong DB thử nghiệm riêng (`ma_soi_ux2` trên localhost:55432; các runner browser/migration từ chối DB khác):

```bash
export APP_ENV=local PYTHONPATH=backend
# Đặt DATABASE_URL của DB thử nghiệm, rồi nâng schema trước khi chạy.
.venv/bin/alembic -c backend/alembic.ini upgrade head
.venv/bin/pytest backend/tests -q --tb=short
npm test --prefix frontend
.venv/bin/python scripts/check_ux4_notice_migration.py
.venv/bin/python scripts/run_ux3_browser.py --checks announcements requests virtual reactions reads realtime channels chat shell
.venv/bin/alembic -c backend/alembic.ini check
```

Chạy backend suite và browser suite lần lượt vì một số kiểm thử legacy đếm outbox toàn DB. Runner dựng build, mở riêng API 8026/preview 4176 và dừng đúng các tiến trình của nó. Kiểm tra viewport không thay thế thiết bị thật; chưa kết luận UX4/F/G hoặc tải 500 người của luồng mới đã đạt.
