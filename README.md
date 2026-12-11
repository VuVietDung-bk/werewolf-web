# Ma Sói Web

Web Ma Sói do quản trò điều hành, hỗ trợ role tùy chỉnh, chat chung/đội/riêng với quản trò, vote và công bố nhật ký sau trận. Mã bot Discord cũ nằm trong `archives/` để tham khảo. Kế hoạch/checklist nội bộ được giữ ngoài Git.

## Trạng thái hiện tại

Giao diện trong phòng gồm **Chat / Role / Quản lý**. Xem [tổng kết Chat](docs/ux-3/completion.md), [Thông báo và Vote](docs/ux-4/README.md), [Role](docs/ux-5/README.md), [Quản lý](docs/ux-6/README.md) và [kiểm tra tích hợp](docs/checkpoint-g/README.md).

Trang chủ đã dùng cùng theme với phòng, đưa **Tiếp tục** lên đầu và gom lịch sử theo sảnh. Đợt UXR/UXH sửa đồng bộ phát role, mục tiêu yêu cầu, xác nhận thao tác, editor role, link/nhật ký và phục hồi mạng; xem [báo cáo và kiểm chứng](docs/ux-remediation/README.md). Tên phòng do quản trò đặt, tối đa **20 ký tự**, có bộ đếm khi tạo/sửa; tên người chơi cũng tối đa 20 ký tự. [Giới hạn và cách hiển thị tên](docs/ux-home/name-limits.md). Phiên khách giữ tối đa 30 ngày trên cùng hồ sơ trình duyệt; đăng xuất/mất cookie chưa có cách lấy lại bằng tên hiển thị, UI có cảnh báo và mặc định Giữ phiên.

Đợt tối ưu SQL/connection đã dừng theo giới hạn 29 giờ tổng. Cấu hình đo PostgreSQL 14.25, API 8 × pool 20, nhịp 1 tin/người/25 giây đã nghiệm thu **50 và 100 người**. **250/500 người, SQL.7 và G.5 chưa hoàn thành**; cấu hình production chưa thay đổi. [Báo cáo hiện hành](docs/checkpoint-g/SQL_CONNECTION_REPORT_20261210.md) có số đo và phần còn lại.

Trang chủ có **Bộ role** để soạn, lưu và nhập/xuất bộ trước khi mở phòng. Có 24 role mẫu, 24 icon riêng (19 mới), thư viện cá nhân và copy cấu hình độc lập vào sảnh. [Hướng dẫn sử dụng](docs/role-library/README.md), [catalog](docs/role-library/CATALOG.md), [kế hoạch RLA](docs/role-library/PLAN.md) và [kiểm chứng](docs/role-library/verification.md). Mô tả role do quản trò xử lý; hệ thống không tự thực thi kỹ năng.

## Chạy local

Yêu cầu: Python 3.10+, Node 22.12+, npm, Docker Compose. Compose dùng cổng host **5433** cho PostgreSQL và **6380** cho Redis.

```bash
docker compose up -d postgres redis
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e './backend[dev]'
export DATABASE_URL=postgresql+psycopg://ma_soi:ma_soi_local_only@127.0.0.1:5433/ma_soi
export APP_ENV=local
export REDIS_URL=redis://127.0.0.1:6380/0
alembic -c backend/alembic.ini upgrade head
uvicorn app.main:app --app-dir backend --reload --port 8000
```

Trong terminal riêng, dùng cùng `DATABASE_URL` và `REDIS_URL` rồi chạy worker phát outbox:

```bash
.venv/bin/python -m app.outbox_worker
```

Redis và worker giúp đánh thức WebSocket nhanh sau khi sự kiện đã commit. Nếu một trong hai tạm ngắt, API vẫn đọc sự kiện từ PostgreSQL định kỳ; worker sẽ thử phát lại hàng outbox còn chờ khi Redis trở lại. Có thể chạy API không đặt `REDIS_URL` để dùng riêng PostgreSQL. [Diễn tập phục hồi bước 9.1](docs/step-9/progress.md).

