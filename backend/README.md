# WattWise

WattWise is an electricity bill management app. The React + Vite client uses a FastAPI backend. The previous Streamlit interface remains available as an optional fallback.

## Root structure

```text
WattWise/
├── frontend/
├── backend/
├── .env
├── .env.example
└── .gitignore
```

Project-specific support files stay under `backend/`: `app/` contains the API, `services/` contains bill and OCR logic, `agent/` contains assistant workflows, and `tests/` contains Python tests. `data/`, `test-bills/`, `docs/`, `archive/`, and `legacy_streamlit/` also live there. `agent/supervisor.py` is the LangGraph-backed API assistant; the Streamlit fallback retains its deterministic local workflow.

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

Open `http://127.0.0.1:5173`. Vite proxies `/api` to FastAPI on port 8001.

## Fresh setup

```powershell
py -3.13 -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
cd frontend
npm install
```

## Assistant routing and memory

The API assistant starts with a model-routed LangGraph Supervisor, which selects either the Bill Analysis Agent or Energy Insights Agent. Each specialist is a LangGraph ReAct sub-agent with LangChain tools that call the existing deterministic calculator, bill-history, comparison, analytics, recommendation, prediction, and estimate services. Calculation and tariff values are never invented by the model. The API response includes the selected agent, tools actually called, status, and thread UUID; the React drawer displays that returned metadata.

The checkpointer stores chat state in `backend/data/assistant_memory.sqlite3` by default. Set `WATTWISE_ASSISTANT_MEMORY_PATH` to use another local path. The React app creates a UUID v4 per browser tab and sends it as the conversation thread ID; requests with the same ID continue the saved conversation, while different IDs stay separate. Clear conversation deletes that thread's checkpoints. Memory is retained locally until cleared or the SQLite file is removed. The local app does not authenticate user accounts, so thread isolation is by unguessable per-tab UUID rather than account identity.

Raw OCR text and bill identifier fields are not passed to assistant tools. Bill details and saved history are available to tools only with their corresponding consent; questions are scrubbed for common identifiers before persistent checkpointing. The existing Streamlit fallback still uses the legacy deterministic workflow and does not show supervisor routing metadata.

## Data and configuration

The bill database is `backend/data/bill_history.sqlite3`; assistant memory is stored separately in `backend/data/assistant_memory.sqlite3`. OCR sample images are in `backend/test-bills/`. Configure local secrets in the root `.env`; use `.env.example` as a template. `.env` is ignored by Git.

## Checks

```powershell
backend\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
cd frontend
npm test
npm run build
npm run test:e2e
```

Architecture and feature notes are in `backend/docs/`.
