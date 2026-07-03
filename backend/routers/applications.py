from fastapi import APIRouter, Depends, Request

from deps import get_current_user
from db import crud

router = APIRouter(prefix="/applications", tags=["applications"])


@router.get("")
async def applications(
    request: Request,
    session_id: str | None = None,
    user_id: str = Depends(get_current_user),
):
    return {"applications": await crud.list_applications(request.app.state.pool, user_id, session_id)}
