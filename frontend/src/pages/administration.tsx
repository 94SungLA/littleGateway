import { useEffect, useState, type FormEvent } from 'react'
import { Bell, CircleHelp, ExternalLink, FlaskConical, RotateCcw, Search, Shield, Terminal } from 'lucide-react'
import { api, useQuery } from '@/api'
import { DataTable, Details, Empty, Panel, Pill, QueryState, Value, dateTime } from '@/components/common'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { diagnosticNames, logNames, type Translate } from '@/i18n'
import type { Diagnostic, Language, Logs, Preferences, Settings, Theme } from '@/types'

type PageProps = { t: Translate; language: Language }
const targetActions = new Set(['dns', 'ping', 'traceroute', 'tailscale_ping'])

export function DiagnosticsPage({ t }: PageProps) {
  const settings = useQuery<Settings>('/settings')
  const [action, setAction] = useState('internet')
  const [target, setTarget] = useState('')
  const [result, setResult] = useState<Diagnostic>()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const options = settings.data?.targets.filter(item => item.tests.includes(action)) ?? []
  const needsTarget = targetActions.has(action)
  async function run(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    setError('')
    setResult(undefined)
    try { setResult(await api<Diagnostic>('/diagnostics', undefined, { action, ...(needsTarget ? { target } : {}) })) }
    catch (error) { setError((error as Error).message) }
    finally { setPending(false) }
  }
  const states = {
    passed: ['healthy', 'Passed'], failed: ['offline', 'Failed'],
    timeout: ['degraded', 'Timed out'], unavailable: ['unknown', 'Unavailable'],
  } as const
  return <QueryState query={settings} t={t}>{data => <div className="page-flow">
    <Panel title={t('Run diagnostics')} icon={<FlaskConical size={18} />}>
      <form className="diagnostics-form" onSubmit={run}>
        <label>{t('Test type')}<select disabled={pending} value={action} onChange={event => {
          setAction(event.target.value); setTarget(''); setResult(undefined); setError('')
        }}>{Object.entries(diagnosticNames).map(([id, name]) => <option key={id} value={id}>{t(name)}</option>)}</select></label>
        {needsTarget && <label>{t('Authorized target')}<select disabled={pending || !options.length} value={target} onChange={e => setTarget(e.target.value)}>
          <option value="">{t('Select a target')}</option>
          {options.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
        </select></label>}
        <Button type="submit" disabled={pending || data.role !== 'admin' || (needsTarget && !target)}><Terminal size={16} />{t(pending ? 'Running test' : 'Run test')}</Button>
      </form>
      {needsTarget && !options.length && <p className="panel-note">{t('No target is authorized for this test.')}</p>}
      {data.role !== 'admin' && <p className="panel-note">{t('Administrator access is required.')}</p>}
    </Panel>
    <Panel title={t('Diagnostic output')} icon={<Terminal size={17} />}
      action={result && <Pill t={t} state={states[result.status][0]} label={t(states[result.status][1])} />}>
      {error ? <p className="panel-note error-text" role="alert">{error}</p>
        : pending ? <Empty text={t('Running test')} />
        : result ? <div className="diagnostic-result"><p>{result.duration_ms} ms {result.truncated && ' · ' + t('Output truncated')}</p>
          {result.output ? <pre>{result.output}</pre> : <Empty text={t('Unavailable')} unavailable />}</div>
        : <Empty text={t('Choose a test and run it to see the result.')} />}
    </Panel>
  </div>}</QueryState>
}

export function LogsPage({ t, language }: PageProps) {
  const [search, setSearch] = useState('')
  const [debounced, setDebounced] = useState('')
  const [source, setSource] = useState('all')
  const [level, setLevel] = useState('all')
  const [order, setOrder] = useState('desc')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(search), 300)
    return () => window.clearTimeout(timer)
  }, [search])
  const params = new URLSearchParams({ search: debounced, source, level, order })
  if (from) params.set('since', String(new Date(`${from}T00:00:00`).getTime() / 1000))
  if (to) params.set('until', String(new Date(`${to}T23:59:59`).getTime() / 1000))
  const query = useQuery<Logs>(`/logs?${params}`, 15000)
  return <div className="page-flow">
    <div className="toolbar log-toolbar">
      <label className="search-field"><Search size={17} /><input type="search" aria-label={t('Search events')} maxLength={160}
        placeholder={t('Search events')} value={search} onChange={e => setSearch(e.target.value)} /></label>
      <select aria-label={t('Source')} value={source} onChange={e => setSource(e.target.value)}>
        <option value="all">{t('All sources')}</option>
        {['gateway', 'tailscale', 'system', 'health', 'audit'].map(name => <option key={name} value={name}>{t(logNames[name])}</option>)}
      </select>
      <select aria-label={t('Level')} value={level} onChange={e => setLevel(e.target.value)}>
        <option value="all">{t('All levels')}</option>
        {['info', 'warning', 'error'].map(name => <option key={name} value={name}>{t(logNames[name])}</option>)}
      </select>
      <select aria-label={t('Time')} value={order} onChange={e => setOrder(e.target.value)}>
        <option value="desc">{t('Newest first')}</option><option value="asc">{t('Oldest first')}</option>
      </select>
      <label>{t('From date')} <input type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
      <label>{t('Through date')} <input type="date" value={to} onChange={e => setTo(e.target.value)} /></label>
    </div>
    <Panel title={t('Logs')}><QueryState query={query} t={t}>{value => <>
      {source === 'all' && value.available_sources.length < 5 && <p className="panel-note">{t('Unavailable')} · {
        ['gateway', 'tailscale', 'system'].filter(name => !value.available_sources.includes(name)).map(name => t(logNames[name])).join(', ')
      }</p>}
      <DataTable columns={['Time', 'Source', 'Level', 'Message', 'Actor'].map(t)}
        empty={t(source !== 'all' && !value.available_sources.includes(source) ? 'Unavailable' : 'No matching events')}
        unavailable={source !== 'all' && !value.available_sources.includes(source)}
        rows={value.entries.map((item, index) => ({ key: `${item.source}-${item.id ?? item.at}-${index}`,
          cells: [dateTime(item.at, language), t(logNames[item.source] ?? item.source),
            <span className={`log-${item.level}`}>{t(logNames[item.level] ?? item.level)}</span>,
            item.message, <Value t={t}>{item.actor}</Value>] }))} />
    </>}</QueryState></Panel>
  </div>
}

