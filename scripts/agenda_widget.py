"""Desktop agenda window. Run while the local Gemvis server is running."""
import argparse
import json
import os
import sys
from pathlib import Path
import shutil
import subprocess
from datetime import datetime
from queue import Empty, Queue
from threading import Event, Thread
from urllib.parse import quote, urlparse
from urllib.request import build_opener, ProxyHandler, Request
import tkinter as tk
from tkinter import font, ttk, messagebox
import webbrowser


def task_title(row):
    text = row["text"]
    ref = row.get("github_issue")
    parts = text.split(maxsplit=1)
    if ref and len(parts) == 2 and parts[0].lower() == ref.lower():
        return parts[1]
    return text


def task_groups(rows):
    groups = {}
    for row in rows:
        repo = (row.get("github_issue") or "").partition("#")[0].lower()
        groups.setdefault(repo, []).append(row)
    if len(groups.keys() - {""}) < 2:
        return [(None, rows)]
    return list(groups.items())


def run_windows_widget(port: int, managed: bool) -> bool:
    """Use Windows Tk for native IME input when launched from WSL."""
    if sys.platform != "linux" or not os.getenv("WSL_DISTRO_NAME"):
        return False
    try:
        python = shutil.which("python.exe")
        if not python or "/windowsapps/" in python.casefold():
            # Login shortcuts may have a minimal PATH without Windows user tools.
            profile = subprocess.check_output(
                ["/mnt/c/Windows/System32/cmd.exe", "/d", "/u", "/c", "echo %USERPROFILE%"],
                cwd="/mnt/c", timeout=1,
            ).decode("utf-16le").strip()
            home = Path(subprocess.check_output(
                ["wslpath", "-u", profile], text=True, timeout=1
            ).strip())
            candidates = [home / "anaconda3/python.exe", home / "miniconda3/python.exe",
                          *sorted(home.glob("AppData/Local/Programs/Python/Python*/python.exe"), reverse=True)]
            python = next((str(path) for path in candidates if path.is_file()), None)
            if not python:
                return False
        script = subprocess.check_output(
            ["wslpath", "-w", os.path.abspath(__file__)], text=True, timeout=1
        ).strip()
        args = [python, "-I", script, "--port", str(port)]
        if managed:
            args.append("--managed")
        # Inherit the manager's ready/EOF pipes. If Windows Tk cannot start,
        # fall back to the original WSL window.
        return subprocess.run(args).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def main(port: int, managed: bool = False):
    base = f"http://127.0.0.1:{port}"
    pending = Queue()
    root = tk.Tk()
    root.title("Gemvis Agenda")
    root.attributes("-topmost", True)
    root.geometry(f"400x560+{max(20, root.winfo_screenwidth() - 445)}+55")
    root.minsize(340, 300)

    families = {name.casefold(): name for name in font.families(root)}
    family = next(
        (families[name] for name in ("noto sans kr", "noto sans cjk kr", "malgun gothic", "apple sd gothic neo") if name in families),
        font.nametofont("TkDefaultFont").actual("family"),
    )
    background, surface, border = "#151b21", "#202930", "#34414b"
    text, muted, accent = "#f1f4f6", "#a9b7c1", "#acd4e3"
    green, purple = "#a3d9bc", "#c5b4e4"
    root.configure(background=background)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("Vertical.TScrollbar", background=border, troughcolor=background, gripcount=0,
                    bordercolor=background, arrowcolor=muted, lightcolor=border, darkcolor=border,
                    arrowsize=9)

    def label(parent, title, color=text, size=10, bold=False):
        return tk.Label(parent, text=title, fg=color, bg=parent["bg"], anchor="w",
                        font=(family, size, "bold" if bold else "normal"), padx=0, pady=0)

    def button(parent, title, command, bg=None, fg=accent):
        return tk.Button(parent, text=title, command=command, bg=bg or parent["bg"], fg=fg,
                         activebackground=border, activeforeground=text, disabledforeground=muted,
                         font=(family, 10, "bold"), relief="flat", borderwidth=0,
                         highlightthickness=0, padx=8, pady=4, cursor="hand2")

    frame = tk.Frame(root, background=background, padx=15, pady=12)
    frame.pack(fill="both", expand=True)
    toolbar = tk.Frame(frame, bg=background)
    toolbar.pack(fill="x")
    date_title = label(toolbar, "오늘", size=15, bold=True)
    date_title.pack(side="left")
    pin = tk.BooleanVar(value=True)
    tk.Checkbutton(toolbar, text="항상 위", variable=pin, font=(family, 10),
                   bg=background, fg=muted, selectcolor=surface, highlightthickness=0,
                   activebackground=background, activeforeground=text,
                   command=lambda: root.attributes("-topmost", pin.get())).pack(side="right")

    tabs = tk.Frame(frame, bg=border)
    tabs.pack(fill="x", pady=(12, 10))
    selected = "tasks"
    tab_buttons = {}
    for index, (key, name) in enumerate((("tasks", "할 일"), ("github", "GitHub"), ("calendar", "일정"))):
        tabs.columnconfigure(index, weight=1, uniform="tabs")
        tab = button(tabs, name, lambda page=key: switch(page), background, muted)
        tab.grid(row=0, column=index, sticky="ew", pady=(0, 2))
        tab_buttons[key] = tab

    task_form = tk.Frame(frame, bg=surface, highlightthickness=1, highlightbackground=border)
    draft = tk.StringVar()
    entry = tk.Entry(task_form, textvariable=draft, font=(family, 11), bg=surface, fg=text,
                     insertbackground=text, relief="flat", highlightthickness=0, width=10)
    entry.pack(side="left", fill="x", expand=True, padx=10, pady=8)
    hint = label(entry, "오늘 할 일 입력", muted, 11)
    hint.bind("<Button-1>", lambda event: entry.focus_set())
    editing_id = None
    edit_field = "text"
    edit_text = ""
    editor = None
    save_edit_button = None
    cancel_edit_button = None
    add_button = button(task_form, "추가", lambda: add_task(draft.get(), "add"), accent, background)
    add_button.configure(disabledforeground="#455c67")
    add_button.pack(side="right", padx=4, pady=4)

    progress = tk.Frame(frame, bg=background)
    ratio = label(progress, "오늘 완료", muted, 10, True)
    ratio.grid(row=0, column=0, sticky="w")
    percent = label(progress, "", green, 11, True)
    percent.grid(row=0, column=1, sticky="e")
    progress.columnconfigure(0, weight=1)
    track = tk.Frame(progress, bg=border, height=6)
    track.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(5, 0))
    fill = tk.Frame(track, bg=green)

    footer = tk.Frame(frame, bg=background)
    footer.pack(side="bottom", fill="x", pady=(8, 0))
    button(footer, "새로고침", lambda: refresh()).pack(side="right")
    button(footer, "캘린더 열기", lambda: webbrowser.open(base + "/calendar")).pack(side="right")
    status = label(footer, "불러오는 중…", muted, 9)
    status.pack(side="left", fill="x", expand=True)

    viewport = tk.Frame(frame, bg=background)
    viewport.pack(fill="both", expand=True)
    scroll = ttk.Scrollbar(viewport)
    canvas = tk.Canvas(viewport, background=background, highlightthickness=0, width=1, height=1,
                       yscrollcommand=scroll.set, yscrollincrement=18)
    scroll.configure(command=canvas.yview)
    canvas.pack(side="left", fill="both", expand=True)
    body = tk.Frame(canvas, bg=background)
    window = canvas.create_window(0, 0, window=body, anchor="nw")
    def resize_list(event):
        if event.widget == canvas:
            canvas.itemconfigure(window, width=event.width)
        canvas.configure(scrollregion=canvas.bbox("all"))
        if body.winfo_height() > canvas.winfo_height():
            if not scroll.winfo_manager():
                scroll.pack(side="right", fill="y", before=canvas)
        else:
            scroll.pack_forget()
            canvas.yview_moveto(0)

    body.bind("<Configure>", resize_list)
    canvas.bind("<Configure>", resize_list)

    def wheel(event):
        if body.winfo_height() > canvas.winfo_height():
            canvas.yview_scroll(-3 if event.num == 4 or event.delta > 0 else 3, "units")

    for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        root.bind(event, wheel)
    auto_id = None
    busy = False
    saving_input = False
    agenda = None
    row_buttons = []
    opener = build_opener(ProxyHandler({}))

    def update_actions():
        can_edit = not busy and agenda is not None
        entry.configure(state="readonly" if busy and saving_input else "normal", readonlybackground=surface)
        if not draft.get() and entry.focus_get() != entry:
            hint.place(x=0, rely=0.5, anchor="w")
        else:
            hint.place_forget()
        add_button.configure(state="normal" if can_edit and draft.get().strip() else "disabled")
        if editor is not None:
            editor.configure(state="disabled" if busy and saving_input else "normal")
            save_edit_button.configure(state="normal" if can_edit and (edit_field == "memo" or edit_text.strip()) else "disabled")
            cancel_edit_button.configure(state="disabled" if busy and saving_input else "normal")
        can_edit = can_edit and (editing_id is None or selected != "tasks")
        for button, available in row_buttons:
            button.configure(state="normal" if can_edit and available else "disabled")

    def request(action, path, method="GET", payload=None):
        try:
            data = json.dumps(payload).encode("utf-8") if payload is not None else None
            req = Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
            # The first agenda request may need to load the local embedding model.
            with opener.open(req, timeout=90 if action == "refresh" else 25) as response:
                result = json.load(response)
            if action == "merge":
                result["merged_from"] = payload["merge_from"]
            if action == "refresh":
                # The calendar's daily endpoint rolls unfinished work forward and
                # includes completed items, including those just synced from GitHub.
                today = result["today"]
                with opener.open(base + "/api/tasks?date=" + today, timeout=5) as response:
                    daily = json.load(response)["tasks"]
                upcoming = [row for row in result["tasks"] if row["date"] > today]
                result["tasks"] = daily + upcoming
            pending.put((action, result))
        except (OSError, ValueError):
            pending.put((action, None))

    def start(action, path, method="GET", payload=None):
        nonlocal busy, auto_id, saving_input
        if busy:
            return
        if auto_id is not None:
            root.after_cancel(auto_id)
            auto_id = None
        saving_input = action in ("add", "edit")
        busy = True
        status.config(text="불러오는 중…" if action == "refresh" else "할 일 저장 중…")
        update_actions()
        Thread(target=request, args=(action, path, method, payload), daemon=True).start()

    def refresh():
        nonlocal auto_id
        if editing_id is not None:
            if auto_id is not None:
                root.after_cancel(auto_id)
            auto_id = root.after(15000, refresh)
            return
        start("refresh", "/api/agenda")

    def add_task(task_text, action="record", github_issue=""):
        if agenda and task_text.strip() and not busy:
            start(action, "/api/tasks", "POST", {
                "text": task_text.strip(), "date": datetime.now().date().isoformat(), "github_issue": github_issue,
            })

    def edit_task(row, field="text"):
        nonlocal editing_id, edit_text, edit_field
        if busy or editing_id is not None:
            return
        editing_id, edit_field = row["id"], field
        edit_text = task_title(row) if field == "text" else row.get(field, "")
        render()
        update_actions()

    def finish_edit():
        nonlocal editing_id, edit_text
        if not busy:
            editing_id, edit_text = None, ""
            render()
            update_actions()
            status.configure(text="")
        return "break"

    def submit_edit():
        if editing_id and (edit_field == "memo" or edit_text.strip()) and not busy:
            start("edit", "/api/tasks/" + quote(editing_id, safe=""), "PATCH", {edit_field: edit_text.strip()})
        return "break"

    def inline_editor(parent, actions, compact=False):
        nonlocal editor, save_edit_button, cancel_edit_button
        box = tk.Text(parent, wrap="word", width=1, height=1, undo=True, font=(family, 10 if compact else 11),
                      bg=background, fg=text, insertbackground=accent, relief="flat", highlightthickness=1,
                      highlightcolor=accent, highlightbackground=border, padx=4, pady=3)
        editor = box
        box.insert("1.0", edit_text)
        box.edit_reset()
        box.edit_modified(False)
        if compact:
            box.pack(side="left", fill="x", expand=True)
        else:
            box.pack(fill="x", before=actions)
        save_edit_button = button(actions, "저장", submit_edit, accent, background)
        save_edit_button.pack(side="right", padx=(5, 0))
        cancel_edit_button = button(actions, "취소", finish_edit, border)
        cancel_edit_button.pack(side="right", padx=(5, 0))

        def resize(_event=None):
            lines = box.count("1.0", "end", "displaylines")
            height = max(3 if edit_field == "memo" else 1, min(6, lines[0] if lines else 1))
            if int(box["height"]) != height:
                box.configure(height=height)

        def changed(_event):
            nonlocal edit_text
            if box.edit_modified():
                edit_text = box.get("1.0", "end-1c")
                box.edit_modified(False)
                resize()
                update_actions()

        box.bind("<<Modified>>", changed)
        box.bind("<Configure>", resize)
        if edit_field == "memo":
            box.bind("<Control-Return>", lambda event: submit_edit())
            label(actions, "메모 · Ctrl+Enter 저장", muted, 9).pack(side="left")
        else:
            box.bind("<Return>", lambda event: submit_edit())
        box.bind("<Escape>", lambda event: finish_edit())
        box.focus_set()
        box.mark_set("insert", "end-1c")
        box.see("insert")

    def switch(page):
        nonlocal selected
        selected = page
        if page == "tasks":
            task_form.pack(fill="x", before=viewport, pady=(0, 8))
            progress.pack(fill="x", before=viewport, pady=(0, 8))
        else:
            task_form.pack_forget()
            progress.pack_forget()
        render(reset=True)
        update_actions()

    def task_update(row, **changes):
        action = "complete" if changes.get("completed") else "progress"
        start(action, "/api/tasks/" + quote(row["id"], safe=""), "PATCH", changes)

    def row_action(parent, title, command, available=True):
        control = button(parent, title, command, border)
        control.pack(side="right", padx=(5, 0))
        row_buttons.append((control, available))

    def heading(title, color=muted):
        label(body, title, color, 10, True).pack(anchor="w", pady=(7, 5))

    def card(title, active=False, editing=False):
        outer = tk.Frame(body, bg=green if active else surface)
        outer.pack(fill="x", pady=(0, 5))
        panel = tk.Frame(outer, bg="#21352f" if active else surface, padx=10, pady=9)
        panel.pack(fill="x", padx=(3 if active else 0, 0))
        if not editing or edit_field == "memo":
            caption = label(panel, title, size=11, bold=True)
            caption.configure(justify="left", wraplength=280)
            caption.pack(fill="x")
            panel.bind("<Configure>", lambda event: caption.configure(wraplength=max(100, event.width - 22)))
        actions = tk.Frame(panel, bg=panel["bg"])
        actions.pack(fill="x", pady=(6, 0))
        if editing:
            inline_editor(panel, actions)
        return actions

    def set_issue(row, ref):
        start("issue", "/api/tasks/" + quote(row["id"], safe=""), "PATCH", {"github_issue": ref})

    def merge_issue(row, match):
        source = next((item for item in agenda["tasks"] if item["id"] == match["merge_from"]), None)
        if not source or busy:
            return
        if messagebox.askyesno("할 일 합치기",
                f"‘{task_title(source)}’ 카드를 ‘{task_title(row)}’에 합칠까요?\n\n"
                "현재 제목과 날짜를 유지하고 메모와 이슈를 가져옵니다.", parent=root):
            start("merge", "/api/tasks/" + quote(row["id"], safe="") + "/merge", "POST",
                  {"merge_from": source["id"], "github_issue": match["reference"]})

    def task_details(parent, row, before=None):
        panel = tk.Frame(parent, bg=parent["bg"])
        panel.pack(fill="x", before=before)

        def detail(value):
            caption = label(panel, value, muted, 9)
            caption.configure(justify="left", wraplength=265)
            caption.pack(fill="x", pady=(4, 0))
            caption.bind("<Configure>", lambda event: event.widget.configure(wraplength=max(1, event.width - 2)))

        memo = row.get("memo")
        if memo:
            detail(memo if len(memo) <= 150 else memo[:150] + "…")
        ref = row.get("github_issue")
        if ref:
            repo, _, number = ref.partition("#")
            link = tk.Frame(panel, bg=panel["bg"])
            link.pack(fill="x", pady=(4, 0))
            row_action(link, "연결 해제", lambda: set_issue(row, ""))
            button(link, ref, lambda: webbrowser.open(
                f"https://github.com/{repo}/issues/{number}")).pack(side="left")
        elif not row.get("completed"):
            for match in agenda["github"].get("suggestions", {}).get(row["id"], []):
                reference = match["reference"]
                detail("이슈 후보 · " + match["title"])
                line = tk.Frame(panel, bg=panel["bg"])
                line.pack(fill="x", pady=(2, 0))
                if match.get("merge_from"):
                    row_action(line, "할 일 합치기", lambda value=match: merge_issue(row, value))
                else:
                    row_action(line, "연결", lambda value=reference: set_issue(row, value))
                label(line, reference, accent, 9).pack(side="left")

    def render_tasks():
        today = agenda["today"]
        groups = {"작업 중": [], "오늘": [], "예정": [], "완료": []}
        for row in agenda["tasks"]:
            if row["date"] > today:
                if not row.get("completed"):
                    groups["예정"].append(row)
            elif row.get("completed"):
                groups["완료"].append(row)
            elif row.get("in_progress"):
                groups["작업 중"].append(row)
            else:
                groups["오늘"].append(row)
        done = len(groups["완료"])
        total = done + len(groups["오늘"]) + len(groups["작업 중"])
        fraction = done / total if total else 0
        ratio.configure(text=f"오늘 완료   {done} / {total}")
        percent.configure(text=f"{fraction:.0%}")
        fill.place(x=0, y=0, relheight=1, relwidth=fraction)
        if not total and not groups["예정"]:
            label(body, "오늘 남은 할 일이 없어요.", muted, 11).pack(pady=(36, 10))
            count = len(agenda["github"]["items"])
            if count:
                button(body, f"GitHub 작업 {count}건 보기", lambda: switch("github"), surface).pack()
        pending = groups["작업 중"] + groups["오늘"] + groups["예정"]
        sections = task_groups(pending)
        by_repo = len(sections) > 1
        if not by_repo:
            sections = [(name, groups[name]) for name in ("작업 중", "오늘", "예정") if groups[name]]
        for title, rows in sections:
            if by_repo:
                heading(f"{title or '기타 할 일'}   {len(rows)}건", accent)
            else:
                heading(f"{title}   {len(rows)}", green if title == "작업 중" else muted)
            for row in rows:
                active = row["date"] <= today and row.get("in_progress")
                editing = editing_id == row["id"]
                actions = card(task_title(row), active, editing)
                if editing:
                    continue
                task_details(actions.master, row, before=actions)
                when = "오늘" if row["date"] == today else row["date"][5:].replace("-", "/")
                if row.get("rollover_count"):
                    when = "이월 · " + row["original_date"][5:].replace("-", "/")
                if by_repo and active:
                    when = "작업 중"
                label(actions, when, green if active else muted, 9).pack(side="left")
                row_action(actions, "완료", lambda task=row: task_update(task, completed=True))
                row_action(actions, "대기로" if active else "시작",
                           lambda task=row: task_update(task, in_progress=not task.get("in_progress")))
                row_action(actions, "수정", lambda task=row: edit_task(task))
                row_action(actions, "메모", lambda task=row: edit_task(task, "memo"))

        if done:
            heading(f"완료   {done}", green)
            finished = sorted(groups["완료"], key=lambda item: item.get("completed_at") or "", reverse=True)
            for repo, rows in task_groups(finished):
                if repo is not None:
                    heading(f"{repo or '기타 할 일'}   {len(rows)}건")
                for row in rows:
                    if editing_id == row["id"] and edit_field == "memo":
                        card(task_title(row), editing=True)
                        continue
                    group = tk.Frame(body, bg=background)
                    group.pack(fill="x", pady=3)
                    line = tk.Frame(group, bg=background)
                    line.pack(fill="x")
                    if editing_id == row["id"]:
                        inline_editor(line, line, compact=True)
                        continue
                    row_action(line, "되돌리기", lambda task=row: task_update(task, completed=False))
                    row_action(line, "수정", lambda task=row: edit_task(task))
                    row_action(line, "메모", lambda task=row: edit_task(task, "memo"))
                    task_details(group, row)
                    caption = label(line, task_title(row), muted)
                    caption.configure(justify="left", wraplength=200, font=(family, 10, "overstrike"))
                    caption.pack(side="left", fill="x", expand=True)
                    caption.bind("<Configure>", lambda event: event.widget.configure(wraplength=max(1, event.width - 2)))

    def render_github():
        github = agenda["github"]
        groups = {}
        for row in github["items"]:
            groups.setdefault(row["repo"], []).append(row)
        for repo in github.get("failed_repositories", []):
            heading("조회 실패 · " + repo)
        if not groups and not github.get("failed_repositories"):
            empty_note(github, "열린 이슈·PR이 없어요.")
        for repo, rows in sorted(groups.items()):
            heading(f"{repo.rsplit('/', 1)[-1]}   {len(rows)}건")
            for row in rows:
                issue = row["kind"] == "issue"
                kind = "배정 이슈" if issue else "초안 PR" if row["state"] == "draft" else "내 PR"
                actions = card(row["title"])
                url = row.get("url", "")
                link = urlparse(url)
                reference = f"{repo}#{row['number']} "
                task = next((item for item in agenda["tasks"]
                             if (item["github_issue"].lower() == reference.strip().lower()
                                 if issue and item.get("github_issue") is not None
                                 else item["text"].startswith(reference))), None)
                title = "할 일로 기록"
                if task:
                    title = "완료" if task.get("completed") else "작업 중" if task.get("in_progress") else "기록됨"
                issue_id = reference.strip() if issue else ""
                row_action(actions, title, lambda value=(row["title"] if issue else reference + row["title"]), ref=issue_id:
                           add_task(value, github_issue=ref), task is None)
                if link.scheme == "https" and link.hostname == "github.com":
                    button(actions, "열기", lambda href=url: webbrowser.open(href)).pack(side="right")
                label(actions, f"{kind}  #{row['number']}", green if issue else purple, 9).pack(side="left")

    def render_calendar():
        calendar = agenda["calendar"]
        if not calendar["items"]:
            empty_note(calendar, "예정된 일정이 없어요.")
        for row in calendar["items"]:
            value = row["start"]
            when = value[5:].replace("-", "/") + " 종일" if len(value) == 10 else (
                datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().strftime("%m/%d %H:%M")
            )
            actions = card(row["title"] or "제목 없는 일정")
            label(actions, when, accent).pack(side="left")

    def render(reset=False):
        nonlocal editor
        editor = None
        offset = 0 if reset else canvas.yview()[0]
        for child in body.winfo_children():
            child.destroy()
        row_buttons.clear()
        for key, tab in tab_buttons.items():
            active = selected == key
            tab.configure(bg=surface if active else background, fg=accent if active else muted)
            tab.grid_configure(pady=(0, 0 if active else 2))
        if agenda:
            day = datetime.fromisoformat(agenda["today"])
            weekday = "월화수목금토일"[day.weekday()]
            date_title.configure(text=f"{day.month}월 {day.day}일  {weekday}요일")
            remaining = sum(not row.get("completed") for row in agenda["tasks"])
            tab_buttons["tasks"].configure(text=f"할 일  {remaining}")
            tab_buttons["github"].configure(text=f"GitHub  {len(agenda['github']['items'])}")
            tab_buttons["calendar"].configure(text=f"일정  {len(agenda['calendar']['items'])}")
            {"tasks": render_tasks, "github": render_github, "calendar": render_calendar}[selected]()
        body.update_idletasks()
        canvas.yview_moveto(offset)

    def empty_note(source, fallback):
        note = {
            "unconfigured": "연동 설정 전이에요.",
            "error": "불러오지 못했어요. 연동 설정을 확인해 주세요.",
        }.get(source["status"], fallback)
        heading(note)

    def poll():
        nonlocal busy, auto_id, agenda
        try:
            action, data = pending.get_nowait()
        except Empty:
            pass
        else:
            busy = False
            if data is None:
                status.config(text="Gemvis에 연결하지 못했어요." if action == "refresh" else "할 일을 저장하지 못했어요.")
            elif action == "merge":
                agenda["tasks"] = [data if item["id"] == data["id"] else item for item in agenda["tasks"]
                                   if item["id"] != data["merged_from"]]
                render()
                status.config(text="할 일을 합쳤어요.")
            elif action in ("edit", "issue"):
                agenda["tasks"] = [data if row["id"] == data["id"] else row for row in agenda["tasks"]]
                finish_edit()
                if action == "issue":
                    status.config(text="이슈를 연결했어요." if data.get("github_issue") else "이슈 연결을 해제했어요.")
                else:
                    status.config(text="메모를 저장했어요." if edit_field == "memo" else "할 일을 수정했어요.")
            elif action == "refresh":
                agenda = data
                render()
                status.config(text=datetime.now().strftime("%H:%M 갱신"))
            else:
                remaining = [row for row in agenda["tasks"] if row["id"] != data["id"]]
                agenda["tasks"] = [data, *remaining]
                if action == "add":
                    draft.set("")
                render(reset=action in ("add", "progress"))
                status.config(text="할 일을 완료했어요." if action == "complete" else "할 일을 저장했어요.")
            update_actions()
            now = datetime.now()
            until_tomorrow = 86400 - (now.hour * 3600 + now.minute * 60 + now.second)
            delay = 1 if action in ("merge", "issue", "add", "record", "edit") and data else min(300, until_tomorrow)
            if action == "refresh" and data is None:
                delay = 15
            if data is not None and agenda["today"] != now.date().isoformat():
                delay = 1
            auto_id = root.after(delay * 1000, refresh)
        root.after(150, poll)

    entry.bind("<FocusIn>", lambda event: hint.place_forget())
    entry.bind("<FocusOut>", lambda event: update_actions())
    switch("tasks")
    entry.bind("<Return>", lambda _event: add_task(draft.get(), "add"))
    draft.trace_add("write", lambda *_args: update_actions())
    if managed:
        # EOF also closes the window if the parent is stopped unexpectedly.
        closed = Event()

        def watch_parent():
            os.read(sys.stdin.fileno(), 1)
            closed.set()

        def check_parent():
            if closed.is_set():
                root.destroy()
            else:
                root.after(150, check_parent)

        Thread(target=watch_parent, daemon=True).start()
        check_parent()
        root.update_idletasks()
        print("ready", flush=True)
        root.after(800, refresh)
    else:
        refresh()
    poll()
    root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int)
    parser.add_argument("--managed", action="store_true")
    args = parser.parse_args()
    if args.port is None:
        from server_port import server_port
        args.port = server_port()
    if not 1 <= args.port <= 65535:
        parser.error("invalid local port")
    if not run_windows_widget(args.port, args.managed):
        main(args.port, args.managed)
