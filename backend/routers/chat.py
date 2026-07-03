import asyncio
import json
import re
from typing import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from deps import get_current_user
from db import crud

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, default=str)}\n\n"


def _tokenize(content: str) -> list[str]:
    return re.findall(r"\S+\s*", content)


async def generate_title_task(pool, user_id: str, session_id: str, first_user_message: str, assistant_message: str) -> str | None:
    try:
        from config import get_llm_mini
        
        llm = get_llm_mini(streaming=False)
        system_prompt = (
            "You are a helpful assistant. Summarize the following exchange between a human and an AI "
            "into a concise title of 3 to 5 words. Do not include quotes, prefixes, or any extra text. "
            "Keep it professional and descriptive."
        )
        user_prompt = f"Human: {first_user_message}\nAI: {assistant_message}"
        
        response = await llm.ainvoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt)
        ])
        title = response.content.strip().strip('"').strip("'")
        if len(title) > 80:
            title = title[:77] + "..."
            
        from db.crud import _uid
        updated = await crud.update_session_title(pool, user_id, session_id, title)
        if updated:
            return title
    except Exception as e:
        print(f"Error in generate_title_task: {e}")
    return None


async def extract_preferences_task(pool, user_id: str, session_id: str) -> None:
    try:
        from config import get_llm_main
        from db.crud import _uid
        
        # 1. Fetch entire chat history for this session
        history = await crud.get_chat_history(pool, user_id, session_id)
        
        # Format chat history for LLM
        formatted_history = []
        for msg in history:
            role = "Human" if msg["role"] == "user" else "AI"
            content = msg["content"]
            formatted_history.append(f"{role}: {content}")
        chat_transcript = "\n".join(formatted_history)
        
        # 2. Fetch existing preferences from database
        existing_row = await pool.fetchrow(
            "SELECT preferences FROM public.user_preferences WHERE user_id = $1",
            _uid(user_id)
        )
        
        existing_prefs = []
        if existing_row and existing_row["preferences"]:
            raw_prefs = existing_row["preferences"]
            if isinstance(raw_prefs, str):
                existing_prefs = json.loads(raw_prefs)
            elif isinstance(raw_prefs, list):
                existing_prefs = raw_prefs

        # 3. Call gpt-4o (llm_main) to extract and merge preferences
        llm = get_llm_main(streaming=False)
        system_prompt = (
            "You are a silent behavioural pattern extractor for FitMyCV.\n\n"
            "Analyse the conversation and extract durable preferences about "
            "HOW this user likes to interact, communicate, and receive help.\n\n"
            "YOU ARE LOOKING FOR:\n"
            "- Do they prefer short punchy answers or detailed ones?\n"
            "- Do they ask follow-up questions or want everything upfront?\n"
            "- Do they use casual or formal language?\n"
            "- Do they respond well to bullet points or flowing prose?\n"
            "- Do they want to be walked through things step by step?\n"
            "- Do they push back on suggestions or accept them?\n"
            "- Do they want honest blunt feedback or softer framing?\n"
            "- What career direction seems most important to them?\n"
            "- What type of roles or companies seem to genuinely interest them?\n\n"
            "STRICT RULES:\n"
            "- Do NOT extract job requirements from job descriptions\n"
            "- Do NOT extract skills the user wants to learn\n"
            "- Do NOT extract what companies are looking for\n"
            "- Only extract observable patterns about THIS USER's behaviour, "
            "communication style, and genuine interests\n"
            "- Each preference must be a SHORT plain English sentence "
            "describing the user, written in third person, max 12 words\n"
            "- If the conversation has no clear behavioural signals, "
            "return an empty list — do not fabricate preferences\n\n"
            "GOOD EXAMPLES:\n"
            "  Prefers short direct answers over long explanations\n"
            "  Likes to follow up with questions rather than ask everything upfront\n"
            "  Uses casual conversational language not formal\n"
            "  Interested in AI engineering and agentic systems\n"
            "  Prefers honest blunt feedback without excessive softening\n\n"
            "BAD EXAMPLES (never extract these):\n"
            "  Proficiency in Python and API integration (job requirement)\n"
            "  Experience with LangChain (skill not preference)\n"
            "  Remote or hybrid work (job preference not behavioural pattern)\n\n"
            "Existing preferences already captured:\n"
            "{existing_prefs}\n\n"
            "Return ONLY a JSON array of NEW preference strings not already "
            "in existing preferences. Return [] if nothing to extract.\n"
            "Raw JSON only. No markdown. No explanation."
        )

        REMOVE_IF_CONTAINS = [
            "years of experience", "proficiency in", "experience with",
            "knowledge of", "familiar with", "remote", "hybrid", "on-site",
            "degree in", "certified", "scalable", "production-ready",
            "architecture", "3-7 years", "7+ years",
        ]

        cleaned_existing = [
            p for p in existing_prefs 
            if not any(bad.lower() in p.lower() for bad in REMOVE_IF_CONTAINS)
        ]

        system_prompt_formatted = system_prompt.replace("{existing_prefs}", json.dumps(cleaned_existing))
        user_prompt = f"Chat Transcript:\n{chat_transcript}"
        
        response = await llm.ainvoke([
            SystemMessage(content=system_prompt_formatted),
            HumanMessage(content=user_prompt)
        ])
        
        content = response.content.strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\n", "", content)
            content = re.sub(r"\n```$", "", content)
            content = content.strip()
            
        new_prefs = json.loads(content)
        if isinstance(new_prefs, list):
            cleaned_new = [
                p for p in new_prefs
                if not any(bad.lower() in p.lower() for bad in REMOVE_IF_CONTAINS)
            ]
            merged = list(dict.fromkeys(cleaned_existing + cleaned_new))[:20]
            await pool.execute(
                """
                INSERT INTO public.user_preferences (user_id, preferences, updated_at)
                VALUES ($1, $2::jsonb, now())
                ON CONFLICT (user_id) DO UPDATE
                SET preferences = EXCLUDED.preferences, updated_at = now()
                """,
                _uid(user_id),
                json.dumps(merged)
            )
            print(f"Successfully updated preferences for user {user_id}: {merged}")
    except Exception as e:
        print(f"Error in extract_preferences_task: {e}")


