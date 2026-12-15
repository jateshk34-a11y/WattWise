# WattWise High-Level Design

**Status:** As-built design for the current React/FastAPI application and its assistant.

## System overview

WattWise is a local-first electricity bill workspace. A React 18 + Vite browser app calls FastAPI using JSON, multipart uploads, and PDF downloads. FastAPI validates requests and delegates deterministic work to backend services. SQLite stores connections, typed identifiers, and user-confirmed bill records. The optional model-backed assistant uses a LangGraph Supervisor with Bill Analysis and Energy Insights specialists; their LangChain tools call existing WattWise services.

```mermaid
flowchart LR
  User[User] --> UI[React + Vite UI]
  UI -->|JSON, multipart upload, PDF request| API[FastAPI /api]
  API -->|validate and delegate| Services[WattWise services]
  Services --> BillDB[(SQLite bill history)]
  Services --> OCR[Local bill reader: PDF parsing and OCR]
  Services --> Reports[In-memory PDF generation]
  API -->|POST /api/assistant/chat| Graph[LangGraph Supervisor]
  Graph --> BillAgent[Bill Analysis Agent]
  Graph --> EnergyAgent[Energy Insights Agent]
  BillAgent --> Tools[Bound LangChain tools]
  EnergyAgent --> Tools
  Tools --> Services
  Graph <--> Memory[(SQLite LangGraph checkpointer)]
  Graph -->|answer, route, tool names, status| API
  API -->|JSON response| UI
```

## Frontend

`frontend/src/main.jsx` mounts `App` in `BrowserRouter` and imports `styles/main.css`. `frontend/src/App.jsx` defines the shared shell and five routes: Dashboard (`/`), Bill Management (`/bills`), Connections (`/connections`), Insights (`/insights`), and PDF reports (`/reports`). The shell contains a global connection selector. `ConnectionContext.jsx` persists its selected connection ID in browser local storage. `Assistant.jsx` provides the floating chat panel and session-stored UUID v4 thread ID. `Charts.jsx` renders Recharts area and bar charts. `services/api.js` centralizes Axios requests.

Bill Management stacks reader, calculator, history, and comparison sections. Insights has Analytics, Recommendations, Consumption prediction, and Future bill estimate tabs.

## FastAPI and services

`backend/app/main.py` initializes bill-history SQLite and a separate `SqliteSaver` checkpointer during application lifespan. `backend/app/api/routes/api.py` mounts routes under `/api`; `backend/app/schemas/api.py` defines Pydantic schemas. Routes validate inputs and connection scope, invoke services, return JSON, or stream generated PDF bytes.

`backend/services/` contains the local bill reader, validators, calculator, bill-history and connection persistence, comparison, analysis, recommendations, prediction, future estimates, and PDF generation. OCR extraction returns candidates for review; only user-confirmed values are saved. Uploaded files are processed for extraction and are not stored as bill-history records.

## Assistant architecture

`backend/agent/supervisor.py` builds a request-scoped LangGraph `StateGraph` with `supervisor`, `bill_analysis_agent`, `energy_insights_agent`, and `collect_result` nodes. The Supervisor emits a structured `RoutingDecision` choosing one specialist; it does not compose the answer. Each specialist is a LangGraph ReAct agent with LangChain `StructuredTool` bindings that call existing Python services.

Bill Analysis tools: `calculate_bill`, `get_latest_confirmed_bill`, `compare_saved_bills`, and `analyze_saved_usage`. Energy Insights tools: `get_energy_recommendations`, `predict_consumption`, and `estimate_future_bill`. `calculate_submitted_values` is conditionally defined when `calculation_inputs` are supplied, but the active `/api/assistant/chat` route passes `calculation_inputs=None`; it is not bound for this endpoint.

The graph collects the current-turn answer, actual `ToolMessage` names, workflow status, and safe error information. If a bill/history question needs verification but no relevant tool runs, it returns a partial unverified response instead of a personalized result presented as verified. Workflow failures are normalized to HTTP 503 with safe metadata; exception details remain in server logs.

## Persistence and trust boundaries

The default bill database is `backend/data/bill_history.sqlite3`; tables include `connections`, `connection_identifiers`, and `bill_records`. Foreign keys and a connection/period uniqueness constraint preserve assignment and duplicate-period rules. A separate `backend/data/assistant_memory.sqlite3` is used by LangGraph's SQLite checkpointer and can be configured with `WATTWISE_ASSISTANT_MEMORY_PATH`. Checkpoints are keyed by UUID v4 `thread_id`. Clearing a thread deletes its checkpoints, not its bills.

Confirmed bill details and saved history have separate assistant consent controls. Confirmed bill fields are allowlisted before reaching the graph. History tools require consent and a selected connection. The agents must ground bill/history facts in tool results and must not invent rates, taxes, tariffs, provider rules, or unsupported usage claims. Predictions and future amounts are estimates, not guarantees or official utility calculations.

PDF reports are generated on request and returned as response bytes; the report service does not retain a report file. Streamlit code remains under `backend/legacy_streamlit/` as a legacy interface; the root web application is React.

## Runtime and primary flows

The documented local setup runs Vite on port 5173 and FastAPI on port 8001, with Vite proxying `/api`. OCR needs its local PDF/OCR dependencies; the assistant needs its configured Groq integration.

1. **Bill capture:** React uploads a supported PDF/JPG/JPEG/PNG to `POST /api/bills/read`; backend validation and extraction return candidates and warnings; the user reviews and confirms values before `POST /api/bills` saves them.
2. **Saved bill analysis:** The selected connection scopes history reads; services generate summaries, comparisons, recommendations, predictions, or estimates from confirmed records and user-supplied inputs.
3. **Assistant:** React sends a question, UUID v4 thread, connection, and consent flags to `POST /api/assistant/chat`; FastAPI validates and sanitizes context; LangGraph restores the checkpoint, routes to one specialist, invokes tools/services, collects the answer and actual tool metadata, persists state, and returns `AssistantResponse`.
4. **PDF report:** The UI requests a report for a saved bill; the backend builds PDF bytes from validated saved data and returns them for download.

Loading, empty history, validation, connection-scope, insufficient prediction history, local API, and model-configuration failures have explicit handling in the relevant UI/API paths.
