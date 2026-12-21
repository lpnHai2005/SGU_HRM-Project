# Cài PostgreSQL local bằng file SQL trong repo

Cả hai phương án dùng [`techzone_hrm.sql`](../database/techzone_hrm.sql). File chứa lược đồ, dữ liệu mẫu, tài khoản ứng dụng và thủ tục tính lương, gồm cả hồ sơ thai sản và chính sách phạt vắng không phép. Chạy lệnh khôi phục một lần trên database trống để cài và chạy local.

Bản sao chứa dữ liệu nhân sự và mật khẩu tài khoản đã băm. Chỉ cấp quyền truy cập repo cho người được phép nhận dữ liệu này.

## 1. Chuẩn bị chung

Mở PowerShell từ thư mục gốc của repo. Cần Python 3.12 trở lên. Khi chạy web, cài thêm Node.js theo yêu cầu trong [README](../README.md).

```powershell
if (-not (Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
```

Nếu `JWT_SECRET_KEY` trong `backend/.env` đang trống, chạy lệnh dưới đây và dán kết quả vào giá trị của biến. Giữ `DATABASE_URL` và `SYNC_DATABASE_URL` nếu muốn chuyển về Supabase sau này.

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

## 2. Phương án có Docker

### Cài Docker Desktop trên Windows

