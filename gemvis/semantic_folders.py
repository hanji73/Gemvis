"""Embedding-first semantic clustering and reversible symlink folders.

The knowledge graph and semantic folder index deliberately remain separate:
the graph represents extracted entities/relations, while this module embeds
document chunks and groups files by meaning.  Materialization never moves or
modifies source files; it creates versioned snapshots made only of symlinks.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "google/embeddinggemma-300m"
CLUSTER_PROMPT = "task: clustering | query: "
TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


class EmbeddingModelUnavailable(RuntimeError):
    """Raised when the configured local EmbeddingGemma snapshot is missing."""


def _normalize_vector(vector: np.ndarray) -> np.ndarray:
    vector = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 0 else vector


def _normalize_rows(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype=np.float32)
    if vectors.ndim != 2:
        raise ValueError("vectors must be a two-dimensional array")
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


def chunk_text(text: str, max_chars: int = 3200, overlap_chars: int = 320) -> list[str]:
    """Split all text into overlapping chunks without truncating its tail."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be between 0 and max_chars - 1")
    if not text:
        return []

    chunks: list[str] = []
    step = max_chars - overlap_chars
    for start in range(0, len(text), step):
        piece = text[start : start + max_chars]
        if piece:
            chunks.append(piece)
        if start + max_chars >= len(text):
            break
    return chunks


def combine_chunk_vectors(vectors: np.ndarray, token_counts: list[int]) -> np.ndarray:
    """Build a normalized document vector using capped sqrt-length weights."""
    vectors = _normalize_rows(vectors)
    if len(vectors) == 0 or len(vectors) != len(token_counts):
        raise ValueError("vectors and token_counts must have the same non-zero length")
    weights = np.sqrt(np.maximum(np.asarray(token_counts, dtype=np.float32), 1.0))
    # Prevent one very long chunk from dominating all semantic evidence.
    median = float(np.median(weights))
    if median > 0:
        weights = np.minimum(weights, median * 2.0)
    centroid = np.average(vectors, axis=0, weights=weights)
    return _normalize_vector(centroid)


def spherical_kmeans(
    vectors: np.ndarray,
    cluster_count: int,
    *,
    max_iterations: int = 50,
) -> tuple[np.ndarray, np.ndarray]:
    """Deterministic cosine k-means for normalized document vectors."""
    vectors = _normalize_rows(vectors)
    item_count = len(vectors)
    if item_count == 0:
        raise ValueError("at least one vector is required")
    if cluster_count < 1 or cluster_count > item_count:
        raise ValueError("cluster_count must be between 1 and the item count")

    # Deterministic farthest-first initialization avoids random folder churn.
    centroid_indices = [0]
    while len(centroid_indices) < cluster_count:
        similarities = vectors @ vectors[centroid_indices].T
        nearest = np.max(similarities, axis=1)
        nearest[centroid_indices] = np.inf
        centroid_indices.append(int(np.argmin(nearest)))
    centroids = vectors[centroid_indices].copy()
    labels = np.full(item_count, -1, dtype=np.int32)

    for _ in range(max_iterations):
        next_labels = np.argmax(vectors @ centroids.T, axis=1).astype(np.int32)
        if np.array_equal(labels, next_labels):
            break
        labels = next_labels
        next_centroids: list[np.ndarray] = []
        for cluster_index in range(cluster_count):
            members = vectors[labels == cluster_index]
            if len(members) == 0:
                assigned_similarity = np.max(vectors @ centroids.T, axis=1)
                replacement = vectors[int(np.argmin(assigned_similarity))]
                next_centroids.append(replacement)
            else:
                next_centroids.append(_normalize_vector(np.mean(members, axis=0)))
        centroids = np.asarray(next_centroids, dtype=np.float32)

    return labels, centroids


