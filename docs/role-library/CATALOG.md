# Bộ mẫu đề xuất · 24 role và asset

Đây là nội dung **dự kiến**, chưa được thêm vào app. Tên/quy tắc bên dưới là luật mẫu do dự án biên soạn để quản trò chỉnh sửa, không khẳng định mọi cộng đồng chơi giống nhau. Phe, Tiên Tri soi ra, đội, quyền và mô tả đều sửa được trong bản copy. [Kế hoạch triển khai](PLAN.md).

## 1. Danh mục và hướng dẫn biên soạn

Các hàng là tóm tắt để lên việc, không thay mô tả đầy đủ khi phát hành. Mỗi role cần ghi rõ kích hoạt/pha, giới hạn, điều kiện bị động, điều người chơi được biết và ví dụ lời yêu cầu. Hệ thống chỉ hỗ trợ chat/request/quyền hiện có; quản trò xét kết quả bằng tay.

| Key | Role / phe | Chủ động gửi yêu cầu | Soi ra mẫu | Nội dung mẫu cần viết đầy đủ |
| --- | --- | --- | --- | --- |
| village.villager | Dân làng · Làng | Bị động | Thiện | Thảo luận, vote theo quy định phòng; không có hành động chủ động riêng. |
| village.seer | Tiên Tri · Làng | Đêm | Thiện | Mỗi đêm hỏi kết quả soi một người; quản trò trả theo nhãn Soi ra và luật gây nhiễu đã thống nhất, không tự trả bằng backend. |
| village.marksman | Xạ thủ · Làng | Ngày | Không rõ | Đề nghị bắn công khai một lần trong ván; quản trò xác nhận mục tiêu, tiêu hao lượt và thời điểm công bố. |
| village.guardian | Bảo vệ · Làng | Đêm | Thiện | Chọn người bảo vệ; luật mẫu không bảo vệ cùng người hai đêm liền. Quản trò theo dõi, không có validator mục tiêu cứng. |
| village.witch | Phù thủy · Làng | Đêm | Thiện | Một bình cứu/một bình độc mỗi ván; cách biết nạn nhân, dùng cùng đêm và tự cứu ghi rõ trong mô tả mẫu. |
| village.hunter | Thợ săn · Làng | Bị động; trả lời khi quản trò hỏi | Thiện | Khi bị xử lý chết, quản trò hỏi có dùng phát bắn đáp trả không; loại chết nào cho phép phải ghi rõ. Có thể trả lời quản trò khi đã chết. |
| village.elder | Già làng · Làng | Bị động | Thiện | Luật mẫu chịu được một đòn của Sói; quản trò theo dõi lượt chống chịu và tự quyết định ngoại lệ, không tự hồi sinh. |
| village.mayor | Trưởng làng · Làng | Bị động | Thiện | Luật mẫu phiếu có trọng số 2; UI vẫn lưu phiếu gốc của mỗi người. Quản trò đọc tổng hợp và ghi quyết định trọng số thủ công. |
| village.doctor | Bác sĩ · Làng | Đêm | Thiện | Đề nghị cứu một mục tiêu bị thương; luật mẫu hai lượt cứu/ván, không tự cứu. Phân biệt với bảo vệ trước đòn đánh và bình của Phù thủy. |
| village.watchman | Người gác đêm · Làng | Đêm | Thiện | Hỏi số người tác động một mục tiêu; quản trò đối chiếu các hành động mình xử lý, chỉ trả số theo luật đã công bố. |
| village.investigator | Điều tra viên · Làng | Đêm | Thiện | Hỏi hai người cùng hay khác phe; câu trả lời theo luật phòng, không tự truy DB rồi suy ra. |
| village.celebrity | Người nổi tiếng · Làng | Bị động | Thiện | Khi chết có thể được công bố danh tính theo luật mẫu; quản trò chọn công bố/giữ/hẹn, các ngoại lệ ăn thông báo vẫn thủ công. |
| village.matchmaker | Người kết nối · Làng | Đêm | Thiện | Chọn một cặp liên kết ở lượt đầu; hệ quả khi một người chết được ghi rõ và do quản trò áp dụng. Không hứa thêm nhiều đội chat đồng thời. |
| village.knight | Hiệp sĩ · Làng | Bị động; trả lời khi quản trò hỏi | Thiện | Phản đòn khi chết bởi Sói theo luật mẫu; quản trò xác định nguồn chết, đối tượng và thời điểm, không tự suy nguồn từ một lệnh kill. |
| wolf.wolf | Sói thường · Sói | Đêm | Ác | Thảo luận đội Sói, gửi lựa chọn tấn công; quản trò chốt mục tiêu và kết quả. |
| wolf.alpha | Sói đầu đàn · Sói | Đêm | Ác | Có quyền gửi quyết định đội hoặc một lượt tấn công đặc biệt theo mô tả mẫu; không thêm hệ priority/auto-resolve. |
| wolf.cub | Sói con · Sói | Bị động | Ác | Khi chết có thể kích hoạt quyền tấn công bổ sung cho đội; quản trò giữ ghi chú/lượt và áp dụng. Vẫn chat đội theo policy khi sống. |
| wolf.disguised | Sói ngụy trang · Sói | Đêm | Thiện | Thuộc đội Sói nhưng kết quả soi mẫu là Thiện; mọi ngoại lệ về soi role thật ghi vào mô tả. |
| wolf.frost | Sói băng · Sói | Đêm | Ác | Đề nghị đóng băng một mục tiêu một lượt/ván; quản trò đặt hiệu ứng và quyết định các yêu cầu bị chặn. |
| wolf.devourer | Sói ăn xác · Sói | Đêm | Ác | Đề nghị ăn thông báo của nạn nhân theo điều kiện mẫu; quản trò giữ/bỏ công bố, không tự phát tin chết hoặc đổi public status. |
| neutral.jester | Kẻ chán đời · Trung lập | Bị động | Không rõ | Điều kiện thắng mẫu là bị làng treo cổ qua quyết định vote; quản trò phân biệt với chết do role/đêm và chốt kết quả. |
| neutral.killer | Sát nhân · Trung lập | Đêm | Ác | Đề nghị tấn công riêng; điều kiện thắng và thứ tự xét do quản trò đặt. Không vào đội Sói mặc định. |
| neutral.survivor | Kẻ sống sót · Trung lập | Đêm | Không rõ | Đề nghị dùng một trong hai lượt tự bảo hộ; mục tiêu thắng sống tới cuối, các trường hợp đồng thắng được viết rõ. |
| neutral.arsonist | Kẻ phóng hỏa · Trung lập | Đêm | Ác | Đánh dấu hoặc kích hoạt nhiều mục tiêu; viết yêu cầu tự do, quản trò theo dõi dấu/giới hạn và chốt ảnh hưởng cùng lượt. |

