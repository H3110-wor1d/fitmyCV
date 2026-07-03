import logging
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig

from agent.state import AgentState
from db import crud

logger = logging.getLogger(__name__)


async def run(state: AgentState, config: RunnableConfig) -> dict:
    print("[DEBUG] app_retriever run started.")
    pool = config.get("configurable", {}).get("pool", None)
    user_id = config.get("configurable", {}).get("user_id", None)
    session_id = config.get("configurable", {}).get("session_id", None)

    if pool is None:
        logger.warning("app_retriever: running without DB pool (Studio/test mode)")
        print("[DEBUG] app_retriever finished (Studio/test mode).")
        return {
            "applications": [],
            "messages": [AIMessage(content="[Studio Test Mode] Database connection not available. Skipped retrieving applications.")]
        }

    print("[DEBUG] Retrieving job applications from database...")
    # User-level, not session-level -- "show my applications" means everything the
    # user has ever tracked, regardless of which chat session they're currently in.
    applications = await crud.list_applications(pool, user_id, None)

    print(f"[DEBUG] app_retriever finished. Retrieved {len(applications)} applications.")
    if not applications:
        return {
            "applications": [],
            "messages": [AIMessage(content="You haven't tracked any job applications yet in this session. You can say 'applied to Google as Software Engineer' to add one!")]
        }

    return {
        "applications": applications,
        "messages": [AIMessage(content="Here is your tracked job applications table:")]
    }
