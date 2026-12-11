# RLA · Thư viện bộ role cá nhân, nhập file và mở rộng asset

RLA.0–8 và KT1–4 đã nghiệm thu12/12/2026. Kế hoạch gốc11/12/2026; mã triển khai, hướng dẫn và bằng chứng nghiệm thu được đối chiếu tại [verification.md](verification.md) và [README.md](README.md). Các bảng dưới giữ phạm vi/tiêu chí ban đầu; trạng thái thực thi ghi trong checklist workspace.

Trạng thái: **kế hoạch, chưa triển khai tính năng**. Đây là phần bổ sung theo yêu cầu 11/12/2026, sau UXR/UXH và giới hạn tên mới. [Danh sách 24 role và art](CATALOG.md) là bản luật mẫu để phát triển; không phải engine xử lý role hoặc tuyên bố về một bộ luật Ma Sói chuẩn duy nhất.

## 1. Kết quả người dùng sẽ có

1. Trước khi vào/tạo phòng, mở **Bộ role** ở trang chủ để xem mẫu, tạo/sửa bộ riêng, tải file, xuất file và quản lý những bộ đã lưu.
2. Bất kỳ người chơi nào có phiên đều có thư viện riêng; không cần làm quản trò hoặc có phòng trước. Đang chơi vẫn chuẩn bị bộ cho ván sau được, không đổi dữ liệu ván hiện tại.
3. Khi tạo phòng, chọn **Bộ mẫu / Bộ đã lưu / Để trống**, xem trước rồi tạo phòng với một bản sao độc lập. Trong sảnh, quản trò cũng có thể nạp hoặc lưu bộ đang soạn về thư viện.
4. Chọn ngẫu nhiên và chọn tối đa 3 tiếp tục dùng luồng hiện tại; không ép số ghế theo phe. Bộ role không tự giết, khóa chat, tính thắng hoặc xét yêu cầu.
5. Mở rộng 4 role mẫu hiện có thành **24 role có mô tả/quyền/icon rõ**, với pixel art huyền bí tối màu đã chốt.

Phạm vi đầu không có marketplace, bộ công khai do người dùng đăng, cộng tác chỉnh cùng bộ, import mã thực thi, CSV/Excel hoặc tự suy luận luật từ văn bản. Chia sẻ bằng file xuất có đủ dữ liệu; bộ người dùng mặc định riêng tư.

## 2. Điểm xuất phát và phần dùng lại

| Hiện tại | Điều phải thay đổi |
| --- | --- |
| `RoleSet` gắn một `room_id`; `RoleDefinition` thuộc phòng | Thêm mẫu cá nhân độc lập; giữ các bảng phòng để tránh đổi quyền và snapshot ván cũ |
| `RoleIcon` thuộc phòng, chỉ quản trò tải ảnh | Thêm kho icon cá nhân có quyền theo người dùng; khi áp dụng, sao chép sang icon của phòng |
| `RoleInput` có mô tả, phe, soi ra, đội, số bản, active/passive, pha và quyền DM | Dùng chung validator với thư viện/import, không tạo schema luật thứ hai |
| Bộ mẫu 4 role, 7 icon nền, nền ngày/đêm và SVG trạng thái | Giữ asset/alias cũ, thêm registry icon và nội dung mẫu có version; không đổi URL đã phát hành |
| Role editor/modal và danh mục đã có | Tách phần form dùng chung cho thư viện/phòng, truyền đúng adapter lưu/upload; không dùng `room_id` giả |
| Phiên khách tối đa 30 ngày, chưa có khôi phục sau mất cookie | Lưu theo danh tính server; nói rõ giới hạn và cung cấp export. Không hứa đăng nhập lại bằng cùng tên lấy lại bộ |

## 3. UX ở trang chủ và trong phòng

Trang chủ giữ theme xám của game. Sidebar có **Phòng của tôi · Bộ role · Lịch sử**; mobile là ba mục gọn, vùng nội dung cuộn riêng. Đây là điều hướng ngoài phòng; ba tab trong phòng vẫn **Chat / Role / Quản lý**. Route thư viện độc lập với `room` và `RoomLayout`; mở link trực tiếp, tải lại và Back không buộc chọn/tạo phòng, vẫn giữ bộ đang xem, tìm kiếm, nháp và vị trí đọc.

