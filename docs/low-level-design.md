# WattWise Low-Level Design

**Status:** As-built implementation detail for the current React and FastAPI application.

## 1. Frontend structure and routes

`frontend/src/main.jsx` mounts `App` inside `BrowserRouter` and imports `styles/main.css`. `App.jsx` wraps the routes in `ConnectionProvider` and the shared `Shell`.

| Route | Implemented component/content |
|---|---|
| `/` | Dashboard: connection-scoped summary, KPI cards, usage chart, and recent bills. |
| `/bills` | Bill Management: reader, calculator, saved history, and comparison sections stacked on one page. |
| `/connections` | `ConnectionsPage`: connections, identifiers, details, assignment, and deletion confirmation. |
| `/insights` | Insights page with Analytics, Recommendations, Consumption prediction, and Future bill estimate tabs. |
| `/reports` | PDF report downloads for saved bills in the selected connection. |
| Other paths | Fall back to Dashboard. |

`ConnectionContext.jsx` loads connections and persists the selected ID in `localStorage`. `Assistant.jsx` opens a floating chat panel. Its current visible messages are React state; the UUID v4 thread ID is stored in `sessionStorage`. `Charts.jsx` contains Recharts visualizations; `services/api.js` centralizes Axios requests and error conversion.

## 2. API routes used by the UI

All routes use the `/api` prefix. The full route definitions are in `backend/app/api/routes/api.py`; Pydantic models are in `backend/app/schemas/api.py`.

| UI operation | Endpoint |
|---|---|
| Dashboard | `GET /api/dashboard?connection_id=...` |
| Upload/extract bill | `POST /api/bills/read` with a multipart file |
| Save/list/detail/delete bill | `POST/GET /api/bills`, `GET /api/bills/{bill_id}`, `DELETE /api/bills/{bill_id}` |
| Calculate/compare | `POST /api/bills/calculate`, `POST /api/bills/compare` |
| Connections/matching | `GET/POST /api/connections`, `GET /api/connections/match`, `GET/PATCH/DELETE /api/connections/{connection_id}` |
| Unassigned/assignment | `GET /api/connections/unassigned-bills`, `POST /api/bills/{bill_id}/connection` |
| Insights | `GET /api/analytics`, `GET /api/recommendations`, `POST /api/predictions/consumption`, `POST /api/bills/estimate` |
| Reports | `GET /api/reports/{report_id}/pdf` |
| Assistant | `POST /api/assistant/chat`, `DELETE /api/assistant/threads/{thread_id}` |

## 3. Bill extraction, storage, and domain services

### Upload, review, and save

1. `Bills` in `frontend/src/App.jsx` posts the selected file to `/api/bills/read`.
2. The route invokes `backend/services/bill_reader.py`. Current limits are 10 MB, 20 PDF pages, and 25 million image pixels; supported extensions are PDF, JPG/JPEG, and PNG. PDF parsing and OCR run locally in the backend environment.
3. Candidate values, confidence/verification information, warnings, and extracted text are returned for review. The UI permits edits and presents connection matches and assignment warnings.
4. The user confirms the relevant bill identifier, chooses or creates a connection, and submits confirmed values.
5. `SaveBillRequest` is validated, then `save_confirmed_bill` writes to SQLite. Optional and extra values are retained only when allowed and user-confirmed. Duplicate periods for an assigned connection are rejected.

The bill-history tables are `connections`, `connection_identifiers`, and `bill_records`. A bill record includes period, kWh, optional charge fields, creation timestamp, connection foreign key, and allowlisted extra fields serialized as JSON. Typed identifiers are normalized for matching.

### Calculation, comparison, analytics, and reports

`POST /api/bills/calculate` validates `BillCalculationRequest` and calls `services/calculator.py` with entered units, rate, fixed charges, taxes, and adjustments. `POST /api/bills/compare` validates `CompareRequest`, retrieves bills in scope, and calls `services/bill_comparison.py`; absent values remain unavailable.

`data_analyzer.py` produces observed trends, changes, missing periods, and yearly summaries. `recommendations.py` returns rule-based personalized observations when its history conditions are met and separately labeled general suggestions. `predictor.py` uses the latest three consecutive confirmed periods to estimate next-period consumption; it reports insufficient history otherwise. `future_bill.py` uses that estimate and user-entered rate/optional charges. Neither output is guaranteed or an official provider calculation.

`pdf_report.py` builds report bytes in memory from validated/allowlisted saved bill information. The route streams the bytes; it does not retain a report file.

## 4. Assistant API contract and validation

`Assistant.jsx` sends a question, UUID v4 `thread_id`, up to 20 prior UI messages, selected `connection_id`, and bill/history consent flags. When bill consent is enabled, it fetches saved bills and provides only the latest allowlisted bill fields; raw uploaded OCR text is not sent. The API validates the supplied connection and consent scope, sanitizes the bill fields, and calls `execute_assistant_request`.

`AssistantRequest` contains a nonblank question (up to 4,000 characters), UUID v4 thread ID, at most 20 conversation messages, optional bill/context fields, consent flags, and optional positive connection ID. The schema declares calculation-result and historical-context values, but the current route does not forward them to the graph. `AssistantResponse` contains answer, selected agent, actually executed tool names, workflow status, thread ID, and optional error.

