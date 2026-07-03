from typing import Annotated, Any, List, Optional, TypedDict
from datetime import datetime

from langgraph.graph.message import add_messages


class Application(TypedDict, total=False):
    id: str
    company: str
    role: str
    email: Optional[str]
    date_applied: str
    status: str
    notes: Optional[str]


class ResumeData(TypedDict, total=False):
    raw_text: str
    structured: dict[str, Any]
    original_filename: str
    uploaded_at: str


class AgentState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    session_id: str
    user_id: str
    base_resume: Optional[ResumeData]
    active_jd: Optional[dict[str, Any]]
    active_tailored_resume: Optional[dict[str, Any]]
    applications: List[Application]
    user_name: Optional[str]
    intent: Optional[str]
    pending_download: Optional[dict[str, Any]]
    pending_email: Optional[dict[str, Any]]
    scraped_content: Optional[str]
    scraped_company_hint: Optional[str]
    scraped_this_turn: Optional[bool]
    user_profile: Optional[dict[str, Any]]
    original_intent: Optional[str]
    check_app_tracker: Optional[bool]
    active_cover_letter: Optional[str]
    awaiting_cover_letter_confirmation: Optional[bool]

    # Rolling memory summarization fields
    rolling_summary: Optional[str]                # Compressed summary of older messages
    summarized_through_index: Optional[int]       # Count of messages covered by the summary
    summary_updated_at: Optional[str]             # ISO timestamp of last summarization
    summary_version: Optional[int]                # Bump to force regeneration on prompt changes
