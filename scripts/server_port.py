"""Shared by the server, launcher and standalone desktop widget."""
import os
from pathlib import Path

PORT_FILE = Path.home() / ".gemvis" / "server-port"


def configured_port():
    try:
        port = int(PORT_FILE.read_text().strip())
        if 1024 <= port <= 65535:
            return port
    except (OSError, ValueError):
        pass
    return 8000


def server_port():
    return int(os.environ.get("BACKEND_PORT") or configured_port())


if __name__ == "__main__":
    print(server_port())
