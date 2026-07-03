import logging
from typing import Any, Optional
from pydantic import BaseModel, Field
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from config import get_llm_main

logger = logging.getLogger(__name__)


class ExtractedJD(BaseModel):
    company: str = Field(description="Name of the company/organization offering the job. If not found, use 'Unknown Company'.")
    role: str = Field(description="Title of the job/position. If not found, use 'Unknown Role'.")
    skills: list[str] = Field(description="List of key technical and soft skills requested in the job description.")
    requirements: list[str] = Field(description="List of key qualifications, experience levels, and duties required.")
    is_valid_jd: bool = Field(description="True if this text actually contains a job description or position details. False if it is just general chat or off-topic.")


def _latest_user_text(state: AgentState) -> str:
    for message in reversed(state.get("messages", [])):
        if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
            return str(getattr(message, "content", ""))
    return ""


async def run(state: AgentState, config: RunnableConfig) -> dict:
    pool = config.get("configurable", {}).get("pool", None)
    user_id = config.get("configurable", {}).get("user_id", None)
    session_id = config.get("configurable", {}).get("session_id", None)
    if pool is None:
        logger.warning("jd_analyzer: running without DB pool (Studio/test mode)")

    jd_text = None

    # 1. Check the scraped content — but ONLY if it was
    # produced THIS turn. scraped_content itself persists across turns (career_advisor's
    # _summarize_jd() relies on that for cross-turn JD context), so without the
    # scraped_this_turn gate this would silently reuse a stale/unrelated scrape from an
    # earlier turn instead of the user's freshly pasted JD text.
    if not jd_text and state.get("scraped_this_turn"):
        jd_text = state.get("scraped_content")
        if jd_text:
            print(f"[DEBUG] Using scraped_content as JD text")
            if jd_text.startswith("[ERROR:"):
                print(f"[DEBUG] Scraped error detected in jd_analyzer: {jd_text}")
                return {
                    "active_jd": None,
                    "active_tailored_resume": None,
                    "original_intent": None,
                    "messages": [AIMessage(content="I couldn't read that page. Please paste the job description text directly and I'll tailor your resume to it.")]
                }
    # 2. Fall back to the latest user message text — this covers both plain pasted JDs
    # and file-uploaded JDs, since the frontend flattens an extracted JD upload into the
    # message exactly like a pasted-JD chip (see InputBar.tsx).
    if not jd_text:
        jd_text = _latest_user_text(state)
        print(f"[DEBUG] Using latest user message text as JD")

    if not jd_text or len(jd_text.strip()) < 50:
        # No fresh JD content this turn (just a short instruction like "draft a resume
        # for xminds jd now" referencing something already discussed, not new JD text).
        # TAILOR_RESUME routes through this node unconditionally on every turn (unlike
        # COMPOSE_EMAIL/DRAFT_COVER_LETTER, which only come here when there's actually
        # fresh JD content, reusing active_jd directly otherwise) -- so without this,
        # a perfectly good active_jd from the turn before gets silently wiped and the
        # user is asked to re-supply a JD they already gave.
        existing_jd = state.get("active_jd")
        if existing_jd:
            print(f"[DEBUG] No fresh JD text this turn; reusing existing active_jd: {existing_jd.get('company')} / {existing_jd.get('role')}")
            return {"active_jd": existing_jd}
        return {
            "active_jd": None,
            "active_tailored_resume": None,
            "original_intent": None,
            "messages": [AIMessage(content="Please upload a job description file (.pdf, .docx) or paste the job description text here so I can tailor your resume.")]
        }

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
                    print(f"Error fetching preferences fallback in jd_analyzer: {e}")

    def build_preferences_system_prompt(prefs: list[str]) -> str:
        if not prefs:
            return ""
        bullet_list = "\n".join(f"- {pref}" for pref in prefs)
        return (
            "Active User Preferences to follow:\n"
            f"{bullet_list}\n\n"
            "Ensure your response is customized to respect these preferences."
        )

    # 3. Call the gpt-4o main model to analyze and extract JD details
    try:
        llm = get_llm_main(streaming=False)
        structured_llm = llm.with_structured_output(ExtractedJD)

        system_instructions = (
            "You are an expert technical recruiter. Analyze the provided job description text.\n"
            "Extract the company name, role title, key skills, and core requirements.\n"
            "If the text is NOT a job description (e.g. just greeting, general chat), set is_valid_jd to False."
        )

        # Add company disambiguation rule when a metadata hint is available
        company_hint = state.get("scraped_company_hint") or ""
        if company_hint:
            system_instructions += (
                "\n\nCOMPANY DISAMBIGUATION RULE:\n"
                "A high-confidence company hint extracted from the page metadata is provided below.\n"
                "If it names a specific employer, prefer it over any host portal or job-board name "
                "(e.g. Technopark, LinkedIn, Indeed, Glassdoor) that appears in the page header or body text.\n"
                f"Company hint: {company_hint}"
            )

        if preferences:
            pref_block = build_preferences_system_prompt(preferences)
            system_instructions = f"{pref_block}\n\n{system_instructions}"

        prompt = ChatPromptTemplate.from_messages([
            ("system", system_instructions),
            ("user", "{jd_text}")
        ])

        print(f"[DEBUG] jd_analyzer input text (truncated): {jd_text[:300]}...")
        if company_hint:
            print(f"[DEBUG] jd_analyzer company_hint: {company_hint[:120]}")
        chain = prompt | structured_llm
        result = await chain.ainvoke({"jd_text": jd_text})
        print(f"[DEBUG] jd_analyzer output: is_valid_jd={result.is_valid_jd}, role={result.role}, company={result.company}, skills_count={len(result.skills)}")

        if not result.is_valid_jd:
            # The message wasn't a JD, but it may still be a legitimate follow-up
            # (e.g. "fix the email/linkedin in that resume") that's just long enough
            # to skip the length-based fast path above. Falling back to whatever JD
            # is already active avoids silently dropping the user's real request.
            existing_jd = state.get("active_jd")
            if existing_jd:
                print(f"[DEBUG] Message not a JD, but reusing existing active_jd: {existing_jd.get('company')} / {existing_jd.get('role')}")
                return {"active_jd": existing_jd}
            return {
                "active_jd": None,
                "active_tailored_resume": None,
                "original_intent": None,
                "messages": [AIMessage(content="I couldn't find a valid job description in your message. Please paste the job description text or upload a JD file.")]
            }

        active_jd = {
            "company": result.company,
            "role": result.role,
            "skills": result.skills,
            "requirements": result.requirements,
            "raw_text": jd_text
        }
        print(f"[DEBUG] Successfully analyzed JD: {result.role} at {result.company}")

        return {
            "active_jd": active_jd,
            "messages": [AIMessage(content=f"Analyzing the job description for the **{result.role}** role at **{result.company}**...")]
        }

    except Exception as e:
        print(f"[ERROR] JD analyzer LLM call failed: {e}")
        return {
            "active_jd": None,
            "active_tailored_resume": None,
            "original_intent": None,
            "messages": [AIMessage(content="I encountered an error analyzing the job description. Please try again.")]
        }

