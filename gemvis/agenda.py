"""Opt-in, loopback-only agenda. Third-party credentials never leave the API."""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from gemvis import tasks

router = APIRouter()
GITHUB_CREDENTIALS = Path.home() / ".gemvis" / "github-agenda.json"
GITHUB_CREDENTIALS_LOCK = Lock()
GOOGLE_CREDENTIALS = Path.home() / ".gemvis" / "google-agenda.json"
GITHUB = "https://api.github.com"
GOOGLE = "https://www.googleapis.com/calendar/v3"
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
TOKEN = re.compile(r"[A-Za-z0-9_]{1,512}")
HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]+)?", re.I)


def legacy_github():
    token = os.getenv("GEMVIS_GITHUB_TOKEN")
    repos = list(dict.fromkeys(os.getenv("GEMVIS_GITHUB_REPOS", "").replace(",", " ").lower().split()))
    if not token and not repos:
        return {}, False
    if not token or not repos or len(repos) > 10 or any(not REPO.fullmatch(repo) for repo in repos):
        return {}, True
    return dict.fromkeys(repos, token), False


def load_github_credentials():
    try:
        data = json.loads(GITHUB_CREDENTIALS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or any(
        not REPO.fullmatch(repo) or not isinstance(token, str) or not TOKEN.fullmatch(token)
        for repo, token in data.items()
    ):
        raise ValueError("Invalid saved GitHub configuration")
    return data


def change_github_credentials(repo, token):
    with GITHUB_CREDENTIALS_LOCK:
        credentials = load_github_credentials()
        if token is None:
            credentials.pop(repo, None)
        else:
            credentials[repo] = token

        GITHUB_CREDENTIALS.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp_path = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=GITHUB_CREDENTIALS.parent, delete=False
            ) as temp:
                temp_path = Path(temp.name)
                json.dump(credentials, temp, indent=2)
            temp_path.replace(GITHUB_CREDENTIALS)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)


def github_identity(client, token):
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    user = client.get(f"{GITHUB}/user", headers=headers)
    user.raise_for_status()
    login = user.json()["login"]
    if not re.fullmatch(r"[A-Za-z0-9-]+", login):
        raise ValueError("Invalid login")
    return login, headers


def validate_github(client, repo, token):
    _, headers = github_identity(client, token)
    for resource in ("issues", "pulls"):
        response = client.get(f"{GITHUB}/repos/{repo}/{resource}",
                              headers=headers, params={"per_page": 1})
        if resource == "issues" and response.status_code == 410:
            # A repository can disable issues and still have pull requests.
            continue
        response.raise_for_status()
    return []


def github(client, token, repos):
    login, headers = github_identity(client, token)
    scope = " ".join(f"repo:{repo}" for repo in repos)
    out = []
    complete = True
    for kind, owner in (("issue", f"assignee:{login}"), ("pr", f"author:{login}")):
        res = client.get(f"{GITHUB}/search/issues", headers=headers, params={
            "q": f"is:open is:{kind} {owner} {scope}",
            "sort": "updated", "order": "desc", "per_page": 100 if kind == "issue" else 8,
        })
        res.raise_for_status()
        page = res.json()
        if kind == "issue":
            complete = not page.get("incomplete_results") and page.get("total_count", 0) <= len(page["items"])
        for item in page["items"]:
            if kind == "issue" and ("pull_request" in item or item.get("state", "open") != "open"):
                continue
            if kind == "issue" and "assignees" in item and not any(
                    user.get("login", "").lower() == login.lower() for user in item["assignees"]):
                continue
            repo = item["repository_url"].split("/repos/", 1)[-1]
            if repo.lower() not in repos:
                continue
            if item.get("draft"):
                state = "draft"
            else:
                state = "open"
            out.append({
                "kind": kind, "number": item["number"], "title": item["title"],
                "created_at": item.get("created_at"),
                "repo": repo,
                "url": item["html_url"], "state": state,
            })
    return out, complete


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


def sync_closed_issues(rows, credentials, open_items):
    visible = {f"{item['repo']}#{item['number']}".lower() for item in open_items if item["kind"] == "issue"}
    candidates = {}
    for task in rows:
        if task.locked_by_user:
            continue
        reference = tasks.issue_reference(task)
        repo, _, number = reference.partition("#")
        if repo in credentials and number.isdecimal() and reference not in visible:
            candidates.setdefault((repo, number), []).append(task)
    if not candidates:
        return

    def check(key):
        repo, number = key
        try:
            response = client.get(f"{GITHUB}/repos/{repo}/issues/{number}",
                                  headers={"Authorization": f"Bearer {credentials[repo]}"})
            response.raise_for_status()
            issue = response.json()
        except (httpx.HTTPError, ValueError, OSError):
            return []
        if (not isinstance(issue, dict) or issue.get("state") != "closed"
                or issue.get("number") != int(number) or "pull_request" in issue):
            return []
        # Old task files don't distinguish typed references from imported issues.
        return [task for task in candidates[key]
                if task.github_issue or task.text.partition(" ")[2] == issue.get("title")]

    with httpx.Client(timeout=5, follow_redirects=False, trust_env=False) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            closed = {task.id: task for matches in pool.map(check, candidates) for task in matches}
    tasks.complete_closed_issues(closed)


