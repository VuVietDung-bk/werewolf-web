# G.3 · Restart dịch vụ và hai session cùng user

**G.3 đạt** trong môi trường kiểm thử local riêng: Chromium, PostgreSQL14, API/worker thật và Redis thật trong container. [11 nhóm kiểm tra](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/checkpoint-g/runtime-results.json") qua, không có page error. Không thay mã sản phẩm hoặc schema.

## Phạm vi và cách ly

Script [check_checkpoint_g_runtime.py](../../scripts/check_checkpoint_g_runtime.py) chỉ nhận DB mốc `ma_soi_ux2` trên localhost:55432, rồi tạo/migrate một database mới có tên ngẫu nhiên. Nó từ chối chạy nếu các cổng thử đã có dịch vụ. API :8027, preview :4177 và Redis :56379 đều do script tự tạo; không dừng API, Redis hoặc worker đang phục vụ app.

Redis dùng image local `redis:8.0-alpine`, không pull image, không lưu RDB/AOF. Container có tên/label riêng. Khi kết thúc, script dừng đúng process group đã tạo, xóa container và database thử; các log nằm trong `/tmp/ma-soi-g-runtime-*`. Báo cáo không chứa cookie hoặc khóa cursor.

Fixture có host, hai người chơi và người ngoài. Một người chơi có **hai session xác thực khác ID/cookie**, cùng user và membership; mỗi session mở một browser context. Session thứ hai được tạo trực tiếp trong DB fixture, không thêm đường đăng nhập hay chức năng sản phẩm. Room/cursor/delivery/outbox đi qua API và DB thật.

## Kiểm chứng

| Ca | Thao tác và kết quả |
| --- | --- |
| Hai session | Hai browser của cùng user nhận cùng nguồn chat, mỗi browser có đúng một socket live. |
| Worker crash | `SIGKILL` worker. Chat vẫn commit và nhận được qua DB polling; outbox còn pending. Worker mới phát hết backlog, không thêm nguồn chat trùng. |
| Redis outage | Stop Redis. API/WS vẫn đọc DB, message tới browser; lần publish lỗi tăng attempts và giữ `published_at = null` để thử lại. |
| API crash khi Redis vẫn tắt | Server đã commit tin nhưng HTTP ACK bị cắt. `SIGKILL` API, rồi khởi động API mới với cùng key ring cursor. Cả hai session nối lại; cursor cũ hợp lệ, pha/vote/lịch vẫn còn. Gửi lại dùng cùng request ID, chỉ một nguồn. |
| Quyền sau phục hồi | Tin riêng, yêu cầu và secret ballot của người B không đổi frame, catalog, room version hoặc cursor của cả hai browser người A. Outsider không dùng được cursor này. |
| Redis trở lại | Start container Redis cũ với cache trống. Worker có heartbeat mới, pending outbox về 0; Redis xác nhận subscriber đã đăng ký lại qua `PUBSUB NUMSUB`. |
| Hint trùng | Bơm hai hint Redis giống nhau; không thêm delivery DB hay dòng chat. Đây là kiểm tra chịu hint trùng, không phải giả lập chính xác cửa sổ crash giữa PUBLISH và commit. |
| Lịch thông báo | Lịch sống sót qua mọi lần ngắt; không tự phát khi khởi động lại. Chỉ đăng đúng một lần khi host chủ động chuyển pha. |
| Đổi đội | Cả hai session đang mở đội cũ chuyển sang chỉ đọc, vẫn xem lịch sử đã nhận và không nhận tin gửi sau lúc rời đội. |
| Revoke một session | Browser có session bị revoke về đăng nhập, trong khi session còn lại của cùng user vẫn mở phòng được. |
| Kick | Session còn lại mất quyền phòng, socket/token bị dọn, replay bằng cursor cũ trả 403; người chơi khác vẫn kết nối. |

Một số dòng gộp các assertion; JSON lưu đúng 11 nhóm. SHA-256 của các sự kiện đã commit trước API crash được đối chiếu trước/sau, gồm ID, sequence, kind, visibility, payload, thời điểm và request ID. Outbox được kiểm tra riêng vì attempts/publication phải thay đổi khi retry. Cuối lượt, toàn bộ **24 bản ghi outbox** của fixture đã được publish. Frame phía browser không chứa sequence/position/payload hoặc trường sự kiện kín bị cấm.

Key ring cursor được giữ ổn định trong các lần restart của cùng lượt để kiểm tra phục hồi token thật; không kiểm tra rotation key hoặc deployment rolling upgrade ở đây. Đây không phải bài đo tải 500 người, failover PostgreSQL hoặc nghiệm thu hạ tầng production.

## Chạy lại

Yêu cầu Docker có sẵn image `redis:8.0-alpine`, PostgreSQL thử ở localhost:55432 có quyền tạo/xóa DB, và production build frontend. Không chạy cùng backend suite dùng DB thử này.

```bash
npm run build --prefix frontend

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/check_checkpoint_g_runtime.py
```

G.3 đóng sau lượt này. Các mục G.2, G.4–G.6 và G tổng vẫn mở theo [biên bản G](README.md).
