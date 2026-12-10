# Thiết kế lại trang chủ Ma Sói

Tài liệu này giữ đặc tả của kế hoạch và wireframe đã duyệt. Thiết kế đã được đưa vào ứng dụng trong đợt UXR/UXH; [báo cáo triển khai](../ux-remediation/README.md) và [ma trận HOME.A1–A10](../ux-remediation/completion.md) ghi bằng chứng kiểm tra app riêng. Đọc cùng [wireframe](wireframes.html) và [cách xem/kiểm chứng](README.md).

## 1. Mục tiêu thiết kế

Trang chủ là nơi quay lại phòng, vào bằng mã, tạo phòng và tìm ván cũ. Nó dùng cùng ngôn ngữ giao diện với Chat / Role / Quản lý trong phòng: nền xám, thanh bên, hàng thông tin gọn và một hành động chính rõ ràng.

Những vấn đề cần giải quyết từ [lượt đánh giá thực tế](../ux-review-20261210/README.md):

| Hiện tại | Quyết định mới |
| --- | --- |
| Hero chiếm gần nửa màn, câu chữ quảng bá lặp lại, trạng thái API ở vị trí nổi bật | Header 52 px, tên Ma Sói và icon nhỏ; chỉ thông báo lỗi khi ảnh hưởng tác vụ |
| Màu vàng/nền xanh và kiểu thẻ khác rõ nền xám trong phòng | Tái sử dụng palette, font, focus và nút của khung phòng |
| Nút mở lại phòng ở y≈1.241 px desktop / 1.693 px mobile | Phòng đang hoạt động đứng đầu nội dung; Tiếp tục thấy ngay không cần cuộn |
| Hai form lớn luôn mở, kể cả khi đang bị khóa | Vào bằng mã/Tạo phòng mở theo tác vụ; có phòng hoạt động thì chỉ rõ đường tiếp tục |
| Chào/danh tính là một khối lớn trong trang | Phiên khách nằm ở cuối thanh bên; trên mobile tên người dùng luôn có ở header |
| Lịch sử lẫn với các ván hiện tại | Một dòng mỗi sảnh; mở danh sách ván cũ trong popup |

Không có số người online giả, KPI trang trí, testimonial, khối giới thiệu tính năng, chữ khổng lồ, nền gradient hay ảnh hero. Pixel art chỉ làm dấu nhận diện nhỏ; giữ các asset đang có.

## 2. Bố cục

### Desktop từ 760 px

```text
┌───────────────────────────┬─────────────────────────────────────────────┐
│ [icon nhỏ] Ma Sói          │ Trang chủ                            [?]    │ 52 px
├───────────────────────────┼─────────────────────────────────────────────┤
│ Phòng của tôi             │ Phòng của tôi                              │
│ Lịch sử                   │                                             │
│                           │ Phòng hiện tại                              │
│                           │ Phòng của Linh       Đêm 2                  │
│                           │ Ván 3 · Bạn là quản trò                     │
│                           │ [Tiếp tục →]  Lịch sử sảnh · Xem mã         │
│                           │                                             │
│                           │ Các phòng đã chơi khác                      │
│                           │ Tối thứ sáu          [Xem lịch sử]          │
│                           │ Nhóm bạn đại học     [Xem lịch sử]          │
│ Hướng dẫn                 │                                             │
│ [M] Mai · Phiên khách  …   │ Nội dung cuộn riêng                         │
└───────────────────────────┴─────────────────────────────────────────────┘
       232 px                          linh hoạt
```

Nội dung có bề rộng đọc tối đa khoảng 980 px. Không có cột thành viên giả ở trang chủ. Không hiện Chat / Role / Quản lý trước khi chọn phòng; ba tab đó vẫn thuộc màn trong phòng. Sidebar của trang chủ và khung trong phòng dùng cùng tokens.

### Mobile dưới 760 px

- Header: Ma Sói, tên người dùng/nút tài khoản; tránh nút chỉ có hình mặt trăng không rõ chức năng.
- Hai mục Phòng của tôi / Lịch sử thành hàng điều hướng ngay dưới header; không bắt mở hamburger cho hai tác vụ này.
- Một cột nội dung. Tiếp tục chiếm cả hàng trong khối phòng hiện tại; tên dài xuống dòng thay vì đẩy nút ra ngoài.
- Tạo/vào phòng và lịch sử mở dialog gần toàn chiều rộng; phần nội dung cuộn, footer hành động còn nhìn thấy.
- Chỉ danh sách dài, phần điều khoản người dùng chủ động mở và nội dung dialog mới cần cuộn. Không cố ép hàng chục phòng vào một màn hình.
- Đích thử: 1440×900, 1024×768, 390×844 và 320×740; nút chạm chính cao tối thiểu 44 px trên mobile.

