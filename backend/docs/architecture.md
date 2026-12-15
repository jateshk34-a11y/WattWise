# WattWise architecture

```mermaid
flowchart TD
  Browser --> React[React + Vite]
  React -->|assistant request + thread UUID + consent flags| API[FastAPI]
  API --> Supervisor[LangGraph Supervisor\nstructured routing decision]
  Supervisor -->|bill question| BillAgent[Bill Analysis ReAct Agent]
  Supervisor -->|energy question| InsightAgent[Energy Insights ReAct Agent]
  BillAgent --> BillTools[LangChain tools]
  InsightAgent --> InsightTools[LangChain tools]
  BillTools --> Services[Existing deterministic services]
  InsightTools --> Services
  Services --> Bills[(bill_history.sqlite3)]
  API --> Checkpointer[SqliteSaver checkpointer]
  Checkpointer --> Memory[(assistant_memory.sqlite3)]
  Services --> OCR[Local OCR and PDF generation]
```

The React client is served from `frontend/`. FastAPI routes and schemas live in
`backend/app/`; calculations, OCR, database access, analytics, and report
generation live in `backend/services/`. The retained Streamlit app, pages, and
UI tests are grouped in `backend/legacy_streamlit/`. The UI tests use the same
backend services. The two local SQLite files live in `backend/data/`.

The API's Supervisor is a LangGraph node that asks the configured chat model for
a structured routing decision. It delegates to either the Bill Analysis Agent
or Energy Insights Agent. Each specialist is a LangGraph ReAct subgraph with
LangChain tools wrapping the existing calculator, saved bill history,
comparison, usage analyzer, recommendations, predictor, and future bill
estimator. The tools own arithmetic and data retrieval; the LLM explains tool
results. Tool calls that would read bill history require the user's history
consent. Current bill fields require bill consent, and the request sanitizer
allowlists confirmed values while discarding identifiers and raw OCR text.

A SQLite checkpointer stores chat messages under a client-generated UUID v4
thread ID. The React client keeps that ID in tab-scoped session storage so a
conversation continues after navigation or reload. Clear Conversation deletes
the associated checkpoints. Stored chat memory persists locally until cleared;
this local app has no login/account identity layer, so isolation is by random
thread UUID. Questions are scrubbed for emails and common bill identifiers
before they enter memory. No request is made merely by opening the assistant.

The legacy Streamlit assistant continues using its deterministic Python
workflow for compatibility. Consumption prediction is the arithmetic mean of
the latest three consecutive confirmed months; no trained ML model is used.
