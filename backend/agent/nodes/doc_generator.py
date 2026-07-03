import datetime
import logging
from uuid import uuid4
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from agent.tools.docx_tool import generate_docx_bytes
from agent.tools.pdf_tool import generate_pdf_bytes
from db import crud
from storage import upload_private_file

logger = logging.getLogger(__name__)


async def run(state: AgentState, config: RunnableConfig) -> dict:
    tailored = state.get("active_tailored_resume")
    active_jd = state.get("active_jd") or {}
    
    if not tailored:
        print("[DEBUG] No active tailored resume found. Skipping document generation.")
        return {}

    pool = config.get("configurable", {}).get("pool", None)
    user_id = config.get("configurable", {}).get("user_id", None)
    session_id = config.get("configurable", {}).get("session_id", None)

    import re

    def clean_name(s: str) -> str:
        if not s:
            return ""
        cleaned = re.sub(r"[^A-Za-z0-9]+", "_", s)
        return cleaned.strip("_")

    company = active_jd.get("company") or "Company"
    company_clean = clean_name(company)
    role_clean = clean_name(active_jd.get("role") or "Role")
    name_clean = clean_name(tailored.get("name") or "Candidate")
    date_str = datetime.date.today().strftime("%Y%m%d")

    filename_base = f"Resume_{company_clean}_{role_clean}_{name_clean}_{date_str}"

    if pool is None:
        logger.warning("doc_generator: running without DB pool (Studio/test mode)")
        return {
            "pending_download": {
                "label": filename_base,
                "files": [
                    {"file_id": "studio-mock-docx-id", "file_type": "docx", "label": f"{filename_base}.docx"},
                    {"file_id": "studio-mock-pdf-id", "file_type": "pdf", "label": f"{filename_base}.pdf"},
                ],
            }
        }
    
    # 1. Generate DOCX
    docx_filename = f"{filename_base}.docx"
    docx_path = f"{user_id}/{session_id}/{uuid4()}-{docx_filename}"
    
    try:
        print(f"[DEBUG] Generating DOCX bytes for {docx_filename}...")
        docx_bytes = generate_docx_bytes(tailored)
        print(f"[DEBUG] Uploading DOCX to Supabase storage...")
        await upload_private_file("generated", docx_path, docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        print(f"[DEBUG] Inserting DOCX record into DB...")
        docx_row = await crud.insert_generated_file(
            pool=pool,
            user_id=user_id,
            session_id=session_id,
            file_type="docx",
            storage_path=docx_path,
            filename=docx_filename,
            company=company
        )
        print(f"[DEBUG] DOCX generated and registered: id={docx_row['id']}")
    except Exception as e:
        print(f"[ERROR] DOCX generation failed: {e}")
        docx_row = None

    # 2. Generate PDF
    pdf_filename = f"{filename_base}.pdf"
    pdf_path = f"{user_id}/{session_id}/{uuid4()}-{pdf_filename}"
    
    try:
        print(f"[DEBUG] Generating PDF bytes for {pdf_filename}...")
        pdf_bytes = generate_pdf_bytes(tailored)
        print(f"[DEBUG] Uploading PDF to Supabase storage...")
        await upload_private_file("generated", pdf_path, pdf_bytes, "application/pdf")
        print(f"[DEBUG] Inserting PDF record into DB...")
        pdf_row = await crud.insert_generated_file(
            pool=pool,
            user_id=user_id,
            session_id=session_id,
            file_type="pdf",
            storage_path=pdf_path,
            filename=pdf_filename,
            company=company
        )
        print(f"[DEBUG] PDF generated and registered: id={pdf_row['id']}")
    except Exception as e:
        print(f"[ERROR] PDF generation failed: {e}")
        pdf_row = None

    # Surface BOTH formats as one card with a format picker, not just the DOCX --
    # the PDF was being generated and stored every time but never referenced
    # anywhere the user could actually reach it.
    files = []
    if docx_row:
        files.append({"file_id": str(docx_row["id"]), "file_type": "docx", "label": docx_filename})
    if pdf_row:
        files.append({"file_id": str(pdf_row["id"]), "file_type": "pdf", "label": pdf_filename})

    pending_download = {"label": filename_base, "files": files} if files else None

    return {
        "pending_download": pending_download
    }
