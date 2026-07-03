import json
import logging
from pydantic import BaseModel, Field
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from agent.state import AgentState
from config import get_llm_mini

logger = logging.getLogger(__name__)

class ConciseUserProfile(BaseModel):
    name: str = Field(description="Candidate's full name.")
    title: str = Field(description="Concise professional title (e.g., 'AI Engineer', 'Backend Developer').")
    summary: str = Field(description="A 1-2 sentence summary of their background and key experience.")
    skills: list[str] = Field(description="A list of up to 10 of their primary technical skills/tools.")

async def run(state: AgentState, config: RunnableConfig = None) -> dict:
    print("[DEBUG] User Profiler node execution started.")
    pool = config.get("configurable", {}).get("pool", None) if config else None
    user_id = config.get("configurable", {}).get("user_id", None) if config else None
    
    base_resume = state.get("base_resume")
    if not base_resume:
        print("[DEBUG] No base resume available to profile.")
        return {"user_profile": None}
        
    if isinstance(base_resume, str):
        try:
            base_resume = json.loads(base_resume)
        except Exception:
            base_resume = {"raw_text": base_resume}
            
    resume_text = base_resume.get("raw_text") or ""
    if not resume_text:
        print("[DEBUG] Base resume has empty raw_text.")
        return {"user_profile": None}
        
    # Run LLM to generate concise profile
    try:
        llm = get_llm_mini(streaming=False)
        structured_llm = llm.with_structured_output(ConciseUserProfile)
        
        system_prompt = (
            "You are a professional recruiting assistant.\n"
            "Analyze the user's resume text and extract a concise, high-level profile.\n"
            "Ensure the summary is brief (1-2 sentences) and the skills list contains only the top 10 core technical competencies."
        )
        
        print("[DEBUG] Invoking LLM in user_profiler to generate concise profile...")
        result = await structured_llm.ainvoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=resume_text)
        ])
        
        profile_dict = {
            "name": result.name,
            "title": result.title,
            "summary": result.summary,
            "skills": result.skills
        }
        print(f"[DEBUG] Profile generated: Name={result.name}, Title={result.title}")
        
        # Save profile_summary to database
        if pool is not None and user_id is not None:
            try:
                from db.crud import _uid
                await pool.execute(
                    """
                    UPDATE public.user_resumes 
                    SET profile_summary = $1::jsonb, updated_at = now()
                    WHERE user_id = $2
                    """,
                    json.dumps(profile_dict),
                    _uid(user_id)
                )
                print(f"[DEBUG] Successfully stored user profile summary in user_resumes DB for user {user_id}")
            except Exception as e:
                print(f"[ERROR] Failed to save user profile summary to DB: {e}")
                
        return {
            "user_profile": profile_dict
        }
        
    except Exception as e:
        print(f"[ERROR] User profiling LLM run failed: {e}")
        return {"user_profile": None}
