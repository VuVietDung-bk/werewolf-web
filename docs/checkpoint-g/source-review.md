# G.4 · Quyền truy cập, tương thích và rollback

Ngày thực hiện: **2026-11-21**. Phạm vi là thay đổi UX mới trên nền commit `21f2833d0a916d24743e78bd4e861aa54493f1ef`, cộng bản sửa service chat và regression trong lượt này. Đây là review các ranh giới dưới đây, không phải xác nhận toàn bộ hệ thống hay cấu hình production đã an toàn. Không thay schema, dependency hoặc cơ chế công bố dữ liệu sau trận.

## Lỗi đã tái hiện và sửa

`POST /api/rooms/{room}/chat/messages` kiểm tra membership trước khi chờ room lock, nhưng không kiểm tra lại sau khi lấy được khóa. Một người đang ở trong phòng có thể gửi tin, bị kick trong lúc request chờ thao tác quản trò, rồi request cũ vẫn commit vào chat chung. API v2 đã có bước kiểm tra lại, nên chỉ dùng UI mới để thử kick sẽ bỏ sót đường API cũ.

Fixture riêng dùng hai transaction: quản trò giữ khóa phòng; người chơi gửi một tin giả và hoàn tất lần kiểm tra quyền đầu; transaction quản trò thu hồi membership rồi commit. Trên mã trước sửa, request trả **200 và có `chat.sent` trong journal**. Đây là ghi trái quyền sau kick, không phải đọc được toàn bộ phòng hay chiếm tài khoản.

Bản sửa tại [service gửi chat](../../backend/app/chat.py) nạp lại trạng thái phòng sau khóa, refresh membership và kiểm tra quyền lần nữa **trước cả nhánh trả ACK cũ**. Cả API cũ lẫn v2 đều đi qua service này. [Hai regression](../../backend/tests/test_channels.py) dùng room lock và thu hồi membership thật trong DB, yêu cầu trả 403 và không tạo event/tin nhắn. Không dùng độ trễ `sleep` để đoán thứ tự transaction.

## Các ranh giới đã review

| Phạm vi | Điều kiện đã đối chiếu trong mã | Bằng chứng kiểm thử |
| --- | --- | --- |
| Session, HTTP Origin và WS | Cookie opaque, lưu hash; origin so sánh allowlist; kiểm tra session/expiry/revoke và membership khi gửi frame, kể cả phòng không có event mới. | `test_security_review.py`, `test_live_v2.py`, `test_foundation.py`; [runtime G.3](runtime.md). |
| Discovery, timeline và source | UUID kênh/source phải thuộc phòng và đúng hội thoại; người chơi chỉ có DM của mình; lịch sử đội dùng recipient lúc gửi. Source cùng UUID ở bảng khác không được nhập nhằng. | `test_channels.py`, `test_chat_timeline_v2.py`, `test_chat_anchor.py`, `test_request_timeline.py`. |
| Cursor, sync và metadata | AEAD ràng buộc actor/phòng/kênh/mục đích/epoch; token sai, hết hạn hoặc đổi scope phải resync. Player không nhận global ordinal; activity kín không đổi metadata người khác. | `test_chat_cursors.py`, `test_room_delivery.py`, `test_room_replay.py`, `test_live_v2.py`. |
| Ghi chat và request đang chờ | Quyền/pha được kiểm tra dưới room lock; request ID gắn actor và nội dung. Bổ sung chặn đường chat cũ sau kick như mô tả trên. | Hai regression mới cùng `test_channels.py`, `test_request_timeline.py`. |
| Reaction | Chỉ nguồn đọc được trong đúng kênh; không reaction nguồn đã xóa; chỉ thêm/gỡ của mình; nguồn private/đội giữ audience; retry không nhân event. | `test_reactions.py`, gồm race đổi quyền, source collision, rollback và rate sau chờ khóa. |
| Vote | Mode cố định theo vòng; nguồn ballot kín chỉ gửi người liên quan/quản trò. Chỉ projection public được đưa ra kênh; client cũ không được gửi/đọc nhầm vòng public thành secret. | `test_vote_channel.py`, `test_votes.py`; 11 kiểm tra migration vote chạy lại. |
| Thông báo và hẹn pha | Projection chỉ nhận nguồn công khai; lịch riêng quản trò, sửa theo version và cùng khóa với chuyển pha/kết thúc; công bố roster là thao tác riêng. | `test_announcement_timeline.py`, `test_scheduled_announcements.py`, `test_public_announcements.py`; fixture legacy. |
| XSS và icon | Nội dung chat, thông báo, vote, role và transcript được render thành text qua React; không có sink HTML động trong `frontend/src`. Emoji là Unicode với allowlist reaction. Icon do quản trò tải, giới hạn byte/kích thước/số lượng, xác minh định dạng và encode lại PNG tĩnh, bỏ metadata. | Review `MessageRow.tsx`, các panel Thông báo/Vote/Role/Transcript, `icons.py`; `test_icons.py`, `test_reactions.py`. Không tuyên bố chạy thêm browser XSS trong lượt này. |
| Sửa/xóa và export | Chỉ quản trò sửa nguồn được phép trong cùng phòng; không thay journal gốc để sửa hiển thị. Transcript/export chỉ mở sau kết thúc cho người có consent; CSV chặn tiền tố công thức. | `test_content_revisions.py`, `test_transcript.py`, `test_checkpoint_f.py`; 8 kiểm tra legacy/export chạy lại. |
| Rate và kết nối | Chat 6/10s, 30/phút và slow mode; request 3/30s, 10/5 phút; reaction 6/10s, 30/phút, tối đa 8/actor và 20 loại/nguồn. Các mức này theo actor/phòng. Replay theo batch, frame có send timeout, reconnect còn kiểm tra scope/quyền. | `test_chat_moderation.py`, `test_slow_vote_countdown.py`, `test_role_requests.py`, `test_reactions.py`, `test_live_v2.py`. Đây chưa phải phép đo tải G.5 hoặc rate limit theo IP của proxy. |

