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
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "google/embeddinggemma-300m"
TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

HIERARCHY_VERSION = 3
REPRESENTATION_VERSION = 2
ROUTING_VERSION = "corpus-hierarchy-v1"
NAMING_SCHEMA_VERSION = "domain-topic-name-v3"
FALLBACK_NAMING_VERSION = "deterministic-v3"
DEFAULT_FILE_CONFIDENCE_MIN = 0.55
DEFAULT_FILE_MARGIN_MIN = 0.015
MAX_AUTO_DOMAINS = 8

GENERIC_TOPIC_LABELS = {
    "문서", "마크다운", "기술 문서", "코드", "이미지", "pdf", "markdown", "document",
    "documents", "file", "files", "json", "csv", "text", "스크립트",
}
SENSITIVE_PATTERNS = (
    "개인정보", "개인 정보", "주민등록", "여권 번호", "생년월일", "주소록", "개인 연락처",
    "개인 계정", "은행 계좌", "계좌번호", "의료 기록", "건강 기록", "이력서", "내 연락처",
    "personal identity", "identity document", "private contact", "personal account",
    "bank account number", "medical record", "health record", "passport number",
)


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
        if self.local_dir and all((self.local_dir / name).is_file() for name in (
            "config.json", "model.safetensors", "tokenizer.json", "modules.json",
            "2_Dense/model.safetensors", "3_Dense/model.safetensors",
        )):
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

    def _encode_with(self, method: str, texts: list[str], **kwargs: Any) -> np.ndarray:
        if not texts:
            return np.empty((0, 768), dtype=np.float32)
        vectors = getattr(self._get_model(), method)(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
            **kwargs,
        )
        return _normalize_rows(np.asarray(vectors, dtype=np.float32))

    def encode(self, texts: list[str]) -> np.ndarray:
        """Encode corpus text for semantic clustering."""
        return self._encode_with("encode", texts, prompt_name="Clustering")

    def encode_documents(self, texts: list[str]) -> np.ndarray:
        """Encode indexed documents with EmbeddingGemma's retrieval-document route."""
        return self._encode_with("encode_document", texts)

    def encode_queries(self, texts: list[str]) -> np.ndarray:
        """Encode search text with EmbeddingGemma's retrieval-query route."""
        return self._encode_with("encode_query", texts)


def _safe_folder_name(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "-", value).strip(" .-")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return (cleaned[:80] or fallback).strip()


def _short_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]