Workflow/model errors are normalized to HTTP 503 with safe metadata; request validation and missing-connection errors retain their HTTP status. The route passes `calculation_inputs=None`, so the conditionally defined `calculate_submitted_values` tool is not bound through `/api/assistant/chat`.

## 5. LangGraph state, routing, and tool bindings

`backend/agent/supervisor.py` defines:

- `RoutingDecision`: `agent` is `bill_analysis` or `energy_insights`; `rationale` is limited to 240 characters.
- `AssistantState`: `messages` merged with `add_messages`; optional `selected_agent`; `executed_tools` merged with `operator.add`; optional `workflow_status`, `answer`, and `error`.
- Graph edges: `START` → `supervisor` → one selected agent → `collect_result` → `END`. The Supervisor uses structured output and up to the last 12 messages to route. It does not answer the user.
- Each specialist is created with `create_react_agent`. `collect_result` extracts the current-turn answer and actual `ToolMessage.name` values. Tool failures are reflected in partial/failed status; factual bill/history questions without relevant tool execution receive a safe unverified response.

| Agent | Actual tool | Arguments / gating | Connected implementation |
|---|---|---|---|
| Bill Analysis | `calculate_bill` | kWh, per-unit rate, fixed charges, taxes, adjustments | `services.calculator.calculate_bill` |
| Bill Analysis | `get_latest_confirmed_bill` | No model arguments; bill consent required | Returns allowlisted, request-scoped confirmed bill fields; does not query SQLite. |
| Bill Analysis | `compare_saved_bills` | Previous/current periods; history consent and selected connection | `bill_history.list_bill_records` + `bill_comparison.compare_bills` |
| Bill Analysis | `analyze_saved_usage` | No model arguments; history consent and selected connection | `bill_history.list_bill_records` + `data_analyzer.analyze_consumption` |
| Energy Insights | `get_energy_recommendations` | No model arguments; history consent and selected connection | `bill_history.list_bill_records` + `recommendations.generate_recommendations` |
| Energy Insights | `predict_consumption` | No model arguments; history consent and selected connection | `bill_history.list_bill_records` + `predictor.predict_next_month_consumption` |
| Energy Insights | `estimate_future_bill` | User-provided per-unit rate and optional charges; history consent and selected connection | Saved history + predictor + `future_bill.estimate_future_bill` |

`calculate_submitted_values` is only created when `build_tools` receives nonempty `calculation_inputs`. The active assistant API passes `None`, so this conditional tool is not bound on that request path.

## 6. Conversation checkpoint lifecycle

`backend/app/main.py` creates `langgraph.checkpoint.sqlite.SqliteSaver` during FastAPI lifespan and calls `setup()`. The default checkpoint file is `backend/data/assistant_memory.sqlite3`, configurable with `WATTWISE_ASSISTANT_MEMORY_PATH`; it is separate from the bill-history database. `execute_assistant_request` reads prior graph state using the UUID v4 `thread_id`, invokes the graph with the same ID, and the checkpointer persists graph state. The browser keeps the ID in session storage. The UI does not fetch/replay old checkpoint messages after a new page state; Clear calls the delete-thread endpoint and rotates the ID.

```mermaid
sequenceDiagram
  actor User
  participant UI as React Assistant
  participant API as FastAPI
  participant Graph as LangGraph Supervisor
  participant Agent as Selected specialist
  participant Tool as LangChain tool
  participant Service as WattWise service
  participant Store as Bill/checkpoint SQLite
  User->>UI: Submit question and consent choices
  UI->>API: Question, thread_id, connection, consent, optional bill
  API->>API: Validate request scope and sanitize consented bill fields
  API->>Graph: execute_assistant_request
  Graph->>Store: Read checkpoint by thread_id
  Graph->>Graph: Structured route decision
  Graph->>Agent: Bill Analysis or Energy Insights
  Agent->>Tool: Invoke relevant bound tool
  Tool->>Service: Call existing deterministic service
  Service->>Store: Read saved records if needed
  Store-->>Service: Confirmed bill records
  Service-->>Tool: Service result
  Tool-->>Agent: Tool observation
  Agent-->>Graph: Messages and answer
  Graph->>Store: Persist state under the same thread_id
  Graph-->>API: Answer, selected agent, actual tools, status
  API-->>UI: AssistantResponse JSON or normalized error
  UI-->>User: Render answer and route/tool metadata
```

## 7. Responsive design and error states

`styles/main.css` provides the navy sidebar, light background, white cards, blue controls, and gold active-state accent. Desktop uses a fixed sidebar. At 1,000 px and below, gutters and grids reduce and paired cards stack; at 650 px and below, the sidebar becomes a top region with horizontally scrollable links, the page is full width, and form fields stack. The body has a 320 px minimum width; tables scroll inside `.table-wrap`.

UI/API states include file validation or extraction errors, identifier mismatch, missing connection, duplicate billing period, API/model failures, empty history, and insufficient/nonconsecutive prediction history. Loading and assistant clear-thread errors are also surfaced.
