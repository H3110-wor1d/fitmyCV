from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import asyncpg


def _uid(user_id: str) -> UUID:
    return UUID(user_id)


async def create_session(pool: asyncpg.Pool, user_id: str, title: str = "New chat") -> dict[str, Any]:
    row = await pool.fetchrow(
        """
        insert into public.sessions (user_id, title)
        values ($1, $2)
        returning id, user_id, title, created_at, last_active
        """,
        _uid(user_id),
        title,
    )
    return dict(row)


async def ensure_session(pool: asyncpg.Pool, user_id: str, session_id: str | None) -> dict[str, Any]:
    if session_id:
        row = await pool.fetchrow(
            """
            select id, user_id, title, created_at, last_active
            from public.sessions
            where id = $1 and user_id = $2
            """,
            UUID(session_id),
            _uid(user_id),
        )
        if row:
            await pool.execute(
                "update public.sessions set last_active = now() where id = $1 and user_id = $2",
                UUID(session_id),
                _uid(user_id),
            )
            return dict(row)

    return await create_session(pool, user_id)


async def list_sessions(pool: asyncpg.Pool, user_id: str) -> list[dict[str, Any]]:
    rows = await pool.fetch(
        """
        select id, title, created_at, last_active
        from public.sessions
        where user_id = $1
        order by last_active desc
        """,
        _uid(user_id),
    )
    return [dict(row) for row in rows]


async def delete_session(pool: asyncpg.Pool, user_id: str, session_id: str) -> bool:
    row = await pool.fetchrow(
        """
        delete from public.sessions
        where id = $1 and user_id = $2
        returning id
        """,
        UUID(session_id),
        _uid(user_id),
    )
    return row is not None


async def update_session_title(pool: asyncpg.Pool, user_id: str, session_id: str, title: str) -> bool:
    row = await pool.fetchrow(
        """
        update public.sessions
        set title = $1, last_active = now()
        where id = $2 and user_id = $3
        returning id
        """,
        title,
        UUID(session_id),
        _uid(user_id),
    )
    return row is not None



async def insert_chat_message(
    pool: asyncpg.Pool,
    user_id: str,
    session_id: str,
    role: str,
    content: str,
    message_type: str = "text",
    payload: dict[str, Any] | None = None,
    intent: str | None = None,
) -> dict[str, Any]:
    row = await pool.fetchrow(
        """
        insert into public.chat_messages (user_id, session_id, role, content, message_type, payload, intent)
        values ($1, $2, $3, $4, $5, $6::jsonb, $7)
        returning id, role, content, message_type, payload, created_at
        """,
        _uid(user_id),
        UUID(session_id),
        role,
        content,
        message_type,
        json.dumps(payload or {}),
        intent,
    )
    return dict(row)


async def get_chat_history(pool: asyncpg.Pool, user_id: str, session_id: str) -> list[dict[str, Any]]:
    rows = await pool.fetch(
        """
        select id, role, content, message_type, payload, created_at
        from public.chat_messages
        where user_id = $1 and session_id = $2
        order by created_at asc
        """,
        _uid(user_id),
        UUID(session_id),
    )
    return [dict(row) for row in rows]


async def insert_resume(
    pool: asyncpg.Pool,
    user_id: str,
    session_id: str | None,
    original_filename: str,
    storage_path: str,
    raw_text: str,
    structured_json: dict[str, Any],
) -> dict[str, Any]:
    row = await pool.fetchrow(
        """
        insert into public.resumes (
          user_id, session_id, original_filename, storage_path, raw_text, structured_json
        )
        values ($1, $2, $3, $4, $5, $6::jsonb)
        returning id, original_filename, uploaded_at
        """,
        _uid(user_id),
        UUID(session_id) if session_id else None,
        original_filename,
        storage_path,
        raw_text,
        json.dumps(structured_json),
    )
    return dict(row)


async def get_latest_resume(pool: asyncpg.Pool, user_id: str) -> dict[str, Any] | None:
    row = await pool.fetchrow(
        """
        select id, original_filename, raw_text, structured_json, uploaded_at
        from public.resumes
        where user_id = $1
        order by uploaded_at desc
        limit 1
        """,
        _uid(user_id),
    )
    return dict(row) if row else None


