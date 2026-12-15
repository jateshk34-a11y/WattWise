"""Load and validate private WattWise configuration."""

from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"


class GroqConfigurationError(ValueError):
    """Raised when required Groq settings are missing or invalid."""


@dataclass(frozen=True)
class GroqSettings:
    api_key: str = field(repr=False)
    model: str


def load_groq_settings(*, env_file: Path | None = None) -> GroqSettings:
    """Load the Groq API key from .env without overriding shell values."""
    load_dotenv(dotenv_path=env_file or ENV_FILE, override=False)

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    model = os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL).strip()

    if not api_key or api_key.lower().startswith("your_"):
        raise GroqConfigurationError(
            "Missing GROQ_API_KEY. Set it in the project .env file; "
            "do not paste API keys into chat."
        )
    if not model or model.lower().startswith("your_"):
        raise GroqConfigurationError(
            "GROQ_MODEL is empty or a placeholder. Set it to a model available "
            "to your Groq account."
        )

    return GroqSettings(api_key=api_key, model=model)
