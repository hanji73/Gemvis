import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { api } from './api';
import type { Agenda, AgendaSource } from './types';
import './agenda.css';

function safeLink(value: string | undefined, host: string) {
  try {
    const url = new URL(value || '');
    return url.protocol === 'https:' && url.hostname === host ? url.href : undefined;
  } catch {
    return undefined;
  }
}

export default function AgendaPanel() {
  const { t, i18n } = useTranslation();
  const isActive = useLocation().pathname === '/';
  const en = (i18n.resolvedLanguage || i18n.language).startsWith('en');
  const tr = (ko: string, english: string) => en ? english : ko;
  const [data, setData] = useState<Agenda>();
  const [failure, setFailure] = useState(false);
  const [refreshing, setRefreshing] = useState(true);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const current = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    if (current.current) return;
    const controller = new AbortController();
    current.current = controller;
    setRefreshing(true);
    try {
      setData(await api.agenda(controller.signal));
      setFailure(false);
    } catch {
      if (!controller.signal.aborted) setFailure(true);
    } finally {
      if (current.current === controller) {
        current.current = null;
        setRefreshing(false);
      }
    }
  }, []);
  useEffect(() => {
    if (!isActive) return;
    void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void refresh();
    }, 5 * 60_000);
    return () => {
      clearInterval(timer);
      const active = current.current;
      current.current = null;
      active?.abort();
    };
  }, [isActive, refresh]);

  const locale = en ? 'en-US' : 'ko-KR';
  const dateLabel = (iso: string) => {
    const allDay = iso.length === 10;
    const d = new Date(allDay ? iso + 'T00:00:00' : iso);
    if (Number.isNaN(d.valueOf())) return iso;
    return d.toLocaleString(locale, { month: 'numeric', day: 'numeric',
      ...(allDay ? {} : { hour: 'numeric', minute: '2-digit' }) });
  };
  const sourceNote = (status: AgendaSource<unknown>['status'], empty: string) =>
    status === 'unconfigured' ? tr('연동 설정 전이에요.', 'Not connected.')
      : status === 'error' ? tr('불러오지 못했어요. 연동 설정을 확인해 주세요.', 'Could not load. Check the integration settings.')
      : empty;

  const changeTask = async (change: () => Promise<unknown>, clear = false) => {
    if (saving) return;
    setSaving(true);
    setSaveError(false);
    try {
      await change();
      if (clear) setDraft('');
      const active = current.current;
      current.current = null;
      active?.abort();
      await refresh();
    } catch {
      setSaveError(true);
    } finally {
      setSaving(false);
    }
  };

  return <section className="agenda-panel" aria-label={tr('일정과 GitHub 작업', 'Agenda and GitHub work')}>
    <header className="agenda-head">
      <div><h2>{tr('오늘과 앞으로 7일', 'Today and the next 7 days')}</h2>
        <span>{data?.today ?? ''}</span></div>
      <div className="agenda-actions">
        <Link to="/calendar">{tr('캘린더 열기', 'Open calendar')}</Link>
        <button type="button" disabled={refreshing} onClick={() => void refresh()}>{tr('새로고침', 'Refresh')}</button>
      </div>
    </header>
    {failure && <p role="status">{tr('일정을 불러오지 못했어요.', 'Could not load the agenda.')}</p>}
    {!data && refreshing && <p role="status">{tr('불러오는 중…', 'Loading…')}</p>}
    {data && <div className="agenda-grid">
      <div><h3>{tr('Gemvis 할 일', 'Gemvis tasks')}</h3>
        <form className="agenda-form" onSubmit={event => {
          event.preventDefault();
          if (draft.trim()) void changeTask(() => api.tasks.add(draft.trim(), data.today), true);
        }}>
          <input aria-label={tr('오늘 할 일', 'New task for today')} placeholder={tr('오늘 할 일 추가', 'Add a task for today')}
            maxLength={160} value={draft} onChange={event => setDraft(event.target.value)} />
          <button disabled={saving || !draft.trim()}>{tr('추가', 'Add')}</button>
        </form>
        {saveError && <p role="status">{tr('할 일을 저장하지 못했어요.', 'Could not save the task.')}</p>}
        {data.tasks.length ? <ul>{data.tasks.slice(0, 6).map(task =>
          <li key={task.id}><small>{task.date < data.today ? tr('지난 할 일', 'Overdue') : task.date === data.today ? tr('오늘', 'Today') : dateLabel(task.date)}</small><label className="agenda-task"><input type="checkbox" checked={false} disabled={saving}
            onChange={() => void changeTask(() => api.tasks.update(task.id, { completed: true }))} />{task.text}</label></li>
        )}</ul> : <p>{tr('남은 할 일이 없어요.', 'No open tasks.')}</p>}
      </div>
      <div><h3>{tr('구글 캘린더', 'Google Calendar')}</h3>
        {data.calendar.items.length ? <ul>{data.calendar.items.slice(0, 6).map((event, index) => {
          const href = safeLink(event.url, 'calendar.google.com') || safeLink(event.url, 'www.google.com');
          const title = event.title || tr('제목 없는 일정', 'Untitled event');
          return <li key={index}><small>{dateLabel(event.start)}</small>{href ? <a href={href} target="_blank" rel="noreferrer">{title}</a> : <span>{title}</span>}</li>;
        })}</ul> : <p>{sourceNote(data.calendar.status, tr('예정된 일정이 없어요.', 'No upcoming events.'))}</p>}
      </div>
      <div><header className="agenda-github-head">
        <h3>GitHub</h3>
        <Link to="/settings">{t('githubSettings.title')}</Link>
      </header>
        {!!data.github.failed_repositories?.length && <p role="status">
          {t('githubSettings.repositoriesFailed', { repositories: data.github.failed_repositories.join(', ') })}
        </p>}
        {data.github.items.length ? <ul>{data.github.items.map(item => {
          const href = safeLink(item.url, 'github.com');
          return <li key={item.repo + '#' + item.number}>
            <small>{item.repo.split('/').at(-1)} #{item.number} · {item.kind === 'issue' ? tr('이슈', 'Issue') : item.state === 'draft' ? 'Draft PR' : 'PR'}</small>
            {href ? <a href={href} target="_blank" rel="noreferrer">{item.title}</a> : <span>{item.title}</span>}
          </li>;
        })}</ul> : !data.github.failed_repositories?.length && <p>{sourceNote(data.github.status, tr('열린 이슈·PR이 없어요.', 'No open issues or PRs.'))}</p>}
      </div>
    </div>}
  </section>;
}