### Bộ role trước khi vào phòng

- Hai nhóm **Mẫu của game** và **Bộ của tôi**. Mẫu game chỉ đọc, bấm Sao chép để tùy chỉnh; không vô tình sửa bản gốc.
- Đầu trang: tìm tên, lọc nhóm/phe, **Tạo bộ**, **Nhập từ file**. Một hàng/bộ: icon đại diện nhỏ, tên, số loại role, tổng số bản phát ngẫu nhiên, lần sửa; không lẫn số loại với số ghế.
- Mở bộ: danh sách role gọn, sửa số bản tại hàng; Thêm role/Sao chép/Xóa, xem mô tả và sửa bằng modal hiện có. Quyền ngày/đêm/bị động đứng trước icon; mô tả giữ chiều cao hiện tại.
- Nháp phân tách theo user/context/bộ/revision, không dùng chung key với editor của phòng khác. Nháp có trạng thái **Chưa lưu / Đang lưu / Đã lưu / Lỗi lưu**. Nút Lưu bộ là hành động rõ ràng; đóng modal giữ nháp, đổi trang có cảnh báo nếu còn sửa. Không coi local draft là đã lưu trên server.
- Khách chưa có phiên xem mẫu được; khi lần đầu Lưu bộ, nhập tên người chơi tối đa 20 để tạo phiên ngay tại tác vụ, không cần tạo phòng. Tải lại lỗi phải giữ nháp và không tạo guest/bộ thứ hai.
- Tên bộ mới đề xuất tối đa40 ký tự, tên role/quyền giữ schema hiện có; tên phòng/người chơi vẫn20. Danh sách rút gọn tên khi thiếu chỗ, chi tiết xem đủ; không ép mọi tên theo giới hạn tên phòng.
- Account/help nhắc bộ cá nhân gắn với phiên khách; xuất file là bản mang sang máy khác. Không tự xóa bộ trên server khi đăng xuất; cảnh báo cả nháp chưa lưu, xóa cache/nháp cá nhân trên browser khi xác nhận và thu hồi phiên. Không để user tiếp theo đọc lại dữ liệu cá nhân của phiên cũ.

### Nhập file

Chọn file → **Kiểm tra và xem trước** → hiện role/icon/số bản/quyền và lỗi theo từng mục → **Lưu thành bộ mới**. Bước kiểm tra không ghi role/icon vào thư viện. Mặc định không ghi đè bộ trùng tên; có thể đổi tên hoặc tạo bản sao. Muốn cập nhật bộ đang có phải chọn đích, xem diff và xác nhận phiên bản.

### Dùng bộ để mở phòng

- Form Tạo phòng thêm một lựa chọn bộ, hiển thị tên/version và tóm tắt; xem chi tiết trong popup, không kéo form thành trang dài. Bộ mặc định 24 role có số bản0 để quản trò chủ động chọn; không tự phát cả 24.
- Nếu đang có phòng, vẫn dùng Bộ role để soạn; nút tạo thêm phòng vẫn bị chặn như hiện tại. Không tạo một phòng “tạm” để sửa role.
- Tạo phòng + chép bộ được xử lý nguyên tử. Nếu copy/ảnh lỗi, không để lại phòng rỗng khóa tài khoản; retry cùng request ID trả lại đúng kết quả.
- Trong sảnh có **Nạp từ thư viện**, **Nhập file**, **Lưu bộ này**. Nhập từ file đi qua thư viện/xem trước rồi mới áp dụng; không ghi trực tiếp những dòng hợp lệ vào phòng.
- Nạp vào sảnh đã có role cho chọn **Thay toàn bộ** hoặc **Thêm role đã chọn**. Xem trước tên trùng, quota và tổng số bản; không tự gộp/cộng quantity theo tên. Thay toàn bộ cần một confirm có số role bị thay; lỗi/version cũ giữ nguyên bộ hiện tại.
- Chỉ quản trò áp dụng khi phòng `open/closed`. Draft/assigned/playing/finished từ chối ghi ở server, kể cả popup đã mở từ trước. Có thể lưu bộ phòng ra thư viện chỉ từ bộ cấu hình, không lấy assignment, override người chơi hoặc ghi chú kín.

