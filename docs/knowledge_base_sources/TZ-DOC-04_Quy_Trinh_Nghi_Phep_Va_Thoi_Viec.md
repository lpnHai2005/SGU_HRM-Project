---
doc_id: "TZ-DOC-04"
title: "Quy trình Quản lý Nghỉ phép, Thai sản, Nghỉ việc và Phê duyệt Trực tuyến 2 Cấp TechZone"
category: "NGHI_PHEP"
target_roles: ["EMPLOYEE", "STORE_MANAGER", "HR_MANAGER", "ADMIN", "DIRECTOR"]
effective_date: "2026-01-01"
keywords: ["nghỉ phép", "đơn từ", "duyệt 2 cấp", "phép năm", "nghỉ ốm", "thai sản", "thôi việc", "minh chứng", "no self approval", "thu hồi đơn"]
---

# QUY TRÌNH QUẢN LÝ NGHỈ PHÉP, THAI SẢN, NGHỈ VIỆC VÀ PHÊ DUYỆT TRỰC TUYẾN 2 CẤP
*Số: TZ-DOC-04/QĐ-TZ2026 - Ban hành ngày 01/01/2026 bởi Ban Giám Đốc TechZone*

## 1. Danh mục đơn nghỉ phép trên web

Hệ thống tính thai sản theo ngày lịch. Các loại nghỉ khác bỏ Chủ nhật và ngày lễ. Phép năm được kiểm tra theo số dư. Giới hạn của các loại còn lại được kiểm tra trên từng đơn.

1. **`PHEP_NAM` (Nghỉ phép năm):** 12 ngày/năm (+1 ngày cho mỗi 5 năm thâm niên), hưởng 100% lương, trừ vào số dư phép năm.
2. **`VIEC_RIENG` (Nghỉ việc riêng):** Hưởng 100% lương, tối đa 3 ngày (kết hôn, tang chế). Bắt buộc chặn nếu nộp > 3 ngày.
3. **`KHONG_LUONG` (Nghỉ không hưởng lương)** có giới hạn cấu hình 15 ngày mỗi đơn. Bảng lương khấu trừ theo đơn giá ngày.
4. **`NGHI_OM` (Nghỉ ốm)** có giới hạn cấu hình 30 ngày mỗi đơn. Bảng lương ghi nhận ngày nghỉ ốm là ngày không hưởng lương. Đơn cần tệp minh chứng y tế.
5. **`THAI_SAN` (Nghỉ thai sản)** có giới hạn cấu hình 180 ngày lịch mỗi đơn và cần tệp minh chứng. Hồ sơ chuyển `ON_LEAVE` trong thời gian nghỉ đã duyệt. Hệ thống bỏ qua phiếu lương khi đơn đã duyệt bao trọn kỳ lương.

## 2. Quy trình phê duyệt 2 cấp (2-Level Approval)
- **Cấp 1 - Cửa hàng trưởng (STORE_MANAGER):** Duyệt sơ bộ trong vòng 24h để bố trí đổi ca showroom.
- **Cấp 2 - Trưởng phòng Nhân sự (HR_MANAGER):** Phê duyệt chính thức trên hệ thống.
- **Quyền HR duyệt thẳng:** HR có quyền duyệt thẳng Cấp 2 ngay từ trạng thái `PENDING`.

## 3. Nguyên tắc chống xung đột lợi ích (No Self-Approval)
- Cửa hàng trưởng tuyệt đối không tự duyệt đơn của mình.
- Đơn của CHT không qua Cấp 1, do Trưởng phòng Nhân sự duyệt.
- Đơn của HR/Admin chỉ do Giám đốc (`DIRECTOR`) duyệt; Giám đốc chỉ duyệt đơn của hai nhóm này.

## 4. Hủy đơn, Thu hồi phê duyệt & Hoàn phép năm (Revocation)
- Nhân viên chỉ tự hủy được đơn ở trạng thái `PENDING`.
- Trưởng phòng Nhân sự và Giám đốc có quyền thu hồi đơn đã duyệt (`HR_APPROVED` -> `REJECTED`) kèm lý do; đơn của HR/Admin chỉ do Giám đốc thu hồi. Admin không duyệt hoặc thu hồi đơn.
- Hệ thống hoàn lại số ngày phép năm đã trừ. Với đơn thai sản, hồ sơ hoàn nguyên về `ACTIVE`.

## 5. Quy trình thôi việc gắn với hợp đồng
- Nhân viên tự nộp tại **Đơn từ của tôi > Đơn thôi việc**, chọn hợp đồng `ACTIVE` của mình. Hệ thống yêu cầu ngày làm việc cuối dự kiến ít nhất một tháng lịch sau ngày nộp. Chỉ rút được đơn tự nộp khi còn `PENDING`.
- HR hoặc Giám đốc cũng có thể nhập đơn cho nhân viên. Mỗi nhân viên chỉ có một đơn chờ duyệt.
- Trạng thái: `PENDING`, `APPROVED`, `REJECTED`, `CANCELLED`. Đơn của HR/Admin chỉ do Giám đốc duyệt.
- Ngày làm việc cuối cùng là hôm nay hoặc đã qua: chuyển `RESIGNED`, khóa tài khoản và chấm dứt hợp đồng ngay; ngày trong tương lai: thực hiện khi bấm Hoàn tất thủ tục thôi việc.
