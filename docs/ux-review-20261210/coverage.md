# Phạm vi thao tác UI đã thực hiện

Đọc cùng [báo cáo UX](README.md). “Đã thử” nghĩa là đã thao tác trên ứng dụng chạy thật; không có nghĩa mọi thiết kế đều đạt hoặc mọi biến thể đã được kiểm thử. Không gọi hàm nghiệp vụ, seed bằng SQL hay gọi API trực tiếp để thay các luồng dưới đây.

| Mã | Nhóm tính năng | Thao tác và kết quả quan sát |
| --- | --- | --- |
| UI.01 | Danh tính khách | Nhập tên, tạo phiên, reload giữ phiên, đăng xuất và nhập lại cùng tên. Phát hiện mất đường quay lại danh tính: UXR-01. |
| UI.02 | Tạo và vào phòng | Tạo sảnh bằng UI, đặt tên/số ghế, vào bằng mã mời và xác nhận công bố sau trận. [Sảnh host](screenshots/03-lobby-host.png). |
| UI.03 | Cài đặt phòng | Mở popup, đóng đăng ký trước phát role; ván kế tiếp mở lại đăng ký. [Popup](screenshots/24-room-settings.png). |
| UI.04 | Phòng không nhận người | Người ngoài nhập mã phòng đã đóng đăng ký: có thông báo từ chối. [Kết quả](screenshots/115-join-closed-room.png). |
| UI.05 | Một phòng hoạt động | Về home trong ván: UI khóa tạo/vào phòng khác và chỉ ra phòng hiện tại; vấn đề vị trí nút tiếp tục: UXR-04. |
| UI.06 | Kick | Kick ở sảnh và trong ván; người chơi đang mở app bị đưa về home, không còn quyền phòng hiện tại. [Kết quả live](screenshots/134-kicked-player.png). |
| UI.07 | Rời sảnh/ván | Rời sảnh ván kế tiếp, vào lại bằng UI; rời sau trận vẫn còn thẻ lịch sử. [Sau rời trận](screenshots/159-leave-postgame-history.png). |
| UI.08 | Đóng sảnh | Quản trò phòng phụ đóng sảnh trống qua xác nhận, trở về home. [Kết quả](screenshots/151-cancel-room-complete.png). |
| UI.09 | Nạp role mẫu và số bản | Nạp bốn mẫu, đổi tên role, lưu từng số bản từ danh sách. Trạng thái trống và cách tìm nút mẫu: UXR-07. |
| UI.10 | Tạo/sửa/xóa role | Tạo role có mô tả tự do/soi ra, chỉnh bằng modal, giữ nháp qua Escape, tìm không dấu và xóa qua xác nhận. [Sau xóa](screenshots/140-role-delete-complete.png). |
| UI.11 | Loại/pha của role | Chuyển bị động → chủ động, chọn ngày; form hiện quyền/pha tương ứng. Ô mô tả trước/sau đều 180 px. [Editor](screenshots/09-role-editor-desktop.png). |
| UI.12 | Icon role | Upload PNG hợp lệ; thử file >1 MiB và ảnh 1440 × 900. Có lỗi giới hạn; role vẫn có thể dùng icon mặc định khi không có upload hợp lệ. [Giới hạn pixel](screenshots/146-icon-dimension-rejected.png). Chưa thử riêng JPEG/WebP/ảnh động. |
| UI.13 | Danh mục phía người chơi | Mở Danh mục, drawer Tiên Tri, đọc mô tả, soi ra, pha và quyền liên hệ. [Chi tiết](screenshots/162-player-role-catalog-detail.png). Lượt mở chi tiết này thực hiện sau trận. |
| UI.14 | Phát ngẫu nhiên | Ván 2 phát bốn role theo bốn số bản, mỗi người có một role; header player còn cũ: UXR-02. [Host](screenshots/131-random-role-with-redis-host.png). |
| UI.15 | Chuẩn bị draft | Chuyển cùng màn giữa random/draft, mở Chọn kho role, áp dụng kho và xáo thứ tự. [Kho](screenshots/26-role-pool-modal.png). |
| UI.16 | Người chơi chọn role | Ván 1: chọn lần lượt; role đã nhận rời kho; lượt còn 2/1 role không ép đủ 3. Người cuối chọn Random từ kho. [Hai lựa chọn](screenshots/34-draft-two-options.png), [một lựa chọn](screenshots/35-draft-one-option.png). |
| UI.17 | Quản trò Random hộ | Ván 3: quản trò chọn hộ cả ba lượt với lý do, đủ role rồi mới bắt đầu. [Form](screenshots/138-gm-random-pick-form.png), [hoàn tất](screenshots/139-gm-random-complete.png). |
| UI.18 | Trạng thái phát role | Thử khi player đã mở Role trước lúc host phát; có/không Redis phân biệt. Draft Redis cập nhật sau 12 giây; chế độ không Redis có lỗi phải reload: UXR-02. |
| UI.19 | Bắt đầu/chuyển pha | Bắt đầu Ngày 0, chuyển Đêm 1 → Ngày 1 → Đêm 2; xác nhận có tên pha và thông báo đã hẹn. [Xác nhận](screenshots/72-next-phase-confirm.png). |
| UI.20 | Pause/resume | Nhập lý do tạm dừng, xác nhận; player chỉ đọc, rồi tiếp tục. [Player khi pause](screenshots/71-player-paused.png). |
| UI.21 | Chat chung | Gửi ở sảnh và Ngày 0/ngày, nhiều tài khoản nhận; chat chung bị khóa vào đêm theo mặc định. [Chat sảnh](screenshots/15-chat-lobby-player.png). |
| UI.22 | Chat đội hai chiều | Bình và An cùng đội Sói gửi/nhận qua UI ở đêm; ngày chuyển chỉ đọc. [Nhận tin](screenshots/74-team-chat-received.png), [chỉ đọc ngày](screenshots/90-team-readonly-day.png). |
| UI.23 | Đổi đội và lịch sử | Đổi An sang Điều tra; An còn đọc tin đã nhận ở Sói, không thấy tin Sói gửi sau khi rời đội. [Đội cũ](screenshots/112-former-team-readonly.png). |
| UI.24 | DM quản trò | Host gửi không cần lý do; player đọc, nhắn khi quyền/pha cho phép. Chỉnh/xóa tin host và xem lịch sử sau trận. [DM bị khóa theo pha](screenshots/47-dm-player-day0.png), [sửa](screenshots/49-dm-edit.png). |
| UI.25 | Soạn tin | Enter gửi, Shift+Enter xuống dòng, Unicode; mở bộ chọn emoji và chèn 🎲 vào nội dung. [Emoji](screenshots/141-emoji-and-reaction.png). |
| UI.26 | Reaction | Thêm 👍 qua picker, nhận số đếm, bấm lại để gỡ. [Reaction](screenshots/21-chat-reaction.png). |
| UI.27 | Chat dài/cuộn | Gửi đoạn nhiều dòng và chuỗi không có khoảng trắng; ở 320 px không tràn ngang. Kéo lên, nhận tin mới, có nút đến cuối và giữ vị trí. [Tin mới khi đọc cũ](screenshots/105-history-new-message-indicator.png). |
| UI.28 | Slow mode | Đặt 2 và 10 giây, gửi tiếp trước hạn, giữ nháp; host không bị slow mode. Số đếm có vấn đề: UXR-12. |
| UI.29 | Khóa/mở chat cá nhân | Chặn Nam kèm lý do, player thấy lý do và mất composer; mở lại rồi gửi được. [Bị chặn](screenshots/98-muted-player.png). |
| UI.30 | Gửi/sửa/xóa thông báo | Gửi tức thời, sửa qua menu tin, player nhận nội dung sửa, xóa qua xác nhận. [Đã sửa](screenshots/145-announcement-edited.png). |
| UI.31 | Lịch thông báo | Hẹn pha kế tiếp, sửa nội dung, chuyển pha đăng đúng; thử hủy lịch riêng. [Đã đăng](screenshots/73-announcement-fired.png), [đã hủy](screenshots/154-schedule-cancel-result.png). |
| UI.32 | Chết/hồi sinh | Đánh dấu kín rồi công bố riêng; Nam chết bị khóa chat, sau công bố hồi sinh gửi lại được. [Chết](screenshots/89-dead-player-chat.png), [hồi sinh](screenshots/94-revive-player.png). |
| UI.33 | Hẹn/giữ kín/bỏ qua trạng thái | Hẹn chết sang sáng kèm role; giữ kín/bỏ qua hồi sinh giữ danh sách cũ, sau đó có thể công bố. [Sáng mới hiện](screenshots/88-morning-death-player.png). Câu chữ xem trước: UXR-05. |
| UI.34 | Ghi chú và hiệu ứng | Thêm/sửa/xóa ghi chú; thêm rồi gỡ Được bảo vệ, bảng cập nhật. [Hiệu ứng](screenshots/45-effect-added.png). |
| UI.35 | Đổi role/phe/đội | Đổi An sang Tiên Tri, Trung lập, Điều tra bằng ba thao tác UI; player thấy trạng thái mới. [Player](screenshots/96-player-role-changed.png). |
| UI.36 | Gửi/xét yêu cầu | Tiên Tri đêm gửi văn bản tự do, host xử lý ở queue và phản hồi trong cùng DM. Yêu cầu sai pha không được gửi; mục tiêu mặc định cần sửa: UXR-03. [Phản hồi](screenshots/81-request-after-review-player.png). |
| UI.37 | Rút/từ chối yêu cầu | Người gửi rút qua xác nhận; gửi yêu cầu khác và nhận từ chối kèm phản hồi. [Từ chối](screenshots/114-request-rejected.png). |
| UI.38 | Mở vote | Ngày 0 mở vòng public/secret, cấu hình thời hạn; không yêu cầu đủ phiếu. [Form](screenshots/54-open-vote-dialog.png). |
| UI.39 | Public vote | Chọn nháp/chốt, đổi, bỏ qua/rút; mọi người thấy từng thao tác trong kênh. [Timeline](screenshots/58-vote-public-timeline.png). |
| UI.40 | Secret vote | Mai thấy phiếu của mình, Nam không thấy lựa chọn của Mai trên UI. [Phiếu của Mai](screenshots/65-secret-vote-own.png), [Nam](screenshots/66-secret-vote-other.png). Không thay kiểm tra quyền phía API. |
| UI.41 | Đóng/countdown vote | Đóng thủ công; vòng 10 giây tự đóng và có tin hệ thống. [Tự đóng](screenshots/64-vote-countdown-closed.png). |
| UI.42 | Tổng hợp/quyết định vote | Xem tổng hợp, lưu kết quả không treo cổ, công bố phần đã chọn vào Thông báo; không tự giết người/chuyển pha. [Tổng hợp](screenshots/60-vote-summary.png). |
| UI.43 | Kết thúc | Nhập kết quả/giải thích, xác nhận; chat chỉ đọc và mở quyền lịch sử sau trận. [Ván hoàn tất](screenshots/158-third-game-complete.png). |
| UI.44 | Lịch sử chat | Mở DM/đội sau trận, xem tin đã xóa và các phiên bản, yêu cầu đã chấp nhận/rút/từ chối. [DM sau trận](screenshots/122-postgame-mai-channel.png). |
| UI.45 | Nhật ký/xuất | Tải thêm 50 → 100, lọc/tìm; tải JSON và CSV bằng link UI, cùng 2 sự kiện theo bộ lọc. Nhãn/điều hướng/độ tương phản cần sửa: UXR-08/09/10. |
| UI.46 | Ván mới cùng sảnh | Ba ván, giữ mã mời/role, phát lại role, chat/vote mới; home có một thẻ sảnh, bộ chọn có ba ván. [Home](screenshots/160-home-three-games-grouped.png), [bộ chọn](screenshots/161-three-game-history-selector.png). |
| UI.47 | Hướng dẫn | Mở hướng dẫn của player: quyền hiện tại, role, vote, rời phòng và công bố sau trận. [Trang](screenshots/163-player-guide.png). |
| UI.48 | Mất mạng/nháp | Mất mạng khi gửi, bật lại; thử ổn định tự hồi trong cửa sổ 12 giây, nháp giữ nguyên. Câu chữ/trạng thái lỗi: UXR-11. |
| UI.49 | Responsive/keyboard | Chat 1024/390/320, vote/mobile, modal role, kick, drawer người chơi; menu kênh/thành viên, Tab/Escape trong menu, Enter/Shift+Enter. Chưa phải kiểm toán a11y toàn bộ. |

## Chưa suy ra từ lượt thử này

- Không đánh dấu G.2 hoặc thử thiết bị thật: chưa có iOS/Android thật, bàn phím ảo, VoiceOver/NVDA, zoom 200% đầy đủ và cảm ứng thực tế.
- Không đánh dấu G.5 hoặc SQL.7: chỉ 3–4 người chơi trong ván thử, không phải 30 người/phòng hoặc 500 người đồng thời.
- Không thay security audit, kiểm tra mọi nhánh phân quyền, race giữa hai quản trò, tải lịch sử hàng chục nghìn tin, migration/backup/retention 90 ngày hay vận hành production.
- Một lỗi UI thoáng qua ở sidebar sau trận được lưu riêng để tái hiện, không gộp vào 12 phát hiện đã xác định.