## 3. Trạng thái và ưu tiên nội dung

| Trạng thái | Nội dung đầu trang | Hành động chính | Hành động phụ |
| --- | --- | --- | --- |
| Khách mới | Form gọn: tên + mã phòng + đồng ý quy định | Vào phòng | Tạo phòng; giải thích phiên khách |
| Có phiên, chưa có phòng | Một lời hướng dẫn ngắn | Vào bằng mã | Tạo phòng |
| Có phòng đang chơi/đang chuẩn bị | Tên phòng, vai trò host/player, trạng thái, ván | Tiếp tục | Lịch sử sảnh, xem mã |
| Phòng tạm dừng | Tên phòng + trạng thái Tạm dừng bằng chữ | Tiếp tục | Vào phòng để xem lý do/điều hành |
| Chỉ có ván đã kết thúc | Tạo/vào phòng ở trên; các sảnh cũ ngay dưới | Vào bằng mã | Tạo phòng, xem lịch sử |
| Lịch sử dài | Tìm theo tên, một hàng/sảnh | Xem lịch sử | Chọn ván để mở nhật ký |
| Đang khôi phục phiên/phòng | Skeleton hàng và trạng thái đang tải | Chờ xác định phiên | Chưa mở form tạo/vào, chưa kết luận danh sách rỗng |
| Lỗi tải dữ liệu | Lỗi tiếng Việt + Thử lại tại chỗ | Thử lại | Giữ snapshot đã tải đúng tài khoản nếu có, ghi rõ chưa xác nhận |
| Phiên hết hạn | Giải thích phiên cũ hết hạn, không giả vờ dữ liệu bị xóa | Tạo phiên mới theo tác vụ | Cảnh báo nhập lại tên không khôi phục danh tính |

Các trạng thái phòng `open`, `closed`, `drafting`, `assigned`, `playing`, `finished`, `cancelled` phải được phân loại đúng. Phòng đang chuẩn bị cũng là phòng hoạt động để chặn vào/tạo phòng thứ hai. Không tự vào phòng khi tải trang nếu người dùng đã chủ động về home để đọc lịch sử.

## 4. Luồng người dùng

### 4.1 Khách mới có mã mời

1. Nhập tên, dán mã, xác nhận quy định công bố sau trận.
2. Submit một lần. UI nói đang vào phòng, khóa submit lặp.
3. Nếu chưa có phiên: tạo phiên khách rồi dùng phiên đó để tham gia. Nếu đã có phiên thì chỉ tham gia.
4. Thành công: tải quyền/phòng thật, vào đúng phòng và màn phù hợp. Không tạo một màn chào trung gian.
5. Nếu tạo phiên thành công nhưng vào phòng bị từ chối: giữ danh tính vừa tạo và toàn bộ dữ liệu form; thử lại mã không tạo thêm phiên khách.

Giữ giới hạn tên hiện tại 80 ký tự. Mã hiện phát có 12 ký tự nhưng UI hiện chấp nhận 8–16: không âm thầm siết còn đúng 12 và làm mất tương thích mã cũ. Chuẩn hóa đầu/cuối và chữ hoa theo backend; không tự sửa ký tự bên trong thành mã khác.

### 4.2 Quản trò tạo phòng

1. Tạo phòng mở dialog tên phòng và số ghế; người chưa có phiên nhập thêm tên hiển thị.
2. Giới hạn giữ nguyên: tên phòng tối đa 120 ký tự; hiện gợi ý giới hạn và bộ đếm `0/120` cạnh nhãn, cập nhật khi nhập. Tên phải có nội dung sau khi bỏ khoảng trắng đầu/cuối. 2–30 ghế; quản trò không chiếm ghế. Mặc định số ghế giữ 12 như hiện tại.
3. Nhắc quy định công bố sau trận trong phần có thể mở xem. Không tự thêm yêu cầu dữ liệu mới vào API tạo phòng.
4. Tạo thành công vào sảnh của phòng đó; chuẩn bị role và mở/đóng đăng ký tiếp tục làm trong phòng.

Tên phòng là tên quản trò đặt, không dùng “Làng Sương Mù” làm tên chung cho mọi phòng. Home, header phòng, menu và cài đặt lấy cùng `room.name`; tên dài rút gọn bằng dấu ba chấm trên header, menu hiển thị đầy đủ và xuống dòng. Mobile vẫn hiện tên phòng ở hàng trên ba tab. Không cắt tên lưu trữ theo độ rộng giao diện.

