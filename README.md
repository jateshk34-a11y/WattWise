# WattWise

WattWise is a local electricity bill management and energy insights application with a React and Vite frontend, a FastAPI backend, and a LangGraph-powered assistant. The backend processes uploaded bill documents locally, stores user-confirmed bill details in SQLite, and provides analysis and reporting endpoints. Model-backed assistant responses use the configured Groq integration.

## Features in the codebase

- Extract candidate fields from uploaded electricity bills for user review and confirmation.
- Manage electricity connections and confirmed bill history.
- Calculate bills, compare billing periods, analyze usage, and generate recommendations and future estimates.
- Generate downloadable PDF reports.
- Route assistant requests through a LangGraph Supervisor to specialist agents.

## Technology

- Frontend: React 18, Vite, React Router, Axios, and Recharts
- Backend: Python, FastAPI, Pydantic, and SQLite
- Assistant: LangGraph, LangChain, and optional Groq model access
- Document processing: Tesseract OCR, Pillow, pypdf, and pypdfium2

## Repository layout

```text
WattWise/
├── backend/
│   ├── agent/                 # LangGraph Supervisor and specialist agents
│   ├── app/                   # FastAPI application, routes, and schemas
│   ├── legacy_streamlit/      # Optional previous interface
│   ├── services/              # OCR, bill history, calculations, and analytics
│   ├── tests/                 # Backend unit and API tests
│   └── requirements.txt
├── docs/                      # Product, technical, and design documentation
├── frontend/
│   ├── src/                   # React application
│   ├── e2e/                   # Browser QA script
│   └── package.json
├── submission/                # HLD diagram and reviewed demo screenshots
├── .env.example
└── .gitignore
```

The real root `.env`, API credentials, SQLite databases, bill samples, virtual environments, and caches are local-only and excluded from Git. Never commit private values or personal bill documents.

## Requirements

- Python 3.10 or newer
- Node.js and npm
- Tesseract OCR installed and available on `PATH` for OCR of image-based bills
- A Groq API key only if you want to use the model-backed assistant

## Configure the environment

From the repository root, create a private backend configuration file:

```powershell
Copy-Item .env.example .env
```

Set `GROQ_API_KEY` in the local `.env` file to enable the assistant. `GROQ_MODEL` selects the configured model. Never commit `.env` or put a real key in source code.

`WATTWISE_DATABASE_PATH` optionally selects the local bill database. By default, the API creates `backend/data/bill_history.sqlite3` at startup. The LangGraph checkpointer uses the separate `backend/data/assistant_memory.sqlite3` by default; set `WATTWISE_ASSISTANT_MEMORY_PATH` to use a different local path. The frontend uses `/api` by default, and Vite proxies it to `http://127.0.0.1:8001`. To change the API base, copy `frontend/.env.example` to `frontend/.env` and set `VITE_API_BASE_URL`. To change the Vite proxy target, set `WATTWISE_API_URL` in the shell before starting Vite.

## Install and run locally

### Backend

Run from the repository root in PowerShell:

```powershell
py -3 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install --upgrade pip
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8001
```

The API is at `http://127.0.0.1:8001`; interactive OpenAPI documentation is at `http://127.0.0.1:8001/docs`. Startup initializes the SQLite tables and indexes. No database file or bill data is included in the repository.

### Frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173`. Vite forwards `/api` requests to the backend on port 8001.

### Database

The SQLite schema is initialized by `backend/services/bill_history.py` when the API starts. It stores connection, connection identifier, and bill record tables. Set `WATTWISE_DATABASE_PATH` to an absolute path to keep the database elsewhere. Bill records and assistant checkpoints use separate local SQLite files; neither is included in Git.

## API overview

Application routes use the `/api` prefix. The API includes:

- Health and metadata: `/health`, `/openapi-info`
- Connections: `/connections` and connection detail, matching, bill, analytics, and prediction routes
- Bills: read/upload, list/save/delete, calculation, comparison, assignment, and estimation routes
- Insights: `/dashboard`, `/analytics`, `/recommendations`, and `/predictions/consumption`
- Reports: `/reports/{report_id}/pdf`
- Assistant: `/assistant/chat` and `/assistant/threads/{thread_id}`

See `/docs` while the backend is running for request and response schemas.

## Class project HLD

This HLD shows the implemented component boundaries and the request, tool, and response flow.

![WattWise high-level system architecture](submission/system_architecture.png)

Editable source: [`submission/system_architecture.mmd`](submission/system_architecture.mmd).

## Class project LLD

The low-level design expands the active assistant request path into its React components, FastAPI schemas and consent validation, LangGraph state and routing, specialist tool bindings, existing services, and the two separate SQLite stores.

![WattWise low-level assistant design](submission/system_low_level_design.png)

### Internal assistant execution flow