## 4. Mẫu cơ bản và asset song song

[CATALOG.md](CATALOG.md) có24 role: **14 Làng, 6 Sói, 4 Trung lập**, không phải tỷ lệ bắt buộc của một ván. Luật mẫu do dự án viết, quản trò được sửa sau khi sao chép. Mỗi mô tả ghi cách dùng, thời điểm, giới hạn, điều kiện bị động, ví dụ lời nhắn và điều kiện thắng nếu có; không thêm loại kỹ năng/số mục tiêu vào schema.

Art: **5 icon hiện có có thể dùng lại +19 icon riêng mới**; generic/neutral tiếp tục làm fallback. Vẽ theo nhóm 4–6 icon khi tính năng tương ứng đang phát triển, kiểm tra silhouette ở24/32/48/128 px và trên nền xám. Giữ file PNG gốc để sửa, chỉ đưa bản tối ưu vào build; không tải trước toàn bộ bộ art ở trang vào làng.

Bổ sung biểu tượng thao tác Bộ role/Lưu/Nhập/Xuất/Sao chép/Áp dụng bằng hệ SVG hiện có, kèm nhãn. Không thêm hero, mascot lớn hoặc nền trang chủ mới để thực hiện chức năng này. Preview bìa bộ lấy một icon đại diện có sẵn, không bắt người dùng tải thêm ảnh bìa.

Để mỗi role có icon riêng, `icon_key` phải được xác thực qua registry dùng chung thay vì chỉ 8 giá trị hiện tại. Giữ 8 alias và URL cũ; registry chứa key/version/đường dẫn/kích thước/fallback, không suy từ tên role đã đổi. Key mới giữ trong độ dài cột hiện tại hoặc có migration tương thích trước khi dùng; thư viện/phòng/import/export cùng dùng registry; từ chối key lạ, không cho nhập URL tùy ý. Tạo raster sẽ dùng ImageGen khi triển khai art, không lấy hình của game khác làm asset.

## 5. Mô hình lưu và vòng đời

```mermaid
flowchart LR
  A[Mẫu game có version] -->|Sao chép| B[Bộ cá nhân và phiên bản đã lưu]
  F[File JSON hoặc ZIP] -->|Kiểm tra, xem trước, lưu| B
  B -->|Áp dụng một phiên bản| C[Bộ role độc lập trong sảnh]
  C -->|Lưu bản sao cấu hình| B
  C -->|Phát role và khóa| D[Snapshot của ván]
```

| Thành phần đề xuất | Trách nhiệm |
| --- | --- |
| `user_role_sets` | Chủ sở hữu, tên, revision hiện hành, thời gian sửa; phân trang theo owner +updated_at/id |
| `user_role_set_revisions` | Payload cấu hình bất biến, version schema, fingerprint; đề xuất giữ 10 revision gần nhất để tránh tăng vô hạn |
| `user_role_icons` | Ảnh chuẩn hóa, owner, checksum, kích thước; dùng lại ảnh trong cùng owner, không suy quyền từ checksum |
| Registry/bộ mẫu đi kèm ứng dụng | ID ổn định, nội dung và icon có version; chỉ đọc, không phụ thuộc phòng mẫu trong DB |
| `role_sets/role_definitions/role_icons` hiện có | Bản copy của sảnh. ID role/icon mới, không trỏ icon cá nhân làm dữ liệu sống của phòng |
| Snapshot/journal hiện có | Ghi đủ cấu hình đã áp dụng và nguồn/version/fingerprint cần đối chiếu; giữ bằng chứng sau khi bộ nguồn bị sửa/xóa |

Icon cá nhân kiểm owner ở mỗi lần đọc; giai đoạn đầu dùng private/no-store và cache trong bộ nhớ theo danh tính nếu cần, không bê nguyên max-age dài của icon phòng sang thư viện. Xóa cache/revoke object URL khi đổi phiên.