### Mặc định dữ liệu

- Mỗi loại có `quantity=0` trong danh mục đầy đủ. Tổng24 không có nghĩa một ván cần24 người hoặc phát tất cả role. Chọn số bản/ứng viên trước phân role; có thể thêm preset số bản ở đợt sau nếu có nhu cầu, không ép tỷ lệ phe.
- Role chủ động: `request_phases` theo bảng, chủ động chat quản trò cùng pha, được trả lời; mặc định không gửi khi chết.
- Role bị động: `request_phases=[]`, `request_when_dead=false`, không chủ động mở chat quản trò; được trả lời khi quản trò mở trước. Thợ săn/Hiệp sĩ có quyền trả lời khi chết theo mô tả, không biến thành quyền gửi yêu cầu chủ động.
- Sáu role Sói mặc định đội `Sói`; Làng/Trung lập không có đội. Đội vẫn là cấu hình độc lập với phe, không suy chỉ từ tên.
- Vote, kill/revive, effects, thông báo và điều kiện thắng không có mã xử lý riêng trong bộ mẫu. Kiểm tra role bị động, trọng số vote, hỏi số lượng và ăn thông báo bằng luồng quản trò hiện có.
- Bốn mẫu cũ vẫn tìm được theo key/alias. Không sửa ngược snapshot/role của phòng đã nạp bản trước khi nâng catalog.

## 2. Ma trận art · 5 dùng lại +19 tạo mới

