"""Semantic folder pipeline tests.

These tests intentionally use a tiny deterministic encoder.  They prove the
chunking, clustering, persistence, and symlink behavior without downloading a
model or requiring a running llama-server.
"""

from __future__ import annotations

import json
import inspect
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from gemvis.semantic_folders import (
    HIERARCHY_VERSION,
    REPRESENTATION_VERSION,
    SemanticFolderService,
    chunk_text,
    combine_chunk_vectors,
    spherical_kmeans,
)


class KeywordEncoder:
    """Small normalized encoder that makes two obvious semantic directions."""

    model_name = "test/embeddinggemma"

    def is_available(self) -> bool:
        return True

    def encode(self, texts: list[str]) -> np.ndarray:
        vectors: list[list[float]] = []
        for text in texts:
            lowered = text.lower()
            code = lowered.count("python") + lowered.count("코드") + lowered.count("api")
            travel = lowered.count("여행") + lowered.count("호텔") + lowered.count("제주")
            study = lowered.count("study") + lowered.count("tutorial") + lowered.count("reference") + lowered.count("공부")
            idea = lowered.count("idea") + lowered.count("brainstorm") + lowered.count("concept") + lowered.count("아이디어")
            private = lowered.count("password") + lowered.count("credential") + lowered.count("account") + lowered.count("개인정보")
            neutral = 0.1 + lowered.count("문서") * 0.1 + lowered.count("document") * 0.1
            vec = np.asarray(
                [code + 0.1, travel + 0.1, study + 0.1, idea + 0.1, private + 0.1, neutral],
                dtype=np.float32,
            )
            vec /= np.linalg.norm(vec)
            vectors.append(vec.tolist())
        return np.asarray(vectors, dtype=np.float32)


class RecordingEncoder(KeywordEncoder):
    def __init__(self):
        self.batch_sizes: list[int] = []

    def encode(self, texts: list[str]) -> np.ndarray:
        self.batch_sizes.append(len(texts))
        return super().encode(texts)


class BlockingEncoder(KeywordEncoder):
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()

    def encode(self, texts: list[str]) -> np.ndarray:
        self.started.set()
        self.release.wait(timeout=3)
        return super().encode(texts)


class CountingTopicNamer:
    def __init__(self):
        self.calls = 0
        self.topic_batch_sizes: list[int] = []

    def name_topics(self, topic_inputs):
        self.calls += 1
        self.topic_batch_sizes.append(len(topic_inputs))
        return [f"주제 {index + 1}" for index, _ in enumerate(topic_inputs)]


class DataDrivenHierarchyNamer:
    def __init__(self):
        self.hierarchy_calls = 0
        self.topic_calls = 0
        self.domain_inputs: list[dict] = []
        self.topic_inputs: list[dict] = []

    def _label_for(self, item: dict, *, domain: bool) -> str:
        evidence = json.dumps(item, ensure_ascii=False).casefold()
        if "python" in evidence or "api" in evidence or "backend" in evidence:
            return "Engineering" if domain else "Backend API"
        if "제주" in evidence or "travel" in evidence or "hotel" in evidence:
            return "Travel" if domain else "Jeju Lodging"
        return item.get("fallback_label") or item.get("label") or item.get("id") or "Cluster"

    def name_hierarchy(self, domain_inputs, topic_inputs):
        self.hierarchy_calls += 1
        self.domain_inputs.extend(domain_inputs)
        self.topic_inputs.extend(topic_inputs)
        return {
            "domains": {
                item["id"]: self._label_for(item, domain=True)
                for item in domain_inputs
            },
            "topics": {
                item["id"]: self._label_for(item, domain=False)
                for item in topic_inputs
            },
        }

    def name_topics(self, topic_inputs):
        self.topic_calls += 1
        self.topic_inputs.extend(topic_inputs)
        return {
            item["id"]: self._label_for(item, domain=False)
            for item in topic_inputs
        }

    def name_domains(self, domain_inputs):
        self.hierarchy_calls += 1
        self.domain_inputs.extend(domain_inputs)
        return {
            item["id"]: self._label_for(item, domain=True)
            for item in domain_inputs
        }


