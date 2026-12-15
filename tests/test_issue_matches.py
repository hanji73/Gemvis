from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from gemvis import agenda, tasks
from gemvis.api import app


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks, "TASKS_PATH", tmp_path / "tasks.json")
    monkeypatch.setattr(agenda, "GITHUB_CREDENTIALS", tmp_path / "repos.json")
    monkeypatch.setattr(agenda, "GOOGLE_CREDENTIALS", tmp_path / "none.json")
    monkeypatch.setattr(agenda, "google", lambda *_: [])
    monkeypatch.setattr(agenda, "legacy_github", lambda: ({}, False))
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1234))


def test_assigned_issue_and_local_note(local, monkeypatch):
    today = date.today().isoformat()
    task = tasks.add_task("로그인 버튼 수정", today)
    url = "/api/tasks/" + task.id
    note = "테스트 환경\n개인 기록"
    assert local.patch(url, json={"memo": note, "in_progress": True}).json()["memo"] == note
    agenda.change_github_credentials("my/repo", "test")
    later = (datetime.now(timezone.utc) + timedelta(minutes=3)).isoformat()
    issue = dict(number=13, repository_url="https://api.github.com/repos/My/Repo",
                 title="로그인버튼 수정", html_url="https://github.com/My/Repo/issues/13",
                 created_at=later, assignees=[{"login": "Me"}])
    opened = [issue, dict(issue, number=14, assignees=[]),
              dict(issue, number=15, assignees=[{"login": "someone-else"}])]

    def handle(request):
        assert request.method == "GET"
        assert not request.content
        if request.url.path == "/user":
            return httpx.Response(200, json={"login": "me"})
        if request.url.path == "/repos/my/repo/issues/13":
            return httpx.Response(200, json={"number": 13, "state": "closed"})
        q = request.url.params["q"]
        assert note not in q and task.text not in q
        if "is:pr" in q:
            return httpx.Response(200, json={"items": []})
        assert "is:issue assignee:me" in q
        return httpx.Response(200, json={"items": opened})

    client_type = httpx.Client
    monkeypatch.setattr(agenda.httpx, "Client", lambda **kw: client_type(transport=httpx.MockTransport(handle), **kw))
    data = local.get("/api/agenda").json()
    assert len(data["github"]["items"]) == 1
    item, = data["tasks"]
    assert item["id"] == task.id and item["github_issue"] == "my/repo#13"
    assert item["memo"] == note and item["in_progress"] and item["text"] == task.text
    assert local.patch(url, json={"github_issue": ""}).status_code == 200
    unlinked = local.get("/api/agenda").json()
    assert not unlinked["tasks"][0]["github_issue"]
    assert unlinked["github"]["suggestions"][task.id][0]["reference"] == "my/repo#13"
    assert local.patch(url, json={"github_issue": "my/repo#13"}).status_code == 200
    opened.clear()
    assert not local.get("/api/agenda").json()["tasks"]
    finished, = tasks.list_for_date(today)
    assert finished.completed and finished.memo == note
    assert local.patch(url, json={"memo": ""}).json()["completed"]
    assert tasks.list_for_date(today)[0].memo == ""


def test_match_ambiguity_and_snapshot_changes(local):
    today = date.today().isoformat()
    task = tasks.add_task("메인 디자인 개선", today)
    now = datetime.now().timestamp()
    match = (task.text, now + 1)
    def suggestions(issues, complete=True):
        return tasks.match_assigned_issues([task], issues, complete=complete).get(task.id, [])
    assert not suggestions({"a/b#1": (task.text, now - 60)})
    assert len(suggestions({"a/b#1": match, "c/d#2": match})) == 2
    assert suggestions({"a/b#1": match}, False)
    assert suggestions({"a/b#1": ("[UI] 메인 디자인 개선", now + 1)})
    other = tasks.add_task(task.text, today)
    assert suggestions({"a/b#1": match})
    tasks.delete_task(other.id)
    tasks.update_task(task.id, text="제목 변경")
    assert not suggestions({"a/b#1": match})
    assert not tasks.list_for_date(today)[0].github_issue


def test_semantic_merge_preserves_notes_and_rejects_stale_source(local):
    import numpy as np
    from gemvis.task_similarity import TitleVectors

    class Encoder:
        def is_available(self):
            return True

        def encode(self, titles):
            assert titles == ["달력 음력 기준 한국에 맞추기", "달력 음력 날짜를 한국 기준으로 표시"]
            return np.array([[1, 0], [.953, .303]])

    today = date.today().isoformat()
    original = tasks.add_task("달력 음력 기준 한국에 맞추기", today)
    title = "fix(web): 달력 음력 날짜를 한국 기준으로 표시"
    ref = "a/b#42"
    source = tasks.add_task(title, today, ref)
    original = tasks.update_task(original.id, memo="첫 메모")
    source = tasks.update_task(source.id, memo="추가 메모", in_progress=True)
    matches = tasks.match_assigned_issues([original, source], {ref: (title, datetime.now().timestamp())},
                                          complete=True, vectors=TitleVectors(Encoder()))
    assert matches[original.id] == [dict(reference=ref, title=title, merge_from=source.id)]
    url = f"/api/tasks/{original.id}/merge"
    payload = dict(merge_from=source.id, github_issue=ref)
    assert local.post(url, json={**payload, "github_issue": "a/b#43"}).status_code == 409
    assert len(tasks._load_all()) == 2
    assert local.post(url, json=payload).status_code == 200
    merged, = tasks._load_all()
    assert merged.text == original.text and merged.id == original.id
    assert merged.memo == "첫 메모\n\n추가 메모" and merged.github_issue == ref and merged.in_progress
    assert local.post(url, json=payload).status_code == 409


def test_semantic_auto_link_requires_matching_terms(local):
    import numpy as np

    class Similar:
        def get(self, titles):
            return {title: np.array([1.0]) for title in titles}

    task = tasks.add_task("한국 음력 날짜 수정", date.today().isoformat())
    def match(title):
        return tasks.match_assigned_issues([task], {"a/b#7": (title, datetime.now().timestamp())},
                                           complete=True, vectors=Similar())
    assert match("fix(web): 일본 음력 날짜 수정")[task.id]
    assert not tasks._load_all()[0].github_issue
    assert not match("fix(web): 한국 음력 날짜를 수정")
    assert tasks._load_all()[0].github_issue == "a/b#7"


def test_merge_failure_leaves_both_cards_unchanged(local):
    today = date.today().isoformat()
    a = tasks.add_task("테스트 일정 준비", today)
    b = tasks.add_task("fix: 일정 테스트 준비", today, "a/b#9")
    tasks.update_task(a.id, memo="a" * 9999)
    tasks.update_task(b.id, memo="b")
    before = tasks.TASKS_PATH.read_bytes()
    with pytest.raises(ValueError):
        tasks.merge_tasks(a.id, b.id, "a/b#9")
    with pytest.raises(ValueError):
        tasks.add_task(b.text, today, "A/B#9")
    assert tasks.TASKS_PATH.read_bytes() == before