Giữ phong cách huyền bí tối màu; nền trong suốt, silhouette khác nhau, nhìn được trên nền xám. Màu phe chỉ bổ trợ badge có chữ. Mỗi icon có PNG nguồn và bản build128×128 tối ưu; kiểm tra hiển thị24/32/48 px. Key nội dung role tách khỏi key/version ảnh; đổi ảnh dùng version/URL mới.

| Role | Hình nhận diện | Nguồn / nhóm thực hiện |
| --- | --- | --- |
| Dân làng | Nhà/làng nhỏ | Dùng lại `role-village-v1-128.png` |
| Tiên Tri | Cầu/quầng sáng soi | Dùng lại `role-seer-v1-128.png` |
| Xạ thủ | Nỏ/cung | Dùng lại `role-hunter-v1-128.png` |
| Phù thủy | Bình thuốc | Dùng lại `role-potion-v1-128.png` |
| Sói thường | Đầu Sói đỏ | Dùng lại `role-wolf-v1-128.png` |
| Bảo vệ | Khiên và ánh sáng bảo hộ | Mới · A1 / RLA.2 |
| Thợ săn | Bẫy săn, khác silhouette nỏ | Mới · A1 / RLA.2 |
| Sói đầu đàn | Đầu Sói cùng vương miện | Mới · A1 / RLA.2 |
| Sói ngụy trang | Mặt nạ và mắt Sói | Mới · A1 / RLA.2 |
| Kẻ chán đời | Mặt nạ hề nứt | Mới · A1 / RLA.2 |
| Sát nhân | Dao găm và bóng người | Mới · A1 / RLA.2 |
| Già làng | Gậy gỗ và vòng năm cổ thụ | Mới · A2 / RLA.3 |
| Trưởng làng | Ấn/lệnh làng | Mới · A2 / RLA.3 |
| Bác sĩ | Túi cứu thương, khác bình thuốc | Mới · A2 / RLA.3 |
| Người gác đêm | Đèn lồng và tháp canh | Mới · A2 / RLA.3 |
| Sói băng | Hàm Sói và tinh thể băng | Mới · A2 / RLA.3 |
| Kẻ sống sót | Áo choàng và đèn nhỏ | Mới · A2 / RLA.3 |
| Điều tra viên | Kính soi và hai dấu chân | Mới · A3 / RLA.6 |
| Người nổi tiếng | Huy hiệu hình sao và khăn choàng | Mới · A3 / RLA.6 |
| Người kết nối | Hai vòng nối, không nhầm reaction tim | Mới · A3 / RLA.6 |
| Hiệp sĩ | Giáp và kiếm, khác khiên Bảo vệ | Mới · A3 / RLA.6 |
| Sói con | Dấu chân nhỏ và trăng | Mới · A3 / RLA.6 |
| Sói ăn xác | Hàm Sói và dấu vết bị xóa | Mới · A3 / RLA.6 |
| Kẻ phóng hỏa | Đuốc và giọt dầu | Mới · A3 / RLA.6 |

Generic và neutral hiện có giữ làm fallback, không tính là bốn icon riêng của Trung lập. Nếu một bản mới chưa đạt chất lượng, dùng fallback trong khi phát triển nhưng chưa tick art tương ứng hoàn thành.

### Yêu cầu bàn giao asset

- Registry có key/version/URL/size/fallback rõ; duy trì alias cũ, không cần thêm một nhánh if theo tên role cho mỗi hình mới.
- File có nguồn/prompt/ngày tạo/quyền dùng hoặc giấy phép; không dùng lại hình thương mại của Goose Goose Duck/Discord/game khác. Không gắn tên người giữ role, user ID hoặc trạng thái phân role kín trong URL công khai.
- Review theo nhóm: các icon Bảo vệ–Hiệp sĩ, Phù thủy–Bác sĩ, Xạ thủ–Thợ săn và các Sói khác nhau phải nhận diện được khi thu nhỏ; icon của role ngụy trang không tự tiết lộ assignment cho người chưa được phép xem.
- Lazy-load trong danh mục; không khiến trang chủ/Chat tải19 icon mới trước khi dùng. Thiếu file/key/ảnh lỗi có fallback và tên chữ; không ảnh hưởng nút thao tác.
- Không tạo thêm art nền lớn cho home. Icon thao tác thư viện dùng SVG theo hệ hiện có, luôn có nhãn/tooltip và focus.