Không cascade từ bộ cá nhân sang phòng. Xóa bộ nguồn, cắt revision cũ, xóa phòng sau 90 ngày hoặc mở ván tiếp theo đều không phá bản còn cần. Ảnh copy thuộc phòng phải sống cùng phòng/snapshot/journal và có quyền đọc như hiện tại. Thay bộ không xóa icon cũ còn trong sự kiện hoặc snapshot chỉ để giải phóng quota; tính cả phần lịch sử còn giữ, tái sử dụng ảnh giống nhau trong cùng scope khi an toàn. Lịch sử cá nhân không tự công bố trong transcript; chỉ cấu hình thực sự đưa vào phòng và thao tác áp dụng được ghi ở phòng. Không lấy thư viện người khác bằng mã mời/room membership.

Bộ cá nhân không theo lịch xóa phòng 90 ngày. Giữ đến khi chủ xóa hoặc có chính sách riêng được chốt/công bố; chưa tự thêm lịch xóa theo thời gian không hoạt động. Dọn icon cá nhân không còn revision/nháp đã lưu nào tham chiếu; upload tạm thất bại có TTL dọn riêng. Backup 7 ngày cần bao phủ bảng/icon mới và quy trình restore. Không hứa có cơ chế khôi phục danh tính mới trong đợt này.

Có version catalog riêng cho bộ trong phòng; mọi CRUD role/số bản/icon/candidate và bulk apply phải cập nhật cùng version, không dùng số sự kiện chat để tạo conflict không liên quan. Chốt thứ tự khóa account/library/room nhất quán cho lưu từ phòng và áp dụng để tránh đảo thứ tự khi chạy đồng thời.

Khi lưu dùng `expected_revision` để chặn ghi đè từ hai tab. Khi tạo/import/apply dùng request ID để chống gửi lặp; parse/giải mã ảnh ngoài transaction/room lock, rồi xác minh lại session, owner, revision, trạng thái phòng và quota ngay trước commit. UI chỉ báo Đã lưu sau commit; mất ACK đối chiếu kết quả trước khi đề nghị gửi lại.

## 6. File nhập/xuất và giới hạn đề xuất

Đây là giá trị khởi đầu để triển khai và đo, không phải giới hạn đã có trong ứng dụng.

| Mục | Đề xuất |
| --- | --- |
| Bộ cá nhân | Tối đa 50 bộ/người;100 loại role/bộ, phân trang 20 bộ/lượt; kiểm tra cả CRUD và bulk để không vượt quota bằng đường khác |
| Role trong phòng | Cùng trần 100 loại sau nâng cấp; không thay trần 30 ghế, quantity mỗi role0–30 hoặc luật phát role |
| Text | Tái sử dụng RoleInput: tên/phe/soi ra/đội 80, mô tả 4000; quantity/phases/DM như hiện tại; tên bộ 40, phần ghi chú bộ tối đa 1000 |
| JSON | UTF-8, tối đa 1 MiB; text +key asset nền có sẵn, không nhúng ảnh base64 |
| ZIP | Tối đa34 MiB tải lên/33 MiB giải nén thực tế/101 entry; một manifest `roles.json` và icon tương đối dưới `assets/` |
| Mỗi ảnh | Giữ PNG/WebP/JPEG tĩnh, ≤1 MiB, ≤512×512, chuẩn hóa lại PNG/xóa metadata bằng pipeline hiện tại |
| Tổng icon | Đề xuất 64 MiB/người;32 MiB/bộ. Bản copy vào phòng vẫn phải đạt quota hiện tại 128 ảnh/32 MiB, gồm cả ảnh đã có |
| Xử lý | Một import đang xử lý/người; giới hạn parse/decode đồng thời theo worker và ngân sách RAM được đo, không giữ kết nối DB khi đọc/giải mã file |