Các đường nguồn chính: [auth](../../backend/app/auth.py), [channels](../../backend/app/channels.py), [timeline](../../backend/app/chat_timeline.py), [delivery](../../backend/app/delivery.py), [live v2](../../backend/app/live_v2.py), [reaction](../../backend/app/reactions.py), [vote](../../backend/app/vote_channel.py), [transcript](../../backend/app/transcript.py). Không phát hiện thêm lỗi đã xác minh trong các đường đã rà; điều đó không bao phủ các đường hoặc điều kiện vận hành ngoài phạm vi này.

## Kiểm chứng trong lượt này

Các lần chạy sử dụng bản sao source chọn lọc, read-only, trong Bubblewrap với PID/IPC/network namespace riêng; PostgreSQL14 chỉ nghe loopback của sandbox. Tiến trình chạy UID 65534, Linux capabilities bằng 0; môi trường chỉ có biến allowlist, home từ passwd và temp/cache trong scratch. Source/toolchain/root filesystem chỉ đọc; scratch tmpfs tối đa 512 MiB. Giới hạn: một CPU, CPU 180 giây/process, address space 768 MiB/process, 64 process, 256 file descriptor, 64 MiB/file và timeout 300 giây/lượt. Không mount home, credentials, Docker socket hoặc DB/Redis của host.

- Trước sửa: **127 test backend đạt** và Alembic check khớp; fixture riêng sau đó phát hiện trường hợp ghi chat sau kick còn thiếu trong suite.
- Migration: chạy lại **8 kiểm tra legacy 0027 → 0034/export** và **11 kiểm tra vote upgrade/downgrade/re-upgrade**, đều đạt. Các runner giữ nguyên guard DB thử nghiệm; adapter chỉ chuyển `ROOT`, executable Alembic và đầu ra sang scratch. Mỗi runner có DB riêng, không hạ schema của DB khác.
- Sau sửa: **129 test backend đạt trong 55,93 giây**, gồm hai regression mới cho API cũ/v2; `alembic check` báo **No new upgrade operations detected**.

Đầu ra do fixture sinh chỉ nằm trong scratch rồi hủy; không thay các JSON/screenshot bằng chứng lượt 1 hoặc lượt runtime. Nội dung tại đây là tóm tắt parent-side của mã đã đọc và kết quả terminal. Không chạy lại frontend/browser vì thay đổi sản phẩm chỉ ở service backend; bằng chứng UI của G.1/G.3 vẫn ghi đúng lượt riêng.

## Quy trình nâng cấp hiện tại

Đây là kế hoạch triển khai đã đối chiếu với source và fixture local; **chưa diễn tập trên dữ liệu hay hạ tầng production**.

