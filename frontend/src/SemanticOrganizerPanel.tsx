import { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from './api';
import type {
  SemanticFolderCluster,
  SemanticFolderDomain,
  SemanticFolderPlanFile,
  SemanticFolderState,
  SemanticFolderStatus,
  SemanticFolderTopic,
  SemanticMaterializeResult,
} from './types';

const ACTIVE_STATES = new Set<SemanticFolderState>(['indexing', 'clustering', 'materializing']);

const STATE_META: Record<SemanticFolderState, { icon: string; key: string }> = {
  model_missing: { icon: '△', key: 'dashboard.semanticStateModelMissing' },
  idle: { icon: '○', key: 'dashboard.semanticStateIdle' },
  indexing: { icon: '◌', key: 'dashboard.semanticStateIndexing' },
  clustering: { icon: '✦', key: 'dashboard.semanticStateClustering' },
  materializing: { icon: '↗', key: 'dashboard.semanticStateMaterializing' },
  ready: { icon: '●', key: 'dashboard.semanticStateReady' },
  error: { icon: '!', key: 'dashboard.semanticStateError' },
};

const REVIEW_DOMAIN_TOKENS = ['review', 'unclassified', 'ambiguous', 'low-confidence', '검토', '미분류'];

function progressPercent(status: SemanticFolderStatus | null): number {
  if (!status) return 0;
  if (status.state === 'ready' || status.state === 'clustering' || status.state === 'materializing') return 100;
  const { encoded_chunks: encoded, total_chunks: chunks, processed_files: processed, total_files: total } = status.progress;
  if (chunks > 0) return Math.min(100, Math.round((encoded / chunks) * 100));
  if (total > 0) return Math.min(100, Math.round((processed / total) * 100));
  return 0;
}

function hierarchyDomains(status: SemanticFolderStatus | null): SemanticFolderDomain[] {
  return status?.folder_plan?.domains ?? status?.hierarchy ?? [];
}

function legacyClusters(status: SemanticFolderStatus | null): SemanticFolderCluster[] {
  return status?.clusters ?? status?.folder_plan?.legacy_clusters ?? [];
}

function formatPercent(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${Math.round(value * 100)}%`;
}

function domainNeedsReview(domain: SemanticFolderDomain): boolean {
  const haystack = `${domain.id} ${domain.label} ${domain.folder_name}`.toLocaleLowerCase();
  return REVIEW_DOMAIN_TOKENS.some((token) => haystack.includes(token));
}

function countHierarchyFiles(domains: SemanticFolderDomain[]): number {
  return domains.reduce((sum, domain) => {
    const topicFileCount = domain.topics.reduce((topicSum, topic) => topicSum + (topic.file_count || topic.files.length), 0);
    return sum + (domain.file_count || topicFileCount);
  }, 0);
}

function countReviewFiles(status: SemanticFolderStatus | null, domains: SemanticFolderDomain[]): number {
  if (typeof status?.low_confidence_count === 'number') return status.low_confidence_count;
  if (typeof status?.unclassified_count === 'number' && status.unclassified_count > 0) return status.unclassified_count;
  return domains
    .filter(domainNeedsReview)
    .reduce((sum, domain) => sum + (domain.file_count || domain.topics.reduce((topicSum, topic) => topicSum + topic.files.length, 0)), 0);
}

function fileKey(file: SemanticFolderPlanFile): string {
  return `${file.relative_link || file.link_name || file.file_name}:${file.source}`;
}

export default function SemanticOrganizerPanel() {
  const { t } = useTranslation();
  const [status, setStatus] = useState<SemanticFolderStatus | null>(null);
  const [selectedDomainId, setSelectedDomainId] = useState<string | null>(null);
  const [selectedTopicId, setSelectedTopicId] = useState<string | null>(null);
  const [selectedClusterId, setSelectedClusterId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [action, setAction] = useState<'index' | 'materialize' | 'open' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [created, setCreated] = useState<SemanticMaterializeResult | null>(null);

  const refresh = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      const next = await api.semanticFolders.status();
      setStatus(next);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (!quiet) setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    if (!status || !ACTIVE_STATES.has(status.state)) return;
    const timer = window.setInterval(() => { void refresh(true); }, 1000);
    return () => window.clearInterval(timer);
  }, [refresh, status]);

  const domains = useMemo(() => hierarchyDomains(status), [status]);
  const clusters = useMemo(() => legacyClusters(status), [status]);
  const hasHierarchy = domains.length > 0;
  const domainCount = domains.length;
  const topicCount = useMemo(
    () => domains.reduce((sum, domain) => sum + domain.topics.length, 0),
    [domains],
  );
  const hierarchyFileCount = useMemo(() => countHierarchyFiles(domains), [domains]);
  const clusterFileCount = useMemo(
    () => clusters.reduce((sum, cluster) => sum + cluster.file_count, 0),
    [clusters],
  );
  const previewFileCount = hasHierarchy ? hierarchyFileCount : clusterFileCount;
  const reviewNeededCount = useMemo(() => countReviewFiles(status, domains), [status, domains]);

  useEffect(() => {
    if (domains.length === 0) {
      setSelectedDomainId(null);
      setSelectedTopicId(null);
      return;
    }
    if (!selectedDomainId || !domains.some((domain) => domain.id === selectedDomainId)) {
      setSelectedDomainId(domains[0].id);
    }
  }, [domains, selectedDomainId]);

  useEffect(() => {
    const selectedDomain = domains.find((domain) => domain.id === selectedDomainId) ?? domains[0] ?? null;
    const topics = selectedDomain?.topics ?? [];
    if (topics.length === 0) {
      setSelectedTopicId(null);
      return;
    }
    if (!selectedTopicId || !topics.some((topic) => topic.id === selectedTopicId)) {
      setSelectedTopicId(topics[0].id);
    }
  }, [domains, selectedDomainId, selectedTopicId]);

  useEffect(() => {
    if (hasHierarchy || clusters.length === 0) {
      setSelectedClusterId(null);
    } else if (!selectedClusterId || !clusters.some((cluster) => cluster.id === selectedClusterId)) {
      setSelectedClusterId(clusters[0].id);
    }
  }, [clusters, hasHierarchy, selectedClusterId]);

  useEffect(() => {
    if (!confirmOpen) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setConfirmOpen(false);
    };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [confirmOpen]);

  const selectedDomain = useMemo<SemanticFolderDomain | null>(() => {
    return domains.find((domain) => domain.id === selectedDomainId) ?? domains[0] ?? null;
  }, [domains, selectedDomainId]);

  const selectedTopic = useMemo<SemanticFolderTopic | null>(() => {
    const topics = selectedDomain?.topics ?? [];
    return topics.find((topic) => topic.id === selectedTopicId) ?? topics[0] ?? null;
  }, [selectedDomain, selectedTopicId]);

  const selectedCluster = useMemo<SemanticFolderCluster | null>(() => {
    return clusters.find((cluster) => cluster.id === selectedClusterId) ?? clusters[0] ?? null;
  }, [clusters, selectedClusterId]);

  const startIndex = async () => {
    setAction('index');
    setCreated(null);
    setError(null);
    try {
      const accepted = await api.semanticFolders.startIndex();
      setStatus(accepted);
      window.setTimeout(() => { void refresh(true); }, 250);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAction(null);
    }
  };

  const materialize = async () => {
    setConfirmOpen(false);
    setAction('materialize');
    setError(null);
    try {
      const result = await api.semanticFolders.materialize();
      setCreated(result);
      await refresh(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAction(null);
    }
  };

  const openOutput = async () => {
    const path = created?.snapshot_path || status?.snapshot_path || status?.output_root;
    if (!path) return;
    setAction('open');
    try {
      await api.openFolder(path);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAction(null);
    }
  };

  const state = status?.state ?? 'idle';
  const stateMeta = STATE_META[state];
  const active = ACTIVE_STATES.has(state);
  const percent = progressPercent(status);
  const indexedFiles = status?.progress.processed_files ?? 0;
  const totalFiles = status?.progress.total_files ?? 0;
  const hasPreview = previewFileCount > 0;

  return (
    <section className="bento bento-col-12 semantic-organizer" data-testid="semantic-organizer">
      <header className="semantic-organizer-head">
        <div className="semantic-organizer-title-block">
          <div className="semantic-orbit" aria-hidden="true"><span /><span /><span /></div>
          <div>
            <div className="bento-label semantic-organizer-title">
              <span className="semantic-kicker">EMBEDDINGGEMMA</span>
              {t('dashboard.semanticTitle')}
            </div>
            <p>{t('dashboard.semanticSubtitle')}</p>
          </div>
        </div>

        <div className="semantic-organizer-controls">
          <span className={`semantic-state semantic-state-${state}${active ? ' active' : ''}`}>
            <span aria-hidden="true">{stateMeta.icon}</span>
            {t(stateMeta.key)}
          </span>
          <button
            type="button"
            className="btn btn-primary"
            disabled={loading || active || action !== null || state === 'model_missing'}
            onClick={() => { void startIndex(); }}
          >
            {action === 'index' ? t('dashboard.semanticStarting') : hasPreview ? t('dashboard.semanticReindex') : t('dashboard.semanticStart')}
          </button>
          <button
            type="button"
            className="btn"
            disabled={state !== 'ready' || !hasPreview || action !== null}
            onClick={() => setConfirmOpen(true)}
          >
            {t('dashboard.semanticCreateLinks')}
          </button>
        </div>
      </header>

      {(active || state === 'ready') && status && (
        <div className="semantic-progress-zone" aria-live="polite">
          <div className="semantic-progress-copy">
            <span>{active ? t('dashboard.semanticProgress') : t('dashboard.semanticIndexed')}</span>
            <strong>{indexedFiles.toLocaleString()} / {totalFiles.toLocaleString()}</strong>
            {status.progress.cached_files > 0 && (
              <span>{t('dashboard.semanticCached', { count: status.progress.cached_files })}</span>
            )}
            {status.progress.current_file && <code>{status.progress.current_file}</code>}
          </div>
          <div className="semantic-progress-track" aria-label={`${percent}%`}>
            <div className="semantic-progress-fill" style={{ width: `${percent}%` }} />
          </div>
        </div>
      )}

      {state === 'model_missing' && (
        <div className="semantic-model-missing">
          <div>
            <strong>{t('dashboard.semanticModelMissing')}</strong>
            <p>{t('dashboard.semanticModelHint')}</p>
          </div>
          <code>venv/bin/python scripts/download_models.py embeddinggemma-300m</code>
        </div>
      )}

      {(error || status?.error) && state !== 'model_missing' && (
        <div className="semantic-error" role="alert">
          <span aria-hidden="true">!</span>
          <span>{error || status?.error}</span>
          <button type="button" className="btn btn-ghost" onClick={() => { void refresh(); }}>
            {t('common.refresh')}
          </button>
        </div>
      )}

      {hasHierarchy ? (
        <>
          <div className="semantic-metrics" aria-label={t('dashboard.semanticPlanMetrics')}>
            <span><strong>{domainCount.toLocaleString()}</strong>{t('dashboard.semanticDomains')}</span>
            <span><strong>{topicCount.toLocaleString()}</strong>{t('dashboard.semanticTopics')}</span>
            <span><strong>{hierarchyFileCount.toLocaleString()}</strong>{t('dashboard.semanticFiles')}</span>
            <span className={reviewNeededCount > 0 ? 'attention' : ''}><strong>{reviewNeededCount.toLocaleString()}</strong>{t('dashboard.semanticReviewNeeded')}</span>
          </div>
          <div className="semantic-workspace semantic-workspace-hierarchy">
            <div className="semantic-cluster-rail semantic-domain-rail" role="list" aria-label={t('dashboard.semanticDomains')}>
              {domains.map((domain, index) => (
                <button
                  key={domain.id}
                  type="button"
                  role="listitem"
                  aria-pressed={selectedDomain?.id === domain.id}
                  className={`semantic-cluster semantic-domain${selectedDomain?.id === domain.id ? ' selected' : ''}${domainNeedsReview(domain) ? ' review' : ''}`}
                  onClick={() => setSelectedDomainId(domain.id)}
                >
                  <span className="semantic-cluster-index">{String(domain.ordinal || index + 1).padStart(2, '0')}</span>
                  <span className="semantic-cluster-main">
                    <strong>{domain.label}</strong>
                    <span>{domain.topics.length.toLocaleString()} {t('dashboard.semanticTopics')} · {formatPercent(domain.confidence)}</span>
                  </span>
                  <span className="semantic-cluster-count">{domain.file_count}</span>
                </button>
              ))}
            </div>

            <div className="semantic-cluster-rail semantic-topic-rail" role="list" aria-label={t('dashboard.semanticTopics')}>
              {selectedDomain?.topics.map((topic, index) => (
                <button
                  key={topic.id}
                  type="button"
                  role="listitem"
                  aria-pressed={selectedTopic?.id === topic.id}
                  className={`semantic-cluster semantic-topic${selectedTopic?.id === topic.id ? ' selected' : ''}`}
                  onClick={() => setSelectedTopicId(topic.id)}
                >
                  <span className="semantic-cluster-index">{String(topic.ordinal || index + 1).padStart(2, '0')}</span>
                  <span className="semantic-cluster-main">
                    <strong>{topic.label}</strong>
                    <span>{t('dashboard.semanticCohesion')} {formatPercent(topic.cohesion)} · {t('dashboard.semanticConfidence')} {formatPercent(topic.confidence)}</span>
                  </span>
                  <span className="semantic-cluster-count">{topic.file_count}</span>
                </button>
              ))}
            </div>

            {selectedDomain && selectedTopic && (
              <div className="semantic-preview">
                <div className="semantic-preview-head">
                  <div>
                    <span>{selectedDomain.label}</span>
                    <strong>{selectedTopic.label}</strong>
                  </div>
                  <div className="semantic-cohesion">
                    <span>{t('dashboard.semanticConfidence')}</span>
                    <strong>{formatPercent(selectedTopic.confidence)}</strong>
                  </div>
                </div>
                <div className="semantic-file-preview semantic-hierarchy-files">
                  {selectedTopic.files.slice(0, 8).map((file) => {
                    const reasons = file.reasons ?? [];
                    const warnings = file.warnings ?? [];
                    return (
                    <div className={`semantic-file-row semantic-hierarchy-file${warnings.length ? ' has-warning' : ''}`} key={fileKey(file)}>
                      <span className="semantic-file-glyph" aria-hidden="true">↳</span>
                      <div>
                        <strong title={file.relative_link}>{file.relative_link}</strong>
                        <span title={file.source}>{file.source}</span>
                        {(reasons.length > 0 || warnings.length > 0) && (
                          <span className="semantic-evidence">
                            {reasons.slice(0, 2).map((reason) => <em key={`reason-${reason}`}>{reason}</em>)}
                            {warnings.slice(0, 2).map((warning) => <em className="warning" key={`warning-${warning}`}>{warning}</em>)}
                          </span>
                        )}
                      </div>
                      <span>{formatPercent(file.confidence ?? file.similarity)}</span>
                    </div>
                    );
                  })}
                </div>
                {selectedTopic.file_count > 8 && (
                  <div className="semantic-preview-more">
                    {t('dashboard.semanticMoreFiles', { count: selectedTopic.file_count - 8 })}
                  </div>
                )}
                <p className="semantic-path-note">{t('dashboard.semanticExactPathNote')}</p>
              </div>
            )}
          </div>
        </>
      ) : clusters.length ? (
        <div className="semantic-workspace">
          <div className="semantic-legacy-banner">
            {t('dashboard.semanticLegacyFallback')}
          </div>
          <div className="semantic-cluster-rail" role="list" aria-label={t('dashboard.semanticClusters')}>
            {clusters.map((cluster, index) => (
              <button
                key={cluster.id}
                type="button"
                role="listitem"
                aria-pressed={selectedCluster?.id === cluster.id}
                className={`semantic-cluster${selectedCluster?.id === cluster.id ? ' selected' : ''}`}
                onClick={() => setSelectedClusterId(cluster.id)}
              >
                <span className="semantic-cluster-index">{String(index + 1).padStart(2, '0')}</span>
                <span className="semantic-cluster-main">
                  <strong>{cluster.label}</strong>
                  <span>{cluster.tags.slice(0, 3).join(' · ') || t('dashboard.semanticNoTags')}</span>
                </span>
                <span className="semantic-cluster-count">{cluster.file_count}</span>
              </button>
            ))}
          </div>

          {selectedCluster && (
            <div className="semantic-preview">
              <div className="semantic-preview-head">
                <div>
                  <span>{t('dashboard.semanticPreview')}</span>
                  <strong>{selectedCluster.label}</strong>
                </div>
                <div className="semantic-cohesion">
                  <span>{t('dashboard.semanticCohesion')}</span>
                  <strong>{Math.round(selectedCluster.cohesion * 100)}%</strong>
                </div>
              </div>
              <div className="semantic-file-preview">
                {selectedCluster.files.slice(0, 6).map((file) => (
                  <div className="semantic-file-row" key={file.file_path}>
                    <span className="semantic-file-glyph" aria-hidden="true">↳</span>
                    <div>
                      <strong title={file.file_name}>{file.file_name}</strong>
                      <span title={file.summary || file.file_path}>{file.summary || file.file_path}</span>
                    </div>
                    <span>{Math.round(file.similarity * 100)}%</span>
                  </div>
                ))}
              </div>
              {selectedCluster.file_count > 6 && (
                <div className="semantic-preview-more">
                  {t('dashboard.semanticMoreFiles', { count: selectedCluster.file_count - 6 })}
                </div>
              )}
            </div>
          )}
        </div>
      ) : state === 'idle' && !loading ? (
        <div className="semantic-empty">
          <span aria-hidden="true">⌁</span>
          <div>
            <strong>{t('dashboard.semanticEmptyTitle')}</strong>
            <p>{t('dashboard.semanticEmptyBody')}</p>
          </div>
        </div>
      ) : null}

      {(created || status?.snapshot_path) && (
        <div className="semantic-output">
          <span aria-hidden="true">✓</span>
          <div>
            <strong>{t('dashboard.semanticCreated')}</strong>
            <code>{created?.snapshot_path || status?.snapshot_path}</code>
          </div>
          <button type="button" className="btn btn-ghost" disabled={action !== null} onClick={() => { void openOutput(); }}>
            {t('dashboard.semanticOpenFolder')}
          </button>
        </div>
      )}

      {confirmOpen && status && (
        <div className="modal-overlay" role="presentation" onClick={() => setConfirmOpen(false)}>
          <div className="modal semantic-confirm-modal" role="dialog" aria-modal="true" aria-labelledby="semantic-confirm-title" onClick={(event) => event.stopPropagation()}>
            <div className="semantic-confirm-icon" aria-hidden="true">↗</div>
            <h3 id="semantic-confirm-title">{t('dashboard.semanticConfirmTitle')}</h3>
            <p>{hasHierarchy
              ? t('dashboard.semanticConfirmHierarchyCount', {
                domains: domainCount,
                topics: topicCount,
                files: hierarchyFileCount,
              })
              : t('dashboard.semanticConfirmCount', {
                clusters: clusters.length,
                files: clusterFileCount,
              })}</p>
            <p><code>{status.output_root}</code></p>
            {hasHierarchy && <p className="modal-desc">{t('dashboard.semanticConfirmExactPaths')}</p>}
            <p className="modal-desc">{t('dashboard.semanticConfirmSafety')}</p>
            <div className="modal-actions">
              <button type="button" className="btn btn-ghost" onClick={() => setConfirmOpen(false)}>{t('common.cancel')}</button>
              <button type="button" className="btn btn-primary" onClick={() => { void materialize(); }}>{t('dashboard.semanticConfirmCreate')}</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
