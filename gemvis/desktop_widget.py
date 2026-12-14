"""Manage only the agenda window started by this server."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event, Lock, Thread

from scripts.server_port import server_port

SETTING = Path.home() / ".gemvis" / "agenda-widget"
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "agenda_widget.py"


def enabled():
    try:
        return SETTING.read_text().strip() == "1"
    except FileNotFoundError:
        return os.getenv("GEMVIS_AGENDA_WIDGET") == "1"


def _port():
    # Direct uvicorn launches (including the Windows login shortcut) can
    # override the saved port. Apply a changed preference only on restart.
    for i, arg in enumerate(sys.argv):
        if arg == "--port" and i + 1 < len(sys.argv):
            return int(sys.argv[i + 1])
        if arg.startswith("--port="):
            return int(arg.split("=", 1)[1])
    return server_port()


class DesktopWidget:
    def __init__(self):
        self._lock = Lock()
        self._child = None
        self.port = _port()

    def _running(self):
        return self._child is not None and self._child.poll() is None

    def status(self):
        with self._lock:
            return {"enabled": enabled(), "running": self._running()}

    def _open(self):
        if self._running():
            return
        python = sys.executable
        if os.getenv("WSL_DISTRO_NAME") and Path("/usr/bin/python3").is_file():
            # WSL's system Tk includes the desktop fonts and display integration.
            python = "/usr/bin/python3"
        child = subprocess.Popen(
            [python, str(SCRIPT), "--port", str(self.port), "--managed"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._child = child
        ready = Event()

        def check_window():
            if child.stdout.readline().strip() == b"ready":
                ready.set()
            child.stdout.close()

        Thread(target=check_window, daemon=True).start()
        if not ready.wait(4) or not self._running():
            self._close()
            raise OSError("Could not open desktop widget")

    def _close(self):
        if self._child is None:
            return
        self._child.stdin.close()
        try:
            self._child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self._child.kill()
            self._child.wait()
        self._child = None

    def restore(self):
        with self._lock:
            if enabled():
                self._open()

    def shutdown(self):
        with self._lock:
            self._close()

    def set_enabled(self, value):
        with self._lock:
            SETTING.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            running = self._running()
            with tempfile.NamedTemporaryFile(dir=SETTING.parent, delete=False, mode="w") as f:
                f.write("1" if value else "0")
            tmp = Path(f.name)
            try:
                if value:
                    self._open()
                tmp.replace(SETTING)
            except OSError:
                if not running:
                    self._close()
                raise
            finally:
                tmp.unlink(missing_ok=True)
            if not value:
                self._close()
            return {"enabled": value, "running": self._running()}


widget = DesktopWidget()