1. Chuẩn bị artifact API/frontend cùng phiên bản, dependency đã khóa và phương án bảo trì. Xác nhận revision DB hiện có, dung lượng trống và bản sao lưu có thể restore theo [quy trình backup](../step-9/backup-restore.md). Đo backfill trên bản sao dữ liệu đại diện trước rollout lớn; fixture nhỏ không ước lượng được thời gian bảo trì.
2. Ngừng nhận lệnh ghi; dừng toàn bộ API/worker và các tác vụ ghi dữ liệu phòng, gồm maintenance/retention. Đóng WS cũ để client kết nối lại vào bộ API mới. Không chạy song song writer cũ/mới trong lúc backfill.
3. Với `DATABASE_URL` của môi trường đích đã được người vận hành xác nhận, chạy `alembic -c backend/alembic.ini upgrade head` đến **0034_vote_visibility**, rồi `alembic ... current` và `alembic ... check` bằng đúng toolchain/artifact. Lỗi migration phải được xử lý khi writer còn dừng.
4. Giữ cùng key ring cursor giữa các API worker; cấu hình active key hợp lệ trước khi khởi động. Khóa ngẫu nhiên local chỉ dành cho một tiến trình thử nghiệm. [Cách cấu hình/xoay khóa](../ux-3/opaque-timeline.md#cursor-và-cấu-hình). Không đưa khóa hay cookie vào báo cáo/log.
5. Triển khai API/worker và frontend đồng bộ, kiểm tra health/readiness, rồi mở lại ghi. HTML phải tải bản mới theo [cache example](../../deploy/nginx-static-cache.conf.example); asset có hash giữ cache immutable. Player client cũ phải reload: numeric live/read trong trận trả 426/4406 theo thiết kế, không mở lại đường numeric để tương thích.
6. Smoke bằng các tài khoản thử: host, hai người cùng đội, người khác đội và outsider; kiểm tra general/DM/team, thông báo ngay/hẹn pha, public+secret vote, sửa/xóa, retry và kick. Dùng phòng thử riêng; không gửi phiếu/thông báo thử vào ván của người khác. Theo dõi lỗi, outbox lag, subscriber, DB pool và reconnect trước khi kết thúc bảo trì.

0031 khởi tạo lịch sử cũ là đã đọc; 0032 thêm reaction rỗng; 0033 dựng projection Thông báo; 0034 giữ các vòng cũ là secret và chỉ backfill lifecycle đã công khai. Không suy thêm người nhận từ đội hiện tại, không tạo lại event/outbox từ backfill và không coi backfill là gửi thông báo mới.

## Quyết định rollback

| Tình trạng DB | Hướng xử lý được source hỗ trợ |
| --- | --- |
| Migration lỗi, writer vẫn dừng | Kiểm tra revision và transaction đã rollback; giữ bảo trì, sửa nguyên nhân rồi chạy lại. Không mặc định restore DB hoặc cho writer cũ chạy vào schema chưa xác minh. |
| Đã ở 0034, chưa tồn tại bất kỳ vòng public nào | Có thể downgrade `0033_notice_timeline` khi toàn bộ writer dừng. Fixture đã xác nhận giữ ballot/event gốc, hạ và nâng lại dựng cùng lịch sử secret. Artifact rollback phải vẫn giữ quyền v2 và bản sửa chat G.4; nếu không có bản tương thích, giữ schema và sửa tiến. |
| Đã có ít nhất một vòng public | **Không downgrade 0034.** Guard từ chối nguyên tử, revision/projection/phiếu vẫn nguyên. Giữ schema 0034, dừng writer để chẩn đoán và dùng bản sửa tương thích. Không xóa public round hoặc đổi mode để vượt guard. |
| Muốn quay về trước 0033 | Phải thỏa điều kiện hạ 0034 trước, dừng writer và đánh giá mất projection/read state/version lịch. Source/revision/journal còn, nhưng UI cũ có thể không diễn giải toàn văn giống UI mới. Không rollback về client/API làm lộ numeric cursor. |
| Cần restore sau sự cố dữ liệu/hạ tầng | Restore vào DB riêng, xác minh quyền/schema/journal và điểm khôi phục trước khi chuyển dịch vụ theo runbook backup. Restore không thu hồi thông tin từng công khai; không dùng rollback để gọi phiếu public là secret. |

Không restart binary cũ trước khi hoàn tất kiểm tra tương thích schema. Tài liệu [Thông báo](../ux-4/announcements.md#triển-khai-và-rollback) ghi phạm vi 0033; quy trình hiện tại phải áp dụng thêm guard 0034 ở đây và trong [Vote](../ux-4/votes.md#triển-khai-và-rollback).

## Việc còn thuộc các bước sau

- G.5 còn runner v2 và phép đo mới 500 player/20 host, bao gồm socket và rate thực tế. Không suy khả năng chịu tải từ suite 129 test.
- G.2/G.6 còn thiết bị thật, công nghệ hỗ trợ và chủ dự án chơi thử.
- Bước 10.4 phải xác nhận cấu hình thật của TLS/reverse proxy, body/connection/time limits, rate theo IP cho guest/join/WS, header frontend/CSP, trusted proxy, Redis/DB ACL và log ngoài ứng dụng. Repo có cache example, không có cấu hình đích đủ để kết luận các lớp này đang bật hay thiếu. Kiểm tra bằng cấu hình được cung cấp và fixture/staging có ủy quyền; không quét endpoint production trong lượt này.

**G.4 đạt trong phạm vi source, fixture local và kế hoạch triển khai nêu trên.** Bản sửa và các check sau sửa đã đạt; các bước trên còn mở và chưa mở pilot.
