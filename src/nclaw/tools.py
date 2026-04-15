"""Custom tools exposed to the Claude agent via an in-process MCP server.

Tool groups:
    - Outlook mail: list / read / mark-read (Microsoft Graph)
    - Outlook calendar: list upcoming / create event (Microsoft Graph)
    - Tasks: add / list / complete / delete items in a local JSON store
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from claude_agent_sdk import create_sdk_mcp_server, tool

from .config import config
from .outlook import graph_get, graph_patch, graph_post


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def _text_result(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _strip_html(s: str) -> str:
    if not s:
        return ""
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", s))).strip()


def _addr(entry: dict[str, Any] | None) -> str:
    if not entry:
        return ""
    ea = entry.get("emailAddress") or {}
    name, address = ea.get("name", ""), ea.get("address", "")
    if name and address:
        return f"{name} <{address}>"
    return address or name


# --------------------------------------------------------------------------- #
# Outlook mail
# --------------------------------------------------------------------------- #


@tool(
    "list_recent_emails",
    "List recent Outlook emails. Returns subject, sender, received time, read flag, preview, and id.",
    {"limit": int, "unread_only": bool},
)
async def list_recent_emails(args: dict[str, Any]) -> dict[str, Any]:
    limit = int(args.get("limit", 10))
    unread_only = bool(args.get("unread_only", False))
    params: dict[str, Any] = {
        "$top": str(limit),
        "$orderby": "receivedDateTime desc",
        "$select": "id,subject,from,receivedDateTime,isRead,bodyPreview",
    }
    if unread_only:
        params["$filter"] = "isRead eq false"

    try:
        data = await graph_get("/me/messages", params=params)
    except Exception as exc:  # noqa: BLE001
        return _text_result(f"Outlook fetch failed: {exc}. Have you run `nclaw-login`?")

    items = []
    for m in data.get("value", []):
        items.append(
            {
                "id": m["id"],
                "subject": m.get("subject", ""),
                "from": _addr(m.get("from")),
                "received": m.get("receivedDateTime", ""),
                "unread": not m.get("isRead", True),
                "preview": (m.get("bodyPreview", "") or "")[:200],
            }
        )
    return _text_result(json.dumps(items, ensure_ascii=False, indent=2))


@tool(
    "read_email",
    "Read the full body of an Outlook email by its id (HTML is stripped to text).",
    {"id": str},
)
async def read_email(args: dict[str, Any]) -> dict[str, Any]:
    msg_id = str(args["id"])
    try:
        data = await graph_get(
            f"/me/messages/{msg_id}",
            params={"$select": "subject,from,toRecipients,receivedDateTime,body,isRead"},
        )
    except Exception as exc:  # noqa: BLE001
        return _text_result(f"Outlook fetch failed: {exc}")

    body = data.get("body") or {}
    content = body.get("content", "") or ""
    if body.get("contentType") == "html":
        content = _strip_html(content)

    to_list = ", ".join(_addr(r) for r in data.get("toRecipients", []))
    out = {
        "subject": data.get("subject", ""),
        "from": _addr(data.get("from")),
        "to": to_list,
        "received": data.get("receivedDateTime", ""),
        "unread": not data.get("isRead", True),
        "body": content[:8000],
    }
    return _text_result(json.dumps(out, ensure_ascii=False, indent=2))


@tool(
    "mark_email_read",
    "Mark an Outlook email as read by id.",
    {"id": str},
)
async def mark_email_read(args: dict[str, Any]) -> dict[str, Any]:
    msg_id = str(args["id"])
    try:
        await graph_patch(f"/me/messages/{msg_id}", {"isRead": True})
    except Exception as exc:  # noqa: BLE001
        return _text_result(f"Failed to update email: {exc}")
    return _text_result(f"Marked email {msg_id} as read.")


# --------------------------------------------------------------------------- #
# Outlook calendar
# --------------------------------------------------------------------------- #


@tool(
    "list_upcoming_events",
    "List calendar events between now and N days ahead (default 7).",
    {"days": int},
)
async def list_upcoming_events(args: dict[str, Any]) -> dict[str, Any]:
    days = int(args.get("days", 7))
    start = datetime.now(timezone.utc)
    end = start + timedelta(days=days)
    try:
        data = await graph_get(
            "/me/calendarView",
            params={
                "startDateTime": start.isoformat().replace("+00:00", "Z"),
                "endDateTime": end.isoformat().replace("+00:00", "Z"),
                "$orderby": "start/dateTime",
                "$top": "50",
                "$select": "id,subject,start,end,location,organizer,isOnlineMeeting,bodyPreview",
            },
        )
    except Exception as exc:  # noqa: BLE001
        return _text_result(f"Calendar fetch failed: {exc}")

    items = []
    for e in data.get("value", []):
        items.append(
            {
                "id": e["id"],
                "subject": e.get("subject", ""),
                "start": (e.get("start") or {}).get("dateTime", ""),
                "end": (e.get("end") or {}).get("dateTime", ""),
                "tz": (e.get("start") or {}).get("timeZone", "UTC"),
                "location": (e.get("location") or {}).get("displayName", ""),
                "organizer": _addr(e.get("organizer")),
                "online": bool(e.get("isOnlineMeeting")),
                "preview": (e.get("bodyPreview", "") or "")[:200],
            }
        )
    return _text_result(json.dumps(items, ensure_ascii=False, indent=2))


@tool(
    "create_event",
    "Create a calendar event. 'start' and 'end' are ISO 8601 "
    "(e.g. 2026-04-20T15:00:00). 'tz' is an IANA or Windows timezone "
    "name, defaults to UTC.",
    {"subject": str, "start": str, "end": str, "tz": str, "body": str},
)
async def create_event(args: dict[str, Any]) -> dict[str, Any]:
    tz = str(args.get("tz") or "UTC")
    event: dict[str, Any] = {
        "subject": str(args["subject"]),
        "start": {"dateTime": str(args["start"]), "timeZone": tz},
        "end": {"dateTime": str(args["end"]), "timeZone": tz},
    }
    if args.get("body"):
        event["body"] = {"contentType": "text", "content": str(args["body"])}
    try:
        r = await graph_post("/me/events", event)
    except Exception as exc:  # noqa: BLE001
        return _text_result(f"Failed to create event: {exc}")
    return _text_result(f"Created event '{r.get('subject','')}' (id={r.get('id','')})")


# --------------------------------------------------------------------------- #
# Local task store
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
    "Add a new task to the user's local todo list. 'due' and 'notes' are optional.",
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


@tool("complete_task", "Mark a task as completed by its id.", {"id": int})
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


@tool("delete_task", "Delete a task by its id.", {"id": int})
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
    # mail
    list_recent_emails,
    read_email,
    mark_email_read,
    # calendar
    list_upcoming_events,
    create_event,
    # tasks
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
