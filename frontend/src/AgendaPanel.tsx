import { Fragment } from 'react';
import TaskGroupHeading from './TaskGroupHeading';
import { taskGroups, taskTitle } from './taskGroups';
import EditableTask from './EditableTask';
import { QuickMemo } from './LocalTools';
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
  const [taskStatus, setTaskStatus] = useState<'saved' | 'error' | null>(null);
  const current = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    if (current.current) return;
    const controller = new AbortController();
    current.current = controller;
    setRefreshing(true);
    try {
      const agenda = await api.agenda(controller.signal);
      if (controller.signal.aborted) return;
      setData(agenda);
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

  const changeTask = async (change: () => ReturnType<typeof api.tasks.add>, clear = false) => {
    if (saving) return;
    setSaving(true);
    setTaskStatus(null);
    try {
      const task = await change();
      if (clear) setDraft('');
      const active = current.current;
      current.current = null;
      active?.abort();
      setData(previous => {
        if (!previous) return previous;
        const remaining = previous.tasks.filter(row => row.id !== task.id);
        return { ...previous, tasks: task.completed ? remaining : [task, ...remaining] };
      });
      setTaskStatus('saved');
      await refresh();
    } catch {
      setTaskStatus('error');
    } finally {
      setSaving(false);
    }
  };

  const repositories = new Map<string, Agenda['github']['items']>();
  for (const item of data?.github.items ?? []) {
    const group = repositories.get(item.repo) ?? [];
    group.push(item);
    repositories.set(item.repo, group);
  }

  return <section className="agenda-panel" aria-label={tr('일정과 GitHub 작업', 'Agenda and GitHub work')}>
    <header className="agenda-head">
      <div><h2>{tr('오늘과 앞으로 7일', 'Today and the next 7 days')}</h2>
        <span>{data?.today ?? ''}</span></div>
      <div className="agenda-actions">
        <Link to="/calendar">{tr('캘린더 열기', 'Open calendar')}</Link>
        <button type="button" className="btn" disabled={refreshing} onClick={() => void refresh()}>{tr('새로고침', 'Refresh')}</button>
      </div>
    </header>
    {failure && <p role="status">{tr('일정을 불러오지 못했어요.', 'Could not load the agenda.')}</p>}
    {!data && refreshing && <p role="status">{tr('불러오는 중…', 'Loading…')}</p>}
    {data && <div className="agenda-grid">
      <div className="agenda-tasks"><h3>{tr('내 할 일', 'My tasks')}</h3>
        <form className="agenda-form" onSubmit={event => {
          event.preventDefault();
          if (draft.trim()) void changeTask(() => api.tasks.add(draft.trim(), data.today), true);
        }}>
          <input aria-label={tr('오늘 할 일', 'New task for today')} placeholder={tr('오늘 할 일 추가', 'Add a task for today')}
            maxLength={160} value={draft} readOnly={saving} onChange={event => setDraft(event.target.value)} />
          <button className="btn btn-primary" disabled={saving || !draft.trim()}>{tr('기록', 'Add')}</button>
        </form>
        {taskStatus && <p role="status" className={`agenda-task-status ${taskStatus}`}>
          {taskStatus === 'saved' ? tr('할 일을 저장했어요.', 'Task saved.') : tr('할 일을 저장하지 못했어요.', 'Could not save the task.')}
        </p>}
        {data.tasks.length ? <ul>{taskGroups(data.tasks).map(({ repo, rows }) =>
          <Fragment key={repo ?? 'all'}>
            {repo !== null && <TaskGroupHeading repo={repo} count={rows.length} />}
            {rows.map(task =>
                <li key={task.id}><small>{task.date < data.today ? tr('지난 할 일', 'Overdue') : task.date === data.today ? tr('오늘', 'Today') : dateLabel(task.date)}</small>
                  <EditableTask task={task} suggestions={data.github.suggestions?.[task.id]} disabled={saving} onSaved={updated => {
                    setData(prev => prev && ({ ...prev, tasks: prev.tasks.map(row => row.id === updated.id ? updated : row) }));
                    setTaskStatus('saved');
                    void refresh();
                  }}>
                    <label className="agenda-task">
                      <input type="checkbox" checked={false} disabled={saving}
                        onChange={() => void changeTask(() => api.tasks.update(task.id, { completed: true }))} />
                      {taskTitle(task)}
                    </label>
                  </EditableTask>
                </li>
            )}
          </Fragment>
        )}</ul> : <p>{tr('남은 할 일이 없어요.', 'No open tasks.')}</p>}
      </div>
      <QuickMemo />
      <div className="agenda-calendar"><h3>{tr('구글 캘린더', 'Google Calendar')}</h3>
        {data.calendar.items.length ? <ul>{data.calendar.items.slice(0, 6).map((event, index) => {
          const href = safeLink(event.url, 'calendar.google.com') || safeLink(event.url, 'www.google.com');
          const title = event.title || tr('제목 없는 일정', 'Untitled event');
          return <li key={index}><small>{dateLabel(event.start)}</small>{href ? <a href={href} target="_blank" rel="noreferrer">{title}</a> : <span>{title}</span>}</li>;
        })}</ul> : <p>{sourceNote(data.calendar.status, tr('예정된 일정이 없어요.', 'No upcoming events.'))}</p>}
      </div>
      <div className="agenda-github"><header className="agenda-github-head">
        <h3>{tr('GitHub 작업', 'GitHub work')}</h3>
        <Link to="/settings">{t('githubSettings.title')}</Link>
      </header>
        {!!data.github.failed_repositories?.length && <p role="status">
          {t('githubSettings.repositoriesFailed', { repositories: data.github.failed_repositories.join(', ') })}
        </p>}
        {repositories.size > 0 ? <div className="agenda-repositories">
          {[...repositories].sort(([a], [b]) => a.localeCompare(b)).map(([repo, items]) => (
            <section key={repo} className="agenda-repository">
              <h4 title={repo}>{repo.split('/').at(-1)} · {items.length}{tr('건', '')}</h4>
              <ul>{items.map(item => {
                const href = safeLink(item.url, 'github.com');
                const reference = `${repo}#${item.number} `;
                const recorded = data.tasks.some(task =>
                  item.kind === 'pr' || task.github_issue == null
                    ? task.text.startsWith(reference)
                    : task.github_issue.toLowerCase() === reference.trim().toLowerCase());
                const label = item.kind === 'issue' ? tr('배정된 이슈', 'Assigned issue')
                  : item.state === 'draft' ? tr('초안 PR', 'Draft PR') : tr('내 PR', 'My PR');
                return <li key={item.number}>
                  <div className="agenda-github-item">
                    <div className="agenda-github-meta">
                      <span className={`agenda-github-kind ${item.kind}`}>{label}</span>
                      <small>#{item.number}</small>
                    </div>
                    {href ? <a href={href} target="_blank" rel="noreferrer">{item.title}</a> : <span>{item.title}</span>}
                  </div>
                  <button type="button" className="btn agenda-record" disabled={saving || recorded}
                    aria-label={`${tr('할 일로 기록', 'Add to my tasks')} · ${item.title}`}
                    onClick={() => void changeTask(() => api.tasks.add(item.kind === 'issue' ? item.title : reference + item.title, data.today, item.kind === 'issue' ? reference.trim() : undefined))}>
                    {recorded ? tr('기록됨', 'Added') : tr('할 일로 기록', 'Add to tasks')}
                  </button>
                </li>;
              })}</ul>
            </section>
          ))}
        </div> : !data.github.failed_repositories?.length && <p>{sourceNote(data.github.status, tr('열린 이슈·PR이 없어요.', 'No open issues or PRs.'))}</p>}
      </div>
    </div>}
  </section>;
}
