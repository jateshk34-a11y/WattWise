# WattWise architecture

```mermaid
flowchart LR
  U[Browser] --> R[React + Vite]
  R -->|JSON, multipart, PDF| F[FastAPI]
  F -->|chat request| G[LangGraph StateGraph]
  G --> S[backend/services]
  S --> D[(Existing SQLite bill_records)]
  S --> O[Local OCR / PDF generation]
  G -->|sanitized response context| L[Configured Groq + LangChain]
```

The React client is served from `frontend/`. FastAPI routes and schemas live in
`backend/app/`; calculations, OCR, database access, analytics, and report
generation live in `backend/services/`. The retained Streamlit app, pages, and
UI tests are grouped in `backend/legacy_streamlit/`. Both interfaces use the
same backend services and the SQLite file lives in `backend/data/`.

The assistant workflow in `backend/agent/` is a request-scoped LangGraph
`StateGraph`. It routes bill explanations, calculations, recommendations, usage
analysis, future estimates, and general questions through existing backend
services. Saved bill details and history are loaded only with the corresponding
explicit consent; no graph checkpointer persists conversation or bill data.
Groq responses use LangChain's existing integration and receive only sanitized
confirmed values or summaries. OCR remains local. Consumption prediction is
the established average of the latest three consecutive confirmed months;
there is no trained model.
