import { taskTitle } from './taskGroups';
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from './api';
import type { Task, IssueMatch } from './types';

interface Props {
  task: Pick<Task, 'id' | 'text' | 'memo' | 'github_issue'>;
  suggestions?: IssueMatch[];
  disabled: boolean;
  onSaved: (updated: Task) => void;
  children: ReactNode;
}

function issueUrl(ref: string) {
  const [repo, number] = ref.split('#');
  return `https://github.com/${repo}/issues/${number}`;
}

export default function EditableTask({ task, suggestions, disabled, onSaved, children }: Props) {
  const { t } = useTranslation();
  const [field, setField] = useState<'text' | 'memo' | null>(null);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const busy = disabled || saving;
  const invalid = field === 'text' && !draft.trim();

  function edit(key: 'text' | 'memo') {
    setField(key);
    setDraft(key === 'text' ? taskTitle(task) : task.memo ?? '');
    setFailed(false);
  }

  async function update(patch: { text?: string; memo?: string; github_issue?: string }, source?: string) {
    if (busy) return;
    setSaving(true);
    setFailed(false);
    try {
      onSaved(source && patch.github_issue
        ? await api.tasks.merge(task.id, source, patch.github_issue)
        : await api.tasks.update(task.id, patch));
      setField(null);
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }

  function cancel() {
    setField(null);
    setFailed(false);
  }

  return <>
    {field !== 'text' && <div className="editable-task">
      {children}
      {!field && <>
        <button type="button" className="task-edit" disabled={busy}
          aria-label={t('local.editTask', { text: taskTitle(task) })}
          onClick={() => edit('text')}>{t('local.edit')}</button>
        <button type="button" className="task-edit task-memo-button" disabled={busy}
          aria-label={t('local.taskMemo', { text: taskTitle(task) })}
          onClick={() => edit('memo')}>{t('local.note')}</button>
      </>}
    </div>}
    {field && <form className="task-edit-form" onSubmit={event => {
      event.preventDefault();
      if (!invalid) void update({ [field]: draft.trim() });
    }} onKeyDown={event => {
      if (event.nativeEvent.isComposing || event.keyCode === 229) return;
      if (event.key === 'Escape' && !saving) {
        event.stopPropagation();
        cancel();
      }
    }}>
      {field === 'text' ?
        <input autoFocus aria-label={t('local.editTask', { text: taskTitle(task) })}
          value={draft} readOnly={saving} onChange={event => setDraft(event.target.value)} /> :
        <textarea autoFocus rows={3} maxLength={10000} value={draft} readOnly={saving}
          aria-label={t('local.taskMemo', { text: taskTitle(task) })} placeholder={t('local.placeholder')}
          onChange={event => setDraft(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.nativeEvent.isComposing) {
              event.preventDefault();
              event.currentTarget.form?.requestSubmit();
            }
          }} />}
      <button className="btn btn-primary" disabled={busy || invalid}>{t('local.save')}</button>
      <button type="button" className="btn" disabled={saving} onClick={cancel}>{t('common.cancel')}</button>
    </form>}
    {!field && task.memo && <div className="task-memo">{task.memo}</div>}
    {!field && (task.github_issue ?
      <div className="task-issue">
        <a href={issueUrl(task.github_issue)} target="_blank" rel="noreferrer">{task.github_issue}</a>
        <button type="button" disabled={busy} className="task-edit"
          onClick={() => void update({ github_issue: '' })}>{t('local.unlink')}</button>
      </div> :
      suggestions?.map(match => <div className="task-issue" key={match.reference}>
        <a href={issueUrl(match.reference)} target="_blank" rel="noreferrer">{match.reference} · {match.title}</a>
        <button type="button" disabled={busy} className="task-edit"
          onClick={() => {
            if (match.merge_from && !window.confirm(t('local.confirmMerge', {
              source: match.title, target: taskTitle(task),
            }))) return;
            void update({ github_issue: match.reference }, match.merge_from);
          }}>{t(match.merge_from ? 'local.merge' : 'local.link')}</button>
      </div>))}
    {failed && <small role="alert">{t('local.failed')}</small>}
  </>;
}
