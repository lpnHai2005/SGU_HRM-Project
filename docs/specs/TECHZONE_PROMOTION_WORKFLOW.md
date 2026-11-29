# Thăng chức / Điều chuyển có duyệt + Phụ lục hợp đồng

> Trạng thái: **P0–P4 đã làm xong (2026-11-29)**; migration P1 đã áp dụng lên DB · Ngày: 2026-11-29
>
> P0 trên endpoint hiện tại (`promote_employee`): bắt buộc HĐ/trạng thái hợp lệ (#2), chặn HR đổi Giám đốc/BGD (#3), không xoá sạch role (#4), đồng bộ `stores.manager_employee_id` + chặn 2 CHT/CHT không cửa hàng (#7), ghi `audit_logs` (#8), số quyết định bắt buộc + không trùng + giới hạn độ dài (#9).
> Tạm thời `ON_LEAVE` bị chặn vì P0 chưa có ngày hiệu lực; sẽ mở ở P2 theo mục 9.2.
>
> P1 = `backend/migrations/20261129_promotion_requests_and_contract_amendments.sql` (xem mục 4). Áp dụng bằng
> `python scripts/apply_promotion_amendments.py` (mặc định chạy thử + rollback, thêm `--apply` để ghi thật).
> Kiểm thử hành vi: `tests/test_promotion_amendments_postgres.py` (cần `PROMOTION_TEST_DATABASE_URL`).
>
> **Lệch so với bản plan ban đầu:** phụ cấp / hệ số chức danh trong payroll lấy theo chức vụ *tại kỳ lương*
> (`fn_employee_position_at`, dựa trên `position_histories`), KHÔNG lấy `contracts.position_id` như plan ghi,
> vì dữ liệu thật có hợp đồng lệch chức vụ so với hồ sơ nhân viên nên đổi sang `contracts.position_id` sẽ làm đổi lương hiện có.

## 1. Hiện trạng và vấn đề

Logic hiện tại: `POST /employees/promotions` → `promote_employee` (`backend/app/api/v1/endpoints/employees.py`).
HR bấm là cập nhật `employees.position_id/store_id/department_id` ngay.

| # | Vấn đề | Mức |
|---|--------|-----|
| 1 | HR tự quyết, không có bước duyệt | Nghiệp vụ |
| 2 | Không kiểm tra hợp đồng / trạng thái: thăng được NV thử việc, chưa có HĐ, đã nghỉ việc | Nghiệp vụ |
| 3 | HR đổi được chức vụ của Giám đốc (chỉ chặn *đích* là DIRECTOR, không chặn *người bị đổi*) | Phân quyền |
| 4 | Thăng lên STORE_MGR xoá **toàn bộ** `user_roles` của user | Bug |
| 5 | Hợp đồng không đổi theo chức vụ mới → hồ sơ ≠ hợp đồng, lương có thể ngoài khung chức vụ | Dữ liệu |
| 6 | Hiệu lực luôn là `CURRENT_DATE`; payroll lấy phụ cấp theo `e.position_id` hiện tại → thăng ngày 28 hưởng phụ cấp mới cả tháng; tính lại tháng cũ cũng ra phụ cấp mới | Lương |
| 7 | Không đồng bộ `stores.manager_employee_id`; 1 cửa hàng có thể có 2 CHT; thăng CHT khi không có cửa hàng | Dữ liệu |
| 8 | Không ghi `audit_logs` | Quy ước |
| 9 | Số quyết định mặc định `QĐ-BN-2026`, không bắt buộc/không unique; `position_histories` không lưu phòng ban | Dữ liệu |

## 2. Nguyên tắc về hợp đồng

**Hợp đồng đã ACTIVE là bất biến.** Hiện tại code đã đúng điều này: `PUT /contracts/{id}` chỉ cho sửa khi `DRAFT`.
Vì vậy khi thăng chức/điều chuyển, **không sửa hợp đồng gốc**.

### Phương án đã cân nhắc

| Phương án | Cách làm | Đánh giá |
|-----------|----------|----------|
| A. Sửa thẳng HĐ ACTIVE | UPDATE `position_id`, `basic_salary` | ❌ Phá tính bất biến, mất lịch sử, sai pháp lý |
| B. Chấm dứt HĐ cũ + ký HĐ mới | Dùng luồng `terminate` + `create` có sẵn | ❌ Thăng chức không phải chấm dứt HĐ; tính sai số lần ký HĐ xác định thời hạn (BLLĐ 2019 Đ.20: tối đa 2 lần, lần 3 phải không xác định thời hạn); làm trạng thái NV bị đồng bộ lại; lịch sử HĐ rối |
| **C. Phụ lục hợp đồng** | HĐ gốc giữ nguyên; tạo **phụ lục** ghi điều khoản mới + ngày hiệu lực | ✅ **Chọn.** Đúng BLLĐ 2019 Đ.22 (sửa đổi nội dung HĐ bằng phụ lục), giữ lịch sử đầy đủ, HĐ gốc bất biến |

### Thiết kế phụ lục

- Bảng mới `contract_amendments`, gắn với một hợp đồng (`contract_id`), mã `PL-YYYY-NNNN`.
- Phụ lục chỉ ghi **các điều khoản thay đổi**: `position_id`, `department_id`, `store_id` (địa điểm làm việc), `basic_salary`, `insurance_salary`, `effective_date`.
- Vòng đời: `DRAFT → ACTIVE` (hoặc `CANCELLED`). **Phụ lục ACTIVE cũng bất biến** như hợp đồng. Muốn đổi tiếp thì lập phụ lục mới.
- **Điều khoản hiệu lực** tại ngày D = hợp đồng gốc ⊕ các phụ lục ACTIVE có `effective_date <= D` (phụ lục mới nhất thắng, theo từng trường).
- `effective_date` **bắt buộc là ngày 1 của tháng** (đầu kỳ lương) → không phải chia tỷ lệ lương trong tháng. Payroll vẫn chỉ cần một bộ điều khoản cho mỗi kỳ.
- Khi HĐ gốc hết hạn / chấm dứt / huỷ → phụ lục `DRAFT` của nó tự `CANCELLED`.
- **Gia hạn (`renew`)**: HĐ mới phải kế thừa *điều khoản hiệu lực* (gốc + phụ lục), không phải điều khoản gốc. Cần sửa `renew_contract` dùng hàm điều khoản hiệu lực.
- PDF phụ lục: sinh tương tự `generate-pdf` của hợp đồng (mẫu "Phụ lục hợp đồng lao động số …").

### Payroll đọc điều khoản hiệu lực

- Sửa `fn_payroll_contract(employee_id, p_start, p_end)` (giữ nguyên chữ ký, vẫn trả `SETOF contracts`): lấy HĐ như cũ, rồi **phủ** `basic_salary`, `insurance_salary`, `position_id`, `department_id` bằng phụ lục ACTIVE mới nhất có `effective_date <= p_end`.
- Thủ tục lương lấy phụ cấp / hệ số chức danh theo `fn_employee_position_at(employee_id, cuối_kỳ)` thay vì `e.position_id`: nếu sau kỳ đó còn lần đổi chức vụ trong `position_histories` thì lấy chức vụ cũ của lần đổi sớm nhất, ngược lại là chức vụ hiện tại. Như vậy tính lại tháng cũ vẫn ra đúng chức vụ của tháng đó. Vấn đề #6 được giải (khi P2 áp dụng thay đổi vào ngày 1 của tháng).
- Hệ quả đã biết: lịch sử đổi chức vụ có sẵn (nhân viên #5, 7 → 4, hiệu lực 2026-11-18) khiến lương các kỳ trước tháng 11 của người này, khi tính lại, dùng phụ cấp chức vụ cũ (kỳ 2026-07: phụ cấp 4.000.000 → 2.500.000).

## 3. Quy trình mới

### Loại đề xuất (hệ thống tự xác định, người dùng không chọn)

| Loại | Khi nào | Ai duyệt | Điều kiện HĐ |
|------|---------|----------|--------------|
| `TRANSFER` – Điều chuyển | Giữ chức vụ **và** giữ lương, chỉ đổi cửa hàng / phòng ban | HR_MANAGER (đề xuất do HR_MANAGER/DIRECTOR tạo được **duyệt luôn khi tạo**) | Có HĐ ACTIVE bất kỳ, **kể cả thử việc** (phụ lục gắn vào HĐ thử việc) |
| `PROMOTION` – Thăng chức | Đổi chức vụ hoặc tăng lương | DIRECTOR | Bắt buộc HĐ chính thức |
| `DEMOTION` – Giáng chức | Đổi chức vụ có lương mới **thấp hơn** lương hiện tại | DIRECTOR | Bắt buộc HĐ chính thức + **bắt buộc đính kèm biên bản đồng ý của nhân viên** |

### Luồng

```
HR tạo đề xuất ──► PENDING ──(Giám đốc duyệt)──► APPROVED ──(HR tải bản ký, kích hoạt phụ lục)──► SIGNED ──(đến ngày hiệu lực)──► APPLIED
                     │                    │
                     │                    └─(Giám đốc từ chối)──► REJECTED
                     └─(người tạo huỷ)──► CANCELLED
```

1. **Đề xuất** (HR_MANAGER hoặc DIRECTOR): chọn chức vụ / phòng ban / cửa hàng mới, **lương đề xuất**, **ngày hiệu lực** (ngày 1 của tháng sau trở đi), **số quyết định** (bắt buộc, unique), lý do, file đính kèm (bắt buộc với `DEMOTION`).
2. **Duyệt** theo bảng loại ở trên: duyệt → hệ thống tự tạo phụ lục `DRAFT` + sinh PDF; từ chối → bắt buộc nhập lý do.
   - `TRANSFER` và mọi đề xuất do chính DIRECTOR tạo: duyệt luôn khi tạo (vẫn sinh phụ lục và audit).
3. **Ký phụ lục** (HR): in phụ lục, ký giấy, tải bản scan và kích hoạt → phụ lục `ACTIVE`, đề xuất `SIGNED`. **Không** có bước nhân viên xác nhận trên app.
4. **Áp dụng** khi tới `effective_date` (cron hằng ngày trong `contract_cron`, và chạy ngay khi kích hoạt nếu ngày hiệu lực đã tới). Trong **một transaction**:
   - cập nhật `employees.position_id / department_id / store_id`;
   - ghi `position_histories` (có thêm phòng ban cũ/mới + `promotion_request_id`);
   - `sync_transfer_schedules` chuyển lịch từ ngày hiệu lực;
   - đồng bộ role: **chỉ thêm/gỡ `STORE_MANAGER`**, không đụng role khác; không còn role nào thì gán `EMPLOYEE`;
   - đồng bộ `stores.manager_employee_id` (gán cửa hàng mới, gỡ khỏi cửa hàng cũ);
   - ghi `audit_logs`;
   - đề xuất → `APPLIED`.

### Điều kiện để được tạo đề xuất (kiểm tra cả lúc tạo và lúc duyệt/áp dụng)

- Không tự đề xuất cho chính mình.
- HR_MANAGER không được đề xuất cho người đang giữ chức vụ `DIRECTOR` / ở phòng `BGD`, và không được đưa ai vào đó (giữ `_ensure_can_assign`, bổ sung kiểm tra người bị đổi).
- Trạng thái nhân viên:
  - `ACTIVE`: được mọi loại.
  - `PROBATION`: chỉ được `TRANSFER`.
  - `ON_LEAVE` (nghỉ dài hạn/thai sản): được tạo, nhưng `effective_date` phải **sau ngày kết thúc** kỳ nghỉ dài hạn đang hiệu lực (đơn nghỉ `HR_APPROVED`).
  - `RESIGNED`, `TERMINATED`: chặn.
- Hợp đồng ACTIVE còn hiệu lực tới ngày hiệu lực của đề xuất (`end_date IS NULL OR end_date >= effective_date`); với `PROMOTION` / `DEMOTION` hợp đồng đó phải là **hợp đồng chính thức** (`contract_type <> 'PROBATION'`).
- `DEMOTION` bắt buộc có `attachment_url` (biên bản đồng ý của nhân viên).
- Không có đơn thôi việc đang chờ / đã duyệt (`resignation_requests`).
- Không có đề xuất khác của cùng nhân viên đang `PENDING / APPROVED / SIGNED`.
- Lương đề xuất nằm trong `[base_salary_min, base_salary_max]` của chức vụ mới.
- Chức vụ mới là `STORE_MGR` → bắt buộc có cửa hàng, và cửa hàng đó chưa có CHT (hoặc CHT hiện tại có đề xuất chuyển đi cùng ngày hiệu lực).
- Chức vụ `is_store_role` → bắt buộc có cửa hàng; chức vụ khối văn phòng → cửa hàng = NULL.

## 4. Thay đổi dữ liệu

Migration `backend/migrations/20261129_promotion_requests_and_contract_amendments.sql`:

```sql
CREATE TABLE promotion_requests (
  request_id         SERIAL PRIMARY KEY,
  employee_id        INT NOT NULL REFERENCES employees(employee_id),
  contract_id        INT NOT NULL REFERENCES contracts(contract_id),   -- HĐ ACTIVE tại thời điểm đề xuất
  request_type       VARCHAR(20) NOT NULL CHECK (request_type IN ('TRANSFER','PROMOTION','DEMOTION')),
  old_position_id    INT REFERENCES positions(position_id),
  new_position_id    INT NOT NULL REFERENCES positions(position_id),
  old_department_id  INT REFERENCES departments(department_id),
  new_department_id  INT REFERENCES departments(department_id),
  old_store_id       INT REFERENCES stores(store_id),
  new_store_id       INT REFERENCES stores(store_id),
  old_basic_salary   NUMERIC(15,2),
  new_basic_salary   NUMERIC(15,2) NOT NULL,
  new_insurance_salary NUMERIC(15,2),
  effective_date     DATE NOT NULL CHECK (EXTRACT(DAY FROM effective_date) = 1),
  decision_number    VARCHAR(50) NOT NULL UNIQUE,
  reason             TEXT NOT NULL,
  attachment_url     VARCHAR(500),
  status             VARCHAR(20) NOT NULL DEFAULT 'PENDING'
                     CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED','SIGNED','APPLIED')),
  requested_by       INT NOT NULL REFERENCES users(user_id),
  requested_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  reviewed_by        INT REFERENCES users(user_id),
  reviewed_at        TIMESTAMPTZ,
  rejection_reason   TEXT,
  applied_at         TIMESTAMPTZ,
  CHECK (request_type <> 'DEMOTION' OR attachment_url IS NOT NULL)
);
-- Mỗi nhân viên chỉ 1 đề xuất đang mở
CREATE UNIQUE INDEX uq_promotion_open ON promotion_requests(employee_id)
  WHERE status IN ('PENDING','APPROVED','SIGNED');

CREATE TABLE contract_amendments (
  amendment_id       SERIAL PRIMARY KEY,
  amendment_number   VARCHAR(20) NOT NULL UNIQUE,                 -- PL-YYYY-NNNN
  contract_id        INT NOT NULL REFERENCES contracts(contract_id),
  promotion_request_id INT REFERENCES promotion_requests(request_id),
  position_id        INT REFERENCES positions(position_id),
  department_id      INT REFERENCES departments(department_id),
  store_id           INT REFERENCES stores(store_id),
  basic_salary       NUMERIC(15,2),
  insurance_salary   NUMERIC(15,2),
  effective_date     DATE NOT NULL CHECK (EXTRACT(DAY FROM effective_date) = 1),
  status             VARCHAR(20) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','ACTIVE','CANCELLED')),
  file_url           VARCHAR(500),
  signed_date        DATE,
  created_by INT REFERENCES users(user_id), created_at TIMESTAMPTZ DEFAULT now(),
  activated_by INT REFERENCES users(user_id), activated_at TIMESTAMPTZ
);

ALTER TABLE position_histories
  ADD COLUMN IF NOT EXISTS old_department_id INT REFERENCES departments(department_id),
  ADD COLUMN IF NOT EXISTS new_department_id INT REFERENCES departments(department_id),
  ADD COLUMN IF NOT EXISTS promotion_request_id INT REFERENCES promotion_requests(request_id);
```

Kèm theo:
- **Trigger chặn sửa** `contract_amendments` khi `OLD.status = 'ACTIVE'` (chỉ cho ACTIVE → không đổi gì). Nên thêm trigger tương tự cho `contracts` ACTIVE ở các cột điều khoản (`basic_salary`, `insurance_salary`, `position_id`, `department_id`, `contract_type`, `start_date`) để bất biến được bảo vệ ở tầng DB, không chỉ ở API.
- `CREATE OR REPLACE FUNCTION fn_payroll_contract(...)` phủ điều khoản phụ lục (mục 2).
- Hàm `fn_contract_effective_terms(contract_id, on_date)` dùng chung cho payroll, renew, PDF và màn hình chi tiết hợp đồng.
- Cập nhật thủ tục lương: phụ cấp chức vụ theo `COALESCE(c.position_id, e.position_id)`.

## 5. API

Router mới `backend/app/api/v1/endpoints/promotions.py`, prefix `/promotions`:

| Endpoint | Method | Role | Mô tả |
|----------|--------|------|-------|
| `/promotions` | GET | HR_MANAGER, DIRECTOR | Danh sách đề xuất, lọc theo trạng thái / nhân viên |
| `/promotions/eligibility/{emp_id}` | GET | HR_MANAGER, DIRECTOR | Kiểm tra điều kiện + trả HĐ hiện hành, khung lương các chức vụ (để frontend khoá form và hiện lý do) |
| `/promotions` | POST | HR_MANAGER, DIRECTOR | Tạo đề xuất |
| `/promotions/{id}` | GET | HR_MANAGER, DIRECTOR | Chi tiết |
| `/promotions/{id}/approve` | POST | DIRECTOR (`PROMOTION`, `DEMOTION`) | Duyệt → sinh phụ lục DRAFT. `TRANSFER` được duyệt luôn khi tạo |
| `/promotions/{id}/reject` | POST | DIRECTOR | Từ chối (bắt buộc lý do) |
| `/promotions/{id}/cancel` | POST | Người tạo | Huỷ khi còn PENDING |
| `/contracts/{id}/amendments` | GET | HR_MANAGER, DIRECTOR, chính NV | Danh sách phụ lục của HĐ |
| `/contracts/amendments/{id}/file` | POST | HR_MANAGER | Tải bản đã ký |
| `/contracts/amendments/{id}/generate-pdf` | POST | HR_MANAGER | Sinh PDF phụ lục |
| `/contracts/amendments/{id}/activate` | POST | HR_MANAGER | Kích hoạt (yêu cầu đã có file ký) → áp dụng ngay nếu tới ngày |

- **Gỡ** `POST /employees/{id}/promote` và `POST /employees/promotions`, hoặc để lại trả `410 Gone` một thời gian. Không còn đường nào đổi chức vụ trực tiếp.
- `PUT /employees/{id}` tiếp tục **không** cho sửa `position_id / store_id / department_id` (frontend đã khoá; backend cần chặn thêm, hiện vẫn nhận nếu client gửi).
- Mọi thao tác ghi `record_audit_log` (`PROMOTION_REQUESTED/APPROVED/REJECTED/CANCELLED/APPLIED`, `CONTRACT_AMENDMENT_ACTIVATED`).
- Gửi thông báo: đề xuất mới → Giám đốc; duyệt/từ chối → người đề xuất.

## 6. Frontend

- `EmployeeListPage` – modal "Thăng chức / Điều chuyển" đổi thành **"Đề xuất thăng chức / điều chuyển"**:
  - gọi `eligibility` khi mở; không đủ điều kiện → hiện lý do, khoá nút gửi;
  - thêm: lương đề xuất (hiện khung min–max của chức vụ mới), ngày hiệu lực (chọn tháng), số quyết định bắt buộc, file đính kèm;
  - hiện so sánh *hiện tại → đề xuất* (chức vụ, phòng ban, cửa hàng, lương, phụ cấp).
- Trang/tab **"Đề xuất nhân sự"**: HR xem trạng thái đề xuất của mình; Giám đốc có hàng chờ duyệt với nút Duyệt / Từ chối.
- Modal hợp đồng: thêm mục **Phụ lục** (danh sách, tải PDF, tải bản ký, kích hoạt); phần "Điều khoản hiện hành" hiển thị theo gốc + phụ lục.
- Hồ sơ nhân viên: hiện đề xuất đang chờ (nếu có) và lịch sử chức vụ.

## 7. Thứ tự triển khai

| Giai đoạn | Nội dung | Ghi chú |
|-----------|----------|---------|
| **P0 – vá nhanh** (làm được ngay, độc lập) | Kiểm tra điều kiện (#2), chặn HR đổi Giám đốc (#3), sửa xoá role (#4), đồng bộ CHT (#7), audit (#8), bắt buộc số quyết định (#9) trên endpoint hiện tại | Giảm rủi ro trong lúc chờ P1–P3 |
| **P1 – DB** ✅ viết xong, chưa áp dụng lên DB | Migration bảng + trigger bất biến + `fn_payroll_contract` + phụ cấp theo chức vụ tại kỳ lương | Đã chạy thử trên DB thật trong transaction rollback: 33/33 kiểm tra hành vi đạt, `fn_payroll_contract` không đổi (305/305 lượt), lương chỉ đổi ở kỳ 2026-07 của NV #5 (xem mục 2) |
| **P2 – Backend** ✅ viết xong | Router `promotions`, endpoint phụ lục, cron áp dụng, renew kế thừa điều khoản hiệu lực, gỡ endpoint cũ | Kịch bản 40 bước + gia hạn đã chạy trên DB thật trong transaction rollback (xem mục 10) |
| **P3 – Frontend** ✅ xong | Form đề xuất (thay modal cũ), trang `/promotions` (hàng chờ duyệt, in/ký/kích hoạt phụ lục), mục Phụ lục trong lịch sử hợp đồng, thông báo cho Giám đốc / HR | Đã kiểm tra tầng HTTP (25 bước, rollback) và `tsc` + `vite build`; chưa bấm thử giao diện trên trình duyệt |
| **P4 – Test** ✅ xong | Bộ test PostgreSQL + test đơn vị (xem mục 11) | Mọi mục ở mục 8 đã có test |

## 8. Test cần có

- Không đủ điều kiện → 409 cho từng trường hợp: PROBATION xin `PROMOTION`/`DEMOTION`, chưa có HĐ, HĐ chỉ DRAFT, RESIGNED, có đơn thôi việc, HĐ hết hạn trước ngày hiệu lực, đã có đề xuất mở, ON_LEAVE với ngày hiệu lực trong kỳ nghỉ.
- PROBATION xin `TRANSFER` → được, duyệt luôn, phụ lục gắn vào HĐ thử việc.
- Phân loại tự động đúng: chỉ đổi cửa hàng → `TRANSFER`; đổi chức vụ/tăng lương → `PROMOTION`; lương mới thấp hơn → `DEMOTION`; `DEMOTION` thiếu biên bản → 422.
- HR đề xuất cho người giữ chức DIRECTOR → 403; HR duyệt → 403; tự đề xuất cho mình → 403.
- Lương ngoài khung → 422; `effective_date` không phải ngày 1 → 422; trùng số quyết định → 409.
- Thăng lên STORE_MGR khi cửa hàng đã có CHT → 409; áp dụng xong `manager_employee_id` đúng, role khác của user còn nguyên.
- Sửa phụ lục / HĐ ACTIVE trực tiếp bằng SQL → trigger chặn.
- Payroll: tháng trước ngày hiệu lực dùng lương + phụ cấp cũ, tháng từ ngày hiệu lực dùng mới; tính lại tháng cũ sau khi áp dụng vẫn ra kết quả cũ.
- Renew sau khi có phụ lục → HĐ mới mang lương/chức vụ theo phụ lục.
- Chấm dứt HĐ → phụ lục DRAFT bị huỷ, đề xuất chưa áp dụng bị huỷ.

## 9. Quyết định đã chốt (2026-11-29)

1. **Điều chuyển thuần** (giữ chức vụ và lương): cho cả nhân viên **thử việc**; HR_MANAGER duyệt (duyệt luôn khi tạo); vẫn lập phụ lục đổi địa điểm làm việc. Thăng chức thì bắt buộc HĐ chính thức + Giám đốc duyệt.
2. **ON_LEAVE** (thai sản): được tạo đề xuất, ngày hiệu lực phải sau ngày kết thúc kỳ nghỉ.
3. **Giáng chức** dùng chung luồng, có loại `TRANSFER / PROMOTION / DEMOTION`; giáng chức giảm lương bắt buộc đính kèm biên bản đồng ý của nhân viên.
4. **Ký phụ lục**: HR tải bản đã ký là đủ, không có bước nhân viên xác nhận trên app.

## 10. Ghi chú triển khai P2 (2026-11-29)

Code: `app/core/promotion_service.py` (nghiệp vụ), `app/api/v1/endpoints/promotions.py` (API), `app/core/amendment_pdf.py` (PDF),
cron trong `app/core/contract_cron.py`. Kiểm thử: `tests/test_promotion_service_rules.py` (đơn vị),
`tests/test_promotion_workflow_postgres.py` (vòng đời 40 bước, cần `PROMOTION_TEST_DATABASE_URL`).

**API thực tế** (khác nhẹ so với mục 5):

| Endpoint | Ghi chú |
|----------|---------|
| `GET /promotions`, `GET /promotions/{id}` | HR_MANAGER, DIRECTOR |
| `GET /promotions/eligibility/{employee_id}` | điều kiện + hợp đồng hiện hành + khung lương; cho frontend khoá form |
| `POST /promotions` | lập đề xuất; loại do hệ thống tự xác định |
| `POST /promotions/attachments` | tải biên bản đồng ý / quyết định (PDF, JPG, PNG ≤ 10MB) |
| `POST /promotions/{id}/approve` / `reject` | chỉ DIRECTOR; từ chối bắt buộc lý do |
| `POST /promotions/{id}/cancel` | huỷ khi `PENDING` hoặc `APPROVED` (phụ lục nháp huỷ theo); người lập hoặc DIRECTOR. `SIGNED` trở đi không huỷ được |
| `POST /promotions/cron/apply` | áp dụng đề xuất đã ký và tới hạn (cron hằng ngày chạy cùng việc này, trước bước hết hạn hợp đồng) |
| `GET /contracts/{id}/amendments` | HR, DIRECTOR hoặc chính nhân viên |
| `POST /contracts/amendments/{id}/file` | tải bản đã ký (PDF) |
| `GET /contracts/amendments/{id}/pdf` | PDF sinh tự động để in và ký (không lưu; thay cho `generate-pdf` ở mục 5) |
| `POST /contracts/amendments/{id}/activate` | cần có bản ký; áp dụng luôn nếu đã tới ngày hiệu lực |
| `POST /employees/promotions`, `POST /employees/{id}/promote` | trả `410 Gone`, không còn đường đổi chức vụ trực tiếp |

**Quy tắc bổ sung khi làm:**
- Duyệt, ký (kích hoạt) phụ lục chỉ được làm đến hết tháng hiệu lực; quá tháng phải huỷ và lập đề xuất mới. Mục đích: không sửa kỳ lương đã chốt.
- `TRANSFER` và mọi đề xuất do DIRECTOR lập được duyệt ngay khi tạo (vẫn sinh phụ lục + audit).
- Loại đề xuất: giữ chức vụ và lương → `TRANSFER`; lương mới thấp hơn → `DEMOTION`; còn lại → `PROMOTION`.
- Lương mới nằm ngoài khung của chức vụ mới → 422; `DEMOTION` thiếu `attachment_url` → 422.
- Áp dụng: nhân viên đã nghỉ việc trước ngày hiệu lực → đề xuất `CANCELLED` (phụ lục đã ký giữ nguyên, là bản ghi pháp lý). Cửa hàng đã có cửa hàng trưởng khác → chưa áp dụng, thử lại ở lần cron sau.
- Gia hạn hợp đồng kế thừa điều khoản hiệu lực (gốc + phụ lục) tại ngày bắt đầu hợp đồng mới. Đề xuất đang mở không chuyển sang hợp đồng gia hạn: hợp đồng hết hạn trước ngày hiệu lực thì không đủ điều kiện duyệt / ký.

**P3 (giao diện):** `components/PromotionRequestForm.tsx` (form trong modal "Đề xuất thăng chức / điều chuyển" ở Quản lý nhân viên), `pages/PromotionRequestsPage.tsx` + `components/PromotionDetailDialog.tsx` (menu *Quản lý đơn từ → Đề xuất thăng chức*), `components/ContractAmendments.tsx` (phụ lục trong lịch sử hợp đồng), thông báo trong `operations.py` (`/operations/notifications`).

## 11. Bộ test (P4)

Chạy các test PostgreSQL trên **DB thử nghiệm riêng** (loopback, tên DB chứa `test`/`synthetic`/`fixture`/`e2e`, đã có dữ liệu seed):

```bash
set PROMOTION_TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/hrm_test
python -m pytest tests/test_promotion_*.py -q
```

Không đặt biến này thì các test PostgreSQL tự bỏ qua. Mỗi kịch bản chạy trong transaction riêng và luôn rollback; migration tự áp dụng trong transaction nếu DB chưa có.

| File | Nội dung | Ý nghĩa với mục 8 |
|------|----------|-------------------|
| `test_promotion_service_rules.py` | đơn vị, không cần DB: ngày hiệu lực, phân loại, chặn trước khi chạm DB, PDF phụ lục | phân loại tự động; tự đề xuất / HR duyệt → 403; ngày không phải ngày 1 → 422 |
| `test_promotion_amendments_postgres.py` | trigger bất biến, hàm điều khoản hiệu lực, chức vụ theo kỳ, ràng buộc bảng | sửa HĐ / phụ lục ACTIVE bị chặn; chấm dứt HĐ → phụ lục nháp + đề xuất tự huỷ |
| `test_promotion_workflow_postgres.py` | vòng đời đầy đủ: lập → duyệt → ký → áp dụng, giáng chức, từ chối, huỷ, cửa hàng trưởng, thử việc | luồng chính |
| `test_promotion_edge_cases_postgres.py` | `eligibility`, `window`, `apply` | mọi lý do không đủ điều kiện; lương ngoài khung → 422; trùng số quyết định → 409; ON_LEAVE; cửa sổ tháng hiệu lực; nghỉ việc / trùng cửa hàng trưởng lúc áp dụng; hạ cấp cửa hàng trưởng |
| `test_promotion_payroll_postgres.py` | `payroll`, `renew` | tháng trước ngày hiệu lực giữ kết quả cũ (kể cả tính lại sau khi đổi chức vụ), từ ngày hiệu lực dùng lương + phụ cấp mới; gia hạn kế thừa phụ lục |
| `test_promotion_http_postgres.py` | route, phân quyền, JSON, thông báo, PDF, upload qua ASGI | tầng API |

Hạ tầng dùng chung nằm ở `tests/promotion_pg.py` (phiên rollback, dữ liệu mẫu, hàm `drive` đi hết vòng đời).

**Quan sát khi viết test:**
- Đề xuất bị huỷ lúc áp dụng (nhân viên nghỉ việc) vẫn để lại phụ lục ACTIVE; phụ lục này tiếp tục phủ lương trong payroll vì là bản ghi pháp lý đã ký.
- `sp_generate_monthly_payroll` hiện lỗi `more than one row returned by a subquery` khi tính lại một số kỳ trong DB thật (có sẵn từ trước, không do phụ lục); test lương tự chọn các kỳ tính lại được.

## 12. Ràng buộc phòng ban - chức vụ - cửa hàng (2026-11-30)

- Bảng `department_positions` (migration `20261130_department_positions.sql`) ghi chức vụ nào thuộc phòng ban nào; sửa bằng `INSERT` / `DELETE`.
- Form chọn **phòng ban trước, rồi chức vụ thuộc phòng ban** (`components/DepartmentPositionPicker.tsx`), dùng chung cho form thêm nhân viên và form đề xuất thăng chức / điều chuyển.
- Chức vụ khối cửa hàng (`positions.is_store_role`) bắt buộc có cửa hàng; chức vụ khối văn phòng không gắn cửa hàng (cửa hàng bị bỏ).
- Backend kiểm tra bằng `promotion_service.validate_org_assignment` ở cả `POST /promotions` lẫn `POST /employees`. Cặp (phòng ban, chức vụ) cũ ngoài danh mục chỉ bị kiểm tra khi đề xuất làm đổi phòng ban hoặc chức vụ.
- Thêm nhân viên: bắt buộc họ, tên, ngày sinh, CCCD, điện thoại, email công ty, địa chỉ hiện tại, trình độ, ngày vào làm, phòng ban, chức vụ; lương hợp đồng đầu tiên mặc định là mức tối thiểu của khung và phải nằm trong khung (thay cho mức cố định 8.000.000); thiếu trường trả 422 liệt kê tên trường (trước đây DB báo lỗi 500).
- Cửa hàng trưởng mới thêm vào cửa hàng đã có người giữ chức bị chặn (409); thêm vào cửa hàng chưa có người thì `stores.manager_employee_id` trỏ tới người đó.
- Mã phòng ban Ban Giám đốc trong DB là `BOD` (mã cũ `BGD`); cả hai đều được coi là Ban Giám đốc (`BOARD_DEPARTMENT_CODES`).
- Endpoint danh mục có đăng nhập (`GET /employees/metadata/org-catalog`) vì chứa khung lương; endpoint `GET /employees/metadata/lookups` cũ không yêu cầu đăng nhập nên không thêm khung lương vào đó.

## 13. Trang danh mục chức vụ & khung lương

- Trang `/catalog` ("Danh mục chức vụ & khung lương", menu Nhân sự, HR và Giám đốc) thay cho việc sửa SQL: tab **Khung lương chức vụ** (sửa min/max từng chức vụ) và tab **Chức vụ theo phòng ban** (tích chọn chức vụ thuộc từng phòng ban).
- Backend `api/v1/endpoints/catalog.py`, prefix `/catalog`; mọi thay đổi ghi audit kèm giá trị cũ và mới.
- Đổi khung lương **không** đổi hợp đồng đang có: chỉ áp dụng cho lần tuyển / đề xuất sau. Chức vụ có nhân viên đang giữ lương ngoài khung mới được cảnh báo (`out_of_band_count`), không chặn lưu.
- Gỡ chức vụ khỏi phòng ban không đổi hồ sơ nhân viên đang giữ; chỉ khi đề xuất đổi phòng ban / chức vụ mới phải chọn theo danh mục mới. Giao diện cảnh báo số nhân viên đang giữ trước khi lưu.
- Chức vụ Giám đốc và Ban Giám đốc chỉ DIRECTOR sửa (HR nhận 403).
- Thêm / đổi tên / ngừng dùng chức vụ và phòng ban: xem mục 14.

## 14. Thêm chức vụ / phòng ban và role mặc định (Giám đốc)

- Migration `20261202_position_default_role.sql`: `positions.default_role_id` (FK `roles`) và `positions.is_active`. Backfill: STORE_MGR → STORE_MANAGER, HR_DIR → HR_MANAGER, DIRECTOR → DIRECTOR, ADMIN_SYS → ADMIN, còn lại EMPLOYEE.
- **Chỉ Giám đốc** thêm / sửa chức vụ và phòng ban, đổi role mặc định. HR vẫn sửa khung lương và chức vụ theo phòng ban.
- **Role mặc định áp dụng khi đề xuất đổi chức vụ được áp dụng** (`promotion_service._sync_roles`): gỡ role mặc định của chức vụ cũ, thêm role mặc định của chức vụ mới, bỏ EMPLOYEE khi có role quản lý, trả lại EMPLOYEE nếu không còn role nào; không đụng role khác. Điều chuyển (giữ nguyên chức vụ) không đổi role. Nhật ký đề xuất ghi `role_added` / `role_removed`. Vì chỉ thăng / giáng do Giám đốc duyệt mới đổi chức vụ, mọi thay đổi role đều đi qua Giám đốc.
- Role chọn được làm mặc định: EMPLOYEE, STORE_MANAGER, HR_MANAGER. ADMIN không chọn được (tài khoản quản trị là tài khoản kỹ thuật riêng); DIRECTOR không chọn được (không tạo thêm Giám đốc qua chức vụ mới) và hai role này không tự cấp / gỡ khi đổi chức vụ.
- Đổi role mặc định **không** đổi role của người đang giữ chức vụ; trang danh mục hiện số người đang giữ chưa có role này (`role_mismatch_count`) để gán ở Quản lý tài khoản nếu cần.
- Chức vụ hệ thống DIRECTOR, ADMIN_SYS, STORE_MGR không đổi role mặc định hoặc ngừng sử dụng (logic Cửa hàng trưởng, `stores.manager_employee_id`, vẫn gắn với mã `STORE_MGR`).
- Không xoá chức vụ / phòng ban, chỉ ngừng sử dụng: không chọn mới được và biến khỏi form; nhân viên đang giữ vẫn giữ nguyên. Phòng ban chỉ ngừng được khi không còn nhân viên; Ban Giám đốc không ngừng được. Loại khối (cửa hàng / văn phòng) và mã chỉ đặt lúc tạo.
- Mọi thay đổi ghi audit (`POSITION_CREATED`, `POSITION_UPDATED`, `DEPARTMENT_CREATED`, `DEPARTMENT_UPDATED`) kèm giá trị cũ / mới.

## 15. Chặn lương ngoài khung ở hợp đồng và lúc chấp nhận

Khung lương của chức vụ (`positions.base_salary_min / base_salary_max`, cận NULL = không giới hạn) được kiểm tra bằng một hàm chung `app/core/salary_band.py` (báo 422), cả lúc nhập lẫn lúc chấp nhận:

| Thao tác | Lúc | Chức vụ dùng để kiểm tra |
|---|---|---|
| Thêm nhân viên | nhập | chức vụ được chọn |
| Tạo hợp đồng | nhập | chức vụ ghi trong hợp đồng, không có thì chức vụ hiện tại của nhân viên |
| Sửa hợp đồng nháp | nhập (khi đổi lương hoặc chức vụ) | như trên |
| Kích hoạt hợp đồng | chấp nhận | chức vụ trong hợp đồng, theo khung **hiện hành** (khung có thể đã đổi từ lúc soạn) |
| Gia hạn hợp đồng | nhập | chức vụ mới, hoặc chức vụ kế thừa (sau phụ lục); lương kế thừa nay ngoài khung cũng bị chặn, phải nhập lương mới |
| Lập đề xuất thăng chức / giáng chức | nhập | chức vụ đề xuất |
| Giám đốc duyệt đề xuất | chấp nhận | chức vụ đề xuất, theo khung hiện hành |
| Ký (kích hoạt) phụ lục | chấp nhận | như trên |

- Điều chuyển giữ nguyên lương không bị kiểm tra (không đổi lương), nên nhân viên đang có lương lệch khung vẫn điều chuyển được.
- Sửa trường khác của hợp đồng nháp (không đụng lương, chức vụ) không bị chặn.
- Áp dụng đề xuất vào hồ sơ (cron ngày hiệu lực) không kiểm tra lại: phụ lục đã ký là bản ghi pháp lý, không để cron tự bỏ qua thay đổi đã chấp nhận.
- Frontend (`useSalaryBands`) hiện khung lương dưới ô nhập và chặn sớm ở form hợp đồng và form gia hạn; backend vẫn là chốt chặn cuối.
