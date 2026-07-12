#!/usr/bin/env python3
"""Gemvis entry point."""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "gemvis.api:app",
        host="0.0.0.0",
        port=int(os.environ.get("BACKEND_PORT", "8000")),
        reload=True,
    )