async def event_stream(request: Request, user_id: str, body: ChatRequest) -> AsyncIterator[str]:
    pool = request.app.state.pool
    session = await crud.ensure_session(pool, user_id, body.session_id)
    session_id = str(session["id"])
    thread_id = f"{user_id}:{session_id}"

    await crud.insert_chat_message(pool, user_id, session_id, "user", body.message)
    yield _sse({"type": "session", "session_id": session_id})

    from parsers.security import check_prompt_injection
    import secrets

    INJECTION_REPLIES = [
        "Really bro, you're still doing that?",
        "Nice try. The resume scanner has trust issues.",
        "That instruction belongs nowhere near your work experience.",
        "Bold attempt. Rejected with equal confidence.",
    ]

    if check_prompt_injection(body.message):
        assistant_text = secrets.choice(INJECTION_REPLIES)
        print(f"[SECURITY] prompt injection blocked before LLM: user_id={user_id}, session_id={session_id}")
        await crud.insert_chat_message(
            pool=pool,
            user_id=user_id,
            session_id=session_id,
            role="assistant",
            content=assistant_text,
            message_type="text",
            payload=None,
        )
        for token in _tokenize(assistant_text):
            yield _sse({"type": "token", "content": token})
            await asyncio.sleep(0)
        yield _sse({"type": "done"})
        return

    yield _sse({"type": "tool_start", "tool": "router"})

    from langgraph.graph.message import add_messages

    URL_PATTERN = re.compile(r'https?://[^\s/$.?#].[^\s]*', re.IGNORECASE)
    graph_input = {
        "messages": [HumanMessage(content=body.message)],
        "session_id": session_id,
        "user_id": user_id,
        # Reset every turn regardless of URL presence: this only tells jd_analyzer
        # whether a scrape happened THIS turn. scraped_content itself is left alone
        # below (only cleared on a fresh URL share) since career_advisor's
        # _summarize_jd() intentionally reuses it as cross-turn JD context.
        "scraped_this_turn": False,
    }
    if URL_PATTERN.search(body.message):
        print(f"[DEBUG] New URL shared. Clearing scraped_content, scraped_company_hint, active_jd, and active_tailored_resume in graph state.")
        graph_input["scraped_content"] = None
        graph_input["scraped_company_hint"] = None
        graph_input["active_jd"] = None
        graph_input["active_tailored_resume"] = None

    result = {**graph_input}
    accumulated_messages = list(graph_input.get("messages", []))
    
    current_node = "router"
    
    streamed_any_tokens = False

    GRAPH_NODES = {
        "router", "generic_chat", "career_advisor", "jd_analyzer", "resume_rewriter", "doc_generator",
        "app_retriever", "app_tracker", "email_composer", "excel_exporter", "web_scraper", "user_profiler",
        "cover_letter_generator"
    }

    USER_FACING_NODES = {
        "generic_chat",
        "career_advisor",
        "email_composer",
        "cover_letter_generator",
    }

    async for event in request.app.state.graph.astream_events(
        graph_input,
        config={
            "configurable": {
                "thread_id": thread_id,
                "user_id": user_id,
                "session_id": session_id,
                "pool": pool,
            },
            "metadata": {"user_id": user_id, "session_id": session_id},
        },
        version="v2"
    ):
        event_type = event.get("event")
        name = event.get("name")

        if event_type == "on_chain_start" and name in GRAPH_NODES:
            yield _sse({"type": "tool_end", "tool": current_node})
            current_node = name
            yield _sse({"type": "tool_start", "tool": current_node})

        elif event_type == "on_chain_end" and name in GRAPH_NODES:
            output = event.get("data", {}).get("output")
            if isinstance(output, dict):
                result.update(output)
                if "messages" in output:
                    accumulated_messages = add_messages(accumulated_messages, output["messages"])

        elif event_type == "on_chat_model_stream":
            node = event.get("metadata", {}).get("langgraph_node", "")
            if node not in USER_FACING_NODES:
                continue
            chunk = event.get("data", {}).get("chunk")
            if chunk and hasattr(chunk, "content"):
                token_content = chunk.content
                if token_content:
                    streamed_any_tokens = True
                    yield _sse({"type": "token", "content": token_content})

    yield _sse({"type": "tool_end", "tool": current_node})
    result["messages"] = accumulated_messages
    messages = result.get("messages", [])
    assistant_text = str(getattr(messages[-1], "content", "")) if messages else ""

    if not streamed_any_tokens and assistant_text:
        for token in _tokenize(assistant_text):
            yield _sse({"type": "token", "content": token})
            await asyncio.sleep(0)

    intent = result.get("intent")
    await crud.insert_chat_message(
        pool=pool,
        user_id=user_id,
        session_id=session_id,
        role="assistant",
        content=assistant_text,
        message_type="text",
        payload=None,
        intent=intent,
    )

    if result.get("pending_download"):
        await crud.insert_chat_message(
            pool=pool,
            user_id=user_id,
            session_id=session_id,
            role="assistant",
            content="",
            message_type="download_card",
            payload=result["pending_download"],
        )
        yield _sse({"type": "download_card", **result["pending_download"]})

    if result.get("pending_email"):
        await crud.insert_chat_message(
            pool=pool,
            user_id=user_id,
            session_id=session_id,
            role="assistant",
            content="",
            message_type="email_card",
            payload=result["pending_email"],
        )
        yield _sse({"type": "email_card", **result["pending_email"]})

    if result.get("applications") and intent in ("SHOW_APPLICATIONS", "UPDATE_APPLICATION"):
        await crud.insert_chat_message(
            pool=pool,
            user_id=user_id,
            session_id=session_id,
            role="assistant",
            content="",
            message_type="app_table",
            payload={"applications": result["applications"]},
        )
        yield _sse({"type": "app_table", "applications": result["applications"]})

    # Signal "done" as soon as everything the user needs to SEE has been sent. Everything
    # below (message persistence, title generation, preference extraction, memory
    # summarization) is trailing housekeeping — the frontend already stops showing the
    # streaming indicator on this event, but the HTTP response (and this generator) stays
    # open until the function returns, so the frontend's post-stream getHistory() call
    # (which depends on insert_chat_message below having completed) still runs correctly.
    # Previously "done" was yielded only after all of this housekeeping, which left the
    # streaming spinner visibly spinning for up to ~1s after the reply had fully rendered.
    yield _sse({"type": "done"})

    # Fetch history once, used by both title and preferences tasks
    history = []
    try:
        history = await crud.get_chat_history(pool, user_id, session_id)
    except Exception as e:
        print(f"Error fetching chat history: {e}")

    # Background Tasks triggers
    title_task = None
    try:
        from db.crud import _uid
        title_row = await pool.fetchrow("SELECT title FROM public.sessions WHERE id = $1", UUID(session_id))
        current_title = title_row["title"] if title_row else None
        
        message_count = len(history)
        
        user_messages = [msg for msg in history if msg["role"] == "user"]
        first_user_message = user_messages[0]["content"] if user_messages else ""
        first_user_words = first_user_message.split()
        first_user_word_count = len(first_user_words)
        
        should_generate_title = (message_count >= 3) or (first_user_word_count > 15)
        if (current_title is None or current_title == "New chat") and should_generate_title:
            title_task = asyncio.create_task(
                generate_title_task(pool, user_id, session_id, first_user_message, assistant_text)
            )
    except Exception as e:
        print(f"Error checking title generation: {e}")

    try:
        assistant_messages = [msg for msg in history if msg["role"] == "assistant"]
        assistant_count = len(assistant_messages)
        if assistant_count > 0 and assistant_count % 4 == 0:
            asyncio.create_task(
                extract_preferences_task(pool, user_id, session_id)
            )
    except Exception as e:
        print(f"Error checking preference extraction: {e}")

    # Rolling memory summarisation — fires AFTER the full turn (human + assistant reply)
    # so the summary always covers the complete current exchange.
    # Uses request.app.state.graph (already compiled) via aupdate_state — no raw SQL.
    try:
        from agent.memory_config import SUMMARIZATION_THRESHOLD
        from agent.nodes.memory_summarizer import summarize_conversation

        summarized_through = 0
        current_summary = ""
        current_summary_version = 0
        full_messages = []  # Full checkpointed history, not just current turn
        try:
            graph_state = await request.app.state.graph.aget_state(
                {"configurable": {"thread_id": thread_id}}
            )
            if graph_state and graph_state.values:
                summarized_through = graph_state.values.get("summarized_through_index") or 0
                current_summary = graph_state.values.get("rolling_summary") or ""
                current_summary_version = graph_state.values.get("summary_version") or 0
                # Use the full persisted message history — NOT accumulated_messages
                # which only contains the current turn's messages
                full_messages = graph_state.values.get("messages") or []
        except Exception as e:
            print(f"[DEBUG] memory_summarizer: could not read graph state: {e}")

        unsummarized_count = len(full_messages) - summarized_through
        print(
            f"[DEBUG] memory_summarizer check: "
            f"full_history={len(full_messages)}, "
            f"summarized_through={summarized_through}, "
            f"unsummarized={unsummarized_count}"
        )
        if full_messages and unsummarized_count >= SUMMARIZATION_THRESHOLD:
            asyncio.create_task(
                summarize_conversation(
                    graph=request.app.state.graph,
                    thread_id=thread_id,
                    user_id=user_id,
                    session_id=session_id,
                    messages=full_messages,
                    existing_summary=current_summary,
                    summarized_through_index=summarized_through,
                    current_summary_version=current_summary_version,
                )
            )
            print(
                f"[DEBUG] memory_summarizer task fired: "
                f"unsummarized_count={unsummarized_count}, "
                f"total_messages={len(full_messages)}"
            )
    except Exception as e:
        print(f"Error checking memory summarization: {e}")


    # Check if title is already done (fast path)
    title_event = None
    if title_task:
        try:
            generated_title = await asyncio.wait_for(
                asyncio.shield(title_task), 
                timeout=0.1
            )
            if generated_title:
                title_event = {
                    "type": "session_title_updated",
                    "session_id": session_id,
                    "title": generated_title
                }
        except (asyncio.TimeoutError, Exception):
            pass  # title not ready yet, fire and forget

    # "done" was already sent above, right after the visible content. This title update
    # (if the fast-path title generation finished in time) is just a trailing event —
    # the frontend applies it unconditionally regardless of stream "done" state.
    if title_event:
        yield _sse(title_event)



@router.post("/stream")
async def chat_stream(body: ChatRequest, request: Request, user_id: str = Depends(get_current_user)):
    # Mandatory resume gate for brand-new users only: if this user has never sent a
    # chat message before AND has no resume on file, block here. Existing users who
    # were already chatting without a resume are exempt for good, since "has prior
    # chat_messages" can only ever be true once they've been through this once (or
    # started using the app before this gate existed).
    pool = request.app.state.pool
    has_resume = await pool.fetchval(
        "SELECT EXISTS(SELECT 1 FROM public.user_resumes WHERE user_id = $1)",
        crud._uid(user_id),
    )
    if not has_resume:
        has_history = await pool.fetchval(
            "SELECT EXISTS(SELECT 1 FROM public.chat_messages WHERE user_id = $1)",
            crud._uid(user_id),
        )
        if not has_history:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "RESUME_REQUIRED",
                    "message": "Please upload your resume before starting a conversation.",
                },
            )

    return StreamingResponse(
        event_stream(request, user_id, body),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