Envelope có `format`, `schema_version`, tên/mô tả bộ, danh sách role, danh mục asset và tùy chọn cách phát (`random/draft`, danh sách candidate key cục bộ). Tùy chọn này chỉ chuẩn bị form phân role, không bắt đầu draft/phát ngẫu nhiên hoặc ấn định số ghế mỗi phe. Nếu không có, giao diện dùng mặc định hiện tại và cho quản trò chọn. Khi copy ánh xạ key sang ID mới; không mang offers/thứ tự lượt/phiếu/assignment từ ván cũ. Mỗi role có key cục bộ để ánh xạ; không nhận ID user/phòng/role/icon nội bộ từ file. Quyền và giá trị mặc định phải được giải thích ở preview; không âm thầm bật quyền chat/request khi trường thiếu. Không nhận JS/Python, HTML thực thi, URL ảnh ngoài hoặc JSON tùy ý thiếu version; không tự biến lời mô tả thành rule engine.

JSON xuất dùng builtin icon khi phù hợp. Nếu bộ có icon riêng, mặc định Xuất ZIP để mang đủ ảnh; chỉ xuất JSON giản lược khi người dùng chấp nhận preview icon fallback. Không mang UUID ảnh cá nhân sang máy khác rồi hiển thị ảnh hỏng. Với key/version builtin không còn hỗ trợ, cho xem lỗi/fallback trước khi ghi, không tự đổi icon hoặc quyền.

Trần body/timeout ở API và reverse proxy được cấu hình riêng cho upload/import; không nâng trần toàn bộ request chat/vote để nhận ZIP.

ZIP phải kiểm tra cả size khai báo và byte thực đọc, số file, trùng tên và đường dẫn; không extract tùy ý vào filesystem. Từ chối đường dẫn tuyệt đối/`..`, symlink, archive lồng nhau, file mã hóa, ảnh giả/animation và nội dung không thuộc manifest. Trùng key hoặc tên role sau trim/NFC trong một bộ là lỗi; không tự đoán bản nào cần giữ. Import không thành công phải rollback cả role/icon/quota.

Preview trả lỗi có chỉ mục role/tên trường/tên ảnh, phần hợp lệ vẫn chỉ là preview, không ghi một phần. Payload commit được kiểm tra lại ở server; không tin diff/validated flag do client gửi. Giữ lỗi nhập file riêng với phiên hết hạn/quyền bị thu hồi/quota/version xung đột.

## 7. Luồng API và tổ chức mã dự kiến

| Nhóm | Hành vi |
| --- | --- |
| Bộ mẫu game | Đọc metadata/catalog có version; public chỉ chứa nội dung mẫu được công bố, cache theo version |
| Thư viện của tôi | List metadata/cursor, đọc một bộ/revision; tạo/sửa/sao chép/xóa theo owner; upload icon cá nhân |
| Import/export | Validate trước; commit bộ mới hoặc revision của đích đã chọn; export JSON/ZIP theo quyền. Không ghi vào phòng ở endpoint validate |
| Tạo phòng từ bộ | Mở rộng lệnh tạo phòng nhận source +revision +request ID, tạo phòng/copy/journal trong cùng transaction |
| Áp dụng vào sảnh | Host-only command có expected catalog version, lựa chọn replace/add và role được chọn; đồng bộ invalidation catalog/draft/header đúng đối tượng |
| Lưu từ phòng | Sao chép định nghĩa cấu hình +icon được phép đọc thành bộ cá nhân; loại assignment/state/note/DM/event khỏi serializer |

Tên route cụ thể chốt ở RLA.1; không dùng endpoint room cho dữ liệu chưa có room. Tùy chọn phát cần được lưu theo version bộ; sảnh giữ phần cấu hình đã áp dụng thay vì để nháp session cũ ghi đè ngầm. Khi nạp bộ khác, cập nhật cả candidate selection theo ID mới. Frontend tách `RoleEditorForm` và adapter storage/context icon; giữ modal/draft/quyền hiện tại. Home library dùng HTTP khi mở trang/picker, không thêm WebSocket hoặc polling của mọi phòng. Trang list không tải đầy đủ payload/icon của50 bộ, không N+1 GET từng role; lazy-load ảnh, phân trang/cursor và index owner phù hợp.

