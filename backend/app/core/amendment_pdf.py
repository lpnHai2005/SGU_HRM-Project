"""Sinh PDF "Phụ lục hợp đồng lao động" để HR in và ký (bản đã ký được tải lên làm file_url)."""
import io
from datetime import date
from typing import Any, Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.contract_pdf import format_vn_date, init_vietnamese_fonts, number_to_vietnamese_words

BLANK = "........................................"


def _money(value: Any) -> str:
    return f"{int(float(value)):,}".replace(",", ".") + " đồng" if value is not None else BLANK


def build_changes(amendment: Dict[str, Any], old: Dict[str, Any]) -> List[List[str]]:
    """Các dòng bảng [Nội dung, Trước, Sau] chỉ gồm điều khoản được phụ lục thay đổi."""
    rows: List[List[str]] = []
    if amendment.get("position_id") is not None:
        rows.append(["Chức vụ", old.get("position_name") or BLANK, amendment.get("position_name") or BLANK])
    if amendment.get("department_id") is not None:
        rows.append(["Phòng ban", old.get("department_name") or "Không có", amendment.get("department_name") or BLANK])
    if amendment.get("store_id") is not None:
        rows.append(["Địa điểm làm việc (cửa hàng)", old.get("store_name") or "Không có", amendment.get("store_name") or BLANK])
    if amendment.get("basic_salary") is not None:
        rows.append(["Lương cơ bản", _money(old.get("basic_salary")), _money(amendment["basic_salary"])])
    if amendment.get("insurance_salary") is not None:
        rows.append(["Lương đóng bảo hiểm", _money(old.get("insurance_salary")), _money(amendment["insurance_salary"])])
    return rows


def generate_amendment_pdf(
    amendment: Dict[str, Any],
    contract: Dict[str, Any],
    employee: Dict[str, Any],
    old_terms: Dict[str, Any],
    company: Optional[Dict[str, Any]] = None,
) -> bytes:
    font = init_vietnamese_fonts()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=48, bottomMargin=48)
    styles = getSampleStyleSheet()
    body = ParagraphStyle("AmBody", parent=styles["Normal"], fontName=font, fontSize=10.5, leading=15,
                          alignment=TA_JUSTIFY, textColor=colors.HexColor("#1f2937"))
    center = ParagraphStyle("AmCenter", parent=body, alignment=TA_CENTER)
    title = ParagraphStyle("AmTitle", parent=center, fontSize=15, leading=20, spaceBefore=10, spaceAfter=2)
    heading = ParagraphStyle("AmHeading", parent=body, spaceBefore=8, spaceAfter=2)
    cell = ParagraphStyle("AmCell", parent=body, fontSize=10, leading=14, alignment=0)

    company = company or {}
    comp = {k: company.get(k) or BLANK for k in ("name", "address", "phone", "representative", "title")}
    effective = format_vn_date(amendment.get("effective_date"))
    appointment = amendment.get("appointment_date")
    signed = format_vn_date(amendment.get("signed_date") or date.today())

    story = [
        Paragraph("<b>CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM</b>", center),
        Paragraph("<b>Độc lập - Tự do - Hạnh phúc</b>", center),
        Spacer(1, 6),
        Paragraph("<b>PHỤ LỤC HỢP ĐỒNG LAO ĐỘNG</b>", title),
        Paragraph(f"Số: {amendment['amendment_number']}", center),
        Spacer(1, 8),
        Paragraph(
            f"Căn cứ Bộ luật Lao động 2019 và Hợp đồng lao động số <b>{contract['contract_number']}</b> "
            f"ký ngày {format_vn_date(contract.get('signed_date') or contract.get('start_date'))}; "
            f"căn cứ Quyết định số <b>{amendment.get('decision_number') or BLANK}</b>.", body),
        Paragraph(f"Hôm nay, ngày {signed}, chúng tôi gồm:", body),
        Paragraph("<b>BÊN A: NGƯỜI SỬ DỤNG LAO ĐỘNG</b>", heading),
        Paragraph(f"Công ty: {comp['name']}<br/>Địa chỉ: {comp['address']}<br/>Điện thoại: {comp['phone']}<br/>"
                  f"Đại diện: {comp['representative']} - Chức vụ: {comp['title']}", body),
        Paragraph("<b>BÊN B: NGƯỜI LAO ĐỘNG</b>", heading),
        Paragraph(f"Họ và tên: <b>{employee.get('full_name') or BLANK}</b> (Mã NV: {employee.get('employee_code') or BLANK})<br/>"
                  f"CCCD: {employee.get('identity_card') or BLANK}<br/>"
                  f"Địa chỉ thường trú: {employee.get('permanent_address') or BLANK}", body),
        Paragraph("Hai bên thống nhất sửa đổi, bổ sung Hợp đồng lao động nêu trên như sau:", body),
        Paragraph("<b>ĐIỀU 1: NỘI DUNG SỬA ĐỔI</b>", heading),
    ]

    rows = [[Paragraph("<b>Nội dung</b>", cell), Paragraph("<b>Trước khi sửa đổi</b>", cell), Paragraph("<b>Sau khi sửa đổi</b>", cell)]]
    for label, before, after in build_changes(amendment, old_terms):
        rows.append([Paragraph(label, cell), Paragraph(str(before), cell), Paragraph(f"<b>{after}</b>", cell)])
    table = Table(rows, colWidths=[150, 170, 170], repeatRows=1)
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#9ca3af")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)
    if amendment.get("basic_salary") is not None:
        story.append(Paragraph(f"Lương cơ bản mới bằng chữ: <i>{number_to_vietnamese_words(amendment['basic_salary'])}</i>", body))
    effective_text = f"Phụ lục có hiệu lực kể từ ngày <b>{effective}</b>."
    if appointment:
        effective_text = (f"Thay đổi về chức vụ, phòng ban và nơi làm việc được thực hiện từ ngày <b>{format_vn_date(appointment)}</b>. "
                          f"Lương, phụ cấp theo chức vụ và mức lương đóng bảo hiểm theo nội dung sửa đổi áp dụng từ ngày <b>{effective}</b>.")
    story += [
        Paragraph("<b>ĐIỀU 2: HIỆU LỰC</b>", heading),
        Paragraph(f"{effective_text} Các điều khoản khác của Hợp đồng lao động "
                  "không được nêu trong Phụ lục này vẫn giữ nguyên giá trị.", body),
        Paragraph("<b>ĐIỀU 3: ĐIỀU KHOẢN CHUNG</b>", heading),
        Paragraph("Phụ lục là bộ phận không tách rời của Hợp đồng lao động, được lập thành 02 bản có giá trị như nhau, "
                  "mỗi bên giữ 01 bản.", body),
        Spacer(1, 18),
    ]
    sign = Table([
        [Paragraph("<b>NGƯỜI LAO ĐỘNG</b>", center), Paragraph("<b>ĐẠI DIỆN NGƯỜI SỬ DỤNG LAO ĐỘNG</b>", center)],
        [Paragraph("(Ký, ghi rõ họ tên)", center), Paragraph("(Ký, đóng dấu, ghi rõ họ tên)", center)],
        [Spacer(1, 70), Spacer(1, 70)],
        [Paragraph(f"<b>{employee.get('full_name') or ''}</b>", center), Paragraph(f"<b>{comp['representative']}</b>", center)],
    ], colWidths=[245, 245])
    story.append(sign)
    doc.build(story)
    return buffer.getvalue()
