import json
import logging
import re
from datetime import datetime
from uuid import UUID
from typing import Literal
from pydantic import BaseModel, Field
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from agent.memory_utils import build_context_messages
from agent.memory_config import MIN_MESSAGES_BEFORE_SUMMARIZING
from config import get_llm_main
from db import crud

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(r'https?://[^\s/$.?#].[^\s]*', re.IGNORECASE)


INTENTS = {
    "GENERIC_CHAT",
    "CAREER_ADVICE",
    "TAILOR_RESUME",
    "SHOW_APPLICATIONS",
    "UPDATE_APPLICATION",
    "COMPOSE_EMAIL",
    "DRAFT_COVER_LETTER",
    "EXPORT_EXCEL",
    "SCRAPE",
    "USER_PROFILE",
    "END"
}


class RouterOutput(BaseModel):
    intent: Literal[
        "GENERIC_CHAT", "CAREER_ADVICE", "TAILOR_RESUME",
        "SHOW_APPLICATIONS", "UPDATE_APPLICATION",
        "COMPOSE_EMAIL", "DRAFT_COVER_LETTER", "EXPORT_EXCEL", "SCRAPE", "USER_PROFILE"
    ] = Field(description="The classified intent of the user message.")
    should_track_application: bool = Field(description="Set true if the user message contains any signal of a real job application event.")
    is_link_share: bool = Field(default=False, description="Set true if the user is sharing a URL link to be parsed/scraped (e.g. bare URL, or URL with a short query). Set false if any URL present is incidental (like accommodations links in a pasted job description).")



def _latest_user_text(state: AgentState) -> str:
    for message in reversed(state.get("messages", [])):
        if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
            return str(getattr(message, "content", ""))
    return ""


def check_is_resume_heuristic(text: str) -> bool:
    t = text.lower()
    return "experience" in t and "education" in t and "skills" in t


async def parse_and_save_pasted_resume(pool, user_id: str, text: str) -> dict | None:
    try:
        from routers.user import parse_resume_llm
        structured_json = await parse_resume_llm(text)
        
        if not structured_json.get("is_resume", True):
            print("[DEBUG] Pasted text did not pass resume validation check in router.")
            return None
            
        structured_json["raw_text"] = text
        import time
        timestamp = int(time.time())
        storage_path = f"{user_id}/pasted_resume_{timestamp}.txt"
        
        # Upload the raw text of the resume to Supabase storage
        from storage import upload_private_file
        content_bytes = text.encode("utf-8")
        await upload_private_file("resumes", storage_path, content_bytes, "text/plain")
        
        # Check and delete old resume from storage
        old_row = await pool.fetchrow(
            "SELECT storage_path FROM public.user_resumes WHERE user_id = $1",
            crud._uid(user_id)
        )
        if old_row:
            try:
                from storage import get_supabase_client
                import anyio
                def _delete():
                    try:
                        get_supabase_client().storage.from_("resumes").remove([old_row["storage_path"]])
                    except Exception:
                        pass
                await anyio.to_thread.run_sync(_delete)
            except Exception:
                pass

        await pool.execute(
            """
            INSERT INTO public.user_resumes (user_id, storage_path, original_filename, parsed_data, uploaded_at, updated_at)
            VALUES ($1, $2, $3, $4::jsonb, now(), now())
            ON CONFLICT (user_id)
            DO UPDATE SET
              storage_path = EXCLUDED.storage_path,
              original_filename = EXCLUDED.original_filename,
              parsed_data = EXCLUDED.parsed_data,
              profile_summary = NULL,
              updated_at = now()
            """,
            crud._uid(user_id),
            storage_path,
            "pasted_resume.txt",
            json.dumps(structured_json)
        )
        
        return {
            "raw_text": text,
            "structured": structured_json,
            "original_filename": "pasted_resume.txt",
            "uploaded_at": str(datetime.now())
        }
    except Exception as e:
        print(f"Error in parse_and_save_pasted_resume: {e}")
    return None


