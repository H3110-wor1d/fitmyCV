import os
import re
import logging
import httpx
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from agent.state import AgentState

load_dotenv()
load_dotenv(".env")
load_dotenv("backend/.env")

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r'https?://[^\s/$.?#].[^\s]*',
    re.IGNORECASE
)

def _latest_user_text(state: AgentState) -> str:
    for message in reversed(state.get("messages", [])):
        if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
            return str(getattr(message, "content", ""))
    return ""

async def run(state: AgentState, config: RunnableConfig = None) -> dict:
    print("[DEBUG] Web Scraper node execution started.")
    
    # 1. Extract first URL
    user_text = _latest_user_text(state)
    urls = URL_PATTERN.findall(user_text)
    
    if not urls:
        print("[DEBUG] No URL found in the latest message.")
        return {
            "scraped_content": ""
        }
    # scraped_this_turn is a turn-scoped freshness flag consumed only by jd_analyzer,
    # so it can distinguish "we just scraped this" from stale scraped_content left over
    # from an earlier turn. scraped_content itself stays untouched/persistent because
    # career_advisor's _summarize_jd() intentionally uses it as a cross-turn fallback.
        
    url = urls[0]
    print(f"[DEBUG] Extracted target URL: {url}")
    
    # 2. Fetch and scrape using Serper API
    serper_api_key = os.getenv("SERPER_API_KEY")
    if not serper_api_key:
        error_msg = "[ERROR: Config Issue] SERPER_API_KEY is not configured in the backend environment."
        print(f"[ERROR] {error_msg}")
        return {
            "scraped_content": error_msg,
            "scraped_this_turn": True,
            "messages": [AIMessage(content="⚠️ Serper API key is missing. Please copy and paste the job description directly.")]
        }
        
    endpoint = "https://scrape.serper.dev"
    headers = {
        "X-API-KEY": serper_api_key,
        "Content-Type": "application/json"
    }
    payload = {"url": url}
    
    try:
        # Set a 12 second timeout using httpx
        async with httpx.AsyncClient(timeout=12.0) as client:
            response = await client.post(endpoint, headers=headers, json=payload)
            if response.status_code != 200:
                raise Exception(f"Status {response.status_code}: {response.text}")
            
            res_data = response.json()
            scraped_text = res_data.get("text") or res_data.get("content") or res_data.get("data")
            
            if not scraped_text:
                raise Exception("Empty content returned from Serper.")
                
            # 3. Check for login walls or security verification
            login_keywords = ["sign in", "log in", "login to", "create account", "security verification", "please login", "auth.linkedin.com"]
            scraped_lower = scraped_text.lower()
            if any(kw in scraped_lower for kw in login_keywords) or "linkedin.com/authwall" in url:
                error_msg = "[ERROR: Login Required] This page requires authentication."
                print(f"[WARNING] Scraped text matched login wall keywords for URL: {url}")
                print("[DEBUG] Web Scraper finished (login wall error).")
                return {
                    "scraped_content": error_msg,
                    "scraped_this_turn": True,
                    "messages": [AIMessage(content="🔒 That webpage is behind a login wall (e.g. LinkedIn). I couldn't access its contents. Please copy and paste the job description text directly.")]
                }
            
            print(f"[DEBUG] Successfully scraped {len(scraped_text)} characters from {url}.")
            print("[DEBUG] Web Scraper finished successfully.")
            # Extract company hint from page metadata (og:description or description only).
            # Deliberately exclude meta title — portal names like "Technopark" appear there
            # and would defeat the disambiguation rule in jd_analyzer.
            meta = res_data.get("metadata") or {}
            company_hint = meta.get("og:description") or meta.get("description") or None
            if company_hint:
                print(f"[DEBUG] Extracted company_hint from metadata: {company_hint[:120]}")
            return {
                "scraped_content": scraped_text,
                "scraped_company_hint": company_hint,
                "scraped_this_turn": True,
                "messages": [AIMessage(content=f"🌐 Successfully retrieved and read the contents of the page: {url}. Processing the details now...")]
            }

    except Exception as e:
        error_msg = f"[ERROR: Fetch Failure] Failed to scrape webpage. Reason: {e}"
        print(f"[ERROR] {error_msg}")
        print("[DEBUG] Web Scraper finished with fetch failure.")
        return {
            "scraped_this_turn": True,
            "scraped_content": error_msg,
            "messages": [AIMessage(content=f"⚠️ I couldn't read the page at {url}. Please copy and paste the job description text directly.")]
        }
