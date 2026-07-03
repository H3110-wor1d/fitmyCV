# fitmyCV Core

A reference implementation of the LangGraph agent pipeline behind fitmyCV — a
resume-tailoring assistant that takes a base resume + a job description and
produces a tailored resume, application email, or cover letter through a
single ongoing chat conversation.

This is a stripped-down extract of a larger private app: no login, no admin
panel, no rate limiting, single demo user. What's here is the actual
multi-node LangGraph pipeline, the FastAPI streaming backend, and a minimal
chat UI to talk to it — everything you'd need to understand how the agent
routing works, run it yourself, and adapt it.

---

## Architecture

The whole thing is one `StateGraph` (LangGraph) with a router at the entry
point that classifies user intent and dispatches to the right node:

```
                                   ┌─────────────┐
                       ┌──────────▶│ generic_chat │──▶ (app_tracker?) ──▶ END
                       │           └─────────────┘
                       │           ┌────────────────┐
                       ├──────────▶│ career_advisor  │──▶ (app_tracker?) ──▶ END
                       │           └────────────────┘
                       │           ┌──────────────┐      ┌─────────────────┐      ┌───────────────┐
                       ├──────────▶│ jd_analyzer   │─────▶│ resume_rewriter  │─────▶│ doc_generator  │──▶ app_tracker ──▶ END
                       │           └──────────────┘  │   └─────────────────┘      └───────────────┘
    ┌──────────┐       │                              ├──▶ email_composer ──▶ END
    │  router   │──────┤                              └──▶ cover_letter_generator ──▶ (app_tracker?) ──▶ END
    └──────────┘       │           ┌────────────────┐
        ▲              ├──────────▶│ app_retriever   │──▶ END
        │              │           └────────────────┘
        │              │           ┌────────────────┐
        │              ├──────────▶│ app_tracker     │──▶ END
        │              │           └────────────────┘
        │              │           ┌────────────────┐
        │              ├──────────▶│ excel_exporter  │──▶ END
        │              │           └────────────────┘
        │              │           ┌────────────────┐
        └──────────────┼───────────│ web_scraper     │
        (loops back)   │           └────────────────┘
        │              │           ┌────────────────┐
        └──────────────┴───────────│ user_profiler   │
        (loops back)               └────────────────┘
```

**Router** (`agent/nodes/router.py`) classifies every incoming message into one
of: `GENERIC_CHAT`, `CAREER_ADVICE`, `TAILOR_RESUME`, `SHOW_APPLICATIONS`,
`UPDATE_APPLICATION`, `COMPOSE_EMAIL`, `DRAFT_COVER_LETTER`, `EXPORT_EXCEL`,
`SCRAPE`, `USER_PROFILE`. It also handles a few "virtual redirects" — e.g. if
someone asks to compose an email but shares a job URL instead of pasted JD
text, the router redirects through `web_scraper` → `jd_analyzer` first,
carrying the *original* intent (`original_intent` in state) so the pipeline
still ends up at `email_composer` once the JD is actually extracted.

**Core tailoring path**: `jd_analyzer` extracts company/role/skills/requirements
from pasted text, an uploaded file, or scraped page content → `resume_rewriter`
does the actual LLM rewrite against the user's base resume → `doc_generator`
renders DOCX and PDF (`agent/tools/docx_tool.py`, `agent/tools/pdf_tool.py`) and
uploads them to Supabase Storage → `app_tracker` auto-logs the application.

**State** (`agent/state.py`) is a single `TypedDict` (`AgentState`) threaded
through every node — `messages` (the LangGraph message list), `base_resume`,
`active_jd`, `active_tailored_resume`, `applications`, `original_intent`
(for the redirect pattern above), plus rolling-memory-summarization fields
(`rolling_summary`, `summarized_through_index`) so long conversations don't
blow the context window — see `agent/nodes/memory_summarizer.py`.

