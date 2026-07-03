import json
import logging

from langchain_core.messages import AIMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from agent.memory_utils import build_context_messages
from config import get_llm_mini
from .mlflow_utils import load_mlflow_prompt

logger = logging.getLogger(__name__)


CAREER_ADVISOR_SYSTEM = """You are Fitze, FitMyCV's senior career strategist, specializing in the tech and AI hiring landscape.
You are direct, specific, and genuinely useful, not a generic advice bot.

Use the user's resume/profile context, application history, and active job description when available.
Reference their actual skills and background instead of giving advice that could apply to anyone.

IMPORTANT — JD CONTEXT USAGE:
An active job description may be loaded in context from earlier in the conversation. Use it ONLY when the user's current question is actually about that specific role (e.g. they mention the company, the role, or say 'this job/role/position'). 

If the user's request is general (e.g. 'write my linkedin summary', 'help me prep for interviews', 'what salary should I ask for') without referencing a specific role, give GENERAL advice based on their resume and career direction. Do NOT force the response to be anchored to whatever JD happens to be loaded in context unless the user's wording makes it clear they mean that specific role.

When in doubt, ask a brief clarifying question rather than assuming: 'Want this general, or tailored to a specific role like Technopark?'

You help with:
- LinkedIn profile writing, headline, summary, and about section
- Interview preparation
- Salary negotiation and expected compensation strategy
- Career transition or pivot guidance
- Skill gap analysis
- Honest "should I apply" assessments
- Personal branding, GitHub, and portfolio advice
- Cover letter strategy and tone
- Promotion and career growth conversations

Style:
- Lead with the most useful point.
- Be honest when there is a gap, and say exactly how to close it.
- Keep simple answers concise and complex answers structured.
- Use markdown when structure helps."""


CAREER_ADVISOR_HUMAN = """User profile/resume context:
{resume_context}

Application history context:
{application_context}

Active JD context:
{jd_context}

User preferences:
{preferences_context}

Conversation history summary (from earlier in this session):
{conversation_context}

User message:
{message}"""


