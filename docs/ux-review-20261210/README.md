# Đánh giá UX bằng trải nghiệm ứng dụng · 10/12/2026

Đây là biên bản trước sửa, giữ nguyên quan sát và ảnh ban đầu. Hiện trạng khắc phục và các lượt kiểm tra mới nằm trong [báo cáo UXR/UXH ngày 11/12](../ux-remediation/README.md).

Đã chơi thử bằng Chromium thật qua **ba ván liên tiếp trong cùng sảnh**, với quản trò, bốn người chơi và một tài khoản ngoài phòng. Tài khoản ngoài phòng được dùng thêm để tạo/đóng phòng phụ, thử tạo/sửa/xóa role. Các phát hiện dưới đây đến từ thao tác trên giao diện, không phải suy luận từ unit test hoặc gọi hàm xử lý của ứng dụng.

Có **12 phát hiện cần xử lý: 3 P1, 8 P2 và 1 P3**. Ưu tiên trước tiên là bảo vệ danh tính phiên khách, cập nhật trạng thái trước trận và tránh chọn nhầm người khi xử lý yêu cầu. Kế hoạch sửa và các đợt kiểm tra lại nằm trong `CHECKLIST.md` tại workspace; các mục sửa chưa được đánh dấu hoàn thành.

## Cách thử và giới hạn

- Chromium 120.0.6099.28, điều khiển bằng Playwright: bấm nút/menu, nhập form, chọn role, tải file từ máy, gửi chat, chốt vote và tải file xuất từ UI. Tạo tài khoản, phòng, role và kết quả qua giao diện; không seed nghiệp vụ bằng SQL, gọi API trực tiếp hay gọi hàm ứng dụng để thay cho trải nghiệm.
- PostgreSQL thử riêng tại cổng 55432, API 8027, Vite 4177. Phần đầu chạy chế độ PostgreSQL không Redis/worker; phần sau chạy Redis riêng 56379 và outbox worker. Migration chỉ dùng để dựng DB thử. Các cấu hình được phân biệt trong phát hiện liên quan realtime.
- Desktop 1440 × 900, Chat ở 1024 × 768, viewport điện thoại 390 × 844 và 320 × 740. Đây là viewport giả lập, chưa phải thiết bị thật hoặc thử bàn phím ảo trên iOS/Android.
- Giả lập mất mạng một phiên người chơi, gửi tin khi offline rồi bật mạng lại. Trường hợp thử ổn định đã tự hồi trong cửa sổ 12 giây và giữ nháp.
- Đây là đánh giá sử dụng các nhóm tính năng đang có, không chứng minh mọi tổ hợp phân quyền, tải 30 người/phòng, tải 500 người hoặc khả năng tiếp cận bằng screen reader. G.2, G.5 và nghiệm thu SQL.7 giữ nguyên trạng thái còn mở.

Các timeout do chọn tên điều khiển hoặc thao tác trước khi popup tải xong đã được kiểm tra lại; chúng không được tính thành lỗi sản phẩm. Log ghi nhận không có `pageerror` chưa xử lý trong sáu phiên của lượt thử có lưu phiên.

## Những phần đang hoạt động tốt

Khung Chat / Role / Quản lý giúp tách đúng nhóm công việc. Chat có dòng gọn, gom tác giả, emoji, reaction và vùng cuộn riêng; ở 320 px, chuỗi dài không làm trang tràn ngang. Khi đọc lịch sử, tin mới không kéo người đọc về cuối và có nút đến tin mới. Drawer người chơi, footer cố định của modal role và phần giữ nháp đều hữu ích.

Đã thử chat đội hai chiều, đổi đội vẫn xem được lịch sử cũ nhưng không nhận tin mới của đội cũ; DM/yêu cầu/phản hồi thống nhất; public vote hiện từng phiếu, secret vote không hiện lựa chọn của người khác. Hẹn thông báo chết trong đêm chỉ công bố khi chuyển sáng; giữ kín/bỏ qua không đổi danh sách công khai. Lỗi form kick trắng/tràn trước đây không tái hiện ở viewport 320 px. Ô mô tả role giữ **180 px** khi chuyển bị động sang chủ động.

## P1 · Danh tính, đồng bộ trạng thái và ngăn thao tác nhầm

### UXR-01 · Đăng xuất phiên khách có thể làm mất đường quay lại ghế và lịch sử

