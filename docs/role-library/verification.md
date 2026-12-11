# Kiểm chứng RLA · 12/12/2026

Đối chiếu phạm vi [PLAN](PLAN.md), [catalog24 role](CATALOG.md), [contract](CONTRACT.md) và checklist workspace. **RLA.0–8 và KT1–4 đạt** trên cả PostgreSQL và Redis; phạm vi thiết bị thật/pilot/500 người ghi riêng ở cuối. CHECKLIST.md và WEB_PLAN.md tiếp tục bị gitignore theo yêu cầu chủ dự án.

## Phạm vi và bằng chứng

| Nhóm | Hành vi đã triển khai và cách kiểm |
| --- | --- |
| RLA.1–2 / KT1 |24 role:14 Làng/6 Sói/4 Trung lập, số bản0, mô tả thủ công có ví dụ/ngoại lệ và quyền active/passive/ngày/đêm/liên hệ khi chết. Cùng validator cho editor, library, room và import. Mẫu khởi đầu4 và8 alias cũ còn đọc được. `test_published_catalog_and_portable_validation`, UI đọc Thợ săn, sửa Tiên Tri, icon thiếu vẫn đọc đủ luật; không thêm engine, loại skill hoặc số mục tiêu. |
| RLA.3 / KT2 | Năm bảng cá nhân; CRUD, metadata cursor20, max50 bộ/100 role,10 revision, quota ảnh và receipt riêng owner. Test hai user/đoán ID/icon, phiên bị revoke trong giải mã, hai tab stale, cùng request ID, rollback quota giữa import, GC7 ngày giữ ảnh được revision tham chiếu. Diễn tập migration/restore/retention thật ghi dưới đây. |
| RLA.4 / KT2 | Route home/library độc lập phòng; Mẫu/Bộ của tôi/tìm/cursor, SVG thao tác, editor chung qua adapter không room giả. Khách soạn trước phòng rồi tạo phiên ở lần lưu đầu; nháp/reload/offline và trạng thái lưu. Browser UI kiểm private deep link, tab đang chơi lưu bộ khác không mở socket game, logout tab khác vô hiệu hóa phản hồi ghi đến muộn. Thư viện50 bộ kiểm Back/scroll/search và không tải toàn bộ chi tiết/ảnh. |
| RLA.5 / KT3 | JSON/ZIP version1 strict, field/index lỗi, đầy đủ quyền, không UUID nội bộ/URL ngoài. Preview không ghi bộ/icon; stage15 phút, resume sau reload. Roundtrip ZIP giữa hai người; thay một bộ đích được chọn rõ, diff+revision+confirm. Import mất ACK đã xóa stage vẫn tra receipt, không POST thêm; malformed/quota/session/expiry/stale không ghi một phần. |
| RLA.6 / KT3 | Create+copy một transaction; host replace/add/chọn subset/diff/tên trùng/version, remap candidate và ảnh. UI cố ý mất ACK ở create/apply/save-from-room: server ghi một lần, client tra kết quả sau reload. Hai tab sửa catalog khi confirm đang mở phải xem diff lại. Sửa/xóa nguồn không đổi snapshot/icon ván đã dùng. API chặn lệnh mới ở drafting/assigned/playing/finished/cancelled và nonhost; replay lệnh cũ không áp dụng lại. Import chỉ tạo bộ cá nhân nên không giữ room lock khi parse; quyền/phase được kiểm riêng lúc áp dụng. |
| RLA.7 / KT4 |19 PNG nguồn ImageGen+19 build128, dùng lại5 icon v1,24 role có24 icon riêng. Registry27 key chung; gallery24/32/48/128 trên nền sáng/tối đã xem, các cặp khiên/nỏ, sói/mặt nạ/dấu chân/hàm/cương miện phân biệt bằng silhouette. Key/URL phát hành bất biến; lazy/fallback/nhãn phe bằng chữ. Bốn viewport1440/1024/390/320 kiểm popup/footer/Escape/focus và primary action sticky. |
| RLA.8 / KT4 | Ván UI có host+2 player, chuẩn bị/import/copy rồi random→draft1–3→random qua ba ván cùng mã sảnh, kiểm đúng ba mục lịch sử. Hồi quy chat đội/DM/emoji, quyền role/request, vote công khai/kín, thông báo/ẩn chết/hẹn pha, ghi chú, kick và vòng đời. Báo cáo tài nguyên/backup/rollout và ảnh ứng dụng thực được giữ gọn; các cổng thiết bị thật/pilot/500 người vẫn riêng. |

