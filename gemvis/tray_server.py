"""Loopback server owned by the Windows tray process via a private stdin pipe."""
import os
from threading import Thread

import uvicorn

from scripts.server_port import server_port


class TrayServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            print(f"GEMVIS_PORT={self.config.port}", flush=True)


def main():
    port = server_port()
    server = TrayServer(uvicorn.Config(
        "gemvis.api:app", host="127.0.0.1", port=port, access_log=False,
    ))

    def control():
        # EOF means the tray closed. No HTTP shutdown endpoint is exposed.
        os.read(0, 1)
        server.should_exit = True

    Thread(target=control, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