class DeterministicTopicNamer:
    """Fallback hierarchy namer used by tests and when the local LLM is disabled."""

    fallback_version = FALLBACK_NAMING_VERSION

    def __init__(self):
        self.attempted_calls = 0

    def name_topics(self, topic_inputs: list[dict[str, Any]]) -> dict[str, str]:
        return {item["id"]: item["fallback_label"] for item in topic_inputs}

    def name_domains(self, domain_inputs: list[dict[str, Any]]) -> dict[str, str]:
        return {item["id"]: item["fallback_label"] for item in domain_inputs}

    def organize_domains(self, topic_inputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return []


class LocalTopicNamer(DeterministicTopicNamer):
    """Bounded local-LLM hierarchy naming with deterministic fallback."""

    def __init__(self, batch_size: int = 6):
        super().__init__()
        self.batch_size = max(1, batch_size)

    def _name_items(
        self,
        inputs: list[dict[str, Any]],
        *,
        item_key: str,
        function_name: str,
        description: str,
        prompt_prefix: str,
    ) -> dict[str, str]:
        names = {item["id"]: item["fallback_label"] for item in inputs}
        if not inputs:
            return names

        try:
            from gemvis.llm_client import complete_with_tools
        except Exception as exc:
            logger.warning("Topic namer unavailable: %s", exc)
            return names

        tool = {
            "type": "function",
            "function": {
                "name": function_name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        item_key: {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "label": {"type": "string"},
                                },
                                "required": ["id", "label"],
                            },
                        }
                    },
                    "required": [item_key],
                },
            },
        }

        for start in range(0, len(inputs), self.batch_size):
            batch = inputs[start : start + self.batch_size]
            evidence = [
                {
                    "id": item["id"],
                    "fallback": item["fallback_label"],
                    "tags": item.get("tags", [])[:5],
                    "entities": item.get("entities", [])[:5],
                    "files": item.get("representatives", [])[:4],
                    "topics": item.get("topics", [])[:8],
                }
                for item in batch
            ]
            prompt = (
                prompt_prefix
                +
                "'문서', '마크다운', '코드', '파일', '기술 문서' 같은 형식명만 사용하지 마세요. "
                "입력에 없는 고정 분류 체계를 억지로 적용하지 말고 실제 내용의 공통점을 표현하세요. "
                "입력 ID를 그대로 반환하세요.\n\n"
                + json.dumps(evidence, ensure_ascii=False)
            )
            self.attempted_calls += 1
            try:
                result = complete_with_tools(
                    prompt,
                    tools=[tool],
                    system="당신은 개인 문서 모음에서 자연스러운 계층 분류 체계를 발견하는 정보 설계자입니다.",
                    temperature=0.1,
                    tool_choice="required",
                )
                for call in result.get("tool_calls", []):
                    function = getattr(call, "function", None)
                    raw_args = getattr(function, "arguments", None)
                    if not raw_args and isinstance(call, dict):
                        raw_args = call.get("function", {}).get("arguments")
                    parsed = json.loads(raw_args or "{}")
                    for item in parsed.get(item_key, []):
                        item_id = str(item.get("id") or "")
                        label = _safe_folder_name(str(item.get("label") or ""), "")
                        if item_id in names and label and label.casefold() not in GENERIC_TOPIC_LABELS:
                            names[item_id] = label
            except Exception as exc:
                logger.warning("Hierarchy naming batch failed; using deterministic names: %s", exc)
        return names

    def name_topics(self, topic_inputs: list[dict[str, Any]]) -> dict[str, str]:
        return self._name_items(
            topic_inputs,
            item_key="topics",
            function_name="name_semantic_topics",
            description="대표 파일을 바탕으로 의미 폴더의 구체적인 한국어 주제명을 정합니다.",
            prompt_prefix="다음 의미 군집마다 실제 내용을 설명하는 구체적인 한국어 주제명을 2~5단어로 정하세요. ",
        )

    def name_domains(self, domain_inputs: list[dict[str, Any]]) -> dict[str, str]:
        return self._name_items(
            domain_inputs,
            item_key="domains",
            function_name="name_semantic_domains",
            description="여러 하위 주제를 포괄하는 자연스러운 한국어 상위 폴더명을 정합니다.",
            prompt_prefix="다음 주제 묶음마다 하위 주제를 포괄하는 한국어 상위 영역명을 1~4단어로 정하세요. ",
        )

    def organize_domains(self, topic_inputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Group a bounded list of discovered topics into useful top-level domains."""
        if not topic_inputs:
            return []
        try:
            from gemvis.llm_client import complete_with_tools
        except Exception as exc:
            logger.warning("Domain organizer unavailable: %s", exc)
            return []

        tool = {
            "type": "function",
            "function": {
                "name": "organize_semantic_domains",
                "description": "발견된 문서 주제들을 의미 있는 상위 영역으로 묶습니다.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "domains": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "label": {"type": "string"},
                                    "topic_ids": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                },
                                "required": ["id", "label", "topic_ids"],
                            },
                        }
                    },
                    "required": ["domains"],
                },
            },
        }
        evidence = [
            {
                "id": item["id"],
                "label": item["label"],
                "file_count": item["file_count"],
                "tags": item.get("tags", [])[:5],
                "representative_summaries": item.get("representatives", [])[:2],
            }
            for item in topic_inputs
        ]
        prompt = (
            "아래 주제들을 사용자가 탐색하기 좋은 5~8개의 상위 폴더로 묶으세요. "
            "프로젝트/공부/아이디어 같은 미리 정한 분류를 강제하지 말고 이 코퍼스에서 실제로 드러난 영역을 사용하세요. "
            "기술 주제가 많다면 개발 언어, AI 에이전트, 품질·보안, 데이터·인프라처럼 내용상 자연스러운 경계를 만드세요. "
            "각 topic id는 정확히 한 번만 포함하고 누락하거나 새 topic id를 만들지 마세요. "
            "특별한 이유가 없으면 한 영역에 전체 파일의 70% 이상을 몰아넣거나 하나짜리 영역을 만들지 마세요. "
            "상위 이름은 구체적인 한국어 1~4단어로 쓰고 파일 형식명은 피하세요.\n\n"
            + json.dumps(evidence, ensure_ascii=False)
        )
        self.attempted_calls += 1
        try:
            result = complete_with_tools(
                prompt,
                tools=[tool],
                system="당신은 개인 문서 코퍼스의 실제 내용에서 균형 잡힌 정보 구조를 발견하는 분류 전문가입니다.",
                temperature=0.1,
                tool_choice="required",
            )
            for call in result.get("tool_calls", []):
                function = getattr(call, "function", None)
                raw_args = getattr(function, "arguments", None)
                if not raw_args and isinstance(call, dict):
                    raw_args = call.get("function", {}).get("arguments")
                parsed = json.loads(raw_args or "{}")
                domains = parsed.get("domains")
                if isinstance(domains, list):
                    return domains
        except Exception as exc:
            logger.warning("Domain organization failed; using embedding fallback: %s", exc)
        return []


def _iter_entity_values(record: dict[str, Any]) -> list[str]:
    entities = record.get("entities") or {}
    if not isinstance(entities, dict):
        return []
    values: list[str] = []
    for raw in entities.values():
        if isinstance(raw, list):
            values.extend(str(item).strip() for item in raw if str(item).strip())
        elif raw:
            values.append(str(raw).strip())
    return values


def _project_entities(record: dict[str, Any]) -> list[str]:
    entities = record.get("entities") or {}
    if not isinstance(entities, dict):
        return []
    raw = entities.get("projects") or []
    if not isinstance(raw, list):
        raw = [raw]
    return [str(item).strip() for item in raw if str(item).strip()]


def _semantic_metadata_text(record: dict[str, Any]) -> str:
    """Content evidence excluding extension, path provenance, and generic genre."""
    parts = [str(record.get("summary") or "")]
    parts.extend(
        tag for tag in record.get("tags", [])
        if str(tag).strip().casefold() not in GENERIC_TOPIC_LABELS
    )
    return " ".join(str(part) for part in parts if str(part).strip()).casefold()


def _sensitive_evidence(record: dict[str, Any]) -> list[str]:
    text = " ".join([_semantic_metadata_text(record), " ".join(_iter_entity_values(record))]).casefold()
    return [pattern for pattern in SENSITIVE_PATTERNS if pattern.casefold() in text]


def _cosine_silhouette(vectors: np.ndarray, labels: np.ndarray) -> float:
    """Small deterministic cosine silhouette used only for domain-count selection."""
    vectors = _normalize_rows(vectors)
    if len(vectors) < 3 or len(set(labels.tolist())) < 2:
        return -1.0
    distances = 1.0 - vectors @ vectors.T
    scores: list[float] = []
    for index, label in enumerate(labels):
        own = np.flatnonzero(labels == label)
        own = own[own != index]
        a = float(np.mean(distances[index, own])) if len(own) else 0.0
        other_means = [
            float(np.mean(distances[index, labels == other]))
            for other in sorted(set(labels.tolist()))
            if other != int(label)
        ]
        b = min(other_means) if other_means else 0.0
        denominator = max(a, b)
        scores.append((b - a) / denominator if denominator > 0 else 0.0)
    return float(np.mean(scores))


def _auto_domain_clustering(topic_centroids: np.ndarray) -> tuple[np.ndarray, np.ndarray, int, float]:
    """Choose a broad corpus-derived domain partition without a fixed ontology."""
    topic_count = len(topic_centroids)
    if topic_count == 1:
        return np.zeros(1, dtype=np.int32), topic_centroids.copy(), 1, 1.0
    if topic_count == 2:
        similarity = float(topic_centroids[0] @ topic_centroids[1])
        if similarity >= 0.75:
            centroid = _normalize_vector(np.mean(topic_centroids, axis=0))[None, :]
            return np.zeros(2, dtype=np.int32), centroid, 1, 1.0
        labels, centroids = spherical_kmeans(topic_centroids, 2)
        return labels, centroids, 2, 1.0

    target = max(2, min(MAX_AUTO_DOMAINS, int(round(math.sqrt(topic_count)))))
    minimum = 2 if topic_count < 8 else 3
    maximum = min(MAX_AUTO_DOMAINS, topic_count)
    best: tuple[float, np.ndarray, np.ndarray, int, float] | None = None
    for count in range(minimum, maximum + 1):
        labels, centroids = spherical_kmeans(topic_centroids, count)
        silhouette = _cosine_silhouette(topic_centroids, labels)
        sizes = np.bincount(labels, minlength=count).astype(np.float32)
        imbalance = float(np.std(sizes) / max(1.0, np.mean(sizes)))
        # Silhouette drives the choice; a light granularity/balance prior keeps
        # tiny corpora from collapsing into one overly broad two-domain split.
        score = silhouette - 0.025 * abs(count - target) - 0.02 * imbalance
        candidate = (score, labels, centroids, count, silhouette)
        if best is None or score > best[0] or (score == best[0] and count < best[3]):
            best = candidate
    assert best is not None
    return best[1], best[2], best[3], best[4]


def _non_generic_tags(members: list[dict[str, Any]], limit: int = 5) -> list[str]:
    counts: Counter[str] = Counter()
    display: dict[str, str] = {}
    for member in members:
        for raw in member.get("tags", []):
            value = str(raw).strip()
            folded = value.casefold()
            if value and folded not in GENERIC_TOPIC_LABELS:
                counts[folded] += 1
                display.setdefault(folded, value)
    return [display[key] for key, _ in counts.most_common(limit)]


def _common_subdirectory(members: list[dict[str, Any]]) -> str | None:
    if not members:
        return None
    try:
        common = Path(os.path.commonpath([member["file_path"] for member in members])).resolve()
    except (ValueError, OSError):
        return None
    parts = common.parts
    # /home/<user>/<repo> is provenance root, not a concrete topic.
    if len(parts) < 5:
        return None
    value = common.name.strip()
    return value if value and not value.startswith(".") else None


def _deterministic_topic_label(
    members: list[dict[str, Any]],
    topic_index: int,
) -> tuple[str, list[str], list[str]]:
    tags = _non_generic_tags(members)
    entity_counts: Counter[str] = Counter()
    for member in members:
        entity_counts.update(_project_entities(member))
    entities = [name for name, _ in entity_counts.most_common(5)]

    if entities and entity_counts[entities[0]] >= max(2, math.ceil(len(members) * 0.15)):
        label = entities[0]
    else:
        common_dir = _common_subdirectory(members)
        if common_dir:
            label = common_dir
        elif tags:
            label = " · ".join(tags[:2])
        else:
            label = f"의미 주제 {topic_index + 1}"
    if label.casefold() in GENERIC_TOPIC_LABELS:
        label = " · ".join(tags[:2]) if tags else f"의미 주제 {topic_index + 1}"
    return _safe_folder_name(label, f"topic-{topic_index + 1}"), tags, entities


def _deterministic_domain_label(topics: list[dict[str, Any]], domain_index: int) -> str:
    tags: Counter[str] = Counter()
    display: dict[str, str] = {}
    for topic in topics:
        for raw in topic.get("tags", []):
            value = str(raw).strip()
            folded = value.casefold()
            if value and folded not in GENERIC_TOPIC_LABELS:
                tags[folded] += max(1, len(topic.get("member_indices", [])))
                display.setdefault(folded, value)
    common = [display[key] for key, _ in tags.most_common(2)]
    if common:
        return _safe_folder_name(" · ".join(common), f"영역 {domain_index + 1}")
    largest = max(topics, key=lambda topic: len(topic.get("member_indices", [])), default=None)
    if largest and largest.get("label"):
        return _safe_folder_name(str(largest["label"]), f"영역 {domain_index + 1}")
    return f"영역 {domain_index + 1}"


def _root_bucket(file_path: str) -> str:
    path = Path(file_path)
    parts = path.parts
    if len(parts) >= 4 and parts[0] == "/" and parts[1] == "home":
        return str(Path(*parts[:4]))
    return str(path.parent)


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
    """Semantic metadata only; filenames, paths, categories and extensions are provenance."""
    parts: list[str] = []
    if record.get("summary"):
        parts.append(f"summary: {record['summary']}")
    tags = [
        str(tag)
        for tag in record.get("tags", [])
        if str(tag).strip().casefold() not in GENERIC_TOPIC_LABELS
    ]
    if tags:
        parts.append("tags: " + ", ".join(tags))
    return " | ".join(parts) or "내용 요약 없음"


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
    """Persistent embedding index and immutable purpose/topic folder plans."""

    def __init__(
        self,
        *,
        state_dir: str | Path,
        output_root: str | Path,
        encoder: Any | None = None,
        topic_namer: Any | None = None,
        chunk_chars: int = 3200,
        chunk_overlap: int = 320,
        encode_batch_size: int = 192,
    ):
        self.state_dir = Path(state_dir).expanduser().resolve()
        self.output_root = Path(output_root).expanduser().resolve()
        self.encoder = encoder or EmbeddingGemmaEncoder()
        self.topic_namer = topic_namer or DeterministicTopicNamer()
        self.chunk_chars = chunk_chars
        self.chunk_overlap = chunk_overlap
        if encode_batch_size < 1:
            raise ValueError("encode_batch_size must be positive")
        self.encode_batch_size = encode_batch_size
        self.index_path = self.state_dir / "semantic_index.npz"
        self.status_path = self.state_dir / "semantic_folders.json"
        self.topic_names_path = self.state_dir / "semantic_topic_names.json"
        self.domain_plan_path = self.state_dir / "semantic_domain_plan.json"
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._status = self._load_status()

    @staticmethod
    def _empty_progress() -> dict[str, Any]:
        return {
            "total_files": 0,
            "processed_files": 0,
            "cached_files": 0,
            "total_chunks": 0,
            "encoded_chunks": 0,
            "routing_text_count": 0,
            "routing_anchor_count": 0,
            "current_file": None,
        }

    def _default_status(self) -> dict[str, Any]:
        available = bool(self.encoder.is_available())
        return {
            "state": "idle" if available else "model_missing",
            "model_name": self.encoder.model_name,
            "model_available": available,
            "hierarchy_version": HIERARCHY_VERSION,
            "representation_version": REPRESENTATION_VERSION,
            "progress": self._empty_progress(),
            "folder_plan": None,
            "hierarchy": [],
            "preview_links": [],
            "clusters": [],
            "unclassified_count": 0,
            "low_confidence_count": 0,
            "corpus_metrics": {},
            "error": None,
            "output_root": str(self.output_root),
            "snapshot_path": None,
        }

    def _load_status(self) -> dict[str, Any]:
        if self.status_path.exists():
            try:
                loaded = json.loads(self.status_path.read_text(encoding="utf-8"))
                available = bool(self.encoder.is_available())
                loaded["model_name"] = self.encoder.model_name
                loaded["model_available"] = available
                loaded["output_root"] = str(self.output_root)
                loaded["hierarchy_version"] = loaded.get("hierarchy_version", HIERARCHY_VERSION)
                loaded["representation_version"] = loaded.get(
                    "representation_version", REPRESENTATION_VERSION
                )
                progress = loaded.get("progress") if isinstance(loaded.get("progress"), dict) else {}
                loaded["progress"] = {**self._empty_progress(), **progress}
                loaded.setdefault("folder_plan", None)
                loaded.setdefault("hierarchy", [])
                loaded.setdefault("preview_links", [])
                loaded.setdefault("clusters", [])
                loaded.setdefault("unclassified_count", 0)
                loaded.setdefault("low_confidence_count", 0)
                loaded.setdefault("corpus_metrics", {})
                if loaded.get("state") in {"indexing", "clustering", "materializing"}:
                    loaded["state"] = "idle" if available else "model_missing"
                elif loaded.get("state") == "model_missing" and available:
                    loaded["state"] = "idle"
                    loaded["error"] = None
                elif not available and loaded.get("state") != "ready":
                    loaded["state"] = "model_missing"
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
            if self._status["state"] == "model_missing" and self.encoder.is_available():
                self._status.update(state="idle", model_available=True, error=None)
            return json.loads(json.dumps(self._status, ensure_ascii=False))

    def _set_state(self, state: str, **updates: Any) -> None:
        with self._lock:
            self._status.update(updates)
            self._status["state"] = state
            self._save_status()

    def _fingerprint(self, record: dict[str, Any], path: Path) -> str:
        stat = path.stat()
        metadata = _metadata_text(record)
        raw = (
            f"{path.resolve()}\0{stat.st_size}\0{stat.st_mtime_ns}\0{metadata}\0"
            f"{self.encoder.model_name}\0{self.chunk_chars}\0{self.chunk_overlap}\0"
            f"representation={REPRESENTATION_VERSION}"
        )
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

    def _load_topic_names(self) -> dict[str, str]:
        if not self.topic_names_path.exists():
            return {}
        try:
            loaded = json.loads(self.topic_names_path.read_text(encoding="utf-8"))
            return {
                str(key): str(value)
                for key, value in loaded.items()
                if isinstance(value, str) and value.strip()
            }
        except (OSError, ValueError, TypeError):
            logger.warning("Ignoring invalid topic-name cache at %s", self.topic_names_path)
            return {}

    def _save_topic_names(self, names: dict[str, str]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.topic_names_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(names, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.topic_names_path)

    def _load_domain_plan(self, cache_key: str) -> list[dict[str, Any]]:
        if not self.domain_plan_path.exists():
            return []
        try:
            loaded = json.loads(self.domain_plan_path.read_text(encoding="utf-8"))
            if loaded.get("cache_key") == cache_key and isinstance(loaded.get("domains"), list):
                return loaded["domains"]
        except (OSError, ValueError, TypeError, AttributeError):
            logger.warning("Ignoring invalid domain-plan cache at %s", self.domain_plan_path)
        return []

    def _save_domain_plan(self, cache_key: str, domains: list[dict[str, Any]]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.domain_plan_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"cache_key": cache_key, "domains": domains}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self.domain_plan_path)

    def _build_topics(
        self,
        normalized: list[dict[str, Any]],
        matrix: np.ndarray,
        fingerprints: list[str],
        *,
        cluster_count: int | None,
    ) -> tuple[list[dict[str, Any]], int]:
        wanted = cluster_count or _auto_cluster_count(len(normalized))
        wanted = max(1, min(int(wanted), len(normalized)))
        labels, centroids = spherical_kmeans(matrix, wanted)
        all_similarities = matrix @ centroids.T

        topics: list[dict[str, Any]] = []
        for topic_index in range(wanted):
            indices = np.flatnonzero(labels == topic_index).tolist()
            if not indices:
                continue
            members = [normalized[index] for index in indices]
            similarities = all_similarities[indices, topic_index]
            if wanted > 1:
                second_best = np.partition(all_similarities[indices], -2, axis=1)[:, -2]
                margins = similarities - second_best
            else:
                margins = np.ones(len(indices), dtype=np.float32)
            fallback_label, tags, entities = _deterministic_topic_label(members, topic_index)
            topics.append(
                {
                    "member_indices": indices,
                    "similarities": similarities.tolist(),
                    "margins": margins.tolist(),
                    "centroid": centroids[topic_index],
                    "cohesion": round(float(np.mean(similarities)), 4),
                    "fallback_label": fallback_label,
                    "tags": tags,
                    "entities": entities,
                    "name_cache_key": _short_hash(
                        "\n".join(sorted(fingerprints[index] for index in indices))
                        + f"\0topic\0{NAMING_SCHEMA_VERSION}\0{FALLBACK_NAMING_VERSION}"
                    ),
                }
            )

        cache = self._load_topic_names()
        missing_inputs: list[dict[str, Any]] = []
        missing_topics: list[dict[str, Any]] = []
        for topic_index, topic in enumerate(topics):
            topic_id = f"topic-input-{topic_index + 1}"
            topic["input_id"] = topic_id
            cached_label = cache.get(topic["name_cache_key"])
            if cached_label:
                topic["label"] = cached_label
            else:
                ranked = sorted(
                    zip(topic["member_indices"], topic["similarities"], strict=True),
                    key=lambda item: item[1],
                    reverse=True,
                )
                missing_inputs.append(
                    {
                        "id": topic_id,
                        "fallback_label": topic["fallback_label"],
                        "tags": topic["tags"],
                        "entities": topic["entities"],
                        "representatives": [
                            {
                                "summary": str(normalized[index].get("summary") or "")[:500],
                            }
                            for index, _ in ranked[:4]
                        ],
                    }
                )
                missing_topics.append(topic)

        calls_before = int(
            getattr(self.topic_namer, "attempted_calls", getattr(self.topic_namer, "calls", 0))
        )
        if missing_inputs:
            named = self.topic_namer.name_topics(missing_inputs)
            if isinstance(named, list):
                named = {
                    item["id"]: label
                    for item, label in zip(missing_inputs, named, strict=False)
                }
            if not isinstance(named, dict):
                named = {}
            for topic in missing_topics:
                label = _safe_folder_name(
                    str(named.get(topic["input_id"]) or topic["fallback_label"]),
                    topic["fallback_label"],
                )
                if label.casefold() in GENERIC_TOPIC_LABELS:
                    label = topic["fallback_label"]
                topic["label"] = label
                cache[topic["name_cache_key"]] = label
            self._save_topic_names(cache)
        calls_after = int(
            getattr(self.topic_namer, "attempted_calls", getattr(self.topic_namer, "calls", calls_before))
        )
        return topics, max(0, calls_after - calls_before)

    def _build_domains(
        self,
        normalized: list[dict[str, Any]],
        topics: list[dict[str, Any]],
        *,
        domain_count: int | None,
    ) -> tuple[list[dict[str, Any]], int, float, int]:
        topic_centroids = _normalize_rows(
            np.asarray([topic["centroid"] for topic in topics], dtype=np.float32)
        )
        calls_before = int(
            getattr(self.topic_namer, "attempted_calls", getattr(self.topic_namer, "calls", 0))
        )
        organized_labels: dict[int, str] = {}
        labels: np.ndarray | None = None
        centroids: np.ndarray | None = None
        selected_count = 0
        silhouette = -1.0

        if domain_count is None:
            topic_inputs: list[dict[str, Any]] = []
            for topic in topics:
                ranked = sorted(
                    zip(topic["member_indices"], topic["similarities"], strict=True),
                    key=lambda item: item[1],
                    reverse=True,
                )
                topic_inputs.append(
                    {
                        "id": topic["input_id"],
                        "label": topic["label"],
                        "file_count": len(topic["member_indices"]),
                        "tags": topic.get("tags", []),
                        "representatives": [
                            str(normalized[index].get("summary") or "")[:400]
                            for index, _ in ranked[:2]
                        ],
                    }
                )
            organization_key = _short_hash(
                "\n".join(sorted(topic["name_cache_key"] for topic in topics))
                + f"\0organization\0{NAMING_SCHEMA_VERSION}"
            )
            proposed = self._load_domain_plan(organization_key)
            if not proposed:
                organizer = getattr(self.topic_namer, "organize_domains", None)
                proposed = organizer(topic_inputs) if callable(organizer) else []

            topic_lookup = {item["id"]: index for index, item in enumerate(topic_inputs)}
            proposed_labels = np.full(len(topics), -1, dtype=np.int32)
            valid = isinstance(proposed, list) and 2 <= len(proposed) <= min(MAX_AUTO_DOMAINS, len(topics))
            cleaned_plan: list[dict[str, Any]] = []
            used_topic_ids: set[str] = set()
            if valid:
                for raw_domain in proposed:
                    raw_topic_ids = raw_domain.get("topic_ids") if isinstance(raw_domain, dict) else None
                    label = _safe_folder_name(str(raw_domain.get("label") or ""), "") if isinstance(raw_domain, dict) else ""
                    if (
                        not isinstance(raw_topic_ids, list)
                        or not raw_topic_ids
                        or not label
                        or label.casefold() in GENERIC_TOPIC_LABELS
                    ):
                        valid = False
                        break
                    # Local models occasionally repeat one topic or omit a few.
                    # Keep the first valid assignment and repair the remainder
                    # deterministically from topic-centroid similarity below.
                    topic_ids = [
                        str(topic_id)
                        for topic_id in raw_topic_ids
                        if str(topic_id) in topic_lookup and str(topic_id) not in used_topic_ids
                    ]
                    if not topic_ids:
                        continue
                    proposed_index = len(cleaned_plan)
                    used_topic_ids.update(topic_ids)
                    for topic_id in topic_ids:
                        proposed_labels[topic_lookup[topic_id]] = proposed_index
                    cleaned_plan.append(
                        {
                            "id": str(raw_domain.get("id") or f"domain-{proposed_index + 1}"),
                            "label": label,
                            "topic_ids": topic_ids,
                        }
                    )
                valid = valid and 2 <= len(cleaned_plan) <= MAX_AUTO_DOMAINS
            if valid and used_topic_ids != set(topic_lookup):
                weights = np.asarray([len(topic["member_indices"]) for topic in topics], dtype=np.float32)
                group_weights = np.asarray(
                    [
                        sum(weights[topic_lookup[topic_id]] for topic_id in domain["topic_ids"])
                        for domain in cleaned_plan
                    ],
                    dtype=np.float32,
                )
                missing_ids = sorted(
                    set(topic_lookup) - used_topic_ids,
                    key=lambda topic_id: (-weights[topic_lookup[topic_id]], topic_id),
                )
                for topic_id in missing_ids:
                    topic_index = topic_lookup[topic_id]
                    group_centroids = np.asarray(
                        [
                            _normalize_vector(
                                np.mean(
                                    topic_centroids[
                                        [topic_lookup[item] for item in domain["topic_ids"]]
                                    ],
                                    axis=0,
                                )
                            )
                            for domain in cleaned_plan
                        ],
                        dtype=np.float32,
                    )
                    balance_penalty = 0.12 * group_weights / max(1.0, float(np.sum(group_weights)))
                    chosen = int(np.argmax(topic_centroids[topic_index] @ group_centroids.T - balance_penalty))
                    cleaned_plan[chosen]["topic_ids"].append(topic_id)
                    proposed_labels[topic_index] = chosen
                    group_weights[chosen] += weights[topic_index]
                    used_topic_ids.add(topic_id)
                valid = used_topic_ids == set(topic_lookup)
            if valid:
                weights = np.asarray([len(topic["member_indices"]) for topic in topics], dtype=np.float32)
                grouped_weights = np.bincount(proposed_labels, weights=weights, minlength=len(cleaned_plan))
                max_share = float(np.max(grouped_weights) / np.sum(grouped_weights))
                valid = max_share <= 0.70 or len(topics) < 8
            if valid:
                labels = proposed_labels
                selected_count = len(cleaned_plan)
                centroids = np.asarray(
                    [
                        _normalize_vector(np.mean(topic_centroids[labels == index], axis=0))
                        for index in range(selected_count)
                    ],
                    dtype=np.float32,
                )
                silhouette = _cosine_silhouette(topic_centroids, labels)
                organized_labels = {
                    index: cleaned_plan[index]["label"] for index in range(selected_count)
                }
                self._save_domain_plan(organization_key, cleaned_plan)
            else:
                logger.warning("Ignoring invalid or collapsed LLM domain organization; using embedding fallback")

        if labels is None or centroids is None:
            if domain_count is None:
                labels, centroids, selected_count, silhouette = _auto_domain_clustering(topic_centroids)
            else:
                selected_count = max(1, min(int(domain_count), len(topics)))
                labels, centroids = spherical_kmeans(topic_centroids, selected_count)
                silhouette = _cosine_silhouette(topic_centroids, labels) if selected_count > 1 else 1.0

        cache = self._load_topic_names()
        domains: list[dict[str, Any]] = []
        missing_inputs: list[dict[str, Any]] = []
        missing_domains: list[dict[str, Any]] = []
        for domain_index in range(selected_count):
            topic_indices = np.flatnonzero(labels == domain_index).tolist()
            if not topic_indices:
                continue
            grouped_topics = [topics[index] for index in topic_indices]
            domain_key = _short_hash(
                "\n".join(sorted(topic["name_cache_key"] for topic in grouped_topics))
                + f"\0domain\0{NAMING_SCHEMA_VERSION}\0{FALLBACK_NAMING_VERSION}"
            )
            fallback_label = _deterministic_domain_label(grouped_topics, domain_index)
            domain = {
                "input_id": f"domain-input-{domain_index + 1}",
                "name_cache_key": domain_key,
                "fallback_label": fallback_label,
                "topic_indices": topic_indices,
                "centroid": centroids[domain_index],
                "topic_cohesion": round(
                    float(np.mean(topic_centroids[topic_indices] @ centroids[domain_index])), 4
                ),
            }
            organized_label = organized_labels.get(domain_index)
            cached_label = cache.get(domain_key)
            if organized_label:
                domain["label"] = organized_label
                cache[domain_key] = organized_label
            elif cached_label:
                domain["label"] = cached_label
            else:
                representatives: list[dict[str, str]] = []
                for topic in sorted(
                    grouped_topics,
                    key=lambda item: len(item["member_indices"]),
                    reverse=True,
                )[:4]:
                    ranked = sorted(
                        zip(topic["member_indices"], topic["similarities"], strict=True),
                        key=lambda item: item[1],
                        reverse=True,
                    )
                    if ranked:
                        record = normalized[ranked[0][0]]
                        representatives.append({"summary": str(record.get("summary") or "")[:500]})
                missing_inputs.append(
                    {
                        "id": domain["input_id"],
                        "fallback_label": fallback_label,
                        "topics": [topic["label"] for topic in grouped_topics],
                        "tags": [tag for topic in grouped_topics for tag in topic.get("tags", [])][:8],
                        "representatives": representatives,
                    }
                )
                missing_domains.append(domain)
            domains.append(domain)

        if organized_labels:
            self._save_topic_names(cache)

        if missing_inputs:
            method = getattr(self.topic_namer, "name_domains", None)
            named = method(missing_inputs) if callable(method) else {}
            if isinstance(named, list):
                named = {
                    item["id"]: label
                    for item, label in zip(missing_inputs, named, strict=False)
                }
            if not isinstance(named, dict):
                named = {}
            for domain in missing_domains:
                label = _safe_folder_name(
                    str(named.get(domain["input_id"]) or domain["fallback_label"]),
                    domain["fallback_label"],
                )
                if label.casefold() in GENERIC_TOPIC_LABELS:
                    label = domain["fallback_label"]
                domain["label"] = label
                cache[domain["name_cache_key"]] = label
            self._save_topic_names(cache)
        calls_after = int(
            getattr(self.topic_namer, "attempted_calls", getattr(self.topic_namer, "calls", calls_before))
        )

        used_labels: Counter[str] = Counter()
        for domain in domains:
            folded = str(domain["label"]).casefold()
            used_labels[folded] += 1
            if used_labels[folded] > 1:
                domain["label"] = f"{domain['label']} {used_labels[folded]}"
        for topic_index, domain_index in enumerate(labels.tolist()):
            topics[topic_index]["domain_index"] = int(domain_index)
            topics[topic_index]["domain_similarity"] = round(
                float(topic_centroids[topic_index] @ centroids[domain_index]), 4
            )
        return domains, selected_count, round(float(silhouette), 4), max(0, calls_after - calls_before)

    def _compile_folder_plan(
        self,
        normalized: list[dict[str, Any]],
        topics: list[dict[str, Any]],
        domain_groups: list[dict[str, Any]],
        fingerprints: list[str],
        *,
        confidence_min: float,
        margin_min: float,
        naming_call_count: int,
        selected_domain_count: int,
        domain_silhouette: float,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        domains: list[dict[str, Any]] = []
        preview_links: list[dict[str, Any]] = []
        legacy_clusters: list[dict[str, Any]] = []
        low_confidence_count = 0

        ordered_domain_groups = sorted(
            domain_groups,
            key=lambda group: (
                -sum(len(topics[index]["member_indices"]) for index in group["topic_indices"]),
                str(group["label"]),
            ),
        )
        for domain_ordinal, domain_group in enumerate(ordered_domain_groups, start=1):
            grouped_topics = [topics[index] for index in domain_group["topic_indices"]]
            grouped_topics.sort(key=lambda topic: (-len(topic["member_indices"]), topic["label"]))
            domain_id = f"domain-{domain_group['name_cache_key']}"
            domain_folder = f"{domain_ordinal:02d}_{_safe_folder_name(domain_group['label'], domain_id)}"
            compiled_topics: list[dict[str, Any]] = []
            domain_confidences: list[float] = []

            for topic_ordinal, topic in enumerate(grouped_topics, start=1):
                topic_id = f"topic-{topic['name_cache_key']}"
                topic_folder = f"{topic_ordinal:02d}_{_safe_folder_name(topic['label'], topic_id)}"
                ranked = sorted(
                    zip(topic["member_indices"], topic["similarities"], topic["margins"], strict=True),
                    key=lambda item: (-item[1], normalized[item[0]]["file_path"]),
                )
                used_names: set[str] = set()
                files: list[dict[str, Any]] = []
                for record_index, similarity, margin in ranked:
                    record = normalized[record_index]
                    source = Path(record["file_path"])
                    confidence = float(np.clip(similarity, 0.0, 1.0))
                    warnings: list[str] = []
                    if record.get("risk_level") == "review_first":
                        warnings.append("review_first")
                    sensitive = _sensitive_evidence(record)
                    if sensitive:
                        warnings.append("sensitive_content")
                    if confidence < confidence_min or float(margin) < margin_min:
                        warnings.append("low_semantic_fit")
                        low_confidence_count += 1
                    link_name = source.name
                    if link_name.casefold() in used_names:
                        link_name = f"{source.stem}__{_short_hash(str(source))}{source.suffix}"
                    used_names.add(link_name.casefold())
                    relative_link = (Path(domain_folder) / topic_folder / link_name).as_posix()
                    file_info = {
                        "source": str(source),
                        "file_path": str(source),
                        "file_name": source.name,
                        "link_name": link_name,
                        "relative_link": relative_link,
                        "duplicate_key": source.name.casefold(),
                        "summary": record.get("summary") or None,
                        "similarity": round(float(similarity), 4),
                        "confidence": round(confidence, 4),
                        "margin": round(float(margin), 4),
                        "purpose_candidate": domain_group["label"],
                        "reasons": [
                            f"EmbeddingGemma 내용 주제 유사도: {topic['label']} {float(similarity):.3f}",
                            f"코퍼스에서 유도된 상위 영역: {domain_group['label']}",
                        ],
                        "warnings": warnings,
                    }
                    files.append(file_info)
                    domain_confidences.append(confidence)
                    preview_links.append(
                        {
                            "source": str(source),
                            "relative_link": relative_link,
                            "domain_id": domain_id,
                            "topic_id": topic_id,
                        }
                    )
                topic_confidence = float(np.mean([item["confidence"] for item in files]))
                compiled_topic = {
                    "id": topic_id,
                    "label": topic["label"],
                    "folder_name": topic_folder,
                    "ordinal": topic_ordinal,
                    "file_count": len(files),
                    "cohesion": topic["cohesion"],
                    "confidence": round(topic_confidence, 4),
                    "tags": topic["tags"],
                    "entities": topic["entities"],
                    "files": files,
                }
                compiled_topics.append(compiled_topic)
                legacy_clusters.append(
                    {
                        "id": "",
                        "label": topic["label"],
                        "domain": domain_id,
                        "domain_label": domain_group["label"],
                        "file_count": len(files),
                        "cohesion": topic["cohesion"],
                        "tags": topic["tags"],
                        "files": [
                            {
                                "file_path": item["file_path"],
                                "file_name": item["file_name"],
                                "summary": item["summary"],
                                "similarity": item["similarity"],
                            }
                            for item in files
                        ],
                    }
                )

            domains.append(
                {
                    "id": domain_id,
                    "key": domain_group["name_cache_key"],
                    "label": domain_group["label"],
                    "folder_name": domain_folder,
                    "ordinal": domain_ordinal,
                    "file_count": sum(topic["file_count"] for topic in compiled_topics),
                    "confidence": round(float(np.mean(domain_confidences)), 4),
                    "cohesion": domain_group["topic_cohesion"],
                    "topics": compiled_topics,
                }
            )

        for index, cluster in enumerate(legacy_clusters, start=1):
            cluster["id"] = f"cluster-{index:02d}"

        domain_distribution = {
            domain["label"]: {
                "count": domain["file_count"],
                "share": round(domain["file_count"] / len(normalized), 4),
            }
            for domain in domains
        }
        path_to_domain = {
            file_info["source"]: domain["label"]
            for domain in domains
            for topic in domain["topics"]
            for file_info in topic["files"]
        }
        root_counts: dict[str, Counter[str]] = {}
        for record in normalized:
            label = path_to_domain[record["file_path"]]
            root_counts.setdefault(_root_bucket(record["file_path"]), Counter())[label] += 1
        max_domain_share = max((domain["file_count"] for domain in domains), default=0) / len(normalized)
        generic_topic_count = sum(
            topic["label"].casefold() in GENERIC_TOPIC_LABELS for topic in topics
        )
        metrics = {
            "total_files": len(normalized),
            "hierarchy_strategy": "corpus-derived-topic-then-domain",
            "domain_distribution": domain_distribution,
            "purpose_distribution": domain_distribution,
            "root_distribution": {
                root: {
                    "count": sum(domain_counts.values()),
                    "domains": dict(domain_counts),
                }
                for root, domain_counts in sorted(root_counts.items())
            },
            "low_confidence_count": low_confidence_count,
            "unclassified_count": 0,
            "generic_topic_label_count": generic_topic_count,
            "naming_call_count": naming_call_count,
            "selected_domain_count": selected_domain_count,
            "domain_silhouette": domain_silhouette,
            "max_domain_share": round(max_domain_share, 4),
            "domain_collapse_gate_pass": max_domain_share <= 0.70 or len(normalized) < 10,
            "max_non_review_share": round(max_domain_share, 4),
            "purpose_collapse_gate_pass": max_domain_share <= 0.70 or len(normalized) < 10,
            "project_entity_forced_assignment_count": 0,
            "file_confidence_min": confidence_min,
            "file_margin_min": margin_min,
            "purpose_confidence_min": confidence_min,
            "purpose_margin_min": margin_min,
        }
        plan_seed = {
            "fingerprints": fingerprints,
            "hierarchy_version": HIERARCHY_VERSION,
            "representation_version": REPRESENTATION_VERSION,
            "routing_version": ROUTING_VERSION,
            "naming_schema_version": NAMING_SCHEMA_VERSION,
            "confidence_min": confidence_min,
            "margin_min": margin_min,
            "domains": domains,
            "preview_links": preview_links,
        }
        plan_id = _short_hash(json.dumps(plan_seed, ensure_ascii=False, sort_keys=True))
        folder_plan = {
            "plan_id": plan_id,
            "hierarchy_version": HIERARCHY_VERSION,
            "representation_version": REPRESENTATION_VERSION,
            "routing_version": ROUTING_VERSION,
            "naming_schema_version": NAMING_SCHEMA_VERSION,
            "domains": domains,
            "preview_links": preview_links,
            "corpus_metrics": metrics,
        }
        return folder_plan, legacy_clusters

    def build(
        self,
        records: list[dict[str, Any]],
        cluster_count: int | None = None,
        topic_count_per_purpose: dict[str, int] | None = None,
        purpose_confidence_min: float | None = None,
        purpose_margin_min: float | None = None,
        domain_count: int | None = None,
        include_legacy_clusters: bool = True,
    ) -> dict[str, Any]:
        """Update content representation and build a corpus-derived hierarchy preview.

        The purpose-named options remain accepted as compatibility aliases for
        older clients. They tune review warnings only and never select a fixed
        top-level taxonomy. ``topic_count_per_purpose`` is intentionally ignored.
        """
        if not self.encoder.is_available():
            self._set_state(
                "model_missing",
                model_available=False,
                error="EmbeddingGemma 모델이 로컬에 없습니다.",
            )
            raise EmbeddingModelUnavailable("EmbeddingGemma 모델이 로컬에 없습니다.")
        confidence_min = (
            DEFAULT_FILE_CONFIDENCE_MIN
            if purpose_confidence_min is None
            else float(purpose_confidence_min)
        )
        margin_min = DEFAULT_FILE_MARGIN_MIN if purpose_margin_min is None else float(purpose_margin_min)
        if not 0.0 <= confidence_min <= 1.0 or not 0.0 <= margin_min <= 1.0:
            raise ValueError("file confidence and margin thresholds must be between 0 and 1")
        if domain_count is not None and domain_count < 1:
            raise ValueError("domain_count must be positive")

        normalized: list[dict[str, Any]] = []
        for raw_record in records:
            record = _record_metadata(raw_record)
            path = Path(record["file_path"]).expanduser()
            if not path.is_file() or record.get("analysis_status") not in (None, "completed"):
                continue
            record["file_path"] = str(path.resolve())
            normalized.append(record)

        progress = {**self._empty_progress(), "total_files": len(normalized)}
        self._set_state(
            "indexing",
            model_available=True,
            progress=progress.copy(),
            error=None,
            folder_plan=None,
            hierarchy=[],
            preview_links=[],
            clusters=[],
            unclassified_count=0,
            low_confidence_count=0,
            corpus_metrics={},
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
            else:
                chunks = [_metadata_text(record)]
                try:
                    content = _extract_file_text(path)
                except Exception as exc:
                    logger.warning("Content extraction failed for %s: %s", path, exc)
                    content = ""
                chunks.extend(chunk_text(content, self.chunk_chars, self.chunk_overlap))
                for chunk in chunks:
                    if chunk.strip():
                        changed_chunks.append(chunk)
                        changed_owners.append(index)
                        changed_weights.append(max(1, len(chunk)))
            if index % 25 == 0:
                self._set_state("indexing", progress=progress.copy())

        progress["total_chunks"] = len(changed_chunks)
        self._set_state("indexing", progress=progress.copy())
        if changed_chunks:
            encoded_batches: list[np.ndarray] = []
            for start in range(0, len(changed_chunks), self.encode_batch_size):
                batch = changed_chunks[start : start + self.encode_batch_size]
                batch_vectors = np.asarray(self.encoder.encode(batch), dtype=np.float32)
                if len(batch_vectors) != len(batch):
                    raise RuntimeError("embedding model returned an unexpected vector count")
                encoded_batches.append(batch_vectors)
                progress["encoded_chunks"] += len(batch)
                owner_position = min(start + len(batch) - 1, len(changed_owners) - 1)
                progress["current_file"] = Path(normalized[changed_owners[owner_position]]["file_path"]).name
                self._set_state("indexing", progress=progress.copy())
            encoded = np.vstack(encoded_batches)
            for owner in sorted(set(changed_owners)):
                positions = [position for position, value in enumerate(changed_owners) if value == owner]
                document_vectors[owner] = combine_chunk_vectors(
                    encoded[positions], [changed_weights[position] for position in positions]
                )
                progress["processed_files"] += 1

        if any(vector is None for vector in document_vectors):
            raise RuntimeError("document vector construction was incomplete")
        matrix = _normalize_rows(np.asarray(document_vectors, dtype=np.float32))
        self._save_index(normalized, fingerprints, matrix)

        progress["current_file"] = None
        self._set_state("clustering", progress=progress.copy())
        topics, naming_call_count = self._build_topics(
            normalized,
            matrix,
            fingerprints,
            cluster_count=cluster_count,
        )
        domain_groups, selected_domain_count, domain_silhouette, domain_naming_calls = self._build_domains(
            normalized,
            topics,
            domain_count=domain_count,
        )
        folder_plan, legacy_clusters = self._compile_folder_plan(
            normalized,
            topics,
            domain_groups,
            fingerprints,
            confidence_min=confidence_min,
            margin_min=margin_min,
            naming_call_count=naming_call_count + domain_naming_calls,
            selected_domain_count=selected_domain_count,
            domain_silhouette=domain_silhouette,
        )
        generated_at = datetime.now().isoformat(timespec="seconds")
        metrics = folder_plan["corpus_metrics"]
        self._set_state(
            "ready",
            plan_id=folder_plan["plan_id"],
            hierarchy_version=HIERARCHY_VERSION,
            representation_version=REPRESENTATION_VERSION,
            progress=progress.copy(),
            folder_plan=folder_plan,
            hierarchy=folder_plan["domains"],
            preview_links=folder_plan["preview_links"],
            clusters=legacy_clusters if include_legacy_clusters else [],
            unclassified_count=metrics["unclassified_count"],
            low_confidence_count=metrics["low_confidence_count"],
            corpus_metrics=metrics,
            generated_at=generated_at,
            snapshot_path=None,
        )
        return self.status()

    def start_build(
        self,
        records: list[dict[str, Any]],
        cluster_count: int | None = None,
        topic_count_per_purpose: dict[str, int] | None = None,
        purpose_confidence_min: float | None = None,
        purpose_margin_min: float | None = None,
        domain_count: int | None = None,
        include_legacy_clusters: bool = True,
    ) -> bool:
        """Start one background build; return False when a job is already active."""
        with self._lock:
            if self._worker and self._worker.is_alive():
                return False

            def run() -> None:
                try:
                    self.build(
                        records,
                        cluster_count=cluster_count,
                        topic_count_per_purpose=topic_count_per_purpose,
                        purpose_confidence_min=purpose_confidence_min,
                        purpose_margin_min=purpose_margin_min,
                        domain_count=domain_count,
                        include_legacy_clusters=include_legacy_clusters,
                    )
                except EmbeddingModelUnavailable:
                    return
                except Exception as exc:
                    logger.exception("Semantic folder build failed")
                    self._set_state("error", error=str(exc))

            self._worker = threading.Thread(target=run, daemon=True, name="semantic-folder-index")
            self._worker.start()
            return True

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for the active background build; return False on timeout."""
        with self._lock:
            worker = self._worker
        if worker is None:
            return True
        worker.join(timeout=timeout)
        return not worker.is_alive()

    def materialize(self) -> dict[str, Any]:
        """Materialize the exact immutable preview plan as a symlink snapshot."""
        with self._lock:
            folder_plan = self._status.get("folder_plan")
            if self._status.get("state") != "ready" or not folder_plan:
                raise RuntimeError("먼저 임베딩 및 계층형 클러스터링을 완료하세요.")
            planned_links = folder_plan.get("preview_links") or []
            missing = [link["source"] for link in planned_links if not Path(link["source"]).is_file()]
            if missing:
                raise RuntimeError(f"원본 파일 {len(missing)}개가 사라져 스냅샷을 만들 수 없습니다.")
            self._set_state("materializing")
            try:
                self.output_root.mkdir(parents=True, exist_ok=True)
                timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                snapshot = self.output_root / f"snapshot-{timestamp}-{folder_plan['plan_id']}"
                suffix = 1
                while snapshot.exists():
                    snapshot = self.output_root / f"snapshot-{timestamp}-{folder_plan['plan_id']}-{suffix}"
                    suffix += 1
                snapshot.mkdir()

                for link in planned_links:
                    relative = Path(link["relative_link"])
                    if relative.is_absolute() or ".." in relative.parts:
                        raise RuntimeError(f"안전하지 않은 미리보기 경로입니다: {relative}")
                    link_path = snapshot / relative
                    link_path.parent.mkdir(parents=True, exist_ok=True)
                    link_path.symlink_to(Path(link["source"]).resolve())

                manifest = {
                    "plan_id": folder_plan["plan_id"],
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "file_count": len(planned_links),
                    "source_files_untouched": True,
                    "folder_plan": folder_plan,
                }
                manifest_path = snapshot / "_gemvis_manifest.json"
                manifest_path.write_text(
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

                domains = folder_plan["domains"]
                result = {
                    "status": "created",
                    "plan_id": folder_plan["plan_id"],
                    "snapshot_path": str(snapshot),
                    "current_path": str(current),
                    "manifest_path": str(manifest_path),
                    "file_count": len(planned_links),
                    "domain_count": len(domains),
                    "topic_count": sum(len(domain["topics"]) for domain in domains),
                    "cluster_count": sum(len(domain["topics"]) for domain in domains),
                }
                self._set_state("ready", snapshot_path=str(snapshot), materialized=result, error=None)
                return result
            except Exception as exc:
                self._set_state("error", error=str(exc))
                raise
