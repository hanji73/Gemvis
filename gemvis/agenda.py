"""Opt-in, loopback-only agenda. Third-party credentials never leave the API."""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from gemvis import tasks

router = APIRouter()
GOOGLE_CREDENTIALS = Path.home() / ".gemvis" / "google-agenda.json"
GITHUB = "https://api.github.com"
GOOGLE = "https://www.googleapis.com/calendar/v3"
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]+)?", re.I)


def github(client):
    token = os.getenv("GEMVIS_GITHUB_TOKEN")
    repos = list(dict.fromkeys(os.getenv("GEMVIS_GITHUB_REPOS", "").replace(",", " ").split()))
    if not token and not repos:
        return None
    if not token or not repos:
        raise ValueError("Incomplete GitHub configuration")
    if len(repos) > 10 or any(not REPO.fullmatch(repo) for repo in repos):
        raise ValueError("Invalid repository configuration")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    user = client.get(f"{GITHUB}/user", headers=headers)
    user.raise_for_status()
    login = user.json()["login"]
    if not re.fullmatch(r"[A-Za-z0-9-]+", login):
        raise ValueError("Invalid login")
    scope = " ".join(f"repo:{repo}" for repo in repos)
    out = []
    for kind, owner in (("issue", f"assignee:{login}"), ("pr", f"author:{login}")):
        res = client.get(f"{GITHUB}/search/issues", headers=headers, params={
            "q": f"is:open is:{kind} {owner} {scope}",
            "sort": "updated", "order": "desc", "per_page": 8,
        })
        res.raise_for_status()
        for item in res.json()["items"]:
            if item.get("draft"):
                state = "draft"
            else:
                state = "open"
            out.append({
                "kind": kind, "number": item["number"], "title": item["title"],
                "repo": item["repository_url"].split("/repos/", 1)[-1],
                "url": item["html_url"], "state": state,
            })
    return out


def google(client, start, end):
    keys = ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")
    oauth = [os.getenv(f"GEMVIS_GOOGLE_{key}") for key in keys]
    if not all(oauth):
        if any(oauth):
            raise ValueError("Incomplete OAuth configuration")
        if not GOOGLE_CREDENTIALS.is_file():
            return None
        saved = json.loads(GOOGLE_CREDENTIALS.read_text(encoding="utf-8"))
        oauth = [saved[key.lower()] for key in keys]
    auth = client.post("https://oauth2.googleapis.com/token", data={
        "grant_type": "refresh_token",
        **dict(zip(("client_id", "client_secret", "refresh_token"), oauth)),
    })
    auth.raise_for_status()
    calendar = quote(os.getenv("GEMVIS_GOOGLE_CALENDAR_ID") or "primary", safe="")
    events = client.get(f"{GOOGLE}/calendars/{calendar}/events",
        headers={"Authorization": "Bearer " + auth.json()["access_token"]},
        params={"singleEvents": "true", "orderBy": "startTime", "maxResults": 50,
                "timeMin": start.isoformat(timespec="seconds"),
                "timeMax": end.isoformat(timespec="seconds"),
                "fields": "items(summary,start,status,htmlLink)"},
    )
    events.raise_for_status()
    return [{
        "title": event.get("summary") or "",
        "start": event["start"].get("dateTime") or event["start"]["date"],
        "url": event.get("htmlLink"),
    } for event in events.json().get("items", []) if event.get("status") != "cancelled"]


def source(fetch):
    try:
        with httpx.Client(timeout=5, follow_redirects=False, trust_env=False) as client:
            rows = fetch(client)
        return {"status": "unconfigured" if rows is None else "ready", "items": rows or []}
    except (httpx.HTTPError, OSError, KeyError, TypeError, ValueError):
        # Never return an upstream response, token, or OAuth error body.
        return {"status": "error", "items": []}


@router.get("/api/agenda")
def agenda(request: Request, response: Response):
    client = request.client
    if (
        not client or client.host not in {"127.0.0.1", "::1"}
        or not HOST.fullmatch(request.headers.get("host", ""))
        or request.headers.get("sec-fetch-site") == "cross-site"
    ):
        raise HTTPException(status_code=403, detail="Local access only")
    response.headers["Cache-Control"] = "no-store"
    today = datetime.now().date()
    start = datetime.combine(today, time.min).astimezone()
    end = datetime.combine(today + timedelta(days=7), time.min).astimezone()
    # Read the task list without triggering the calendar's rollover-on-read.
    # Existing uncompleted dates are surfaced as overdue instead.
    rows = tasks.list_open_through(end.date() - timedelta(days=1))
    today_iso = today.isoformat()
    rows.sort(key=lambda task: (task.date != today_iso, task.date))
    with ThreadPoolExecutor(max_workers=2) as pool:
        git = pool.submit(source, github)
        cal = pool.submit(source, lambda client: google(client, start, end))
        return {
            "today": today.isoformat(),
            "tasks": [{"id": t.id, "text": t.text, "date": t.date} for t in rows[:25]],
            "github": git.result(), "calendar": cal.result(),
        }