const thresholdLabels: Record<keyof Preferences['thresholds'], string> = {
  cpu_percent: 'CPU usage', memory_percent: 'Memory usage', storage_percent: 'Storage usage', temperature_c: 'CPU temperature',
}
const themes: [Theme, string][] = [['dark', 'Dark'], ['light', 'Light'], ['system', 'System theme']]

function Controls({ enabled, t }: { enabled: boolean; t: Translate }) {
  const [action, setAction] = useState<'reboot' | 'restart-vpn'>()
  const [challenge, setChallenge] = useState<{ token: string; phrase: string }>()
  const [input, setInput] = useState('')
  const [message, setMessage] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  async function prepare(next: 'reboot' | 'restart-vpn') {
    setMessage(''); setError(''); setPending(true)
    try {
      setChallenge(await api(`/control/${next}/prepare`, undefined, {}))
      setInput(''); setAction(next)
    } catch (error) { setError((error as Error).message) }
    finally { setPending(false) }
  }
  async function confirm(event: FormEvent) {
    event.preventDefault()
    if (!challenge || !action) return
    setPending(true)
    try {
      await api(`/control/${action}`, undefined, { token: challenge.token, confirmation: input })
      setMessage(t('Control request accepted'))
    } catch (error) { setError((error as Error).message) }
    finally { setAction(undefined); setPending(false) }
  }
  return <Panel title={t('Privileged controls')} icon={<Shield size={17} />}>
    {enabled ? <div className="quick-actions">
      <Button variant="outline" disabled={pending} onClick={() => void prepare('restart-vpn')}><RotateCcw size={15} />{t('Restart VPN')}</Button>
      <Button variant="destructive" disabled={pending} onClick={() => void prepare('reboot')}>{t('Reboot device')}</Button>
    </div> : <p className="panel-note">{t('Controls are disabled on this gateway.')}</p>}
    {message && <p className="panel-note" role="status">{message}</p>}
    {error && <p className="panel-note error-text" role="alert">{error}</p>}
    <ConfirmDialog open={Boolean(action)} onOpenChange={open => !open && !pending && setAction(undefined)}
      close={t('Close')} title={t(action === 'reboot' ? 'Reboot device' : 'Restart VPN')}
      description={t('This operation briefly interrupts remote access.')}>
      <form onSubmit={confirm}>
        <label>{t('Confirmation phrase')} <code>{challenge?.phrase}</code>
          <input value={input} onChange={e => setInput(e.target.value)} autoComplete="off" maxLength={32} />
        </label>
        <div className="dialog-actions">
          <Button variant="outline" type="button" onClick={() => setAction(undefined)} disabled={pending}>{t('Cancel')}</Button>
          <Button variant="destructive" type="submit" disabled={input !== challenge?.phrase || pending}>{t('Confirm operation')}</Button>
        </div>
      </form>
    </ConfirmDialog>
  </Panel>
}

