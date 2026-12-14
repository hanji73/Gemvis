#!/usr/bin/env python3
"""Gemvis entry point."""

import os

import uvicorn
from scripts.server_port import server_port


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


if __name__ == "__main__":
    # Watching the whole repository is expensive when it also contains the
    # venv, model snapshots, llama.cpp and frontend dependencies. Production-
    # style local runs therefore stay quiet; developers can opt into a narrow
    # Python-source watcher with GEMVIS_DEV_RELOAD=1.
    reload_enabled = _env_flag("GEMVIS_DEV_RELOAD")
    options = {
        "host": "0.0.0.0",
        "port": server_port(),
        "reload": reload_enabled,
    }
    if reload_enabled:
        options["reload_dirs"] = ["gemvis"]
    uvicorn.run(
        "gemvis.api:app",
        **options,
    )
