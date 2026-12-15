# WattWise

WattWise is an electricity bill management and energy insights platform. The React + Vite frontend uses a FastAPI backend for bill reading, calculations, confirmed bill history, comparisons, and assistant requests. The previous Streamlit interface remains available as an optional fallback.

## Root structure

```text
WattWise/
├── frontend/                 # React + Vite application
├── backend/
│   ├── app/                   # FastAPI application and API routes
│   ├── agent/                 # LangGraph Supervisor and specialist agents
│   ├── services/              # Bill, OCR, calculation, and energy services
│   ├── tests/                 # Backend tests
│   ├── data/                  # Local SQLite databases (not for Git)
│   └── legacy_streamlit/      # Optional previous interface
├── submission/               # HLD diagram and reviewed demo screenshots
├── .env.example               # Safe configuration template
└── .gitignore
```

Create a local root `.env` from `.env.example` for development. The real `.env`, API keys, SQLite databases, and sample bill files are excluded from Git; never commit them.

## Start the app

Use two PowerShell terminals from `D:\code\WattWise`.

### Backend

```powershell
backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8001
```

API: `http://127.0.0.1:8001`; API docs: `http://127.0.0.1:8001/docs`.

### Frontend

```powershell
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173`. Vite proxies `/api` requests to FastAPI on port 8001.

## Fresh setup

```powershell
py -3.13 -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
cd frontend
npm install
```

Set local model credentials in the ignored root `.env` according to `.env.example`. Never put credentials in source files or screenshots.

## Class project HLD

The diagram below shows the implemented assistant architecture and its request/response flow.

![WattWise high-level system architecture](submission/system_architecture.png)

### Components and flow

1. **User and React frontend:** The user works in the dashboard and opens the Assistant interface. The browser sends a question, a UUID v4 thread ID, the selected connection, and explicit bill/history consent flags.
2. **FastAPI backend:** `POST /api/assistant/chat` validates the request, applies connection and consent checks, and invokes the assistant workflow. It returns the answer with the selected agent, tools actually executed, workflow status, and thread ID.
3. **LangGraph Supervisor Agent:** A structured model decision selects one specialist for each request. The Supervisor routes the request; it does not calculate the bill or return the user-facing analysis itself.
4. **Bill Analysis Agent:** A LangGraph ReAct agent uses LangChain tools for user-supplied bill calculations, consented confirmed bill details, saved bill comparisons, and saved usage analysis.
5. **Energy Insights Agent:** A second LangGraph ReAct agent uses tools for consented usage recommendations, consumption prediction, and future bill estimates that require a user-provided rate.
6. **Tools and existing backend services:** Tools call WattWise services, including `calculator`, `bill_history`, `bill_comparison`, `data_analyzer`, `recommendations`, `predictor`, and `future_bill`. Tool results provide the numeric bill and usage facts; predictions and future bill amounts are estimates.
7. **SQLite storage:** Confirmed bill records are stored in `backend/data/bill_history.sqlite3` by default. A separate persistent SQLite LangGraph checkpointer stores conversation state in `backend/data/assistant_memory.sqlite3`, keyed by thread ID. Configure alternate local paths with `WATTWISE_DATABASE_PATH` and `WATTWISE_ASSISTANT_MEMORY_PATH`.

In short: **User → React → FastAPI → LangGraph Supervisor → selected specialist → LangChain tool → existing service and SQLite data → agent response → FastAPI → React.** The checkpointer persists messages for the same thread separately from bill records. The Assistant's Clear conversation action deletes that thread's checkpoints.

Saved bill details and history reach tools only when their corresponding consent is provided. Raw OCR text and bill identifiers are not supplied to assistant tools. If a bill/history request needs verification but no relevant tool runs, the backend withholds a personalized result and reports a partial workflow.

### Assistant routing and memory

The API assistant uses a model-routed LangGraph Supervisor and two LangGraph ReAct specialists. The agents have separate LangChain tool bindings that call existing deterministic services; they do not replace those services. The response's `selected_agent`, `executed_tools`, and `workflow_status` describe the actual workflow. The React Assistant displays the returned routing metadata and supports Markdown responses.

The frontend creates a UUID v4 per browser tab and reuses it for conversation continuation. Different thread IDs have separate checkpointed state. Clearing a conversation deletes its thread's saved checkpoints. The local application does not provide user-account authentication, so thread separation is by per-tab UUID rather than account identity. The optional Streamlit fallback remains on its legacy deterministic workflow and does not display Supervisor routing metadata.

## Screenshots

These reviewed screenshots were captured from the running application using an isolated synthetic QA connection. The displayed bill values are synthetic and are not real customer records.

### Dashboard

![WattWise dashboard](submission/screenshots/wattwise_dashboard.png)

### Assistant and Bill Analysis Agent

![Assistant with Bill Analysis routing and tool result](submission/screenshots/bill_analysis_agent.png)

### Energy Insights Agent

![Assistant with Energy Insights routing and tool result](submission/screenshots/energy_insights_agent.png)

### Tool execution

![Assistant tool execution metadata](submission/screenshots/tool_execution.png)

### Conversation memory

![Same-thread conversation continuation](submission/screenshots/conversation_memory.png)

### Assistant interface

![WattWise assistant interface](submission/screenshots/wattwise_assistant.png)

## Data and configuration

The bill database and assistant checkpointer are separate local SQLite files. OCR supports PDF, JPG/JPEG, and PNG through the existing local bill-reader service. OCR values are candidate values for the user to review and confirm before saving. Sample bill images and database files are local development data and should not be committed.

Use `.env.example` as the configuration template and keep real secrets in the ignored root `.env`. Do not include credentials, databases, or private bill information in public issues, commits, or screenshots.

## Checks

```powershell
backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
cd frontend
npm test
npm run build
npm run test:e2e
```

Additional architecture and feature notes are in `backend/docs/`.
