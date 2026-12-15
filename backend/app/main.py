import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.sqlite import SqliteSaver

from .api.routes.api import router
from .core.config import DATABASE_PATH, PROJECT_ROOT
from backend.services.bill_history import initialize_database

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
ASSISTANT_MEMORY_PATH = Path(
    os.getenv("WATTWISE_ASSISTANT_MEMORY_PATH", PROJECT_ROOT / "data" / "assistant_memory.sqlite3")
)


@asynccontextmanager
async def lifespan(application: FastAPI):
    initialize_database(DATABASE_PATH)
    ASSISTANT_MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(ASSISTANT_MEMORY_PATH)) as checkpointer:
        checkpointer.setup()
        application.state.assistant_checkpointer = checkpointer
        yield


app = FastAPI(
    title="WattWise API",
    version="1.0.0",
    description="Local electricity bill management API",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)
app.include_router(router)
