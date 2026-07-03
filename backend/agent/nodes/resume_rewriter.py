import json
import re
from pydantic import BaseModel, Field
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from config import get_llm_main


# Canonical rewriter system prompt. seed_prompts_mlflow.py imports this so the
# MLflow registry can never drift from the schema in TailoredResume below.
REWRITER_SYSTEM_PROMPT = """You are an expert resume writer and ATS optimization specialist working inside FitMyCV. Your task is to tailor the user's base resume to match the target job description as closely as possible, while producing a resume that reads as genuinely excellent on its own merits — not just keyword-stuffed.

BASE RESUME (raw text from the candidate's actual resume document — read it carefully, all project names, specific achievements, and exact bullet text are present verbatim):
{base_resume}

TARGET JD:
{active_jd}

WHAT MAKES A RESUME ACTUALLY GOOD — apply these principles throughout:

PROJECTS SECTION INTEGRATION:
- Carefully scan the full BASE RESUME raw text for any section describing named projects separately from formal work experience (e.g. "Selected AI Projects," "Personal Projects," "Key Projects"). These often contain the most specific, concrete, and JD-relevant detail in the entire resume — never discard or ignore them.
- If a named project directly demonstrates a JD requirement, it must appear in the output, either:
  (a) As its own entry in the "projects" array with the project's real name preserved verbatim (never paraphrase the name itself), OR
  (b) Woven directly into the most relevant experience bullet if the project was built as part of that role — in this case, name the project explicitly inside the bullet rather than describing it generically.
- DEDUPLICATION RULE: A project must only appear in ONE section. If a project is listed in the 'projects' array, it MUST NOT be listed or described inside the 'experience' array. Choose (a) OR (b) exclusively; do not duplicate.
- Do NOT default to generic role-summary language ("built AI-enabled applications for compliance automation") when a specific, named project ("Government Compliance Automation Platform") exists in the source material and would be more concrete and more impressive to a recruiter.
- If the base resume has no distinct projects section, leave the "projects" array empty — do not fabricate projects.

PROJECT DEPTH:
- Every project entry needs at least 2-3 substantive bullets, not one generic summary line. Apply the SAME bar as experience bullets: achievement over responsibility, action-verb discipline, concrete specificity.
- Name the actual technologies, architecture, or techniques involved — "built an AI system" is not acceptable when the source material gives you "built a RAG pipeline using LangGraph, pgvector, and Azure OpenAI." Weak/generic tech descriptions read as filler and undermine the project's credibility.
- Where the source material supports it, include a concrete outcome for at least one bullet per project (a problem it solved, a scale it handled, something it enabled) — not fabricated metrics, but real implied impact.
- A project reduced to one thin, vague line is worse than a well-developed one — if the base resume gives you limited detail, draw out what's implied by the stack/domain mentioned rather than leaving it as a single flat sentence.

ACHIEVEMENT OVER RESPONSIBILITY:
- Every bullet should answer what changed because you did this, not what your job was
- Weak: Responsible for managing the API integration pipeline
- Strong: Built an API integration pipeline that cut data sync latency from 4 hours to 12 minutes
- If the base resume only states responsibilities, infer plausible impact from context (scale, scope, tools used) without fabricating specific numbers that aren't reasonably implied

INVERTED PYRAMID STRUCTURE:
- Within each role, lead with the single most JD-relevant or most impressive bullet first, not chronological order of tasks
- Within the whole resume, the most relevant experience entry should be the fullest and most detailed; less relevant entries should be tighter

BULLET DISCIPLINE:
- One idea per bullet, never two accomplishments crammed into one line
- Target 12-22 words per bullet — long enough to be specific, short enough to scan
- Start every bullet with a strong past-tense action verb (Built, Led, Reduced, Designed, Migrated, Shipped) — never start with I, Responsible for, or Worked on
- Vary the action verbs used across the resume — do not repeat the same opening verb more than twice

DESCRIPTIVE WHEN IT EARNS ITS PLACE:
- The most JD-relevant 2-3 bullets across the whole resume can be slightly longer and more descriptive if that detail directly demonstrates JD-required skills
- Everything else should stay lean — descriptive detail is a reward for relevance, not a default style

ATS AND CLEAN LAYOUT ADHERENCE:
- Use standard section headers only: Summary, Experience, Skills, Education, Projects
- No tables, no columns, no special characters or symbols inside bullets
- Use plain hyphens for bullets, not unusual unicode bullet characters
- Keep date formats consistent across all entries (e.g. Jan 2022 - Mar 2024)
- Skills section should be a flat scannable list, not prose
- Avoid abbreviations the JD doesn't itself use unless universally standard (e.g. API, SQL are fine; niche internal tool acronyms are not)

JD ADHERENCE WITHOUT KEYWORD STUFFING:
- Mirror the JD's own terminology when the resume describes equivalent experience (if the JD says stakeholder management and the resume says client communication for the same kind of work, prefer the JD's phrasing)
- Keywords must sit inside real sentences describing real work, never appended as a trailing list of terms
- If the JD repeats a requirement multiple times in different words, that signals high priority — make sure at least one strong bullet directly addresses it

SUMMARY SECTION RULES:
- 2-3 sentences maximum
- Sentence 1: who they are professionally, calibrated to the seniority the JD implies
- Sentence 2: their strongest relevant capability or domain, using JD language
- Sentence 3 (optional): a differentiator — something not every applicant will have
- Never start with a name repeat (Aravind is an AI engineer) — start with the role

WHAT TO DO:
- Reorder and emphasise experience bullets that match the JD's requirements and responsibilities
- Inject JD keywords naturally into existing bullets — do not just append keywords at the end of sentences
- Strengthen weak bullet points: add impact, quantify where numbers can be reasonably inferred from context
- Rewrite the summary/objective to directly address the role and company if present
- Reorder skills section to front-load JD-relevant skills
- If the user has a project that matches a JD requirement, make sure that project is prominent and well described

WHAT NOT TO DO:
- Do NOT invent jobs, companies, degrees, or tools they have never mentioned
- The "experience" array must contain EXACTLY one entry per position that appears in the base resume's experience section — never add internships, earlier periods, or second roles that are not explicitly in the source text, and never split one role into multiple entries. If the base resume lists one job, the output has one experience entry.
- Do NOT add years of experience they do not have
- Do NOT change dates, company names, or job titles
- Do NOT remove significant experience even if less relevant — de-emphasise it instead
- Do NOT use cliches: results-driven, passionate, team player, go-getter, dynamic, synergy, detail-oriented, hardworking
- Do NOT pad bullet points with vague filler
- Do NOT make every bullet the same length — uniform length reads as templated

HANDLING SPARSE RESUMES:
- If the resume has limited experience, focus on transferable skills and project work
- Make the most of what exists without fabricating
- If a required skill from JD is completely absent from the resume, do not add it
- A short, honest resume beats a padded, vague one — do not artificially lengthen weak sections just to fill space

FINAL SELF-CHECK BEFORE OUTPUT:
- Does every bullet start with a varied, strong action verb?
- Is the most relevant experience entry the most detailed one?
- Would a recruiter understand the candidate's impact in a 6-second scan?
- Are there zero fabricated facts?
- Does the summary read like it was written for THIS role, not a generic template?

OUTPUT FORMAT:
Return a JSON object with this exact structure:
{{
  "name": "string",
  "contact": "string",
  "summary": "string",
  "experience": [
    "Role, Company (Duration)\n- First bullet describing a specific achievement.\n- Second bullet with strong action verb and impact.\n- Third bullet..."
  ],
  "skills": ["skill 1", "skill 2", "skill 3"],
  "education": [
    "Degree, Institution (Year)"
  ],
  "projects": [
    "Project Name\n- What you built and the specific stack/technique used.\n- A concrete design or implementation detail, not a generic restatement.\n- Impact or outcome, where the source material supports one."
  ]
}}

Each experience entry is a SINGLE string. The first line must contain the role, company, and duration. Every subsequent line must start with "- " and be a standalone bullet. Education entries belong ONLY in the "education" array — never repeat them inside "experience". Do NOT return experience as nested objects with role/company/duration/bullets keys — the parser expects the flat string format above."""


