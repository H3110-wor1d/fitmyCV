import logging
from uuid import uuid4
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from agent.tools.excel_tool import generate_applications_xlsx_bytes
from db import crud
from storage import upload_private_file

logger = logging.getLogger(__name__)


async def run(state: AgentState, config: RunnableConfig) -> dict:
    print("[DEBUG] excel_exporter run started.")
    pool = config.get("configurable", {}).get("pool", None)
    user_id = config.get("configurable", {}).get("user_id", None)
    session_id = config.get("configurable", {}).get("session_id", None)

    if pool is None:
        logger.warning("excel_exporter: running without DB pool (Studio/test mode)")
        print("[DEBUG] excel_exporter finished (Studio/test mode).")
        return {
            "pending_download": {
                "file_id": "studio-mock-excel-id",
                "file_type": "xlsx",
                "label": "Job_Applications_Export.xlsx"
            },
            "messages": [AIMessage(content="[Studio Test Mode] Database connection not available. Mocked Excel export download.")]
        }

    print("[DEBUG] Fetching job applications to export to Excel...")
    # User-level, not session-level -- export should cover the user's full history.
    applications = await crud.list_applications(pool, user_id, None)

    if not applications:
        return {
            "messages": [AIMessage(content="You don't have any job applications to export yet. Log a few applications first!")]
        }

    try:
        filename = "Job_Applications_Export.xlsx"
        storage_path = f"{user_id}/{session_id}/{uuid4()}-{filename}"
        
        print("[DEBUG] Generating Excel bytes...")
        xlsx_bytes = generate_applications_xlsx_bytes(applications)
        
        print("[DEBUG] Uploading Excel export to Supabase storage...")
        await upload_private_file("generated", storage_path, xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        
        print("[DEBUG] Registering generated file in DB...")
        file_row = await crud.insert_generated_file(
            pool=pool,
            user_id=user_id,
            session_id=session_id,
            file_type="xlsx",
            storage_path=storage_path,
            filename=filename,
            company=None
        )
        print(f"[DEBUG] Excel export registered successfully: id={file_row['id']}")

        pending_download = {
            "file_id": str(file_row["id"]),
            "file_type": "xlsx",
            "label": filename
        }

        print("[DEBUG] excel_exporter finished successfully.")
        return {
            "pending_download": pending_download,
            "messages": [AIMessage(content="I have exported your application tracker. Click the button below to download the Excel sheet:")]
        }

    except Exception as e:
        print(f"[ERROR] Excel export failed: {e}")
        print("[DEBUG] excel_exporter finished with error.")
        return {
            "messages": [AIMessage(content="I encountered an error generating the Excel export. Please try again.")]
        }
