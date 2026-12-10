# Ma trận nghiệm thu UXR / UXH

Đọc cùng [báo cáo thay đổi](README.md) và [manifest lượt cuối](verification.md). `C`, `L`, `H`, `M`, `E` lần lượt là suite core, lifecycle, home, mobile, edges. Mỗi suite chạy riêng cho PostgreSQL và Redis; kết quả nằm trong hai thư mục tương ứng. Các dòng dưới chỉ được chốt khi artifact có `result: pass` và không có page error.

## UXR-01…12 và N1

| Mục | Bằng chứng thực thi và kết quả cần đối chiếu |
| --- | --- |
| UXR-01a/b | C: hủy logout, mặc định Giữ phiên, đóng/mở hồ sơ browser host/player vẫn đúng ghế. L: logout thật, reload, tạo phiên cùng tên không có lịch sử cũ. E: xóa cookie thật → 401, thông báo hết phiên khác lỗi mạng. Source HomeLayout nói rõ MVP chưa có phục hồi sau mất phiên; không hứa DB đã xóa. |
| UXR-02 | C: mở sẵn Chat/Role/Quản lý → draft ba lượt, pool 3→2→1, Random hộ, assigned và Ngày 0. L: random, role card, header; ván 2 draft, ván 3 random cùng sảnh. Cả hai cấu hình không cần reload. Backend toàn bộ quyền/public-version vẫn đạt. |
| UXR-03 | C: Mai yêu cầu về Nam; mục tiêu ban đầu rỗng, host chọn Nam; request kế tiếp lại rỗng; Escape không tác động; phản hồi tới đúng người. |
| UXR-04 | C/H/M: Tiếp tục ở viewport đầu cho host/player/paused, tên dài 120 và không có form bị khóa. H/L: tạo/vào popup, Back/Forward, tìm không dấu, ba ván một hàng/sảnh. HOME.A1–A10 bên dưới. |
| UXR-05 | C: Đăng ngay/sửa/xóa; hẹn Đêm 1/sửa/hủy; chết hẹn Ngày 1, nội dung private trước pha và đúng một lần sau pha. Preview ghi rõ pha tiếp theo. |
| UXR-06 | C: pause/vote/finish một form cuối; giết/hồi sinh/công bố/chuyển pha vẫn confirm. L: kick Hủy/thực hiện; đổi role/phe/đội có app confirm, Hủy giữ trạng thái. M: focus và Escape của kick/pause/vote ở bốn viewport. |
| UXR-07a/b | C: thư viện trống thấy Nạp mẫu; tạo ba role có ngày/đêm, luật trước icon thu gọn. L: nạp mẫu thật, bị động không gửi yêu cầu, chuyển chủ động/bị động vẫn 180 px, PNG thành công/SVG bị từ chối, Escape giữ nháp, Tab và footer bốn viewport. L: tìm không dấu/lọc phe trong kho, số bản và draft 2→1. |
| UXR-08 | L: màu normal/hover và underline trên link export thật; Tab/Shift+Tab có focus; bốn viewport. Source `.room-layout a:visited` cùng normal. Tính WCAG từ màu thực: 7,58:1 normal/visited và 10,06:1 hover trên #313338. |
| UXR-09 | C: request accepted đúng chuỗi, JSON cùng filter; request rejected có sequence >50 vẫn mở đúng, CSV đúng hai sự kiện; Back về DM. Backend: limit/cursor, linked action, quyền outsider/former và request không thuộc scope. |
| UXR-10 | C: tiêu đề tiếng Việt, mở nhóm thấy đủ raw event; revision DM đã sửa/xóa còn đủ sau trận. L: sửa “Tiên tri soi ra” và số bản có trước→sau thực. Unit presentation: không mất/thêm/đổi thứ tự nguồn, legacy không bịa before, nhãn sửa/xóa. Backend: journal/export nguyên gốc. |
| UXR-11 | C: offline/online và HTTP quyền 503, readonly/giữ nháp, retry gửi đúng một tin và phục hồi trong cửa sổ 12s. H: auth network error không giả hết phiên; mất ACK đối chiếu GET; timeout 15s mở khóa giữ nháp. E: HTTP 403/429, list loading/503, cookie401. Unit API: hạn response body/caller abort/Blob60s; realtime: offline dừng socket/poll. |
| UXR-12 | C: slow 2/10, không 3/11; Enter khi chờ không POST và giữ nháp, quản trò gửi liên tiếp được miễn. |
| UXR.N1 | [Đối chứng trước sửa](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-remediation/postgres/sidebar-before-fix.json") có hai mục active khi trì hoãn GET phòng. L sau sửa cùng điều kiện: tên/keys không trùng, chỉ một active, người chơi vẫn ở DM của mình. Đây là race lúc chuyển sau trận, không kết luận mọi kênh luôn bị nhân đôi. |

## Cổng kiểm tra UXR

| Cổng | Những gì đã đối chiếu |
| --- | --- |
| KT1.1 | C/L/E: danh tính host/player, hủy và logout thật, browser persistent, hết cookie; H/E: một active room, xung đột tab, không tạo phiên/phòng trùng. |
| KT1.2 | C/L: random/draft, màn mở trước, từng lượt, assigned/Ngày 0/ngày đêm; cả PostgreSQL và Redis. |
| KT1.3 | C: nhiều request, chọn rõ mục tiêu, Hủy/Escape, phản hồi/rút/từ chối đúng DM. |
| KT2.1 | C/L/H: Home, custom/mẫu, số bản, ngày/đêm/bị động, icon lỗi/thành công, nháp/180 px, random/draft/Random hộ, cuối kho 3→2→1 và 2→1, tìm/lọc kho. |
| KT2.2 | C/M: hẹn/sửa/hủy, chết/hồi sinh, giữ/bỏ thông báo, pause/resume và chuyển pha có confirm; private/public/đăng một lần. |
| KT2.3 | C/M: public/secret, đổi/rút/bỏ qua, countdown10, đóng thiếu phiếu, lưu quyết định và công bố; không tự giết hoặc đổi pha; một dialog và keyboard. |
| KT3.1 | C: general/team/DM, emoji/reaction add/remove, đổi đội hai người Sói + outsider, đội cũ readonly không nhận tin mới; cuộn bằng wheel, tin mới không giật đoạn cũ, draft và recovery. |
| KT3.2 | C/L: xét/rút/từ chối request, sau trang đầu, Back/DM, JSON/CSV; sửa/xóa ghi chú/DM/thông báo và đọc phiên bản gốc sau trận. Backend + UI lifecycle UX6 có filter/cursor; source tiếp tục abort/generation chống nối nhầm khi đổi query/request/ván. |
| KT3.3 | C/L: export đúng filter, ba ván một sảnh, chọn đúng ván cũ, kick/rời/đóng sảnh, logout; quyền lịch sử server. |
| KT4.1 | C: ván mới đầy đủ qua UI, đủ quản trò và ba player. L: thêm ba ván cùng sảnh random→draft→random, tài khoản tạo mới. Cả hai cấu hình. |
| KT4.2 | C/L/H/M/E: 1440/1024/390/320, Tab/Shift+Tab/Escape/Enter, popup/footer, chữ900 ký tự, tên120, upload lỗi, mất mạng, tải chậm/timeout, reflow200% giả lập. Không tick G.2 thiết bị thật. |
| KT4.3 | Backend290/12 file frontend/TypeScript/build/schema check; quyền team/DM/cursor/read/vote/schedule và race room-response. Không đổi gate SQL.7/G.5 hoặc tiêu chí tải. |

## HOME.A1–A10

| Tiêu chí | Bằng chứng |
| --- | --- |
| A1 | C/H/M: Resume host/player/paused nằm trong viewport đầu ở bốn kích thước, kể cả tên120. |
| A2 | Source HomeLayout và ảnh guest/active: không hero/health badge/forms disabled cạnh active room. |
| A3 | Home CSS dùng palette room, focus/nút/font hệ thống; ảnh trước/sau cùng kích thước. Không thêm CDN/framework/art mới. |
| A4 | C/H/E: guest tạo/join, consent thiếu có lỗi/focus, tên80/phòng120/ghế2–30, mã8/16/12, fail join giữ identity/code/consent, popup đóng mở giữ nháp; timeout mở khóa. |
| A5 | H: hai tab thật của cùng session tạo cạnh tranh → server409, GET xác minh mở phòng hiện tại, chỉ một thẻ; mất ACK tạo thành công không POST lại. E: Enter lặp khi submit bị khóa chỉ một POST. |
| A6 | L: ba ván random/draft chung sảnh, một hàng, popup ván mới nhất trước và số ván đúng; mở ván1/2/3, rời ván mới vẫn xem ván cũ. Back/Reload/Forward giữ tab Lịch sử và từ khóa; H: Back giữ scroll thật trong viewport ngắn. |
| A7 | H/E/C: loading xác minh không chớp form, network error/auth-read khác list503, retry lấy cùng phòng; cookie401 thật khác mất mạng; offline giữ nháp, authority lỗi không gắn nhãn Live sai. |
| A8 | Review HomeLayout: chỉ nhận RoomSummary, không import/call API lấy từng phòng; App dùng endpoint mine hiện có + GET một phòng được chọn; không dựng member_count/online giả. Realtime provider chỉ mount trong RoomLayout; test cleanup/offline và UI chuyển home/phòng không lỗi. |
| A9 | Năm suite UI trên hai cấu hình, backend/unit/build riêng; so với kế hoạch không lấy prototype thay nghiệm thu app. Thiết bị thật/pilot/tải giữ riêng G.2/G.5/G.6/SQL.7. |
| A10 | H/C: tên thực, text `<b>` không thành HTML, maxlength/counter120 ở create/settings, room header/menu đầy đủ ở bốn kích thước; copy hoặc fallback chọn mã. |

## Checklist UXH theo nhóm

- **UXH.1:** giữ [biên bản prototype](../ux-home/verification.md) và phản hồi tên phòng của chủ dự án, không gộp với UI backend.
- **UXH.2 / KT1:** A1/A2/A3/A7/A8, C/H/M/E. Khung một main, sidebar/header rõ; không thay ba workspace trong phòng.
- **UXH.3 / KT2:** A4/A5/A6/A7/A8/A10, C/L/H/E. Các tình huống lỗi 401/403/409/429/network/5xx/ACK được phân biệt; không phát lại POST hoặc tự rời phòng.
- **UXH.4 / KT3:** A1…A10; bốn viewport, tên dài, scroll, footer/focus/reduced-motion, vùng nhìn ngắn và reflow200% giả lập. Trường hợp “keyboard ảo” chỉ là thu nhỏ visual viewport; thiết bị/bàn phím thật và screen reader vẫn thuộc G.2-B.

Giữ hai ảnh home trước sửa tại [lượt đánh giá](../ux-review-20261210/README.md), cùng các ảnh sau tiêu biểu ở `postgres/screenshots` và `postgres/home/screenshots`. Raw/ảnh lặp đã chuyển sang [kho QA local](../QA_ARCHIVE.md) theo yêu cầu dọn docs; báo cáo phát hiện ban đầu vẫn còn nguyên quan sát.