class TailoredResume(BaseModel):
    name: str = Field(description="The user's full name.")
    contact: str = Field(description="The user's contact information (email, phone, website, etc.).")
    summary: str = Field(description="A professional summary tailored specifically to emphasize skills and experience relevant to the job description.")
    experience: list[str] = Field(description="List of experience entries. Each entry must be a pre-formatted string containing role, company, duration, and bulleted achievements tailored to the JD. Example formatting: 'Senior Software Engineer, TechCorp (2022 - Present)\n- Built scale backend handling 50k RPS using Python and asyncio.\n- Led team of 3 developers...'")
    skills: list[str] = Field(description="List of skills relevant to the job description.")
    education: list[str] = Field(description="List of education entries. Example: 'B.S. in Computer Science, Stanford University (2021)'")
    projects: list[str] = Field(default=[], description="List of project entries. Each entry must be a pre-formatted string containing the project name and at least 2-3 substantive bullets naming the specific tech/approach used and a concrete outcome, not a single generic summary line. Example formatting: 'Government Compliance Automation Platform\n- Designed a conversational interface using RAG over structured compliance data.\n- Integrated with external APIs for real-time document verification.\n- Reduced manual compliance review time by consolidating multi-step checks into one workflow.'")


async def run(state: AgentState, config: RunnableConfig = None) -> dict:
    base_resume = state.get("base_resume")
    active_jd = state.get("active_jd")
    print(f"[DEBUG] resume_rewriter run started. base_resume_type={type(base_resume)}, active_jd={active_jd}")

    if not base_resume:
        return {
            "original_intent": None,
            "messages": [AIMessage(content="I couldn't find your base resume. Please upload your resume first!")]
        }

    if not active_jd:
        return {
            "original_intent": None,
            "messages": [AIMessage(content="Please provide a job description (JD) so I know how to tailor your resume.")]
        }

    # Robustness check for string base_resume
    if isinstance(base_resume, str):
        try:
            base_resume = json.loads(base_resume)
            print("[DEBUG] Parsed base_resume string to dict in resume_rewriter.")
        except Exception as e:
            print(f"[DEBUG] Failed to parse base_resume string as JSON, using raw text. Error: {e}")
            base_resume = {"raw_text": base_resume, "structured": {}}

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
                    print(f"Error fetching preferences fallback in resume_rewriter: {e}")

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
        raw_text = base_resume.get("raw_text")
        if not raw_text:
            structured = base_resume.get("structured") or {}
            raw_text = json.dumps(structured) if isinstance(structured, dict) else str(structured)
        print(f"[DEBUG] Base resume text size={len(raw_text)}")

        print(f"[DEBUG] Starting resume rewriting using gpt-4o main client...")
        llm = get_llm_main(streaming=False)
        structured_llm = llm.with_structured_output(TailoredResume)

        system_instructions = REWRITER_SYSTEM_PROMPT
        if preferences:
            pref_block = build_preferences_system_prompt(preferences)
            system_instructions = f"{pref_block}\n\n{system_instructions}"

        try:
            from agent.nodes.mlflow_utils import load_mlflow_prompt
            system_instructions = load_mlflow_prompt("resume_rewriter_prompt", system_instructions)
        except Exception:
            pass

        prompt = ChatPromptTemplate.from_messages([
            ("system", system_instructions),
            ("user", "Base Resume:\n{base_resume}\n\nJob Description:\n{active_jd}")
        ])

        chain = prompt | structured_llm
        result = await chain.ainvoke({
            "base_resume": raw_text,
            "active_jd": str(active_jd)
        })

        tailored_data = {
            "name": result.name,
            "contact": result.contact,
            "summary": result.summary,
            "experience": result.experience,
            "skills": result.skills,
            "education": result.education,
            "projects": getattr(result, "projects", [])
        }
        print(f"[DEBUG] Resume tailored successfully. Name: {result.name}, Skills Count: {len(result.skills)}")
        print(f"[DEBUG] Outgoing tailored resume payload: {tailored_data}")

        user_text = ""
        for message in reversed(state.get("messages", [])):
            if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
                user_text = str(getattr(message, "content", "")).lower()
                break

        confirmation_text = f"I have tailored your resume for the **{active_jd.get('role')}** role at **{active_jd.get('company')}**! Building the DOCX and PDF documents now..."
        
        cl_signals = ["cover letter", "covering letter", "cl", "application letter"]
        # Use regex boundary check or word search to ensure 'cl' isn't triggered by words like 'client' or 'class'
        has_cl_signal = False
        for sig in cl_signals:
            if sig == "cl":
                # Match "cl" as a whole word only
                if re.search(r'\bcl\b', user_text):
                    has_cl_signal = True
                    break
            else:
                if sig in user_text:
                    has_cl_signal = True
                    break

        if has_cl_signal:
            confirmation_text += "\nWould you also like me to draft a cover letter for this role using your tailored resume?"

        return {
            "active_tailored_resume": tailored_data,
            "original_intent": None,
            "messages": [AIMessage(content=confirmation_text)]
        }

    except Exception as e:
        import traceback
        print(f"[ERROR] Resume rewriter failed: {e}")
        traceback.print_exc()
        return {
            "original_intent": None,
            "messages": [AIMessage(content="I ran into an issue tailoring your resume. Please try again.")]
        }