### 4.3 Người quay lại

1. Phục hồi danh tính và đọc danh sách phòng.
2. Có một phòng hoạt động: đặt ở đầu, Tiếp tục trong vùng nhìn đầu tiên; không mở hai form chắc chắn bị chặn.
3. Tiếp tục dùng trạng thái từ server: đang draft mở đúng luồng, đang chơi vào phòng hiện hành; không suy trạng thái từ URL hoặc cache cũ.
4. Khi cached room không còn quyền/kick/đã đóng: giải thích đúng, đọc lại phòng được phép; không tự chuyển sang một ván không liên quan.

### 4.4 Xem lịch sử

1. Dùng `groupRoomSeries` để gom; không thêm một thẻ ngang cho từng ván.
2. Trang home chỉ hiện vài phòng gần đây; Lịch sử có tìm tên không dấu và danh sách cuộn.
3. Xem lịch sử mở dialog các ván đã kết thúc của sảnh đó, mới nhất trước.
4. Chọn ván: mở nhật ký đúng `room_id` có quyền. Quay lại giữ truy vấn và vị trí đọc.
5. Nếu đã rời sảnh mới nhưng còn quyền ván cũ, vẫn tìm được ván cũ; không giả định quyền ván mới bằng quyền ván cũ.

### 4.5 Tài khoản và đăng xuất

Danh tính xuất hiện ổn định ở thanh bên/header, có giải thích Phiên khách. Đăng xuất mở một xác nhận có hậu quả cụ thể, mặc định focus Giữ phiên. Nếu còn tham gia, nhắc ghế/quyền host vẫn gắn với danh tính cũ. MVP thực hiện phương án UXR-01b giải thích rõ cách giữ phiên và giới hạn không lấy lại được sau mất cookie/đăng xuất. Đây **chưa phải cơ chế khôi phục tài khoản**; không thêm nút Khôi phục nếu backend chưa có hành vi thật.

## 5. Form, lỗi và trạng thái gửi

| Tình huống | Phản hồi trong giao diện | Dữ liệu cần giữ |
| --- | --- | --- |
| Thiếu tên/mã/đồng ý | Lỗi ngay trường, focus trường đầu tiên; không chỉ khóa nút im lặng | Toàn bộ phần đã nhập |
| Mã không tồn tại | “Không tìm thấy phòng với mã này…” ở cùng form | Tên, mã, đồng ý và phiên đã tạo nếu có |
| Đóng đăng ký/hết ghế | Nói đúng lý do, đề nghị hỏi quản trò | Như trên |
| Đã tham gia phòng khác / 409 | Lấy lại danh sách, hiện phòng hiện tại và Tiếp tục | Giữ mã người dùng định vào nếu cần quay lại; không tự rời phòng |
| 401 / phiên hết hạn | Tách với lỗi mạng, không hứa lấy lại bằng tên | Dữ liệu form không chứa thông tin kín; không trộn cache danh tính khác |
| 403 / mất quyền | Giải thích quyền thay đổi, bỏ đích không còn truy cập | Danh sách phòng còn được phép |
| 429 | Nói quá nhiều lần thử, dùng thời gian chờ nếu server trả | Form giữ nguyên; không hiển thị giây đoán |
| Lỗi mạng/5xx | Tiếng Việt, Thử lại tại chỗ; không in `Failed to fetch` | Form và ngữ cảnh đọc đã có quyền |
| Mất ACK sau POST | Đọc lại danh tính/phòng để đối chiếu trước khi đề nghị gửi tiếp | Không tự phát lại POST tạo phòng/tạo phiên |

Không dựa riêng vào nút disabled để bảo vệ một phòng/tài khoản. Backend vẫn kiểm tra quyền và khóa theo tài khoản. API tạo/join hiện tại không được giả định có idempotency mới; nếu muốn bổ sung phải có kế hoạch riêng.

Đóng dialog giữ nội dung trong lần mở trang hiện tại; tên nút là Đóng để tránh ngụ ý đã xóa nháp. Trong lúc gửi phải có giới hạn thời gian và đường phục hồi, không khóa vô hạn. Không đóng/submit hai lần tạo hai phòng. Không tự vào phòng vì đổi lựa chọn ở danh sách lịch sử; phải bấm đúng hành động.

## 6. Thành phần và dữ liệu triển khai

### Những gì dùng lại

