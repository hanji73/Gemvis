"""Windows desktop agenda. Run while the local Gemvis server is running."""
import argparse
import json
from datetime import datetime
from queue import Empty, Queue
from threading import Thread
from urllib.request import build_opener, ProxyHandler
import tkinter as tk
from tkinter import ttk
import webbrowser


def main(port: int):
    base = f"http://127.0.0.1:{port}"
    pending = Queue()
    root = tk.Tk()
    root.title("Gemvis · 오늘 일정")
    root.attributes("-topmost", True)
    root.geometry(f"380x490+{max(20, root.winfo_screenwidth() - 425)}+55")
    root.minsize(300, 180)

    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    toolbar = ttk.Frame(frame)
    toolbar.pack(fill="x")
    ttk.Button(toolbar, text="캘린더 열기", command=lambda: webbrowser.open(base + "/calendar")).pack(side="left")
    pin = tk.BooleanVar(value=True)
    ttk.Checkbutton(toolbar, text="항상 위", variable=pin,
        command=lambda: root.attributes("-topmost", pin.get())).pack(side="right")
    status = ttk.Label(frame, text="불러오는 중…")
    status.pack(anchor="w", pady=(10, 6))
    body_frame = ttk.Frame(frame)
    body_frame.pack(fill="both", expand=True)
    scroll = ttk.Scrollbar(body_frame)
    scroll.pack(side="right", fill="y")
    body = tk.Text(body_frame, wrap="word", relief="flat", state="disabled",
                   padx=6, pady=6, yscrollcommand=scroll.set)
    body.pack(side="left", fill="both", expand=True)
    scroll.configure(command=body.yview)
    auto_id = None
    busy = False

    def fetch():
        try:
            opener = build_opener(ProxyHandler({}))
            with opener.open(base + "/api/agenda", timeout=25) as response:
                pending.put(json.load(response))
        except (OSError, ValueError):
            pending.put(None)

    def refresh():
        nonlocal busy, auto_id
        if busy:
            return
        if auto_id is not None:
            root.after_cancel(auto_id)
            auto_id = None
        busy = True
        status.config(text="불러오는 중…")
        Thread(target=fetch, daemon=True).start()

    def date_label(value):
        if len(value) == 10:
            return value[5:].replace("-", "/") + " 종일"
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().strftime("%m/%d %H:%M")

    def render(data):
        today = data["today"]
        status.config(text=f"{today} · 앞으로 7일")
        body.configure(state="normal")
        body.delete("1.0", "end")
        groups = [
            ("Gemvis 할 일", [
                f"{'지난 할 일' if row['date'] < today else row['date'][5:]}  {row['text']}"
                for row in data["tasks"][:7]
            ], "남은 할 일이 없어요."),
            ("구글 캘린더", [
                f"{date_label(row['start'])}  {row['title'] or '제목 없는 일정'}"
                for row in data["calendar"]["items"][:7]
            ], "예정된 일정이 없어요."),
            ("GitHub", [
                f"{row['repo'].rsplit('/', 1)[-1]} #{row['number']}  {row['title']}"
                for row in data["github"]["items"][:8]
            ], "열린 이슈·PR이 없어요."),
        ]
        for index, (heading, rows, empty) in enumerate(groups):
            if index:
                key = ("calendar", "github")[index - 1]
                source = data[key]["status"]
                if source == "unconfigured":
                    empty = "연동 설정 전이에요."
                elif source == "error":
                    empty = "불러오지 못했어요. 연동 설정을 확인해 주세요."
            body.insert("end", heading + "\n", ("heading",))
            body.insert("end", ("\n".join("  " + row for row in rows) if rows else "  " + empty) + "\n\n")
        body.configure(state="disabled")

    def poll():
        nonlocal busy, auto_id
        try:
            data = pending.get_nowait()
        except Empty:
            pass
        else:
            busy = False
            if data is not None:
                render(data)
            else:
                status.config(text="Gemvis에 연결하지 못했어요. 다시 시도해 주세요.")
            auto_id = root.after(300_000, refresh)
        root.after(150, poll)

    body.tag_configure("heading", font=("Segoe UI", 10, "bold"))
    ttk.Button(frame, text="새로고침", command=refresh).pack(anchor="e", pady=(7, 0))
    refresh()
    poll()
    root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("invalid local port")
    main(args.port)