1. Kiểm tra WSL bằng `wsl --version`. Nếu máy chưa cài WSL, mở PowerShell bằng quyền quản trị, chạy `wsl --install --no-distribution` rồi khởi động lại máy. Nếu Docker yêu cầu cập nhật WSL, chạy `wsl --update`. [Lệnh WSL của Microsoft](https://learn.microsoft.com/en-us/windows/wsl/basic-commands)
2. Tải bộ cài Docker Desktop cho Windows, chạy bộ cài và chọn WSL 2 nếu trình cài đặt hỏi. Mở Docker Desktop từ menu Start và chờ Docker Engine chạy. Docker Desktop đã bao gồm Docker Compose. [Hướng dẫn cài Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) · [Docker Compose](https://docs.docker.com/compose/install/)
3. Mở PowerShell và kiểm tra hai lệnh dưới đây. Lệnh đầu phải trả về `linux`, lệnh sau hiển thị phiên bản Compose. Nếu cả hai lệnh đã chạy được, tiếp tục đến bước cấu hình database.

```powershell
docker info --format '{{.OSType}}'
docker compose version
```

### Cấu hình database

Điền ba dòng trong `backend/.env`. Thay `MAT_KHAU_DOCKER` bằng mật khẩu local do bạn tạo. Bạn có thể chạy lại lệnh Python ở phần chuẩn bị để lấy một giá trị khác cho mật khẩu. Nếu file có sẵn các dòng mẫu bắt đầu bằng `#`, bỏ dấu `#`.

```dotenv
DATABASE_MODE="local"
LOCAL_POSTGRES_PASSWORD="MAT_KHAU_DOCKER"
LOCAL_DATABASE_URL="postgresql://postgres:${LOCAL_POSTGRES_PASSWORD}@127.0.0.1:55432/techzone_hrm"
```

### Khởi động PostgreSQL và nhập bản sao

Chạy từ thư mục gốc của repo:

```powershell
docker compose --env-file backend/.env up -d --wait db
docker compose --env-file backend/.env ps db
```

Lần đầu, Docker Compose tự tải image `pgvector/pgvector:pg17`, chạy PostgreSQL 17 có `pgvector` trong container và tạo database `techzone_hrm`. PostgreSQL trong container dùng cổng `5432`. Backend trên máy kết nối qua `127.0.0.1:55432`. [Image PostgreSQL của pgvector](https://github.com/pgvector/pgvector#docker)

Khi `ps db` báo `healthy`, chạy lệnh dưới đây để nạp `techzone_hrm.sql` vào database trống.

```powershell
python backend/scripts/restore_local_db.py docker
```

Dữ liệu được lưu trong Docker volume. Lần sau chỉ cần `docker compose --env-file backend/.env up -d --wait db` để mở lại database đã nhập. Dùng `docker compose --env-file backend/.env stop db` để dừng PostgreSQL.

## 3. Phương án không có Docker

### Cài PostgreSQL và pgvector trên Windows

1. Cài PostgreSQL 17 từ bản 17.11 trở lên, dùng cổng `5432` và ghi lại mật khẩu của tài khoản `postgres`. Khởi động dịch vụ PostgreSQL. [Bộ cài PostgreSQL cho Windows](https://www.postgresql.org/download/windows/) · [Thông tin bản cập nhật psql](https://www.postgresql.org/support/security/CVE-2026-18408/)
2. Thêm `C:\Program Files\PostgreSQL\17\bin` vào `PATH`, mở lại PowerShell và kiểm tra `psql --version` cùng `createdb --version`.
3. Cài `pgvector` cho cùng phiên bản PostgreSQL. Để biên dịch, cài Visual Studio Build Tools với bộ công cụ C++, mở **x64 Native Tools Command Prompt for VS** bằng quyền quản trị và chạy các lệnh dưới đây. Chỉnh `PGROOT` theo nơi đã cài PostgreSQL. [Hướng dẫn cài pgvector](https://github.com/pgvector/pgvector#installation)

```bat
git clone https://github.com/pgvector/pgvector.git
cd pgvector
set "PGROOT=C:\Program Files\PostgreSQL\17"
nmake /F Makefile.win
nmake /F Makefile.win install
```

### Tạo database và nhập bản sao

Quay lại PowerShell tại thư mục gốc của repo. Tạo database trống, sau đó dùng lệnh khôi phục để bật các extension và nạp `techzone_hrm.sql` trong một giao dịch. Dùng mật khẩu `postgres` local khi được hỏi.

```powershell
createdb -h 127.0.0.1 -p 5432 -U postgres -W techzone_hrm
python backend/scripts/restore_local_db.py native
```

Chỉnh `backend/.env` như sau. Thay `MAT_KHAU_POSTGRES` bằng mật khẩu bạn đã đặt. Nếu mật khẩu chứa ký tự đặc biệt như `@` hoặc `:`, mã hóa các ký tự đó theo chuẩn URL trong dòng `LOCAL_DATABASE_URL`.

```dotenv
DATABASE_MODE="local"
LOCAL_DATABASE_URL="postgresql://postgres:MAT_KHAU_POSTGRES@127.0.0.1:5432/techzone_hrm"
```

## 4. Nâng cấp database đang sử dụng

Nếu database hiện tại được khởi tạo từ bản SQL ngày 07/12/2026, hãy sao lưu rồi chạy hai migration theo thứ tự dưới đây. Migration thứ hai cập nhật cả khoản phạt vắng trên các phiếu đã chốt có ngày vắng không phép, vì vậy cần đối chiếu lại các phiếu bị ảnh hưởng.

1. [Hồ sơ và trợ cấp thai sản](../backend/migrations/20261222_maternity_bhxh_payroll.sql)
2. [Chính sách phạt vắng không phép](../backend/migrations/20261223_absent_penalty_policy.sql)

Database khởi tạo từ `techzone_hrm.sql` đã có cả hai thay đổi.

### Nâng cấp bằng Docker

Chạy từ thư mục gốc của repo. Đặt hai tệp migration vào container rồi chạy theo thứ tự. Nếu lệnh báo lỗi, xử lý lỗi trước khi tiếp tục.

```powershell
$composeArgs = @('compose', '--env-file', 'backend/.env')
foreach ($migration in @('20261222_maternity_bhxh_payroll.sql', '20261223_absent_penalty_policy.sql')) {
    docker @composeArgs cp "backend/migrations/$migration" "db:/tmp/$migration"
    if ($LASTEXITCODE -ne 0) { throw "Không sao chép được $migration" }

    docker @composeArgs exec -T db psql -X -U postgres -d techzone_hrm -v ON_ERROR_STOP=1 -f "/tmp/$migration"
    if ($LASTEXITCODE -ne 0) { throw "Chạy migration thất bại: $migration" }
}
```

### Nâng cấp PostgreSQL cài trực tiếp

Chạy từ thư mục gốc của repo và nhập mật khẩu `postgres` local khi được hỏi.

```powershell
psql -X -h 127.0.0.1 -p 5432 -U postgres -W -d techzone_hrm -v ON_ERROR_STOP=1 -f backend/migrations/20261222_maternity_bhxh_payroll.sql -f backend/migrations/20261223_absent_penalty_policy.sql
```

## 5. Chạy ứng dụng và đổi chế độ

Sau khi lệnh khôi phục báo `Restored ...`, chạy ứng dụng từ thư mục gốc:

```powershell
python run.py
```

Kiểm tra log backend có dòng `Kết nối PostgreSQL (local) thành công. Database: techzone_hrm`, rồi mở [web local](http://localhost:3000) và đăng nhập bằng tài khoản trong bản sao.

Để quay về Supabase, điền `DATABASE_URL` và `SYNC_DATABASE_URL` của Supabase, đổi `DATABASE_MODE="supabase"` rồi khởi động lại backend. Khi quay lại local, đổi thành `DATABASE_MODE="local"` và khởi động lại. Local và Supabase lưu thay đổi riêng.

| Lỗi | Cách xử lý |
| --- | --- |
| `failed to connect to the docker API` | Mở Docker Desktop, chờ Docker Engine chạy rồi thử lại `docker info --format '{{.OSType}}'`. |
| `already contains tables` | Database đã có bảng. Xem mục 4 nếu cần nâng cấp dữ liệu hiện có. |
| `extension "vector" is not available` | Cài pgvector cho đúng phiên bản PostgreSQL đang chạy, rồi chạy lại lệnh khôi phục. |
| `invalid command \restrict` | Cập nhật `psql` lên bản PostgreSQL 17.11 trở lên, rồi thử lại. |
| Backend không kết nối được | Kiểm tra PostgreSQL đang chạy, mật khẩu đúng và cổng khớp với phương án đã chọn (`55432` cho Docker hoặc `5432` cho bản cài trực tiếp). |
