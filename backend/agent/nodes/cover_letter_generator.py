import logging
import json
from uuid import uuid4
from datetime import datetime, timezone
from pydantic import BaseModel, Field
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from config import get_llm_main, get_llm_mini
from db import crud
from storage import upload_private_file
from agent.tools.pdf_tool import generate_cover_letter_pdf_bytes

logger = logging.getLogger(__name__)


class ConfirmationResponse(BaseModel):
    is_affirmative: bool = Field(description="True if the user is confirming they want to proceed with the cover letter for the active job. False if they decline, ask for a different job, or change the topic entirely.")


def _latest_user_text(state: AgentState) -> str:
    for message in reversed(state.get("messages", [])):
        if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
            return str(getattr(message, "content", ""))
    return ""


async def run(state: AgentState, config: RunnableConfig = None) -> dict:
    print("[DEBUG] cover_letter_generator run started.")
    
    user_text = _latest_user_text(state)
    is_pdf_request = any(k in user_text.lower() for k in ["pdf", "download", "docx", "file", "export"])
    active_cover_letter = state.get("active_cover_letter")

    # 1. PDF Export / Download Card Path
    if is_pdf_request and active_cover_letter:
        print("[DEBUG] cover_letter_generator: PDF export request detected.")
        pool = config.get("configurable", {}).get("pool", None) if config else None
        user_id = config.get("configurable", {}).get("user_id", None) if config else None
        session_id = config.get("configurable", {}).get("session_id", None) if config else None
        
        candidate_name = "Candidate"
        base_resume = state.get("base_resume")
        if base_resume and isinstance(base_resume, dict):
            structured = base_resume.get("structured") or {}
            candidate_name = structured.get("name") or "Candidate"
            
        pdf_filename = "Cover_Letter.pdf"
        pdf_path = f"{user_id}/{session_id}/{uuid4()}-{pdf_filename}"
        
        if pool is None:
            logger.warning("cover_letter_generator: running without DB pool (Studio/test mode)")
            return {
                "pending_download": {
                    "file_id": "studio-mock-cover-letter-id",
                    "file_type": "pdf",
                    "label": pdf_filename
                },
                "awaiting_cover_letter_confirmation": False,
                "original_intent": None,
            }
            
        try:
            pdf_bytes = generate_cover_letter_pdf_bytes(candidate_name, active_cover_letter)
            await upload_private_file("generated", pdf_path, pdf_bytes, "application/pdf")
            file_row = await crud.insert_generated_file(
                pool=pool,
                user_id=user_id,
                session_id=session_id,
                file_type="pdf",
                storage_path=pdf_path,
                filename=pdf_filename,
                company=None
            )
            print(f"[DEBUG] Cover letter PDF generated and registered: id={file_row['id']}")
            return {
                "pending_download": {
                    "file_id": str(file_row["id"]),
                    "file_type": "pdf",
                    "label": pdf_filename
                },
                "awaiting_cover_letter_confirmation": False,
                "original_intent": None,
                "messages": [AIMessage(content="I've generated your cover letter PDF. Click the download button below to access it:")]
            }
        except Exception as e:
            print(f"[ERROR] Cover letter PDF generation failed: {e}")
            return {
                "awaiting_cover_letter_confirmation": False,
                "original_intent": None,
                "messages": [AIMessage(content="I ran into an issue generating the PDF. Please try again.")]
            }

    # 2. Clarification / Confirmation Logic
    active_jd = state.get("active_jd") or {}
    role = active_jd.get("role")
    company = active_jd.get("company")
    
    if not role or not company:
        print("[DEBUG] cover_letter_generator: No active JD details available.")
        return {
            "awaiting_cover_letter_confirmation": False,
            "original_intent": None,
            "messages": [AIMessage(content="To write a tailored cover letter, I need to know what role and company you are applying to. Could you share the job details or paste the job description?")]
        }

    if state.get("awaiting_cover_letter_confirmation"):
        print("[DEBUG] cover_letter_generator: Awaiting confirmation. Classifying reply...")
        is_affirmative = False
        try:
            llm = get_llm_mini(streaming=False)
            structured_llm = llm.with_structured_output(ConfirmationResponse)
            prompt = ChatPromptTemplate.from_messages([
                ("system", "You are an assistant determining if the user is confirming a previous offer to write a cover letter.\n"
                           "The assistant asked if they wanted to write a cover letter for the active job.\n"
                           "Analyze the user's latest response. Set is_affirmative to True if they say yes, confirm, or want to proceed.\n"
                           "Set is_affirmative to False if they say no, decline, change the topic, ask for something else, or specify a different job."),
                ("user", "{text}")
            ])
            chain = prompt | structured_llm
            res = await chain.ainvoke({"text": user_text})
            is_affirmative = res.is_affirmative
            print(f"[DEBUG] Confirmation classifier result: is_affirmative={is_affirmative}")
        except Exception as e:
            print(f"[ERROR] Confirmation classification failed, falling back to keywords: {e}")
            is_affirmative = any(word in user_text.lower() for word in ["yes", "yep", "sure", "ok", "y", "do it", "please", "proceed"])

        if not is_affirmative:
            print("[DEBUG] cover_letter_generator: User declined or switched topic. Escaping...")
            return {
                "awaiting_cover_letter_confirmation": False,
                "original_intent": None,
                "messages": [AIMessage(content="No problem! What would you like to do instead?")]
            }
    else:
        print("[DEBUG] cover_letter_generator: Setting confirmation check.")
        return {
            "awaiting_cover_letter_confirmation": True,
            "original_intent": None,
            "messages": [AIMessage(content=f"I see we recently tailored your resume for the **{role}** role at **{company}**. Would you like this cover letter drafted for that position, or is it for a different job?")]
        }

    # 3. Generation Path (using get_llm gpt-4o)
    print("[DEBUG] cover_letter_generator: Drafting custom cover letter...")
    base_resume = state.get("base_resume")
    if isinstance(base_resume, str):
        try:
            base_resume = json.loads(base_resume)
        except Exception:
            base_resume = {"raw_text": base_resume}
    resume_text = base_resume.get("raw_text") if base_resume else "No resume uploaded."

    preferences = config.get("configurable", {}).get("preferences") or []
    pref_block = ""
    if preferences:
        bullet_list = "\n".join(f"- {pref}" for pref in preferences)
        pref_block = f"Active User Preferences to follow:\n{bullet_list}\n\n"

    system_instructions = (
        "You are a professional career strategist and executive copywriter.\n"
        "Your task is to write a highly tailored, compelling, and persuasive cover letter for a candidate applying to a target job.\n"
        "Use the provided candidate background, technical skills, job description context, and user preferences to draft the letter.\n"
        "Follow these rules:\n"
        "1. Adopt a professional, confident, yet humble tone. Do not use overly generic corporate jargon.\n"
        "2. Align the candidate's achievements directly with the target job's core challenges and requirements.\n"
        "3. Format the cover letter as a standard business letter (Date, Candidate contact fields, Company contact fields, Salutation, Body paragraphs, Sign-off).\n"
        "4. Put square brackets around any fields that need manual replacement (e.g. '[Your Name]', '[Phone Number]').\n"
        "5. Keep the letter concise and under 350 words."
    )
    if pref_block:
        system_instructions = f"{pref_block}\n\n{system_instructions}"

    jd_text = f"Company: {company}\nRole: {role}\nDescription: {active_jd.get('description', '')}"

    prompt = ChatPromptTemplate.from_messages([
        ("system", system_instructions),
        ("user", "Candidate Resume Background:\n{resume_text}\n\nJob Details:\n{jd_text}")
    ])

    try:
        llm = get_llm_main(streaming=True)
        response = await (prompt | llm).ainvoke({
            "resume_text": resume_text,
            "jd_text": jd_text
        })
        cover_letter_text = response.content.strip()
        print("[DEBUG] cover_letter_generator: Cover letter drafted successfully.")
        return {
            "active_cover_letter": cover_letter_text,
            "awaiting_cover_letter_confirmation": False,
            "original_intent": None,
            "messages": [AIMessage(content=cover_letter_text)]
        }
    except Exception as e:
        print(f"[ERROR] Cover letter drafting failed: {e}")
        return {
            "awaiting_cover_letter_confirmation": False,
            "original_intent": None,
            "messages": [AIMessage(content="I ran into an issue drafting the cover letter. Please try again.")]
        }
