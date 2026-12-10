# UX4 — Vote công khai và bí mật

Ngày thực hiện: 2026-11-21. Phạm vi: UX4.5–UX4.10 và UX4.11b; nối tiếp [Thông báo](announcements.md). Checkpoint F đã có [báo cáo riêng](../checkpoint-f/README.md); kiểm tra G và tải 500 người của toàn bộ luồng UX mới còn mở.

## Trải nghiệm

Kênh Vote dùng timeline gọn và khung cuộn của Chat. Phần trên cố định có selector vòng, chữ **Công khai/Bí mật**, trạng thái, đồng hồ và phiếu đã ghi của người chơi. Chọn người hoặc Bỏ qua chỉ tạo nháp; **Chốt phiếu** mới gửi. Có thể đổi/rút tới khi đóng, không bắt buộc tham gia. Nháp và lệnh chưa nhận ACK được lưu theo user/phòng/vòng; tải lại không tạo phiếu trùng. Ý định A → B → A dùng lệnh mới, không phát lại A cũ.

Quản trò mở popup chọn mode/timer, xem tổng hợp và quyết định trong popup riêng. Mở/đóng/quyết định/công bố vẫn có confirm. Tổng hợp cho quản trò không nằm trong DTO người chơi. Kết quả và lý do vẫn riêng tư cho đến khi chủ động đăng những phần đã chọn vào Thông báo. Không có thao tác vote nào tự giết người hoặc đổi pha.

Vòng public hiển thị từng lần chốt/đổi/bỏ qua/rút với tác giả thật và nội dung trước đó. Vòng secret chỉ có thông tin vòng công khai trong timeline; phiếu của mình nằm trong phần trạng thái, còn toàn bộ phiếu chỉ ở review quản trò trong trận. Sau trận, nhật ký mở cho thành viên consent như chính sách hiện có. Dòng vote là bằng chứng bất biến, không có Sửa/Xóa/reaction hay composer chat thường.

Hết giờ chỉ đóng vòng. Đồng hồ giao diện dùng snapshot thời gian server cộng thời gian trôi từ `performance.now()`, không phụ thuộc `Date.now()` của máy người chơi. Đồng hồ tiếp tục khi tạm dừng; người chơi không được gửi trong lúc pause. Sự kiện tự đóng hiển thị tác giả **Hệ thống**, không gắn huy hiệu quản trò.

## Schema và bảo vệ dữ liệu

Migration **0034_vote_visibility**:

- Thêm `VoteRound.visibility`, NOT NULL/default `secret`, check public/secret và trigger không cho thay đổi sau tạo. Thêm index lịch sử theo phòng/thời gian mở/UUID.
- Thêm `vote_activity`: nguồn sự kiện công khai, vòng, tác giả có thể null khi hệ thống tự đóng, text, thời gian và ordinal chỉ dùng nội bộ. Có index phòng/thứ tự và phòng/vòng/thứ tự; source ballot-event unique để không chiếu hai dòng từ cùng phiếu.
- Backfill toàn bộ vòng cũ là secret. Chỉ đưa các sự kiện mở/đóng **đã công khai** vào timeline; không dựng lại dòng phiếu từ sự kiện kín, quyết định hoặc tally. Baseline read dùng delivery position của từng người, không dùng sequence toàn phòng. Không tạo delivery/outbox mới khi nâng cấp.
- `append_event` ghi projection cùng sự kiện/delivery/outbox. Public ballot có sự kiện `vote.ballot_published` tối thiểu tách khỏi bản ghi kín, không copy role, true life, lý do hoặc payload riêng của quản trò. Secret không tạo sự kiện/projection public.

