"""Settings loaded from environment variables (and a local .env file)."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    """Raised when a required setting is missing."""


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    telegram_chat_id: str
    anthropic_api_key: str
    db_path: Path
    anthropic_model: str = "claude-haiku-5-5"
    profile_path: Path = Path("profile/profile.md")
    max_llm_calls_per_day: int = 1000
    llm_monthly_budget_usd: float = 10.0
    gmail_address: str = ""
    gmail_app_password: str = ""

    @property
    def email_alerts_enabled(self) -> bool:
        return bool(self.gmail_address and self.gmail_app_password)

    def require(self, *names: str) -> None:
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            env_names = ", ".join(n.upper() for n in missing)
            raise ConfigError(f"Missing settings in .env: {env_names}")


def load_settings(env_file: Path | None = None) -> Settings:
    # Real environment variables win over .env, so Docker/VPS can override.
    load_dotenv(env_file or Path.cwd() / ".env", override=False)
    return Settings(
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(),
        db_path=Path(os.getenv("DB_PATH", "data/offers.db")),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5").strip(),
        profile_path=Path(os.getenv("PROFILE_PATH", "profile/profile.md")),
        max_llm_calls_per_day=int(os.getenv("MAX_LLM_CALLS_PER_DAY", "1000")),
        llm_monthly_budget_usd=float(os.getenv("LLM_MONTHLY_BUDGET_USD", "10")),
        gmail_address=os.getenv("GMAIL_ADDRESS", "").strip(),
        gmail_app_password=os.getenv("GMAIL_APP_PASSWORD", "").strip(),
    )
