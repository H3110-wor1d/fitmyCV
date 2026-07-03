from datetime import datetime
import json
import logging
import re
import time
from uuid import UUID
import anyio

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from deps import get_current_user
from config import get_llm_mini, get_llm_main
from db import crud
from parsers.resume_parser import extract_resume_text
from storage import create_signed_url, upload_private_file, get_supabase_client
from langchain_core.messages import SystemMessage, HumanMessage

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/user", tags=["user"])


class UpdateTitleRequest(BaseModel):
    title: str = Field(..., max_length=80)


async def delete_private_file(bucket: str, path: str) -> None:
    def _delete() -> None:
        try:
            get_supabase_client().storage.from_(bucket).remove([path])
        except Exception as e:
            logger.error(f"Failed to delete file {path} from storage: {e}")
    await anyio.to_thread.run_sync(_delete)


async def parse_resume_llm(raw_text: str) -> dict:
    llm = get_llm_mini(streaming=False)
    system_prompt = """Read this document and return a JSON object.

If this is NOT a resume, return only: {"is_resume": false}

If it IS a resume, return:
{
  "is_resume": true,
  "name": "full name from the resume header",
  "title": "job title or headline if present",
  "skills": ["list of skills, max 10"],
  "experience_count": number of jobs listed,
  "education_count": number of education entries
}

Do not extract bullets, project descriptions, or any body content. Return raw JSON only. No markdown."""
    
    try:
        response = await llm.ainvoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=raw_text)
        ])
        
        content = response.content.strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\n|```$", "", content, flags=re.MULTILINE).strip()
            
        result = json.loads(content)
        # Ensure fallback keys are present if parsed as resume
        if result.get("is_resume", True):
            return {
                "is_resume": True,
                "name": result.get("name") or "",
                "title": result.get("title") or "",
                "skills": result.get("skills") or [],
                "experience_count": result.get("experience_count") or 0,
                "education_count": result.get("education_count") or 0
            }
        return {"is_resume": False}
    except Exception as e:
        logger.error(f"Failed to parse LLM structured resume response: {e}")
        # Default fallback stub if it throws or is invalid JSON
        return {
            "is_resume": True,
            "name": "",
            "title": "",
            "skills": [],
            "experience_count": 0,
            "education_count": 0
        }


async def classify_document_llm(raw_text: str) -> dict:
    """
    Used only by the chat paperclip upload path (files.py), which accepts BOTH resumes
    and job descriptions. Deliberately separate from parse_resume_llm above (which stays
    resume-only) so the Settings resume upload and the pasted-resume heuristic in
    router.py keep their existing resume-only behavior unaffected.
    """
    llm = get_llm_mini(streaming=False)
    system_prompt = """Read this document and classify it, then return a JSON object.

Determine what KIND of document this is:
- "resume": a candidate's resume/CV — describes ONE person's work experience, education, and skills.
- "jd": a job description / job posting — describes an open ROLE a company is hiring for (responsibilities, requirements, qualifications).
- "other": neither of the above.

If kind is "resume", return:
{"kind": "resume", "name": "full name from the resume header", "title": "job title or headline if present", "skills": ["list of skills, max 10"], "experience_count": number of jobs listed, "education_count": number of education entries}

If kind is "jd", return only: {"kind": "jd"}

If kind is "other", return only: {"kind": "other"}

Do not extract bullets, project descriptions, or any body content beyond what's requested above. Return raw JSON only. No markdown."""

    try:
        response = await llm.ainvoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=raw_text)
        ])

        content = response.content.strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\n|```$", "", content, flags=re.MULTILINE).strip()

        result = json.loads(content)
        kind = result.get("kind")
        if kind == "resume":
            return {
                "kind": "resume",
                "name": result.get("name") or "",
                "title": result.get("title") or "",
                "skills": result.get("skills") or [],
                "experience_count": result.get("experience_count") or 0,
                "education_count": result.get("education_count") or 0,
            }
        if kind == "jd":
            return {"kind": "jd"}
        return {"kind": "other"}
    except Exception as e:
        logger.error(f"Failed to classify uploaded document: {e}")
        # Fail open as a resume (matches parse_resume_llm's prior error-fallback behavior)
        # rather than silently accepting or blocking an unclassifiable document.
        return {
            "kind": "resume",
            "name": "",
            "title": "",
            "skills": [],
            "experience_count": 0,
            "education_count": 0,
        }


