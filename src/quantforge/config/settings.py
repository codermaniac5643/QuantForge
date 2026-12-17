# src/quantforge/config/settings.py

from pathlib import Path

from pydantic_settings import BaseSettings
from pydantic import Field, field_validator

PROJECT_ENV = Path(__file__).resolve().parents[3] / ".env"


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

    # --- Single sign-on through the central OAuth/OIDC server (optional: all four, or none) ---
    sso_issuer: str | None = Field(default=None, description="The central server's address, e.g. http://localhost:3000 "
                                                              "(must equal its PUBLIC_BASE_URL)")
    sso_client_id: str | None = Field(default=None, description="client id this app was registered with")
    sso_client_secret: str | None = Field(default=None, description="client secret (shown once at registration)")
    sso_redirect_uri: str | None = Field(
        default=None,
        description="Must equal the registered redirect URI, e.g. http://127.0.0.1:8765/api/auth/sso/callback",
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
        # The project's own .env first, then one in the folder the command runs from (which wins). A person's private
        # workspace folder has no .env of its own, and commands run there must still find the database and keys.
        "env_file": (str(PROJECT_ENV), ".env"),
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
    }


# Single shared instance — imported everywhere that needs settings
settings = Settings()