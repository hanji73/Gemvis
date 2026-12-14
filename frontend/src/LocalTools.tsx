import { useEffect, useImperativeHandle, useState, type Ref } from 'react';
import { useTranslation } from 'react-i18next';
import { api, type WidgetStatus } from './api';
import './local-tools.css';

export type ServerForm = { save: () => Promise<boolean> };

export function ServerOptions({ formRef }: { formRef?: Ref<ServerForm> }) {
  const { t } = useTranslation();
  const [stored, setStored] = useState<Awaited<ReturnType<typeof api.serverOptions>>>();
  const [enabled, setEnabled] = useState(false);
  const [port, setPort] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.serverOptions(controller.signal).then(value => {
      setStored(value);
      setEnabled(value.enabled);
      setPort(String(value.port));
    }).catch(() => { if (!controller.signal.aborted) setMessage('local.loadError'); });
    return () => controller.abort();
  }, []);

  const changed = stored && (stored.enabled !== enabled || stored.port !== Number(port));
  const invalid = !Number.isInteger(Number(port)) || +port < 1024 || +port > 65535;
  const save = async () => {
    if (!changed) return true;
    if (busy || invalid) return false;
    setBusy(true);
    try {
      const value = await api.saveServerOptions(enabled, Number(port));
      setStored(value);
      setMessage('local.saved');
      return true;
    } catch (error) {
      setMessage(error instanceof Error && error.message.startsWith('409') ? 'local.inUse' : 'local.failed');
      return false;
    } finally {
      setBusy(false);
    }
  };

  useImperativeHandle(formRef, () => ({ save }));

  return <section className="local-server">
    {stored?.supported && <label>
      <input type="checkbox" disabled={busy} checked={enabled}
        onChange={event => { setEnabled(event.target.checked); setMessage(''); }} />
      {t('local.startup')}
    </label>}
    {stored && <div className="local-port">
      <label>{t('local.port')}
        <input type="number" min={1024} max={65535} required disabled={busy} value={port}
          onChange={event => { setPort(event.target.value); setMessage(''); }} />
      </label>
      {!formRef && <button type="button" className="btn" disabled={!changed || busy || invalid}
        onClick={save}>{t('local.apply')}</button>}
    </div>}
    {stored && <small>{t('local.next', { port: formRef && !invalid ? port : stored.port })}</small>}
    <small role="status">{stored && invalid ? t('local.invalid') : message ? t(message) : changed && !formRef ? t('local.unsaved') : ''}</small>
  </section>;
}

export function QuickMemo() {
  const { t } = useTranslation();
  const [saved, setSaved] = useState<string>();
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.memo(controller.signal).then(({ text }) => {
      setSaved(text);
      setDraft(text);
    }).catch(() => { if (!controller.signal.aborted) setMessage('local.loadError'); });
    return () => controller.abort();
  }, []);

  async function save() {
    setBusy(true);
    try {
      const { text } = await api.saveMemo(draft);
      setDraft(text);
      setSaved(text);
      setMessage('local.saved');
    } catch {
      setMessage('local.failed');
    } finally {
      setBusy(false);
    }
  }

  return <div className="quick-memo">
    <h3>{t('local.memo')}</h3>
    <textarea rows={3} maxLength={10000} spellCheck={false} autoComplete="off"
      aria-label={t('local.memo')} placeholder={t('local.placeholder')}
      disabled={saved === undefined || busy} value={draft}
      onChange={event => { setDraft(event.target.value); setMessage(''); }}
      onKeyDown={event => {
        if (event.key === 'Enter' && (event.metaKey || event.ctrlKey) && draft !== saved) {
          event.preventDefault();
          void save();
        }
      }} />
    <div className="memo-footer">
      <small>{t('local.warning')}</small>
      <button className="btn" type="button" disabled={saved === undefined || draft === saved || busy}
        onClick={save}>{t('local.save')}</button>
    </div>
    <small role="status">{message ? t(message) : saved !== undefined && draft !== saved ? t('local.unsaved') : ''}</small>
  </div>;
}


export function WidgetControl() {
  const { t } = useTranslation();
  const [status, setStatus] = useState<WidgetStatus>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (busy) return;
    const controller = new AbortController();
    const refresh = async () => {
      try {
        const current = await api.widgetStatus(controller.signal);
        if (controller.signal.aborted) return;
        setStatus(current);
        setError(previous => previous === 'local.loadError' ? '' : previous);
      } catch {
        if (!controller.signal.aborted) setError('local.loadError');
      }
    };
    void refresh();
    const timer = window.setInterval(() => {
      if (!document.hidden) void refresh();
    }, 3000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [busy]);

  async function change(enabled: boolean) {
    setBusy(true);
    setError('');
    try {
      setStatus(await api.setWidget(enabled));
    } catch {
      setError('local.widgetFailed');
    } finally {
      setBusy(false);
    }
  }

  return <section className="local-server widget-control">
    <div>
      <label htmlFor="desktop-widget">{t('local.widget')}</label>
      <small role="status">{error ? t(error) : status && t(!status.enabled
        ? 'local.widgetOff' : status.running ? 'local.widgetOn' : 'local.widgetClosed')}</small>
    </div>
    {status?.enabled && !status.running &&
      <button type="button" className="btn" disabled={busy} onClick={() => change(true)}>{t('local.reopen')}</button>}
    <input id="desktop-widget" role="switch" type="checkbox" checked={status?.enabled ?? false}
      disabled={!status || busy} onChange={event => change(event.target.checked)} />
  </section>;
}
