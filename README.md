# WattWise

WattWise is a local electricity bill analysis application with a React and Vite frontend, a FastAPI backend, and a LangGraph-powered assistant. The backend processes uploaded bill documents locally, stores user-confirmed bill details in SQLite, and exposes analysis and reporting endpoints.

## Features in the codebase

- Extract candidate fields from uploaded electricity bills for review.
- Manage connections and confirmed bill history.
- Calculate bills, compare periods, analyze usage, and generate recommendations and future estimates.
- Generate downloadable PDF reports.
- Route assistant questions through a request-scoped LangGraph workflow.

## Technology

- Frontend: React 18, Vite, React Router, Axios, and Recharts
- Backend: Python, FastAPI, Pydantic, and SQLite
- Assistant: LangGraph, LangChain, and optional Groq model access
- Document processing: Tesseract OCR, Pillow, pypdf, and pypdfium2

## Repository layout

```text
WattWise/
├── backend/
│   ├── agent/                 # LangGraph workflow, state, prompts, and nodes
│   ├── app/                   # FastAPI app, routes, configuration, and schemas
│   ├── legacy_streamlit/      # Retained optional Streamlit interface
│   ├── services/              # OCR, SQLite, calculations, analytics, reports
│   ├── tests/                 # Backend unit and API tests
│   └── requirements.txt
├── docs/                      # Product, technical, and design documentation
├── frontend/
│   ├── src/                   # React application
│   ├── e2e/                   # Browser QA script
│   └── package.json
├── .env.example
└── .gitignore
```

## Requirements

- Python 3.10 or newer
- Node.js and npm
- Tesseract OCR installed and available on `PATH` for OCR of image-based bills
- A Groq API key only if you want to use the assistant's model-backed responses

## Configure the environment

From the repository root, create a private backend configuration file:

```powershell
Copy-Item .env.example .env
```

Set `GROQ_API_KEY` in `.env` to enable the assistant. `GROQ_MODEL` defaults to the model shown in the example; choose a model available to your Groq account if needed. Never commit `.env` or paste a real key into source code.

The optional `WATTWISE_DATABASE_PATH` environment variable selects the SQLite file. By default, the API creates `backend/data/bill_history.sqlite3` at startup. The frontend uses `/api` by default and Vite proxies it to `http://127.0.0.1:8001`. To change the frontend API base, copy `frontend/.env.example` to `frontend/.env` and set `VITE_API_BASE_URL`. To change the Vite proxy target, set `WATTWISE_API_URL` in the shell before starting Vite.

## Install and run locally

### Backend

Run from the repository root in PowerShell:

```powershell
py -3 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install --upgrade pip
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8001
```

The API is at `http://127.0.0.1:8001`; interactive OpenAPI documentation is at `http://127.0.0.1:8001/docs`. Startup initializes the SQLite tables and indexes. No database file or bill data is included in this repository.

### Frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173`. The Vite development server forwards `/api` requests to the backend on port 8001.

### Database

The database schema is created and updated by `backend/services/bill_history.py` when the API starts. It contains connection, connection identifier, and bill record tables. Set `WATTWISE_DATABASE_PATH` to an absolute path if you want the local database stored elsewhere. The database is local application data and is excluded from Git.

## API overview

All application routes use the `/api` prefix. The API includes:

- Health and metadata: `/health`, `/openapi-info`
- Connections: `/connections` and connection detail, matching, bill, analytics, and prediction routes
- Bills: read/upload, list/save/delete, demo creation, calculation, comparison, assignment, and estimation routes
- Insights: `/dashboard`, `/analytics`, `/recommendations`, and `/predictions/consumption`
- Reports: `/reports/{report_id}/pdf`
- Assistant: `/assistant/chat`

See `/docs` while the backend is running for request schemas and response details.

## LangGraph assistant workflow

`backend/agent/graph.py` compiles the request-scoped `StateGraph`. It validates input, classifies the question, routes it to bill analysis, calculation, recommendations, usage analysis, future estimate, general electricity, or general-question handling, then builds a response. Relevant deterministic work uses the existing backend services. Model-backed assistant responses require valid Groq configuration. Consent flags control whether confirmed bill details or history are included in assistant context; the workflow has no persistent graph checkpointer.

Example prompts:

- “Summarize my recent electricity usage.”
- “Explain the change between these two bills.”
- “What could I do to reduce my electricity consumption?”
- “Estimate my next bill using this per-unit rate.”

Prompts about saved bill data require selecting a connection and granting the relevant in-app consent.

## Tests and build checks

Run these from the repository root unless noted:

```powershell
backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
cd frontend
npm test
npm run build
npm run test:e2e
```

The browser QA script may require a locally available browser in addition to the dependencies above.

## Screenshots

Screenshots are not included yet. Add reviewed, non-sensitive screenshots here when available.

- Dashboard: *placeholder*
- Bill analysis: *placeholder*
- Assistant: *placeholder*

## Documentation

See [`docs/`](docs/) for product requirements, technical requirements, schema notes, and system design. Backend feature and architecture notes are in [`backend/docs/`](backend/docs/).
