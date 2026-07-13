/**
 * Compile-time contract for the Dashboard semantic organizer.
 *
 * This file intentionally has no runtime side effects. `tsc -b` verifies that
 * the frontend API surface and response types stay aligned with the backend.
 */
import { api } from './api';
import type { SemanticFolderStatus, SemanticMaterializeResult } from './types';

export async function verifySemanticFolderContract(): Promise<void> {
  const status: SemanticFolderStatus = await api.semanticFolders.status();
  const accepted: SemanticFolderStatus = await api.semanticFolders.startIndex();
  const created: SemanticMaterializeResult = await api.semanticFolders.materialize();

  void status.folder_plan?.domains[0]?.topics[0]?.files[0]?.relative_link;
  void status.hierarchy?.[0]?.topics[0]?.files[0]?.confidence;
  void status.preview_links?.[0]?.relative_link;
  void status.clusters?.[0]?.files[0]?.similarity;
  void accepted.progress.encoded_chunks;
  void created.domain_count;
  void created.topic_count;
  void created.manifest_path;
  void created.snapshot_path;
}