@router.post("/resume")
async def upload_user_resume(
    request: Request,
    file: UploadFile = File(...),
    user_id: str = Depends(get_current_user)
):
    pool = request.app.state.pool
    
    filename = file.filename or "resume"
    ext = filename.split(".")[-1].lower()
    if ext not in ("pdf", "docx"):
        raise HTTPException(status_code=400, detail="Only .pdf and .docx files are allowed.")
        
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size exceeds 5MB limit.")
        
    try:
        raw_text = extract_resume_text(filename, content)
        structured_json = await parse_resume_llm(raw_text)
        
        if not structured_json.get("is_resume", True):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "NOT_A_RESUME",
                    "message": "The uploaded file doesn't look like a resume. Please upload a CV or resume document."
                }
            )
            
        structured_json["raw_text"] = raw_text
        safe_filename = re.sub(r"[^A-Za-z0-9._-]+", "-", filename).strip("-")
        
        timestamp = int(time.time())
        storage_path = f"{user_id}/resume_{timestamp}.{ext}"
        
        # Check and delete old resume from storage
        old_row = await pool.fetchrow(
            "SELECT storage_path FROM public.user_resumes WHERE user_id = $1",
            crud._uid(user_id)
        )
        if old_row:
            await delete_private_file("resumes", old_row["storage_path"])
            
        await upload_private_file("resumes", storage_path, content, file.content_type)
        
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
            safe_filename,
            json.dumps(structured_json)
        )
        
        preview = {
            "name": structured_json.get("name", ""),
            "skills": structured_json.get("skills", [])[:8],
            "experience_count": structured_json.get("experience_count", 0),
            "education_count": structured_json.get("education_count", 0)
        }
        
        return {
            "filename": safe_filename,
            "uploaded_at": datetime.now().isoformat(),
            "parsed_preview": preview
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error uploading user resume: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/resume")
async def get_user_resume_meta(request: Request, user_id: str = Depends(get_current_user)):
    pool = request.app.state.pool
    row = await pool.fetchrow(
        """
        SELECT original_filename, uploaded_at, parsed_data
        FROM public.user_resumes
        WHERE user_id = $1
        """,
        crud._uid(user_id)
    )
    if not row:
        raise HTTPException(status_code=404, detail="No resume uploaded yet.")
        
    parsed_json = row["parsed_data"] or {}
    if isinstance(parsed_json, str):
        try:
            parsed_json = json.loads(parsed_json)
        except Exception:
            parsed_json = {}
            
    preview = {
        "name": parsed_json.get("name", ""),
        "skills": parsed_json.get("skills", [])[:8],
        "experience_count": len(parsed_json.get("experience", [])),
        "education_count": len(parsed_json.get("education", []))
    }
    
    return {
        "filename": row["original_filename"],
        "uploaded_at": row["uploaded_at"].isoformat(),
        "parsed_preview": preview
    }


@router.get("/resume/download")
async def download_user_resume(request: Request, user_id: str = Depends(get_current_user)):
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "SELECT storage_path, original_filename FROM public.user_resumes WHERE user_id = $1",
        crud._uid(user_id)
    )
    if not row:
        raise HTTPException(status_code=404, detail="No resume uploaded yet.")
        
    url = await create_signed_url("resumes", row["storage_path"], expires_in=3600, download_filename=row["original_filename"])
    if not url:
        raise HTTPException(status_code=500, detail="Could not create download URL.")
        
    return {"signed_url": url, "filename": row["original_filename"]}


def _parse_prefs(raw) -> list[str]:
    """
    asyncpg does not auto-decode jsonb columns -- they come back as raw JSON
    strings unless a type codec is registered on the pool (this one isn't).
    Every other jsonb-reading call site in this codebase already defends against
    this; these preferences endpoints were the one place that didn't, which is
    exactly what caused preferences.map() to throw on the frontend (a string has
    no .map()), crashing the whole app with no error boundary to catch it.
    """
    if not raw:
        return []
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    if isinstance(raw, list):
        return raw
    return []


@router.get("/preferences")
async def get_user_preferences_endpoint(request: Request, user_id: str = Depends(get_current_user)):
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "SELECT preferences FROM public.user_preferences WHERE user_id = $1",
        crud._uid(user_id)
    )
    return {"preferences": _parse_prefs(row["preferences"]) if row else []}


@router.delete("/preferences/{index}")
async def delete_user_preference_endpoint(index: int, request: Request, user_id: str = Depends(get_current_user)):
    pool = request.app.state.pool
    row = await pool.fetchrow(
        "SELECT preferences FROM public.user_preferences WHERE user_id = $1",
        crud._uid(user_id)
    )
    if not row:
        raise HTTPException(status_code=404, detail="Preferences not found.")

    prefs = _parse_prefs(row["preferences"])
    if index < 0 or index >= len(prefs):
        raise HTTPException(status_code=400, detail="Invalid index.")
    
    prefs.pop(index)
    await pool.execute(
        "UPDATE public.user_preferences SET preferences = $1::jsonb, updated_at = now() WHERE user_id = $2",
        json.dumps(prefs),
        crud._uid(user_id)
    )
    return {"preferences": prefs}


@router.delete("/preferences")
async def clear_user_preferences_endpoint(request: Request, user_id: str = Depends(get_current_user)):
    pool = request.app.state.pool
    await pool.execute(
        "UPDATE public.user_preferences SET preferences = '[]'::jsonb, updated_at = now() WHERE user_id = $1",
        crud._uid(user_id)
    )
    return {"success": True}
