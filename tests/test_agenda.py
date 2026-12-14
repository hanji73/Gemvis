import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from gemvis import agenda, tasks


class AgendaTest(unittest.TestCase):
    def setUp(self):
        temp_dir = self.enterContext(TemporaryDirectory())
        self.credentials = Path(temp_dir) / "github-agenda.json"
        self.enterContext(patch.object(agenda, "GITHUB_CREDENTIALS", self.credentials))
        self.enterContext(patch.dict("os.environ", {}, clear=True))
        app = FastAPI()
        app.include_router(agenda.router)
        self.local = TestClient(app, client=("127.0.0.1", 55000), base_url="http://localhost")

    def test_unconfigured_sources_and_read_only_tasks(self):
        today = date.today().isoformat()
        fixture = [SimpleNamespace(id="1", text="채운당 회의 준비", date=today, completed=False, in_progress=False, github_issue=""),
                   SimpleNamespace(id="2", text="Done", date=today, completed=True),
                   SimpleNamespace(id="3", text="Beyond date", date=(date.today()+timedelta(days=7)).isoformat(), completed=False)]
        with patch.dict("os.environ", {}, clear=True), patch.object(agenda, "GOOGLE_CREDENTIALS", Path("/nonexistent-test-data")), patch.object(tasks, "_load_all", return_value=fixture), patch.object(tasks, "_save_all") as save:
            response = self.local.get("/api/agenda")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.json()["tasks"], [{"id": "1", "text": "채운당 회의 준비", "date": today, "in_progress": False, "github_issue": ""}])
        self.assertEqual(response.json()["github"]["status"], "unconfigured")
        self.assertEqual(response.json()["calendar"]["status"], "unconfigured")
        save.assert_not_called()

    def test_closed_issue_sync_only_completes_verified_tasks(self):
        path = self.credentials.with_name("tasks.json")
        self.enterContext(patch.object(tasks, "TASKS_PATH", path))
        today = date.today().isoformat()
        agenda.change_github_credentials("owner/repo", "sample")
        linked = tasks.add_task("Edited title", today, "owner/repo#1")
        tasks.update_task(linked.id, in_progress=True)
        for number in (2, 3, 4, 5):
            tasks.add_task("Linked", today, f"owner/repo#{number}")
        tasks.add_task("owner/repo#1 Original", today)
        legacy = tasks.add_task("owner/repo#6 Original", today)
        rows = json.loads(path.read_text())
        del rows[-1]["github_issue"]
        path.write_text(json.dumps(rows))

        def handle(request):
            self.assertEqual(request.method, "GET")
            if request.url.path == "/user":
                return httpx.Response(200, json={"login": "user"})
            if request.url.path == "/search/issues":
                return httpx.Response(200, json={"items": []})
            number = int(request.url.path.split("/")[-1])
            if number == 3:
                return httpx.Response(404)
            if number == 4:
                raise httpx.ReadTimeout("timeout")
            issue = {"number": number, "title": "Original", "state": "open" if number == 2 else "closed"}
            if number == 5:
                issue["pull_request"] = {}
            return httpx.Response(200, json=issue)

        client_type = httpx.Client
        transport = httpx.MockTransport(handle)
        with patch.object(agenda.httpx, "Client", side_effect=lambda **kw: client_type(transport=transport, **kw)):
            response = self.local.get("/api/agenda")
            self.assertEqual(len(response.json()["tasks"]), 5)
            completed = [t for t in tasks.list_for_date(today) if t.completed]
            self.assertEqual([t.id for t in completed], [linked.id, legacy.id])
            self.assertFalse(completed[0].in_progress)
            self.assertTrue(completed[0].completed_at)
            tasks.update_task(linked.id, completed=False)
            self.assertEqual(len(self.local.get("/api/agenda").json()["tasks"]), 6)

    def test_non_local_client_and_host_are_denied(self):
        self.assertEqual(self.local.get("/api/agenda", headers={"Host": "example.com"}).status_code, 403)
        self.assertEqual(self.local.get("/api/agenda", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.assertEqual(TestClient(self.local.app, client=("192.0.2.10", 55000),
            base_url="http://localhost").get("/api/agenda").status_code, 403)

    def test_calendar_uses_scoped_read_and_github_error_is_independent(self):
        def handle(request):
            if request.url.host == "api.github.com":
                return httpx.Response(401, text="PRIVATE UPSTREAM ERROR")
            if request.url.host == "oauth2.googleapis.com":
                self.assertEqual(request.method, "POST")
                self.assertIn(b"grant_type=refresh_token", request.content)
                return httpx.Response(200, json={"access_token": "sample-access"})
            self.assertEqual(request.url.host, "www.googleapis.com")
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.headers["Authorization"], "Bearer sample-access")
            self.assertEqual(request.url.params["singleEvents"], "true")
            sample = request.url.params["timeMin"][:10]
            return httpx.Response(200, json={"items": [
                {"summary": "종일 일정", "start": {"date": sample}},
                {"status": "cancelled", "summary": "Cancelled", "start": {"date": sample}},
            ]})

        client_type = httpx.Client
        config = {"GEMVIS_GOOGLE_CLIENT_ID": "id", "GEMVIS_GOOGLE_CLIENT_SECRET": "secret",
                  "GEMVIS_GOOGLE_REFRESH_TOKEN": "refresh", "GEMVIS_GITHUB_TOKEN": "token",
                  "GEMVIS_GITHUB_REPOS": "sample/repo"}
        with patch.dict("os.environ", config, clear=True), patch.object(tasks, "_load_all", return_value=[]), patch.object(agenda.httpx, "Client", side_effect=lambda **kw: client_type(transport=httpx.MockTransport(handle), **kw)):
            response = self.local.get("/api/agenda")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["github"], {"status": "error", "items": [], "failed_repositories": ["sample/repo"]})
        self.assertEqual([item["title"] for item in response.json()["calendar"]["items"]], ["종일 일정"])
        self.assertNotIn("PRIVATE UPSTREAM ERROR", response.text)
        self.assertNotIn("sample-access", response.text)

    def test_github_queries_use_repository_allowlist_and_signed_in_identity(self):
        def handle(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.headers["Authorization"], "Bearer sample")
            if request.url.path == "/user":
                return httpx.Response(200, json={"login": "sample-user"})
            query = request.url.params["q"]
            self.assertIn("repo:owner/kiring repo:owner/myunghwa", query)
            kind = "issue" if "assignee:sample-user" in query else "pr"
            self.assertIn(f"is:open is:{kind}", query)
            if kind == "pr":
                self.assertIn("author:sample-user", query)
            return httpx.Response(200, json={"items": [{
                "number": 8, "title": "Sample", "repository_url": "https://api.github.com/repos/owner/kiring",
                "html_url": "https://github.com/owner/kiring/issues/8", "draft": kind == "pr",
            }]})
        client_type = httpx.Client
        with patch.dict("os.environ", {"GEMVIS_GITHUB_REPOS": "owner/kiring owner/myunghwa", "GEMVIS_GITHUB_TOKEN": "sample"}), patch.object(agenda.httpx, "Client", side_effect=lambda **kw: client_type(transport=httpx.MockTransport(handle), **kw)):
            self.assertEqual([row["state"] for row in agenda.github_agenda()["items"]], ["open", "draft"])

    def test_saved_tokens_are_scoped_per_repo_and_override_env(self):
        identities = {"first_secret": "first-user", "second_secret": "second-user", "legacy_secret": "legacy-user"}

        def handle(request):
            token = request.headers["Authorization"].removeprefix("Bearer ")
            login = identities[token]
            if request.url.path == "/user":
                return httpx.Response(200, json={"login": login})
            if request.url.path.startswith("/repos/"):
                return httpx.Response(200, json=[])
            repo = "one/demo" if login != "second-user" else "two/demo"
            self.assertEqual(request.url.path, "/search/issues")
            query = request.url.params["q"]
            self.assertTrue(query.endswith(f" repo:{repo}"), query)
            self.assertIn(login, query)
            if login == "second-user":
                return httpx.Response(403, text="expired secret")
            return httpx.Response(200, json={"items": [{
                "number": 1, "title": login, "repository_url": f"https://api.github.com/repos/{repo}",
                "html_url": f"https://github.com/{repo}/issues/1",
            }]})

        client_type = httpx.Client
        with patch.dict("os.environ", {"GEMVIS_GITHUB_REPOS": "One/Demo", "GEMVIS_GITHUB_TOKEN": "legacy_secret"}), patch.object(agenda.httpx, "Client", side_effect=lambda **kw: client_type(transport=httpx.MockTransport(handle), **kw)):
            for repo, token in [("One/Demo", "first_secret"), ("two/demo", "second_secret")]:
                response = self.local.put(f"/api/agenda/github/{repo}", json={"token": token})
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(token, response.text)
            settings = self.local.get("/api/agenda/github")
            self.assertEqual(settings.headers["Cache-Control"], "no-store")
            self.assertEqual(settings.json()["repositories"], [
                {"repository": "one/demo", "source": "settings"},
                {"repository": "two/demo", "source": "settings"},
            ])
            self.assertNotIn("secret", settings.text)
            result = agenda.github_agenda()
            self.assertEqual(result["status"], "ready")
            self.assertEqual(result["failed_repositories"], ["two/demo"])
            self.assertEqual({item["title"] for item in result["items"]}, {"first-user"})

            settings = self.local.delete("/api/agenda/github/one/demo")
            self.assertEqual(settings.json()["repositories"][0], {"repository": "one/demo", "source": "env"})
            self.assertNotIn("first_secret", self.credentials.read_text(encoding="utf-8"))
            self.assertEqual({item["title"] for item in agenda.github_agenda()["items"]}, {"legacy-user"})

    def test_unauthorized_and_invalid_updates_do_not_store_or_echo_tokens(self):
        url = "/api/agenda/github/owner/repo"
        token = "test_secret"
        for method in ("PUT", "DELETE"):
            response = self.local.request(method, url, json={"token": token},
                                          headers={"Origin": "http://localhost:9000"})
            self.assertEqual(response.status_code, 403)
            self.assertNotIn(token, response.text)

        response = self.local.put(url, json={"invalid_field": token})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(token, response.text)

        agenda.change_github_credentials("owner/repo", "old_token")
        client_type = httpx.Client
        transport = httpx.MockTransport(lambda request: httpx.Response(401, text=token))
        with patch.object(agenda.httpx, "Client", side_effect=lambda **kw: client_type(transport=transport, **kw)):
            response = self.local.put(url, json={"token": token}, headers={"Origin": "http://localhost"})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(token, response.text)
        self.assertEqual(agenda.load_github_credentials(), {"owner/repo": "old_token"})


if __name__ == "__main__":
    unittest.main()