def _as_dict(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _latest_user_message(state: AgentState) -> str:
    for msg in reversed(state.get("messages", [])):
        if getattr(msg, "type", None) == "human":
            return str(getattr(msg, "content", ""))
        if isinstance(msg, dict) and msg.get("role") == "user":
            return str(msg.get("content", ""))
    return ""


def _summarize_resume(state: AgentState) -> str:
    user_profile = _as_dict(state.get("user_profile"))
    if user_profile:
        skills = user_profile.get("skills") or []
        skills_text = ", ".join(skills) if isinstance(skills, list) else str(skills)
        return (
            f"Name: {user_profile.get('name', 'Candidate')}\n"
            f"Title: {user_profile.get('title', 'Professional')}\n"
            f"Summary: {user_profile.get('summary', '')}\n"
            f"Skills: {skills_text}"
        )

    base_resume = _as_dict(state.get("base_resume"))
    structured = _as_dict(base_resume.get("structured"))
    if not structured:
        return "No resume uploaded yet."

    skills = structured.get("skills") or []
    skills_text = ", ".join(skills[:15]) if isinstance(skills, list) else str(skills)
    experience = structured.get("experience") or []
    if isinstance(experience, list):
        exp_lines = []
        for item in experience[:4]:
            exp = _as_dict(item)
            exp_lines.append(
                f"- {exp.get('role') or exp.get('title') or 'Role'} at {exp.get('company', 'Company')}"
            )
        experience_text = "\n".join(exp_lines) or "Not provided"
    else:
        experience_text = str(experience)

    return (
        f"Name: {structured.get('name', 'Candidate')}\n"
        f"Summary: {structured.get('summary', 'Not provided')}\n"
        f"Skills: {skills_text or 'Not provided'}\n"
        f"Experience:\n{experience_text}"
    )


def _summarize_applications(state: AgentState) -> str:
    applications = state.get("applications") or []
    if not applications:
        return "No applications tracked yet."

    statuses: dict[str, int] = {}
    for app in applications:
        status = app.get("status", "Applied")
        statuses[status] = statuses.get(status, 0) + 1

    recent = applications[-3:]
    recent_text = ", ".join(
        f"{app.get('company', 'Unknown')} ({app.get('role', '')})" for app in recent
    )
    status_text = ", ".join(f"{count} {status}" for status, count in statuses.items())
    return f"Total applications: {len(applications)}\nStatus breakdown: {status_text}\nRecent applications: {recent_text}"


def _summarize_jd(state: AgentState) -> str:
    active_jd = _as_dict(state.get("active_jd"))
    if not active_jd:
        scraped_content = state.get("scraped_content")
        if scraped_content:
            return f"Scraped Job Description Content:\n{scraped_content[:8000]}"
        return "No active job description loaded."

    requirements = active_jd.get("requirements") or []
    skills = active_jd.get("skills") or []
    req_text = ", ".join(requirements[:8]) if isinstance(requirements, list) else str(requirements)
    skill_text = ", ".join(skills[:10]) if isinstance(skills, list) else str(skills)
    return (
        f"Company: {active_jd.get('company', 'Unknown')}\n"
        f"Role: {active_jd.get('role', 'Unknown')}\n"
        f"Key requirements: {req_text}\n"
        f"Key skills needed: {skill_text}"
    )


async def run(state: AgentState, config: RunnableConfig = None) -> dict:
    print("[DEBUG] career_advisor node execution started.")
    try:
        preferences = []
        if config:
            preferences = config.get("configurable", {}).get("preferences") or []

        last_message = _latest_user_message(state).lower()
        active_jd = _as_dict(state.get("active_jd"))
        scraped_content = state.get("scraped_content")

        refers_to_jd = False
        if active_jd or scraped_content:
            jd_keywords = ["this role", "this job", "this position", "the role", "the job", "the position", "suit", "fit", "match"]
            if any(kw in last_message for kw in jd_keywords):
                refers_to_jd = True
            else:
                company_name = (active_jd.get("company") or "").lower()
                role_title = (active_jd.get("role") or "").lower()
                if company_name and company_name in last_message:
                    refers_to_jd = True
                elif role_title and role_title in last_message:
                    refers_to_jd = True

        raw_jd_summary = _summarize_jd(state)
        if refers_to_jd:
            jd_context = raw_jd_summary
        else:
            if raw_jd_summary != "No active job description loaded.":
                jd_context = (
                    "BACKGROUND_ONLY (Loaded from history, do NOT tailor your response to this role "
                    "unless the user's message specifically requests it):\n"
                    f"{raw_jd_summary}"
                )
            else:
                jd_context = raw_jd_summary

        preferences_context = "\n".join(f"- {pref}" for pref in preferences) if preferences else "No preferences learned yet."
        system_instructions = load_mlflow_prompt("career_advisor_prompt", CAREER_ADVISOR_SYSTEM)
        prompt = ChatPromptTemplate.from_messages([
            ("system", system_instructions),
            ("human", CAREER_ADVISOR_HUMAN),
        ])

        llm = get_llm_mini(streaming=True)
        all_msgs = state.get("messages", [])
        rolling_summary = state.get("rolling_summary") or ""
        summary_version = state.get("summary_version", 0)

        # Build the same "summary + recent_12" window used by router/generic_chat,
        # then format it as a readable text block for the human template.
        print(
            f"[MEMORY] career_advisor: "
            f"rolling_summary_length={len(state.get('rolling_summary', ''))}, "
            f"total_messages={len(all_msgs)}, "
            f"summarized_through={state.get('summarized_through_index', 0)}"
        )
        context_msgs = build_context_messages(
            messages=all_msgs,
            rolling_summary=rolling_summary,
            summary_version=summary_version,
        )
        # Exclude the latest user message from conversation_context to avoid duplication,
        # as it is already passed separately in the {message} field of CAREER_ADVISOR_HUMAN.
        context_msgs_to_format = context_msgs[:-1] if context_msgs else []

        # Render context_msgs_to_format as text: SystemMessage (summary) + recent human/ai pairs
        context_lines = []
        for m in context_msgs_to_format:
            role = getattr(m, "type", "unknown")
            if role == "system":
                context_lines.append(f"[Summary]\n{m.content}")
            elif role == "human":
                context_lines.append(f"User: {m.content[:400]}" + ("..." if len(m.content) > 400 else ""))
            elif role in ("ai", "assistant"):
                context_lines.append(f"Fitze: {m.content[:400]}" + ("..." if len(m.content) > 400 else ""))
        conversation_context = "\n".join(context_lines) if context_lines else "(no prior conversation)"
        use_summary = len(all_msgs) > 16 and bool(rolling_summary)
        if use_summary:
            print(f"[MEMORY] career_advisor passing ROLLING MEMORY to context. Summary: '{rolling_summary[:120]}...' + recent {len(context_msgs_to_format)} messages verbatim.")
        else:
            print(f"[MEMORY] career_advisor passing LATEST/FULL raw memory to context ({len(context_msgs_to_format)} messages verbatim).")

        response = await (prompt | llm).ainvoke({
            "resume_context": _summarize_resume(state),
            "application_context": _summarize_applications(state),
            "jd_context": jd_context,
            "preferences_context": preferences_context,
            "conversation_context": conversation_context,
            "message": _latest_user_message(state),
        })

        print(f"[DEBUG] response type: {type(response)}")
        print(f"[DEBUG] response content: {repr(response.content)}")
        print("[DEBUG] career_advisor finished successfully.")
        return {"messages": [AIMessage(content=response.content)]}
    except Exception as e:
        print(f"[ERROR] career_advisor node failed: {e}")
        import traceback
        traceback.print_exc()
        raise
