from pathlib import Path
import os

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATABASE_PATH = Path(os.getenv("WATTWISE_DATABASE_PATH", PROJECT_ROOT / "data" / "bill_history.sqlite3"))
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

