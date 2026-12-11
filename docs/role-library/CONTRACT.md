# RLA.1 · Hợp đồng triển khai

Phạm vi theo [PLAN](PLAN.md). Wireframe tương tác ở [wireframes.html](wireframes.html); dùng dữ liệu minh họa, không gọi API. Đây là baseline triển khai được chốt trong goal RLA, không phải bằng chứng tính năng đã đạt.

## Điều hướng và thao tác

- Ngoài phòng: Phòng của tôi / Bộ role / Lịch sử. Route thư viện dùng `#library`, `#library/templates`, `#library/sets/<uuid>`, query tìm kiếm có trong URL; không mount RoomLayout/socket chỉ để mở thư viện.
- Mẫu mặc định là Core24, chỉ đọc; Sao chép tạo bản nháp, lần Lưu đầu mới ghi theo user. Bộ cũ4 role vẫn là lựa chọn tương thích, không nâng ngầm dữ liệu phòng đã có.
- Danh sách phân trang20, bộ riêng tối đa50; editor tối đa100 role. Bộ có title40/description1000; role và quyền dùng validator hiện có. Editor một modal, body cuộn/footer cố định, mô tả180px, icon thu gọn.
- Guest xem mẫu không tạo session. Lưu/nhập/upload lần đầu mở form tên20; GET auth trước khi tạo guest, retry không sinh danh tính mới. Lưu bộ phải rõ trạng thái chưa lưu/lỗi/đã lưu; nháp phân tách identity/set/revision/room context, logout xóa dữ liệu browser riêng.
- Tạo phòng chọn Để trống / Core24 / Bộ riêng, pin revision; số bản không bằng số ghế chỉ hiển thị cần chuẩn bị, không tự cân phe hoặc bắt đầu draft.
- Trong sảnh: Nạp bộ (replace hoặc add các role chọn), Nhập file và Lưu về thư viện; một confirm áp dụng cuối có diff, version đích và tổng bản. Không áp dụng khi drafting/assigned/playing/finished.

## API

| Endpoint | Quyền / contract |
| --- | --- |
| GET `/api/role-library/templates` và `/{key}` | Public, chỉ các mẫu được phát hành; key/version/fingerprint/catalog |
| GET `/api/role-library/sets` | Owner; `cursor`, `q`, `limit` ≤20; metadata/counts, không payload/icon bytes của từng bộ |
| POST `/api/role-library/sets` | Owner; document +client_request_id; tạo mới, không ghi đè do trùng tên |
| GET/PUT/DELETE `/api/role-library/sets/{id}` | Owner; PUT có expected_revision +request ID, DELETE có expected_revision; GET một revision nếu còn giữ |
| POST/GET `/api/role-library/icons[/{id}]` | Owner; upload1 MiB/512 tĩnh, validate nội dung, chuẩn hóa PNG; private no-store |
| POST `/api/role-library/imports/preview` | Owner; raw JSON/ZIP; validate ngoài transaction rồi stage TTL15 phút; chưa ghi bộ/role/icon |
| GET `/api/role-library/imports/{id}` | Owner; mở lại preview còn hạn, không ghi bộ/icon |
| GET `/api/role-library/operations/{request_id}` | Owner; receipt bền vững sau commit để đối chiếu khi mất ACK/reload, kể cả stage đã xóa |
| POST `/api/role-library/imports/{id}/commit` | Owner; name/target/expected_revision/request ID; revalidate file, session, owner, expiry/quota; lưu nguyên tử |
| GET `/api/role-library/sets/{id}/export?format=json|zip` | Owner; đúng revision; JSON có custom icon cần chấp nhận fallback, ZIP mang đủ ảnh |
| POST `/api/rooms/{id}/role-library/apply` | Host open/closed; source/revision/mode/selected_keys/expected_catalog_version/request ID |
| POST `/api/rooms/{id}/role-library/save` | Host; sao chép cấu hình, không assignments/state/DM/note; tên bộ mới40 |
| PATCH `/api/rooms/{id}/role-library/preferences` | Host open/closed; mode/candidate IDs/expected catalog version/request ID |
| POST `/api/rooms` | Mở rộng source/revision/request ID; create+copy+event một transaction, giữ một phòng hoạt động |

Các request đổi dữ liệu dùng Origin/CSRF/session guard hiện có; owner không suy từ body. ACL trả404 cho tài nguyên cá nhân không thuộc mình;401 cho phiên không còn hợp lệ. Conflict409 không tự ghi đè, quota413/429 có thông báo; format/image415 và validation422 có đường dẫn lỗi. Import preview có staging riêng giới hạn1/user và256 MiB tổng byte stage, không chiếm quota bộ/icon đã lưu. Stage TTL có cleanup định kỳ và cleanup trước admission; mất ACK commit tra receipt trước khi đòi stage còn tồn tại. Không giữ DB lease trong lúc đọc file/giải nén/Pillow.