Sao lưu local bằng `BACKUP_DIR=backups bash scripts/postgres_maintenance.sh backup`; khôi phục thử sang DB mới bằng `bash scripts/postgres_maintenance.sh restore-check backups/TEN_FILE.dump restore_test_1`. Xem [runbook sao lưu/khôi phục](docs/step-9/backup-restore.md) trước khi đặt lịch và bật xóa dữ liệu.

Chủ dự án đã chọn xóa phòng trên web từ 90 ngày sau khi ván kết thúc hoặc sảnh bị hủy và giữ mỗi bản sao DB tối đa 7 ngày. [Mẫu lịch vận hành](deploy/maintenance.cron.example) dọn backup cũ và chạy backup/xóa phòng hằng ngày; lịch này được cài khi triển khai production ở bước 10.4, chưa chạy tự động trên máy local.

Giám sát: đặt `METRICS_TOKEN` rồi gọi `GET /internal/metrics` bằng bearer token trên mạng nội bộ. [Runbook bước 9.3](docs/step-9/monitoring.md) có dashboard Grafana, rule Prometheus và cách xử lý cảnh báo; scrape và kênh nhận cảnh báo được cài ở bước 10.4.

[Báo cáo thử tải bước 9.5](docs/step-9/load-test.md) có script chạy lại, cấu hình local và số liệu 500 người chơi. Kịch bản 50 lệnh trải trong một giây đạt ngưỡng; ca 50 lệnh đồng thời được ghi riêng vì p95 lệnh quản trò vượt 500 ms.

[Biên bản Kiểm tra D](docs/step-9/checkpoint-d.md) có ván tích hợp, diễn tập restart Redis/API, đối chiếu backup, lượt tải 500 người sau sửa log và ảnh thử trên desktop/điện thoại với mạng chậm hoặc thiếu art.

[Báo cáo security audit](docs/security-audit/REPORT.md) và [các mục cần xác minh khi triển khai](docs/security-audit/NEEDS-VALIDATION.md) ghi chứng cứ từ mã nguồn, trạng thái xử lý và giới hạn của lượt rà soát.

Trong terminal khác:

```bash
cd frontend
npm ci
npm run dev
```

Mở `http://localhost:5173`. API liveness ở `http://localhost:8000/api/health/live`. Vite chuyển tiếp đường dẫn `/api` tới API local.

### Tự thử với quản trò và người chơi ảo

Chế độ này chỉ hoạt động khi API chạy local và được bật rõ ràng. Trong terminal API, đặt thêm `ENABLE_DEMO_MODE=1` rồi khởi động lại Uvicorn. Sau khi API và Vite đã chạy, mở terminal khác tại thư mục gốc:

```bash
.venv/bin/python scripts/create_demo.py
```

Lệnh tạo một phòng chờ với 1 quản trò, 5 người chơi thử và 5 loại role mẫu, đủ để mỗi người chọn một role riêng. Mở đường dẫn lệnh in ra, chọn tài khoản ở thanh **Trải nghiệm local**, rồi bấm **Chuyển tài khoản**. Quản trò có thể sửa role, đóng đăng ký, phát role và bắt đầu trận. Chuyển sang từng người chơi để xem role riêng, tin riêng tại Chat → Quản trò và thông báo. Các tài khoản thử không tự chat hay ra quyết định. Mỗi tab cùng trình duyệt dùng chung cookie; muốn xem đồng thời nhiều vai, dùng các hồ sơ trình duyệt riêng.

Chạy lại lệnh sẽ in lại đường dẫn phòng cũ. Thêm `--new` để tạo phòng mẫu mới mà vẫn giữ phòng cũ trong DB. Mã chuyển vai nằm trong `.local-demo.json` đã được gitignore; chỉ dùng đường dẫn này trên máy local và không chia sẻ. Khi không cần nữa, khởi động API mà không có `ENABLE_DEMO_MODE=1` để khóa bộ chuyển vai. Nếu dùng cổng khác, truyền `--api-port` và `--web-port` cho script, đồng thời đặt `API_PROXY_TARGET` cho Vite và thêm origin của Vite vào `APP_ORIGINS`.

