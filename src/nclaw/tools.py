"""Custom tools exposed to the Claude agent via an in-process MCP server.

Currently provides two tool groups:
    - Email: list recent mail, read a specific message (IMAP/SSL).
    - Tasks: add / list / complete / delete items in a local JSON store.
"""

from __future__ import annotations

import email
import email.header
import imaplib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from claude_agent_sdk import create_sdk_mcp_server, tool

from .config import config


# --------------------------------------------------------------------------- #
# Email helpers
# --------------------------------------------------------------------------- #


def _decode(value: str | None) -> str:
    if not value:
        return ""
    parts = email.header.decode_header(value)
    out: list[str] = []
    for text, enc in parts:
        if isinstance(text, bytes):
            out.append(text.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(text)
    return "".join(out)


def _email_configured() -> bool:
    return bool(config.email_address and config.email_app_password)


def _imap_connect() -> imaplib.IMAP4_SSL:
    m = imaplib.IMAP4_SSL(config.email_imap_host, config.email_imap_port)
    m.login(config.email_address, config.email_app_password)
    return m


def _text_result(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


# --------------------------------------------------------------------------- #
# Email tools
# --------------------------------------------------------------------------- #


@tool(
    "list_recent_emails",
    "List recent emails from the user's inbox. Returns subject, sender, date, and an IMAP id.",
    {"limit": int, "unread_only": bool},
)
async def list_recent_emails(args: dict[str, Any]) -> dict[str, Any]:
    if not _email_configured():
        return _text_result(
            "Email is not configured. Set EMAIL_ADDRESS and EMAIL_APP_PASSWORD in .env."
        )

    limit = int(args.get("limit", 10))
    unread_only = bool(args.get("unread_only", False))

    m = _imap_connect()
    try:
        m.select("INBOX")
        typ, data = m.search(None, "UNSEEN" if unread_only else "ALL")
        if typ != "OK":
            return _text_result("IMAP search failed.")
        ids = data[0].split()[-limit:][::-1]  # newest first

        items: list[dict[str, Any]] = []
        for msg_id in ids:
            typ, msg_data = m.fetch(msg_id, "(RFC822.HEADER)")
            if typ != "OK" or not msg_data or not msg_data[0]:
                continue
            header_bytes = msg_data[0][1]
            msg = email.message_from_bytes(header_bytes)
            items.append(
                {
                    "id": msg_id.decode(),
                    "subject": _decode(msg.get("Subject")),
                    "from": _decode(msg.get("From")),
                    "date": msg.get("Date", ""),
                }
            )
        return _text_result(json.dumps(items, ensure_ascii=False, indent=2))
    finally:
        try:
            m.close()
        except Exception:
            pass
        m.logout()


@tool(
    "read_email",
    "Read the full body of an email by its IMAP id (from list_recent_emails).",
    {"id": str},
)
async def read_email(args: dict[str, Any]) -> dict[str, Any]:
    if not _email_configured():
        return _text_result("Email is not configured.")

    msg_id = str(args["id"]).encode()
    m = _imap_connect()
    try:
        m.select("INBOX")
        typ, data = m.fetch(msg_id, "(RFC822)")
        if typ != "OK" or not data or not data[0]:
            return _text_result(f"Email {msg_id.decode()} not found.")
        msg = email.message_from_bytes(data[0][1])

        body_parts: list[str] = []
        if msg.is_multipart():
            for part in msg.walk():
                ctype = part.get_content_type()
                disp = str(part.get("Content-Disposition") or "")
                if ctype == "text/plain" and "attachment" not in disp:
                    payload = part.get_payload(decode=True) or b""
                    charset = part.get_content_charset() or "utf-8"
                    body_parts.append(payload.decode(charset, errors="replace"))
        else:
            payload = msg.get_payload(decode=True) or b""
            charset = msg.get_content_charset() or "utf-8"
            body_parts.append(payload.decode(charset, errors="replace"))

        out = {
            "subject": _decode(msg.get("Subject")),
            "from": _decode(msg.get("From")),
            "to": _decode(msg.get("To")),
            "date": msg.get("Date", ""),
            "body": ("\n".join(body_parts))[:8000],
        }
        return _text_result(json.dumps(out, ensure_ascii=False, indent=2))
    finally:
        try:
            m.close()
        except Exception:
            pass
        m.logout()


# --------------------------------------------------------------------------- #
# Task tools (local JSON store)
# --------------------------------------------------------------------------- #


def _tasks_path() -> Path:
    d = Path(config.data_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d / "tasks.json"


def _load_tasks() -> list[dict[str, Any]]:
    p = _tasks_path()
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []


def _save_tasks(tasks: list[dict[str, Any]]) -> None:
    _tasks_path().write_text(
        json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@tool(
    "add_task",
    "Add a new task to the user's todo list. 'due' and 'notes' are optional.",
    {"title": str, "due": str, "notes": str},
)
async def add_task(args: dict[str, Any]) -> dict[str, Any]:
    title = str(args.get("title", "")).strip()
    if not title:
        return _text_result("A non-empty 'title' is required.")

    tasks = _load_tasks()
    new_id = max((t["id"] for t in tasks), default=0) + 1
    task = {
        "id": new_id,
        "title": title,
        "due": str(args.get("due", "")),
        "notes": str(args.get("notes", "")),
        "done": False,
        "created_at": _now_iso(),
    }
    tasks.append(task)
    _save_tasks(tasks)
    return _text_result(f"Added task #{new_id}: {title}")


@tool(
    "list_tasks",
    "List the user's tasks. Set include_done=true to include completed ones.",
    {"include_done": bool},
)
async def list_tasks(args: dict[str, Any]) -> dict[str, Any]:
    include_done = bool(args.get("include_done", False))
    tasks = _load_tasks()
    if not include_done:
        tasks = [t for t in tasks if not t.get("done")]
    return _text_result(json.dumps(tasks, ensure_ascii=False, indent=2))


@tool(
    "complete_task",
    "Mark a task as completed by its id.",
    {"id": int},
)
async def complete_task(args: dict[str, Any]) -> dict[str, Any]:
    task_id = int(args["id"])
    tasks = _load_tasks()
    for t in tasks:
        if t["id"] == task_id:
            t["done"] = True
            t["completed_at"] = _now_iso()
            _save_tasks(tasks)
            return _text_result(f"Completed task #{task_id}")
    return _text_result(f"No task with id {task_id}")


@tool(
    "delete_task",
    "Delete a task by its id.",
    {"id": int},
)
async def delete_task(args: dict[str, Any]) -> dict[str, Any]:
    task_id = int(args["id"])
    tasks = _load_tasks()
    remaining = [t for t in tasks if t["id"] != task_id]
    if len(remaining) == len(tasks):
        return _text_result(f"No task with id {task_id}")
    _save_tasks(remaining)
    return _text_result(f"Deleted task #{task_id}")


# --------------------------------------------------------------------------- #
# MCP server factory
# --------------------------------------------------------------------------- #


ALL_TOOLS = [
    list_recent_emails,
    read_email,
    add_task,
    list_tasks,
    complete_task,
    delete_task,
]


def build_mcp_server():
    """Create the in-process MCP server that bundles all nClaw tools."""
    return create_sdk_mcp_server(
        name="nclaw-tools",
        version="0.1.0",
        tools=ALL_TOOLS,
    )
