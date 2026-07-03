from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from deps import get_current_user
from db import crud

router = APIRouter(prefix="/sessions", tags=["sessions"])


class RenameSessionRequest(BaseModel):
    title: str = Field(..., max_length=80)


@router.get("")
async def sessions(request: Request, user_id: str = Depends(get_current_user)):
    return {"sessions": await crud.list_sessions(request.app.state.pool, user_id)}


@router.post("")
async def create_session(request: Request, user_id: str = Depends(get_current_user)):
    return {"session": await crud.create_session(request.app.state.pool, user_id)}


@router.get("/{session_id}/history")
async def history(session_id: str, request: Request, user_id: str = Depends(get_current_user)):
    session = await crud.ensure_session(request.app.state.pool, user_id, session_id)
    return {"session": session, "messages": await crud.get_chat_history(request.app.state.pool, user_id, session_id)}


@router.delete("/{session_id}")
async def delete_session(session_id: str, request: Request, user_id: str = Depends(get_current_user)):
    deleted = await crud.delete_session(request.app.state.pool, user_id, session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found.")
    return {"deleted": True}


@router.patch("/{session_id}/title")
async def rename_session(
    session_id: str,
    body: RenameSessionRequest,
    request: Request,
    user_id: str = Depends(get_current_user),
):
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Title cannot be empty.")
    if len(title) > 80:
        raise HTTPException(status_code=400, detail="Title must be 80 characters or less.")

    updated = await crud.update_session_title(request.app.state.pool, user_id, session_id, title)
    if not updated:
        raise HTTPException(status_code=404, detail="Session not found or not owned by user.")
    return {"updated": True, "title": title}