Migration chỉ thêm cấu trúc cần thiết; bộ phòng và icon cũ giữ nguyên. Registry/schema mới cần rollout API trước hoặc cùng frontend, cùng feature capability để tránh app mới gửi request bulk tới API cũ. Rollback UI/tắt tính năng không xóa bộ/asset đã lưu; không downgrade phá dữ liệu khi đã có bộ mới. Export/restore thử trước phát hành.

## 8. Kế hoạch theo bước và cổng kiểm tra

Checklist đầy đủ để tick nằm ở phần RLA của `CHECKLIST.md` trong workspace.

| Bước | Đầu ra | Art làm cùng lúc | Cổng |
| --- | --- | --- | --- |
| RLA.1 · Chốt UX/contract | Wireframe home/library/editor/import/picker, schema file/quota và phương án dữ liệu/ACL | Bảng silhouette/registry24 role | Chưa ghi tính năng vào app |
| RLA.2 · Bộ mẫu và registry | Nội dung24 role, validator chung, key/version asset và tương thích8 alias | Dùng lại5 icon, vẽ 6 icon ưu tiên | KT1 sau 1–2 |
| RLA.3 · Lưu cá nhân | Migration, CRUD/revision/owner/quota/icon, backup và cleanup | Nhóm6 icon tiếp theo | Chưa dùng vào ván khi phần copy chưa có |
| RLA.4 · Soạn ở trang chủ | Mẫu/Bộ của tôi, tìm/lọc, editor/modal, nháp/lỗi/2tab/session | Preview/fallback và SVG thao tác | KT2 sau 3–4 |
| RLA.5 · Nhập/xuất | JSON/ZIP preview/validation/commit nguyên tử/export portable | Kiểm định icon tự tải và thumbnail | Không nhận file thực thi |
| RLA.6 · Dùng vào phòng | Tạo+copy nguyên tử; nạp replace/add; lưu từ sảnh, snapshot/provenance | Nhóm7 icon còn lại | KT3 sau 5–6 |
| RLA.7 · Hoàn thiện art/UX | Đủ24 icon riêng, danh mục/tài nguyên chuẩn, a11y/caching/fallback | Chốt19 mới và kiểm tra toàn bộ 24 | Không coi placeholder là asset đã xong |
| RLA.8 · Nghiệm thu/phát hành | UI mới hoàn chỉnh, hồi quy, migration/restore/rollout, tài liệu | Ảnh thực của thư viện/phòng hai cỡ màn | KT4; đóng RLA khi tất cả dòng con đạt |

**KT1:** schema/luật/quyền đúng cho ngày/đêm/bị động; catalog 24 đúng version, alias/icon cũ còn đọc; mô tả không thành ràng buộc tự động.

**KT2:** tài khoản mới chưa có phòng lưu được bộ; reload/cùng browser còn đúng owner, hai tab xung đột rõ, offline giữ nháp, logout cảnh báo đúng; người khác/room member không đọc sửa icon/bộ cá nhân. Phòng cũ không bị động tới.

**KT3:** file hợp lệ/lỗi/trùng/quá hạn mức; JSON/ZIP roundtrip đủ luật/quyền/icon/số bản; mất ACK không nhân bản; replace/add/lock race rollback đúng. Sửa/xóa thư viện không đổi phòng hay snapshot; ngẫu nhiên và draft cuối kho1–2 vẫn đúng.

**KT4:** chơi ván từ bộ chuẩn bị ở home tới transcript, ba ván chung sảnh; chủ bộ không phải host và phòng khác không lộ thư viện; 1440/1024/390/320, tìm/lọc/keyboard/footer/tên dài/icon lỗi. Backup/restore/dọn90 ngày không phá mẫu cá nhân; thư viện lớn và vài import đồng thời không làm tăng kết nối/query vô hạn hoặc chặn chat. Chạy lại phần G.1/G.3/G.4 liên quan; thiết bị thật G.2 và phép đo500/G.5/SQL.7 vẫn là cổng riêng.

Tiêu chí hoàn thành là người dùng mới chuẩn bị bộ trước phòng, mang sang phòng qua một bản copy đúng quyền, lưu/xuất/nhập lại đủ dữ liệu và chơi ván thật với asset hoàn chỉnh. Việc kế hoạch/wireframe được viết không tự tick chức năng đã triển khai.