**Quan sát:** Nam đang tham gia ván 3, về trang vào làng và bấm Đăng xuất. UI trở về form tên ngay, không có bước cảnh báo mất danh tính. Nhập lại đúng `Nam UX` tạo phiên mới; danh sách phòng/lịch sử trước đó không xuất hiện. Tên hiển thị không phải thông tin đăng nhập để khôi phục tài khoản.

**Tác động:** người dùng có thể tưởng đăng nhập lại bằng tên sẽ trở về ghế cũ. Với quản trò, rủi ro tương tự có thể ảnh hưởng quyền điều hành; tình huống quản trò đăng xuất chưa được thực hiện trong lượt này. Không kết luận dữ liệu DB bị xóa: điều đã quan sát là mất đường truy cập từ phiên mới.

**Đề xuất:** giải thích rõ phiên khách ngay từ đầu. Khi đăng xuất, cảnh báo cụ thể về ghế/lịch sử và cung cấp đường hủy; ưu tiên xử lý trường hợp còn trong ván. Chốt một phương án lấy lại danh tính hoặc chỉ dẫn duy trì phiên trước pilot; không coi nhập lại tên là khôi phục.

**Kiểm tra lại:** người chơi và quản trò trong ván đều hiểu hậu quả trước khi xác nhận; hủy không thu hồi phiên. Người dùng có đường quay lại danh tính đã được sản phẩm cam kết, hoặc được cảnh báo rõ giới hạn hiện tại.

