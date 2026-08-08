"""Application configuration loaded from environment / .env file."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BASE_DIR / "uploads"
CREDENTIALS_DIR = BASE_DIR / "credentials"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # LLM / Vision
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    # Self-hosted Ollama — used as a Gemini fallback, or on its own.
    ollama_base_url: str = ""
    ollama_model: str = ""
    # auto | gemini | ollama.  "auto" = Gemini first, Ollama when it fails.
    llm_provider_mode: str = "auto"

    # Email
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from_name: str = "MedAssist AI"
    reminder_email: str = ""

    # Google Calendar
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/google/callback"

    # App
    timezone: str = "Asia/Kolkata"
    database_url: str = "sqlite:///./medassist.db"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def ollama_configured(self) -> bool:
        return bool(self.ollama_base_url and self.ollama_model)

    @property
    def llm_provider(self) -> str:
        """Which backend actually serves requests, given keys and mode."""
        mode = (self.llm_provider_mode or "auto").strip().lower()
        if mode == "ollama" and self.ollama_configured:
            return "ollama"
        if mode == "gemini" and self.gemini_api_key:
            return "gemini"

        if self.gemini_api_key:
            # Gemini leading, with the self-hosted box catching quota errors.
            return "gemini+ollama" if self.ollama_configured else "gemini"
        if self.ollama_configured:
            return "ollama"
        if self.openai_api_key:
            return "openai"
        return "none"

    @property
    def email_configured(self) -> bool:
        return bool(self.smtp_user and self.smtp_password)


@lru_cache
def get_settings() -> Settings:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
    return Settings()


settings = get_settings()