def build_preferences_system_prompt(preferences: list[str]) -> str:
    if not preferences:
        return ""
    bullet_list = "\n".join(f"- {pref}" for pref in preferences)
    return (
        "Active User Preferences to follow:\n"
        f"{bullet_list}\n\n"
        "Ensure your response is customized to respect these preferences."
    )


async def run(state: AgentState, config: RunnableConfig) -> dict:
    pool = config.get("configurable", {}).get("pool", None)
    user_id = config.get("configurable", {}).get("user_id", None)
    session_id = config.get("configurable", {}).get("session_id", None)
    is_link_share = False

    user_text = _latest_user_text(state)
    print(f"[DEBUG] Router run started. original_intent in state={state.get('original_intent')}")
    print(f"[DEBUG] Router run started. Latest user message: '{user_text}'")

    # Sync applications from database if not loaded in state. Deliberately user-level,
    # not session-level -- a user's applications should show up regardless of which
    # chat session they're currently in.
    applications = state.get("applications") or []
    if not applications and pool is not None:
        applications = await crud.list_applications(pool, user_id, None)

    if pool is None:
        logger.warning("router: running without DB pool (Studio/test mode)")

    # Fetch preferences
    preferences = []
    if pool is not None:
        try:
            pref_row = await pool.fetchrow(
                "SELECT preferences FROM public.user_preferences WHERE user_id = $1",
                crud._uid(user_id)
            )
            if pref_row and pref_row["preferences"]:
                raw_prefs = pref_row["preferences"]
                if isinstance(raw_prefs, str):
                    preferences = json.loads(raw_prefs)
                elif isinstance(raw_prefs, list):
                    preferences = raw_prefs
        except Exception as e:
            logger.error(f"Failed to fetch preferences in router: {e}")

    if "configurable" not in config:
        config["configurable"] = {}
    config["configurable"]["preferences"] = preferences

    # Classify intent using the LLM model
    intent = "GENERIC_CHAT"
    should_track_application = False
    original_intent = state.get("original_intent")
    if original_intent:
        # Handle scrape error on loopback
        scraped_content = state.get("scraped_content") or ""
        if scraped_content.startswith("[ERROR:"):
            print("[DEBUG] Scrape failure on loopback. Routing to END.")
            return {
                "intent": "END",
                "check_app_tracker": False,
                "original_intent": None,
            }

        # Cover letter / email via scraped link: route to jd_analyzer first, PRESERVING
        # original_intent. Without this, a scraped JD never gets parsed into active_jd
        # for these two intents (unlike TAILOR_RESUME, which always goes through
        # jd_analyzer directly) — email_composer/cover_letter_generator would then
        # silently fall back to placeholder "Company"/"Position" text.
        if original_intent in ("DRAFT_COVER_LETTER", "COMPOSE_EMAIL") and state.get("active_jd") is None and scraped_content:
            print(f"[DEBUG] {original_intent} redirect fired. original_intent preserved, routing to jd_analyzer.")
            print(f"[DEBUG] Scrape loopback for {original_intent}: routing to jd_analyzer to parse scraped JD.")
            return {
                "intent": "TAILOR_RESUME",
                "check_app_tracker": False,
                "original_intent": original_intent,
                "base_resume": state.get("base_resume"),
                "user_profile": state.get("user_profile"),
                "applications": applications,
            }

        print(f"[DEBUG] Reusing original intent from loopback: {original_intent}")
        intent = original_intent
        should_track_application = state.get("check_app_tracker") or False
    elif state.get("awaiting_cover_letter_confirmation") and not URL_PATTERN.search(user_text):
        print("[DEBUG] Confirmation check: Awaiting cover letter confirmation. Routing to DRAFT_COVER_LETTER.")
        return {
            "intent": "DRAFT_COVER_LETTER",
            "check_app_tracker": False,
        }
    else:
        try:
            llm = get_llm_main(streaming=False)
            structured_llm = llm.with_structured_output(RouterOutput)

            system_instructions = (
                "You are an intelligent intent router for a personal job-search career assistant.\n"
                "Analyze the conversation history and the latest user message. Classify the user's intent into exactly one of these labels:\n\n"
                "FILE UPLOAD ACKNOWLEDGMENT — CHECK THIS FIRST, before anything else:\n"
                "If the user's ENTIRE latest message is just a bare attachment marker like '[Uploaded Resume: filename.pdf]' — "
                "no job description text, no other typed instruction, nothing else in the message — classify it as GENERIC_CHAT. "
                "This only means the user pressed Send right after attaching a file via the paperclip button; it is an upload "
                "notification, NOT a request to tailor it and NOT a request for career advice about a role. Ignore any earlier "
                "conversation topic (career advice, job search, etc.) when making this call — the bare marker alone always "
                "means GENERIC_CHAT. Only override this if the SAME message also contains actual job description text or an "
                "explicit instruction (e.g. 'tailor this', 'review this', 'prep me for an interview at X') alongside the marker.\n\n"
                "- TAILOR_RESUME: The user is explicitly asking to tailor, rewrite, or update their resume for a specific job/role/job description, or providing a Job Description (JD).\n"
                "- SHOW_APPLICATIONS: The user wants to see their job application tracking table, lists of jobs they applied to, or history.\n"
                "- UPDATE_APPLICATION: The user wants to log a new job application, add a tracked job, or update the status of an existing job application (e.g., 'Google interview stage').\n"
                "- COMPOSE_EMAIL: The user is asking to draft/write an outreach or follow-up email (NOT a cover letter document) for a job.\n"
                "- DRAFT_COVER_LETTER: The user wants a formal cover letter document written or exported/downloaded for a specific role.\n"
                "- EXPORT_EXCEL: The user wants to download, export, or generate an Excel spreadsheet of their application history.\n"
                "- CAREER_ADVICE: The user is asking for LinkedIn profile/profile summary/headline/about writing, interview preparation, salary negotiation, career transition or pivot guidance, skill gap analysis, 'should I apply' assessments, personal branding, GitHub or portfolio advice, cover letter strategy/tone, promotion strategy, career growth, or job-search strategy advice.\n"
                "- GENERIC_CHAT: General chit-chat, greetings, questions about the app itself, or simple questions ABOUT their resume (like 'did you get my resume', 'what is on my resume', 'explain my experience') WITHOUT asking for career strategy or tailoring it to a new JD.\n\n"
                "SECONDARY CLASSIFICATION — should_track_application:\n"
                "Set true if the message contains ANY signal of a real job application event:\n"
                "  - User mentions applying to a company\n"
                "  - User mentions receiving interview, offer, or rejection\n"
                "  - User wants to update an application status\n"
                "  - User says they sent their resume to someone\n"
                "  - User mentions a recruiter contacting them\n\n"
                "Set false for:\n"
                "  - General conversation, questions, philosophy, advice\n"
                "  - Resume tailoring requests with no apply event\n"
                "  - LinkedIn help, interview prep, salary questions\n"
                "  - Anything where no real-world application has occurred\n\n"
                "Note: can be true even when intent is GENERIC_CHAT.\n"
                "Example: 'I applied to Google yesterday any tips for the interview?' → intent=CAREER_ADVICE, should_track=true\n\n"
                "LINK-SHARE DETECTION:\n"
                "Classify whether the user's latest message is primarily a link share (is_link_share: true/false) independently of intent:\n"
                "- Set is_link_share to true if the message is a bare URL, or a URL accompanied only by a short remark/command "
                "(e.g. 'please scrape this: http://...', 'here is the link http://...', 'tailor to this: http://...'), with no other substantial content.\n"
                "- Set is_link_share to false if the message contains substantial text, a pasted job description "
                "(with requirements, responsibilities, qualifications), or if any URL present is incidental "
                "(such as accommodations, corporate benefits links, or legal boilerplate at the end of a pasted job description)."
            )
            if preferences:
                pref_block = build_preferences_system_prompt(preferences)
                system_instructions = f"{pref_block}\n\n{system_instructions}"

            # Inject scraped page context if present
            if state.get("scraped_content"):
                scraped_preview = state["scraped_content"][:10000]
                system_instructions += f"\n\nHere is the scraped content from the URL the user shared:\n{scraped_preview}\n"

            # Inject active cover letter context if present
            if state.get("active_cover_letter"):
                system_instructions += "\n\nAn active cover letter is currently drafted. If the user asks to export, download, or get a PDF of the cover letter ('pdf of this', 'download it'), route to DRAFT_COVER_LETTER.\n"

            # Dynamically load template from MLflow Prompt Registry if online
            try:
                from agent.nodes.mlflow_utils import load_mlflow_prompt
                system_instructions = load_mlflow_prompt("router_prompt", system_instructions)
            except Exception:
                pass

            prompt = ChatPromptTemplate.from_messages([
                ("system", system_instructions),
                ("placeholder", "{messages}")
            ])

            chain = prompt | structured_llm
            all_msgs = state.get("messages", [])
            print(
                f"[MEMORY] router: "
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
                print(f"[MEMORY] router passing ROLLING MEMORY to context. Summary: '{state.get('rolling_summary')[:120]}...' + recent {len(context_msgs)-1} messages verbatim.")
            else:
                print(f"[MEMORY] router passing LATEST/FULL raw memory to context ({len(context_msgs)} messages verbatim).")
            result = await chain.ainvoke({"messages": context_msgs})
            intent = result.intent
            should_track_application = result.should_track_application
            is_link_share = result.is_link_share
            print(f"[DEBUG] is_link_share={is_link_share}, intent={intent}")
            print(f"[DEBUG] Router LLM classification successful. Intent: {intent}, should_track={should_track_application}")
        except Exception as e:
            print(f"[ERROR] Router classification failed, falling back to rule-based: {e}")
            text = user_text.lower()
            if "excel" in text or "spreadsheet" in text or "xlsx" in text:
                intent = "EXPORT_EXCEL"
            elif "show" in text and "application" in text:
                intent = "SHOW_APPLICATIONS"
            elif "update" in text and ("application" in text or "status" in text):
                intent = "UPDATE_APPLICATION"
            elif "cover letter" in text or "application letter" in text:
                intent = "DRAFT_COVER_LETTER"
            elif "email" in text or "gmail" in text:
                intent = "COMPOSE_EMAIL"
            elif (
                "linkedin" in text
                or "interview" in text
                or "salary" in text
                or "ctc" in text
                or "career" in text
                or "promotion" in text
                or "portfolio" in text
                or "github" in text
                or "personal brand" in text
                or "should i apply" in text
                or "skill gap" in text
                or "job search strategy" in text
                or "suit" in text
                or "fit" in text
                or "match" in text
            ):
                intent = "CAREER_ADVICE"
            elif "job description" in text or "tailor" in text or "resume" in text or "jd" in text:
                if "did u get" in text or "did you get" in text or "what do you think" in text or "what do u think" in text:
                    intent = "GENERIC_CHAT"
                else:
                    intent = "TAILOR_RESUME"
            
            should_track_application = (intent == "UPDATE_APPLICATION") or any(
                verb in text for verb in ["apply", "applied", "interview", "offer", "rejected", "rejection", "heard back"]
            )

            # Fallback link share check
            match = URL_PATTERN.search(user_text)
            if match:
                url_str = match.group(0)
                is_link_share = (len(user_text) - len(url_str)) < 120
                print(f"[DEBUG] Fallback is_link_share={is_link_share} (url_len={len(url_str)}, text_len={len(user_text)})")

    # 2. Content-Aware URL Routing check (must run BEFORE lazy-loading early returns)
    if state.get("scraped_content") is None and URL_PATTERN.search(user_text):
        if is_link_share:
            print(f"[DEBUG] URL check: link share detected. Routing to SCRAPE with original_intent={intent}")
            return {
                "intent": "SCRAPE",
                "original_intent": intent,
                "check_app_tracker": should_track_application,
                "base_resume": None,
                "user_profile": state.get("user_profile"),
                "applications": applications,
            }

    # 3. Pasted Resume Heuristic check (must run before lazy-loading early returns)
    base_resume = None
    if pool is not None and check_is_resume_heuristic(user_text):
        has_resume = False
        try:
            row = await pool.fetchrow("SELECT 1 FROM public.user_resumes WHERE user_id = $1", crud._uid(user_id))
            has_resume = row is not None
        except Exception:
            pass
        if not has_resume:
            print(f"[DEBUG] User text passed resume heuristic. Parsing and saving...")
            new_resume = await parse_and_save_pasted_resume(pool, user_id, user_text)
            if new_resume:
                base_resume = new_resume

    # 4. Lazy Loading / User Profile check logic
    user_profile = None

    if intent in ("GENERIC_CHAT", "CAREER_ADVICE"):
        # Load lightweight user profile ONLY to save tokens
        if pool is not None:
            try:
                row = await pool.fetchrow(
                    "SELECT original_filename, profile_summary FROM public.user_resumes WHERE user_id = $1",
                    crud._uid(user_id)
                )
                if row:
                    profile_summary = row["profile_summary"]
                    if profile_summary:
                        if isinstance(profile_summary, str):
                            try:
                                user_profile = json.loads(profile_summary)
                            except Exception:
                                user_profile = None
                        else:
                            user_profile = profile_summary

                    # If profile summary is missing but a resume exists, we route to USER_PROFILE to generate it first
                    if not user_profile and not base_resume:
                        print("[DEBUG] Resume exists but profile_summary is missing. Routing to USER_PROFILE to generate.")
                        # Load full resume temporarily so the profiler node has context
                        row_full = await pool.fetchrow(
                            "SELECT original_filename, parsed_data, uploaded_at FROM public.user_resumes WHERE user_id = $1",
                            crud._uid(user_id)
                        )
                        if row_full:
                            parsed_data = row_full["parsed_data"] or {}
                            if isinstance(parsed_data, str):
                                try:
                                    parsed_data = json.loads(parsed_data)
                                except Exception:
                                    parsed_data = {}
                            base_resume = {
                                "raw_text": parsed_data.get("raw_text") or "",
                                "structured": parsed_data,
                                "original_filename": row_full["original_filename"],
                                "uploaded_at": str(row_full["uploaded_at"]),
                            }
                        return {
                            "intent": "USER_PROFILE",
                            "check_app_tracker": should_track_application,
                            "original_intent": original_intent or intent,
                            "base_resume": base_resume,
                            "user_profile": None,
                            "applications": applications
                        }
            except Exception as e:
                print(f"[ERROR] Failed to query user profile: {e}")

        print(f"[DEBUG] Lazy Loaded user_profile summary. Base resume raw text status: {base_resume is not None}")
        return {
            "intent": intent,
            "check_app_tracker": should_track_application,
            "original_intent": None,
            "base_resume": base_resume,
            "user_profile": user_profile,
            "applications": applications
        }

    # For TAILOR_RESUME / COMPOSE_EMAIL / DRAFT_COVER_LETTER, load full raw base_resume context
    elif intent in ("TAILOR_RESUME", "COMPOSE_EMAIL", "DRAFT_COVER_LETTER"):
        if pool is not None:
            row = await pool.fetchrow(
                "SELECT original_filename, parsed_data, uploaded_at FROM public.user_resumes WHERE user_id = $1",
                crud._uid(user_id)
            )
            if row:
                parsed_data = row["parsed_data"] or {}
                if isinstance(parsed_data, str):
                    try:
                        parsed_data = json.loads(parsed_data)
                    except Exception:
                        parsed_data = {}
                
                # Format raw_text nicely for prompt
                if parsed_data.get("raw_text"):
                    raw_text = parsed_data["raw_text"]
                else:
                    raw_text_parts = []
                    if parsed_data.get("name"):
                        raw_text_parts.append(f"Name: {parsed_data['name']}")
                    if parsed_data.get("contact"):
                        raw_text_parts.append(f"Contact: {parsed_data['contact']}")
                    if parsed_data.get("summary"):
                        raw_text_parts.append(f"Summary: {parsed_data['summary']}")
                    if parsed_data.get("skills"):
                        skills = parsed_data["skills"]
                        if isinstance(skills, list):
                            raw_text_parts.append(f"Skills: {', '.join(skills)}")
                        else:
                            raw_text_parts.append(f"Skills: {skills}")
                    if parsed_data.get("experience"):
                        raw_text_parts.append("Experience:")
                        exps = parsed_data["experience"]
                        if isinstance(exps, list):
                            for exp in exps:
                                raw_text_parts.append(f"- {exp}")
                        else:
                            raw_text_parts.append(f"- {exps}")
                    if parsed_data.get("education"):
                        raw_text_parts.append("Education:")
                        edus = parsed_data["education"]
                        if isinstance(edus, list):
                            for edu in edus:
                                raw_text_parts.append(f"- {edu}")
                        else:
                            raw_text_parts.append(f"- {edus}")
                    raw_text = "\n".join(raw_text_parts)

                base_resume = {
                    "raw_text": raw_text,
                    "structured": parsed_data,
                    "original_filename": row["original_filename"],
                    "uploaded_at": str(row["uploaded_at"]),
                }
            else:
                # Fallback to public.resumes table
                row_fb = await pool.fetchrow(
                    "SELECT original_filename, raw_text, structured_json, uploaded_at FROM public.resumes WHERE user_id = $1 ORDER BY uploaded_at ASC LIMIT 1",
                    crud._uid(user_id)
                )
                if row_fb:
                    structured_json = row_fb["structured_json"] or {}
                    if isinstance(structured_json, str):
                        try:
                            structured_json = json.loads(structured_json)
                        except Exception:
                            structured_json = {}
                    base_resume = {
                        "raw_text": row_fb["raw_text"],
                        "structured": structured_json,
                        "original_filename": row_fb["original_filename"],
                        "uploaded_at": str(row_fb["uploaded_at"]),
                    }




    # A pasted or uploaded JD (flagged by the "[Job Description]" chip marker InputBar.tsx
    # always uses for both) needs to go through jd_analyzer to populate active_jd before
    # COMPOSE_EMAIL/DRAFT_COVER_LETTER can use it properly. Without this, email_composer
    # silently falls back to "the company"/"role" placeholder text in its confirmation
    # message (the actual email body happens to read the raw pasted text too and can mask
    # this, but the confirmation bubble has no such fallback), and cover_letter_generator
    # asks the user to repeat the role/company instead of using what they just pasted.
    # The marker's presence is an unambiguous "fresh JD, please (re-)extract" signal, so
    # this always redirects when present, even if an older active_jd is already set.
    if intent in ("COMPOSE_EMAIL", "DRAFT_COVER_LETTER") and "[Job Description]" in user_text:
        print(f"[DEBUG] Pasted/uploaded JD marker detected for {intent}. Routing to jd_analyzer first.")
        return {
            "intent": "TAILOR_RESUME",
            "check_app_tracker": should_track_application,
            "original_intent": intent,
            "base_resume": base_resume,
            "user_profile": state.get("user_profile"),
            "applications": applications,
        }

    if base_resume and base_resume.get("raw_text"):
        preview = base_resume.get("raw_text")[:200]
        preview_clean = preview.encode("ascii", errors="ignore").decode("ascii")
        print(f"[DEBUG] base_resume raw_text preview: {preview_clean}...")

    print(f"[DEBUG] Router returning intent: {intent}")
    return {
        "intent": intent,
        "check_app_tracker": should_track_application,
        "original_intent": None,
        "base_resume": base_resume,
        "user_profile": state.get("user_profile"),
        "applications": applications
    }


def route_by_intent(state: AgentState) -> str:
    intent = state.get("intent") or "GENERIC_CHAT"
    return intent if intent in INTENTS else "GENERIC_CHAT"
