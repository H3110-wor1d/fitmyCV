from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font


def generate_applications_xlsx_bytes(applications: list[dict]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Applications"
    headers = ["Date", "Company", "Role", "Email", "Status", "Notes"]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)

    for app in applications:
        sheet.append(
            [
                app.get("date_applied", ""),
                app.get("company", ""),
                app.get("role", ""),
                app.get("email", ""),
                app.get("status", ""),
                app.get("notes", ""),
            ]
        )

    for column in sheet.columns:
        max_len = max(len(str(cell.value or "")) for cell in column)
        sheet.column_dimensions[column[0].column_letter].width = min(max(max_len + 2, 12), 42)

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