class EmbeddingGemmaEncoder:
    """Lazy, local-only SentenceTransformer adapter for EmbeddingGemma."""

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        local_dir: str | Path | None = None,
        batch_size: int = 24,
    ):
        self.model_name = model_name
        self.local_dir = Path(local_dir).expanduser().resolve() if local_dir else None
        self.batch_size = batch_size
        self._resolved_path: str | None = None
        self._model = None
        self._lock = threading.Lock()

    def _resolve_local_path(self) -> str | None:
        if self._resolved_path:
            return self._resolved_path
        if self.local_dir and (self.local_dir / "config.json").exists():
            self._resolved_path = str(self.local_dir)
            return self._resolved_path
        try:
            from huggingface_hub import snapshot_download

            self._resolved_path = snapshot_download(
                repo_id=self.model_name,
                local_files_only=True,
            )
            return self._resolved_path
        except Exception:
            return None

    def is_available(self) -> bool:
        return self._resolve_local_path() is not None

    def _get_model(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            model_path = self._resolve_local_path()
            if not model_path:
                raise EmbeddingModelUnavailable(
                    "EmbeddingGemma 모델이 로컬에 없습니다. "
                    "먼저 Hugging Face에서 google/embeddinggemma-300m 라이선스에 "
                    "동의한 뒤 `venv/bin/python scripts/download_models.py "
                    "embeddinggemma-300m`을 실행하세요."
                )
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            import torch
            from sentence_transformers import SentenceTransformer

            device = "cuda" if torch.cuda.is_available() else "cpu"
            dtype = torch.bfloat16 if device == "cuda" and torch.cuda.is_bf16_supported() else torch.float32
            logger.info("Loading EmbeddingGemma from %s on %s (%s)", model_path, device, dtype)
            self._model = SentenceTransformer(
                model_path,
                device=device,
                local_files_only=True,
                model_kwargs={"torch_dtype": dtype},
            )
            return self._model

    def encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, 768), dtype=np.float32)
        prompted = [CLUSTER_PROMPT + text for text in texts]
        vectors = self._get_model().encode(
            prompted,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return _normalize_rows(np.asarray(vectors, dtype=np.float32))


def _safe_folder_name(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "-", value).strip(" .-")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return (cleaned[:80] or fallback).strip()


def _short_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]


def _record_metadata(record: dict[str, Any]) -> dict[str, Any]:
    metadata: dict[str, Any] = dict(record)
    raw = record.get("raw_insight")
    if raw:
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(parsed, dict):
                metadata = {**record, **parsed}
        except (TypeError, ValueError):
            pass
    file_path = metadata.get("file_path") or metadata.get("name") or ""
    metadata["file_path"] = str(file_path)
    tags = metadata.get("tags") or []
    metadata["tags"] = [str(tag) for tag in tags if str(tag).strip()]
    return metadata


def _metadata_text(record: dict[str, Any]) -> str:
    path = Path(record["file_path"])
    parts = [f"title: {path.name}"]
    if record.get("summary"):
        parts.append(f"summary: {record['summary']}")
    if record.get("category"):
        parts.append(f"category: {record['category']}")
    if record.get("tags"):
        parts.append("tags: " + ", ".join(record["tags"]))
    return " | ".join(parts)


def _extract_file_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in TEXT_EXTENSIONS:
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    return ""


def _auto_cluster_count(item_count: int) -> int:
    if item_count <= 1:
        return item_count
    return max(2, min(40, int(round(math.sqrt(item_count / 2)))))


