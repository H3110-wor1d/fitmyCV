import re
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from deps import get_current_user
from db import crud
from parsers.resume_parser import extract_resume_text, structure_resume_stub
from parsers.security import validate_file, check_prompt_injection
from storage import create_signed_url, upload_private_file

router = APIRouter(tags=["files"])


def _safe_filename(filename: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", filename).strip("-")
    return cleaned or "upload"


@router.post("/upload/resume")
async def upload_resume(
    request: Request,
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    user_id: str = Depends(get_current_user),
):
    print(f"[DEBUG] upload_resume started: filename={file.filename}, content_type={file.content_type}, user_id={user_id}, session_id={session_id}")
    try:
        content = await file.read()
        print(f"[DEBUG] read file content: size={len(content)} bytes")
        
        original_filename = file.filename or "resume"
        try:
            validate_file(original_filename, content)
            raw_text = extract_resume_text(original_filename, content)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_RESUME_FILE", "message": str(exc)},
            ) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_RESUME_FILE", "message": "The document could not be read."},
            ) from exc

        print(f"[DEBUG] extracted raw text: length={len(raw_text)}")

        if check_prompt_injection(raw_text):
            raise HTTPException(
                status_code=400,
                detail={"code": "PROMPT_INJECTION_DETECTED", "message": "Potential prompt injection detected in the document."}
            )

        if not raw_text.strip():
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_RESUME_FILE", "message": "No readable text was found in the document."},
            )

        from routers.user import classify_document_llm, delete_private_file
        import json
        classification = await classify_document_llm(raw_text)
        kind = classification.get("kind", "other")
        print(f"[DEBUG] classified upload as kind={kind}")

        # A JD upload is never persisted anywhere — it's only extracted and handed back
        # to the frontend, which flattens it into the outgoing chat message exactly like
        # a pasted-JD chip. jd_analyzer then picks it up from the message text the same
        # way it already handles a paste, so no new storage or lookup path is needed.
        if kind == "other":
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "UNSUPPORTED_DOCUMENT",
                    "message": "Only resumes and job descriptions can be uploaded."
                }
            )

        # Only touch public.sessions if a session already exists. Uploading a file (via
        # the silent-stage-then-Send flow) shouldn't itself create a session row — that
        # would leave an empty, message-less session sitting in the sidebar if the user
        # never actually sends anything. A session is only created lazily, by the first
        # real chat message, in /chat/stream's own ensure_session call.
        session = None
        if session_id:
            session = await crud.ensure_session(request.app.state.pool, user_id, session_id)
            print(f"[DEBUG] session verified: session_id={session['id']}")
        else:
            print(f"[DEBUG] No active session yet — uploading without creating one.")
        resolved_session_id = str(session["id"]) if session else None
        filename = _safe_filename(original_filename)

        if kind == "jd":
            print(f"[DEBUG] JD upload classified, returning extracted text without persisting.")
            return {
                "kind": "jd",
                "session_id": resolved_session_id,
                "filename": filename,
                "raw_text": raw_text,
            }

        structured = classification
        if not structured.get("kind"):
            structured["kind"] = "resume"
        structured["raw_text"] = raw_text

        storage_folder = resolved_session_id or "unfiled"
        storage_path = f"{user_id}/{storage_folder}/{uuid4()}-{filename}"
        print(f"[DEBUG] generated storage path: {storage_path}")

        print(f"[DEBUG] uploading to Supabase storage bucket 'resumes'...")
        await upload_private_file("resumes", storage_path, content, file.content_type)
        print(f"[DEBUG] upload to Supabase storage complete.")

        # Check and delete old resume from storage
        old_row = await request.app.state.pool.fetchrow(
            "SELECT storage_path FROM public.user_resumes WHERE user_id = $1",
            crud._uid(user_id)
        )
        if old_row:
            await delete_private_file("resumes", old_row["storage_path"])

        # Upsert into public.user_resumes
        await request.app.state.pool.execute(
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
            filename,
            json.dumps(structured)
        )

        print(f"[DEBUG] inserting resume metadata into SQLite/Supabase DB...")
        resume = await crud.insert_resume(
            request.app.state.pool,
            user_id,
            resolved_session_id,
            filename,
            storage_path,
            raw_text,
            structured,
        )
        print(f"[DEBUG] resume inserted successfully: {resume}")

        return {"kind": "resume", "resume": resume, "session_id": resolved_session_id, "filename": filename}
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        print(f"[ERROR] Exception in upload_resume: {str(e)}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")



@router.get("/files/{file_id}/signed-url")
async def signed_download_url(file_id: str, request: Request, user_id: str = Depends(get_current_user)):
    file_row = await crud.get_generated_file(request.app.state.pool, user_id, file_id)
    if not file_row:
        raise HTTPException(status_code=404, detail="File not found.")
    url = await create_signed_url(
        bucket=file_row["storage_bucket"], 
        path=file_row["storage_path"], 
        download_filename=file_row["filename"]
    )
    if not url:
        raise HTTPException(status_code=500, detail="Could not create signed URL.")
    return {"url": url, "filename": file_row["filename"], "file_type": file_row["file_type"]}
