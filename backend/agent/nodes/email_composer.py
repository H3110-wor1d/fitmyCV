import logging
from urllib.parse import quote
from pydantic import BaseModel, Field
from langchain_core.messages import AIMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from config import get_llm_mini

logger = logging.getLogger(__name__)


class EmailDraft(BaseModel):
    to: str = Field(description="The recipient email address. If not found or specified, return an empty string.")
    subject: str = Field(description="Professional subject line for the email application.")
    body: str = Field(description="The body text of the email draft, tailored to the user's background and the job details.")


def build_gmail_url(to: str, subject: str, body: str) -> str:
    return (
        "https://mail.google.com/mail/?view=cm"
        f"&to={quote(to)}"
        f"&su={quote(subject)}"
        f"&body={quote(body)}"
    )


async def run(state: AgentState, config: RunnableConfig = None) -> dict:
    print("[DEBUG] email_composer run started.")
    pool = config.get("configurable", {}).get("pool", None) if config else None
    if pool is None:
        logger.warning("email_composer: running without DB pool (Studio/test mode)")

    base_resume = state.get("base_resume")
    active_jd = state.get("active_jd") or {}

    # Robustly handle if base_resume is stored as a string or JSON string
    if isinstance(base_resume, str):
        try:
            import json
            base_resume = json.loads(base_resume)
        except Exception as e:
            base_resume = {"raw_text": base_resume, "structured": {}}

    resume_context = "No resume uploaded."
    if base_resume and isinstance(base_resume, dict):
        structured = base_resume.get("structured") or {}
        if isinstance(structured, str):
            try:
                import json
                structured = json.loads(structured)
            except Exception:
                structured = {}
        name = structured.get("name") or "Candidate"
        summary = structured.get("summary") or "No summary provided."
        resume_context = f"Candidate Name: {name}\nSummary: {summary}"

    jd_context = f"Company: {active_jd.get('company', 'Company')}\nRole: {active_jd.get('role', 'Position')}"

    # Fetch preferences from config, fallback to DB if needed
    preferences = []
    if config:
        preferences = config.get("configurable", {}).get("preferences")
        if preferences is None:
            preferences = []
            pool = config.get("configurable", {}).get("pool", None)
            user_id = config.get("configurable", {}).get("user_id", None)
            if pool is not None and user_id is not None:
                try:
                    from db.crud import _uid
                    import json
                    pref_row = await pool.fetchrow(
                        "SELECT preferences FROM public.user_preferences WHERE user_id = $1",
                        _uid(user_id)
                    )
                    if pref_row and pref_row["preferences"]:
                        raw_prefs = pref_row["preferences"]
                        if isinstance(raw_prefs, str):
                            preferences = json.loads(raw_prefs)
                        elif isinstance(raw_prefs, list):
                            preferences = raw_prefs
                except Exception as e:
                    print(f"Error fetching preferences fallback in email_composer: {e}")

    def build_preferences_system_prompt(prefs: list[str]) -> str:
        if not prefs:
            return ""
        bullet_list = "\n".join(f"- {pref}" for pref in prefs)
        return (
            "Active User Preferences to follow:\n"
            f"{bullet_list}\n\n"
            "Ensure your response is customized to respect these preferences."
        )

    try:
        print("[DEBUG] Generating email draft using mini model...")
        llm = get_llm_mini(streaming=False)
        structured_llm = llm.with_structured_output(EmailDraft)

        system_instructions = (
            "You are a professional outreach assistant.\n"
            "Draft an email for a job application based on the user's resume and job description context.\n"
            "Ensure the draft is polite, well-structured, and persuasive.\n"
            "Place brackets around fields that the user needs to fill in manually if they are not known (e.g. '[Your Phone Number]')."
        )
        if preferences:
            pref_block = build_preferences_system_prompt(preferences)
            system_instructions = f"{pref_block}\n\n{system_instructions}"

        prompt = ChatPromptTemplate.from_messages([
            ("system", system_instructions),
            ("user", "Candidate Background:\n{resume_context}\n\nJob Context:\n{jd_context}\n\nLatest instruction:\n{latest_message}")
        ])

        # Get latest message text
        from langchain_core.messages import HumanMessage
        latest_message = ""
        for msg in reversed(state.get("messages", [])):
            if isinstance(msg, HumanMessage) or getattr(msg, "type", None) == "human":
                latest_message = str(getattr(msg, "content", ""))
                break

        chain = prompt | structured_llm
        result = await chain.ainvoke({
            "resume_context": resume_context,
            "jd_context": jd_context,
            "latest_message": latest_message
        })

        to_email = result.to or ""
        if to_email.lower() == "careers@company.com":
            to_email = ""

        gmail_url = build_gmail_url(to_email, result.subject, result.body)
        print(f"[DEBUG] Email draft generated. To: {to_email}, Subject: {result.subject}")

        pending_email = {
            "to": to_email,
            "subject": result.subject,
            "body": result.body,
            "gmail_url": gmail_url,
        }

        print("[DEBUG] email_composer finished successfully.")
        return {
            "pending_email": pending_email,
            "original_intent": None,
            "messages": [AIMessage(content=f"Here is your drafted application email to **{active_jd.get('company', 'the company')}** for the **{active_jd.get('role', 'role')}** position. Click 'Open in Gmail' to review and send it:")]
        }

    except Exception as e:
        print(f"[ERROR] Email composer failed: {e}")
        print("[DEBUG] email_composer finished with error.")
        return {
            "original_intent": None,
            "messages": [AIMessage(content="I ran into an issue drafting the email. Please try again.")]
        }