- `App.tsx`: orchestration danh tính, tạo/join, loadRooms, selectRoom, leaveAccount và state điều hướng; thay phần render home bằng component riêng.
- `roomSeries.ts`: `groupRoomSeries`, `latestAccessibleSuccessor`, quyền chọn ván theo danh sách đã được trả.
- `RoomSummary`: tên/mã, trạng thái, pha/vòng, paused, host/player, ended_at, next_room_id và seat_limit đã có. Không dùng role thật/phe/ghi chú kín trong home.
- `/api/auth/me`, `/api/auth/guest`, `/api/auth/logout`, `/api/rooms/mine`, `/api/rooms`, `/api/rooms/join` và GET phòng theo quyền hiện tại.
- Design tokens của `room.css`: workspace `#313338`, sidebar `#2b2d31`, surface `#383a40`, text `#f2f3f5`, muted `#b5bac1`, line `#41434a`, primary `#5865f2`.

### Cách tách vừa đủ

```text
App
└─ HomeLayout                 khung / điều hướng / tên phiên
   ├─ HomeGuestEntry          form khách mới theo tác vụ
   ├─ HomeRoomList            phòng hiện tại + các sảnh cũ
   └─ HomeDialogs             join / create / chọn ván / tài khoản
```

Tên file là đề xuất; tránh tách nhiều component chỉ chứa một dòng chữ. Dùng một landmark main, một dialog tại một thời điểm và cùng trạng thái form cho bản inline/modal.

Không thêm N+1 GET chi tiết từng phòng để lấy số người online hoặc số ghế đang có người: `RoomSummary` chưa có `member_count`. Wireframe dùng Tối đa N người từ `seat_limit`. Nếu cần số người thực, phải thiết kế dữ liệu tổng hợp riêng; không giả số đếm.

Phần style home cần namespace/tokens để tránh màu vàng và selector `.shell` cũ làm lệch theme, đồng thời không đổi CSS của các màn Chat/Role/Quản lý ngoài ý định. Một root home toàn viewport tương tự room; chỉ vùng danh sách/dialog cuộn. Không thêm framework, bộ font, icon CDN hoặc dịch vụ ngoài. Phần nối sang phòng cần đồng bộ tên ở header/menu/cài đặt và giữ tên trên mobile; không thay nội dung Chat/Role/Quản lý để thực hiện việc này.

## 7. Kế hoạch thực hiện theo cổng kiểm tra

| Bước lớn | Việc giao được | Phụ thuộc | Hoàn thành khi |
| --- | --- | --- | --- |
| H1. Đặc tả và wireframe | Bộ màn, tương tác, states, tiêu chí ở tài liệu này | Đánh giá UXR | Prototype chạy local, có ảnh desktop/mobile và kết quả kiểm tra; đây là đầu ra của yêu cầu hiện tại |
| H2. Duyệt hướng thiết kế | Rà từng trạng thái, câu chữ phiên khách/đồng ý, vị trí hành động | H1 | Phản hồi được ghi; chốt bố cục trước khi thay app |
| H3. Khung và theme | Tách home, dùng tokens của room, bỏ hero/identity card cũ | H2 | Chưa đổi nghiệp vụ; khung không tràn/ảnh hưởng in-room; chạy H-KT1 |
| H4. Luồng và danh sách | Guest kết hợp, join/create modal, active room, history, lỗi | H3 | Quyền/phiên/nháp và một phòng hoạt động đúng; chạy H-KT2 |
| H5. Responsive và a11y | Focus, lỗi theo trường, keyboard, tên dài, vùng cuộn, mạng yếu | H4 | Qua 1440/1024/390/320 và thử bàn phím ảo thật nếu có; chạy H-KT3 |
| H6. Hồi quy và hoàn tất | Một ván UI thật + ba ván cùng sảnh, snapshot, tài liệu | H5 | Các tiêu chí dưới đây đạt; chỉ lúc này tick sửa UXR-04 và home đã triển khai |

### H-KT1 · Sau khi đổi khung/theme

- So trang chủ và phòng thật: màu/font/focus/nút/scroll nhất quán.
- Tiếp tục nằm trong viewport đầu ở desktop/mobile, kể cả tên phòng dài và paused.
- Đang tải không chớp form tạo phòng hoặc trạng thái chưa có phòng.
- Chuyển home ↔ room không nhân socket/polling và không đổi khả năng cuộn của Chat.

### H-KT2 · Sau khi làm form/dữ liệu