function SettingsForm({ value, t, saved }: { value: Settings; t: Translate; saved: (value: Preferences) => void }) {
  const [form, setForm] = useState(value.preferences)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [pending, setPending] = useState(false)
  const editable = value.role === 'admin'
  function change<K extends keyof Preferences>(key: K, next: Preferences[K]) {
    setForm(current => ({ ...current, [key]: next }))
    setMessage('')
  }
  async function submit(event: FormEvent) {
    event.preventDefault(); setError(''); setMessage(''); setPending(true)
    try {
      const preferences = await api<Preferences>('/settings', undefined, form)
      setForm(preferences); saved(preferences); setMessage('Settings saved')
    } catch (error) { setError((error as Error).message) }
    finally { setPending(false) }
  }
  return <form className="page-flow" onSubmit={submit}>
    <fieldset disabled={!editable || pending} className="page-flow">
      <div className="main-grid equal-grid">
        <Panel title={t('Display preferences')}>
          <div className="settings-fields">
            <label>{t('Gateway display name')}<input required maxLength={60} value={form.display_name} onChange={e => change('display_name', e.target.value)} /></label>
            <label>{t('Language')}<select value={form.language} onChange={e => change('language', e.target.value as Language)}>
              <option value="en">English</option><option value="zh-Hant">繁體中文</option></select></label>
            <label>{t('Theme')}<select value={form.theme} onChange={e => change('theme', e.target.value as Theme)}>
              {themes.map(([theme, label]) => <option value={theme} key={theme}>{t(label)}</option>)}</select></label>
          </div>
        </Panel>
        <Panel title={t('Monitoring and retention')}>
          <div className="settings-fields">
            <label>{t('Sample interval (s)')}<input type="number" required min={2} max={15} value={form.interval_seconds || ''} onChange={e => change('interval_seconds', Number(e.target.value))} /></label>
            <label>{t('Retention (days)')}<input type="number" required min={30} max={365} value={form.retention_days || ''} onChange={e => change('retention_days', Number(e.target.value))} /></label>
          </div>
        </Panel>
        <Panel title={t('Alert thresholds')}>
          <div className="settings-fields threshold-fields">
            {Object.entries(thresholdLabels).map(([key, label]) => {
              const field = key as keyof Preferences['thresholds']
              return <label key={field}>{t(label)} ({field === 'temperature_c' ? '°C' : '%'})
                <input type="number" required min={field === 'temperature_c' ? 30 : 1} max={field === 'temperature_c' ? 105 : 100}
                  value={form.thresholds[field] || ''} onChange={e => change('thresholds', { ...form.thresholds, [field]: Number(e.target.value) })} />
              </label>
            })}
          </div>
        </Panel>
        <Panel title={t('Notifications')} icon={<Bell size={17} />}>
          <div className="settings-fields"><label className="check-label">
            <input type="checkbox" checked={form.dashboard_notifications} onChange={e => change('dashboard_notifications', e.target.checked)} />
            {t('Show health warnings in the dashboard')}
          </label></div>
        </Panel>
      </div>
    </fieldset>
    <div className="toolbar">
      {editable ? <Button type="submit" disabled={pending}>{t(pending ? 'Saving' : 'Save settings')}</Button>
        : <span className="tag">{t('Viewer access')}</span>}
      {message && <span role="status">{t(message)}</span>}
      {error && <span role="alert" className="error-text">{error}</span>}
    </div>
  </form>
}

export function SettingsPage({ t, saved }: PageProps & { saved: (value: Preferences) => void }) {
  const query = useQuery<Settings>('/settings')
  const version = useQuery<{ version: string }>('/version')
  return <QueryState query={query} t={t}>{value => <div className="page-flow">
    <SettingsForm t={t} value={value} saved={saved} />
    <Panel title={t('Authorized diagnostic targets')} icon={<Shield size={17} />}>
      <p className="panel-note">{t('Targets are managed in the gateway configuration file.')}</p>
      <DataTable columns={['Authorized target', 'Address', 'Allowed tests', 'Campus targets'].map(t)} empty={t('No targets configured')}
        rows={value.targets.map(item => ({ key: item.id, cells: [
          item.label, item.host, item.tests.map(test => t(diagnosticNames[test] ?? test)).join(', '), t(item.campus ? 'Enabled' : 'Disabled'),
        ] }))} />
    </Panel>
    {value.role === 'admin' && <Controls t={t} enabled={value.controls_enabled} />}
    <Panel title={t('Version information')} icon={<CircleHelp size={17} />}
      action={<Button variant="ghost" asChild><a href="/api/openapi.json" target="_blank" rel="noreferrer">{t('API schema')}<ExternalLink size={14}/></a></Button>}>
      <Details t={t} items={[[ 'Version', version.data?.version && `littleGateway ${version.data.version}` ]]} />
    </Panel>
  </div>}</QueryState>
}
