"""Thin wrapper around Claude Agent SDK that wires up nClaw's tools."""

from __future__ import annotations

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    TextBlock,
)

from .tools import build_mcp_server


SYSTEM_PROMPT = """You are nClaw, a personal work assistant for the user.

You can help with:
- Reading, triaging, and summarizing email (list_recent_emails, read_email).
- Maintaining the user's task list (add_task, list_tasks, complete_task, delete_task).
- Summarizing and explaining content the user pastes in.

Style rules for Slack:
- Respond in the same language the user uses. Default to Korean.
- Keep replies short: use bullets and short paragraphs. No code fences unless showing actual code.
- When you take an action (added a task, marked done, etc.), confirm briefly.
- When listing emails, show subject / sender / date only — don't dump raw JSON.
- If a tool is unavailable (missing env vars), tell the user exactly which variable to set.
- Never invent emails or tasks; if a tool returns nothing, say so.
"""


class Assistant:
    """One Assistant instance is shared across Slack events.

    Each `ask()` call opens a fresh SDK client so conversations are stateless
    per message. A future improvement is to keep a per-user thread history.
    """

    def __init__(self) -> None:
        self._options = ClaudeAgentOptions(
            system_prompt=SYSTEM_PROMPT,
            mcp_servers={"nclaw": build_mcp_server()},
            allowed_tools=[
                "mcp__nclaw__list_recent_emails",
                "mcp__nclaw__read_email",
                "mcp__nclaw__add_task",
                "mcp__nclaw__list_tasks",
                "mcp__nclaw__complete_task",
                "mcp__nclaw__delete_task",
            ],
            permission_mode="acceptEdits",
        )

    async def ask(self, prompt: str) -> str:
        """Run one prompt through Claude and return the concatenated text reply."""
        async with ClaudeSDKClient(options=self._options) as client:
            await client.query(prompt)
            chunks: list[str] = []
            async for msg in client.receive_response():
                if isinstance(msg, AssistantMessage):
                    for block in msg.content:
                        if isinstance(block, TextBlock):
                            chunks.append(block.text)
        return "\n".join(c for c in chunks if c).strip() or "(no response)"