class SemanticFolderService:
    """Persistent semantic index, cluster preview, and symlink snapshots."""

    def __init__(
        self,
        *,
        state_dir: str | Path,
        output_root: str | Path,
        encoder: Any | None = None,
        chunk_chars: int = 3200,
        chunk_overlap: int = 320,
    ):
        self.state_dir = Path(state_dir).expanduser().resolve()
        self.output_root = Path(output_root).expanduser().resolve()
        self.encoder = encoder or EmbeddingGemmaEncoder()
        self.chunk_chars = chunk_chars
        self.chunk_overlap = chunk_overlap
        self.index_path = self.state_dir / "semantic_index.npz"
        self.status_path = self.state_dir / "semantic_folders.json"
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._status = self._load_status()

    def _default_status(self) -> dict[str, Any]:
        available = bool(self.encoder.is_available())
        return {
            "state": "idle" if available else "model_missing",
            "model_name": self.encoder.model_name,
            "model_available": available,
            "progress": {
                "total_files": 0,
                "processed_files": 0,
                "cached_files": 0,
                "encoded_chunks": 0,
                "current_file": None,
            },
            "clusters": [],
            "error": None,
            "output_root": str(self.output_root),
            "snapshot_path": None,
        }

    def _load_status(self) -> dict[str, Any]:
        if self.status_path.exists():
            try:
                loaded = json.loads(self.status_path.read_text(encoding="utf-8"))
                if loaded.get("state") in {"indexing", "clustering", "materializing"}:
                    loaded["state"] = "idle" if loaded.get("model_available") else "model_missing"
                return loaded
            except (OSError, ValueError, TypeError):
                logger.warning("Ignoring invalid semantic folder state at %s", self.status_path)
        return self._default_status()

    def _save_status(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        temp_path = self.status_path.with_suffix(".tmp")
        temp_path.write_text(json.dumps(self._status, ensure_ascii=False, indent=2), encoding="utf-8")
        temp_path.replace(self.status_path)

    def status(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._status, ensure_ascii=False))

    def _set_state(self, state: str, **updates: Any) -> None:
        self._status.update(updates)
        self._status["state"] = state
        self._save_status()

    def _fingerprint(self, record: dict[str, Any], path: Path) -> str:
        stat = path.stat()
        metadata = _metadata_text(record)
        raw = f"{path.resolve()}\0{stat.st_size}\0{stat.st_mtime_ns}\0{metadata}\0{self.encoder.model_name}\0{self.chunk_chars}\0{self.chunk_overlap}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _load_index(self) -> dict[str, tuple[str, np.ndarray]]:
        if not self.index_path.exists():
            return {}
        try:
            data = np.load(self.index_path, allow_pickle=False)
            return {
                str(file_id): (str(fingerprint), np.asarray(vector, dtype=np.float32))
                for file_id, fingerprint, vector in zip(
                    data["ids"], data["fingerprints"], data["vectors"], strict=True
                )
            }
        except Exception as exc:
            logger.warning("Ignoring invalid semantic index %s: %s", self.index_path, exc)
            return {}

    def _save_index(
        self,
        records: list[dict[str, Any]],
        fingerprints: list[str],
        vectors: np.ndarray,
    ) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        temp_path = self.index_path.with_name(self.index_path.stem + ".tmp.npz")
        np.savez_compressed(
            temp_path,
            ids=np.asarray([record["file_path"] for record in records]),
            fingerprints=np.asarray(fingerprints),
            vectors=np.asarray(vectors, dtype=np.float32),
        )
        temp_path.replace(self.index_path)

    def _label_cluster(self, members: list[dict[str, Any]], cluster_index: int) -> tuple[str, list[str]]:
        tag_counts: dict[str, int] = {}
        category_counts: dict[str, int] = {}
        for member in members:
            for tag in member.get("tags", []):
                normalized = str(tag).strip()
                if normalized:
                    tag_counts[normalized] = tag_counts.get(normalized, 0) + 1
            category = str(member.get("category") or "").strip()
            if category and category != "other":
                category_counts[category] = category_counts.get(category, 0) + 1
        tags = [key for key, _ in sorted(tag_counts.items(), key=lambda item: (-item[1], item[0]))[:3]]
        if tags:
            label = " · ".join(tags[:2])
        elif category_counts:
            label = sorted(category_counts.items(), key=lambda item: (-item[1], item[0]))[0][0]
        else:
            label = Path(members[0]["file_path"]).stem if members else f"cluster-{cluster_index + 1}"
        return _safe_folder_name(label, f"cluster-{cluster_index + 1}"), tags

    def build(self, records: list[dict[str, Any]], cluster_count: int | None = None) -> dict[str, Any]:
        """Synchronously update the index and compute a cluster preview."""
        with self._lock:
            if not self.encoder.is_available():
                self._set_state(
                    "model_missing",
                    model_available=False,
                    error="EmbeddingGemma 모델이 로컬에 없습니다.",
                )
                raise EmbeddingModelUnavailable(self._status["error"])

            normalized: list[dict[str, Any]] = []
            for raw_record in records:
                record = _record_metadata(raw_record)
                path = Path(record["file_path"]).expanduser()
                if not path.is_file():
                    continue
                if raw_record.get("analysis_status") not in (None, "completed"):
                    continue
                record["file_path"] = str(path.resolve())
                normalized.append(record)

            progress = {
                "total_files": len(normalized),
                "processed_files": 0,
                "cached_files": 0,
                "encoded_chunks": 0,
                "current_file": None,
            }
            self._set_state(
                "indexing",
                model_available=True,
                progress=progress,
                error=None,
                clusters=[],
            )
            if not normalized:
                self._set_state("idle", error="임베딩할 완료 파일이 없습니다.")
                return self.status()

            cached = self._load_index()
            fingerprints: list[str] = []
            document_vectors: list[np.ndarray | None] = [None] * len(normalized)
            changed_chunks: list[str] = []
            changed_owners: list[int] = []
            changed_weights: list[int] = []

            for index, record in enumerate(normalized):
                path = Path(record["file_path"])
                progress["current_file"] = path.name
                fingerprint = self._fingerprint(record, path)
                fingerprints.append(fingerprint)
                previous = cached.get(record["file_path"])
                if previous and previous[0] == fingerprint:
                    document_vectors[index] = previous[1]
                    progress["cached_files"] += 1
                    progress["processed_files"] += 1
                    continue

                metadata = _metadata_text(record)
                chunks = [metadata]
                try:
                    content = _extract_file_text(path)
                except Exception as exc:
                    logger.warning("Content extraction failed for %s: %s", path, exc)
                    content = ""
                chunks.extend(chunk_text(content, self.chunk_chars, self.chunk_overlap))
                for chunk in chunks:
                    if not chunk.strip():
                        continue
                    changed_chunks.append(chunk)
                    changed_owners.append(index)
                    changed_weights.append(max(1, len(chunk)))

            if changed_chunks:
                encoded = self.encoder.encode(changed_chunks)
                if len(encoded) != len(changed_chunks):
                    raise RuntimeError("embedding model returned an unexpected vector count")
                for owner in sorted(set(changed_owners)):
                    positions = [i for i, item_owner in enumerate(changed_owners) if item_owner == owner]
                    owner_vectors = encoded[positions]
                    owner_weights = [changed_weights[i] for i in positions]
                    document_vectors[owner] = combine_chunk_vectors(owner_vectors, owner_weights)
                    progress["processed_files"] += 1
                progress["encoded_chunks"] = len(changed_chunks)

            if any(vector is None for vector in document_vectors):
                raise RuntimeError("document vector construction was incomplete")
            matrix = _normalize_rows(np.asarray(document_vectors, dtype=np.float32))
            self._save_index(normalized, fingerprints, matrix)

            self._set_state("clustering", progress=progress)
            wanted_clusters = cluster_count or _auto_cluster_count(len(normalized))
            wanted_clusters = max(1, min(int(wanted_clusters), len(normalized)))
            labels, centroids = spherical_kmeans(matrix, wanted_clusters)

            clusters: list[dict[str, Any]] = []
            for cluster_index in range(wanted_clusters):
                member_indices = np.flatnonzero(labels == cluster_index).tolist()
                members = [normalized[i] for i in member_indices]
                label, tags = self._label_cluster(members, cluster_index)
                similarities = matrix[member_indices] @ centroids[cluster_index]
                ranked = sorted(
                    zip(member_indices, similarities.tolist(), strict=True),
                    key=lambda pair: pair[1],
                    reverse=True,
                )
                files = [
                    {
                        "file_path": normalized[i]["file_path"],
                        "file_name": Path(normalized[i]["file_path"]).name,
                        "summary": normalized[i].get("summary") or None,
                        "similarity": round(float(similarity), 4),
                    }
                    for i, similarity in ranked
                ]
                clusters.append(
                    {
                        "id": f"cluster-{cluster_index + 1:02d}",
                        "label": label,
                        "file_count": len(files),
                        "cohesion": round(float(np.mean(similarities)), 4),
                        "tags": tags,
                        "files": files,
                    }
                )

            clusters.sort(key=lambda cluster: (-cluster["file_count"], cluster["label"]))
            for index, cluster in enumerate(clusters, start=1):
                cluster["id"] = f"cluster-{index:02d}"
            plan_seed = "\n".join(fingerprints) + json.dumps(clusters, ensure_ascii=False, sort_keys=True)
            plan_id = _short_hash(plan_seed)
            progress["current_file"] = None
            self._set_state(
                "ready",
                plan_id=plan_id,
                progress=progress,
                clusters=clusters,
                generated_at=datetime.now().isoformat(timespec="seconds"),
                snapshot_path=None,
            )
            return self.status()

    def start_build(self, records: list[dict[str, Any]], cluster_count: int | None = None) -> bool:
        """Start one background build; return False when a job is already active."""
        with self._lock:
            if self._worker and self._worker.is_alive():
                return False

            def run() -> None:
                try:
                    self.build(records, cluster_count=cluster_count)
                except EmbeddingModelUnavailable:
                    return
                except Exception as exc:
                    logger.exception("Semantic folder build failed")
                    with self._lock:
                        self._set_state("error", error=str(exc))

            self._worker = threading.Thread(target=run, daemon=True, name="semantic-folder-index")
            self._worker.start()
            return True

    def materialize(self) -> dict[str, Any]:
        """Create a versioned symlink snapshot and atomically point `current` at it."""
        with self._lock:
            if self._status.get("state") != "ready" or not self._status.get("clusters"):
                raise RuntimeError("먼저 임베딩 및 클러스터링을 완료하세요.")
            self._set_state("materializing")
            try:
                self.output_root.mkdir(parents=True, exist_ok=True)
                timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                snapshot = self.output_root / f"snapshot-{timestamp}-{self._status['plan_id']}"
                suffix = 1
                while snapshot.exists():
                    snapshot = self.output_root / f"snapshot-{timestamp}-{self._status['plan_id']}-{suffix}"
                    suffix += 1
                snapshot.mkdir()

                manifest_clusters: list[dict[str, Any]] = []
                total_links = 0
                for cluster_number, cluster in enumerate(self._status["clusters"], start=1):
                    folder_name = f"{cluster_number:02d}_{_safe_folder_name(cluster['label'], cluster['id'])}"
                    cluster_dir = snapshot / folder_name
                    cluster_dir.mkdir()
                    used_names: set[str] = set()
                    manifest_files: list[dict[str, str]] = []
                    for file_info in cluster["files"]:
                        source = Path(file_info["file_path"])
                        if not source.is_file():
                            continue
                        link_name = source.name
                        if link_name.casefold() in used_names:
                            link_name = f"{source.stem}__{_short_hash(str(source))}{source.suffix}"
                        used_names.add(link_name.casefold())
                        link_path = cluster_dir / link_name
                        link_path.symlink_to(source.resolve())
                        total_links += 1
                        manifest_files.append({"source": str(source.resolve()), "link": str(link_path)})
                    manifest_clusters.append(
                        {"id": cluster["id"], "label": cluster["label"], "folder": folder_name, "files": manifest_files}
                    )

                manifest = {
                    "plan_id": self._status["plan_id"],
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "file_count": total_links,
                    "source_files_untouched": True,
                    "clusters": manifest_clusters,
                }
                (snapshot / "_gemvis_manifest.json").write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
                )

                current = self.output_root / "current"
                if current.is_symlink():
                    current.unlink()
                elif current.exists():
                    raise RuntimeError(f"관리되지 않는 경로가 있어 current 링크를 만들 수 없습니다: {current}")
                temporary_link = self.output_root / ".current.tmp"
                if temporary_link.is_symlink():
                    temporary_link.unlink()
                temporary_link.symlink_to(snapshot.name, target_is_directory=True)
                temporary_link.replace(current)

                result = {
                    "status": "created",
                    "snapshot_path": str(snapshot),
                    "current_path": str(current),
                    "file_count": total_links,
                    "cluster_count": len(manifest_clusters),
                }
                self._set_state("ready", snapshot_path=str(snapshot), materialized=result)
                return result
            except Exception as exc:
                self._set_state("error", error=str(exc))
                raise