Trang vào làng dùng để đăng nhập, tạo/vào phòng và mở lại lịch sử. Trong phòng chỉ có ba tab **Chat / Role / Quản lý**. **Chat** có Thông báo và Vote ở đầu danh sách, sau đó general, các đội được phép và chat với quản trò; màn nhỏ mở kênh/thành viên bằng drawer. **Role** chứa danh mục, thiết lập/phát role trước trận và role riêng; **Quản lý** chứa thông tin phòng, bàn quản trò, yêu cầu, điều hành và nhật ký/kết quả sau trận. Menu tên phòng đưa về trang vào làng (cũng là nơi đổi tài khoản demo). Các đường dẫn màn cũ tự chuyển tới khu vực tương ứng; tải lại/Back/Forward giữ màn/kênh trong URL.

Mỗi tài khoản chỉ được quản trò hoặc chơi trong một phòng đang hoạt động. Khi trận kết thúc, quản trò mở ván mới trong cùng sảnh; người chơi có thể rời hoặc sang ván kế tiếp. Trang vào làng nhóm các ván thành một phòng, các ván cũ nằm trong **Lịch sử**. UX2 giữ các đường chức năng trong khung mới; UX3 đã có timeline/composer/emoji, DM hợp nhất, registry và timeline HTTP v2. Realtime dùng chung, HTTP recovery, read state và reaction cho chat chung/đội/quản trò đã có. Lịch sử dài render theo cửa sổ; khi quay lại đoạn cũ có nút xem tiếp hoặc đến tin mới nhất, tự gửi tin sẽ về cuối thật. Vị trí lưu theo tài khoản/phòng/kênh bằng metadata trong session, được xóa khi đăng xuất. Thông báo đã dùng timeline/composer giống Chat: quản trò gửi văn bản trực tiếp hoặc hẹn lần chuyển pha tiếp theo, sửa/hủy lịch trong popup; công bố sống/chết có nội dung đăng kèm tùy chọn. Vote hỗ trợ public/secret bất biến theo vòng; người chơi chọn nháp rồi bấm Chốt phiếu, còn quản trò dùng popup để mở/tổng hợp/quyết định. Phiếu kín không tạo badge hoặc hoạt động cho người khác. [Biên bản UX2 và Kiểm tra E](docs/ux-2/verification.md).

Nếu Uvicorn đã chạy trước khi bạn `export DATABASE_URL` và `APP_ENV`, hãy dừng rồi chạy lại tiến trình đó; biến môi trường mới không tự được nạp vào tiến trình đang chạy. Khi dùng cổng khác, đặt `API_PROXY_TARGET` cho Vite và thêm Origin của frontend vào `APP_ORIGINS` của API.

