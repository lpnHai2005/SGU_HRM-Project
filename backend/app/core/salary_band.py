"""Kiểm tra lương cơ bản nằm trong khung lương của chức vụ (positions.base_salary_min / base_salary_max).

Dùng chung cho mọi nơi nhập hoặc chấp nhận một mức lương: tạo / sửa / gia hạn / kích hoạt hợp đồng, lập / duyệt đề xuất
thăng chức và kích hoạt phụ lục. Cận để trống (NULL) nghĩa là không giới hạn phía đó.
"""
from decimal import Decimal
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def _fmt(amount: Any) -> str:
    return f"{int(Decimal(str(amount))):,}".replace(",", ".")


def band_message(position: dict, salary: Any, what: str = "Lương cơ bản") -> Optional[str]:
    """Thông báo lỗi nếu lương nằm ngoài khung của chức vụ, ngược lại None."""
    low, high = position.get("base_salary_min"), position.get("base_salary_max")
    amount = Decimal(str(salary))
    if (low is not None and amount < Decimal(str(low))) or (high is not None and amount > Decimal(str(high))):
        return (f'{what} {_fmt(amount)} nằm ngoài khung lương của chức vụ "{position["position_name"]}" '
                f'({_fmt(low or 0)} - {_fmt(high or 0)})')
    return None


async def ensure_salary_in_band(db: AsyncSession, position_id: Optional[int], salary: Any,
                                what: str = "Lương cơ bản") -> None:
    """Báo 422 nếu lương nằm ngoài khung của chức vụ. Không xác định được chức vụ thì không kiểm tra được."""
    if position_id is None or salary is None:
        return
    position = (await db.execute(text("""
        SELECT position_name, base_salary_min, base_salary_max FROM positions WHERE position_id = :id
    """), {"id": position_id})).mappings().first()
    if not position:
        return
    message = band_message(dict(position), salary, what)
    if message:
        raise HTTPException(status_code=422, detail=message)


async def ensure_contract_salary_in_band(db: AsyncSession, employee_id: int, position_id: Optional[int],
                                         salary: Any, what: str = "Lương cơ bản") -> None:
    """Như ensure_salary_in_band; hợp đồng không ghi chức vụ thì lấy chức vụ hiện tại của nhân viên."""
    if position_id is None:
        position_id = (await db.execute(text("SELECT position_id FROM employees WHERE employee_id = :id"),
                                        {"id": employee_id})).scalar()
    await ensure_salary_in_band(db, position_id, salary, what)
