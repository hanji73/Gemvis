"""Regression tests for local setup/start runtime resolution."""

from __future__ import annotations

import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import uvicorn


ROOT = Path(__file__).resolve().parents[1]


def _run(script: str, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / script), *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )


def _fake_llama_server(tmp_path: Path) -> Path:
    binary = tmp_path / "llama server"
    binary.write_text(
        "#!/usr/bin/env bash\n"
        "if [ \"${1:-}\" = \"--version\" ]; then\n"
        "  echo 'fake llama.cpp CPU build'\n"
        "fi\n",
        encoding="utf-8",
    )
    binary.chmod(0o755)
    return binary


class RuntimeScriptTests(unittest.TestCase):
    def test_model_downloader_defaults_to_project_local_huggingface_cache(self) -> None:
        """Use project-local model cache while retaining the user's login token."""
        with tempfile.TemporaryDirectory() as home:
            env = os.environ.copy()
            env["HOME"] = home
            env.pop("HF_HOME", None)
            env.pop("HF_TOKEN_PATH", None)

            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import os; import scripts.download_models; "
                    "print(os.environ['HF_HOME']); print(os.environ['HF_TOKEN_PATH']); "
                    "print(os.environ['HF_HUB_DISABLE_XET'])",
                ],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
                timeout=15,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(
                [
                    str(ROOT / "models" / ".cache" / "huggingface"),
                    str(Path(home) / ".cache" / "huggingface" / "token"),
                    "1",
                ],
                result.stdout.splitlines(),
            )

    def test_start_diagnose_resolves_explicit_local_runtime(self) -> None:
        """A local model and binary must be usable without PATH or network access."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            binary = _fake_llama_server(tmp_path)
            model = tmp_path / "model with spaces.gguf"
            model.write_bytes(b"test-model")

            env = os.environ.copy()
            env.update(
                {
                    "LLAMA_SERVER_BIN": str(binary),
                    "LLM_MODEL_PATH": str(model),
                    "GEMVIS_GPU_BACKEND": "cpu",
                    "LLAMA_CTX_SIZE": "4096",
                    "LLAMA_PARALLEL": "1",
                }
            )

            result = _run("start_mac.sh", "--diagnose", "--no-browser", env=env)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(f"llama_server={binary}", result.stdout)
            self.assertIn("model_source=local", result.stdout)
            self.assertIn(f"model_path={model}", result.stdout)
            self.assertIn("backend=cpu", result.stdout)
            self.assertIn("context=4096", result.stdout)
            self.assertIn("parallel=1", result.stdout)
            self.assertIn("vision=text-only", result.stdout)

    def test_start_diagnose_rejects_missing_explicit_model(self) -> None:
        """An explicit bad path must fail clearly instead of silently downloading."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            binary = _fake_llama_server(tmp_path)
            missing = tmp_path / "missing.gguf"
            env = os.environ.copy()
            env.update(
                {
                    "LLAMA_SERVER_BIN": str(binary),
                    "LLM_MODEL_PATH": str(missing),
                    "GEMVIS_GPU_BACKEND": "cpu",
                }
            )

            result = _run("start_mac.sh", "--diagnose", env=env)

            self.assertNotEqual(result.returncode, 0)
            output = result.stdout + result.stderr
            self.assertIn("LLM_MODEL_PATH", output)
            self.assertIn(str(missing), output)

    def test_setup_diagnose_honors_explicit_cpu_override(self) -> None:
        """Hardware auto-detection must retain a deterministic user override."""
        result = _run("setup_mac.sh", "--diagnose", "--gpu", "cpu")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("requested_backend=cpu", result.stdout)
        self.assertIn("selected_backend=cpu", result.stdout)

    def test_run_py_uses_backend_port_from_environment(self) -> None:
        """The start script's BACKEND_PORT setting must reach uvicorn."""
        called: dict[str, object] = {}

        def fake_run(app: str, **kwargs) -> None:
            called["app"] = app
            called.update(kwargs)

        with patch.dict(os.environ, {"BACKEND_PORT": "18000"}), patch.object(
            uvicorn, "run", fake_run
        ):
            runpy.run_path(str(ROOT / "run.py"), run_name="__main__")

        self.assertEqual(
            called,
            {
                "app": "gemvis.api:app",
                "host": "0.0.0.0",
                "port": 18000,
                "reload": False,
            },
        )

    def test_run_py_enables_narrow_reload_only_when_requested(self) -> None:
        called: dict[str, object] = {}

        def fake_run(app: str, **kwargs) -> None:
            called["app"] = app
            called.update(kwargs)

        with patch.dict(os.environ, {"GEMVIS_DEV_RELOAD": "1"}), patch.object(
            uvicorn, "run", fake_run
        ):
            runpy.run_path(str(ROOT / "run.py"), run_name="__main__")

        self.assertTrue(called["reload"])
        self.assertEqual(["gemvis"], called["reload_dirs"])


if __name__ == "__main__":
    unittest.main()
