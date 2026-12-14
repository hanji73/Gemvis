import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from './api';
import type { GitHubRepository } from './types';

export default function GitHubSettings() {
  const { t } = useTranslation();
  const [repositories, setRepositories] = useState<GitHubRepository[]>();
  const [repository, setRepository] = useState('');
  const [editing, setEditing] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const tokenInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.githubSettings(controller.signal)
      .then(({ repositories }) => setRepositories(repositories))
      .catch(() => {
        if (!controller.signal.aborted) setStatus('loadFailed');
      });
    return () => controller.abort();
  }, []);

  const change = async (repo: string, token?: string) => {
    setBusy(true);
    setStatus('');
    try {
      const result = token === undefined
        ? await api.removeGitHubRepository(repo)
        : await api.saveGitHubRepository(repo, token);
      setRepositories(result.repositories);
      setRepository('');
      setEditing('');
      setStatus(token === undefined ? 'removed' : 'saved');
    } catch (error) {
      const unavailable = error instanceof Error && error.message.startsWith('400 ');
      setStatus(unavailable ? 'accessFailed' : 'saveFailed');
    } finally {
      setBusy(false);
    }
  };

  const save = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const input = tokenInput.current;
    if (!input) return;
    const token = input.value.trim();
    const repo = repository.trim().toLowerCase();
    if (!/^[a-z0-9_.-]+\/[a-z0-9_.-]+$/.test(repo) || repo.split('/').some(part => part === '.' || part === '..')
      || !/^[A-Za-z0-9_]{1,512}$/.test(token)) {
      setStatus('invalidInput');
      return;
    }
    input.value = '';
    void change(repo, token);
  };

  return <>
    <p className="settings-help">{t('githubSettings.description')}</p>
    <details className="github-settings-help">
      <summary>{t('githubSettings.helpTitle')}</summary>
      <ol>
        <li>
          {t('githubSettings.helpToken')}{' '}
          <a href="https://github.com/settings/personal-access-tokens/new?name=Gemvis&issues=read&pull_requests=read"
            target="_blank" rel="noreferrer">{t('githubSettings.helpTokenLink')}</a>
        </li>
        <li>{t('githubSettings.helpPermissions')}</li>
        <li>{t('githubSettings.helpConnect')}</li>
      </ol>
    </details>
    {repositories?.length ? <ul className="github-settings-repositories">
      {repositories.map(({ repository: repo, source }) => <li key={repo}>
        <div>
          <strong>{repo}</strong>
          {source === 'env' && <small>{t('githubSettings.env')}</small>}
        </div>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => {
          setRepository(repo);
          setEditing(repo);
          setStatus('');
          if (tokenInput.current) {
            tokenInput.current.value = '';
            tokenInput.current.focus();
          }
        }}>{t('githubSettings.replace')}</button>
        {source === 'settings' && <button type="button" className="btn btn-ghost" disabled={busy}
          onClick={() => void change(repo)}>{t('githubSettings.remove')}</button>}
      </li>)}
    </ul> : null}
    <form className="github-settings-form" onSubmit={save} autoComplete="off">
      <label>{t('githubSettings.repository')}
        <input value={repository} onChange={event => setRepository(event.target.value)}
          disabled={busy} readOnly={Boolean(editing)} placeholder="owner/repository" maxLength={220} required />
      </label>
      <label>{t('githubSettings.token')}
        <input ref={tokenInput} type="password" autoComplete="new-password" spellCheck={false}
          disabled={busy} maxLength={512} required />
      </label>
      <button type="submit" className="btn btn-primary" disabled={busy || !repositories}>
        {t(busy ? 'githubSettings.saving' : editing ? 'githubSettings.replace' : 'githubSettings.connect')}
      </button>
      {editing && <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => {
        setEditing('');
        setRepository('');
        if (tokenInput.current) tokenInput.current.value = '';
      }}>{t('githubSettings.cancel')}</button>}
    </form>
    {status && <p role="status" className="settings-help">{t('githubSettings.' + status)}</p>}
  </>;
}
