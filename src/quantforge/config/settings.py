# src/quantforge/config/settings.py

from pydantic_settings import BaseSettings
from pydantic import Field, field_validator

class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.
    Validated at startup — missing required values raise an error immediately.
    """

    # --- Database ---
    database_url: str = Field(
        ...,
        description="PostgreSQL connection string",
    )

    @field_validator("database_url")
    @classmethod
    def _driver_name(cls, value: str) -> str:
        # Hosts (Render, Heroku) hand out "postgres://", which SQLAlchemy 2 no longer accepts.
        return "postgresql://" + value[len("postgres://"):] if value.startswith("postgres://") else value

    # --- LLM ---
    openrouter_api_key: str | None = Field(
        default=None,
        description="OpenRouter API key for LLM access (a person may bring only an OpenAI key)",
    )

    openai_api_key: str | None = Field(
        default=None,
        description="OpenAI API key for direct access (optional — alternative to OpenRouter)",
    )

    # --- Upstox (live prices; optional until you run `quantforge prices`) ---
    upstox_api_key: str | None = Field(default=None, description="Upstox app API key (client id)")
    upstox_api_secret: str | None = Field(default=None, description="Upstox app API secret")
    upstox_redirect_uri: str | None = Field(
        default=None,
        description="Must equal the redirect URL registered in the Upstox app, e.g. http://127.0.0.1:8000/callback",
    )

    # --- Research Sources ---
    # Optional — arXiv and OpenAlex need no key
    # Crossref polite pool accepts an email for higher rate limits
    crossref_mailto: str | None = Field(
        default=None,
        description="Email for Crossref polite pool (optional)",
    )

    # --- Environment ---
    quantforge_env: str = Field(
        default="development",
        description="Runtime environment: development | production",
    )
    log_level: str = Field(
        default="INFO",
        description="Logging level: DEBUG | INFO | WARNING | ERROR",
    )

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
    }


# Single shared instance — imported everywhere that needs settings
settings = Settings()