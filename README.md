<p align="center">
  <a href="https://sgu.edu.vn/" title="Trường Đại học Sài Gòn (SGU)">
    <img src="https://ttnnth-tinhoc.sgu.edu.vn/wp-content/uploads/2018/11/SGU-LOGO.png" alt="Saigon University (SGU)" width="280">
  </a>
</p>

<h1 align="center"><b>TechZone HRM - Hệ Thống Quản Lý Nhân Sự Chuỗi Cửa Hàng Bán Lẻ Thiết Bị Công Nghệ</b></h1>
<h3 align="center">Nền tảng Quản trị Nhân sự Đa nền tảng (Web & Mobile) tích hợp Chấm công Geofence, Phân ca kíp, Quản lý Lương Doanh số & Trợ lý AI Agentic RAG</h3>
<h4 align="center">Học phần: Hệ Thống Thông Tin Doanh Nghiệp (841065) & Công Nghệ Phần Mềm (841403)</h4>
<h4 align="center">Khoa Công Nghệ Thông Tin - Trường Đại học Sài Gòn (SGU)</h4>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" />
  <img src="https://img.shields.io/badge/React_19-20232A?style=for-the-badge&logo=react&logoColor=61DAFB" />
  <img src="https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white" />
  <img src="https://img.shields.io/badge/Vite-646CFF?style=for-the-badge&logo=vite&logoColor=white" />
  <img src="https://img.shields.io/badge/Expo_React_Native-000020?style=for-the-badge&logo=expo&logoColor=white" />
  <img src="https://img.shields.io/badge/PostgreSQL_Supabase-336791?style=for-the-badge&logo=postgresql&logoColor=white" />
  <img src="https://img.shields.io/badge/LangGraph_AI-FF6F00?style=for-the-badge&logo=langchain&logoColor=white" />
  <img src="https://img.shields.io/badge/Gemini-4285F4?style=for-the-badge" />
  <img src="https://img.shields.io/badge/Ragas_Evaluated-10B981?style=for-the-badge" />
</p>

---

# **Tổng Quan Dự Án (Project Overview)**

> **TechZone HRM** là hệ sinh thái phần mềm quản trị nguồn nhân lực (Human Resource Management) chuyên biệt hóa cho mô hình chuỗi bán lẻ thiết bị công nghệ (**TechZone Retail**). Hệ thống số hóa 100% các quy trình nghiệp vụ nhân sự đa chi nhánh, ca kíp phức tạp và cơ chế đãi ngộ gắn liền với doanh số bán hàng:
>
> - **Cơ sở dữ liệu Quan hệ Chuẩn hóa 3NF:** Vận hành trên Supabase PostgreSQL với **56 bảng dữ liệu, 7 Views phân tích** và các Stored Procedures tính toán lương tự động ở mức cơ sở dữ liệu (`sp_calculate_monthly_commission`, `sp_generate_monthly_payroll`).
> - **Phân quyền RBAC Đa tầng & Nguyên tắc No Self-Approval:** Hệ thống thiết lập **5 vai trò chính** (`ADMIN`, `DIRECTOR`, `HR_MANAGER`, `STORE_MANAGER`, `EMPLOYEE`) cùng **18 quyền chức năng chi tiết** phân bổ theo 7 phân hệ. Cung cấp cơ chế duyệt chéo chống xung đột lợi ích: Đơn từ của HR bắt buộc phải được Ban Giám đốc (`DIRECTOR`) phê duyệt. `ADMIN` dùng **module Quản trị hệ thống tách riêng** (`/admin/login`); ở nghiệp vụ chỉ dùng phần cá nhân như một nhân viên.
> - **Chấm công Đa phương thức & Định vị Geofence:** Quản lý 4 ca làm việc (Sáng 08:00–16:00, Chiều 13:00–21:00, Full cuối tuần 08:00–21:00, Hành chính 08:00–17:00), bắt buộc chấm đúng ca được phân, xác thực vị trí thời gian thực qua **GPS Geofence bán kính 100m** bằng công thức Haversine, lưu ảnh Selfie làm bằng chứng, chấm công Web giới hạn theo mạng cửa hàng, cơ chế khóa nút Cooldown 60s và đối soát làm thêm giờ (OT Reconciliation) chặt chẽ.
> - **Quy trình Phê duyệt Đơn từ 2 Cấp (Two-level Approval Workflow):** Xét duyệt tuần tự hoặc phân cấp: Cửa hàng trưởng duyệt sơ bộ Cấp 1 $\rightarrow$ Trưởng phòng HR duyệt chính thức Cấp 2 $\rightarrow$ Giám đốc duyệt cấp cao cho các loại đơn: Phép năm, Nghỉ ốm đau, Thai sản, Nghỉ không lương, Làm thêm giờ (OT) và Đơn thôi việc kèm bàn giao tài sản.
> - **Tính lương Doanh số Bán lẻ & Tự động hóa Payroll:** Thuật toán tính lương bám sát thực tế: Công chuẩn linh hoạt theo từng kỳ (trừ Chủ nhật và ngày Lễ, HR/Giám đốc có thể ghi đè), hoa hồng lũy kế theo nhóm thiết bị (Điện thoại & Laptop 1%, Phụ kiện 3%), thưởng vượt KPI doanh số (1.000.000đ – 2.000.000đ), phụ cấp chức vụ, thâm niên, dự án, trích nộp bảo hiểm 10.5% (BHXH 8%, BHYT 1.5%, BHTN 1%) và bẻ nhỏ 14 khoản minh bạch vào `payroll_details`. Hệ thống chưa tự tính thuế TNCN.
> - **Trợ lý AI Agentic RAG Doanh nghiệp:** Bộ máy **LangGraph + Gemini** với cơ chế tìm kiếm lai (Hybrid Search: Vector Embeddings + Full-text BM25 + Reciprocal Rank Fusion RRF), Self-RAG Grader, Guardrails chặn Prompt Injection/bảo vệ dữ liệu nhạy cảm PII, cùng Tool-calling hỗ trợ nhân viên tra cứu lương/công và tự động nộp đơn nghỉ phép qua hội thoại tự nhiên.
> - **Đa nền tảng Web Quản trị & Mobile Tác nghiệp:** Web Quản trị (React 19 + TypeScript + Vite) dành cho Quản lý & HR, kèm cổng Quản trị hệ thống riêng cho `ADMIN`; Mobile App (React Native Expo) dành cho nhân viên bán lẻ tác nghiệp tại cửa hàng, kèm các màn hình theo dõi và xử lý nhanh cho cấp quản lý.

Hồ sơ đặc tả yêu cầu và ngữ cảnh master: **[`TECHZONE_HRM_MASTER_CONTEXT.md`](docs/specs/TECHZONE_HRM_MASTER_CONTEXT.md)** và **[`PRODUCT.md`](PRODUCT.md)**.  
Kế hoạch triển khai & quy trình thực thi: **[`HRM-Project-Workflow.md`](docs/specs/HRM-Project-Workflow.md)**.  
Báo cáo kiểm thử định lượng năng lực AI bằng Ragas: **[`backend/data/ragas_evaluation_report.json`](backend/data/ragas_evaluation_report.json)**.

---

## Thông Tin Nhóm Phát Triển (Team Information)

**Trường:** Đại học Sài Gòn (SGU) — Khoa Công nghệ Thông tin  
**Học phần:** Hệ thống thông tin doanh nghiệp (841065) & Công nghệ phần mềm (841403)  
**Đề tài:** Hệ thống HRM cho doanh nghiệp bán lẻ thiết bị công nghệ (TechZone HRM)

