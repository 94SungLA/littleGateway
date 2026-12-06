import { useEffect, useState, type MouseEvent } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity, Cable, ChevronRight, CircleGauge, Gauge, Languages, Menu, Network, PanelLeftClose, PanelLeftOpen,
  ScrollText, Server, Settings2, ShieldCheck, SunMoon, Wrench, X,
} from 'lucide-react'
import { useLive, useQuery } from './api'
import { ErrorState, Skeleton } from './components/common'
import { Button } from './components/ui/button'
import { translator, type Translate } from './i18n'
import { DiagnosticsPage, LogsPage, SettingsPage } from './pages/administration'
import { NetworkPage, SystemPage, TailscalePage, TrafficPage } from './pages/monitoring'
import { Overview } from './pages/overview'
import { SpeedTestPage } from './pages/speedtest'
import type { Language, Preferences, Settings, Status, Theme } from './types'
import './styles.css'

const pages = [
  { id: 'overview', name: 'Overview', Icon: Gauge },
  { id: 'network', name: 'Network', Icon: Cable },
  { id: 'tailscale', name: 'Tailscale', Icon: ShieldCheck },
  { id: 'traffic', name: 'Traffic', Icon: Activity },
  { id: 'speedtest', name: 'Speed Test', Icon: CircleGauge },
  { id: 'system', name: 'System', Icon: Server },
  { id: 'diagnostics', name: 'Diagnostics', Icon: Wrench },
  { id: 'logs', name: 'Logs', Icon: ScrollText },
  { id: 'settings', name: 'Settings', Icon: Settings2 },
] as const
type Page = typeof pages[number]['id']

function currentPage(): Page {
  return pages.find(page => location.pathname === `/${page.id}`)?.id ?? 'overview'
}

function stored<T extends string>(key: string, choices: readonly T[]): T | undefined {
  const value = localStorage.getItem(key)
  return choices.find(choice => choice === value)
}

function NavGroup({ title, page, items, navigate, t }: {
  title: string; page: Page; items: ReadonlyArray<typeof pages[number]>; navigate: (page: Page) => void; t: Translate
}) {
  return <div className="nav-group">
    <p className="nav-label">{t(title)}</p>
    {items.map(({ id, name, Icon }) => <a key={id} href={`/${id}`} className={page === id ? 'nav-active' : ''}
      aria-current={page === id ? 'page' : undefined} title={t(name)} onClick={event => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
        event.preventDefault()
        navigate(id)
      }}><Icon size={19} strokeWidth={1.75} /><span>{t(name)}</span></a>)}
  </div>
}

