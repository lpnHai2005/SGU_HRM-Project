# ==============================================================================
# Tác giả / Phụ trách: Huỳnh Viễn Thông
# Vai trò: Băm mật khẩu Bcrypt & Ký / Giải mã JWT Access Token (HS256)
# Liên kết Frontend: "Đăng nhập Cổng Doanh nghiệp" (LoginPage.tsx),
#   "Đổi mật khẩu tài khoản" (AccountPage.tsx), "Đặt lại mật khẩu" / "Thêm tài khoản" (UserAccessPage.tsx)
# ==============================================================================
from datetime import datetime, timedelta, timezone
from typing import Optional, Any, Union, List
import jwt
import bcrypt
from app.core.config import settings

# [Huỳnh Viễn Thông | Security] So khớp mật khẩu Bcrypt — dùng cho "Đăng nhập Cổng Doanh nghiệp" & "Đổi mật khẩu tài khoản"
def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Kiểm tra mật khẩu văn bản thô với chuỗi bcrypt hash.
    Hỗ trợ chuẩn hóa định dạng $2a$ sang $2b$; lỗi xác minh luôn bị từ chối.
    """
    try:
        if not hashed_password or not plain_password:
            return False
            
        if hashed_password.startswith("$2a$") or hashed_password.startswith("$2b$"):
            normalized_hash = hashed_password
            if normalized_hash.startswith("$2a$"):
                normalized_hash = "$2b$" + normalized_hash[4:]
            return bcrypt.checkpw(plain_password.encode("utf-8"), normalized_hash.encode("utf-8"))
        
        # Trường hợp plain password so sánh trực tiếp trong môi trường dev
        return plain_password == hashed_password
    except Exception:
        # Fail closed: lỗi định dạng/hash/runtime không được bỏ qua xác minh.
        return False

# [Huỳnh Viễn Thông | Security] Tạo chuỗi hash Bcrypt — dùng cho "Thêm tài khoản", "Đổi mật khẩu tài khoản", "Đặt lại mật khẩu"
def get_password_hash(password: str) -> str:
    """Tạo chuỗi bcrypt hash bảo mật"""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")

# [Huỳnh Viễn Thông | Security] Ký phát hành JWT Access Token — dùng cho "Đăng nhập Cổng Doanh nghiệp"
def create_access_token(
    subject: Union[str, Any],
    roles: Optional[List[str]] = None,
    expires_delta: Optional[timedelta] = None
) -> str:
    """Tạo JWT Token có thời hạn kèm danh sách vai trò người dùng"""
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode = {
        "sub": str(subject),
        "roles": roles or [],
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp())
    }
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt

# [Huỳnh Viễn Thông | Security] Giải mã & kiểm tra chữ ký JWT — dùng cho "Thông tin Đăng nhập & Quyền hạn" & RBAC
def decode_token(token: str) -> Optional[dict]:
    """Giải mã và xác thực chữ ký JWT Token"""
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.ALGORITHM])
        return payload
    except jwt.PyJWTError:
        return None