## Document nội bộ và file portable v1

Document editor có `name`, description, roles (key cục bộ +RoleInput) và distribution_preferences (mode random/draft, candidate_keys). ID ảnh trong document nội bộ phải thuộc owner; room copy remap sang ID icon phòng. Mẫu revision bất biến, giữ10 revision gần nhất; icon được revision tham chiếu không bị dọn.

File portable có `format="werewolf.roles"`, `schema_version=1`, `name`, description, roles, distribution_preferences và assets. Role không mang UUID nội bộ; icon là `{kind: "builtin", key}` hoặc `{kind: "asset", key}`. Asset manifest chỉ trỏ `assets/<name>.png`; export giữ cả bytes và hash. Phải khai báo rõ role_kind/request_phases/request_when_dead và toàn bộ host_contact; không tự bật quyền khi thiếu field. Text render nguyên văn, không HTML hay engine.

JSON UTF-8 ≤1 MiB, chỉ builtin icons hoặc fallback được xác nhận. ZIP ≤34 MiB upload, ≤33 MiB byte thực giải nén, ≤101 entry, một `roles.json`, tối đa100 ảnh. Từ chối duplicate JSON keys/ZIP entries, tên role/key trùng sau NFC/casefold, path/symlink/encryption/nested archive/ảnh giả. Preview giữ file stage và trả thumbnail nhỏ/summary/lỗi, không cần lưu ảnh vào kho chính; commit kiểm tra lại. File có lỗi không nhập từng phần.

## Dữ liệu, version và retention

- Thêm user_role_sets/revisions/icons/import_stages/receipts; FK owner, index phân trang, lock owner trước khi kiểm quota và ghi.
- RoleSet phòng thêm catalog_version và distribution_preferences; mỗi role CRUD/quantity/name/icon/candidate và bulk apply bump version dưới room lock. Chat không tăng version catalog.
- Khóa theo account → session → bộ cá nhân → room khi cần nhiều scope. Đọc/chuẩn hóa trước, xác minh lại phiên và version sau khi lấy khóa. Phòng không chờ lock thư viện đang upload.
- Receipt tạo bộ/import/tạo phòng có unique(owner,request ID), hash payload và result ID; replay payload khác409, ACK mất không nhân dữ liệu. Xóa bộ không tái dùng request ID để tạo bản khác.
- Copy phòng tự có định nghĩa/icon/prefs; source bị sửa/xóa không làm trôi snapshot hoặc mất ảnh lịch sử. Không xóa icon cũ còn được journal/snapshot dùng để giảm quota.
- Bộ riêng không bị dọn theo phòng90 ngày. Backup7 ngày bao phủ dữ liệu mới. GC icon chỉ thu ảnh không được revision còn giữ tham chiếu và đã quá thời gian nháp; stage hết15 phút được dọn riêng. Logout không xóa bộ server, nhưng phải giải thích phiên khách chưa có recovery.

## KT1 trước khi mở phần lưu cá nhân

Danh mục24 đúng14/6/4; luật đủ ví dụ và giới hạn; permissions passive/ngày/đêm được validator chấp nhận;8 alias/icon v1 đọc được; wireframe6 trạng thái/4 viewport, Tab/Escape/modal/copy/import preview có đường hủy. Phần art chỉ tick khi file nguồn/build thực có và xem được khi thu nhỏ, không tick từ key đã đăng ký.

Điều chỉnh quota từ bản đề xuất: ZIP nhận34 MiB/giải nén33 MiB để bộ có32 MiB ảnh PNG chuẩn hóa cộng manifest vẫn xuất rồi nhập lại được; không dựa vào tỷ lệ nén PNG. Trần JSON1 MiB, mỗi ảnh1 MiB, tổng ảnh/bộ32 MiB và staging256 MiB giữ nguyên. Upload/parse giới hạn một tác vụ mỗi worker, quá tải trả429 thay vì chờ giữ body/DB lease.

Body JSON cho lệnh metadata có trần2 MiB trước parse; manifest portable vẫn tối đa1 MiB. Revision là số nguyên dương không vượt2147483647; query tìm tối đa120 ký tự, không NUL. Client giữ payload/request ID đang chờ theo user/scope; tra receipt trước khi đề nghị gửi lại, không tự đổi target hoặc revision của lệnh mất ACK. Dialog áp dụng giữ version đã xem và yêu cầu xem lại diff khi catalog phòng đổi.
