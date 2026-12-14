"""Optional local llama.cpp process for direct Gemvis / login launches."""
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import subprocess
import time
from urllib.request import ProxyHandler, build_opener

from gemvis import config

logger = logging.getLogger(__name__)


def model_ready():
    try:
        opener = build_opener(ProxyHandler({}))
        with opener.open(config.LLM_BASE_URL + "/models", timeout=2) as response:
            return any(item["id"] == config.LLM_MODEL for item in json.load(response)["data"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


@contextmanager
def local_llama():
    if os.getenv("GEMVIS_MANAGE_LLAMA") != "1":
        yield
        return
    port = int(os.environ["LLAMA_PORT"])
    if config.LLM_BASE_URL != f"http://127.0.0.1:{port}/v1":
        raise RuntimeError("Managed llama-server must use LLAMA_PORT on loopback")
    if model_ready():
        yield
        return
    args = [
        os.environ["LLAMA_SERVER_BIN"], "--host", "127.0.0.1", "--port", str(port),
        "--model", os.environ["LLM_MODEL_PATH"], "--alias", config.LLM_MODEL,
        "--ctx-size", os.getenv("LLAMA_CTX_SIZE", "32768"),
        "--parallel", os.getenv("LLAMA_PARALLEL", "1"),
        "-ngl", "auto", "--jinja", "--reasoning", "off", "--offline", "--no-webui",
        "--cors-origins", f"http://127.0.0.1:{port}",
    ]
    if os.getenv("LLAMA_MMPROJ"):
        args.extend(["--mmproj", os.environ["LLAMA_MMPROJ"]])
    log = Path.home() / ".gemvis" / "llama-server.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w") as output:
        process = subprocess.Popen(args, stdout=output, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 150
        while True:
            if process.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError(f"llama-server did not start. See {log}")
            if model_ready():
                break
            time.sleep(0.5)
        logger.info("Local llama-server ready on port %d", port)
        yield
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
