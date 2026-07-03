import json
from langchain_core.messages import AIMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from agent.memory_utils import build_context_messages
from agent.memory_config import MIN_MESSAGES_BEFORE_SUMMARIZING
from config import get_llm_mini


def build_preferences_system_prompt(preferences: list[str]) -> str:
    if not preferences:
        return ""
    bullet_list = "\n".join(f"- {pref}" for pref in preferences)
    return (
        "Active User Preferences to follow:\n"
        f"{bullet_list}\n\n"
        "Ensure your response is customized to respect these preferences."
    )


async def run(state: AgentState, config: RunnableConfig = None) -> dict:
    user_profile = state.get("user_profile")
    base_resume = state.get("base_resume")
    print(f"[DEBUG] generic_chat run started. User profile: {user_profile}")
    
    # Render a resume context block
    resume_context = "No base resume has been uploaded by the user yet. Ask them to upload their resume when they want to get started."
    
    if user_profile and isinstance(user_profile, dict):
        name = user_profile.get("name") or "Candidate"
        title = user_profile.get("title") or "Professional"
        summary = user_profile.get("summary") or ""
        skills = user_profile.get("skills") or []
        skills_str = ", ".join(skills) if isinstance(skills, list) else str(skills)
        
        resume_context = (
            f"The user has uploaded a resume.\n"
            f"Candidate Name: {name}\n"
            f"Title: {title}\n"
            f"Summary: {summary}\n"
            f"Skills: {skills_str}"
        )
    elif base_resume and isinstance(base_resume, dict):
        # Robustly handle string formats
        if isinstance(base_resume, str):
            try:
                base_resume = json.loads(base_resume)
            except Exception:
                base_resume = {"raw_text": base_resume, "structured": {}}
                
        structured = base_resume.get("structured") or {}
        if isinstance(structured, str):
            try:
                structured = json.loads(structured)
            except Exception:
                structured = {}
                
        name = structured.get("name") or "Candidate"
        summary = structured.get("summary") or "No summary provided."
        skills = structured.get("skills") or []
        skills_str = ", ".join(skills) if isinstance(skills, list) else str(skills)
        
        resume_context = (
            f"The user has uploaded a base resume.\n"
            f"Original filename: {base_resume.get('original_filename', 'Unknown')}\n"
            f"- Name: {name}\n"
            f"- Summary: {summary[:500]}...\n"
            f"- Skills: {skills_str}"
        )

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
                    print(f"Error fetching preferences fallback in generic_chat: {e}")

    system_instructions = (
        "You are Antigravity, an agentic AI career coach and job search assistant.\n"
        "You live inside a chat window and can help the user tailor resumes, track job applications, draft outreach/application emails, and export spreadsheets.\n\n"
        f"User background/resume context:\n{resume_context}\n\n"
        "If the user's latest message contains a marker like '[Uploaded Resume: filename]', they just attached "
        "a file via the paperclip button rather than typing something. Acknowledge specifically what they uploaded "
        "(referencing the resume context above, e.g. their name or a standout skill/role), then ask what they'd "
        "like to do with it — tailor it to a job description, get feedback/critique, LinkedIn help, etc. "
        "Keep it natural and short, not templated. If there's also typed text alongside the marker, treat that as "
        "the actual instruction and respond to it directly instead of just asking what they want.\n\n"
        "Answer the user's latest query politely, professionally, and concisely."
    )
    if preferences:
        pref_block = build_preferences_system_prompt(preferences)
        system_instructions = f"{pref_block}\n\n{system_instructions}"

    prompt = ChatPromptTemplate.from_messages([
        ("system", system_instructions),
        ("placeholder", "{messages}")
    ])
    
    print(f"[DEBUG] Invoking generic_chat LLM model with query context...")
    llm = get_llm_mini(streaming=True)
    chain = prompt | llm
    
    all_msgs = state.get("messages", [])
    print(
        f"[MEMORY] generic_chat: "
        f"rolling_summary_length={len(state.get('rolling_summary', ''))}, "
        f"total_messages={len(all_msgs)}, "
        f"summarized_through={state.get('summarized_through_index', 0)}"
    )
    context_msgs = build_context_messages(
        messages=all_msgs,
        rolling_summary=state.get("rolling_summary", ""),
        summary_version=state.get("summary_version", 0),
    )
    use_summary = len(all_msgs) > MIN_MESSAGES_BEFORE_SUMMARIZING and bool(state.get("rolling_summary"))
    if use_summary:
        print(f"[MEMORY] generic_chat passing ROLLING MEMORY to context. Summary: '{state.get('rolling_summary')[:120]}...' + recent {len(context_msgs)-1} messages verbatim.")
    else:
        print(f"[MEMORY] generic_chat passing LATEST/FULL raw memory to context ({len(context_msgs)} messages verbatim).")
    response = await chain.ainvoke({"messages": context_msgs})
    print(f"[DEBUG] LLM response received: {response.content}")
    
    print("[DEBUG] generic_chat finished.")
    return {
        "messages": [response]
    }

