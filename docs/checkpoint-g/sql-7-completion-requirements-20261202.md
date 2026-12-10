# Yêu cầu nghiệm thu SQL.7 / B4-C

Đợt tự động đã đóng theo giới hạn thời gian; **mục tiêu kỹ thuật SQL.7/G.5 vẫn chưa hoàn thành**. Đây là điều kiện cần giữ khi tiếp tục, không phải yêu cầu tự chạy lại phép đo trong đợt dọn dẹp. [Báo cáo hiện hành](SQL_CONNECTION_REPORT_20261210.md) ghi nguồn và cấu hình đã nghiệm thu.

| Yêu cầu | Bằng chứng / hiện trạng |
| --- | --- |
| Đúng nguồn, runtime và ngân sách | Backend 241db6 / SDK 8fb1 / UI 254; PG 14.25, API 8 × 20, 176/197 slot. Đổi nguồn/config phải renew proof/cohort. |
| Hành vi và phục hồi | 290 backend/schema; proof 21 recovery, 19 Chromium, 30 kiểm tra proof. |
| Sáu prerequisite | Hai cỡ 2 × 6 và 4 × 8, mỗi cỡ 2 normal + 1 profiled/70 giây: đã đạt. |
| 50 người | 2 × 25, 120 giây/mode: đã đạt. |
| 100 người | 4 × 25, 180 giây/mode: đã đạt. |
| 250 người | 10 × 25, 300 giây/mode: chưa đo hiện hành. |
| 500 người | 20 × 25, 600 giây/mode, 520 protocol socket + 2 browser: chưa đo hiện hành. |
| Lặp 500 | Normal 600 giây mới cùng nguồn/cấu hình và tham chiếu profiler đã đạt: chưa đo. |
| Kiểm toán đầy đủ | Cần admission/retention và đối soát DOM/heap/socket/CPU/RSS/FD tương ứng các nấc còn lại. |

| Gate áp dụng tại mỗi cohort | Điều kiện bắt buộc |
| --- | --- |
| Người dùng |Normal renderP99≤2000ms,hostHTTPP95≤500ms; đủ mẫu riêng mỗi lượt, không trung bình percentile |
| Chờ DB |Profiled conditionalblockedqueueP95≤50ms hoặcN0; N0 làkhôngphátsinhchờ, không ghiP95=0; táchcreation/checkout/hold/SQL |
| Tính đúng |Đủ12nhóm; khôngHTTP/feed/page/SQL/poolerrors, mất/trùng/sai nguồn hoặc sai audience; outbox/journal/recipient/recovery đối soát vàcleanup đúng |
| Fidelity bộ phát |Admission trước tăng tải và current-generator của từngnormal/profiled; CPUparent/child<0.80,loop/clientqueue/cadence/coverage và lịchhuman đúng; không dùng máy phát nghẽn kết luận servercapacity |
| Dữ liệu đo |TừngPID/API/HTTPchild córaw đủn=sampled=len(samples), không truncation/skipseries; gộpraw có trọng số, giữmọi lượt lỗi và nguồn/phase |
| Tài nguyên |CPU/RSS/FD củaAPI/runner/HTTPchild/Redis/outbox/PG/proxy, đối chiếu số actor/socket thực; retentionpreflight2×margin vàactualcap1m/metric/PID |
| Tiếp tục đúnggate |Prerequisite liền trước đạt và cùngprofile/cadence/source/settings/topology; mọi thay đổi phải lập contract trước; proof/admission/sidecarhash đúng |
| Bảo toàn dự án |WEB_PLAN.md/CHECKLIST.md vẫn gitignored; không ghi đèraw/giảđịnh lượt lỗi đã đạt; không thay cấu hình production hoặc cam kết4CPU từ máy đo20CPU |

Khi từng nấc có kết quả, kiểm tra cả contract, raw/sidecar, code assessor có bao phủ gate, báo cáo và hash của chính các file đó. Green flag hoặc tênfile không tự là bằng chứng. Chỉ đánh dấu SQL.7/B4-C khi đủ cả chuỗi; G.5 tổng còn phải kiểm toán các yêu cầu liên quan. Pilot, thiết bị thật vàG.2/G.6 không được suy ra từ benchmarklocal.

Lịch sử theo từng vòng thử đã chuyển vào [kho lưu trữ](ARCHIVE.md).