Bản này cần migration head **0036_active_library_index**, gồm 0028 cho DM hợp nhất, 0029 cho registry kênh, 0030 cho delivery theo người nhận, 0031 cho mốc đã đọc, 0032 cho reaction và 0033 cho timeline Thông báo/version lịch hẹn và 0034 cho chế độ Vote/projection công khai. Dừng API/worker và các tác vụ ghi dữ liệu phòng, chạy `.venv/bin/alembic -c backend/alembic.ini upgrade head` với đúng `DATABASE_URL`, rồi khởi động mã mới. Migration giữ dữ liệu tin cũ; backfill delivery chỉ dùng lịch sử audience có chứng cứ, không suy từ đội hiện tại. 0031 khởi tạo lịch sử có sẵn là đã đọc cho mục đích badge, không thay nội dung/transcript; tin gửi sau nâng cấp dùng mốc mới. 0032 thêm bảng reaction trống, không thay read checkpoint. 0033 dựng projection văn bản của thông báo cũ, giữ nguồn và lịch sử sửa/xóa, khởi tạo phần lịch sử Thông báo là đã đọc; lịch hẹn có version để chặn sửa/hủy từ dữ liệu cũ. [Triển khai/rollback Thông báo](docs/ux-4/announcements.md#triển-khai-và-rollback). 0034 giữ vòng cũ bí mật, khóa mode sau mở và dựng read model Vote. 0035 thêm thư viện/revision/icon/preview/receipt cá nhân và version/tùy chọn của catalog phòng; 0036 thêm index phân trang các bộ chưa xóa. [Triển khai và rollback thư viện](docs/role-library/OPERATIONS.md). Khi đã có vòng public, migration chặn downgrade để không gắn nhãn bí mật cho phiếu đã phát. [Triển khai, tương thích client cũ và rollback Vote](docs/ux-4/votes.md#triển-khai-và-rollback). Lượt lịch sử dài không thêm schema hoặc dependency; triển khai lại cả API và frontend để có seek theo mốc/forward pagination. [Chi tiết reaction và kiểm chứng migration](docs/ux-3/reactions.md).

Nếu chưa cập nhật dependency từ lượt timeline v2, cài lại `python -m pip install -e './backend[dev]'` để có dependency mã hóa, rồi khởi động lại API. Một worker với `APP_ENV=local` tự dùng khóa tạm; môi trường khác local hoặc nhiều worker cần cùng `CHAT_CURSOR_KEYS` và `CHAT_CURSOR_ACTIVE_KEY`. Khóa dùng cho cả timeline và HTTP recovery `/api/v2/rooms/{id}/sync`. [Hướng dẫn tạo/xoay khóa và giới hạn rollout](docs/ux-3/opaque-timeline.md#cursor-và-cấu-hình). Frontend dùng delivery feed/WebSocket v2 qua provider chung cho phòng. Nâng migration tới head 0036 rồi khởi động lại API và frontend khi cập nhật. Reaction dùng bộ chọn 50 emoji Unicode, chỉ thêm/gỡ của mình, cập nhật đúng người nhận và lưu lịch sử sau trận; không cần dependency mới. Player trong trận nhận 426 khi gọi các đường đọc numeric cũ; WS cũ đóng 4406 và không phát cursor. Công cụ numeric còn dành cho quản trò/lịch sử sau trận theo quyền. Cập nhật API và frontend đồng bộ; [phạm vi, tương thích và kiểm thử](docs/ux-3/completion.md).

Kiểm tra migration (terminal đã kích hoạt `.venv`):

```bash
export DATABASE_URL=postgresql+psycopg://ma_soi:ma_soi_local_only@127.0.0.1:5433/ma_soi
alembic -c backend/alembic.ini check
```

`alembic -c backend/alembic.ini downgrade base` chỉ dùng với DB thử nghiệm trống để kiểm tra đường xuống; lệnh này gỡ tất cả bảng của migration nền tảng.


## Tài liệu và vận hành

- [Cấu hình staging](.env.staging.example) và [Docker Compose local](compose.yaml).
- [Sao lưu/khôi phục](docs/step-9/backup-restore.md), [giám sát](docs/step-9/monitoring.md), [security audit](docs/security-audit/REPORT.md).
- [Workload và cách đo tải](docs/checkpoint-g/sql-7-realistic-workload.md), [điều kiện nghiệm thu SQL.7](docs/checkpoint-g/sql-7-completion-requirements-20261202.md).
- [Lịch sử thử tải đã lưu trữ](docs/checkpoint-g/ARCHIVE.md) và [biên bản dọn dẹp](docs/checkpoint-g/CLEANUP.md).
- [Báo cáo UXR/UXH](docs/ux-remediation/README.md) và [dọn raw UX, tra cứu bằng chứng local](docs/QA_ARCHIVE.md).

`.env.example` và `.env.staging.example` là mẫu biến môi trường. CI build frontend, chạy migration rồi kiểm tra API/DB trên PostgreSQL sạch. Các số đo tải trước UX mới được giữ trong tài liệu lịch sử; không thay thế nghiệm thu UX hiện hành.
