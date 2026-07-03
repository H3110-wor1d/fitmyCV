from io import BytesIO

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

MARGIN = 72


def _wrap_and_draw(pdf: canvas.Canvas, text: str, x: float, y: float, max_width: float,
                    font: str, size: int, page_height: float, leading: int = 14) -> float:
    """Word-wraps `text` to fit max_width, drawing each line and returning the new y."""
    pdf.setFont(font, size)
    words = text.split(" ")
    line = ""
    for word in words:
        test_line = f"{line} {word}" if line else word
        if pdf.stringWidth(test_line, font, size) < max_width:
            line = test_line
        else:
            pdf.drawString(x, y, line)
            y -= leading
            line = word
            if y < MARGIN:
                pdf.showPage()
                pdf.setFont(font, size)
                y = page_height - MARGIN
    if line:
        pdf.drawString(x, y, line)
        y -= leading
        if y < MARGIN:
            pdf.showPage()
            pdf.setFont(font, size)
            y = page_height - MARGIN
    return y


def generate_pdf_bytes(resume_data: dict) -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    width, height = letter
    max_width = width - (2 * MARGIN)
    y = height - MARGIN

    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawCentredString(width / 2, y, str(resume_data.get("name", "Resume")))
    y -= 20

    contact = resume_data.get("contact_line") or resume_data.get("contact")
    if contact:
        pdf.setFont("Helvetica", 10)
        pdf.drawCentredString(width / 2, y, str(contact))
        y -= 24
    else:
        y -= 12

    for section in ("summary", "skills", "experience", "projects", "education"):
        value = resume_data.get(section)
        if not value:
            continue

        pdf.setFont("Helvetica-Bold", 12)
        pdf.drawString(MARGIN, y, section.title())
        y -= 18

        if section == "skills" and isinstance(value, list):
            # Flowing, word-wrapped line instead of one entry per line.
            skill_items = [str(item).split("\n")[0].strip() for item in value if str(item).strip()]
            if skill_items:
                y = _wrap_and_draw(pdf, " • ".join(skill_items), MARGIN, y, max_width, "Helvetica", 10, height)
        elif section in ("experience", "projects", "education") and isinstance(value, list):
            for item in value:
                lines = [line.strip() for line in str(item).split("\n") if line.strip()]
                if not lines:
                    continue
                # First line is the role/project/degree header, own line. Bold for
                # experience/projects (naming a role or project earns the weight) but
                # not education -- a "Degree, Institution (Year)" line is a plain fact,
                # not a header, and bolding it made every degree line look like a job title.
                pdf.setFont("Helvetica-Bold" if section != "education" else "Helvetica", 10)
                pdf.drawString(MARGIN, y, lines[0][:110])
                y -= 14
                if y < MARGIN:
                    pdf.showPage()
                    y = height - MARGIN
                # Remaining lines are bullets -- word-wrapped, not truncated.
                for bullet_line in lines[1:]:
                    clean_bullet = f"- {bullet_line.lstrip('-*• ').strip()}"
                    y = _wrap_and_draw(pdf, clean_bullet, MARGIN + 12, y, max_width - 12, "Helvetica", 10, height)
        else:
            lines = value if isinstance(value, list) else [value]
            for line in lines:
                y = _wrap_and_draw(pdf, str(line), MARGIN, y, max_width, "Helvetica", 10, height)

        y -= 8
        if y < MARGIN:
            pdf.showPage()
            y = height - MARGIN

    pdf.save()
    return output.getvalue()


def generate_cover_letter_pdf_bytes(name: str, body: str) -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=letter)
    width, height = letter
    y = height - 72

    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(72, y, name)
    y -= 28

    pdf.setFont("Helvetica", 10)
    paragraphs = body.split("\n")
    for para in paragraphs:
        cleaned_para = para.strip()
        if not cleaned_para:
            y -= 14
            if y < 72:
                pdf.showPage()
                y = height - 72
            continue

        words = cleaned_para.split(" ")
        line = ""
        for word in words:
            test_line = (line + " " + word) if line else word
            if pdf.stringWidth(test_line, "Helvetica", 10) < (width - 144):
                line = test_line
            else:
                pdf.drawString(72, y, line)
                y -= 14
                line = word
                if y < 72:
                    pdf.showPage()
                    y = height - 72
        if line:
            pdf.drawString(72, y, line)
            y -= 14
            if y < 72:
                pdf.showPage()
                y = height - 72
        y -= 8

    pdf.save()
    return output.getvalue()