Read/unread chỉ căn trên dòng công khai đã giao cho actor. Sửa ghi chú, bỏ phiếu secret hoặc quyết định kín không đổi cursor/badge/số phiên bản công khai/WebSocket của người khác. Read ACK nhận ID `vote_activity`, kiểm tra đúng room/channel/source; không nhận ordinal tự khai. Source không thuộc vòng được chọn bị từ chối khi seek. Cursor AEAD ràng buộc thêm `round_id`, nên token vòng public không dùng để mở vòng khác.

Vòng dùng room lock chung cho mở, đóng, quyết định và phiếu. Sau khi chờ khóa, API lấy lại room/membership, kiểm tra deadline/pha/trạng thái công khai, rồi mới ghi. Retry kiểm tra actor và canonical payload trước khi trả ACK cũ. Phiếu đã commit có thể ACK lại sau đóng/kết thúc; lệnh mới bị từ chối. Rollback loại bỏ cả current ballot, sự kiện, projection, delivery và outbox của lệnh thất bại.

## API và tương thích

| API | Hành vi |
| --- | --- |
| `POST /api/rooms/{room}/votes` | Thêm `visibility: public|secret`, mặc định secret; timer tùy chọn `countdown_seconds: 10..3600|null`. Retry cùng ID/mode/timer trả vòng cũ; khác mode/timer nhận 409. |
| `GET /api/v2/rooms/{room}/votes?before={UUID}&limit=30` | Danh mục vòng tối thiểu: id/day/mode/open-or-closed/opened_at. Limit 1–50; `next_before` là ID vòng công khai, không phải ordinal; anchor khác room nhận 404. Không có decided_at/tally/count của người khác. |
| `GET /api/v2/rooms/{room}/votes/{vote}` | Mode/trạng thái/deadline/server_now/eligible và phiếu chính actor. `submitted_count` chỉ có giá trị với host, người chơi nhận null. Không nhận actor từ client. |
| `POST .../votes/{vote}/ballots` | `{client_request_id,expected_visibility,choice,target_user_id?}`. `expected_visibility` phải khớp vòng; không cấp quyền đổi mode. Body thừa mode/actor bị từ chối. |
| `GET .../channels/{vote-channel}/timeline` và `/changes` | Protocol timeline UX3, thêm `round_id`; nguồn `vote_activity`. Không trả sequence/event payload. Mọi action edit/delete/react đều false. |
| `POST .../channels/{vote-channel}/read` | `visible_item_id=vote_activity:{UUID}`; monotonic theo delivery và ACK viewport. |
| `/api/rooms/{room}/votes/{vote}/review` | Giữ host-only, kể cả sau trận; người chơi dùng transcript theo consent. |
| close/decision/publication cũ | Giữ logic thủ công, quyền và confirm. Quyết định còn cần lý do; publication chỉ đưa phần được chọn vào Thông báo. |

API `latest` và POST ballots cũ trả 426 với player ở vòng public. Client cũ tiếp tục hoạt động với secret; client mới dùng v2 cho cả hai mode. Đây là kiểm tra tương thích để client cũ không báo sai rằng một phiếu public là bí mật. API quản trò cũ mở vòng không khai mode vẫn tạo secret. Không có endpoint đổi mode vòng đã mở.

## Triển khai và rollback

Dừng API/worker và các tác vụ ghi, sao lưu theo quy trình hiện có; chạy `.venv/bin/alembic -c backend/alembic.ini upgrade head` với đúng `DATABASE_URL` tới **0034_vote_visibility**, rồi triển khai đồng bộ API/frontend. Không thêm dependency hay khóa mới; cursor tiếp tục dùng cấu hình UX3.

Nếu chưa có bất kỳ vòng public nào, downgrade về 0033 giữ nguyên phiếu/sự kiện cũ và bỏ projection/mốc đọc Vote; nâng lại dựng cùng lịch sử vòng secret. **Khi đã có vòng public, downgrade bị từ chối trong transaction.** Giữ schema 0034 và dừng ghi trong lúc xử lý rollout; không chạy backend cũ có thể ghi phiếu kín vào một vòng public. Các phiếu đã phát không thể được thu hồi bằng rollback. Việc xóa phòng theo retention hiện có vẫn cascade bảng mới.