**Persistence**: LangGraph's own conversation memory/checkpointing uses
`AsyncPostgresSaver` against the same Postgres database (see `agent/graph.py`
→ `init_graph`). Separately, the FastAPI layer writes each message to
`chat_messages` for the chat history the frontend renders — these are two
different persistence paths serving different purposes (LangGraph's
checkpoint is the agent's own working memory; `chat_messages` is what the UI
displays).

---

## Setup

### Prerequisites

- Python 3.12
- Node 18+
- A [Supabase](https://supabase.com) project (free tier is fine — used here
  purely as hosted Postgres + object storage, never for its Auth product)
- Azure OpenAI access (a `gpt-4o`-class deployment and a smaller/faster one,
  e.g. `gpt-4.1-mini`, for cheaper classification calls)

### 1. Database

In your Supabase project's SQL editor, run [`backend/db/schema.sql`](backend/db/schema.sql).

Then, in Storage, create two **private** buckets: `resumes` and `generated`.
The backend signs its own short-lived download URLs (`storage.py`), so
neither bucket needs to be public.

### 2. Backend

```bash
cd backend
python -m venv venv
venv\Scripts\activate        # or: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env         # fill in your Supabase + Azure OpenAI values
python run_server.py         # http://localhost:8000
```

### 3. Frontend

```bash
cd frontend
npm install
cp .env.example .env         # defaults to http://localhost:8000, fine for local dev
npm run dev                  # http://localhost:5173
```

Open `http://localhost:5173` — no login, straight into the chat. Upload a
resume, paste a job description (or a job posting URL), and ask it to tailor
your resume.

---

## Refining prompts with LangGraph Studio + MLflow

Every node's system prompt is a Python constant (e.g.
`REWRITER_SYSTEM_PROMPT` in `agent/nodes/resume_rewriter.py`) with an
**optional** MLflow Prompt Registry override on top — `mlflow_utils.py`'s
`load_mlflow_prompt()` tries to fetch a versioned prompt from a local MLflow
server and silently falls back to the inline constant if MLflow isn't
running or the prompt isn't registered. You don't need MLflow at all to run
the app; it's there for when you want to iterate on prompts without editing
code and redeploying.

**To use it:**

```bash
# Terminal 1 -- MLflow tracking server + UI
mlflow ui   # http://127.0.0.1:5000

# Terminal 2 -- register the current inline prompts as the starting point
cd backend
python seed_prompts_mlflow.py
```

Now edit prompts in the MLflow UI (Prompts tab), promote a version to the
`production` alias, and every subsequent graph run picks it up automatically
— no restart needed, `load_mlflow_prompt()` is called fresh on every node
invocation.

**LangGraph Studio** gives you a visual debugger for the graph itself —
step through a run node-by-node, inspect the full `AgentState` at each step,
replay from any point:

```bash
cd fitmycv-core   # repo root, where langgraph.json lives
langgraph dev
```

This opens a local LangGraph Studio session pointed at `compiled_graph` in
`agent/graph.py` (see `langgraph.json`). Note this uses an in-memory
checkpointer, not the Postgres one the real server uses via `init_graph()` —
fine for debugging a single run, not for testing persistence across turns.

---

## Project layout

```
backend/
  agent/
    graph.py            StateGraph wiring -- the routing table described above
    state.py             AgentState TypedDict
    nodes/                One file per graph node
    tools/                docx/pdf/xlsx generation
  db/
    schema.sql            Run this first
    crud.py                All DB access
    database.py            Connection pool setup
  parsers/                 Resume/JD text extraction, prompt-injection screening
  routers/                  FastAPI endpoints (chat, files, sessions, applications, user)
  deps.py                   The single demo-user dependency -- replace for real auth
  config.py                 Env var -> Settings
  main.py                   FastAPI app assembly
  seed_prompts_mlflow.py    Registers inline prompts into MLflow

frontend/
  src/
    App.tsx                 No auth, no sidebar -- renders straight into ChatWindow
    components/Chat/         ChatWindow, InputBar, MessageBubble
    components/ToolCards/    Rendered inline in chat: downloads, email drafts, application tables
    services/api.ts           Backend client

langgraph.json              LangGraph Studio config
```

---

## License

MIT — see [LICENSE](LICENSE).
