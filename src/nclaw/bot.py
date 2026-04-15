"""Slack bot entry point.

Runs in Socket Mode so no public URL is needed. Responds to:
    - @mentions of the bot in any channel it's invited to
    - Direct messages to the bot

Usage:
    $ cp .env.example .env    # fill in secrets
    $ pip install -e .
    $ nclaw                   # or: python -m nclaw.bot
"""

from __future__ import annotations

import asyncio
import logging

from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

from .agent import Assistant
from .config import config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("nclaw")


def _require(name: str, value: str) -> None:
    if not value:
        raise SystemExit(f"Missing required env var: {name} (see .env.example)")


def _strip_mention(text: str) -> str:
    # Slack app_mention text looks like "<@U12345> hello" — drop the leading mention.
    if text.startswith("<@"):
        return text.split(">", 1)[-1].strip()
    return text.strip()


async def main() -> None:
    _require("ANTHROPIC_API_KEY", config.anthropic_api_key)
    _require("SLACK_BOT_TOKEN", config.slack_bot_token)
    _require("SLACK_APP_TOKEN", config.slack_app_token)

    app = AsyncApp(token=config.slack_bot_token)
    assistant = Assistant()

    async def _reply(text: str) -> str:
        try:
            return await assistant.ask(text)
        except Exception as exc:  # noqa: BLE001
            log.exception("assistant failed")
            return f":warning: 에러가 났어요: {exc}"

    @app.event("app_mention")
    async def on_mention(event, say):  # type: ignore[no-untyped-def]
        user_text = _strip_mention(event.get("text", ""))
        thread_ts = event.get("thread_ts") or event.get("ts")
        log.info("mention from %s: %s", event.get("user"), user_text)
        reply = await _reply(user_text)
        await say(text=reply, thread_ts=thread_ts)

    @app.event("message")
    async def on_message(event, say):  # type: ignore[no-untyped-def]
        # Only respond in DMs, and ignore bot/system messages and edits.
        if event.get("channel_type") != "im":
            return
        if event.get("bot_id") or event.get("subtype"):
            return
        user_text = (event.get("text") or "").strip()
        if not user_text:
            return
        log.info("dm from %s: %s", event.get("user"), user_text)
        reply = await _reply(user_text)
        await say(text=reply)

    handler = AsyncSocketModeHandler(app, config.slack_app_token)
    log.info("nClaw starting (Socket Mode)…")
    await handler.start_async()


def run() -> None:
    """Sync entry point used by the `nclaw` console script."""
    asyncio.run(main())


if __name__ == "__main__":
    run()
