import Icon from './Icon';
import { useState, useEffect } from 'react';
import { BrowserRouter, NavLink, useLocation } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import Dashboard from './pages/Dashboard';
import GraphView from './pages/GraphView';
import Search from './pages/Search';
import Settings from './pages/Settings';
import Calendar from './pages/Calendar';
import Spotlight from './Spotlight';
import StatusBar from './StatusBar';
import ScanToast from './ScanToast';
import NoopToast from './NoopToast';
import Onboarding from './Onboarding';
import { SearchProvider } from './SearchContext';
import { useDockPosition } from './useDockPosition';

interface NavItem {
  to: string;
  end?: boolean;
  icon: React.ReactNode;
  labelKey: string;
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', end: true, icon: <Icon name="dashboard" size={19} />, labelKey: 'nav.dashboard' },
  { to: '/calendar', icon: <Icon name="calendar" size={19} />, labelKey: 'nav.calendar' },
  { to: '/graph', icon: <Icon name="graph" size={19} />, labelKey: 'nav.graph' },
  { to: '/search', icon: <Icon name="search" size={19} />, labelKey: 'nav.search' },
  { to: '/settings', icon: <Icon name="settings" size={19} />, labelKey: 'nav.settings' },
];

const ONBOARDING_KEY = 'gemvis.onboardingCompleted';
const STATUSBAR_KEY = 'gemvis.statusbarVisible';

const readOnboarding = (): boolean => {
  try {
    return window.localStorage.getItem(ONBOARDING_KEY) === '1';
  } catch {
    return false;
  }
};

const readStatusbar = (): boolean => {
  try {
    const v = window.localStorage.getItem(STATUSBAR_KEY);
    // default to visible
    return v !== '0';
  } catch {
    return true;
  }
};

const PAGES = [
  { path: '/', Component: Dashboard },
  { path: '/calendar', Component: Calendar },
  { path: '/graph', Component: GraphView },
  { path: '/search', Component: Search },
  { path: '/settings', Component: Settings },
] as const;

function AppPages() {
  const { pathname } = useLocation();
  const [visited, setVisited] = useState<Set<string>>(new Set([pathname]));

  useEffect(() => {
    setVisited((prev) => (prev.has(pathname) ? prev : new Set(prev).add(pathname)));
  }, [pathname]);

  // Canonical key for the currently-active page, used by CSS to scope
  // `.main` padding rules (instead of `:has(.foo-page)` which matches any
  // hidden KeepAlive page still in the DOM and breaks the cascade).
  const activeKey = (() => {
    const match = PAGES.find(({ path }) => pathname === path || (path === '/' && pathname === ''));
    return match ? match.path.replace(/^\/+/, '') || 'dashboard' : 'dashboard';
  })();

  return (
    <main className="main" data-active-page={activeKey}>
      {PAGES.map(({ path, Component }) => {
        const active = pathname === path || (path === '/' && pathname === '');
        if (!visited.has(path)) return null;
        return (
          <div key={path} className="page-slot" style={{ display: active ? 'contents' : 'none' }}>
            <Component />
          </div>
        );
      })}
    </main>
  );
}

export default function App() {
  const { t } = useTranslation();
  const [onboardingDone, setOnboardingDone] = useState(readOnboarding);
  const [spotlightOpen, setSpotlightOpen] = useState(false);
  const [statusbarVisible, setStatusbarVisible] = useState(readStatusbar);
  const { position: dockPosition } = useDockPosition();
  const isMac = navigator.platform.toUpperCase().includes('MAC');

  const completeOnboarding = () => {
    try { window.localStorage.setItem(ONBOARDING_KEY, '1'); } catch { /* ignore */ }
    setOnboardingDone(true);
  };

  const toggleStatusbar = () => {
    setStatusbarVisible((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(STATUSBAR_KEY, next ? '1' : '0'); } catch { /* ignore */ }
      return next;
    });
  };

  // Cmd/Ctrl+K → open command palette
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const mod = isMac ? e.metaKey : e.ctrlKey;
      if (mod && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setSpotlightOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [isMac]);

  useEffect(() => {
    const open = () => setSpotlightOpen(true);
    window.addEventListener('gemvis:open-spotlight', open);
    return () => window.removeEventListener('gemvis:open-spotlight', open);
  }, []);

  if (!onboardingDone) {
    return <Onboarding onComplete={completeOnboarding} />;
  }

  return (
    <BrowserRouter>
      <SearchProvider>
      <div className={`app-shell dock-${dockPosition}${statusbarVisible ? '' : ' statusbar-hidden'}`}>
        {/* Floating glass dock — icon-only, vertically centered on the left */}
        <nav className="hud-dock" aria-label="Primary">
          <div className="hud-dock-logo">
            <img
              src={dockPosition === 'left' || dockPosition === 'right'
                ? '/Gemvis_logo_stacked.png'
                : '/Gemvis_logo_white_v2.png'}
              alt="Gemvis"
            />
          </div>
          {NAV_ITEMS.map((it) => (
            <NavLink
              key={it.to}
              to={it.to}
              end={it.end}
              className={({ isActive }) => `hud-dock-item${isActive ? ' active' : ''}`}
              title={t(it.labelKey)}
              aria-label={t(it.labelKey)}
            >
              <span className="hud-dock-item-icon">{it.icon}</span>
              <span className="hud-dock-item-tooltip">{t(it.labelKey)}</span>
            </NavLink>
          ))}
          <div className="hud-dock-spacer" />
          {/* Search trigger — visible label + key hint so the shortcut is obvious */}
          <button
            type="button"
            className="hud-dock-search"
            onClick={() => setSpotlightOpen(true)}
            title={t('topbar.searchOpen')}
            aria-label={t('topbar.searchOpen')}
          >
            <Icon name="search" size={16} />
            <span className="hud-dock-search-label">{t('topbar.searchPlaceholder')}</span>
            <kbd className="hud-dock-search-kbd">
              {isMac ? '⌘K' : 'Ctrl+K'}
            </kbd>
          </button>
        </nav>

        <AppPages />

        <StatusBar />
        <button
          type="button"
          className="statusbar-toggle"
          onClick={toggleStatusbar}
          title={statusbarVisible ? t('nav.hideStatusbar') : t('nav.showStatusbar')}
          aria-label={statusbarVisible ? t('nav.hideStatusbar') : t('nav.showStatusbar')}
          aria-pressed={statusbarVisible}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            {statusbarVisible ? <polyline points="6 9 12 15 18 9" /> : <polyline points="18 15 12 9 6 15" />}
          </svg>
        </button>
        <Spotlight open={spotlightOpen} onClose={() => setSpotlightOpen(false)} />
        <ScanToast />
        <NoopToast />
      </div>
      </SearchProvider>
    </BrowserRouter>
  );
}
