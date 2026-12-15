# Backend

The primary backend is the FastAPI application configured in [`app/main.py`](app/main.py). From the repository root, install `backend/requirements.txt` and run:

```powershell
backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8001
```

The API initializes the local SQLite database at startup. See the root [README](../README.md) for environment setup, frontend instructions, API routes, and database configuration. The optional retained Streamlit interface is under `legacy_streamlit/`.
