"""Environment-based configuration loaded from .env."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    anthropic_api_key: str = os.environ.get("ANTHROPIC_API_KEY", "")

    slack_bot_token: str = os.environ.get("SLACK_BOT_TOKEN", "")
    slack_app_token: str = os.environ.get("SLACK_APP_TOKEN", "")

    email_address: str = os.environ.get("EMAIL_ADDRESS", "")
    email_app_password: str = os.environ.get("EMAIL_APP_PASSWORD", "")
    email_imap_host: str = os.environ.get("EMAIL_IMAP_HOST", "imap.gmail.com")
    email_imap_port: int = int(os.environ.get("EMAIL_IMAP_PORT", "993"))

    data_dir: str = os.environ.get("NCLAW_DATA_DIR", "./data")


config = Config()