1. `frontend/src/components/Assistant.jsx` sends the question, session-persisted UUID v4 thread ID, selected connection, and enabled consent values through `frontend/src/services/api.js`.
2. `POST /api/assistant/chat` validates `AssistantRequest`, checks the selected connection and consent scope, and allowlists confirmed bill fields only when bill sharing is enabled. It invokes `execute_assistant_request` with the route's supported context.
3. `backend/agent/supervisor.py` restores the thread's checkpoint, adds the sanitized question to `AssistantState`, and uses a structured `RoutingDecision` to select one specialist based on recent messages.
4. The chosen ReAct agent invokes its bound LangChain tools. Those tools call existing calculator, bill-history, comparison, analysis, recommendation, prediction, and future-bill services; saved records are read from the bill-history SQLite database when consent and connection scope allow it.
5. The graph collects the current-turn answer, actual `ToolMessage` tool names, status, and any safe error. LangGraph persists the updated state in the separate SQLite `SqliteSaver` checkpointer under the same thread ID, and FastAPI returns `AssistantResponse` for the React UI.

The route currently passes `calculation_inputs=None`; therefore the conditionally defined `calculate_submitted_values` tool is not available through this assistant endpoint. The request schema also declares calculation-result and historical-context fields that this route does not forward to the graph. The LLD depicts the active endpoint behavior.

### Components and data flow

1. **User and React frontend:** The user works in the dashboard and Assistant. The frontend sends the question, UUID v4 thread ID, selected connection, and bill/history consent flags.
2. **FastAPI backend:** `POST /api/assistant/chat` validates the request and connection, applies consent checks, invokes the assistant workflow, and returns the answer with selected-agent, actually executed-tool, workflow-status, and thread metadata.
3. **LangGraph Supervisor Agent:** The Supervisor obtains a structured routing decision and selects one specialist. It routes requests rather than answering the user itself.
4. **Bill Analysis Agent:** A LangGraph ReAct agent has LangChain tools named `calculate_bill`, `get_latest_confirmed_bill`, `compare_saved_bills`, and `analyze_saved_usage`.
5. **Energy Insights Agent:** A second LangGraph ReAct agent has LangChain tools named `get_energy_recommendations`, `predict_consumption`, and `estimate_future_bill`.
6. **Tools and existing backend services:** The tools call existing WattWise services: `calculator`, `bill_history`, `bill_comparison`, `data_analyzer`, `recommendations`, `predictor`, and `future_bill`. User-provided rates and charges are required for bill estimates; predictions and future amounts are estimates.
7. **SQLite storage:** Confirmed bill records are stored in `backend/data/bill_history.sqlite3` by default. A separate persistent LangGraph SQLite checkpointer stores conversation state in `backend/data/assistant_memory.sqlite3`, keyed by thread ID.

**Flow:** User → React → FastAPI → LangGraph Supervisor → selected agent → LangChain tool → WattWise service and, when applicable, bill SQLite → agent response → FastAPI → React. The checkpointer persists conversation state separately from bill records. Clear conversation deletes that thread's checkpoints.

Bill details and history are passed to the assistant tools only when the matching consent is provided. Raw OCR text and bill identifiers are not supplied to assistant tools. If a bill/history question needs verification but no relevant tool runs, the backend returns a partial workflow and withholds a personalized result. The optional Streamlit fallback still uses its legacy deterministic workflow and does not display Supervisor routing metadata.

## LangGraph assistant workflow

`backend/agent/supervisor.py` builds the request-scoped LangGraph `StateGraph`. The Supervisor uses a structured route decision to select the Bill Analysis Agent or Energy Insights Agent. Each specialist is a LangGraph ReAct agent bound to its own LangChain tools, which call the existing WattWise services. The collected response includes the agent selected and only the tools actually executed. Each request uses a UUID v4 thread; the persistent SQLite checkpointer retains that thread's conversation until it is cleared. The React Assistant displays the returned routing metadata and renders Markdown responses.

Consent flags gate confirmed bill and saved-history data. The agents are instructed to ground bill and usage facts in current tool results, avoid unsupported tariffs and billing rules, and identify predictions as estimates. Relevant personalized answers are withheld when no tool ran.

Example prompts:

- “What are the amount and usage on my latest saved bill?”
- “Compare my two saved billing periods.”
- “Give insights from my saved monthly usage history.”
- “Estimate a future bill using this per-unit rate.”

Prompts about saved records require a selected connection and the matching in-app consent.

## Tests and build checks

Run from the repository root unless noted:

```powershell
backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
cd frontend
npm test
npm run build
npm run test:e2e
```

The browser QA script may require a locally available browser in addition to the listed dependencies.

## Screenshots

The following reviewed screenshots were captured from the running application with an isolated synthetic QA connection. Displayed bill values are synthetic and are not real customer records.

### Dashboard

![WattWise dashboard](submission/screenshots/wattwise_dashboard.png)

### Bill Analysis Agent

![Bill Analysis Agent routing and tool response](submission/screenshots/bill_analysis_agent.png)

### Energy Insights Agent

![Energy Insights Agent routing and tool response](submission/screenshots/energy_insights_agent.png)

### Tool execution

![Assistant tool execution metadata](submission/screenshots/tool_execution.png)

### Conversation memory

![Same-thread conversation continuation](submission/screenshots/conversation_memory.png)

### Assistant interface

![WattWise assistant interface](submission/screenshots/wattwise_assistant.png)

## Documentation

See [`docs/`](docs/) for product requirements, technical requirements, schema notes, and system design. Backend architecture and feature notes are in [`backend/docs/`](backend/docs/).

- [Product Requirements Document](docs/PRD.md)
- [UI/UX Brief](docs/UI_UX_BRIEF.md)
