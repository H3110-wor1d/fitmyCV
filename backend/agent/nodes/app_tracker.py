from typing import Literal, Optional
from pydantic import BaseModel, Field
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
import logging

from agent.state import AgentState
from config import get_llm_mini
from db import crud

logger = logging.getLogger(__name__)


class TrackedApplication(BaseModel):
    has_action: bool = Field(description="True if the message implies logging a new application or updating an existing application's status. False otherwise.")
    action_type: Literal["ADD", "UPDATE", "NONE"] = Field(description="ADD to log a new application, UPDATE to change the status of an existing application, NONE if no action.")
    company: Optional[str] = Field(description="Name of the company. Mandatory if action_type is ADD or UPDATE.")
    role: Optional[str] = Field(description="Title of the job role (e.g. 'Software Engineer'). Mandatory if action_type is ADD.")
    status: Optional[Literal['Applied', 'Screening', 'Interview', 'Offer', 'Rejected', 'Withdrawn']] = Field(
        description="The status of the application. Default is 'Applied' for ADD, or the new status for UPDATE."
    )
    email: Optional[str] = Field(description="Recruiter/company contact email if mentioned.")
    notes: Optional[str] = Field(description="Any notes or context about the application.")


def _latest_user_text(state: AgentState) -> str:
    for message in reversed(state.get("messages", [])):
        if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
            return str(getattr(message, "content", ""))
    return ""


async def run(state: AgentState, config: RunnableConfig) -> dict:
    print("[DEBUG] app_tracker run started.")
    pool = config.get("configurable", {}).get("pool", None)
    user_id = config.get("configurable", {}).get("user_id", None)
    session_id = config.get("configurable", {}).get("session_id", None)
    intent = state.get("intent")

    if pool is None:
        logger.warning("app_tracker: running without DB pool (Studio/test mode)")
        print("[DEBUG] app_tracker finished (Studio/test mode).")
        ret = {"applications": state.get("applications") or []}
        if intent == "UPDATE_APPLICATION":
            ret["messages"] = [AIMessage(content="[Studio Test Mode] Database connection not available. Skipped logging/updating application.")]
        return ret

    # If it is passive and we tailored a resume, let's auto-log it as 'Applied'
    auto_log_company = None
    auto_log_role = None
    if intent == "TAILOR_RESUME" and state.get("active_jd"):
        jd = state["active_jd"]
        auto_log_company = jd.get("company")
        auto_log_role = jd.get("role")

    text = _latest_user_text(state)
    if not text and not auto_log_company:
        return {}

    # Extract application info using the LLM mini
    extracted = None
    if text:
        try:
            llm = get_llm_mini(streaming=False)
            structured_llm = llm.with_structured_output(TrackedApplication)
            prompt = ChatPromptTemplate.from_messages([
                ("system", "You are an assistant that extracts job application events from user messages.\n"
                           "Analyze the message. If the user mentions applying to a company, or logging a job application, or updating the status of an application, extract the fields.\n"
                           "Allowed statuses are: 'Applied', 'Screening', 'Interview', 'Offer', 'Rejected', 'Withdrawn'.\n"
                           "If no application events are mentioned, set has_action to False."
                ),
                ("user", "{text}")
            ])
            chain = prompt | structured_llm
            extracted = await chain.ainvoke({"text": text})
        except Exception as e:
            print(f"[ERROR] Application extraction failed: {e}")

    # Process database operations
    updated_or_inserted = False
    message_content = ""
    company_name = ""
    status_val = "Applied"

    if auto_log_company and auto_log_role:
        # Check if already logged for this session
        existing = await pool.fetchrow(
            "select id from public.applications where user_id = $1 and session_id = $2 and lower(company) = lower($3) and lower(role) = lower($4)",
            crud._uid(user_id),
            crud.UUID(session_id),
            auto_log_company,
            auto_log_role
        )
        if not existing:
            print(f"[DEBUG] Auto-logging application for {auto_log_role} at {auto_log_company}...")
            await crud.insert_application(
                pool=pool,
                user_id=user_id,
                session_id=session_id,
                company=auto_log_company,
                role=auto_log_role,
                status="Applied"
            )
            updated_or_inserted = True

    elif extracted and extracted.has_action:
        company_name = extracted.company
        status_val = extracted.status or "Applied"
        
        if extracted.action_type == "ADD" and company_name and extracted.role:
            print(f"[DEBUG] Logging application: {extracted.role} at {company_name}")
            await crud.insert_application(
                pool=pool,
                user_id=user_id,
                session_id=session_id,
                company=company_name,
                role=extracted.role,
                email=extracted.email,
                status=status_val,
                notes=extracted.notes
            )
            updated_or_inserted = True
            message_content = f"Logged application for **{extracted.role}** at **{company_name}** with status **{status_val}**."

        elif extracted.action_type == "UPDATE" and company_name:
            print(f"[DEBUG] Updating application status: {company_name} to {status_val}")
            res = await crud.update_application_by_company(
                pool=pool,
                user_id=user_id,
                company=company_name,
                status=status_val,
                notes=extracted.notes
            )
            if res:
                updated_or_inserted = True
                message_content = f"Updated **{res['company']}** ({res['role']}) to status **{status_val}**."
            else:
                message_content = f"I couldn't find an existing application for **{company_name}** to update."

    # Sync state applications -- user-level, not session-level (see router.py note)
    applications = state.get("applications") or []
    if updated_or_inserted or intent == "UPDATE_APPLICATION":
        applications = await crud.list_applications(pool, user_id, None)

    ret = {
        "applications": applications
    }

    # Only output an assistant message if the user's intent was explicitly to update/add
    if intent == "UPDATE_APPLICATION" and message_content:
        ret["messages"] = [AIMessage(content=message_content)]

    print("[DEBUG] app_tracker finished.")
    return ret
