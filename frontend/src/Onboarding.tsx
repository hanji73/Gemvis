import { ServerOptions, type ServerForm } from './LocalTools';
import Icon from './Icon';
import { useEffect, useState, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from './api';
import { SUPPORTED_LANGS, LANG_NATIVE_NAMES, setLanguage, type Lang } from './i18n';
import FolderPicker from './FolderPicker';

interface DirItem {
  path: string;
  enabled: boolean;
}

export default function Onboarding({ onComplete }: { onComplete: () => void }) {
  const { t, i18n } = useTranslation();
  const currentLang = (i18n.resolvedLanguage || i18n.language || 'ko') as Lang;
  const serverForm = useRef<ServerForm>(null);
  const [step, setStep] = useState(1);
  const [dirs, setDirs] = useState<DirItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [analyzeImages, setAnalyzeImages] = useState(true);
  const [webSearchEnabled, setWebSearchEnabled] = useState(false);
  const [showPicker, setShowPicker] = useState(false);

  useEffect(() => {
    api.watcherStatus().then((s) => {
      const watchSet = new Set(s.watch_dirs);
      const allPaths = new Set([...s.watch_dirs, ...s.default_dirs]);
      const items = Array.from(allPaths)
        .map((p) => ({ path: p, enabled: watchSet.size > 0 ? watchSet.has(p) : true }))
        .sort((a, b) => a.path.localeCompare(b.path));
      setDirs(items);
    }).catch(() => {});
  }, []);

  const handleBegin = async () => {
    setBusy(true);
    setError('');
    try {
      if (serverForm.current && !await serverForm.current.save()) return;
      const enabledDirs = dirs.filter((d) => d.enabled).map((d) => d.path);
      await api.updatePreferences({
        analyze_images: analyzeImages,
        web_search_enabled: webSearchEnabled,
      });
      await api.saveConfig(undefined, enabledDirs);
      onComplete();
    } catch {
      setError(t('onboarding.beginFailed'));
    } finally {
      setBusy(false);
    }
  };

  const toggleDir = (path: string) => {
    setDirs((prev) => prev.map((d) => (d.path === path ? { ...d, enabled: !d.enabled } : d)));
  };

  const removeDir = (path: string) => {
    setDirs((prev) => prev.filter((d) => d.path !== path));
  };


  const TOTAL_STEPS = 4;

  // Step 1: Welcome
  if (step === 1) {
    return (
      <div className="onboarding">
        <div className="onboarding-card">
          <img src="/Gemvis_logo_white_v2.png" alt="Gemvis" className="onboarding-logo" />
          <h1 className="onboarding-title">{t('onboarding.welcomeTitle', { lng: 'en' })}</h1>
          <p className="onboarding-desc">{t('onboarding.welcomeDesc', { lng: 'en' })}</p>
          <div className="onboarding-features">
            <div className="onboarding-feature">
              <span className="onboarding-feature-icon"><Icon name="lock" size={20} /></span>
              <div>
                <div className="onboarding-feature-title">{t('onboarding.featureLocalTitle', { lng: 'en' })}</div>
                <div className="onboarding-feature-desc">{t('onboarding.featureLocalDesc', { lng: 'en' })}</div>
              </div>
            </div>
            <div className="onboarding-feature">
              <span className="onboarding-feature-icon"><Icon name="graph" size={20} /></span>
              <div>
                <div className="onboarding-feature-title">{t('onboarding.featureGraphTitle', { lng: 'en' })}</div>
                <div className="onboarding-feature-desc">{t('onboarding.featureGraphDesc', { lng: 'en' })}</div>
              </div>
            </div>
            <div className="onboarding-feature">
              <span className="onboarding-feature-icon"><Icon name="search" size={20} /></span>
              <div>
                <div className="onboarding-feature-title">{t('onboarding.featureSearchTitle', { lng: 'en' })}</div>
                <div className="onboarding-feature-desc">{t('onboarding.featureSearchDesc', { lng: 'en' })}</div>
              </div>
            </div>
          </div>
          <div className="onboarding-actions">
            <button className="btn btn-primary" onClick={() => setStep(2)}>
              {t('onboarding.start', { lng: 'en' })}
            </button>
            <button className="btn btn-ghost" onClick={onComplete}>
              {t('onboarding.skip', { lng: 'en' })}
            </button>
          </div>
        </div>
      </div>
    );
  }

  // Step 2: Language
  if (step === 2) {
    return (
      <div className="onboarding">
        <div className="onboarding-card">
          <div className="onboarding-step-badge">
            {t('onboarding.stepIndicator', { current: 1, total: TOTAL_STEPS })}
          </div>
          <h2 className="onboarding-title">{t('onboarding.langTitle')}</h2>
          <p className="onboarding-desc">{t('onboarding.langDesc')}</p>
          <div className="settings-chip-row onboarding-chips">
            {SUPPORTED_LANGS.map((code) => (
              <button
                key={code}
                type="button"
                className={`settings-chip${currentLang === code ? ' active' : ''}`}
                onClick={() => setLanguage(code)}
              >
                {LANG_NATIVE_NAMES[code]}
              </button>
            ))}
          </div>
          <div className="onboarding-actions">
            <button className="btn btn-primary" onClick={() => setStep(3)}>
              {t('onboarding.next')}
            </button>
            <button className="btn btn-ghost" onClick={() => setStep(1)}>
              {t('onboarding.back')}
            </button>
          </div>
        </div>
      </div>
    );
  }

  // Step 3: Image Analysis Option
  if (step === 3) {
    return (
      <div className="onboarding">
        <div className="onboarding-card">
          <div className="onboarding-step-badge">
            {t('onboarding.stepIndicator', { current: 2, total: TOTAL_STEPS })}
          </div>
          <h2 className="onboarding-title">{t('onboarding.imageTitle')}</h2>
          <p className="onboarding-desc">{t('onboarding.imageDesc')}</p>
          <div className="onboarding-image-options">
            <button
              type="button"
              className={`onboarding-image-option${analyzeImages ? ' selected' : ''}`}
              onClick={() => setAnalyzeImages(true)}
            >
              <span className="onboarding-image-option-icon"><Icon name="image" size={20} /></span>
              <div className="onboarding-image-option-title">{t('onboarding.imageOptionOn')}</div>
              <div className="onboarding-image-option-desc">{t('onboarding.imageOptionOnDesc')}</div>
            </button>
            <button
              type="button"
              className={`onboarding-image-option${!analyzeImages ? ' selected' : ''}`}
              onClick={() => setAnalyzeImages(false)}
            >
              <span className="onboarding-image-option-icon"><Icon name="file" size={20} /></span>
              <div className="onboarding-image-option-title">{t('onboarding.imageOptionOff')}</div>
              <div className="onboarding-image-option-desc">{t('onboarding.imageOptionOffDesc')}</div>
            </button>
          </div>
          <div className="onboarding-actions">
            <button className="btn btn-primary" onClick={() => setStep(4)}>
              {t('onboarding.next')}
            </button>
            <button className="btn btn-ghost" onClick={() => setStep(2)}>
              {t('onboarding.back')}
            </button>
          </div>
        </div>
      </div>
    );
  }

  // Step 4: Web Search Option (opt-in, sends query to external search)
  if (step === 4) {
    return (
      <div className="onboarding">
        <div className="onboarding-card">
          <div className="onboarding-step-badge">
            {t('onboarding.stepIndicator', { current: 3, total: TOTAL_STEPS })}
          </div>
          <h2 className="onboarding-title">{t('onboarding.webSearchTitle')}</h2>
          <p className="onboarding-desc">{t('onboarding.webSearchDesc')}</p>
          <div className="onboarding-image-options">
            <button
              type="button"
              className={`onboarding-image-option${webSearchEnabled ? ' selected' : ''}`}
              onClick={() => setWebSearchEnabled(true)}
            >
              <span className="onboarding-image-option-icon"><Icon name="globe" size={20} /></span>
              <div className="onboarding-image-option-title">{t('onboarding.webSearchOptionOn')}</div>
              <div className="onboarding-image-option-desc">{t('onboarding.webSearchOptionOnDesc')}</div>
            </button>
            <button
              type="button"
              className={`onboarding-image-option${!webSearchEnabled ? ' selected' : ''}`}
              onClick={() => setWebSearchEnabled(false)}
            >
              <span className="onboarding-image-option-icon"><Icon name="lock" size={20} /></span>
              <div className="onboarding-image-option-title">{t('onboarding.webSearchOptionOff')}</div>
              <div className="onboarding-image-option-desc">{t('onboarding.webSearchOptionOffDesc')}</div>
            </button>
          </div>
          <div className="onboarding-actions">
            <button className="btn btn-primary" onClick={() => setStep(5)}>
              {t('onboarding.next')}
            </button>
            <button className="btn btn-ghost" onClick={() => setStep(3)}>
              {t('onboarding.back')}
            </button>
          </div>
        </div>
      </div>
    );
  }

  // Step 5: Watch Folders
  return (
    <div className="onboarding">
      <div className="onboarding-card">
        <div className="onboarding-step-badge">
          {t('onboarding.stepIndicator', { current: 4, total: TOTAL_STEPS })}
        </div>
        <h2 className="onboarding-title">{t('onboarding.dirsTitle')}</h2>
        <p className="onboarding-desc">{t('onboarding.dirsDesc')}</p>
        <div className="onboarding-dirs">
          {dirs.map((d) => (
            <div key={d.path} className="onboarding-dir-row">
              <label className="onboarding-dir-check">
                <input
                  type="checkbox"
                  checked={d.enabled}
                  onChange={() => toggleDir(d.path)}
                />
                <code>{d.path}</code>
              </label>
              <button
                type="button"
                className="onboarding-dir-remove"
                onClick={() => removeDir(d.path)}
                aria-label={t('settings.dirRemove')}
              >
                ×
              </button>
            </div>
          ))}
          <button className="btn" onClick={() => setShowPicker(true)}>
            + {t('settings.dirAdd')}
          </button>
        </div>
        <ServerOptions formRef={serverForm} />
        {error && <div className="onboarding-error">{error}</div>}
        <div className="onboarding-actions">
          <button className="btn btn-primary" disabled={busy} onClick={handleBegin}>
            {busy ? '...' : t('onboarding.begin')}
          </button>
          <button className="btn btn-ghost" disabled={busy} onClick={() => setStep(4)}>
            {t('onboarding.back')}
          </button>
        </div>
        <FolderPicker
          open={showPicker}
          onSelect={(path) => {
            setShowPicker(false);
            if (!dirs.some((d) => d.path === path)) {
              setDirs((prev) => [...prev, { path, enabled: true }]);
            }
          }}
          onCancel={() => setShowPicker(false)}
        />
      </div>
    </div>
  );
}