Nguồn kiểm chính: [API/roundtrip](../../backend/tests/test_role_library.py), [biên/quota/race/GC](../../backend/tests/test_role_library_edges.py), [UI ván/thư viện](../../scripts/check_rla.py), [UI phiên/ACK/offline](../../scripts/check_rla_edges.py), [tài nguyên](../../scripts/check_rla_resources.py), [storage](../../scripts/check_rla_storage.py), [art](../../scripts/check_rla_art.py). Test backend gọi API ASGI/DB riêng để kiểm nguyên tử và race; các script UI thao tác điều khiển thật bằng Chromium, không gọi hàm ứng dụng qua evaluate.

## Cấu hình và kết quả chạy

QA riêng: PostgreSQL16 ở55432 (`ma_soi_uxr`, `ma_soi_uxr_regressions`), Redis8 ở56379 khi bật. API8027, Vite4177, một API worker, pool4/overflow0 trong lượt có suite resources; Redis có thêm một outbox worker cũng pool4/overflow0. Script sở hữu/dừng các tiến trình nó tạo, từ chối cổng có sẵn. Không dùng DB sản phẩm. Frontend không sửa trong lúc browser suite chạy để tránh HMR làm sai kết quả.

| Kiểm tra | Kết quả |
| --- | --- |
| Toàn bộ backend |303 passed; sau bổ sung gauge/ràng buộc phase đã chạy lại14 kiểm liên quan, đều đạt |
| Frontend |16 file test đạt; TypeScript+Vite build đạt sau toàn bộ sửa UI cuối |
| Catalog/asset/wireframe | Registry TypeScript đúng nguồn JSON;27 key/PNG và24 trạng thái prototype đạt. Wheel đã kiểm có đúng `app/data/role-icons.json` |
| Migration/schema/restore |5 nhóm đạt tại head0036: legacy0034→head/schema, empty downgrade/up, pg_dump/restore giữ owner/revision/byte ảnh/copy phòng, retention91 ngày không xóa thư viện, populated downgrade bị chặn |
| Browser PostgreSQL |83 nhóm UI: RLA13, recovery9, lifecycle10, core28, home7, mobile5, edges7, names4. Lượt đầy đủ80 nhóm đạt, sau bổ sung ca add/JSON/browser đã chạy lại22 nhóm RLA liên quan, đều đạt; hai nhóm tài nguyên cũng đạt |
| Browser Redis |83 nhóm UI +2 nhóm tài nguyên đạt trong một lượt đầy đủ; không page error. Cùng13 nhóm RLA/9 recovery/61 hồi quy như PostgreSQL |

Các sửa phát hiện trong kiểm chứng: slot file phải được chiếm trước đọc BLOB/body; metadata save và dedupe không tải byte ảnh vô ích; stage GC không giữ khóa stage khi khóa account; import commit kiểm lại phiên/stage/revision sau decode. Client tách nháp theo user/scope, không nhận phản hồi private sau logout, giữ request ID nhỏ qua reload; hộp apply giữ version đã xem. Popup trả focus về summary của menu đã đóng; phục hồi cuộn chờ đúng route tải xong. Lỗi ghi được tách khỏi lỗi tải để refresh danh tính sau lần lưu đầu không xóa thông báo mất ACK.

## Tài nguyên

Đây là probe nhỏ kiểm giới hạn file/query/connection, **không phải phép đo tải500 người hoặc xác nhận SLO p95/p99**. Seed50 bộ×100 role, mỗi role mô tả4000 ký tự; list chỉ metadata20 bộ,5734 byte, không fanout GET chi tiết/icon. Chi tiết100 role chỉ tải khi mở; Back khôi phục50 hàng/vị trí và search theo URL, bốn viewport không tràn, header thao tác dưới190 px.

File ảnh nhiễu dùng42 PNG tĩnh512×384, tổng ảnh33.060.006 byte, ZIP33.077.859 byte (31,5 MiB),100 role. Tám vòng preview→commit→export cập nhật cùng một bộ, tái sử dụng ảnh. Hai import thêm khi slot bận phải429/Retry-After; tám actor gửi mỗi người đúng một tin trong vòng đầu, không lặp nhịp spam.

| Số đo | PostgreSQL probe riêng | PostgreSQL8 vòng sau UI RLA | Redis |
| --- | ---: | ---: | ---: |
| Preview vòng1 |2,626s | 2,444s | 2,431s |
| Chat8 tin min–max |18,13–42,57ms | 16,25–22,82ms | 14,94–20,70ms |
| PostgreSQL connections cuối |2 | 4 | 5 |
| RSS trước file |107,0 MiB | 124,9 MiB | 133,3 MiB |
| HWM tiến trình |497,2 MiB | 725,4 MiB | 713,3 MiB |
| RSS sau vòng2 / vòng3 |371,2 /371,2 MiB | 380,9 MiB / 476,0 MiB | 390,9 MiB / 486,0 MiB |