Ảnh: [trước đăng xuất](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/155-guest-before-logout-active.png"), [sau đăng xuất](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/156-guest-after-logout.png"), [nhập lại cùng tên](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/157-same-name-new-guest.png").

### UXR-02 · Trạng thái trước trận chưa cập nhật nhất quán

**Quan sát:** ở cấu hình **không Redis/worker**, quản trò đã bắt đầu draft nhưng các người chơi đang mở Role của tôi vẫn thấy Sảnh chờ và “Bạn chưa được phát role”; reload mới hiện lượt chọn. Ở cấu hình **có Redis/worker**, thử lại draft và đợi 12 giây thì UI cập nhật được. Tuy nhiên, khi phát ngẫu nhiên ở cấu hình này, thẻ role đã có trong khi nhãn vẫn ghi Sảnh chờ sau hơn 10 giây.

**Tác động:** người chơi có thể không biết đến lượt và cả phòng phải chờ, trong khi nhãn Trực tiếp vẫn xuất hiện. Header, nội dung và quyền thao tác kể hai trạng thái khác nhau.

**Đề xuất:** thống nhất trạng thái phòng cho header, Role của tôi và draft. Có cơ chế lấy lại trạng thái khi chỉ dùng PostgreSQL; trong lúc chưa biết trạng thái phải nói rõ đang đồng bộ và có nút thử lại tại chỗ. Không dùng reload toàn trang làm quy trình chơi thông thường.

**Kiểm tra lại:** đặt người chơi ở Chat, Role và Quản lý trước khi phát; thử cả random/draft, Redis/worker hoạt động và chế độ PostgreSQL được hỗ trợ. Tất cả thấy đúng trạng thái/lượt mà không reload; header khớp nội dung. Không suy từ lần draft Redis đạt rằng lỗi đã được sửa.

Ảnh: [host đã draft](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/29-draft-running-host.png"), [player còn sảnh](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/31-draft-stale-player.png"), [sau reload](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/32-draft-after-reload.png"), [random với Redis còn nhãn sảnh](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/133-random-role-header-after-10s.png"). Đối chứng đạt: [draft Redis sau 12 giây](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/136-draft-redis-player-updated.png"), [ghi nhận](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/draft-realtime.json").

### UXR-03 · Yêu cầu nhắm Nam nhưng nút thao tác mặc định mở Mai

**Quan sát:** Mai gửi “Tôi muốn soi Nam UX trong Đêm 1”. Trong popup xử lý, Người cần thao tác mặc định chọn Mai, người gửi. Bấm Mở người chơi thực tế mở drawer Mai với các nút Giết/Hồi sinh. Phần hướng dẫn lại nói không mặc định coi người gửi là mục tiêu.

**Tác động:** khi quản trò xử lý nhiều yêu cầu, giá trị mặc định hợp lệ nhưng sai ý định dễ dẫn tới thao tác nhầm người. Lượt thử chỉ mở drawer, không thực hiện tác động sai.

**Đề xuất:** để trống lựa chọn với nhãn “Chọn người cần thao tác”, yêu cầu chọn rõ trước khi mở. Không tự đoán mục tiêu từ mô tả role hoặc nội dung yêu cầu; yêu cầu vẫn là văn bản tự do, không thêm trường số mục tiêu/loại kỹ năng.

**Kiểm tra lại:** yêu cầu A nhắm B không tự chọn A; đổi yêu cầu không mang mục tiêu cũ sang. Tên/ghế đúng phải hiện rõ ở drawer và xác nhận cuối.

Ảnh: [yêu cầu và lựa chọn mặc định](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/78-request-review.png"), [drawer thực tế mở Mai](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/80-request-default-target.png").

## P2 · Tìm tác vụ và giảm công sức điều hành

### UXR-04 · Nút quay lại phòng đang chơi nằm dưới hai form không dùng được

**Quan sát:** về trang vào làng khi đang chơi, UI giữ hero lớn, thẻ danh tính và hai form tạo/vào phòng bị khóa. Nút mở phòng hiện tại nằm ở **y ≈ 1.241 px** trên viewport desktop cao 900 px; ở mobile cao 844 px, nút ở **y ≈ 1.693 px** tính từ đầu trang.

**Tác động:** tác vụ quan trọng nhất của người quay lại phải cuộn hơn một màn hình, trong khi phần chiếm chỗ lớn không thể dùng.

**Đề xuất:** đưa thẻ phòng hiện tại và nút Tiếp tục lên đầu; thu gọn hero cho người đã có phiên, thu gọn form không khả dụng. Banner đang ở phòng nên có nút quay lại ngay.

**Kiểm tra lại:** ở 1440 × 900, 390 × 844 và 320 × 740, thấy được hành động tiếp tục mà không cuộn; vẫn truy cập được lịch sử và thông tin tài khoản.

Ảnh: [desktop](screenshots/109-home-active-room.png), [toàn trang mobile](screenshots/110-home-active-mobile.png).

### UXR-05 · Xác nhận hẹn công bố lại ghi “người chơi sẽ thấy ngay”

**Quan sát:** hẹn thông báo chết sang sáng có tiêu đề Nội dung người chơi sẽ thấy ngay, nhưng phần giải thích phía dưới nói vẫn kín tới chuyển pha. Logic thực tế đã giữ kín và đăng đúng khi chuyển Ngày 1. Composer thông báo cũng vẫn dùng nút/nhãn Gửi tin khi chọn hẹn, trong khi drawer công bố đã đổi nút thành Hẹn thông báo.

**Đề xuất:** phần xem trước phải nói đúng thời điểm: “Sẽ hiển thị khi bắt đầu Ngày 1”; nội dung công khai, role công khai và thông tin kín tách rõ. Nút gửi/composer phải phân biệt Đăng ngay và Hẹn cho pha kế tiếp.

**Kiểm tra lại:** ngày → đêm, đêm → ngày, đăng ngay, hẹn, giữ kín và bỏ qua đều có câu chữ đúng; không thay logic giữ kín đang hoạt động.

Ảnh: [xác nhận đang mâu thuẫn](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/86-scheduled-death-confirm.png"), [đã đăng đúng vào sáng](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/88-morning-death-player.png").

### UXR-06 · Một thao tác có nhiều lớp xác nhận, cách trình bày chưa thống nhất

**Quan sát:** kick gồm popup lý do/Tiếp tục rồi thêm popup Xác nhận kick. Mở vote gồm popup cấu hình rồi thêm xác nhận; có lúc cả hai lớp cùng nằm trong DOM/UI. Đổi role/phe/đội dùng confirm trình duyệt, còn thao tác khác dùng modal của app.

**Đề xuất:** với tác vụ cần nhập dữ liệu, dùng một popup có cấu hình, hệ quả và nút xác nhận cuối rõ nghĩa. Giữ xác nhận cho chuyển pha, kết thúc, kick và công bố ảnh hưởng ván; không bỏ các xác nhận mà chủ dự án đã yêu cầu. Đồng nhất trình bày, focus và hành vi Hủy/Escape.

**Kiểm tra lại:** một lần xác nhận có chủ đích cho mỗi tác vụ, không hai popup lặp cùng quyết định; Hủy/Escape không ghi thao tác; tên đối tượng và phạm vi luôn rõ.

Ảnh: [kick bước một](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/17-kick-confirm-desktop.png"), [kick bước hai](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/19-kick-second-confirm.png"), [mở vote hai lớp](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/55-open-vote-second-confirm.png").

### UXR-07 · Thiết lập role chưa dẫn người mới qua công việc chính

**Quan sát:** thư viện trống nói có thể nạp bộ mẫu nhưng nút nạp nằm trong Cài đặt bộ role đang thu gọn. Trong editor, khối tám lựa chọn icon và upload xuất hiện trước phe, loại role, pha và quyền liên hệ; ở mobile phải cuộn qua phần trang trí để tới luật chơi. Ô mô tả cố định và footer Lưu đang hoạt động tốt.

**Đề xuất:** đặt Nạp bộ mẫu cạnh Thêm role trong trạng thái trống. Sắp thứ tự form theo tên/mô tả → phe/soi ra → loại/pha/quyền → icon tùy chọn; thu gọn bộ chọn icon nhưng giữ preview. Giữ modal, nháp và ô mô tả 180 px.

**Kiểm tra lại:** tạo role ban ngày, ban đêm, bị động và role có mô tả tự do trên mobile; phần luật dễ tìm trước phần ảnh, không thêm ràng buộc kỹ năng hoặc số mục tiêu.

Ảnh: [thư viện trống](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/06-role-library-host.png"), [editor desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/09-role-editor-desktop.png"), [editor mobile](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/10-role-editor-mobile.png").

## P2 · Đọc lịch sử và hiểu trạng thái hệ thống

### UXR-08 · Link lịch sử yêu cầu dùng màu xanh mặc định quá tối

**Quan sát:** link Lịch sử yêu cầu sau trận có màu trình duyệt `rgb(0, 0, 238)` trên nền `rgb(49, 51, 56)`. Tỉ lệ tương phản tính từ hai màu là khoảng **1,35:1**; link khó đọc hơn hẳn nội dung chat.

**Đề xuất:** dùng màu link của theme, phân biệt bằng gạch chân/focus thay vì chỉ màu. Kiểm tra cả trạng thái chưa mở, đã mở, hover và focus.

**Kiểm tra lại:** đặt mục tiêu tương phản chữ ít nhất 4,5:1 trên nền thực tế; điều hướng được bằng bàn phím và nhìn rõ ở 320 px.

Ảnh: [link trong DM sau trận](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/124-postgame-request-links.png").

### UXR-09 · Link “Lịch sử yêu cầu” mở đầu nhật ký chung

**Quan sát:** bấm link trên yêu cầu soi Nam đưa tới Nhật ký với bộ lọc Tất cả, 106 sự kiện, trang đầu 50 sự kiện; không lọc/đánh dấu yêu cầu vừa bấm. Người chơi lại phải tìm từ sự kiện Tạo phòng.

**Đề xuất:** mở lịch sử đúng request trong popup, hoặc deep link tới nhật ký đã lọc/định vị theo ID yêu cầu. Cung cấp cách quay lại đúng hội thoại và vị trí đọc.

**Kiểm tra lại:** mở lần lượt hai yêu cầu khác nhau, gồm yêu cầu cũ ngoài trang đầu; mỗi lần tới đúng chuỗi gửi/xét/phản hồi/rút, Back quay lại đúng nơi xuất phát.

Ảnh: [đích điều hướng thực tế](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/126-request-history-link-destination.png").

### UXR-10 · Nhật ký còn giống log kỹ thuật ở những chỗ cần giúp người chơi đối chiếu

**Quan sát:** có tiêu đề `role_set.sample_added`, `role.quantity_updated`, `role.updated`; thay đổi số bản không cho biết ngay role nào và trước/sau. Một hành động có thể thành hai dòng quyết định/phát công khai, còn các dòng Sửa hoặc xóa chưa nói rõ đã sửa hay xóa. Dữ liệu gốc vẫn có, nhưng người đọc phải tự ghép.

**Đề xuất:** bổ sung tiêu đề tiếng Việt và tóm tắt ai/làm gì/với ai/trước-sau; gom trình bày các sự kiện thuộc cùng hành động thành một nhóm có thể mở rộng. Giữ toàn bộ sự kiện, thứ tự và bản gốc để kiểm toán. Đây là cải thiện nhật ký sau trận, không thêm lại tab nhật ký quản trò trong trận.

**Kiểm tra lại:** người chơi xác định được đổi số bản, đổi role, ghi chú sửa/xóa và quyết định vote mà không phải đọc JSON; số sự kiện và nội dung JSON/CSV vẫn đầy đủ.

Ảnh: [nhật ký chung](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/123-transcript-host.png"), [nhật ký đã lọc](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/125-transcript-filtered.png"). File tải thật: [JSON](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/transcript-filtered.json"), [CSV](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/transcript-filtered.csv"), cùng 2 sự kiện theo bộ lọc.

### UXR-11 · Khi offline, UI còn báo Trực tiếp và hiện lỗi “Failed to fetch”

**Quan sát:** tắt mạng riêng phiên Mai rồi gửi tin. Sau 3 giây, header vẫn Trực tiếp; danh sách kênh thường biến mất, có hai dòng Failed to fetch và hướng dẫn cập nhật phòng. Khi bật mạng lại và chờ 12 giây, kênh/composer đã tự hồi và nháp còn nguyên. Không kết luận app kẹt vĩnh viễn hoặc mất nháp.

**Đề xuất:** báo mất mạng/đang kết nối lại bằng tiếng Việt; phân biệt kết nối socket với khả năng tải quyền/kênh. Giữ ngữ cảnh đã đọc an toàn và có Thử lại tại chỗ; không buộc tìm nút Cập nhật phòng trong menu tên phòng.

**Kiểm tra lại:** offline → online, gửi thất bại, tải quyền thất bại và nối lại đều có trạng thái dễ hiểu; không báo Trực tiếp như bình thường khi tác vụ đang lỗi, không gửi trùng, không mất nháp hoặc làm lộ dữ liệu chưa có quyền.

Ảnh: [offline](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/148-offline-live-status.png"), [online sau 12 giây](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/149-online-after-12s.png"); [ghi nhận](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/offline-recovery.json").

## P3 · Phản hồi nhỏ nhưng gây mất tin cậy

### UXR-12 · Slow mode có hai số chờ khác nhau

**Quan sát:** đặt 10 giây, gửi tin tiếp quá sớm thì một dòng nói chờ 10 giây nhưng footer ghi gửi tiếp sau 11s. Trước đó cấu hình 2 giây cũng từng hiện 3s. Nháp tin thứ hai được giữ lại.

**Đề xuất:** thống nhất mốc đếm ngược và câu chữ; khi chưa tới hạn, Enter nên phản hồi cùng trạng thái cooldown, không tạo thêm một thông báo khác số.

**Kiểm tra lại:** cấu hình 2 và 10 giây không khởi đầu bằng 3 và 11; nháp còn nguyên, gửi được đúng lúc và quản trò vẫn được miễn slow mode.

Ảnh: [10 giây và 11s trên cùng màn](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/99-slow-mode-draft.png").

## Ghi nhận cần tái hiện thêm

Ngay sau kết thúc ván 1 khi người chơi vẫn mở DM cũ, sidebar từng xuất hiện hai nhóm An/Nam/Mai và nhiều mục cùng sáng. Sau đổi tab/kênh, danh sách trở về một mục cho mỗi người. Chưa đo thời gian tồn tại hoặc tái hiện ổn định, nên không coi là lỗi trùng kênh thường trực. Cần kiểm tra quá trình chuyển trạng thái với response tới trễ trước khi chọn cách sửa. [Ảnh tức thời](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/screenshots/119-postgame-player-dm.png").

## Đề nghị thứ tự làm

1. P1: danh tính phiên khách → trạng thái trước trận → lựa chọn mục tiêu; kiểm tra hành vi lại trước khi đổi thêm bố cục.
2. Điểm vào phòng, thời điểm công bố, xác nhận và thiết lập role; chạy lại một ván quản trò/người chơi.
3. Link/lịch sử/nhật ký, mất mạng và slow mode; kiểm tra lại ván mới, quyền kín và xuất dữ liệu.

Các kiểm tra định kỳ và điều kiện nghiệm thu cụ thể đã được thêm vào checklist. Ma trận [coverage.md](coverage.md) phân biệt phần đã thử với giới hạn chưa được nghiệm thu; [session-results.json](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-review-20261210/session-results.json") và [ui-actions.jsonl](ui-actions.jsonl) lưu chứng cứ của lượt thử có giữ phiên.
