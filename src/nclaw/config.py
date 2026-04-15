"""Environment-based configuration loaded from .env."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    # --- Anthropic ---
    anthropic_api_key: str = os.environ.get("ANTHROPIC_API_KEY", "")

    # --- Slack (Socket Mode) ---
    slack_bot_token: str = os.environ.get("SLACK_BOT_TOKEN", "")
    slack_app_token: str = os.environ.get("SLACK_APP_TOKEN", "")

    # --- Microsoft Graph (Outlook mail + calendar) ---
    # App (client) ID from Azure Portal → App registrations.
    ms_client_id: str = os.environ.get("MS_CLIENT_ID", "")
    # Tenant ID for your company. Use "common" for multi-tenant/personal,
    # "consumers" for outlook.com, or your org's tenant GUID for work accounts.
    ms_tenant_id: str = os.environ.get("MS_TENANT_ID", "common")

    # --- Local storage ---
    data_dir: str = os.environ.get("NCLAW_DATA_DIR", "./data")


config = Config()
