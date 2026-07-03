import re
from io import BytesIO

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt


def _normalize(text: str) -> str:
    """Strip all non-alphanumeric chars and lower-case for loose matching."""
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _extract_project_titles(projects: list[str]) -> list[str]:
    """Pull the first line (title) from each projects-array entry."""
    titles = []
    for proj in projects:
        lines = [line.strip() for line in str(proj).split("\n") if line.strip()]
        if lines:
            titles.append(lines[0])
    return titles


def _deduplicate_experience(experience: list[str], projects: list[str]) -> list[str]:
    """
    Strip experience content that duplicates the standalone Projects section.

    Two levels of matching, both exact (normalized) substring on project
    titles — never fuzzy, since fuzzy matching risks stripping legitimate
    content that shares words ("Data Analysis" appears in both a project and
    a real job responsibility):

    1. Container entries: an experience entry whose header line looks like a
       "Projects" container ("Projects"/"Selected") and mentions a project
       title is dropped wholesale — it duplicates the Projects section.
    2. Inline bullets: within a real job entry, any individual bullet line
       that names a project from the projects array is dropped (the full
       detail lives in the Projects section). The entry's header line is
       always kept, as are bullets that don't name a listed project.
    """
    if not projects or not experience:
        return experience

    project_titles = [_normalize(t) for t in _extract_project_titles(projects)]
    project_titles = [t for t in project_titles if t]
    if not project_titles:
        return experience

    deduped = []
    for exp_entry in experience:
        exp_lines = [line.strip() for line in str(exp_entry).split("\n") if line.strip()]
        if not exp_lines:
            continue

        first_line = exp_lines[0].lower()
        is_project_container = "projects" in first_line or "selected" in first_line

        if is_project_container:
            normalized_exp = _normalize(exp_entry)
            if any(title in normalized_exp for title in project_titles):
                # Entire entry is a duplicate of the standalone Projects section
                continue

        kept_lines = [exp_lines[0]]
        for bullet_line in exp_lines[1:]:
            normalized_bullet = _normalize(bullet_line)
            if any(title in normalized_bullet for title in project_titles):
                continue
            kept_lines.append(bullet_line)

        deduped.append("\n".join(kept_lines))

    return deduped


def generate_docx_bytes(resume_data: dict) -> bytes:
    doc = Document()
    name = resume_data.get("name") or resume_data.get("contact", {}).get("name") or "Resume"

    header = doc.add_paragraph()
    header.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = header.add_run(name)
    run.bold = True
    run.font.size = Pt(16)

    contact = resume_data.get("contact_line") or resume_data.get("contact", "")
    if contact:
        line = doc.add_paragraph(str(contact))
        line.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Deduplicate experience against projects before rendering
    experience = resume_data.get("experience") or []
    projects = resume_data.get("projects") or []
    experience = _deduplicate_experience(experience, projects)

    for section in ("summary", "skills", "experience", "projects", "education"):
        value = experience if section == "experience" else resume_data.get(section)
        if not value:
            continue
        doc.add_heading(section.title(), level=2)
        if section == "skills" and isinstance(value, list):
            # Flowing horizontal line instead of one bulleted paragraph per skill --
            # a wall of single-word bullets reads as padding, not as a skills section.
            skill_items = [str(item).split("\n")[0].strip() for item in value if str(item).strip()]
            if skill_items:
                doc.add_paragraph(" • ".join(skill_items))
        elif isinstance(value, list):
            for item in value:
                lines = [line.strip() for line in str(item).split("\n") if line.strip()]
                if not lines:
                    continue
                # For structured sections (experience/projects/education), render first line
                # as a header paragraph -- but only BOLD it for experience/projects, where
                # that line is naming a role/project and earns visual weight. Education
                # entries are usually just "Degree, Institution (Year)" with no bullets
                # underneath -- bolding the whole line made every degree line look like a
                # job title, when it's really just a plain fact.
                if section in ("experience", "projects", "education"):
                    p_hdr = doc.add_paragraph()
                    run_hdr = p_hdr.add_run(lines[0])
                    run_hdr.bold = section != "education"

                    # Subsequent lines are parsed as native list bullets
                    for bullet_line in lines[1:]:
                        clean_bullet = re.sub(r"^[-*•]\s*", "", bullet_line)
                        doc.add_paragraph(clean_bullet, style="List Bullet")
                else:
                    doc.add_paragraph(lines[0], style="List Bullet")
        else:
            doc.add_paragraph(str(value))

    output = BytesIO()
    doc.save(output)
    return output.getvalue()
