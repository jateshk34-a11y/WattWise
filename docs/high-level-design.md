# WattWise High Level Design

**Status:** As-built system design

## Context and components

```mermaid
flowchart LR
  User[Consumer] --> UI[React + Vite browser UI]
  UI -->|JSON, multipart, PDF| API[FastAPI]
  API --> S[Domain services]
  S --> DB[(Local SQLite)]
  S --> OCR[Local OCR / PDF parsing]
  S --> PDF[On-demand PDF generation]
  API --> G[LangGraph request-scoped workflow]
  G --> S
  G -->|sanitized consented context| L[Configured Groq / LangChain]
```

### Frontend

`frontend/` contains the React/Vite UI. `App.jsx` composes shared navigation, connection selector, routes, dashboard, bill workflow, insights, predictions, and estimates. `ConnectionContext.jsx` shares selected connection state. `ConnectionsPage.jsx` owns connection workflows. `Charts.jsx` renders Recharts visuals. `Assistant.jsx` owns the launcher/chat panel and consent controls. `services/api.js` centralizes API calls/errors.

### API and services

`backend/app/main.py` initializes FastAPI/database. `app/api/routes/api.py` validates scope, invokes services, maps errors, and returns JSON/PDF responses. `app/schemas/api.py` defines Pydantic models. `backend/services/` contains OCR, validation, calculation, SQLite persistence, analytics, prediction, recommendations, comparison, estimates, PDF, and assistant-context logic.

### Assistant

`backend/agent/` compiles a typed, request-scoped LangGraph StateGraph. It validates input, classifies/routes intent, calls a deterministic service or general-answer path, then generates a response. No graph checkpointer persists conversation state. Consent gates control whether sanitized confirmed bill/history context is built server-side.

### Persistence and processing

SQLite stores connection, typed identifier, and confirmed bill records. Uploads are processed locally and are not stored as records. Reports are generated on demand and streamed without retention. Migrations preserve existing history and do not guess which connection owns a legacy record.

## Runtime topology

In documented development setup, Vite serves port 5173 and proxies `/api` to FastAPI on port 8001. FastAPI uses the configured local SQLite file. Optional model integration uses local environment configuration. Streamlit remains a legacy UI using the same service layer/database.

## Primary flows

1. **Bill OCR:** Browser multipart upload → size/type validation → local extraction → candidate fields → user review/confirmation → allowlisted confirmed values saved to SQLite.
2. **Insights:** Selected connection → scoped history read → deterministic service → JSON response → cards/charts. No missing value is fabricated.
3. **Estimate:** Prediction → user-entered rate/optional charges → Python estimate service → approximate result plus assumptions.
4. **Assistant:** Question/consent → API connection validation → graph intent route → domain service/context → configured model with allowed sanitized data → response; no persistence.
5. **Report:** Existing bill and applicable history → Python PDF generation → streamed PDF response.

## Design decisions and trust boundaries

- Domain calculations remain in Python so UI and assistant use the same numeric rules.
- OCR values are untrusted until user-confirmed.
- API schemas and domain services validate user data before storage/calculation.
- Assistant provider is an external boundary; errors are normalized to HTTP 503 and details remain in server logs.
- Assistant receives only context explicitly consented to and built server-side; model output is explanatory, not a numeric authority.
- SQLite foreign keys and scoped unique index enforce ownership and duplicate-period rules.

## Failure states

The client/API handles no connection selected, no saved bills, insufficient prediction history, invalid/oversized documents, invalid values, duplicate periods, unavailable local API/database, and unavailable assistant provider.
