# UX5.4–UX5.5 · Role của tôi và yêu cầu dùng role

Người chơi trước đây chỉ có thẻ role cơ bản và phải vào DM để gửi yêu cầu. Khi chờ draft trong Chat, họ cũng chưa thấy báo đến lượt. Bản này đưa các tác vụ đó vào **Role của tôi**, giữ Chat ở nguyên kênh đang đọc.

## Trải nghiệm mới

- `#role/mine` là địa chỉ thống nhất trước/trong/sau draft. Link phát role cũ của người chơi chuyển về đây. Trước khi nhận role có hướng dẫn chờ; đang draft thấy lượt và lời mời; chọn xong thấy role vừa nhận ngay, dù những người khác vẫn đang chọn.
- Chat có banner **Đến lượt bạn chọn role** với nút mở Role của tôi, đồng thời tab Role có dấu báo. Không đổi tab, kênh hoặc nội dung nháp tự động. Badge không chứa tên role hay phân role của người khác.
- Lượt chọn dùng một provider chung cho khung phòng và màn Phát/Chọn role. Nó nghe realtime hiện có, dự phòng tải lại mỗi 8 giây khi drafting; kết thúc draft thì ngừng lịch tải. Lỗi tải làm ẩn badge cũ, không tiếp tục báo một lượt chưa được xác minh.
- Role của tôi có icon, phe, loại, **Tiên tri soi ra**, đội chat, mô tả đầy đủ và quyền liên hệ. Nút gửi yêu cầu/chat quản trò nằm trước mô tả dài. Link Danh mục dẫn tới thư viện công khai của tất cả role; không gộp phân role của người khác vào thẻ riêng.
- **Yêu cầu dùng role…** mở form văn bản riêng. Nút dựa vào context từ server; trước trận, role bị động, sai pha, tạm dừng hoặc điều kiện sống/chết không hợp lệ đều không được cấp quyền gửi. Không thêm loại kỹ năng, số mục tiêu hay lý do gửi.
- Form trong Role và form trong DM dùng cùng nháp theo người/phòng, nhưng tách khỏi nháp tin chat. Đóng/đổi tab/reload vẫn giữ nội dung; không xóa nháp khi lỗi mạng hoặc bị từ chối. Popup có body cuộn và footer cố định, textarea 180 px, focus bàn phím và Escape trả về nút mở.
- Sau ACK thành công từ Role, mở **DM của chính người gửi**, đi tới phần mới nhất để thấy yêu cầu. Nháp tin DM/common vẫn giữ nguyên. Form trong DM tiếp tục gửi tại chỗ như trước.
- Yêu cầu/review dùng canonical ID và request ID hiện có. Reply của quản trò cập nhật cùng item trong DM; không sao chép thêm tin và không tự giết/đổi pha/áp hiệu ứng. Quyền xem vẫn do server quyết định.
- Role hiện tại cập nhật khi quản trò đổi role/phe/đội. Phản hồi đọc cũ không ghi đè lần tải mới hơn. Sau trận nút gửi khóa; lịch sử và phản hồi vẫn xem theo chính sách công bố.

Không thêm API, schema hay migration. Mọi kiểm tra quyền gửi vẫn ở endpoint/context hiện có. Khi người chơi dùng link host hoặc tự gọi API phân role toàn bộ, các chốt quyền cũ tiếp tục áp dụng.

## Kiểm chứng

[9 nhóm browser mới](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/player-role-results.json") kiểm tra một ván draft → Ngày 0 → đêm → đổi role → kết thúc, với quản trò, ba người chơi và người ngoài phòng trên PostgreSQL14/HTTP/WebSocket thật:

| Kiểm tra | Kết quả |
| --- | --- |
| Lỗi tải lượt làm badge ẩn; khôi phục không đổi Chat/nháp | Đạt |
| Báo đến lượt ngay trong Chat, chọn xong hiện role mình, không lôi người chờ khỏi Chat | Đạt |
| Role riêng/danh mục tách biệt, mô tả HTML là text, nháp common qua đổi tab, API phân role chặn player | Đạt |
| Role đêm bị chặn ban ngày; role bị động bị chặn ở UI và API | Đạt |
| Một nháp yêu cầu dùng ở cả Role/DM qua reload; focus trap, footer ở 320/390 px | Đạt |
| Gửi từ Role mở đúng DM/canonical ID; review cập nhật một item, gameplay giữ nguyên | Đạt |
| Người thứ ba không nhận payload, invalidation, đổi catalog hay quyền đọc DM của người gửi | Đạt trong cùng ca gửi/review |
| Mất ACK rồi reload gửi lại cùng ID, không sinh thêm yêu cầu | Đạt |
| Đổi role khi form giữ quyền cũ vẫn nhận 403; nội dung còn nguyên, thẻ cập nhật; sau trận khóa gửi | Đạt |

Các dòng mô tả có thể cùng thuộc một nhóm trong JSON; tổng nhóm mới là 9. Chạy mới thêm 14 nhóm thư viện/modal, 9 nhóm phát/chọn, 11 nhóm request cũ và 14 nhóm điều hướng: **57 nhóm browser**, không có lỗi JavaScript. Báo cáo tổng hợp tại [player-role-verification-results.json](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/player-role-verification-results.json"), bản hồi quy request tại [player-role-request-regression.json](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/player-role-request-regression.json") và điều hướng tại [player-role-shell-results.json](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/player-role-shell-results.json").

**9 test backend** về role/icon/draft/request, **7 file test frontend**, TypeScript và Vite build đạt. Bộ kiểm tra tập trung này không thay kiểm tra G, thiết bị thật hoặc thử tải 500 người. Các artifact UX2–UX3 gốc được giữ nguyên.

Ảnh: [đến lượt trong Chat](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/turn-in-chat-desktop.png"), [Role của tôi desktop](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/my-role-desktop.png"), [Role của tôi 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/my-role-390.png"), [form 320 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/role-request-320.png"), [form 390 px](../QA_ARCHIVE.md#tra-cuu "Lưu trữ: docs/ux-5/screenshots/role-request-390.png").

Chạy lại với DB tạm `ma_soi_ux2` tại localhost:55432 đã migrate tới head:

```bash
DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/python scripts/run_ux3_browser.py --checks player-role distribution roles requests shell

DATABASE_URL=postgresql+psycopg://nobody@127.0.0.1:55432/ma_soi_ux2 APP_ENV=local PYTHONPATH=backend \
  .venv/bin/pytest backend/tests/test_roles.py backend/tests/test_icons.py backend/tests/test_draft.py backend/tests/test_role_requests.py -q

npm test --prefix frontend
npm run build --prefix frontend
```

UX5 đã hoàn thành. Bước tiếp theo là UX6: tối ưu Quản lý, drawer người chơi và hàng đợi yêu cầu; kiểm tra G và pilot vẫn chưa hoàn thành.
