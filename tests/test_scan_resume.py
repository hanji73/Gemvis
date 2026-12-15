from pathlib import Path
import time
from unittest.mock import Mock

from gemvis.insight import GemInsight
from gemvis.knowledge_graph import KnowledgeGraph
from gemvis.watcher import FileWatcher


def test_resume_does_not_enumerate_or_repeat_completed_files(tmp_path, monkeypatch):
    root = tmp_path / "watched"
    root.mkdir()
    files = [root / f"{n}.txt" for n in range(3)]
    for path in files:
        path.write_text("content")
    graph = KnowledgeGraph(tmp_path / "graph.ttl", embeddings=Mock())
    first = FileWatcher(graph, watch_dirs=[root])
    seen = []

    def analyze(path):
        seen.append(path)
        if len(seen) == 1:
            first._ending.set()
        return GemInsight(file_path=str(path), analysis_status="completed", tags=["test"])

    monkeypatch.setattr("gemvis.watcher.generate_insight", analyze)
    monkeypatch.setattr("gemvis.watcher.GemvisHandler.flush_deferred_summaries", lambda self: None)
    first.scan_existing()
    assert len(seen) == 1
    assert first._checkpoint.is_file()
    loaded = KnowledgeGraph(graph.graph_path, embeddings=Mock())
    second = FileWatcher(loaded, watch_dirs=[root])
    monkeypatch.setattr("gemvis.watcher.supported_files", Mock(side_effect=AssertionError))
    second.restore_scan()
    second._scan_thread.join(timeout=5)
    assert sorted(seen) == files
    assert second.scan_progress.status == "done"
    assert second.scan_progress.processed == second.scan_progress.total == 3
    assert not second._checkpoint.exists()


def test_restore_keeps_pause_and_skips_outside_paths(tmp_path, monkeypatch):
    root = tmp_path / "docs"
    root.mkdir()
    inside = root / "ok.md"
    outside = tmp_path / "other.md"
    inside.touch()
    outside.touch()
    graph = KnowledgeGraph(tmp_path / "graph.ttl", embeddings=Mock())
    watcher = FileWatcher(graph, watch_dirs=[root])
    watcher.scan_progress.start(4, mode="documents")
    watcher.scan_progress.pause()
    watcher._save_queue("documents", [inside, outside], 4)
    generate = Mock()
    monkeypatch.setattr("gemvis.watcher.generate_insight", generate)
    restored = FileWatcher(graph, watch_dirs=[root])
    restored.restore_scan()
    for _ in range(100):
        if restored.scan_progress.status == "paused":
            break
        time.sleep(.01)
    restored.shutdown_scan()
    assert restored.scan_progress.status == "paused"
    assert restored.scan_progress.processed == 3
    generate.assert_not_called()


def test_inventory_reused_until_files_change(tmp_path, monkeypatch):
    root = tmp_path / "watch"
    root.mkdir()
    (root / "one.md").touch()
    (root / "node_modules").mkdir()
    (root / "node_modules/ignored.md").touch()
    watcher = FileWatcher(KnowledgeGraph(tmp_path / "graph.ttl", embeddings=Mock()), watch_dirs=[root])
    assert watcher.watched_count() == 1
    added = root / "two.md"
    added.touch()
    assert watcher.watched_count() == 1
    from watchdog.events import FileCreatedEvent
    watcher._handler.on_any_event(FileCreatedEvent(str(added)))
    assert watcher.watched_count() == 2