def github_agenda(rows=(), vectors=None):
    legacy, config_error = legacy_github()
    try:
        saved = load_github_credentials()
    except (OSError, ValueError):
        saved, config_error = {}, True

    inherited = [repo for repo in legacy if repo not in saved]
    groups = [(token, [repo]) for repo, token in saved.items()]
    if inherited:
        groups.append((legacy[inherited[0]], inherited))
    if not groups:
        return {"status": "error" if config_error else "unconfigured", "items": []}

    items, failed = [], []
    complete = True
    with ThreadPoolExecutor(max_workers=min(len(groups), 4)) as pool:
        requests = [
            (repos, pool.submit(source, lambda client, key=token, scope=repos: github(client, key, scope)))
            for token, repos in groups
        ]
        for repos, pending in requests:
            result = pending.result()
            if result["status"] == "error":
                failed.extend(repos)
            else:
                group, full_page = result["items"]
                complete = complete and full_page
                items.extend(group)
    issues = {}
    for item in items:
        created = item.pop("created_at", None)
        if item["kind"] != "issue":
            continue
        try:
            timestamp = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
        except (AttributeError, ValueError):
            complete = False
            continue
        ref = f"{item['repo']}#{item['number']}".lower()
        issues[ref] = (item["title"], timestamp)
    suggestions = tasks.match_assigned_issues(rows, issues, vectors=vectors, complete=complete and not failed and not config_error)
    if rows:
        sync_closed_issues(rows, {**legacy, **saved}, items)
    status = "error" if len(failed) == sum(len(repos) for _, repos in groups) else "ready"
    return {"status": status, "items": items,
            **({"suggestions": suggestions} if suggestions else {}),
            **({"failed_repositories": failed} if failed else {})}


def github_settings():
    legacy, _ = legacy_github()
    try:
        saved = load_github_credentials()
    except (OSError, ValueError):
        raise HTTPException(status_code=500, detail="Could not load GitHub settings") from None
    return {"repositories": [
        {"repository": repo, "source": "settings" if repo in saved else "env"}
        for repo in sorted(legacy.keys() | saved.keys())
    ]}


def local_only(request, response):
    client = request.client
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if (
        not client or client.host not in {"127.0.0.1", "::1"}
        or not HOST.fullmatch(host)
        or origin not in {None, f"http://{host}", f"https://{host}"}
        or request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}
    ):
        raise HTTPException(status_code=403, detail="Local access only")
    response.headers["Cache-Control"] = "no-store"


@router.get("/api/agenda/github")
def list_github_settings(request: Request, response: Response):
    local_only(request, response)
    return github_settings()


@router.put("/api/agenda/github/{owner}/{name}")
@router.delete("/api/agenda/github/{owner}/{name}")
async def update_github_settings(owner: str, name: str, request: Request, response: Response):
    local_only(request, response)
    repo = f"{owner}/{name}".lower()
    if not REPO.fullmatch(repo) or owner in {".", ".."} or name in {".", ".."}:
        raise HTTPException(status_code=422, detail="Enter an owner/repository name")

    token = None
    if request.method == "PUT":
        if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
            raise HTTPException(status_code=415, detail="JSON required")
        try:
            data = await request.json()
        except (UnicodeError, ValueError):
            raise HTTPException(status_code=422, detail="Enter a GitHub token") from None
        token = data.get("token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise HTTPException(status_code=422, detail="Enter a GitHub token")

        result = await run_in_threadpool(source, lambda client: validate_github(client, repo, token))
        if result["status"] == "error":
            raise HTTPException(status_code=400, detail="Could not access the GitHub repository")
    try:
        await run_in_threadpool(change_github_credentials, repo, token)
    except (OSError, ValueError):
        raise HTTPException(status_code=500, detail="Could not save GitHub settings") from None
    return await run_in_threadpool(github_settings)


@router.get("/api/agenda")
def agenda(request: Request, response: Response):
    local_only(request, response)
    today = datetime.now().date()
    start = datetime.combine(today, time.min).astimezone()
    end = datetime.combine(today + timedelta(days=7), time.min).astimezone()
    # Read the task list without triggering the calendar's rollover-on-read.
    # Existing uncompleted dates are surfaced as overdue instead.
    rows = tasks.list_open_through(end.date() - timedelta(days=1))
    today_iso = today.isoformat()
    with ThreadPoolExecutor(max_workers=2) as pool:
        git = pool.submit(github_agenda, rows, getattr(request.app.state, "task_vectors", None))
        cal = pool.submit(source, lambda client: google(client, start, end))
        github_data = git.result()
        rows = tasks.list_open_through(end.date() - timedelta(days=1))
        rows.sort(key=lambda task: (not task.in_progress, task.date != today_iso, task.date))
        return {
            "today": today.isoformat(),
            "tasks": [{"id": t.id, "text": t.text, "date": t.date, "in_progress": t.in_progress, "github_issue": t.github_issue,
                       **({"memo": t.memo} if getattr(t, "memo", "") else {})} for t in rows],
            "github": github_data, "calendar": cal.result(),
        }