function App() {
  const [page, setPage] = useState(currentPage)
  const [compact, setCompact] = useState(() => stored('lg-sidebar', ['compact', 'expanded']) === 'compact')
  const [menu, setMenu] = useState(false)
  const [localLanguage, setLanguage] = useState(() => stored('lg-language', ['en', 'zh-Hant'] as const))
  const [localTheme, setTheme] = useState(() => stored('lg-theme', ['dark', 'light', 'system'] as const))
  const [overrides, setOverrides] = useState<Preferences>()
  const status = useQuery<Status>('/status', 12000)
  const settings = useQuery<Settings>('/settings')
  const version = useQuery<{ version: string }>('/version')
  const { metrics, connected } = useLive(Boolean(status.data))
  const preferences = overrides ?? settings.data?.preferences
  const language: Language = localLanguage ?? preferences?.language ?? 'en'
  const theme: Theme = localTheme ?? preferences?.theme ?? 'dark'
  const t = translator(language)
  const data = connected && metrics ? metrics : status.data
  const selected = pages.find(item => item.id === page) ?? pages[0]

  useEffect(() => {
    const pop = () => { setPage(currentPage()); setMenu(false) }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setMenu(false) }
    window.addEventListener('popstate', pop)
    window.addEventListener('keydown', escape)
    return () => { window.removeEventListener('popstate', pop); window.removeEventListener('keydown', escape) }
  }, [])

  useEffect(() => {
    document.documentElement.lang = language
    document.title = `${t(selected.name)} · littleGateway`
  }, [language, selected.name])

  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: light)')
    const apply = () => { document.documentElement.dataset.theme = theme === 'system' ? (media.matches ? 'light' : 'dark') : theme }
    apply()
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [theme])

  function navigate(destination: Page) {
    if (page !== destination) {
      history.pushState(null, '', `/${destination}`)
      setPage(destination)
      window.scrollTo(0, 0)
    }
    setMenu(false)
  }

  function internalLink(event: MouseEvent<HTMLElement>) {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    const anchor = (event.target as Element).closest('a')
    const target = pages.find(item => anchor?.getAttribute('href') === `/${item.id}`)
    if (target) { event.preventDefault(); navigate(target.id) }
  }

  function savePreferences(value: Preferences) {
    setOverrides(value)
    setLanguage(undefined)
    setTheme(undefined)
    localStorage.removeItem('lg-language')
    localStorage.removeItem('lg-theme')
    status.reload()
  }

  function renderPage() {
    if (!status.data || !data) return status.error ? <ErrorState error={status.error} retry={status.reload} t={t} /> : <Skeleton t={t} />
    const props = { t, language, status: status.data, data }
    switch (page) {
      case 'network': return <NetworkPage {...props} />
      case 'tailscale': return <TailscalePage {...props} />
      case 'traffic': return <TrafficPage {...props} />
      case 'speedtest': return <SpeedTestPage {...props} />
      case 'system': return <SystemPage {...props} />
      case 'diagnostics': return <DiagnosticsPage {...props} />
      case 'logs': return <LogsPage {...props} />
      case 'settings': return <SettingsPage {...props} saved={savePreferences} />
      default: return <Overview {...props} />
    }
  }

  return <div className={`shell ${compact ? 'shell-compact' : ''} ${menu ? 'mobile-open' : ''}`}>
    {menu && <button className="nav-backdrop" onClick={() => setMenu(false)} aria-label={t('Close')} />}
    <aside className="sidebar">
      <div className="brand-row">
        <a href="/overview" className="brand" onClick={event => { event.preventDefault(); navigate('overview') }}>
          <span className="brand-mark"><Network size={22} strokeWidth={2.2} /></span><span className="brand-word">little<span>Gateway</span></span>
        </a>
        <Button variant="ghost" className="mobile-close icon-button" onClick={() => setMenu(false)} aria-label={t('Close')}><X size={19} /></Button>
      </div>
      <nav aria-label={t('Gateway')}>
        <NavGroup title="Monitoring" items={pages.slice(0, 6)} page={page} navigate={navigate} t={t} />
        <NavGroup title="Administration" items={pages.slice(6)} page={page} navigate={navigate} t={t} />
      </nav>
      <div className="sidebar-footer">
        <div className="sidebar-device"><Server size={18} /><div><strong>{status.data?.display_name ?? 'littleGateway'}</strong><small>{version.data ? `v${version.data.version}` : 'littleGateway'}</small></div></div>
        <Button variant="ghost" className="icon-button desktop-collapse" aria-label={t(compact ? 'Open sidebar' : 'Collapse sidebar')}
          title={t(compact ? 'Open sidebar' : 'Collapse sidebar')} onClick={() => {
            setCompact(!compact); localStorage.setItem('lg-sidebar', compact ? 'expanded' : 'compact')
          }}>{compact ? <PanelLeftOpen size={18}/> : <PanelLeftClose size={18}/>}</Button>
      </div>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <div className="breadcrumbs">
          <Button variant="ghost" className="mobile-menu icon-button" aria-expanded={menu} aria-label={t('Open sidebar')} onClick={() => setMenu(!menu)}><Menu size={21} /></Button>
          <span>{t('Gateway')}</span><ChevronRight size={14} /><strong>{t(selected.name)}</strong>
        </div>
        <div className="topbar-controls">
          <span className={`connection ${connected ? 'connection-live' : ''}`} aria-live="polite"><span className="status-dot" />
            <span>{t(connected ? 'Live' : status.data ? 'Reconnecting' : status.error ? 'Offline' : 'Connecting')}</span>
          </span>
          <label className="icon-select" title={t('Language')}><Languages size={17} /><select aria-label={t('Language')} value={language} onChange={e => {
            const next = e.target.value as Language; setLanguage(next); localStorage.setItem('lg-language', next)
          }}><option value="en">English</option><option value="zh-Hant">繁體中文</option></select></label>
          <label className="icon-select theme-select" title={t('Toggle appearance')}><SunMoon size={17} /><select aria-label={t('Theme')} value={theme} onChange={e => {
            const next = e.target.value as Theme; setTheme(next); localStorage.setItem('lg-theme', next)
          }}><option value="dark">{t('Dark')}</option><option value="light">{t('Light')}</option><option value="system">{t('System theme')}</option></select></label>
          {status.data && <span className="account" title={status.data.login} aria-label={status.data.login}>{status.data.login.slice(0, 2).toUpperCase()}</span>}
        </div>
      </header>
      <main className="main-content" onClick={internalLink}>
        <div className="page-heading">
          <div><h1>{t(selected.name)}</h1>{page === 'overview' && <p>{status.data?.display_name ?? 'littleGateway'}</p>}</div>
          {status.data?.development && <span className="tag">{t('Development mode')}</span>}
        </div>
        {status.error && status.data && <ErrorState error={status.error} retry={status.reload} t={t} />}
        {renderPage()}
      </main>
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(<App />)
