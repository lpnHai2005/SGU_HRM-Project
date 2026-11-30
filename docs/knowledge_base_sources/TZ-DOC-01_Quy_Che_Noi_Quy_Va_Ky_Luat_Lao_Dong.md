---
doc_id: "TZ-DOC-01"
title: "Quy chế Nội quy lao động, Tác phong Chuỗi bán lẻ và Kỷ luật nội bộ TechZone"
category: "NOI_QUY"
target_roles: ["EMPLOYEE", "STORE_MANAGER", "HR_MANAGER", "ADMIN", "DIRECTOR"]
effective_date: "2026-01-01"
keywords: ["nội quy", "đi muộn", "đi trễ", "phạt 50000", "ân hạn 15 phút", "đồng phục", "két tiền"]
---

# QUY CHẾ NỘI QUY LAO ĐỘNG, TÁC PHONG CHUỖI BÁN LẺ VÀ KỶ LUẬT NỘI BỘ
*Số: TZ-DOC-01/QĐ-TZ2026 - Ban hành ngày 01/01/2026 bởi Ban Giám Đốc TechZone*

## 1. Khung thời gian làm việc và ca trực chuỗi cửa hàng
- **Ca Sáng:** 08:00 – 16:00 (nghỉ 60 phút, tính 7 giờ công).
- **Ca Chiều:** 13:00 – 21:00 (tính 8 giờ công).
- **Ca Full (toàn thời gian cuối tuần):** 08:00 – 21:00 (nghỉ 120 phút, tính 11 giờ công).
- **Khối Văn phòng Trụ sở (HQ):** Ca hành chính 08:00 – 17:00 (nghỉ 60 phút, tính 8 giờ công) từ Thứ 2 đến Thứ 6, Thứ 7 làm buổi sáng (08:00 – 12:00).

## 2. Tiêu chuẩn tác phong bán lẻ
- Mặc áo polo TechZone đen phối xanh ngọc, quần tây tối màu, đeo thẻ nhân viên có mã QR.
- Tư vấn trung thực theo thông số kỹ thuật chính hãng, thái độ thân thiện và tôn trọng khách hàng.
- Quản lý két tiền mặt tại quầy thu ngân an toàn, bàn giao ca đầy đủ.

## 3. Quy định đi muộn, về sớm và chế tài xử lý
- **Thời gian ân hạn:** 15 phút đầu ca trực (check-in trước hoặc đúng +15 phút tính là Đúng giờ NORMAL, không phạt và không trừ lương).
- **Xử phạt đi muộn (> 15 phút):**
  - Ghi nhận trạng thái `LATE`.
  - Bảng lương dùng ngưỡng và mức khấu trừ được cấu hình, mặc định 15 phút và 50.000 VNĐ mỗi lần vượt ngưỡng.
  - Khi vượt ngưỡng tính lương, tính toàn bộ phút đi muộn theo `Đơn giá giờ * (Số phút trễ / 60)`, với `Đơn giá giờ = Lương HĐ / Công chuẩn của kỳ / Giờ chuẩn ngày`.
- **Về sớm:** Ghi nhận `EARLY` và trừ lương theo số phút về sớm, không áp dụng ân hạn. Vừa muộn vừa sớm ghi nhận `LATE_AND_EARLY`.
- **Vắng không phép:** Không chấm công cả ngày và không có đơn nghỉ bị trừ 1 ngày công.

## 4. Quản lý tài sản và bàn giao ca
- Kiểm đếm máy mẫu trưng bày (Demo Units) và phụ kiện trên kệ vào cuối mỗi ca.
- Mất mát hàng hóa hoặc thâm hụt tiền quỹ do lỗi cá nhân phải bồi hoàn 100% giá trị trong 48 giờ.