class ImperfectDomainOrganizer:
    """Mimics a local model response with one duplicate and one omission."""

    def __init__(self):
        self.calls = 0

    def name_topics(self, topic_inputs):
        return {item["id"]: f"내용 주제 {index + 1}" for index, item in enumerate(topic_inputs)}

    def organize_domains(self, topic_inputs):
        self.calls += 1
        ids = [item["id"] for item in topic_inputs]
        return [
            {"id": "domain-a", "label": "영역 A", "topic_ids": ids[:2]},
            {"id": "domain-b", "label": "영역 B", "topic_ids": ids[1:3]},
        ]


class ChunkingTests(unittest.TestCase):
    def test_long_text_is_chunked_with_overlap_without_dropping_tail(self):
        text = "".join(str(i % 10) for i in range(1050))

        chunks = chunk_text(text, max_chars=300, overlap_chars=30)

        self.assertEqual(4, len(chunks))
        self.assertEqual(text[:300], chunks[0])
        self.assertTrue(chunks[1].startswith(text[270:300]))
        self.assertTrue(chunks[-1].endswith(text[-30:]))

    def test_weighted_chunk_centroid_is_normalized(self):
        vectors = np.asarray([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32)

        combined = combine_chunk_vectors(vectors, [100, 400])

        self.assertAlmostEqual(1.0, float(np.linalg.norm(combined)), places=6)
        self.assertGreater(float(combined[1]), float(combined[0]))


class ClusteringTests(unittest.TestCase):
    def test_spherical_kmeans_groups_obvious_directions_deterministically(self):
        vectors = np.asarray(
            [
                [1.0, 0.0],
                [0.98, 0.02],
                [0.0, 1.0],
                [0.02, 0.98],
            ],
            dtype=np.float32,
        )
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)

        labels_a, centroids_a = spherical_kmeans(vectors, cluster_count=2)
        labels_b, centroids_b = spherical_kmeans(vectors, cluster_count=2)

        self.assertEqual(int(labels_a[0]), int(labels_a[1]))
        self.assertEqual(int(labels_a[2]), int(labels_a[3]))
        self.assertNotEqual(int(labels_a[0]), int(labels_a[2]))
        np.testing.assert_array_equal(labels_a, labels_b)
        np.testing.assert_allclose(centroids_a, centroids_b)


class SemanticFolderServiceTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.state_dir = self.root / "state"
        self.output_root = self.root / "organized"

    def tearDown(self):
        self.tempdir.cleanup()

    def _write(self, relative: str, content: str) -> Path:
        path = self.root / "source" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def _record(self, path: Path, *, summary: str, tags: list[str], category: str = "document") -> dict:
        return {
            "file_path": str(path),
            "summary": summary,
            "tags": tags,
            "category": category,
        }

    def _contract_record(
        self,
        relative: str,
        content: str,
        *,
        summary: str,
        tags: list[str] | None = None,
        category: str = "document",
        entities: dict | None = None,
        risk_level: str | None = None,
    ) -> dict:
        path = self._write(relative, content)
        record = self._record(path, summary=summary, tags=tags or [], category=category)
        if entities is not None:
            record["entities"] = entities
        if risk_level is not None:
            record["risk_level"] = risk_level
        return record

    def _build_contract_plan(self, records: list[dict], **kwargs) -> dict:
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
        )
        return service.build(records, **kwargs)

    def _domain_labels(self, folder_plan: dict) -> set[str]:
        return {domain["label"] for domain in folder_plan["domains"]}

    def _preview_links_by_source(self, folder_plan: dict) -> dict[str, list[str]]:
        links: dict[str, list[str]] = {}
        for link in folder_plan["preview_links"]:
            links.setdefault(link["source"], []).append(link["relative_link"])
        return links

    def _files_by_name(self, folder_plan: dict) -> dict[str, dict]:
        files: dict[str, dict] = {}
        for domain in folder_plan["domains"]:
            for topic in domain["topics"]:
                for file_info in topic["files"]:
                    files[file_info["file_name"]] = {
                        **file_info,
                        "domain_label": domain["label"],
                        "topic_label": topic["label"],
                    }
        return files

    def test_build_creates_cluster_preview_and_reuses_unchanged_vectors(self):
        code_a = self._write("a/guide.md", "python api 코드 " * 80)
        code_b = self._write("b/notes.md", "python 코드 문서 " * 70)
        trip_a = self._write("c/plan.md", "제주 여행 호텔 " * 60)
        trip_b = self._write("d/checklist.md", "여행 제주 문서 " * 50)
        records = [
            self._record(code_a, summary="Python API 설계", tags=["python", "api"]),
            self._record(code_b, summary="코드 메모", tags=["코드", "python"]),
            self._record(trip_a, summary="제주 여행 계획", tags=["제주", "여행"]),
            self._record(trip_b, summary="호텔 체크리스트", tags=["호텔", "여행"]),
        ]
        encoder = KeywordEncoder()
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=encoder,
            chunk_chars=120,
            chunk_overlap=20,
        )

        first = service.build(records, cluster_count=2)
        second = service.build(records, cluster_count=2)

        self.assertEqual("ready", first["state"])
        self.assertEqual(2, len(first["clusters"]))
        self.assertEqual(4, sum(cluster["file_count"] for cluster in first["clusters"]))
        self.assertGreater(first["progress"]["encoded_chunks"], 4)
        self.assertEqual(4, second["progress"]["cached_files"])
        self.assertEqual(0, second["progress"]["encoded_chunks"])
        self.assertTrue((self.state_dir / "semantic_index.npz").exists())
        self.assertTrue((self.state_dir / "semantic_folders.json").exists())

    def test_build_returns_hierarchy_folder_plan_with_canonical_preview_links(self):
        records = [
            self._contract_record(
                "repo/app/feature.md",
                "python api implementation code",
                summary="Project implementation API work",
                tags=["python", "api"],
            ),
            self._contract_record(
                "repo/notes/tutorial.md",
                "study tutorial reference",
                summary="Study reference for Python tutorial",
                tags=["tutorial"],
            ),
        ]

        result = self._build_contract_plan(records, cluster_count=2)

        self.assertEqual(HIERARCHY_VERSION, result["hierarchy_version"])
        self.assertEqual(REPRESENTATION_VERSION, result["representation_version"])
        self.assertIn("folder_plan", result)
        folder_plan = result["folder_plan"]
        self.assertEqual(result["plan_id"], folder_plan["plan_id"])
        self.assertEqual(HIERARCHY_VERSION, folder_plan["hierarchy_version"])
        self.assertEqual(REPRESENTATION_VERSION, folder_plan["representation_version"])
        self.assertEqual(folder_plan["preview_links"], result["preview_links"])
        planned_links = {
            file_info["relative_link"]
            for domain in folder_plan["domains"]
            for topic in domain["topics"]
            for file_info in topic["files"]
        }
        self.assertEqual(planned_links, {link["relative_link"] for link in result["preview_links"]})

    def test_data_driven_domains_ignore_path_and_category_names(self):
        namer = DataDrivenHierarchyNamer()
        records = [
            self._contract_record(
                "project/root/backend-api.md",
                "python api backend service " * 20,
                summary="Python API backend integration notes",
                tags=["python", "api"],
                category="project",
            ),
            self._contract_record(
                "project/root/backend-runtime.md",
                "python api backend runtime " * 20,
                summary="Backend API runtime checklist",
                tags=["backend"],
                category="project",
            ),
            self._contract_record(
                "project/root/jeju-hotel.md",
                "제주 여행 호텔 숙소 " * 20,
                summary="Jeju hotel and lodging notes",
                tags=["travel", "hotel"],
                category="project",
            ),
            self._contract_record(
                "project/root/jeju-itinerary.md",
                "제주 여행 호텔 일정 " * 20,
                summary="Jeju travel itinerary with hotel options",
                tags=["travel"],
                category="project",
            ),
        ]
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
            topic_namer=namer,
        )

        result = service.build(records, cluster_count=4)
        folder_plan = result["folder_plan"]

        self.assertGreater(namer.hierarchy_calls, 0)
        self.assertEqual({"Engineering", "Travel"}, self._domain_labels(folder_plan))
        files = self._files_by_name(folder_plan)
        self.assertEqual("Engineering", files["backend-api.md"]["domain_label"])
        self.assertEqual("Engineering", files["backend-runtime.md"]["domain_label"])
        self.assertEqual("Travel", files["jeju-hotel.md"]["domain_label"])
        self.assertEqual("Travel", files["jeju-itinerary.md"]["domain_label"])

    def test_project_entity_does_not_force_top_level_domain(self):
        namer = DataDrivenHierarchyNamer()
        records = [
            self._contract_record(
                "projects/nextjs/jeju-hotel.md",
                "제주 여행 호텔 숙소 " * 20,
                summary="Jeju hotel comparison for a Next.js planning note",
                tags=["hotel"],
                category="project",
                entities={"projects": ["Next.js"]},
            ),
            self._contract_record(
                "projects/nextjs/jeju-itinerary.md",
                "제주 여행 호텔 일정 " * 20,
                summary="Jeju travel itinerary under a project-like path",
                tags=["travel"],
                category="project",
                entities={"projects": ["Next.js"]},
            ),
        ]
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
            topic_namer=namer,
        )

        result = service.build(records, cluster_count=2)

        files = self._files_by_name(result["folder_plan"])
        self.assertEqual("Travel", files["jeju-hotel.md"]["domain_label"])
        self.assertEqual("Travel", files["jeju-itinerary.md"]["domain_label"])

    def test_topic_centroids_are_grouped_under_named_domains(self):
        namer = DataDrivenHierarchyNamer()
        records = [
            self._contract_record(
                "mixed/api-design.md",
                "python api backend service " * 20,
                summary="Python API design",
                tags=["python"],
                category="document",
            ),
            self._contract_record(
                "mixed/api-runtime.md",
                "python api backend runtime " * 20,
                summary="Backend API runtime",
                tags=["api"],
                category="document",
            ),
            self._contract_record(
                "mixed/hotel-shortlist.md",
                "제주 여행 호텔 숙소 " * 20,
                summary="Jeju hotel shortlist",
                tags=["hotel"],
                category="document",
            ),
            self._contract_record(
                "mixed/travel-plan.md",
                "제주 여행 호텔 일정 " * 20,
                summary="Jeju travel plan",
                tags=["travel"],
                category="document",
            ),
        ]
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
            topic_namer=namer,
        )

        result = service.build(records, cluster_count=4)

        domains = {domain["label"]: domain for domain in result["folder_plan"]["domains"]}
        self.assertEqual({"Engineering", "Travel"}, set(domains))
        self.assertEqual({"Backend API"}, {topic["label"] for topic in domains["Engineering"]["topics"]})
        self.assertEqual({"Jeju Lodging"}, {topic["label"] for topic in domains["Travel"]["topics"]})
        self.assertEqual(2, domains["Engineering"]["file_count"])
        self.assertEqual(2, domains["Travel"]["file_count"])

    def test_review_first_without_sensitive_content_preserves_warning(self):
        records = [
            self._contract_record(
                "repo/review/task.md",
                "python api implementation code",
                summary="Implementation task needs manual review before action",
                tags=["python"],
                risk_level="review_first",
            )
        ]

        result = self._build_contract_plan(records, cluster_count=1)

        files = self._files_by_name(result["folder_plan"])
        self.assertIn("review_first", files["task.md"]["warnings"])

    def test_canonical_preview_links_remain_one_to_one_with_sources(self):
        namer = DataDrivenHierarchyNamer()
        records = [
            self._contract_record(
                "project/root/backend-api.md",
                "python api backend service " * 20,
                summary="Python API backend integration notes",
                tags=["python", "api"],
                category="project",
            ),
            self._contract_record(
                "project/root/backend-runtime.md",
                "python api backend runtime " * 20,
                summary="Backend API runtime checklist",
                tags=["backend"],
                category="project",
            ),
            self._contract_record(
                "project/root/jeju-hotel.md",
                "제주 여행 호텔 숙소 " * 20,
                summary="Jeju hotel and lodging notes",
                tags=["travel", "hotel"],
                category="project",
            ),
        ]
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
            topic_namer=namer,
        )

        result = service.build(records, cluster_count=3)

        links_by_source = self._preview_links_by_source(result["folder_plan"])
        self.assertEqual({record["file_path"] for record in records}, set(links_by_source))
        self.assertTrue(all(len(links) == 1 for links in links_by_source.values()))
        relative_links = [links[0] for links in links_by_source.values()]
        self.assertEqual(len(relative_links), len(set(relative_links)))

    def test_domain_organizer_repairs_duplicate_and_missing_topic_assignments(self):
        records = [
            self._contract_record(
                f"mixed/file-{index}.md",
                content,
                summary=summary,
                tags=tags,
            )
            for index, (content, summary, tags) in enumerate(
                [
                    ("python api backend " * 20, "Backend API", ["python"]),
                    ("python code runtime " * 20, "Runtime code", ["api"]),
                    ("제주 여행 호텔 " * 20, "Jeju hotel", ["hotel"]),
                    ("제주 여행 일정 " * 20, "Jeju itinerary", ["travel"]),
                ]
            )
        ]
        namer = ImperfectDomainOrganizer()
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
            topic_namer=namer,
        )

        result = service.build(records, cluster_count=4)

        plan = result["folder_plan"]
        self.assertEqual(1, namer.calls)
        self.assertEqual({"영역 A", "영역 B"}, self._domain_labels(plan))
        self.assertEqual(4, len(plan["preview_links"]))
        self.assertEqual(4, len({link["source"] for link in plan["preview_links"]}))

    def test_duplicate_preview_links_are_immutable_and_materialize_exact_paths(self):
        records = [
            self._contract_record(
                "repo/one/same.md",
                "python api implementation code",
                summary="Implementation API",
                tags=["python"],
            ),
            self._contract_record(
                "repo/two/same.md",
                "python api implementation code",
                summary="Implementation API duplicate",
                tags=["python"],
            ),
        ]
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
        )
        built = service.build(records, cluster_count=1)
        expected_links = sorted(link["relative_link"] for link in built["folder_plan"]["preview_links"])

        result = service.materialize()

        snapshot = Path(result["snapshot_path"])
        manifest = json.loads((snapshot / "_gemvis_manifest.json").read_text(encoding="utf-8"))
        actual_links = sorted(
            str(path.relative_to(snapshot))
            for path in snapshot.rglob("*")
            if path.is_symlink()
        )
        manifest_links = sorted(link["relative_link"] for link in manifest["folder_plan"]["preview_links"])
        self.assertEqual(2, len(expected_links))
        self.assertEqual(2, len(set(expected_links)))
        self.assertEqual(expected_links, actual_links)
        self.assertEqual(expected_links, manifest_links)

    def test_unchanged_hierarchy_rebuild_reuses_cached_representation_vectors(self):
        records = [
            self._contract_record(
                "repo/app/feature.md",
                "python api implementation code " * 20,
                summary="Project implementation API work",
                tags=["python"],
            )
        ]
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
            chunk_chars=80,
            chunk_overlap=10,
        )

        first = service.build(records, cluster_count=1)
        second = service.build(records, cluster_count=1)

        self.assertEqual(REPRESENTATION_VERSION, first["representation_version"])
        self.assertEqual(REPRESENTATION_VERSION, second["representation_version"])
        self.assertGreater(first["progress"]["encoded_chunks"], 0)
        self.assertEqual(1, second["progress"]["cached_files"])
        self.assertEqual(0, second["progress"]["encoded_chunks"])

    def test_topic_namer_is_injectable_and_counted_when_supported(self):
        signature = inspect.signature(SemanticFolderService)
        if "topic_namer" not in signature.parameters:
            self.skipTest("SemanticFolderService does not expose injectable topic_namer yet")
        namer = CountingTopicNamer()
        records = [
            self._contract_record(
                f"repo/app/file-{index}.md",
                "python api implementation code",
                summary=f"Implementation task {index}",
                tags=["python"],
            )
            for index in range(5)
        ]
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
            topic_namer=namer,
        )

        result = service.build(records, cluster_count=2)

        topic_count = sum(len(domain["topics"]) for domain in result["folder_plan"]["domains"])
        self.assertLessEqual(namer.calls, topic_count)
        self.assertLess(namer.calls, len(records))

    def test_build_uses_raw_insight_as_authoritative_analysis_status(self):
        completed = self._write("completed.md", "python api 코드")
        failed = self._write("failed.md", "제주 여행 호텔")
        records = [
            {
                "name": str(completed),
                "analysis_status": "failed",
                "raw_insight": json.dumps(
                    {
                        "file_path": str(completed),
                        "analysis_status": "completed",
                        "summary": "API 문서",
                        "tags": ["python"],
                    }
                ),
            },
            {
                "name": str(failed),
                "analysis_status": "failed",
                "raw_insight": json.dumps(
                    {
                        "file_path": str(failed),
                        "analysis_status": "failed",
                        "summary": "분석 실패",
                    }
                ),
            },
        ]
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
        )

        result = service.build(records, cluster_count=1)

        self.assertEqual(1, result["progress"]["total_files"])
        self.assertEqual(1, sum(cluster["file_count"] for cluster in result["clusters"]))
        self.assertEqual("completed.md", result["clusters"][0]["files"][0]["file_name"])

    def test_materialize_creates_snapshot_symlinks_and_preserves_originals(self):
        first = self._write("one/same.md", "python api 코드")
        second = self._write("two/same.md", "python 코드 api")
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
        )
        service.build(
            [
                self._record(first, summary="API", tags=["python"]),
                self._record(second, summary="코드", tags=["python"]),
            ],
            cluster_count=1,
        )

        result = service.materialize()

        snapshot = Path(result["snapshot_path"])
        links = sorted(snapshot.glob("*/*/*"))
        self.assertEqual(2, len(links))
        self.assertTrue(all(path.is_symlink() for path in links))
        self.assertEqual(2, len({path.name for path in links}))
        self.assertEqual("python api 코드", first.read_text(encoding="utf-8"))
        self.assertEqual("python 코드 api", second.read_text(encoding="utf-8"))
        self.assertTrue((self.output_root / "current").is_symlink())
        manifest = json.loads((snapshot / "_gemvis_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(2, manifest["file_count"])

    def test_embedding_work_is_split_into_bounded_batches(self):
        path = self._write("large.md", "python api 코드 " * 100)
        encoder = RecordingEncoder()
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=encoder,
            chunk_chars=50,
            chunk_overlap=5,
            encode_batch_size=3,
        )

        result = service.build(
            [self._record(path, summary="긴 코드 문서", tags=["python"])],
            cluster_count=1,
        )

        self.assertGreater(len(encoder.batch_sizes), 1)
        self.assertLessEqual(max(encoder.batch_sizes), 3)
        self.assertEqual(
            sum(encoder.batch_sizes),
            result["progress"]["encoded_chunks"]
            + result["progress"]["routing_text_count"]
            + result["progress"]["routing_anchor_count"],
        )

    def test_status_remains_responsive_while_background_embedding_runs(self):
        path = self._write("blocked.md", "python api 코드 " * 50)
        encoder = BlockingEncoder()
        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=encoder,
        )
        self.assertTrue(
            service.start_build(
                [self._record(path, summary="코드", tags=["python"])],
                cluster_count=1,
            )
        )
        self.assertTrue(encoder.started.wait(timeout=1))

        returned: list[dict] = []
        reader = threading.Thread(target=lambda: returned.append(service.status()))
        started_at = time.monotonic()
        reader.start()
        reader.join(timeout=0.2)
        elapsed = time.monotonic() - started_at
        try:
            self.assertFalse(reader.is_alive(), "status() blocked behind the embedding job")
            self.assertLess(elapsed, 0.2)
            self.assertEqual("indexing", returned[0]["state"])
        finally:
            encoder.release.set()
            reader.join(timeout=2)
            self.assertTrue(service.wait(timeout=2))

    def test_install_during_server_lifetime(self):
        encoder = KeywordEncoder()
        encoder.is_available = lambda: False
        service = SemanticFolderService(
            state_dir=self.state_dir, output_root=self.output_root, encoder=encoder
        )
        self.assertEqual(service.status()["state"], "model_missing")
        encoder.is_available = lambda: True
        self.assertEqual(service.status()["state"], "idle")
        self.assertTrue(service.status()["model_available"])

    def test_model_availability_is_refreshed_after_local_install(self):
        self.state_dir.mkdir(parents=True)
        (self.state_dir / "semantic_folders.json").write_text(
            json.dumps(
                {
                    "state": "model_missing",
                    "model_name": "test/embeddinggemma",
                    "model_available": False,
                    "progress": {},
                    "clusters": [],
                    "error": "missing",
                    "output_root": str(self.output_root),
                }
            ),
            encoding="utf-8",
        )

        service = SemanticFolderService(
            state_dir=self.state_dir,
            output_root=self.output_root,
            encoder=KeywordEncoder(),
        )

        self.assertEqual("idle", service.status()["state"])
        self.assertTrue(service.status()["model_available"])
        self.assertEqual(0, service.status()["progress"]["total_chunks"])


if __name__ == "__main__":
    unittest.main()