| STT | Mã số SV | Họ và tên | Vai trò trong dự án | Tài khoản GitHub | Email liên hệ |
|:---:|:---:|---|:---:|---|---|
| 1 | **3123411081** | **Lê Phan Nguyên Hải** | **Nhóm trưởng**|[lpnHai2005](https://github.com/lpnHai2005) ([LePhanNguyenHai](https://github.com/LePhanNguyenHai)) | lephannguyenhai@gmail.com|
| 2 | **3123411287** | **Huỳnh Viễn Thông** | **Thành viên**| [VthongVthongVthong](https://github.com/VthongVthongVthong) | huynhvienthong979@gmail.com  |
| 3 | **3123411030** | **Võ Hoàng Bảo** | **Thành viên**| [hoangbao2908](https://github.com/hoangbao2908) | vohoangbao082005@gmail.com |
| 4 | **3123411166** | **Đoàn Trung Kiên** | **Thành viên**|[TrungKien2005](https://github.com/TrungKien2005) | doantrungkien.live@gmail.com |

> **Về đề tài này:** Toàn bộ hệ thống TechZone HRM được nghiên cứu và thiết kế độc lập bởi nhóm 4 sinh viên Khoa CNTT - SGU. Dự án tích hợp sâu giữa chuẩn mực nghiệp vụ quản trị nguồn nhân lực chuỗi bán lẻ hiện đại (Chuẩn hóa CSDL 3NF, phân quyền RBAC phân cấp, tính lương theo doanh số sản phẩm) với công nghệ phần mềm tiên tiến (FastAPI Async, React 19, Expo Router, Agentic RAG LLM với Gemini & LangGraph).

---

## **Mục Lục (Table of Contents)**

- [Cấu Trúc Thư Mục](#cấu-trúc-thư-mục)
- [Bài Toán & Bối Cảnh Nghiệp Vụ](#bài-toán--bối-cảnh-nghiệp-vụ)
- [Thiết Kế Cơ Sở Dữ Liệu (Database Architecture)](#thiết-kế-cơ-sở-dữ-liệu-database-architecture)
  - [1. Danh mục 56 Bảng Dữ Liệu Theo Phân Hệ](#1-danh-mục-56-bảng-dữ-liệu-theo-phân-hệ)
  - [2. Danh mục 7 Views Cơ Sở Dữ Liệu](#2-danh-mục-7-views-cơ-sở-dữ-liệu)
  - [3. Stored Procedures & Database Functions Cốt Lõi](#3-stored-procedures--database-functions-cốt-lõi)
- [Hệ Thống Phân Quyền Bảo Mật (RBAC System)](#hệ-thống-phân-quyền-bảo-mật-rbac-system)
  - [1. Danh mục 5 Vai Trò Cốt Lõi (Roles)](#1-danh-mục-5-vai-trò-cốt-lõi-roles)
  - [2. Danh mục 18 Quyền Chức Năng Chi Tiết (Permissions)](#2-danh-mục-18-quyền-chức-năng-chi-tiết-permissions)
  - [3. Ma Trận Phân Quyền Thực Thi (RBAC Matrix)](#3-ma-trận-phân-quyền-thực-thi-rbac-matrix)
  - [4. Cơ Chế Phê Duyệt Không Tự Duyệt (No Self-Approval Principle)](#4-cơ-chế-phê-duyệt-không-tự-duyệt-no-self-approval-principle)
- [Tổng Quan Kiến Trúc & Công Nghệ](#tổng-quan-kiến-trúc--công-nghệ)
  - [1. Backend API (FastAPI & SQLAlchemy 2.0 Async)](#1-backend-api-fastapi--sqlalchemy-20-async)
  - [2. Frontend Web Portal (React 19 & TypeScript)](#2-frontend-web-portal-react-19--typescript)
  - [3. Mobile Application (React Native & Expo Router)](#3-mobile-application-react-native--expo-router)
  - [4. AI Chatbot Engine (LangGraph & Agentic RAG)](#4-ai-chatbot-engine-langgraph--agentic-rag)
- [Tính Năng Nổi Bật](#tính-năng-nổi-bật)
- [Tài Khoản Đăng Nhập Mẫu (Seed Accounts)](#tài-khoản-đăng-nhập-mẫu-seed-accounts)
- [Cài Đặt & Hướng Dẫn Khởi Chạy](#cài-đặt--hướng-dẫn-khởi-chạy)
- [Tài Liệu API & Quy Trình Kiểm Thử](#tài-liệu-api--quy-trình-kiểm-thử)
- [Benchmark Ragas](#benchmark-ragas)
- [Quy Ước Code (Coding Conventions)](#quy-ước-code-coding-conventions)
- [Hạn Chế & Hướng Phát Triển Tiếp Theo](#hạn-chế--hướng-phát-triển-tiếp-theo)
- [Giấy Phép Bản Quyền (License)](#giấy-phép-bản-quyền-license)
- [Tài Liệu Tham Khảo](#tài-liệu-tham-khảo)

---

## **Cấu Trúc Thư Mục**

```text
SGU_HRM-Project/
├── README.md                          # Tài liệu chính giới thiệu dự án (File này)
├── run.py                             # Script Python điều phối kiểm tra phụ thuộc và chạy song song Web + API
├── start_all.bat                      # Khởi chạy nhanh trên Windows (kích hoạt venv rồi gọi run.py)
├── PRODUCT.md                         # Đặc tả sản phẩm, vai trò, nghiệp vụ và quy định thương hiệu
├── DESIGN.md                          # Hệ thống thiết kế giao diện Web và Mobile
├── docs/
│   ├── specs/                         # Đặc tả: MASTER_CONTEXT, Workflow, chấm công, nghỉ phép, lương
│   ├── knowledge_base_sources/        # 8 văn bản quy chế chuẩn hóa làm nguồn tri thức cho AI RAG
│   └── Nhóm HTTT.docx                 # Đề cương đồ án môn học nhóm HTTT (SGU)
├── LICENSE                            # Giấy phép bản quyền mã nguồn mở MIT
│
├── backend/                           # Phân hệ Backend FastAPI
│   ├── app/
│   │   ├── api/
│   │   │   ├── deps.py                # Dependencies kiểm tra JWT, RBAC Role Checker, Strict RBAC, staff_scope, Audit Log
│   │   │   └── v1/
│   │   │       ├── router.py          # Bộ định tuyến API tập trung (gắn staff_scope cho router nghiệp vụ)
│   │   │       └── endpoints/         # 21 Tuyến API theo phân hệ:
│   │   │           ├── auth.py        # Đăng nhập, /me, đổi mật khẩu, danh sách test accounts
│   │   │           ├── admin.py       # Tác vụ bảo trì của module Quản trị (đồng bộ trạng thái nhân viên)
│   │   │           ├── users.py       # Quản trị tài khoản: tạo, sửa, khóa, reset mật khẩu mặc định, gán vai trò
│   │   │           ├── roles.py       # Danh mục Roles, Permissions và Ma trận RBAC Matrix
│   │   │           ├── employees.py   # Hồ sơ nhân sự, tìm kiếm nâng cao, thăng chức tự đổi quyền
│   │   │           ├── contracts.py   # Vòng đời hợp đồng: tạo, kích hoạt, gia hạn, chấm dứt, xuất PDF
│   │   │           ├── stores.py      # Mạng lưới cửa hàng, cấu hình Geofence tọa độ GPS
│   │   │           ├── attendances.py # Chấm công, giám sát vào/ra ca, bảng công tháng
│   │   │           ├── work_shifts.py # Danh mục ca làm việc
│   │   │           ├── work_schedules.py # Phân ca tuần, đăng ký ca làm, đổi ca
│   │   │           ├── fixed_schedules.py # Quản lý quy tắc phân ca cố định theo thứ
│   │   │           ├── overtime_requests.py # Đăng ký làm thêm giờ (OT) và phê duyệt
│   │   │           ├── overtime_reconciliations.py # Đối soát giờ công OT thực tế vs đăng ký
│   │   │           ├── leaves.py      # Đơn nghỉ phép & quy trình duyệt 2 cấp (Store -> HR/Director)
│   │   │           ├── resignations.py # Đơn xin thôi việc và quy trình bàn giao tài sản
│   │   │           ├── payrolls.py    # Ghi nhận doanh số, tính hoa hồng, chốt lương, in phiếu lương
│   │   │           ├── reports.py     # Báo cáo biến động nhân sự, cơ cấu đa chiều, quỹ lương
│   │   │           ├── audit_logs.py  # Nhật ký hoạt động toàn diện (Old Values / New Values JSONB)
│   │   │           ├── mobile_attendance.py # API chuyên dụng cho chấm công trên ứng dụng di động
│   │   │           ├── operations.py  # Điều hành tác nghiệp nhanh chi nhánh
│   │   │           └── ai_chatbot.py  # Endpoint hỏi đáp AI Chatbot & Agentic Tool Execution
│   │   ├── core/
│   │   │   ├── config.py              # Cấu hình biến môi trường Pydantic Settings
│   │   │   ├── database.py            # Kết nối PostgreSQL bất đồng bộ (SQLAlchemy AsyncSession)
│   │   │   ├── security.py            # Mã hóa mật khẩu bcrypt, phát hành & kiểm tra JWT Token
│   │   │   ├── ai_chatbot_graph.py    # Bộ máy LangGraph StateGraph (Router, Retriever, Grader, Tools)
│   │   │   ├── ai_chatbot_tools.py    # Công cụ nghiệp vụ cho AI (Tạo đơn phép, tra cứu bảng lương)
│   │   │   ├── ai_chatbot_db.py       # Lưu trữ ngữ cảnh hội thoại và lịch sử phiên chat
│   │   │   ├── ai_chatbot_cache.py    # Bộ nhớ đệm Policy Cache và Redis caching
│   │   │   ├── attendance.py          # Quy tắc chấm công: ân hạn, đi muộn, về sớm
│   │   │   ├── company.py             # Đọc hồ sơ công ty dùng cho hợp đồng và biểu mẫu in
│   │   │   ├── contract_service.py    # Nghiệp vụ hợp đồng, sinh mã HD-YYYY-NNNN
│   │   │   ├── contract_cron.py       # Tác vụ định kỳ: hết hạn hợp đồng, đồng bộ trạng thái nhân viên
│   │   │   ├── contract_pdf.py        # Xuất hợp đồng lao động điện tử sang định dạng PDF
│   │   │   ├── payroll_import.py      # Đọc và kiểm tra file Excel nhập dữ liệu lương
│   │   │   ├── rate_limit.py          # Giới hạn tần suất đăng nhập sai và gọi AI Chatbot
│   │   │   ├── excel_exporter.py      # Xuất báo cáo thống kê nhân sự và công lương sang Excel
│   │   │   └── storage.py             # Upload ảnh lên Cloudinary, tự lưu cục bộ nếu chưa cấu hình
│   │   ├── models/
│   │   │   └── entities.py            # Định nghĩa các Thực thể ORM SQLAlchemy
│   │   └── schemas/
│   │       └── schemas.py             # Schema kiểm thực dữ liệu vào/ra bằng Pydantic v2
│   ├── data/
│   │   ├── knowledge_base_pdfs/       # Tập tài liệu quy chế nội bộ PDF phục vụ Vector Store RAG
│   │   └── ragas_evaluation_report.json # Kết quả đánh giá định lượng năng lực AI bằng Ragas
│   ├── migrations/                    # SQL Migration, đặt tên YYYYMMDD_<mô_tả>.sql cập nhật lược đồ CSDL
│   ├── scripts/
│   │   ├── seed_clean_data.py         # Nạp lại bộ dữ liệu demo sạch 60 nhân viên (XÓA dữ liệu nghiệp vụ)
│   │   ├── generate_knowledge_pdfs.py # Script sinh văn bản pháp quy, nội quy lao động PDF chuẩn A4
│   │   ├── ingest_pdfs_to_vectorstore.py # Script nạp dữ liệu tri thức vào Vector Store Supabase
│   │   ├── evaluate_ragas.py          # Kịch bản kiểm thử tự động bộ số liệu Benchmark Ragas
│   │   └── load_test_chatbot.py       # Script kiểm thử tải chịu lực và độ trễ AI Chatbot
│   ├── tests/                         # TẤT CẢ test pytest (chạy: cd backend && pytest)
│   ├── Dockerfile                     # Cấu hình đóng gói container Docker cho Backend
│   ├── requirements.txt               # Danh sách thư viện Python phụ thuộc của Backend
│   └── run.py                         # File thực thi máy chủ Uvicorn
│
├── frontend-web/                      # Phân hệ Web Quản trị (React 19 + TypeScript + Vite)
│   ├── src/
│   │   ├── admin/
│   │   │   └── AdminApp.tsx           # Module Quản trị hệ thống riêng (/admin): tài khoản, cửa hàng, nhật ký, bảo trì
│   │   ├── components/
│   │   │   ├── common/                # Thành phần UI dùng chung (StatCard, EmptyState, DatePicker, TablePagination...)
│   │   │   ├── layout/                # Khung giao diện: Sidebar điều hướng, Topbar thông tin, BottomNav
│   │   │   ├── ai/                    # Trợ lý ảo AI: AiChatbotWidget.tsx, AiChatbotWidget.css
│   │   │   ├── charts/                # Biểu đồ phân tích và thống kê (Recharts)
│   │   │   ├── reports/               # Xem chi tiết số liệu báo cáo (ReportDrilldownModal.tsx)
│   │   │   └── schedule/              # Thành phần phân ca và xem lịch làm việc
│   │   ├── pages/                     # Màn hình chức năng chính:
│   │   │   ├── OverviewPage.tsx       # Trang chủ theo vai trò, chấm công nhanh, tổng quan nhân sự
│   │   │   ├── EmployeeListPage.tsx   # Danh sách và hồ sơ chi tiết nhân viên
│   │   │   ├── ContractManagementPage.tsx # Quản lý hợp đồng lao động và phụ lục
│   │   │   ├── StoreManagementPage.tsx # Quản trị cửa hàng, định vị Geofence trên bản đồ (module Admin)
│   │   │   ├── AttendancePage.tsx     # Bảng theo dõi chấm công ngày theo thời gian thực
│   │   │   ├── MonthlyAttendancePage.tsx # Bảng công tổng hợp tháng của nhân sự
│   │   │   ├── WorkSchedulesPage.tsx  # Quản lý phân ca làm việc chi nhánh
│   │   │   ├── OvertimeRequestsPage.tsx # Tiếp nhận và phê duyệt làm thêm giờ
│   │   │   ├── LeaveRequestsPage.tsx  # Quản lý phê duyệt đơn nghỉ phép 2 cấp
│   │   │   ├── ResignationManagementPage.tsx # Quản trị thôi việc và bàn giao
│   │   │   ├── PayrollPage.tsx        # Bảng tính lương tháng, hoa hồng bán lẻ, chốt lương
│   │   │   ├── PayrollFundPage.tsx    # Quỹ lương toàn chuỗi và theo chi nhánh
│   │   │   ├── PayrollSettlementsPage.tsx # Quyết toán thu nhập
│   │   │   ├── SalesCommissionPage.tsx # Doanh số và hoa hồng bán lẻ
│   │   │   ├── MyPayslipPage.tsx      # Tra cứu phiếu lương chi tiết cá nhân & giải trình công thức
│   │   │   ├── ProjectsPage.tsx       # Quản lý dự án nội bộ và phụ cấp thành viên
│   │   │   ├── ReportsPage.tsx        # Báo cáo phân tích biểu đồ & xuất file
│   │   │   ├── ActivityPage.tsx       # Nhật ký hoạt động đội ngũ và cá nhân
│   │   │   ├── AuditLogPage.tsx       # Nhật ký kiểm toán hệ thống (module Admin)
│   │   │   ├── UserAccessPage.tsx     # Quản lý tài khoản và phân quyền người dùng (module Admin)
│   │   │   └── LoginPage.tsx          # Màn hình đăng nhập (cổng nhân sự /login và cổng quản trị /admin/login)
│   │   ├── services/                  # Các lớp API Client (Fetch API, tự gắn Bearer Token)
│   │   ├── contexts/                  # React Context (AuthContext)
│   │   ├── hooks/                     # Custom hooks (useCompanyProfile)
│   │   ├── utils/                     # Tiện ích định dạng tiền tệ VNĐ, ngày giờ, địa chỉ, điều kiện tìm kiếm
│   │   ├── App.tsx                    # Định tuyến ứng dụng React Router v7
│   │   └── App.css                    # Hệ thống định kiểu CSS Enterprise Theme (Light/Dark mode)
│   ├── package.json                   # Cấu hình gói và thư viện Web
│   └── vite.config.ts                 # Cấu hình trình đóng gói Vite
│
└── mobile/                            # Phân hệ Mobile App (React Native & Expo Router)
    ├── src/
    │   ├── app/                       # File-based routing theo Expo Router:
    │   │   ├── (staff)/               # Nhóm màn hình tác nghiệp (giao diện đổi theo vai trò):
    │   │   │   ├── dashboard.tsx      # Trang chủ: Thẻ công nhanh, ca làm việc hôm nay
    │   │   │   ├── attendance.tsx     # Chấm công GPS Geofence + chụp ảnh Selfie tại quầy
    │   │   │   ├── schedules.tsx      # Xem lịch làm việc phân ca theo tuần
    │   │   │   ├── requests.tsx       # Tạo và theo dõi tiến trình duyệt đơn nghỉ phép / OT
    │   │   │   ├── activity.tsx       # Lịch sử cá nhân hoặc hoạt động đội ngũ với cấp quản lý
    │   │   │   ├── summary.tsx        # Tra cứu tổng hợp ngày công và thu nhập tháng
    │   │   │   ├── account.tsx        # Thông tin cá nhân
    │   │   │   ├── settings.tsx       # Cài đặt ứng dụng
    │   │   │   └── password.tsx       # Đổi mật khẩu
    │   │   └── login.tsx              # Màn hình đăng nhập di động
    │   ├── services/                  # Dịch vụ GPS Geofence, chụp ảnh, gửi API chấm công
    │   └── contexts/                  # Quản lý phiên đăng nhập, tùy chọn và thông báo
    ├── app.json                       # Cấu hình Expo Application
    └── package.json                   # Danh mục thư viện ứng dụng di động
```

---

## **Bài Toán & Bối Cảnh Nghiệp Vụ**

Tại chuỗi cửa hàng bán lẻ thiết bị công nghệ TechZone, các hoạt động quản trị nguồn nhân lực phải đối mặt với các bài toán đặc thù của ngành bán lẻ:

1. **Vận hành phân tán đa chi nhánh & Phân ca kíp phức tạp:** Các cửa hàng Flagship (Quận 1, Quận 3, Quận 6, Bình Thạnh, Tân Bình...) mở cửa từ 08:00 đến 21:00 hàng ngày, tổ chức thành 3 ca cho cửa hàng cùng 1 ca hành chính cho khối văn phòng:
   - **Ca Sáng:** 08:00 – 16:00 (7 giờ công)
   - **Ca Chiều:** 13:00 – 21:00 (8 giờ công)
   - **Ca Full cuối tuần:** 08:00 – 21:00 (11 giờ công)
   - **Ca Hành chính:** 08:00 – 17:00 (8 giờ công), Thứ 7 làm 08:00 – 12:00
   Nhân viên thường xuyên chuyển đổi ca, làm thêm giờ (OT) hoặc nhận lệnh tăng cường giữa các cửa hàng. Việc chấm công bằng vân tay truyền thống hay sổ sách thủ công bộc lộ nhiều kẽ hở, khó phát hiện gian lận và tốn hàng tuần đối soát ngày công cuối tháng.
2. **Quy tắc trễ giờ & Giảm trừ lương theo thời gian:**
   - Ân hạn điểm danh (Grace Period): Nhân viên được phép check-in trong vòng 15 phút đầu ca (Ví dụ: Ca sáng 08:00, check-in trước hoặc đúng 08:15 được tính đúng giờ).
   - Đi muộn sau phút thứ 15: Bị đánh dấu `LATE`, phạt vi phạm nội quy 50.000đ/lần và bị trừ lương theo toàn bộ số phút trễ.
   - Về sớm: Đánh dấu `EARLY` và trừ lương theo số phút về sớm, không có ân hạn.
   - Vắng không phép: Trừ 1 ngày công.
3. **Thu nhập gắn liền doanh số bán thiết bị (Hoa hồng công nghệ):** Thu nhập của nhân viên bán lẻ bao gồm:
   - Hoa hồng Điện thoại & Laptop: **1.0%** doanh số.
   - Hoa hồng Linh phụ kiện biên lợi nhuận cao: **3.0%** doanh số.
   - Thưởng vượt chỉ tiêu KPI: Đạt $\ge 100\%$ thưởng nóng **1.000.000đ**; Đạt $\ge 120\%$ thưởng nóng **2.000.000đ**.
   - Khấu trừ nghỉ không lương: `(Lương HĐ / Công chuẩn của kỳ) × Ngày nghỉ`.
4. **Quy trình phê duyệt phân cấp & Chống tự duyệt (No Self-Approval):**
   - Đơn xin nghỉ phép, nghỉ ốm, thai sản của nhân viên chi nhánh: Cửa hàng trưởng (Cấp 1) duyệt sơ bộ về quân số $\rightarrow$ Trưởng phòng HR (Cấp 2) duyệt chính thức về mặt quy chế.
   - Đơn xin nghỉ phép của HR Manager: **Tuyệt đối không được tự duyệt cho bản thân** mà phải được chuyển lên Ban Giám đốc (`DIRECTOR`) xét duyệt.

---

## **Thiết Kế Cơ Sở Dữ Liệu (Database Architecture)**

Cơ sở dữ liệu của hệ thống được xây dựng trên **Supabase Cloud (PostgreSQL 17)** với cấu trúc chuẩn hóa mức **3NF (Third Normal Form)**, gồm **56 bảng dữ liệu, 7 Views phân tích và các Stored Procedures / Functions** chuyên biệt:

### 1. Danh mục 56 Bảng Dữ Liệu Theo Phân Hệ

```mermaid
erDiagram
    users ||--o{ user_roles : has
    roles ||--o{ user_roles : assigned_to
    roles ||--o{ role_permissions : has
    permissions ||--o{ role_permissions : granted_to
    employees ||--o| users : links
    departments ||--o{ employees : contains
    positions ||--o{ employees : assigns
    stores ||--o{ employees : works_at
    employees ||--o{ contracts : signs
    employees ||--o{ attendances : records
    employees ||--o{ leave_requests : submits
    employees ||--o{ employee_sales : achieves
    employee_sales ||--o| commissions : calculates
    employees ||--o{ payrolls : receives
    payrolls ||--o{ payroll_details : contains
```

| STT | Phân hệ nghiệp vụ | Tên bảng dữ liệu | Mục đích và nội dung lưu trữ |
|:---:|---|---|---|
| 1 | **Phân quyền & Kiểm soát truy cập (RBAC)** | `roles` | Danh mục 5 vai trò hệ thống: `ADMIN`, `DIRECTOR`, `HR_MANAGER`, `STORE_MANAGER`, `EMPLOYEE`. |
| 2 | | `permissions` | Danh mục 18 quyền hạn chức năng chi tiết theo từng module nghiệp vụ. |
| 3 | | `role_permissions` | Bảng liên kết N-N xác định quyền chức năng của từng vai trò. |
| 4 | | `user_roles` | Bảng liên kết N-N gán vai trò cho người dùng (hỗ trợ 1 user có nhiều role). |
| 5 | | `users` | Tài khoản đăng nhập, mật khẩu băm bcrypt, trạng thái kích hoạt, liên kết với nhân sự. |
| 6 | | `audit_logs` | Nhật ký thanh tra lưu toàn bộ hành động (Action, Entity, `old_values` và `new_values` JSONB, IP). |
| 7 | **Cơ cấu Tổ chức & Định danh** | `departments` | Danh mục phòng ban trực thuộc (Ban Giám đốc, Phòng HR, Kế toán, Khối Cửa hàng...). |
| 8 | | `stores` | Danh mục các chi nhánh cửa hàng TechZone (Địa chỉ, số điện thoại, ngày mở cửa). |
| 9 | | `education_levels` | Danh mục trình độ học vấn (Đại học, Cao đẳng, Trung cấp, THPT...). |
| 10 | | `positions` | Danh mục vị trí chức danh, hệ số chức vụ, định mức phụ cấp và khoảng lương cơ bản. |
| 11 | | `company_profile` | Hồ sơ pháp lý công ty dùng cho hợp đồng và các biểu mẫu in. |
| 12 | **Hồ sơ Nhân sự & Hợp đồng** | `employees` | Bảng thực thể trung tâm: CCCD, thông tin liên lạc, mã nhân viên `TZ-xxx`, cột tự sinh `full_name`. |
| 13 | | `contracts` | Hợp đồng lao động điện tử: Mã `HD-YYYY-NNNN`, loại HĐ, lương cơ bản, lương đóng BH. |
| 14 | | `position_histories` | Lịch sử bổ nhiệm, điều chuyển cửa hàng và thăng chức của nhân viên. |
| 15 | | `resignation_requests` | Hồ sơ đơn xin thôi việc, biên bản bàn giao thiết bị, thanh lý hợp đồng. |
| 16 | **Chấm công & Định vị Geofence** | `work_shifts` | Danh mục 4 ca làm việc (Ca Sáng, Ca Chiều, Ca Full cuối tuần, Ca Hành chính). |
| 17 | | `work_schedules` | Lịch phân ca chi nhánh (Unique ràng buộc: `employee_id` + `work_date`). |
| 18 | | `work_schedule_audits` | Nhật ký kiểm toán lịch sử điều chỉnh phân ca. |
| 19 | | `fixed_schedule_rules` | Quy tắc phân ca cố định theo ngày trong tuần của chi nhánh. |
| 20 | | `fixed_schedule_audits` | Lịch sử sửa đổi các quy tắc phân ca cố định. |
| 21 | | `attendances` | Dữ liệu chấm công hàng ngày: Giờ vào, giờ ra, số phút trễ, về sớm, giờ OT, trạng thái ngày công. |
| 22 | | `attendance_photo_proofs` | Ảnh chụp selfie làm bằng chứng lúc check-in/out tại cửa hàng. |
| 23 | | `mobile_attendance_proofs` | Bằng chứng điểm danh từ ứng dụng di động kèm tọa độ GPS và thiết bị. |
| 24 | | `store_geofences` | Tọa độ GPS ranh giới ảo cửa hàng (Latitude, Longitude, Radius mét). |
| 25 | | `mobile_store_geofences` | Cấu hình Geofence đồng bộ dành riêng cho ứng dụng di động. |
| 26 | | `store_web_attendance_networks`| Cấu hình dải mạng IP / Wi-Fi điểm danh tại quầy POS cửa hàng. |
| 27 | | `attendance_overtime_approvals`| Bản ghi phê duyệt làm thêm giờ gắn liền với phiên chấm công. |
| 28 | **Quản lý Làm thêm giờ (Overtime - OT)**| `overtime_requests` | Đơn đăng ký làm thêm giờ của nhân viên trước hoặc sau ca làm việc. |
| 29 | | `overtime_request_events` | Chuỗi sự kiện trạng thái đơn OT (State Machine Append-Only). |
| 30 | | `overtime_reconciliations` | Dữ liệu đối soát giữa giờ làm thêm đăng ký và thời gian thực tế ghi nhận trên bảng công. |
| 31 | | `overtime_reconciliation_cases` | Hồ sơ giải quyết các trường hợp bất thường hoặc sai lệch giờ OT. |
| 32 | | `overtime_reconciliation_events`| Nhật ký sự kiện đối soát OT bất biến (Append-Only Audit). |
| 33 | | `overtime_reconciliation_case_events`| Nhật ký chi tiết tiến trình xử lý vụ việc đối soát OT. |
| 34 | **Nghỉ phép & Đơn từ 2 Cấp** | `leave_types` | Danh mục loại đơn: `PHEP_NAM` (Phép năm), `NGHI_OM` (Ốm đau), `THAI_SAN` (Thai sản), `VIEC_RIENG` (Việc riêng hưởng lương), `KHONG_LUONG` (Không lương), `THOI_VIEC` (Thôi việc). |
| 35 | | `leave_requests` | Đơn xin nghỉ phép với các trường định danh người duyệt Cấp 1, Cấp 2 và Giám đốc. |
| 36 | **Doanh số, Tiền lương & Hoa hồng** | `employee_sales` | Doanh thu bán lẻ 3 ngành hàng (Điện thoại, Laptop, Phụ kiện) và tỷ lệ đạt KPI. |
| 37 | | `commissions` | Tiền hoa hồng chi tiết được trích theo tỷ lệ sản phẩm công nghệ. |
| 38 | | `payrolls` | Bảng lương tháng tổng hợp: Lương CB, OT, phụ cấp, hoa hồng, bảo hiểm, phạt, Net thực lĩnh. |
| 39 | | `payroll_details` | Chi tiết các khoản và công thức tính lương của từng nhân viên phục vụ tra cứu minh bạch. |
| 40 | | `payroll_calculation_runs` | Nhật ký các phiên chạy chốt lương toàn chuỗi. |
| 41 | | `payroll_manual_adjustments` | Các khoản điều chỉnh lương bổ sung thủ công có lý do phê duyệt. |
| 42 | | `payroll_period_bonuses` | Các khoản tiền thưởng theo kỳ (Thưởng lễ theo hệ số chức vụ, thưởng nóng KPI). |
| 43 | | `payroll_policy_settings` | Bảng cấu hình các thông số chính sách lương động toàn hệ thống. |
| 44 | | `public_holidays` | Danh mục ngày Lễ, Tết dùng để tính công chuẩn và hệ số OT. |
| 45 | | `payroll_period_overrides` | Giá trị công chuẩn ghi đè và khóa theo từng kỳ lương. |
| 46 | | `payroll_import_batches` | Các lô nhập dữ liệu lương từ file Excel. |
| 47 | | `payroll_import_overrides` | Số liệu ghi đè theo nhân viên từ lô nhập Excel. |
| 48 | **Quản trị Dự án & Phụ cấp** | `projects` | Danh mục các dự án nâng cấp kinh doanh và mở điểm bán mới. |
| 49 | | `project_roles` | Danh mục vai trò trong dự án: `PROJECT_MANAGER`, `CORE_MEMBER`, `MEMBER`. |
| 50 | | `project_role_allowances` | Định mức tiền phụ cấp hàng tháng theo từng vai trò dự án. |
| 51 | | `project_members` | Danh sách nhân viên tham gia dự án và phụ cấp được nhận. |
| 52 | **Thông báo & Tương tác** | `notifications` | Hộp thư thông báo hệ thống gửi đến người dùng. |
| 53 | | `notification_reads` | Trạng thái đã đọc thông báo của người dùng. |
| 54 | **Trí tuệ Nhân tạo (AI RAG)** | `policy_embeddings` | Bảng vector lưu trữ các đoạn văn bản quy chế (`pgvector`, `gemini-embedding-001` 1024 chiều). |
| 55 | | `ai_chat_messages` | Lịch sử tin nhắn hội thoại giữa nhân viên và trợ lý ảo AI. |
| 56 | | `ai_chat_action_proposals` | Đề xuất hành động nghiệp vụ có xác nhận của con người (HITL Action Proposals). |

---

### 2. Danh mục 7 Views Cơ Sở Dữ Liệu

Hệ thống tối ưu hóa hiệu năng truy vấn và kết xuất báo cáo thông qua 7 Views quản trị:
1. **`v_annual_salary_summary`**: Tổng hợp thu nhập 12 tháng của nhân viên (Tổng Gross, Tổng Net, Tổng Bảo hiểm, Tổng Thuế TNCN) phục vụ quyết toán thuế và in phiếu lương năm chuẩn A4.
2. **`v_monthly_hr_status_report`**: Thống kê biến động nhân sự hàng tháng theo trạng thái (`ACTIVE`, `PROBATION`, `ON_LEAVE`, `RESIGNED`), tỷ trọng biên chế và biểu đồ tuyển dụng.
3. **`v_hr_demographics_report`**: Phân tích cơ cấu nhân sự đa chiều phục vụ biểu đồ Dashboard: Theo trình độ học vấn, theo thâm niên làm việc và theo 4 khung bậc mức lương.
4. **`v_user_active_permissions`**: Phân giải tự động toàn bộ quyền chức năng hiệu lực của người dùng dựa trên tất cả các vai trò được gán, loại bỏ trùng lặp.
5. **`v_attendance_photo_proof_monitor`**: Giám sát bằng chứng ảnh chụp selfie khi check-in/out đối chiếu với tọa độ GPS Geofence.
6. **`v_overtime_verified_current`**: Bảng tổng hợp các giờ làm thêm OT đã được xác thực và đối soát hợp lệ trong kỳ lương hiện hành.
7. **`v_payroll_period_working_days`**: Công chuẩn từng kỳ lương: số ngày tự tính (trừ Chủ nhật, ngày Lễ), giá trị ghi đè thủ công và giá trị đã khóa khi chốt kỳ.

---

### 3. Stored Procedures & Database Functions Cốt Lõi

Toàn bộ logic tính toán tài chính nhạy cảm được đóng gói thành các hàm và thủ tục lưu trữ (Stored Procedures) thực thi trực tiếp trong PostgreSQL:

- **`sp_calculate_monthly_commission(period VARCHAR)`**:  
  Tự động duyệt qua toàn bộ bản ghi bán hàng trong kỳ `period`, tính hoa hồng lũy kế (1% Điện thoại, 1% Laptop, 3% Phụ kiện) và thưởng nóng KPI (1.000.000đ khi đạt 100%, 2.000.000đ khi đạt 120%), sau đó ghi vào bảng `commissions`.
- **`sp_generate_monthly_payroll(period VARCHAR, hr_id INT)`**:  
  Thủ tục tính lương toàn chuỗi: Lấy công chuẩn của kỳ từ `fn_payroll_standard_days`, trừ lương do vắng mặt/đi trễ (`time_deduction_amount`), cộng tiền OT, cộng 3 loại phụ cấp (chức vụ, thâm niên, dự án), cộng 2 loại thưởng (thưởng lễ theo hệ số `holiday_bonus = 1.000.000đ × position_coefficient`, thưởng KPI), trừ bảo hiểm bắt buộc 10.5%, trừ phạt đi muộn và tự động sinh tối đa 14 dòng giải trình toán học vào `payroll_details`.
- **`fn_payroll_standard_days(period)`**:  
  Trả về công chuẩn áp dụng cho kỳ lương theo lịch, ngày Lễ và giá trị ghi đè của kỳ.
- **`fn_verify_store_geofence(p_store_id, p_lat, p_lng, p_radius)`**:  
  Hàm tính toán khoảng cách Haversine giữa tọa độ GPS của thiết bị điểm danh và tọa độ gốc của cửa hàng trên mặt cầu Trái Đất, trả về kết quả hợp lệ nếu trong bán kính quy định.

---

## **Hệ Thống Phân Quyền Bảo Mật (RBAC System)**

Hệ thống triển khai cơ chế kiểm soát truy cập dựa trên vai trò (**Role-Based Access Control - RBAC**) đa tầng. Mỗi API được kiểm tra qua **3 lớp**:

1. **Tách module (Portal):** `ADMIN` chỉ dùng module Quản trị hệ thống. Dependency `staff_scope` gắn ở `backend/app/api/v1/router.py` cho toàn bộ router nghiệp vụ (nhân sự, hợp đồng, chấm công, phân ca, OT, nghỉ phép, thôi việc, lương, báo cáo, AI Chatbot): trong các router này `get_current_user` đổi role `ADMIN` thành `EMPLOYEE`, nên tài khoản quản trị chỉ thấy và thao tác dữ liệu **của chính mình** (cần gắn hồ sơ nhân viên). Các router quản trị (`users`, `roles`, `audit-logs`, `stores`, `admin`) vẫn thấy role `ADMIN`. Ở frontend, tài khoản `ADMIN` chỉ đăng nhập được tại `/admin/login`; các role khác chỉ đăng nhập tại `/login`.
2. **Vai trò (Role):** dependency `require_roles([...])` / `require_strict_roles([...])` trong `backend/app/api/deps.py` chặn ngay ở cửa API. **Không vai trò nào được bỏ qua kiểm tra**: mỗi endpoint phải ghi rõ vai trò được phép.
3. **Phạm vi dữ liệu (Scope):** trong từng endpoint, dữ liệu được lọc theo cấp: *toàn chuỗi* (`DIRECTOR`, `HR_MANAGER`) → *cửa hàng phụ trách* (`STORE_MANAGER`) → *chỉ bản thân* (`EMPLOYEE`).

### 1. Danh mục 5 Vai Trò Cốt Lõi (Roles)

| Mã vai trò (`role_code`) | Tên vai trò | Trách nhiệm và quyền hạn thực tế trong doanh nghiệp TechZone |
|---|---|---|
| **`ADMIN`** | **Quản trị viên hệ thống (kỹ thuật)** | Dùng **module riêng** `/admin`: quản lý tài khoản (tạo, sửa, khóa/mở, reset mật khẩu về mặc định `TechZone@2026`, gán vai trò), quản lý cửa hàng & GPS, tra cứu `audit_logs`, chạy tác vụ bảo trì (đồng bộ trạng thái nhân viên theo hợp đồng). Ở nghiệp vụ, `ADMIN` chỉ có **phần cá nhân như một nhân viên** (chấm công, lịch ca, đơn nghỉ/OT/thôi việc, phiếu lương & hợp đồng, dự án, nhật ký của bản thân); đơn của `ADMIN` do Giám đốc duyệt. Không xem hay xử lý dữ liệu của người khác. |
| **`DIRECTOR`** | **Giám đốc điều hành** | Cấp quản lý cao nhất (BOD). Có quyền nghiệp vụ như HR (hồ sơ, hợp đồng, lương, cấu hình lương), xem báo cáo quản trị. **Là người duyệt đơn nghỉ phép, đơn thôi việc của HR Manager**, duyệt tăng ca (OT), quản lý lịch phân ca của HR, xóa dự án. |
| **`HR_MANAGER`** | **Trưởng phòng Nhân sự** | Quản lý hồ sơ nhân sự, hợp đồng lao động, thăng chức/điều chuyển, thôi việc; duyệt nghỉ phép Cấp 2, duyệt & đối soát OT, xử lý phiên chấm công bất thường; tính, chốt, chi trả lương; cấu hình chính sách lương; xem báo cáo. |
| **`STORE_MANAGER`** | **Cửa hàng trưởng** | Chỉ trong chi nhánh phụ trách: phân ca, theo dõi chấm công, duyệt nghỉ phép Cấp 1, tạo đơn nghỉ hộ và đề xuất OT cho nhân viên, ghi nhận doanh số, xem phiếu lương **đã duyệt** của nhân viên cửa hàng. Không tự phân ca hay đề xuất OT cho chính mình. |
| **`EMPLOYEE`** | **Nhân viên bán lẻ / Kỹ thuật** | Chấm công GPS Geofence + selfie, xem lịch làm việc, nộp đơn nghỉ phép / đăng ký OT, xem doanh số và phiếu lương **đã duyệt** của chính mình. Chỉ thấy dữ liệu của bản thân (kể cả lịch nghỉ). |

---

### 2. Danh mục 18 Quyền Chức Năng Chi Tiết (Permissions)

> ⚠️ **Lưu ý:** Bảng `permissions` / `role_permissions` trong CSDL là **tài liệu mô tả nghiệp vụ** (được đưa vào JWT và hiển thị ở `/roles/matrix`). Quyền **thực thi** được kiểm tra trong code theo vai trò và phạm vi, xem [Ma trận phân quyền thực thi](#3-ma-trận-phân-quyền-thực-thi-rbac-matrix).

| Phân hệ (Module) | Mã quyền (`permission_code`) | Tên quyền chức năng |
|---|---|---|
| **`[ATTENDANCE]`** | `attendance:record` | Chấm công check-in / check-out tại cửa hàng |
| | `attendance:manage_store` | Theo dõi và quản lý bảng chấm công chi nhánh cửa hàng |
| **`[EMPLOYEE]`** | `employee:create` | Thêm mới hồ sơ nhân sự vào hệ thống |
| | `employee:update` | Cập nhật hồ sơ nhân sự, thăng chức, điều chuyển chi nhánh |
| | `employee:delete` | Sa thải / chấm dứt hợp đồng nhân sự (`RESIGNED`) |
| | `employee:view_all` | Xem danh sách toàn bộ hồ sơ nhân sự toàn chuỗi |
| **`[LEAVE]`** | `leave:create` | Nộp đơn xin nghỉ phép, nghỉ ốm, thai sản, thôi việc, OT |
| | `leave:approve_store` | Cửa hàng trưởng phê duyệt sơ bộ đơn từ chi nhánh (Cấp 1) |
| | `leave:approve_hr` | Phê duyệt đơn từ chính thức cấp công ty (Cấp 2 / Giám đốc) |
| **`[PAYROLL]`** | `payroll:calculate` | Chốt ngày công và thực thi thủ tục tính toán bảng lương tháng |
| | `payroll:view_own` | Xem và in phiếu lương cá nhân theo tháng / năm |
| | `payroll:view_all` | Xem và xuất báo cáo quỹ lương toàn chuỗi chi nhánh |
| **`[REPORT]`** | `report:hr_monthly` | Xem báo cáo biến động nhân sự tháng (Active, On-leave, Resigned) |
| | `report:demographics` | Xem báo cáo phân tích cơ cấu (Học vấn, thâm niên, mức lương) |
| **`[STORE]`** | `store:view_own` | Xem nhân viên và dữ liệu thuộc chi nhánh mình phụ trách |
| **`[SYSTEM]`** | `user:manage` | Quản lý tài khoản người dùng hệ thống (Tạo, khóa, kích hoạt) |
| | `role:assign` | Phân quyền vai trò người dùng trong hệ thống |
| | `audit:view` | Truy cập và tra cứu nhật ký kiểm toán hệ thống (`audit_logs`) |

---

### 3. Ma Trận Phân Quyền Thực Thi (RBAC Matrix)

Ma trận dưới đây phản ánh **đúng quyền được kiểm tra trong code backend**.
Ký hiệu: ✅ toàn chuỗi · 🏬 chỉ cửa hàng phụ trách · 👤 chỉ dữ liệu của bản thân · ❌ không có quyền.

| Phân hệ | Chức năng | `ADMIN` | `DIRECTOR` | `HR_MANAGER` | `STORE_MANAGER` | `EMPLOYEE` |
|---|---|:---:|:---:|:---:|:---:|:---:|
| **Hệ thống** *(module `/admin`)* | Quản lý tài khoản, gán vai trò, khóa/mở | ✅ | ❌ | ❌ | ❌ | ❌ |
| | Reset mật khẩu về mặc định `TechZone@2026` (chỉ cần xác nhận) | ✅ | ❌ | ❌ | ❌ | ❌ |
| | Quản lý cửa hàng & GPS | ✅ | ❌ | ❌ | ❌ | ❌ |
| | Nhật ký kiểm toán (`audit_logs`) | ✅ | ❌ | ❌ | ❌ | ❌ |
| | Xem danh mục vai trò & ma trận phân quyền | ✅ | ❌ | ❌ | ❌ | ❌ |
| **Nhân sự** | Xem hồ sơ nhân viên | 👤 | ✅ | ✅ | 🏬 | 👤 |
| | Thêm / sửa / cho thôi việc / thăng chức, điều chuyển | ❌ | ✅ | ✅ | ❌ | ❌ |
| **Hợp đồng** | Xem hợp đồng (lương cơ bản chỉ hiện với HR, Giám đốc) | 👤 | ✅ | ✅ | 🏬 | 👤 |
| | Tạo / sửa / kích hoạt / gia hạn / chấm dứt / hủy | ❌ | ✅ | ✅ | ❌ | ❌ |
| | Đồng bộ trạng thái nhân viên theo hợp đồng | ✅ | ✅ | ✅ | ❌ | ❌ |
| **Thôi việc** | Xem / tạo đơn / hoàn tất / hủy | ❌ | ✅ | ✅ | ❌ | ❌ |
| | Duyệt / từ chối đơn của Nhân viên, Cửa hàng trưởng | ❌ | ❌ | ✅ | ❌ | ❌ |
| | Duyệt / từ chối đơn của HR Manager | ❌ | ✅ | ❌ | ❌ | ❌ |
| **Nghỉ phép** | Nộp đơn nghỉ của bản thân | 👤 | 👤 | 👤 | 👤 | 👤 |
| | Tạo đơn hộ nhân viên khác | ❌ | ❌ | ✅ | 🏬 | ❌ |
| | Xem danh sách đơn & lịch nghỉ | 👤 | ✅ | ✅ | 🏬 | 👤 |
| | Duyệt Cấp 1 | ❌ | ✅ | ❌ | 🏬 | ❌ |
| | Duyệt Cấp 2 (đơn của HR: chỉ Giám đốc) | ❌ | ✅ | ✅ | ❌ | ❌ |
| | Từ chối đơn | ❌ | ✅ | ✅ | 🏬 | ❌ |
| **Chấm công** | Check-in / check-out | 👤 | 👤 | 👤 | 👤 | 👤 |
| | Xem bảng công | 👤 | ✅ | ✅ | 🏬 | 👤 |
| | Xử lý phiên chấm công bất thường | ❌ | ✅ | ✅ | ❌ | ❌ |
| **Phân ca** | Xem lịch làm việc | 👤 | ✅ | ✅ | 🏬 | 👤 |
| | Phân ca / lịch cố định (lịch của HR: chỉ Giám đốc) | ❌ | ✅ | ✅ | 🏬 | ❌ |
| **Tăng ca (OT)** | Đề xuất OT cho nhân viên | ❌ | ❌ | ❌ | 🏬 | ❌ |
| | Tự đăng ký OT | 👤 | ❌ | ❌ | ❌ | 👤 |
| | Duyệt / từ chối / thu hồi / điều chỉnh OT | ❌ | ✅ | ✅ | ❌ | ❌ |
| | Đối soát OT, yêu cầu giải trình | ❌ | ✅ | ✅ | ❌ | ❌ |
| **Doanh số** | Ghi nhận doanh số | ❌ | ✅ | ✅ | 🏬 | ❌ |
| **Lương** | Xem bảng lương & phiếu lương | 👤 *(đã duyệt)* | ✅ | ✅ | 🏬 *(đã duyệt)* | 👤 *(đã duyệt)* |
| | Tính / chốt / chi trả / mở lại kỳ lương, điều chỉnh phiếu | ❌ | ✅ | ✅ | ❌ | ❌ |
| | Cấu hình chính sách lương, ngày lễ, công chuẩn, phụ cấp | ❌ | ✅ | ✅ | ❌ | ❌ |
| **Dự án** | Tạo / sửa dự án, thành viên, phụ cấp vai trò | ❌ | ✅ | ✅ | ❌ | ❌ |
| | Xóa dự án | ❌ | ✅ | ❌ | ❌ | ❌ |
| **Báo cáo** | Trung tâm báo cáo & KPI, xuất Excel | ❌ | ✅ | ✅ | ❌ | ❌ |

> Cột `ADMIN` ở các phân hệ nghiệp vụ giống hệt cột `EMPLOYEE`: `staff_scope` đổi `ADMIN` thành `EMPLOYEE` ở tầng router. Đồng bộ trạng thái nhân viên của `ADMIN` chạy qua `/admin/sync-employee-statuses`. Trợ lý AI (Chatbot) áp dụng cùng quy tắc phạm vi: ví dụ Cửa hàng trưởng chỉ tra cứu được lương **đã duyệt** của nhân viên cửa hàng mình.

---

### 4. Cơ Chế Phê Duyệt Không Tự Duyệt (No Self-Approval Principle)

Hệ thống áp dụng nghiêm ngặt nguyên tắc quản trị xung đột lợi ích:
- **Nhân viên cửa hàng:** Nộp đơn nghỉ $\rightarrow$ Cửa hàng trưởng duyệt Cấp 1 $\rightarrow$ Trưởng phòng HR duyệt Cấp 2.
- **Cửa hàng trưởng:** Nộp đơn nghỉ $\rightarrow$ Tự động bỏ qua Cấp 1 $\rightarrow$ Trưởng phòng HR duyệt trực tiếp.
- **Trưởng phòng HR:** Nộp đơn nghỉ $\rightarrow$ Hệ thống chặn HR tự duyệt đơn của chính mình; đơn được chuyển thẳng lên Giám đốc (`DIRECTOR`) xét duyệt qua trường `director_approver_id` và `director_approved_at`.
- **Đơn thôi việc:** Đơn của Nhân viên / Cửa hàng trưởng do HR duyệt; đơn của HR Manager **chỉ** Giám đốc duyệt. Không ai duyệt hoặc từ chối đơn của chính mình.
- **Tăng ca (OT):** Người tạo đơn hoặc chính nhân viên được giao OT không được tự duyệt, tự thu hồi hay tự duyệt điều chỉnh; Cửa hàng trưởng không đề xuất OT cho chính mình.
- **Phân ca:** Cửa hàng trưởng không tự phân/sửa/hủy lịch của bản thân; lịch của HR chỉ Giám đốc quản lý.

---

## **Tổng Quan Kiến Trúc & Công Nghệ**

### 1. Backend API (FastAPI & SQLAlchemy 2.0 Async)
- **FastAPI Framework:** Kiến trúc ASGI xử lý bất đồng bộ (Asynchronous I/O).
- **PostgreSQL Async Engine:** Sử dụng thư viện `asyncpg` kết hợp `SQLAlchemy 2.0 AsyncSession` cho truy cập CSDL không chặn luồng.
- **Bảo mật & Token:** Mật khẩu được mã hóa an toàn qua thuật toán `bcrypt` với muối băm tự sinh; JWT Token được ký bảo mật bằng thuật toán `HS256` có thời hạn 480 phút; tạm chặn đăng nhập sau 5 lần sai trong 5 phút theo từng IP và tài khoản.

### 2. Frontend Web Portal (React 19 & TypeScript)
- **React 19 & Vite 8:** Trình dựng giao diện thế hệ mới nhất với tốc độ tải trang gần như tức thì.
- **Bản đồ TrackAsia GL:** Tích hợp dịch vụ bản đồ số Việt Nam hiển thị trực quan mạng lưới cửa hàng và bán kính điểm danh Geofence.
- **Biểu đồ Quản trị Recharts:** Trực quan hóa dữ liệu cơ cấu học vấn, thâm niên, biến động tuyển dụng và quỹ lương.
- **In ấn Phiếu lương & Hợp đồng chuẩn A4:** Định dạng CSS Print chuyên nghiệp cho phép in hợp đồng lao động và phiếu lương chuẩn trang A4 sắc nét.

### 3. Mobile Application (React Native & Expo Router)
- **Expo SDK 58 & React Native 0.88:** Kiến trúc File-based Router hiện đại, hỗ trợ biên dịch đa nền tảng Android / iOS.
- **Định vị Geofence tại quầy:** Module `expo-location` đo đạc khoảng cách GPS với cửa hàng chi nhánh, tự động khóa nút check-in nếu nằm ngoài bán kính 100m.
- **Ảnh selfie làm bằng chứng:** Module `expo-image-picker` kết hợp nén ảnh chụp selfie gửi kèm phiên điểm danh.
- **Giao diện theo vai trò:** Nhân viên dùng các màn hình tác nghiệp; cấp quản lý có thêm dashboard, hoạt động đội ngũ, phân ca và xử lý đơn.

### 4. AI Chatbot Engine (LangGraph & Agentic RAG)

```mermaid
flowchart TD
    Start([Người dùng gửi câu hỏi / yêu cầu]) --> Guardrail{"Kiểm tra An toàn (Guardrail)"}
    Guardrail -- Vi phạm / Ngoài phạm vi --> Reject["Từ chối lịch sự (Out of Scope)"]
    Guardrail -- Hợp lệ --> Router{"Bộ định tuyến (Router Node)"}
    
    Router -- Tra cứu chính sách --> Retriever["Hybrid Retrieval (Vector + BM25 + RRF)"]
    Retriever --> Grader{"Chấm điểm liên quan (Self-RAG Grader)"}
    Grader -- Chưa đạt (<2 lần) --> Rewriter["Viết lại câu hỏi (Query Rewrite)"] --> Retriever
    Grader -- Đạt yêu cầu --> Generator["Sinh câu trả lời từ tài liệu chuẩn"]
    
    Router -- Thao tác nghiệp vụ --> ToolNode["Thực thi Công cụ (Tool-calling)"]
    ToolNode --> ToolExec["Lấy bảng công / Bảng lương / Tạo đơn nghỉ"]
    ToolExec --> ActionCheck{"Có yêu cầu xác nhận (HITL)?"}
    ActionCheck -- Cần xác nhận --> ActionCard["Trả Proposal Card cho người dùng"]
    ActionCheck -- Tự động --> Generator
    
    Generator --> Sanitizer["Che giấu dữ liệu nhạy cảm (PII / Payroll)"]
    Sanitizer --> End([Trả lời người dùng trên Widget])
```

- Đổi `LLM_MODEL` và `EMBEDDING_MODEL` trong `backend/app/core/config.py`, hoặc ghi đè trong `backend/.env`. Tên có dạng `provider/model`. Mỗi model có thể chọn nhà cung cấp riêng.
- Gemini mặc định dùng `gemini/gemini-3.5-flash-lite` và `gemini/gemini-embedding-001` với `GEMINI_API_KEY`. Để chuyển qua Mistral, đặt `MISTRAL_API_KEY` trong `backend/.env` và chọn `mistral/mistral-small-latest` cho LLM hoặc `mistral/mistral-embed` cho embedding.
- Để dùng Cohere, đặt `COHERE_API_KEY` trong `backend/.env` và chọn `cohere/command-a-03-2025` cho LLM hoặc `cohere/embed-multilingual-v3.0` cho embedding.
- Khi đổi model embedding, chọn model xuất vector 1024 chiều và chạy `python backend/scripts/ingest_pdfs_to_vectorstore.py` để nạp lại tài liệu. Khởi động lại backend sau khi đổi cấu hình. Nhánh tìm kiếm theo vector luôn lọc theo model embedding hiện tại.
- **Hybrid Retrieval & RRF:** Kết hợp tìm kiếm tương đồng Cosine Similarity trên `pgvector` với tìm kiếm từ khóa toàn văn `BM25`, hợp nhất kết quả theo thuật toán `Reciprocal Rank Fusion`.
- **Self-RAG Relevance Grader:** Tự động đánh giá sự liên quan giữa tài liệu trích xuất và câu hỏi; nếu độ liên quan thấp, tự động viết lại truy vấn (Query Rewriter tối đa 2 lần).
- **Human-In-The-Loop (HITL) Action Proposals:** Khi nhân viên yêu cầu nộp đơn nghỉ phép hoặc hủy đơn qua AI, hệ thống không tự ý ghi vào CSDL mà tạo một thẻ đề xuất (Proposal Card) để nhân viên bấm xác nhận trực quan.

---

## **Tính Năng Nổi Bật**

1. **Quản lý Vòng đời Nhân sự Tập trung:** Tự động sinh mã nhân viên chuẩn `TZ-xxx`, mã hợp đồng `HD-YYYY-NNNN`, xuất hợp đồng PDF theo hồ sơ công ty, tìm kiếm nhân sự nâng cao (nhiều trường, `AND`/`OR`/`NOT`), theo dõi thăng chức và tự động đồng bộ vai trò RBAC của User.
2. **Chấm công Thông minh Geofence:** Điểm danh GPS Geofence trong bán kính 100m tại chi nhánh kèm ảnh chụp selfie; bắt buộc đúng ca được phân; phát hiện đi trễ sau 15 phút ân hạn; phạt vi phạm và đối soát giờ OT tự động.
3. **Quy trình Duyệt đơn 2 Cấp Minh bạch:** Xử lý đơn nghỉ phép năm, ốm đau, thai sản, không lương và thôi việc với 2 cấp duyệt phân quyền; tự động tính và trừ số dư ngày phép năm còn lại.
4. **Động cơ Lương Doanh số Bán lẻ Thiết bị:** Tự động tính hoa hồng 1% ĐT/Laptop, 3% Phụ kiện, thưởng KPI 1M-2M, trích nộp bảo hiểm 10.5%, công chuẩn và hệ số OT theo kỳ (150%, 200%, 300%), nhập dữ liệu lương từ Excel và bẻ nhỏ các khoản vào phiếu lương.
5. **Trợ lý AI Doanh nghiệp (Agentic RAG):** Giải đáp thắc mắc quy chế, hướng dẫn xử lý quên check-out, tra cứu bảng lương/bảng công cá nhân an toàn và hỗ trợ tạo đơn nghỉ phép tự động.
6. **Module Quản trị hệ thống tách riêng:** Cổng đăng nhập `/admin/login` và giao diện riêng cho `ADMIN` gồm tài khoản & phân quyền, cửa hàng & GPS, nhật ký kiểm toán, bảo trì dữ liệu và phần cá nhân (chấm công, lịch ca, đơn từ, lương & hợp đồng như một nhân viên); reset mật khẩu là một thao tác có xác nhận, đưa về mật khẩu mặc định `TechZone@2026`.
7. **Báo cáo & Thống kê Quản trị Toàn diện:** Dashboard thời gian thực, báo cáo biến động nhân sự, báo cáo cơ cấu trình độ học vấn, thâm niên, khung bậc lương, xuất file Excel (`.xlsx`) và CSV chuẩn UTF-8.

---

## **Tài Khoản Đăng Nhập Mẫu (Seed Accounts)**

Hệ thống đã nạp sẵn **5 tài khoản đại diện cho 5 vai trò** để phục vụ chấm điểm và nghiệm thu đồ án:

| STT | Tài khoản (Username) | Mật khẩu | Vai trò (Role) | Họ và tên nhân sự | Chức danh thực tế | Kịch bản Demo đề xuất |
|:---:|:---|:---:|:---:|---|---|---|
| 1 | `tz001` | `TechZone@2026` | **`ADMIN`** | Nguyễn Văn An | Quản trị viên hệ thống | **Đăng nhập tại `/admin/login`.** Quản trị tài khoản & gán vai trò, reset mật khẩu, quản lý cửa hàng/GPS, kiểm tra nhật ký `audit_logs`, đồng bộ trạng thái nhân viên. Dùng phần **Cá nhân** trong `/admin` để chấm công, nộp đơn, xem lương như một nhân viên. |
| 2 | `tzdir` | `TechZone@2026` | **`DIRECTOR`** | Phạm Nguyệt Vượng | Giám đốc điều hành (Ban Giám đốc) | Xem báo cáo nhân sự & bảng lương toàn chuỗi, **phê duyệt đơn nghỉ/thôi việc của HR** (No Self-Approval), duyệt tăng ca (OT). |
| 3 | `tz002` | `TechZone@2026` | **`HR_MANAGER`** | Trần Thị Bình | Trưởng phòng Nhân sự | Quản lý hồ sơ nhân viên, duyệt đơn Cấp 2, thăng chức nhân viên, bấm nút chốt lương toàn chuỗi, xuất báo cáo Excel. |
| 4 | `tz003` | `TechZone@2026` | **`STORE_MANAGER`** | Lê Văn Cường | Cửa hàng trưởng TechZone Q1 | Quản lý nhân viên chi nhánh Q1, phân ca tuần, duyệt đơn Cấp 1, nhập doanh số bán lẻ 3 ngành hàng. |
| 5 | `tz004` | `TechZone@2026` | **`EMPLOYEE`** | Phạm Quốc Dũng | Nhân viên Tư vấn Bán hàng (Q3) | Chấm công GPS Geofence + Selfie trên Mobile, nộp đơn nghỉ phép, xem doanh số đạt KPI, tra cứu phiếu lương cá nhân. |

*(Ngoài ra còn có tài khoản phụ `tz005` / `TechZone@2026` - Vai trò `EMPLOYEE` đại diện cho Kỹ thuật viên chi nhánh Tân Bình).*

> ℹ️ Tài khoản `ADMIN` nên là tài khoản thuần, không gắn hồ sơ nhân viên và không kiêm vai trò khác. Phần **Cá nhân** trong `/admin` chỉ hiện khi tài khoản gắn hồ sơ nhân viên (như `tz001` gắn TZ-001).

Bộ dữ liệu demo gồm 60 nhân viên, được nạp bằng `backend/scripts/seed_clean_data.py`.

> ⚠️ Script này **xóa dữ liệu nhân sự và nghiệp vụ**. Luôn chạy thử trước, và chỉ trỏ `SEED_DATABASE_URL` vào database demo:
> ```powershell
> cd backend
> $env:SEED_DATABASE_URL="postgresql://..."
> python scripts/seed_clean_data.py --dry-run    # Chạy thử rồi rollback
> python scripts/seed_clean_data.py --yes-wipe   # Ghi thật
> ```

Endpoint `/auth/test-accounts` chỉ hoạt động khi đặt `ENABLE_DEMO_ACCOUNTS=true` trong `backend/.env`.

---

## **Cài Đặt & Hướng Dẫn Khởi Chạy**

### Yêu Cầu Môi Trường Tiên Quyết
- **Python**: Phiên bản 3.12 trở lên.
- **Node.js**: Phiên bản 20.19+ hoặc 22.12+ (kèm `npm`).
- **Git**: Đã cài đặt trên hệ điều hành.

---

### Cách 1: Khởi chạy 1 lệnh siêu tốc (Khuyên dùng)

Tại thư mục gốc dự án, thực thi script điều phối thông minh:
```powershell
python run.py
```
> Script sẽ tự động kiểm tra phụ thuộc Python và npm, sao chép file `.env` mẫu nếu thiếu và khởi chạy song song cả Backend FastAPI lẫn Frontend React Vite trong cùng một terminal. Nhấn `Ctrl + C` để dừng toàn bộ. Trên Windows có thể chạy `start_all.bat` để tự kích hoạt `venv` trước.
>
> Khi dùng Supabase, cấu hình `DATABASE_URL`, `SYNC_DATABASE_URL` và `JWT_SECRET_KEY` trong `backend/.env`. Dùng Trợ lý AI cần thêm API key của nhà cung cấp đã chọn.

Khi chạy PostgreSQL local, dùng [file SQL khởi tạo](database/techzone_hrm.sql) cho database trống. File đã có hồ sơ thai sản và chính sách phạt vắng không phép. [Hướng dẫn cài đặt](docs/local-database.md) có cả cách khởi tạo bằng Docker, cài trực tiếp trên Windows và nâng cấp database local đã có dữ liệu.

- **Frontend Web Portal:** `http://localhost:3000` (nhân sự đăng nhập tại `/login`)
- **Module Quản trị hệ thống:** `http://localhost:3000/admin/login` (chỉ tài khoản `ADMIN`)
- **Backend API Server:** `http://localhost:8000`
- **Tài liệu API Swagger UI:** `http://localhost:8000/docs`

---

### Cách 2: Khởi chạy thủ công từng phân hệ

#### Bước 1: Khởi chạy Backend (FastAPI)
```bash
# venv đặt ở thư mục gốc repo (start_all.bat, run.py và các script .ps1 đều dùng venv này)
python -m venv venv
# Kích hoạt venv (Windows):
.\venv\Scripts\activate
# Kích hoạt venv (Linux/macOS):
source venv/bin/activate

cd backend
pip install -r requirements.txt
copy .env.example .env   # Trên Windows (Linux: cp .env.example .env)
python run.py
```

#### Bước 2: Khởi chạy Frontend Web (React 19 + Vite)
```bash
cd frontend-web
npm install
copy .env.example .env   # Trên Windows (Linux: cp .env.example .env)
npm run dev
```

#### Bước 3: Khởi chạy Ứng dụng Mobile (Expo)
```bash
cd mobile
npm install
copy .env.example .env.local
npx expo start
```
> Nhấn `a` để mở trên Android Emulator, hoặc dùng điện thoại cài ứng dụng **Expo Go** quét mã QR trên màn hình console.

---

## **Tài Liệu API & Quy Trình Kiểm Thử**

### 1. Tài liệu Tương tác API Chuẩn OpenAPI
- **Swagger UI Interactive Documentation:** [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc Technical Specification:** [http://localhost:8000/redoc](http://localhost:8000/redoc)

### 2. Bộ Kiểm Thử Tự Động
Backend có **382 test case trong 54 file**, bao phủ phân quyền RBAC, tách module Admin, quy trình duyệt nghỉ 2 cấp, đối soát OT và chốt bảng lương:

```powershell
cd backend
$env:PYTHONPATH="."
pytest tests -v
```

> Một số test cần kết nối PostgreSQL thật qua `DATABASE_URL`. Các file `tests/test_*_postgres.py` còn có thể chạy riêng, ví dụ `python -m tests.test_attendance_postgres`.

Ứng dụng Mobile có bộ test riêng: `cd mobile && npm test`.

**Một số bộ test tiêu biểu:**
- `tests/test_phase1_security.py`: Kiểm thử xác thực JWT, mã hóa mật khẩu và phân quyền RBAC theo vai trò.
- `tests/test_admin_isolation.py`: Kiểm thử `ADMIN` được coi là `EMPLOYEE` ở mọi router nghiệp vụ (đúng thứ tự dependency), vẫn là `ADMIN` ở router quản trị, và các role khác bị chặn ở API quản trị.
- `tests/test_admin_reset_password.py`: Kiểm thử reset mật khẩu luôn đưa về mật khẩu mặc định `TechZone@2026`.
- `tests/test_phase1b_to_5.py`: Kiểm thử bộ máy LangGraph AI Chatbot, cơ chế Hybrid Retrieval, bảo mật Guardrails và Tool Calling.
- `tests/test_production_readiness.py`: Kiểm thử bộ nhớ đệm Policy Cache, tỷ lệ chịu lỗi và độ trễ phản hồi.
- `tests/test_leaves_workflow.py`: Kiểm thử vòng đời đơn nghỉ phép 2 cấp (Store duyệt $\rightarrow$ HR duyệt $\rightarrow$ Hoàn công).
- `tests/test_payrolls_workflow.py`: Kiểm thử tự động tính lương doanh số bán lẻ, hoa hồng phụ kiện và trích nộp bảo hiểm.

---

## Benchmark Ragas

Script chạy câu hỏi quy chế qua pipeline chatbot và database hiện tại. Báo cáo mới sẽ có bảy chỉ số Ragas, số lần tìm được tài liệu kỳ vọng, kết quả kiểm tra chặn câu hỏi và độ trễ pipeline. Script dùng ngữ cảnh nhân viên giả lập, không ghi lịch sử hội thoại hoặc xóa cache người dùng.

Bảy chỉ số gồm Faithfulness, Answer Relevancy, Context Precision, Context Recall, Factual Correctness (F1), Context Entity Recall và Noise Sensitivity (ngữ cảnh không liên quan). Noise Sensitivity càng thấp càng tốt, các chỉ số còn lại càng cao càng tốt.

```powershell
python backend/scripts/evaluate_ragas.py --chat-model gemini/gemini-3.5-flash-lite --limit 2
```

Bộ [70 câu đánh giá](backend/data/ragas_eval_cases.json) gồm 68 câu quy chế từ tám tài liệu TechZone và hai câu kiểm tra chatbot từ chối đúng. Mỗi câu quy chế có đáp án tham chiếu và mã tài liệu kỳ vọng. Bỏ `--limit 2` để chạy đủ bộ. Hai câu kiểm tra chặn luôn chạy.

`--chat-model` chỉ áp dụng cho lần chạy này. Dùng `--output` để chọn đường dẫn báo cáo, mặc định là [backend/data/ragas_evaluation_report.json](backend/data/ragas_evaluation_report.json). Điểm thiếu được lưu là `null` và không đưa vào trung bình. Báo cáo ghi số ca có điểm cho từng chỉ số.

---

## **Quy Ước Code (Coding Conventions)**

Hệ thống tuân thủ nghiêm ngặt các quy ước kỹ thuật sau nhằm bảo đảm tính nhất quán trên toàn bộ codebase:

1. **Quy chuẩn đặt tên (Naming Standards):**
   - **Database (PostgreSQL):** Định dạng `snake_case`, tên bảng ở dạng số nhiều (`employees`, `attendances`, `payrolls`, `stores`).
   - **Mã nguồn Python:** Định dạng `snake_case` cho hàm và biến (`calculate_payroll`, `employee_id`); `PascalCase` cho Classes (`EmployeeModel`, `UserBase`).
   - **API Payload (JSON):** Định dạng `camelCase` khi trao đổi giữa Frontend và Backend (`employeeId`, `workDate`, `grossIncome`).
   - **Frontend React/TypeScript:** Định dạng `PascalCase` cho tên Component (`DashboardPage.tsx`, `AiChatbotWidget.tsx`); `camelCase` cho hooks và utility functions (`useCompanyProfile.ts`).

2. **Quy chuẩn định danh nghiệp vụ:**
   - **Mã nhân viên:** Định dạng `TZ-xxx` (Ví dụ: `TZ-001`, `TZ-002`).
   - **Mã hợp đồng lao động:** Định dạng `HD-YYYY-NNNN` (Ví dụ: `HD-2026-0001`).
   - **Trạng thái nhân sự:** `PROBATION` (Thử việc), `ACTIVE` (Chính thức), `ON_LEAVE` (Nghỉ phép dài ngày/thai sản), `RESIGNED` (Đã thôi việc), `TERMINATED` (Chấm dứt).
   - **Trạng thái đơn từ:** `PENDING` (Chờ duyệt) $\rightarrow$ `STORE_APPROVED` (Cửa hàng trưởng duyệt) $\rightarrow$ `HR_APPROVED` (HR duyệt hoàn tất) hoặc `REJECTED` (Từ chối).

---

## **Hạn Chế & Hướng Phát Triển Tiếp Theo**

### Hạn chế hiện tại:
- Ứng dụng Mobile hiện yêu cầu thiết bị phải có kết nối Internet liên tục để gửi dữ liệu chấm công về máy chủ (chưa hỗ trợ lưu ngoại tuyến và đồng bộ ngầm khi mất mạng).
- Việc xác thực khuôn mặt khi chấm công tại cửa hàng hiện dựa trên ảnh chụp Selfie đối chiếu trực quan, chưa tích hợp mô hình AI nhận diện khuôn mặt sinh trắc học tự động (Face ID Verification).
- Bảng lương chưa tự tính thuế TNCN.
- Hệ thống chưa kết nối trực tiếp với các dòng máy chấm công vân tay vật lý (như ZKTeco, Ronald Jack) tại các cửa hàng cũ.

### Hướng phát triển trong tương lai:
- **Tích hợp OCR CCCD:** Tự động trích xuất thông tin cá nhân từ ảnh chụp Căn cước công dân gắn chip để điền hồ sơ nhân viên trong 5 giây.
- **Thuật toán Phân ca Tối ưu (Smart Auto-scheduling):** Ứng dụng thuật toán tối ưu hóa ràng buộc di truyền (Genetic Algorithm) để tự động xếp lịch ca làm việc cho nhân viên theo nguyện vọng cá nhân và dự báo lưu lượng khách hàng của chi nhánh.
- **Tích hợp Open Banking API:** Tự động kết nối cổng thanh toán của các ngân hàng thương mại (Vietcombank, MB, Techcombank) để chi trả lương tự động theo lô ngay khi bảng lương được phê duyệt.

---

## **Giấy Phép Bản Quyền (License)**

Đồ án được phát triển nhằm **phục vụ mục đích nghiên cứu và học tập** trong khuôn khổ môn học tại **Khoa Công nghệ Thông tin - Trường Đại học Sài Gòn (SGU)**.

Mã nguồn được phân phối dưới giấy phép [MIT License](LICENSE).

---

## **Tài Liệu Tham Khảo**

- [1] **Bộ Luật Lao Động Nước Cộng Hòa Xã Hội Chủ Nghĩa Việt Nam**, Luật số 45/2019/QH14 quy định về hợp đồng lao động, thời giờ làm việc, làm thêm giờ và nghỉ phép.
- [2] **FastAPI Documentation**, Tiêu chuẩn xây dựng Web API hiện đại với Python 3.10+: https://fastapi.tiangolo.com/
- [3] **SQLAlchemy 2.0 Async Documentation**, Hướng dẫn sử dụng Async Engine và mô hình ORM bất đồng bộ: https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
- [4] **React 19 Official Documentation**, Các tính năng hiện đại của React: https://react.dev/
- [5] **LangGraph Documentation**, Xây dựng hệ thống Agentic AI có trạng thái và chu trình điều khiển vòng lặp: https://langchain-ai.github.io/langgraph/
- [6] **Ragas Framework**, Đánh giá định lượng hệ thống Retrieval Augmented Generation: https://docs.ragas.io/
- [7] **Expo Documentation**, Nền tảng phát triển ứng dụng di động đa nền tảng với React Native: https://docs.expo.dev/
