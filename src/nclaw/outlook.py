"""Microsoft Graph (Outlook) client.

Uses the MSAL device-code flow so you log in once on any device with a
browser, and a refresh-token-backed cache on disk keeps the bot signed in.

Run `nclaw-login` once on the host before starting the Slack bot.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import httpx
import msal

from .config import config

GRAPH_BASE = "https://graph.microsoft.com/v1.0"

# Delegated scopes. `offline_access` is implicit with MSAL public client.
SCOPES: list[str] = [
    "Mail.ReadWrite",
    "Calendars.ReadWrite",
    "User.Read",
]


# --------------------------------------------------------------------------- #
# Token cache
# --------------------------------------------------------------------------- #


def _cache_path() -> Path:
    d = Path(config.data_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d / "ms_token_cache.bin"


def _load_cache() -> msal.SerializableTokenCache:
    cache = msal.SerializableTokenCache()
    p = _cache_path()
    if p.exists():
        cache.deserialize(p.read_text(encoding="utf-8"))
    return cache


def _save_cache(cache: msal.SerializableTokenCache) -> None:
    if cache.has_state_changed:
        _cache_path().write_text(cache.serialize(), encoding="utf-8")


def _authority() -> str:
    tenant = config.ms_tenant_id or "common"
    return f"https://login.microsoftonline.com/{tenant}"


def _build_app(cache: msal.SerializableTokenCache) -> msal.PublicClientApplication:
    if not config.ms_client_id:
        raise RuntimeError("MS_CLIENT_ID is not set (see .env.example).")
    return msal.PublicClientApplication(
        config.ms_client_id,
        authority=_authority(),
        token_cache=cache,
    )


# --------------------------------------------------------------------------- #
# Public helpers
# --------------------------------------------------------------------------- #


def get_access_token() -> str:
    """Return a valid access token, using the on-disk refresh token silently."""
    cache = _load_cache()
    app = _build_app(cache)
    accounts = app.get_accounts()
    result: dict[str, Any] | None = None
    if accounts:
        result = app.acquire_token_silent(SCOPES, account=accounts[0])
    if not result or "access_token" not in result:
        raise RuntimeError(
            "Microsoft login missing or expired. Run `nclaw-login` on the host."
        )
    _save_cache(cache)
    return result["access_token"]


def login_cli() -> None:
    """Interactive device-code login. Run once per host."""
    cache = _load_cache()
    app = _build_app(cache)

    flow = app.initiate_device_flow(scopes=SCOPES)
    if "user_code" not in flow:
        sys.exit(f"Failed to start device-code flow: {flow}")

    print()
    print("=" * 70)
    print(flow["message"])  # e.g. "Go to https://microsoft.com/devicelogin and enter ABC123"
    print("=" * 70)
    print()

    result = app.acquire_token_by_device_flow(flow)  # blocks until user logs in
    _save_cache(cache)

    if "access_token" in result:
        print(f"OK: token cached at {_cache_path()}")
    else:
        sys.exit(f"Login failed: {result}")


# --------------------------------------------------------------------------- #
# Graph HTTP helpers
# --------------------------------------------------------------------------- #


async def graph_get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    token = get_access_token()
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(
            f"{GRAPH_BASE}{path}",
            headers={"Authorization": f"Bearer {token}"},
            params=params,
        )
        r.raise_for_status()
        return r.json() if r.content else {}


async def graph_post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    token = get_access_token()
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(
            f"{GRAPH_BASE}{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json=body,
        )
        r.raise_for_status()
        return r.json() if r.content else {}


async def graph_patch(path: str, body: dict[str, Any]) -> dict[str, Any]:
    token = get_access_token()
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.patch(
            f"{GRAPH_BASE}{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json=body,
        )
        r.raise_for_status()
        return r.json() if r.content else {}
