"""EmbeddingGemma-backed search embedding store tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

from gemvis.embeddings import EmbeddingStore
from gemvis.semantic_folders import EmbeddingGemmaEncoder


class RecordingEncoder:
    model_name = "google/embeddinggemma-300m"

    def __init__(self) -> None:
        self.document_calls: list[list[str]] = []
        self.query_calls: list[list[str]] = []

    def encode_documents(self, texts: list[str]) -> np.ndarray:
        self.document_calls.append(texts)
        return np.asarray([[1.0, 0.0] for _ in texts], dtype=np.float32)

    def encode_queries(self, texts: list[str]) -> np.ndarray:
        self.query_calls.append(texts)
        return np.asarray([[1.0, 0.0] for _ in texts], dtype=np.float32)


class RecordingSentenceTransformer:
    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str], dict]] = []

    def encode(self, texts: list[str], **kwargs) -> np.ndarray:
        self.calls.append(("cluster", texts, kwargs))
        return np.asarray([[1.0, 0.0] for _ in texts], dtype=np.float32)

    def encode_document(self, texts: list[str], **kwargs) -> np.ndarray:
        self.calls.append(("document", texts, kwargs))
        return np.asarray([[1.0, 0.0] for _ in texts], dtype=np.float32)

    def encode_query(self, texts: list[str], **kwargs) -> np.ndarray:
        self.calls.append(("query", texts, kwargs))
        return np.asarray([[1.0, 0.0] for _ in texts], dtype=np.float32)


class EmbeddingStoreTests(unittest.TestCase):
    def test_documents_and_queries_use_distinct_embeddinggemma_routes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            encoder = RecordingEncoder()
            store = EmbeddingStore(path=Path(tmp) / "embeddings.npz", encoder=encoder)

            store.add("file:/tmp/code.md", "Python API guide")
            scores = store.score("API documentation")

            self.assertEqual([["Python API guide"]], encoder.document_calls)
            self.assertEqual([["API documentation"]], encoder.query_calls)
            self.assertEqual(1.0, scores["file:/tmp/code.md"])

    def test_legacy_vectors_without_model_identity_are_discarded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "embeddings.npz"
            np.savez(
                path,
                ids=np.asarray(["file:/tmp/legacy.md"]),
                vectors=np.ones((1, 384), dtype=np.float32),
            )

            store = EmbeddingStore(path=path, encoder=RecordingEncoder())

            self.assertEqual(0, store.count())


class EmbeddingGemmaEncoderTests(unittest.TestCase):
    def test_task_specific_sentence_transformer_methods_are_used(self) -> None:
        model = RecordingSentenceTransformer()
        encoder = EmbeddingGemmaEncoder()
        encoder._model = model

        encoder.encode(["cluster me"])
        encoder.encode_documents(["document me"])
        encoder.encode_queries(["query me"])

        self.assertEqual(["cluster", "document", "query"], [call[0] for call in model.calls])
        self.assertEqual("Clustering", model.calls[0][2]["prompt_name"])
        self.assertTrue(all(call[2]["normalize_embeddings"] for call in model.calls))


if __name__ == "__main__":
    unittest.main()
