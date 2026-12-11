# File bộ role · schema1

Xuất ZIP là cách mang đủ bộ sang danh tính hoặc máy khác. File có một `roles.json` UTF-8 ở gốc và ảnh tĩnh trong `assets/`. JSON đơn lẻ chỉ dùng icon builtin; khi bộ có icon riêng, người dùng phải xác nhận thay bằng generic trước khi xuất JSON. Không chép UUID ảnh cá nhân vào file rồi đòi phiên khác truy cập.

Envelope bắt buộc `format: "werewolf.roles"`, `schema_version: 1`, `name`, `roles`, `distribution_preferences`; `description` và `assets` có thể rỗng. Tên bộ1–40 ký tự sau trim/NFC; description tối đa1000. Tổng manifest sau serialize tối đa1 MiB, kể cả khi lưu trực tiếp qua editor, để mọi bộ đã lưu đều xuất/nhập lại được. ZIP tối đa34 MiB, tổng giải nén thực tế33 MiB, tối đa101 entry: một manifest và100 ảnh. Mỗi ảnh ≤1 MiB và512×512, PNG/WebP/JPEG tĩnh, tổng ảnh chuẩn hóa/bộ32 MiB. Ảnh được chuẩn hóa PNG/xóa metadata trước khi lưu.

Một role cần local `key` duy nhất (`A–Z`, `a–z`, số, `.`, `_`, `-`, tối đa80), `name`, `description`, `faction_label`, `seer_result`, `role_kind`, `request_phases`, `request_when_dead`, `host_contact`, `icon`. Text của role giữ trần80/4000 như form. `quantity`0–30; `team_chat_label` có thể null. Tên role không trùng sau trim/NFC/casefold. Không có trường loại skill hoặc số mục tiêu: ghi luật/điều kiện/giới hạn trong mô tả.

- `role_kind`: `active` hoặc `passive`. Role passive không có request phase, không request khi chết và không tự mở chat quản trò.
- `request_phases`: các giá trị không lặp trong `day`, `night`.
- `host_contact`: khai báo đủ bốn trường `can_initiate` (boolean), `initiate_phases` (day/night), `reply_allowed` (boolean), `when_dead` (boolean). Không tự điền quyền thiếu hoặc chuyển chuỗi `"false"` thành quyền.
- `icon`: `{ "kind": "builtin", "key": "seer" }` hoặc `{ "kind": "asset", "key": "my-seer" }`. Builtin key phải có trong registry đang phát hành. Không có `icon_id`, URL ngoài, mã thực thi, HTML được thực thi hoặc ID user/phòng/assignment.
- `assets`: các mục `{ "key": "my-seer", "path": "assets/my-seer.png", "content_type": "image/png" }`. Key/path duy nhất; mọi asset đều phải được role tham chiếu. Không có file thừa, đường dẫn tuyệt đối/`..`, symlink, ZIP lồng hoặc tệp mã hóa.
- `distribution_preferences`: `{ "mode": "random", "candidate_keys": [] }` hoặc mode`draft` với local key của các role trong kho. Không chia quota phe hoặc tự bắt đầu phân role. Copy vào phòng sẽ ánh xạ key sang ID mới.

Ví dụ một role bị động:

```json
{
  "format": "werewolf.roles",
  "schema_version": 1,
  "name": "Bộ thử",
  "description": "Quản trò chốt kết quả thủ công.",
  "roles": [{
    "key": "village.villager",
    "name": "Dân làng",
    "description": "Thảo luận và vote theo luật phòng. Không chủ động gửi yêu cầu role.",
    "faction_label": "Làng",
    "seer_result": "Thiện",
    "team_chat_label": null,
    "quantity": 2,
    "role_kind": "passive",
    "request_phases": [],
    "request_when_dead": false,
    "host_contact": {
      "can_initiate": false,
      "initiate_phases": [],
      "reply_allowed": true,
      "when_dead": false
    },
    "icon": {"kind": "builtin", "key": "village"}
  }],
  "distribution_preferences": {"mode": "random", "candidate_keys": []},
  "assets": []
}
```

Import luôn qua xem trước, chưa ghi bộ/icon vào kho chính. Bản xem trước giữ15 phút, một bản/người; có thể đóng/reload rồi mở lại wizard để tiếp tục. Lưu thành bộ mới hoặc chọn bộ cá nhân để thay toàn bộ, xem thay đổi và xác nhận. Tên giống nhau không tự ghi đè; dùng expected revision để phát hiện hai tab sửa cùng lúc. Lỗi role/ảnh/quota/phiên làm rollback toàn bộ, không nhập từng dòng hợp lệ. Mất ACK giữ request ID để gửi lại cùng lệnh; server trả kết quả đã ghi.
