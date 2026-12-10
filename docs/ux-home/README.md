# UXH · Trang chủ cùng ngôn ngữ với giao diện game

Mở [wireframes.html](wireframes.html) trực tiếp trong trình duyệt, không cần API hoặc DB. Xem [kế hoạch chi tiết](PLAN.md) để đọc luồng, dữ liệu, thứ tự triển khai và tiêu chí nghiệm thu.

Điểm chính: bỏ hero/câu chữ quảng bá, dùng nền xám và sidebar của phòng; đưa Tiếp tục lên đầu; tạo/vào phòng theo tác vụ; lịch sử một dòng mỗi sảnh. Thiết kế này đã được đưa vào app trong đợt UXR/UXH; xem [báo cáo triển khai và bằng chứng UI thật](../ux-remediation/README.md). Wireframe vẫn là bản nháp độc lập, không dùng API.

## Các màn để xem

- [Khách mới](wireframes.html?scene=guest): nhập tên và mã, đồng ý quy định; hoặc mở Tạo phòng.
- [Có phiên, chưa có phòng](wireframes.html?scene=empty).
- [Quản trò đang chơi](wireframes.html?scene=active-host), [người chơi đang chơi](wireframes.html?scene=active-player), [phòng tạm dừng](wireframes.html?scene=paused).
- [Lịch sử](wireframes.html?scene=history), [nhiều phòng/tên dài](wireframes.html?scene=many-history).
- [Đang tải](wireframes.html?scene=loading), [lỗi kết nối](wireframes.html?scene=offline), [hết phiên](wireframes.html?scene=expired).

Ở thanh review, chọn Kết quả gửi mô phỏng để thử mã sai, đóng đăng ký, hết ghế, đã có phòng khác hoặc mất mạng. Các lựa chọn này không nằm trong UI sản phẩm.

Các popup có thể bấm: Vào bằng mã, Tạo phòng, lịch sử sảnh/chọn ván, xem mã/sao chép, tài khoản/cảnh báo logout và hướng dẫn. Tiếp tục hoặc submit thành công sẽ mở [wireframe trong phòng UX1](../ux-1/wireframes.html); bấm Back để quay lại bản này.

Tên phòng do quản trò đặt, giới hạn hiện tại **120 ký tự** và có bộ đếm khi tạo. Khi tạo/chọn phòng, bản nháp truyền tên và mã sang UX1; tên dài rút gọn trên thanh phòng nhưng hiển thị đầy đủ trong menu. “Làng Sương Mù” trước đây chỉ là tên minh họa, đã bỏ khỏi bản phòng liên kết.

## Kiểm tra

Chạy `.venv/bin/python docs/ux-home/check_wireframes.py`. Script mở file local bằng Chromium, chặn HTTP/HTTPS và kiểm tra layout, form, consent, modal, lịch sử, trạng thái lỗi, logout và liên kết vào phòng. Báo cáo gọn ở [verification.md](verification.md); khi chạy lại, JSON/ảnh ghi vào `.local/ux-evidence/latest/prototype-home/`, ngoài Git.

Kết quả prototype không thay nghiệm thu app. [Ma trận thực thi](../ux-remediation/completion.md) đối chiếu HOME.A1–A10 và các cổng UXH; thiết bị thật, phục hồi tài khoản sau mất phiên và tải 500 người có giới hạn được nêu riêng.