## Kiểm chứng

- **121 test backend** qua, gồm 9 test Vote mới: mode/actor/legacy gate, public đổi/skip/rút và phân trang/read, secret không đổi metadata người khác, scope giữa hai mode và transcript, retry/close race, rollback, deadline sau chờ khóa, public life/pause/postgame retry và thu hồi membership trong lúc chờ.
- **13 nhóm browser Vote** qua với 30 người qua API và ba phiên Chromium: nháp chưa phát; commit/đổi/skip/rút; mất ACK + reload giữ ID; A → B → A; popup 30 ghế; đóng thiếu phiếu; quyết định/publication có confirm; secret không tạo frame/cursor/badge/count của người khác; selector lịch sử; layout 320/390/1440; client clock lệch tới năm 2040, pause và tự đóng; khóa sau trận và transcript đầy đủ.
- **130 nhóm browser tổng cộng** qua: 13 Vote + 12 Thông báo + 105 hồi quy UX2/UX3, không lỗi JavaScript. Có 10.000 nguồn chat, bounded DOM, restore/seek/forward, DM/team/request/review, reaction/read, quyền/session, shell và realtime.
- **7 file test frontend**, TypeScript và production build qua. **11 kiểm tra migration** qua trong database riêng rồi xóa; bao gồm default secret, giữ phiếu cũ, baseline delivery, mode immutable, unique source, rollback guard và cascade. `alembic check` khớp model.
- Kiểm tra cuối chỉ đổi kỳ vọng lỗi trái nguồn của Vote từ 409 sang 404 khi kênh đã hỗ trợ read; không bỏ ca quyền. Ca realtime quản trò mở popup tổng hợp để xác minh refresh trong mô hình UI mới.

[Tổng hợp và số liệu](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/vote-verification-results.json"), [13 nhóm Vote](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/vote-browser-results.json"), [11 kiểm tra migration](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/vote-migration-results.json"), [ảnh công khai](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/screenshots/vote-public-desktop.png"), [ảnh bí mật](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/screenshots/vote-desktop.png"), [mobile](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/screenshots/vote-mobile.png"), [popup tổng hợp](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-4/screenshots/vote-review-mobile.png").

Tái lập với database thử nghiệm `ma_soi_ux2` trên localhost:55432; runner từ chối DB khác:

```bash
export APP_ENV=local PYTHONPATH=backend
# Đặt DATABASE_URL của database thử nghiệm trước các lệnh bên dưới.
.venv/bin/alembic -c backend/alembic.ini upgrade head
.venv/bin/pytest backend/tests -q --tb=short
npm test --prefix frontend
.venv/bin/python scripts/check_ux4_vote_migration.py
.venv/bin/python scripts/run_ux3_browser.py --checks votes announcements requests virtual reactions reads realtime channels chat shell
.venv/bin/alembic -c backend/alembic.ini check
```

Chạy backend suite và browser suite lần lượt vì một số test legacy đếm outbox toàn database. Runner dùng riêng API 8026/preview 4176, dựng production frontend và dừng tiến trình của nó. Báo cáo toàn lượt được lưu dưới UX4; ảnh/metrics lịch sử UX2/UX3 và lượt Thông báo được giữ nguyên. Môi trường tạm đã được dựng lại sau khoảng gián đoạn; lỗi kết nối khi DB tạm chưa tồn tại không được tính là lỗi sản phẩm hoặc lượt test đạt.

Checkpoint F sau UX4 đã đạt theo [báo cáo](../checkpoint-f/README.md); thiết bị thật, kiểm tra G và tải 500 người cho toàn bộ UX mới chưa nghiệm thu. Migration mới được kiểm chứng trên DB tạm; database ứng dụng cần nâng schema trước khi dùng mã mới.
