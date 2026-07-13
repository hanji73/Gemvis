"""API contract tests for semantic folder organization."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

import gemvis.api as api_module
import gemvis.config as config
from gemvis.semantic_folders import HIERARCHY_VERSION, REPRESENTATION_VERSION


class FakeSemanticFolderService:
    def __init__(self):
        self.started_with = None
        self.materialize_calls = 0

    def status(self):
        folder_plan = {
            "plan_id": "plan-v3",
            "hierarchy_version": HIERARCHY_VERSION,
            "representation_version": REPRESENTATION_VERSION,
            "domains": [
                {
                    "id": "domain-engineering",
                    "label": "소프트웨어 엔지니어링",
                    "folder_name": "01_소프트웨어 엔지니어링",
                    "ordinal": 1,
                    "file_count": 2,
                    "confidence": 0.87,
                    "topics": [
                        {
                            "id": "topic-python",
                            "label": "Python API",
                            "folder_name": "01_Python API",
                            "ordinal": 1,
                            "file_count": 2,
                            "cohesion": 0.91,
                            "confidence": 0.87,
                            "files": [
                                {
                                    "source": "/tmp/a.md",
                                    "file_name": "a.md",
                                    "link_name": "a.md",
                                    "relative_link": "01_소프트웨어 엔지니어링/01_Python API/a.md",
                                    "duplicate_key": "a.md",
                                    "similarity": 0.93,
                                    "confidence": 0.88,
                                    "reasons": ["implementation evidence"],
                                    "warnings": [],
                                }
                            ],
                        }
                    ],
                }
            ],
            "preview_links": [
                {
                    "source": "/tmp/a.md",
                    "relative_link": "01_소프트웨어 엔지니어링/01_Python API/a.md",
                    "domain_id": "domain-engineering",
                    "topic_id": "topic-python",
                }
            ],
            "corpus_metrics": {"low_confidence_count": 0, "unclassified_count": 0},
        }
        return {
            "state": "ready",
            "model_name": "google/embeddinggemma-300m",
            "model_available": True,
            "progress": {"total_files": 2, "processed_files": 2},
            "plan_id": "plan-v3",
            "hierarchy_version": HIERARCHY_VERSION,
            "representation_version": REPRESENTATION_VERSION,
            "folder_plan": folder_plan,
            "hierarchy": folder_plan["domains"],
            "preview_links": folder_plan["preview_links"],
            "unclassified_count": 0,
            "low_confidence_count": 0,
            "corpus_metrics": folder_plan["corpus_metrics"],
            "clusters": [{"id": "cluster-01", "label": "python", "file_count": 2, "files": []}],
            "output_root": "/tmp/organized",
        }

    def start_build(
        self,
        records,
        cluster_count=None,
        topic_count_per_purpose=None,
        purpose_confidence_min=None,
        purpose_margin_min=None,
        domain_count=None,
        include_legacy_clusters=None,
    ):
        self.started_with = {
            "records": records,
            "cluster_count": cluster_count,
            "topic_count_per_purpose": topic_count_per_purpose,
            "purpose_confidence_min": purpose_confidence_min,
            "purpose_margin_min": purpose_margin_min,
            "domain_count": domain_count,
            "include_legacy_clusters": include_legacy_clusters,
        }
        return True

    def materialize(self):
        self.materialize_calls += 1
        return {
            "status": "created",
            "plan_id": "plan-v3",
            "snapshot_path": "/tmp/organized/snapshot-1",
            "current_path": "/tmp/organized/current",
            "manifest_path": "/tmp/organized/snapshot-1/_gemvis_manifest.json",
            "file_count": 2,
            "domain_count": 1,
            "topic_count": 1,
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

    def test_status_returns_corpus_derived_hierarchy_folder_plan_contract(self):
        response = self.client.get("/api/semantic-folders")

        self.assertEqual(200, response.status_code)
        body = response.json()
        self.assertEqual(HIERARCHY_VERSION, body["hierarchy_version"])
        self.assertEqual(REPRESENTATION_VERSION, body["representation_version"])
        self.assertEqual(body["folder_plan"]["domains"], body["hierarchy"])
        self.assertEqual(body["folder_plan"]["preview_links"], body["preview_links"])
        self.assertEqual("01_소프트웨어 엔지니어링/01_Python API/a.md", body["hierarchy"][0]["topics"][0]["files"][0]["relative_link"])

    def test_index_starts_from_backend_graph_records(self):
        response = self.client.post("/api/semantic-folders/index", json={"cluster_count": 1})

        self.assertEqual(202, response.status_code)
        records = self.service.started_with["records"]
        self.assertEqual(2, len(records))
        self.assertEqual(1, self.service.started_with["cluster_count"])

    def test_index_forwards_hierarchy_request_semantics(self):
        response = self.client.post(
            "/api/semantic-folders/index",
            json={
                "cluster_count": 6,
                "domain_count": 3,
                "topic_count_per_purpose": {"공부": 2, "프로젝트": 3},
                "purpose_confidence_min": 0.72,
                "include_legacy_clusters": False,
            },
        )

        self.assertEqual(202, response.status_code)
        self.assertEqual(6, self.service.started_with["cluster_count"])
        self.assertEqual(3, self.service.started_with["domain_count"])
        self.assertEqual({"공부": 2, "프로젝트": 3}, self.service.started_with["topic_count_per_purpose"])
        self.assertEqual(0.72, self.service.started_with["purpose_confidence_min"])
        self.assertFalse(self.service.started_with["include_legacy_clusters"])

    def test_index_response_includes_hierarchy_preview_without_legacy_clusters_when_disabled(self):
        response = self.client.post(
            "/api/semantic-folders/index",
            json={"cluster_count": 1, "include_legacy_clusters": False},
        )

        self.assertEqual(202, response.status_code)
        body = response.json()
        self.assertIn("folder_plan", body)
        self.assertIn("hierarchy", body)
        self.assertIn("preview_links", body)
        self.assertNotIn("clusters", body)

    def test_materialize_returns_created_snapshot(self):
        response = self.client.post("/api/semantic-folders/materialize")

        self.assertEqual(200, response.status_code)
        self.assertEqual("created", response.json()["status"])
        self.assertEqual(1, self.service.materialize_calls)

    def test_materialize_response_returns_hierarchy_snapshot_contract(self):
        response = self.client.post("/api/semantic-folders/materialize")

        self.assertEqual(200, response.status_code)
        body = response.json()
        self.assertEqual("plan-v3", body["plan_id"])
        self.assertEqual(1, body["domain_count"])
        self.assertEqual(1, body["topic_count"])
        self.assertEqual(2, body["file_count"])
        self.assertEqual("/tmp/organized/snapshot-1", body["snapshot_path"])
        self.assertEqual("/tmp/organized/current", body["current_path"])
        self.assertEqual("/tmp/organized/snapshot-1/_gemvis_manifest.json", body["manifest_path"])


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
