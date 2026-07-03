"""
Background rolling-memory summarization task.

Called via asyncio.create_task() from chat.py AFTER the graph turn
finishes and accumulated_messages are finalized, so the summary
includes the full current turn (human + assistant).

Uses graph.aupdate_state() to persist rolling_summary and
summarized_through_index back through LangGraph's normal
AsyncPostgresSaver checkpoint path -- no raw SQL needed.
"""
import asyncio
from datetime import datetime, timezone

from langchain_core.messages import HumanMessage

from agent.memory_config import MAX_SUMMARY_CHARS, SUMMARY_VERSION
from config import get_llm_mini

# Module-level race-protection set: thread_ids currently being summarized.
_summarization_in_progress: set[str] = set()


_SUMMARIZATION_SYSTEM = """You are a conversation summarizer for FitMyCV, a career assistant app.

Your job is to maintain a running summary of an ongoing conversation between a user and Fitze (the AI career advisor).

You will be given:
1. The EXISTING summary so far (may be empty if this is the first summarization)
2. NEW conversation messages to fold in

Produce an UPDATED summary that incorporates the new messages.

RULES:
- Keep the summary factual and dense, not conversational.
- Capture: what job descriptions were discussed, what resume changes were made, what career advice was given, what applications were logged, key decisions or preferences the user expressed.
- Do NOT include pleasantries, greetings, or filler.
- Do NOT exceed 300 words, regardless of how long the conversation gets -- compress harder as it grows.
- Write in third person, factual tone: "User asked for a LinkedIn summary. Fitze provided three options tailored to AI/ML Engineering. User tailored resume for Technopark Python AI Engineer role."
- If older summary content becomes less relevant as new content is added, you may compress or drop minor details to stay within the word limit, but preserve anything important for future context (active job searches, specific companies discussed, resume versions created, salary expectations expressed).
- SKIP download cards, file URLs, signed URL strings, email card metadata, and application table dumps -- summarize only the meaningful human/assistant text content.

EXISTING SUMMARY:
{existing_summary}

NEW MESSAGES TO FOLD IN:
{new_messages_text}

Return ONLY the updated summary text. No preamble, no explanation, no markdown headers."""


# Content prefixes that indicate tool/card payloads -- skip these in summaries
_SKIP_PREFIXES = (
    "i have exported",
    "i have tailored",
    "here is your drafted application email",
    "click the button below",
    "successfully retrieved",
    "analyzing the job description",
    "building the docx",
)


def _format_messages_for_summary(messages: list) -> str:
    """Format a message list into readable text, skipping card/payload content."""
    lines = []
    for msg in messages:
        role = "User" if getattr(msg, "type", "") == "human" else "Fitze"
        content = msg.content if isinstance(msg.content, str) else str(msg.content)

        # Skip card payloads and tool-generated boilerplate
        if content.strip().lower().startswith(_SKIP_PREFIXES):
            continue

        # Truncate very long individual messages (e.g. full resume text pasted in)
        if len(content) > 600:
            content = content[:600] + "... [truncated]"

        lines.append(f"{role}: {content}")

    return "\n".join(lines) if lines else "(no summarizable content)"


async def summarize_conversation(
    graph,
    thread_id: str,
    user_id: str,
    session_id: str,
    messages: list,
    existing_summary: str,
    summarized_through_index: int,
    current_summary_version: int,
) -> None:
    """
    Background task -- computes an updated rolling summary and writes it
    back to the LangGraph checkpoint via graph.aupdate_state().

    NEVER awaited inline -- always called via asyncio.create_task().
    """
    # Race protection: skip if another summarizer is already running for this thread
    if thread_id in _summarization_in_progress:
        print(f"[DEBUG] memory_summarizer: skipping, already in progress for thread={thread_id}")
        return

    _summarization_in_progress.add(thread_id)
    try:
        print(f"[DEBUG] memory_summarizer started: thread={thread_id}, "
              f"covering messages[{summarized_through_index}:{len(messages)}]")

        new_messages = messages[summarized_through_index:]
        if not new_messages:
            print("[DEBUG] memory_summarizer: no new messages -- nothing to do.")
            return

        new_messages_text = _format_messages_for_summary(new_messages)
        if new_messages_text == "(no summarizable content)":
            print("[DEBUG] memory_summarizer: all new messages are card payloads -- skipping.")
            return

        llm = get_llm_mini(streaming=False)
        prompt_text = _SUMMARIZATION_SYSTEM.format(
            existing_summary=existing_summary or "(no prior summary -- first run)",
            new_messages_text=new_messages_text,
        )

        response = await llm.ainvoke([HumanMessage(content=prompt_text)])
        updated_summary = response.content.strip()

        # Hard cap -- if LLM returns something unexpectedly large, truncate
        if len(updated_summary) > MAX_SUMMARY_CHARS:
            updated_summary = updated_summary[:MAX_SUMMARY_CHARS]

        new_index = len(messages)
        now_iso = datetime.now(timezone.utc).isoformat()

        # Persist via LangGraph's standard checkpoint API -- no raw SQL needed
        checkpoint_config = {
            "configurable": {
                "thread_id": thread_id,
                "user_id": user_id,
                "session_id": session_id,
            }
        }
        await graph.aupdate_state(
            checkpoint_config,
            {
                "rolling_summary": updated_summary,
                "summarized_through_index": new_index,
                "summary_updated_at": now_iso,
                "summary_version": SUMMARY_VERSION,
            },
            as_node="__start__",  # Attach to graph root so no node re-runs
        )

        print(
            f"[DEBUG] memory_summarizer finished: "
            f"summarized_through={new_index} | "
            f"summary_chars={len(updated_summary)} | "
            f"thread={thread_id}"
        )

    except Exception as e:
        print(f"[ERROR] memory_summarizer failed for thread={thread_id}: {e}")
        import traceback
        traceback.print_exc()
    finally:
        _summarization_in_progress.discard(thread_id)
