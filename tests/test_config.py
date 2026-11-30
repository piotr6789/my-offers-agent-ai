import pytest

from offers_agent.config import ConfigError, load_settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "ANTHROPIC_API_KEY", "DB_PATH"):
        monkeypatch.delenv(name, raising=False)


def test_settings_are_read_from_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=tok\nTELEGRAM_CHAT_ID=42\nDB_PATH=x/y.db\n")

    s = load_settings(env)

    assert s.telegram_bot_token == "tok"
    assert s.telegram_chat_id == "42"
    assert s.db_path.as_posix() == "x/y.db"


def test_require_reports_missing_names(tmp_path):
    s = load_settings(tmp_path / "missing.env")

    with pytest.raises(ConfigError, match="TELEGRAM_CHAT_ID"):
        s.require("telegram_chat_id")
