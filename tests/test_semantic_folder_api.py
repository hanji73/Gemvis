"""API contract tests for semantic folder organization."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

import gemvis.api as api_module
import gemvis.config as config


class FakeSemanticFolderService:
    def __init__(self):
        self.started_with = None
        self.materialize_calls = 0

    def status(self):
        return {
            "state": "ready",
            "model_name": "google/embeddinggemma-300m",
            "model_available": True,
            "progress": {"total_files": 2, "processed_files": 2},
            "clusters": [{"id": "cluster-01", "label": "python", "file_count": 2, "files": []}],
            "output_root": "/tmp/organized",
        }

    def start_build(self, records, cluster_count=None):
        self.started_with = (records, cluster_count)
        return True

    def materialize(self):
        self.materialize_calls += 1
        return {
            "status": "created",
            "snapshot_path": "/tmp/organized/snapshot-1",
            "file_count": 2,
            "cluster_count": 1,
        }


class FakeGraph:
    def get_file_nodes(self):
        return [
            {"name": "/tmp/a.md", "analysis_status": "completed"},
            {"name": "/tmp/b.md", "analysis_status": "completed"},
        ]


class SemanticFolderApiTests(unittest.TestCase):
    def setUp(self):
        self.original_service = getattr(api_module, "semantic_folder_service", None)
        self.original_graph = api_module.graph
        self.service = FakeSemanticFolderService()
        api_module.semantic_folder_service = self.service
        api_module.graph = FakeGraph()
        self.client = TestClient(api_module.app)

    def tearDown(self):
        api_module.semantic_folder_service = self.original_service
        api_module.graph = self.original_graph

    def test_status_returns_cluster_preview(self):
        response = self.client.get("/api/semantic-folders")

        self.assertEqual(200, response.status_code)
        self.assertEqual("ready", response.json()["state"])
        self.assertEqual("python", response.json()["clusters"][0]["label"])

    def test_index_starts_from_backend_graph_records(self):
        response = self.client.post("/api/semantic-folders/index", json={"cluster_count": 1})

        self.assertEqual(202, response.status_code)
        records, cluster_count = self.service.started_with
        self.assertEqual(2, len(records))
        self.assertEqual(1, cluster_count)

    def test_materialize_returns_created_snapshot(self):
        response = self.client.post("/api/semantic-folders/materialize")

        self.assertEqual(200, response.status_code)
        self.assertEqual("created", response.json()["status"])
        self.assertEqual(1, self.service.materialize_calls)


class EmbeddingGemmaConfigurationTests(unittest.TestCase):
    def test_embeddinggemma_is_the_default_model(self):
        self.assertEqual("google/embeddinggemma-300m", config.EMBEDDING_MODEL)

    def test_model_registry_contains_embeddinggemma(self):
        from scripts.download_models import load_registry

        model = load_registry()["models"]["embeddinggemma-300m"]
        self.assertEqual("google/embeddinggemma-300m", model["repo_id"])
        self.assertTrue(model["requires_auth"])


if __name__ == "__main__":
    unittest.main()
