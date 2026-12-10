# Chạy lại kiểm tra UXR / UXH

Cần dependency backend dev, frontend và Chromium của Playwright đã được cài trong môi trường local. Chỉ dùng DB thử riêng. Runner ghi lại tài khoản/phòng kiểm tra bằng UI, nên không trỏ cổng dưới đây vào PostgreSQL ứng dụng hoặc production.

## Chuẩn bị dịch vụ riêng

Nếu chưa có container mang đúng các tên này, tạo PostgreSQL/Redis thử, chỉ bind loopback:

```bash
docker run -d --name ma-soi-uxr-db --label ma-soi-test=uxr -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=ma_soi_uxr -p 127.0.0.1:55432:5432 postgres:16-alpine
docker run -d --name ma-soi-uxr-redis --label ma-soi-test=uxr -p 127.0.0.1:56379:6379 redis:8.0-alpine redis-server --save '' --appendonly no
```

`trust` chỉ dành cho DB thử bind localhost này. Nếu đã có container, kiểm tra tên/label/cổng trước, rồi dùng `docker start ma-soi-uxr-db ma-soi-uxr-redis`; không tạo thêm hoặc xóa dịch vụ có sẵn để giành cổng. Chờ `docker exec ma-soi-uxr-db pg_isready -U postgres` báo sẵn sàng.

Nâng schema của DB UI riêng:

```bash
DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/ma_soi_uxr APP_ENV=local .venv/bin/alembic -c backend/alembic.ini upgrade head
```

## UI thật

```bash
.venv/bin/python scripts/run_uxr_checks.py --mode postgres --suite core
.venv/bin/python scripts/run_uxr_checks.py --mode postgres --suite lifecycle home mobile edges
.venv/bin/python scripts/run_uxr_checks.py --mode redis --suite core
.venv/bin/python scripts/run_uxr_checks.py --mode redis --suite lifecycle home mobile edges
```

Có thể tách từng suite khi hệ thống chạy lệnh có giới hạn thời gian. Không chạy hai runner đồng thời: dùng chung API8027/Vite4177 và DB UI. Runner từ chối cổng có dịch vụ, sở hữu và dọn các process group API/Vite/worker/browser-test của mình khi xong hoặc bị TERM; không dừng dịch vụ của người dùng. Sau ngắt cưỡng bức KILL, kiểm tra đúng PID/command/cổng trước khi dọn process thử bị bỏ lại.

Mỗi suite tạo session và phòng mới qua UI, không phụ thuộc ID của lần chạy cũ. Các JSON và screenshot được ghi vào `.local/ux-evidence/latest/postgres/` hoặc `redis/`, ngoài Git; không phát sinh raw trong docs. Request trace chỉ ghi method/path, không ghi cookie/token/body. Dữ liệu lỗi được chèn trên request UI thật; không gọi API để thay thao tác. Không sửa source trong khi đang chạy vì Vite HMR có thể làm mất ngữ cảnh ca kiểm tra.

## Backend và frontend

Full backend dùng một DB mới khác UI. Trong lượt đã lưu, DB đó là `ma_soi_uxr_regressions`:

```bash
docker exec ma-soi-uxr-db createdb -U postgres ma_soi_uxr_regressions
DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/ma_soi_uxr_regressions APP_ENV=local .venv/bin/alembic -c backend/alembic.ini upgrade head
DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/ma_soi_uxr_regressions APP_ENV=local APP_ORIGINS=http://localhost:5173 .venv/bin/pytest backend/tests -q
DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/ma_soi_uxr_regressions APP_ENV=local .venv/bin/alembic -c backend/alembic.ini check
npm test --prefix frontend
npm run build --prefix frontend
```

Không `dropdb` nếu tên đã tồn tại; dùng tên thử mới và đổi cả ba lệnh cho cùng DB đó. Không chạy full backend trong lúc suite UI đang dùng dịch vụ.

Sau khi thử xong có thể dừng hai container mang label `ma-soi-test=uxr`. Không đưa chúng vào cấu hình production. Phạm vi và giới hạn nghiệm thu nằm trong [báo cáo](README.md).