Tại vòng6/7/8 PostgreSQL, RSS sau export lần lượt 599,5 MiB, 599,5 MiB, 599,5 MiB; HWM đạt 725,4 MiB. Redis ổn định 587,3 MiB ở vòng6–8, HWM 713,3 MiB. Các vòng đầu tăng RAM trước khi plateau, nên không dùng riêng vòng đầu để dự trù container.

Polling RSS50ms có thể bỏ lỡ đỉnh; HWM của OS mới là đỉnh được ghi ở bảng. Tám lượt hữu hạn không chứng minh không có memory leak lâu dài; allocator có thể giữ RAM sau file. [Runbook](OPERATIONS.md#giám-sát-file-và-ngân-sách-tiến-trình) nêu điểm khởi đầu1 GiB RAM/worker nhận file và cộng ngân sách DB/Redis/outbox/tổng connection; cần đo lại ở staging thật. Không tự tăng worker/DB connection hoặc sửa cấu hình production từ probe này.

## Chạy lại

Tạo/khởi động hạ tầng theo [RUN UXR](../ux-remediation/RUN.md#chuẩn-bị-dịch-vụ-riêng). Hai container QA riêng có label `ma-soi-test=uxr` phải đang chạy; DB QA phải ở head. Các suite UI/resource dùng cổng riêng và tự dừng API/Vite/outbox. Không chạy hai runner dùng cùng cổng. Art check không cần API; storage chỉ tạo rồi xóa DB tạm trong container QA đã xác minh label.

```sh
DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/ma_soi_uxr_regressions APP_ENV=local .venv/bin/pytest backend/tests -q
(cd frontend && npm test && npm run build)
.venv/bin/python scripts/generate_role_registry.py --check
.venv/bin/python scripts/check_rla_art.py
.venv/bin/python scripts/check_rla_storage.py
.venv/bin/python scripts/run_uxr_checks.py --mode postgres --suite rla rla-edges lifecycle core home mobile edges names resources
.venv/bin/python scripts/run_uxr_checks.py --mode redis --suite rla rla-edges lifecycle core home mobile edges names resources
```

`rla-edges` dùng ZIP do suite `rla` xuất ở cùng mode; chạy theo thứ tự trên. Profile persistent thử đóng/mở browser được tạo tạm rồi xóa. Chạy maintenance theo [OPERATIONS](OPERATIONS.md), không chạy xóa dữ liệu bằng DB sản phẩm để lặp QA.

## Bàn giao và giới hạn

[Hướng dẫn](README.md), [file format](FILE_FORMAT.md), [rollout/backup/GC/rollback](OPERATIONS.md), [manifest nguồn/build art](../art-source/v2/ASSETS.md). Trước RLA, [trang vào làng](../ux-remediation/postgres/screenshots/guest-1440.png) chỉ có phòng/lịch sử; nay có thư viện/editor trước phòng. Ảnh sau: [thư viện desktop](screenshots/library-desktop.png) và [320px, hành động lưu luôn ở đầu](screenshots/library-mobile.png). Tên40 ký tự `W` là fixture kiểm tra độ rộng. Raw JSON/log/ZIP/dump ở `.local/ux-evidence/rla/` hoặc `/tmp`, không phải tài liệu phát hành.

Thử này dùng Chromium headless và viewport, không thay thử điện thoại thật/trình đọc màn hình hoặc chủ dự án chơi pilot. **G.2 phần thiết bị thật, G.5/SQL.7 và G.6 vẫn mở.** Các số tải cũ có báo cáo riêng; không cộng nhóm RLA để tuyên bố500 người đạt. Chưa triển khai production hoặc cài cron thật; các migration chỉ áp dụng DB QA trong lượt này.

Đã dọn artifact tạm của lượt này: cây `backend/build` do kiểm wheel tạo, wheel/cache formatter trong `/tmp`, log trung gian, ảnh lỗi cũ và dump diễn tập. Giữ19 PNG gốc+19 build, prompt/manifest, script tái kiểm, hai ảnh UI đại diện trong docs và kết quả cuối nhỏ trong vùng ignored; không đưa profile trình duyệt/cookie/file upload QA vào Git. Hai container QA được trả về trạng thái dừng sau khi hoàn tất; không dừng/xóa dịch vụ khác.