- Khách mới vào phòng/tạo phòng; guest tạo xong nhưng join lỗi vẫn dùng cùng phiên khi thử mã khác.
- Mã 8–16, consent, số ghế 2–30, lỗi API, gửi trùng, mất ACK và mạng chậm.
- Có phòng hoạt động chặn tạo/join thứ hai cả qua URL/cached UI; chỉ có phòng đã kết thúc vẫn tạo được.
- Ba ván cùng sảnh chỉ một hàng; người đã rời vẫn xem được đúng lịch sử có quyền; không mở ván tiếp theo trái quyền.
- Đăng xuất có cảnh báo, hủy không mất phiên; không suy từ cảnh báo rằng đã có account recovery.

### H-KT3 · Trước hoàn thành

- Tab/Shift+Tab/Enter/Escape; focus mở/đóng dialog; tên trường, aria lỗi, đọc bằng screen reader nếu có.
- 1440/1024/390/320, tên dài, nhiều sảnh, mã dán, 200% zoom, keyboard ảo và reduced motion.
- Offline/online, hết phiên, kick từ phòng, lỗi tải danh sách và Back/Forward giữ ngữ cảnh.
- Vào ván, role, chat đội/DM, vote, thông báo, kết thúc và mở ván mới không hồi quy.

## 8. Nghiệm thu sản phẩm

| Mã | Điều kiện |
| --- | --- |
| HOME.A1 | Người quay lại thấy tên phòng/trạng thái/Tiếp tục không cuộn ở các viewport mục tiêu |
| HOME.A2 | Không có hero marketing, API health badge hoặc form bị khóa chiếm ưu tiên hơn phòng hiện tại |
| HOME.A3 | Màu, chữ, focus và nút dùng tokens chung với khung phòng |
| HOME.A4 | Guest tạo/join được, đồng ý rõ phạm vi, lỗi tại trường, nháp không mất khi gửi lỗi/đóng form |
| HOME.A5 | Không tạo/vào hai phòng hoạt động, không tự rời phòng để xử lý xung đột |
| HOME.A6 | Gom sảnh đúng; mở nhật ký đúng ván và quyền, giữ truy vấn khi quay lại |
| HOME.A7 | Lỗi mạng khác hết phiên; tải lỗi khác danh sách rỗng; không giả nhận trạng thái mới từ cache |
| HOME.A8 | Không gọi N+1 lấy số người, không thêm polling nền khi home đã bị tháo khỏi cây UI |
| HOME.A9 | Thử luồng ứng dụng thật và hồi quy qua các cổng; prototype xanh không tự tick implementation hoặc G.2/G.5 |
| HOME.A10 | Tên quản trò đặt được giữ nhất quán từ home vào phòng/menu/cài đặt; giới hạn 120 và bộ đếm rõ; header rút gọn nhưng menu xem đủ tên, kể cả mobile |

Triển khai theo commit riêng: khung → form/danh sách → sửa responsive → nghiệm thu. Chụp ảnh trước/sau ở cùng viewport. Nếu lỗi, hoàn nguyên phần render/style home; không cần migration hoặc rollback dữ liệu. Chưa có nhu cầu thêm feature flag hoặc hạ tầng mới chỉ cho thay đổi này.

## 9. Cách dùng wireframe

Thanh Bản nháp là công cụ review, không phải UI sản phẩm. Chọn tình huống và kết quả gửi giả lập để thử thành công/lỗi. Form hợp lệ và Tiếp tục/Xem nhật ký liên kết sang wireframe phòng UX1 đang có, theo vai/trạng thái minh họa. Tên/mã phòng được truyền sang bản UX1 để giữ ngữ cảnh; tên vừa tạo cũng được dùng trong header/menu/cài đặt. Mở UX1 trực tiếp không có tham số dùng “Phòng mẫu”. Không gọi API thật; trạng thái chi tiết ở bản phòng UX1 là dữ liệu mẫu, không phải cùng một DB với trang chủ.

Wireframe có một cảnh báo logout thực tế và không có nút khôi phục giả. Clipboard có phương án chọn mã thủ công nếu trình duyệt chặn. Font/ảnh đều local. Những dòng đã xong/chưa làm và các cổng kiểm tra cũng được đưa vào phần UXH trong checklist nội bộ.

## 10. Phản hồi đã tiếp nhận

Chủ dự án đánh giá bố cục nhìn chung ổn, yêu cầu dùng tên phòng thực tế thay tên minh họa “Làng Sương Mù” và có giới hạn tên. Bản nháp và app đã cập nhật luồng tên phòng, bộ đếm và giới hạn 120 hiện có. Header/menu/cài đặt/tên dài được kiểm tra riêng qua UI thật ở bốn viewport trong [đợt UXR/UXH](../ux-remediation/README.md).
