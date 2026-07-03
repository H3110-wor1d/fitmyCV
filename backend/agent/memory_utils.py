from langchain_core.messages import SystemMessage, BaseMessage
from agent.memory_config import RECENT_WINDOW, MIN_MESSAGES_BEFORE_SUMMARIZING


def build_context_messages(
    messages: list[BaseMessage],
    rolling_summary: str,
    summary_version: int = 0,  # Deprecated and ignored (relies solely on summarized_through_index)
) -> list[BaseMessage]:
    """
    Construct the message list to send to the LLM.

    - If the conversation is short, return full history unchanged.
    - If the conversation is long AND a valid summary exists, return
      a SystemMessage(summary) prepended to the last RECENT_WINDOW messages.
    - If the conversation is long but no summary exists yet (lazy catch-up),
      fall back to full history -- the background task will catch up next turn.

    Args:
        messages:        Full accumulated state["messages"] list.
        rolling_summary: The persisted rolling summary string (may be empty/None).
        summary_version: Deprecated/Ignored.
    """
    total = len(messages)

    if total <= MIN_MESSAGES_BEFORE_SUMMARIZING:
        return messages

    # Rely solely on the presence of rolling_summary and summarized_through_index.
    summary_is_valid = bool(rolling_summary)

    if not summary_is_valid:
        # Summarization task hasn't run yet -- send full history for now
        return messages

    recent = messages[-RECENT_WINDOW:]

    summary_message = SystemMessage(
        content=(
            "Summary of earlier conversation in this session "
            "(messages not shown verbatim):\n\n"
            f"{rolling_summary}"
        )
    )

    return [summary_message] + recent
