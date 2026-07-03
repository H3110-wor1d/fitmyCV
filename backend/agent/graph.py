from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, StateGraph
from psycopg_pool import AsyncConnectionPool

from agent.nodes.app_retriever import run as app_retriever_node
from agent.nodes.app_tracker import run as app_tracker_node
from agent.nodes.career_advisor import run as career_advisor_node
from agent.nodes.doc_generator import run as doc_generator_node
from agent.nodes.email_composer import run as email_composer_node
from agent.nodes.excel_exporter import run as excel_exporter_node
from agent.nodes.generic_chat import run as generic_chat_node
from agent.nodes.jd_analyzer import run as jd_analyzer_node
from agent.nodes.resume_rewriter import run as resume_rewriter_node
from agent.nodes.router import route_by_intent, run as router_node
from agent.nodes.web_scraper import run as web_scraper_node
from agent.nodes.user_profiler import run as user_profiler_node
from agent.nodes.cover_letter_generator import run as cover_letter_generator_node
from agent.state import AgentState


def route_to_app_tracker_or_end(state: AgentState) -> str:
    if state.get("check_app_tracker", False):
        return "app_tracker"
    return END


def check_jd_validation(state: AgentState) -> str:
    """After jd_analyzer, decide next step based on whether a valid JD was found."""
    print(f"[DEBUG] check_jd_validation: active_jd={'set' if state.get('active_jd') else None}, original_intent={state.get('original_intent')}")
    if state.get("active_jd") is None:
        return END
    original_intent = state.get("original_intent")
    if original_intent == "DRAFT_COVER_LETTER":
        return "cover_letter_generator"
    if original_intent == "COMPOSE_EMAIL":
        return "email_composer"
    return "resume_rewriter"


builder = StateGraph(AgentState)
builder.add_node("router", router_node)
builder.add_node("generic_chat", generic_chat_node)
builder.add_node("career_advisor", career_advisor_node)
builder.add_node("jd_analyzer", jd_analyzer_node)
builder.add_node("resume_rewriter", resume_rewriter_node)
builder.add_node("doc_generator", doc_generator_node)
builder.add_node("app_retriever", app_retriever_node)
builder.add_node("app_tracker", app_tracker_node)
builder.add_node("email_composer", email_composer_node)
builder.add_node("excel_exporter", excel_exporter_node)
builder.add_node("web_scraper", web_scraper_node)
builder.add_node("user_profiler", user_profiler_node)
builder.add_node("cover_letter_generator", cover_letter_generator_node)

builder.set_entry_point("router")
builder.add_conditional_edges(
    "router",
    route_by_intent,
    {
        "GENERIC_CHAT": "generic_chat",
        "CAREER_ADVICE": "career_advisor",
        "TAILOR_RESUME": "jd_analyzer",
        "SHOW_APPLICATIONS": "app_retriever",
        "UPDATE_APPLICATION": "app_tracker",
        "COMPOSE_EMAIL": "email_composer",
        "DRAFT_COVER_LETTER": "cover_letter_generator",
        "EXPORT_EXCEL": "excel_exporter",
        "SCRAPE": "web_scraper",
        "USER_PROFILE": "user_profiler",
        "END": END,
    },
)
builder.add_conditional_edges(
    "jd_analyzer",
    check_jd_validation,
    {
        "resume_rewriter": "resume_rewriter",
        "cover_letter_generator": "cover_letter_generator",
        "email_composer": "email_composer",
        END: END,
    }
)
builder.add_edge("resume_rewriter", "doc_generator")
builder.add_edge("doc_generator", "app_tracker")
builder.add_conditional_edges(
    "generic_chat",
    route_to_app_tracker_or_end,
    {"app_tracker": "app_tracker", END: END}
)
builder.add_conditional_edges(
    "career_advisor",
    route_to_app_tracker_or_end,
    {"app_tracker": "app_tracker", END: END}
)
builder.add_conditional_edges(
    "cover_letter_generator",
    route_to_app_tracker_or_end,
    {"app_tracker": "app_tracker", END: END}
)
builder.add_edge("web_scraper", "router")
builder.add_edge("user_profiler", "router")
builder.add_edge("app_tracker", END)
builder.add_edge("app_retriever", END)
builder.add_edge("email_composer", END)
builder.add_edge("excel_exporter", END)

# Expose statically compiled graph for LangGraph CLI/Studio
compiled_graph = builder.compile()


async def init_graph(checkpoint_pool: AsyncConnectionPool):
    checkpointer = AsyncPostgresSaver(checkpoint_pool)
    await checkpointer.setup()
    return builder.compile(checkpointer=checkpointer)
