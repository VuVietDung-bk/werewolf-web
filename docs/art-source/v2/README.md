# Role art v2

19 icon mới được tạo bằng công cụ ImageGen tích hợp, theo phong cách pixel art huyền bí tối màu. [PROMPTS.md](PROMPTS.md) lưu yêu cầu tạo và provenance của từng ảnh; không dùng ảnh tham chiếu của bên thứ ba. Đây là tài nguyên do dự án tạo, không phải file có giấy phép nguồn bên ngoài được tải lại. Quyền sử dụng đầu ra theo điều khoản công cụ của tài khoản dự án; không khẳng định tính độc quyền pháp lý.

File `role-*-source.png` là đầu ra gốc, giữ alpha và chi tiết để tạo bản giao sau. `scripts/prepare_role_art.py` sao chép nguồn và resize nearest-neighbor về128px; không tô/vẽ thêm bằng mã. Bản giao đặt tại `frontend/public/assets/v2/role-*-v2-128.png`. Registry nguồn ở `backend/app/data/role-icons.json`; chạy `scripts/generate_role_registry.py` để cập nhật module TypeScript tương ứng.

24 role cơ bản dùng5 icon v1 (Làng/Tiên Tri/Xạ thủ/Phù thủy/Sói thường) và19 icon mới. V1 giữ nguyên URL; generic/neutral là fallback. Không suy icon mới từ tên role. Khi thu nhỏ, giữ nhãn role/phe bằng chữ: icon không thay thế thông tin cần đọc.

Kiểm tra gallery: `.venv/bin/python scripts/check_rla_art.py`. Ảnh contact sheet và log nằm trong `.local/ux-evidence/rla/`, không đưa vào bộ nguồn được phát hành.

URL build và icon key đã phát hành là bất biến: đổi artwork trong tương lai phải tạo key/URL phiên bản mới (tối đa24 ký tự cho key), giữ alias/key cũ để đọc snapshot, file portable và thư viện đã lưu. Không trỏ lại key cũ sang byte mới. [Manifest giao asset](ASSETS.md) ghi SHA-256 của19 bản build và liên kết nguồn tương ứng.
