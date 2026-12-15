# WattWise Low Level Design

**Status:** As-built implementation detail

## 1. Frontend structure

`main.jsx` mounts `App` under `BrowserRouter` and imports `main.css` followed by `energy-identity.css`. `App` wraps routes in `ConnectionProvider` and the shared `Shell`.

| Route | Component/behavior |
|---|---|
| `/` | Dashboard. |
| `/bills` | Bill Management. |
| `/connections` | `ConnectionsPage`. |
| `/analyze` | `InsightFeaturePage` in analyze mode. |
| `/recommendations` | `InsightFeaturePage` in recommendation mode. |
| `/consumer-prediction` | `InsightFeaturePage` in prediction mode. |
| `/future-bill-estimates` | `FutureBillEstimatesPage`. |
| `/insights` | Redirects to `/analyze`. |
| `/reports` | Redirects to dashboard. |
| Other | Falls back to dashboard. |

The shell manages expanded/collapsed navigation, the shared connection selector, connection errors, page content, footer, and assistant launcher. Connection context owns connections, selected ID, active connection, and loading/error state.

## 2. Frontend/API mapping

- Dashboard: `GET /dashboard`, `GET /analytics`.
- Bill Management: `POST /bills/read`, `POST /bills/calculate`, `GET/POST /bills`, `POST /bills/compare`, bill detail/delete.
- Connections: list/create/detail/update/delete/match, unassigned list, and bill assignment routes.
- Analyze/Recommendations/Prediction: selected connection analytics/recommendations/predictions endpoints.
- Future estimates: prediction request followed by `POST /bills/estimate` with rate and optional charges.
- Assistant: opens locally without a request; sends `POST /assistant/chat` only on submit, with separate consent flags.

## 3. API processing pattern

1. FastAPI parses path/query/body and Pydantic validates structured requests.
2. Connection-specific routes call `require_connection_scope` or validate the referenced connection.
3. Route calls a domain service with validated data and configured DB path.
4. Known domain errors map to HTTP errors (commonly 400, 404, 409, 413, 422, 503).
5. Return JSON, or stream PDF bytes for report requests.

`/api` is the router prefix. Vite proxies `/api` to `WATTWISE_API_URL` or `http://127.0.0.1:8001`.

## 4. Storage operations

### Connection setup

`bill_history._connect` opens SQLite with a 10-second timeout and foreign keys enabled. Initialization creates tables/indexes and performs compatibility migrations with backup. Connection management preserves display identifiers and normalizes matching identifiers.

### Confirmed bill save

1. Require confirmed billing period and consumption.
2. Validate billing period and finite numeric ranges.
3. Copy optional fields only if `verification_status == "user_confirmed"`.
4. Persist extra fields only if allowlisted.
5. Serialize extras as JSON and insert selected `connection_id`.
6. Let partial unique index reject duplicate period for an assigned connection.

### Domain computations

`data_analyzer.py` derives observed summaries/trends. `predictor.py` needs the latest three consecutive confirmed periods and calculates their arithmetic mean. `recommendations.py` distinguishes personal observations and general suggestions. `future_bill.py` computes from predicted usage and user-entered values; blank optional inputs are excluded and identified.

## 5. OCR and PDF

`POST /api/bills/read` reads at most `MAX_UPLOAD_BYTES + 1` to detect over-limit bodies. `bill_reader.py` parses supported document formats locally and returns candidate values plus confidence/verification metadata. Uploaded documents are not inserted into history. `pdf_report.py` generates report bytes; the route returns a `StreamingResponse` and does not retain a report file.

## 6. Assistant graph details

`AgentState` carries question, request conversation history, intent/route, connection ID, DB path, consent flags, optional server-built contexts, tool result, missing information, errors, and answer. Graph edges:

```mermaid
flowchart LR
  Start --> Input
  Input -->|invalid| Respond
  Input -->|valid| Understand --> Router
  Router --> BillAnalysis
  Router --> Calculation
  Router --> Recommendations
  Router --> UsageAnalysis
  Router --> FutureEstimate
  Router --> GeneralElectricity
  Router --> GeneralQuestion
  BillAnalysis --> Respond
  Calculation --> Respond
  Recommendations --> Respond
  UsageAnalysis --> Respond
  FutureEstimate --> Respond
  GeneralElectricity --> Respond
  GeneralQuestion --> Respond
  Respond --> End
```

Intent mapping is explicit; unknown routes fall back to general-question handling. `prompts.py` marks bill data as untrusted content and prohibits guessing values. No checkpointer is configured. Numerical calculations remain in Python services.

## 7. Responsive layout

Desktop main width is calculated from sidebar width/state. The main column is an inline-size query container so grids respond to the width actually available after sidebar consumption. Narrow layouts stack two-column content and reduce metric columns. Flex/grid children use `min-width:0`; long content wraps; shared cards have consistent horizontal/vertical padding. Table overflow is contained within `.table-wrap`.

## 8. Error/empty behavior and checks

The API client maps errors to page messages. Pages have loading and empty states. Insufficient history is a distinct prediction result, not a numeric placeholder. Validation is enforced in browser and server. Backend tests live in `backend/tests/`, frontend tests in `frontend/src/App.test.jsx`, and browser flow in `frontend/e2e/qa.mjs`. Setup/test commands are in `backend/README.md`.
