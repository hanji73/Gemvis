from unittest.mock import Mock

import pytest

from gemvis import local_llama, llm_client


def test_managed_process_lifetime(monkeypatch, tmp_path):
    monkeypatch.setattr(local_llama.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(local_llama.config, "LLM_BASE_URL", "http://127.0.0.1:8081/v1")
    for key, value in {"GEMVIS_MANAGE_LLAMA": "1", "LLAMA_PORT": "8081",
                       "LLAMA_SERVER_BIN": "llama-server", "LLM_MODEL_PATH": "model.gguf",
                       "LLAMA_MMPROJ": "vision.gguf"}.items():
        monkeypatch.setenv(key, value)
    launch = Mock()
    launch.return_value.poll.return_value = None
    monkeypatch.setattr(local_llama.subprocess, "Popen", launch)
    monkeypatch.setattr(local_llama, "model_ready", Mock(side_effect=[False, True, True]))
    with local_llama.local_llama():
        args = launch.call_args.args[0]
        assert args[args.index("--port") + 1] == "8081"
        assert args[args.index("--mmproj") + 1] == "vision.gguf"
        launch.return_value.terminate.assert_not_called()
    launch.return_value.terminate.assert_called_once()
    with local_llama.local_llama():
        launch.assert_called_once()
    launch.return_value.terminate.assert_called_once()


def test_block_unrelated_server(monkeypatch):
    monkeypatch.setenv("GEMVIS_MANAGE_LLAMA", "1")
    monkeypatch.setattr(llm_client, "model_ready", lambda: False)
    with pytest.raises(RuntimeError, match="unavailable"):
        llm_client._client()
