---
doc_id: "TZ-DOC-06"
title: "Quy chế Hợp đồng Lao động, Tiêu chuẩn Bổ nhiệm, Thăng chức và Phân quyền RBAC TechZone"
category: "NHAN_SU"
target_roles: ["EMPLOYEE", "STORE_MANAGER", "HR_MANAGER", "ADMIN", "DIRECTOR"]
effective_date: "2026-01-01"
keywords: ["hợp đồng lao động", "thăng chức", "bổ nhiệm", "rbac", "STORE_MANAGER", "DIRECTOR", "HR_MANAGER", "phụ cấp chức vụ", "cảnh báo hết hạn"]
---

# QUY CHẾ HỢP ĐỒNG LAO ĐỘNG, TIÊU CHUẨN BỔ NHIỆM, THĂNG CHỨC VÀ PHÂN QUYỀN RBAC
*Số: TZ-DOC-06/QĐ-TZ2026 - Ban hành ngày 01/01/2026 bởi Ban Giám Đốc TechZone*

## 1. Các loại hợp đồng lao động
- `PROBATION` (Thử việc): 30 - 180 ngày. Tối đa 180 ngày (6 tháng), thường là 3 tháng hoặc 6 tháng.
- `FIXED_1_YEAR`, `FIXED_2_YEAR`, `FIXED_3_YEAR` (HĐ xác định thời hạn).
- `INDEFINITE` (HĐ không xác định thời hạn).
- Mã hợp đồng: `HD-YYYY-NNNN`. Hợp đồng ghi thời giờ làm việc 40, 44 hoặc 48 giờ/tuần (mặc định 48).
- Vòng đời: `DRAFT`, `ACTIVE`, `EXPIRED`, `TERMINATED`, `CANCELLED`. Hợp đồng quá ngày kết thúc tự chuyển `EXPIRED`.
- Trang Hợp đồng & Biến động nhân sự thống kê hợp đồng sắp hết hạn trong **30 ngày** để tái ký.
- Không gia hạn hợp đồng không xác định thời hạn, không gia hạn thành hợp đồng thử việc.

## 2. Tiêu chuẩn bổ nhiệm và đồng bộ vai trò RBAC
Khi đề xuất thay đổi nhân sự được duyệt, ký phụ lục và đến thời điểm áp dụng:
1. Tự động ghi lịch sử vào `position_histories`.
2. Cập nhật chức vụ, cửa hàng mới trong `employees`.
3. **Đồng bộ quyền:** Khi áp dụng thay đổi chức vụ, hệ thống gỡ vai trò mặc định cũ và thêm vai trò mặc định mới nếu thuộc `EMPLOYEE`, `STORE_MANAGER` hoặc `HR_MANAGER`. `ADMIN` và `DIRECTOR` không được tự cấp.
4. Tự động cập nhật phụ cấp chức vụ và hệ số thưởng lễ trong kỳ lương tiếp theo.

## 3. Phân quyền theo vai trò
- `DIRECTOR`: Duyệt đơn của HR và Admin, xem báo cáo toàn công ty.
- `HR_MANAGER`: Quản lý nhân sự, hợp đồng, duyệt đơn Cấp 2, tính lương.
- `ADMIN`: Quản lý tài khoản, phân quyền, nhật ký, cửa hàng; chỉ xem ở nghiệp vụ.
- `STORE_MANAGER`: Phân ca, duyệt đơn Cấp 1; chỉ xem dữ liệu chi nhánh mình.
- `EMPLOYEE`: Chấm công, nộp đơn, xem lương cá nhân.

## 4. Phụ lục hợp đồng và đề xuất thay đổi nhân sự
- Hợp đồng đã kích hoạt không được sửa trực tiếp điều khoản; thay đổi được ghi bằng phụ lục.
- HR hoặc Giám đốc tạo đề xuất thăng chức, điều chuyển hoặc giáng chức. Điều chuyển được HR duyệt khi tạo; thăng chức và giáng chức cần Giám đốc duyệt; giáng chức cần biên bản đồng ý.
- Sau khi duyệt, phụ lục ở trạng thái DRAFT. HR hoặc Giám đốc tải bản PDF đã ký và kích hoạt. Phụ lục ACTIVE hoặc CANCELLED không được sửa hoặc xóa.
- Ngày hiệu lực phụ lục nằm trong thời hạn hợp đồng. Phụ lục đổi chức vụ hoặc lương có hiệu lực từ đầu tháng. Phụ lục điều chuyển chỉ đổi chi nhánh hoặc phòng ban có thể hiệu lực giữa tháng.
- Với đề xuất thăng chức có ngày nhận chức riêng, hồ sơ và quyền thay đổi từ ngày nhận chức, còn lương mới áp dụng từ ngày đầu tháng sau.
- Phụ lục ACTIVE đến ngày tra cứu được phủ theo từng trường lên hợp đồng gốc; tính lương dùng điều khoản đến cuối kỳ.
- Đề xuất có trạng thái PENDING, APPROVED, SIGNED, APPLIED, REJECTED hoặc CANCELLED. Nhân viên chỉ xem phụ lục của mình; HR và Giám đốc được xem phụ lục nhân viên.