def _serialize_application(row: Any) -> dict[str, Any]:
    """
    Convert an applications row into a fully JSON-safe dict (str id, str dates).
    Centralized here so every caller (router.py, app_tracker.py, app_retriever.py,
    excel_exporter.py) gets consistently-serialized data instead of each doing its
    own partial conversion -- the previous per-caller loops only stringified id and
    date_applied, leaving created_at/updated_at as raw datetime objects that crashed
    json.dumps() the moment an application row reached a chat_messages payload.
    """
    app_dict = dict(row)
    if app_dict.get("id") is not None:
        app_dict["id"] = str(app_dict["id"])
    for key in ("date_applied", "created_at", "updated_at"):
        if app_dict.get(key) is not None:
            app_dict[key] = str(app_dict[key])
    return app_dict


async def list_applications(pool: asyncpg.Pool, user_id: str, session_id: str | None = None) -> list[dict[str, Any]]:
    if session_id:
        rows = await pool.fetch(
            """
            select id, company, role, email, date_applied, status, notes, created_at, updated_at
            from public.applications
            where user_id = $1 and session_id = $2
            order by date_applied desc, created_at desc
            """,
            _uid(user_id),
            UUID(session_id),
        )
    else:
        rows = await pool.fetch(
            """
            select id, company, role, email, date_applied, status, notes, created_at, updated_at
            from public.applications
            where user_id = $1
            order by date_applied desc, created_at desc
            """,
            _uid(user_id),
        )
    return [_serialize_application(row) for row in rows]


async def insert_generated_file(
    pool: asyncpg.Pool,
    user_id: str,
    session_id: str | None,
    file_type: str,
    storage_path: str,
    filename: str,
    company: str | None = None,
) -> dict[str, Any]:
    row = await pool.fetchrow(
        """
        insert into public.generated_files (
          user_id, session_id, file_type, storage_path, filename, company
        )
        values ($1, $2, $3, $4, $5, $6)
        returning id, file_type, filename, company, created_at
        """,
        _uid(user_id),
        UUID(session_id) if session_id else None,
        file_type,
        storage_path,
        filename,
        company,
    )
    return dict(row)


async def get_generated_file(pool: asyncpg.Pool, user_id: str, file_id: str) -> dict[str, Any] | None:
    row = await pool.fetchrow(
        """
        select id, file_type, storage_bucket, storage_path, filename, company, created_at
        from public.generated_files
        where id = $1 and user_id = $2
        """,
        UUID(file_id),
        _uid(user_id),
    )
    return dict(row) if row else None


async def insert_application(
    pool: asyncpg.Pool,
    user_id: str,
    session_id: str | None,
    company: str,
    role: str,
    email: str | None = None,
    date_applied: str | None = None,
    status: str = "Applied",
    notes: str | None = None,
) -> dict[str, Any]:
    query = """
        insert into public.applications (user_id, session_id, company, role, email, date_applied, status, notes)
        values ($1, $2, $3, $4, $5, coalesce($6::date, current_date), $7, $8)
        returning id, company, role, email, date_applied, status, notes, created_at, updated_at
    """
    row = await pool.fetchrow(
        query,
        _uid(user_id),
        UUID(session_id) if session_id else None,
        company,
        role,
        email,
        date_applied,
        status,
        notes,
    )
    return dict(row)


async def update_application_status(
    pool: asyncpg.Pool,
    user_id: str,
    app_id: str,
    status: str,
    notes: str | None = None,
) -> dict[str, Any] | None:
    query = """
        update public.applications
        set status = $1, notes = coalesce($2, notes), updated_at = now()
        where id = $3 and user_id = $4
        returning id, company, role, email, date_applied, status, notes, created_at, updated_at
    """
    row = await pool.fetchrow(
        query,
        status,
        notes,
        UUID(app_id),
        _uid(user_id),
    )
    return dict(row) if row else None


async def update_application_by_company(
    pool: asyncpg.Pool,
    user_id: str,
    company: str,
    status: str,
    notes: str | None = None,
) -> dict[str, Any] | None:
    select_query = """
        select id from public.applications
        where user_id = $1 and lower(company) = lower($2)
        order by date_applied desc, created_at desc
        limit 1
    """
    row = await pool.fetchrow(select_query, _uid(user_id), company)
    if not row:
        return None
    app_id = row["id"]
    return await update_application_status(pool, user_id, str(app_id), status, notes)
