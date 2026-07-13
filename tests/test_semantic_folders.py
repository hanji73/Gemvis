"""Semantic folder pipeline tests.

These tests intentionally use a tiny deterministic encoder.  They prove the
chunking, clustering, persistence, and symlink behavior without downloading a
model or requiring a running llama-server.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from gemvis.semantic_folders import (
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
            neutral = 0.1 + lowered.count("문서") * 0.1
            vec = np.asarray([code + 0.1, travel + 0.1, neutral], dtype=np.float32)
            vec /= np.linalg.norm(vec)
            vectors.append(vec.tolist())
        return np.asarray(vectors, dtype=np.float32)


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
        links = sorted(snapshot.glob("*/*"))
        links = [path for path in links if path.name != "_gemvis_manifest.json"]
        self.assertEqual(2, len(links))
        self.assertTrue(all(path.is_symlink() for path in links))
        self.assertEqual(2, len({path.name for path in links}))
        self.assertEqual("python api 코드", first.read_text(encoding="utf-8"))
        self.assertEqual("python 코드 api", second.read_text(encoding="utf-8"))
        self.assertTrue((self.output_root / "current").is_symlink())
        manifest = json.loads((snapshot / "_gemvis_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(2, manifest["file_count"])


if __name__ == "__main__":
    unittest.main()
