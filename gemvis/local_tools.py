"""Local-only dashboard note and per-user Windows login shortcut."""
import base64
import getpass
import os
from pathlib import Path
import shutil
import socket
from scripts.server_port import configured_port, PORT_FILE
from gemvis.desktop_widget import widget
import subprocess
import sys
import tempfile
from threading import Lock
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
NOTE = Path.home() / ".gemvis" / "memo.txt"
_lock = Lock()


def local_only(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if (not request.client or request.client.host not in {"127.0.0.1", "::1"}
            or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or request.headers.get("x-gemvis-local") != "1"):
        raise HTTPException(403)
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers["host"]:
        raise HTTPException(403)


router = APIRouter(prefix="/api/local", dependencies=[Depends(local_only)])


class Memo(BaseModel):
    text: str = Field(max_length=10000)


@router.get("/memo")
def read_memo():
    try:
        return {"text": NOTE.read_text(encoding="utf-8")}
    except FileNotFoundError:
        return {"text": ""}


@router.put("/memo")
def save_memo(memo: Memo):
    with _lock:
        if not memo.text.strip():
            NOTE.unlink(missing_ok=True)
            return {"text": ""}
        NOTE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=NOTE.parent, delete=False, mode="w", encoding="utf-8") as f:
            tmp = Path(f.name)
            try:
                f.write(memo.text)
                f.close()
                tmp.replace(NOTE)
            finally:
                tmp.unlink(missing_ok=True)
        return memo


# Only fixed server arguments and trusted runtime paths are used. No command
# or path is accepted from the browser.
def launch_command(port):
    args = ["-m", "uvicorn", "gemvis.api:app", "--host", "127.0.0.1",
            "--port", str(port)]
    if sys.platform == "win32":
        return [sys.executable, *args]
    distro = os.getenv("WSL_DISTRO_NAME")
    if distro and shutil.which("wsl.exe"):
        return ["wsl.exe", "--distribution", distro, "--user", getpass.getuser(),
                "--cd", str(ROOT), "--exec", sys.executable, *args]
    return None


_SHORTCUT = r"""
$ErrorActionPreference = 'Stop'
$path = Join-Path ([Environment]::GetFolderPath('Startup')) 'Gemvis Server.lnk'
$shell = New-Object -ComObject WScript.Shell
$exists = Test-Path -LiteralPath $path
$link = $shell.CreateShortcut($path)
if ($exists -and $link.Description -ne 'Gemvis local server') { throw 'Shortcut conflict' }
if ($mode -eq 'enable') {
    $link.TargetPath = $target
    $link.Arguments = $arguments
    $link.WorkingDirectory = $working
    $link.Description = 'Gemvis local server'
    $link.WindowStyle = 7
    $link.Save()
} elseif ($mode -eq 'disable' -and $exists) {
    Remove-Item -LiteralPath $path
}
if (Test-Path -LiteralPath $path) { 'enabled' } else { 'disabled' }
"""


def startup(enabled: bool | None = None, port: int = 8000):
    command = launch_command(port)
    shell = shutil.which("powershell.exe")
    if not command or not shell:
        return {"supported": False, "enabled": False}
    mode = "status" if enabled is None else "enable" if enabled else "disable"
    wsl = command[0] == "wsl.exe"
    def quote(value):
        return "'" + value.replace("'", "''") + "'"
    script = (f"$mode='{mode}'\n"
              f"$arguments={quote(subprocess.list2cmdline(command[1:]))}\n"
              + ("$target=Join-Path $env:WINDIR 'System32\\wsl.exe'\n$working=$env:USERPROFILE\n"
                 if wsl else f"$target={quote(command[0])}\n$working={quote(str(ROOT))}\n")
              + _SHORTCUT)
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    try:
        result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                                capture_output=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(503, "Windows startup unavailable") from exc
    status = result.stdout.strip()
    if status not in (b"enabled", b"disabled"):
        raise HTTPException(503, "Unknown startup status")
    return {"supported": True, "enabled": status == b"enabled"}


class StartupOption(BaseModel):
    enabled: bool
    port: int = Field(ge=1024, le=65535)


@router.get("/startup")
def startup_status():
    return {**startup(), "port": configured_port()}


@router.put("/startup")
def set_startup(option: StartupOption, request: Request):
    with _lock:
        port = option.port
        if port != configured_port() and port != request.scope["server"][1]:
            with socket.socket() as probe:
                try:
                    probe.bind(("127.0.0.1", port))
                except OSError as exc:
                    raise HTTPException(409, "Port unavailable") from exc
        PORT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=PORT_FILE.parent, delete=False, mode="w") as f:
            f.write(str(port))
        tmp = Path(f.name)
        try:
            result = startup(option.enabled, port)
            if result["enabled"] != option.enabled:
                raise HTTPException(503, "Startup change failed")
            tmp.replace(PORT_FILE)
        finally:
            tmp.unlink(missing_ok=True)
        return {**result, "port": port}


class WidgetOption(BaseModel):
    enabled: bool


@router.get("/widget")
def get_widget():
    return widget.status()


@router.put("/widget")
def update_widget(option: WidgetOption):
    try:
        return widget.set_enabled(option.enabled)
    except OSError as exc:
        raise HTTPException(503, "Desktop widget unavailable") from exc
