import os
import sys
import asyncio

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agent.graph import init_graph
from config import get_settings
from db.database import create_asyncpg_pool, create_checkpoint_pool
from routers import applications, chat, files, sessions, user


def apply_langsmith_env() -> None:
    settings = get_settings()
    os.environ.setdefault("LANGSMITH_TRACING", settings.langsmith_tracing)
    os.environ.setdefault("LANGCHAIN_TRACING_V2", settings.langsmith_tracing)
    os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)
    if settings.langsmith_api_key:
        os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key)


app = FastAPI(title="fitmyCV Core -- reference LangGraph resume-tailoring pipeline")
settings = get_settings()
apply_langsmith_env()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup() -> None:
    app.state.pool = await create_asyncpg_pool()
    app.state.checkpoint_pool = await create_checkpoint_pool()
    app.state.graph = await init_graph(app.state.checkpoint_pool)


@app.on_event("shutdown")
async def shutdown() -> None:
    await app.state.pool.close()
    await app.state.checkpoint_pool.close()


@app.get("/health")
async def health():
    return {"ok": True}


app.include_router(chat.router)
app.include_router(files.router)
app.include_router(sessions.router)
app.include_router(applications.router)
app.include_router(user.router)
