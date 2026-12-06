import { useEffect, useRef, useState } from 'react'
import { Activity, ArrowDownLeft, ArrowUpRight, Cable, CircleGauge, Download, Globe2, History as HistoryIcon,
  Laptop, Play, Server, ShieldCheck, Square, Timer } from 'lucide-react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, useQuery } from '@/api'
import { DataTable, Details, Empty, ErrorState, Panel, QueryState, Value, dateTime } from '@/components/common'
import { Button } from '@/components/ui/button'
import type { Translate } from '@/i18n'
import { BrowserTest, stages, terminal, type Capabilities, type Cursor, type History, type LiveTest,
  type Mode, type Phase, type Preset, type Results, type Sample } from '@/speedtest'
import type { Language } from '@/types'
import { bytes } from '@/utils'

export const modeNames = { tailscale: 'Tailscale', internet: 'Internet', lan: 'LAN' }
const modeIcons = { tailscale: ShieldCheck, internet: Globe2, lan: Cable }
const phases: Record<Phase, string> = { preparing: 'Preparing', latency: 'Measuring latency', download: 'Download test',
  upload: 'Upload test', finalizing: 'Finalizing', completed: 'Completed', cancelled: 'Cancelled', failed: 'Failed' }
const errors: Record<string, string> = {
  timeout: 'Timed out', disconnected: 'Test connection closed', speedtest_disconnected: 'Test connection closed',
  iperf_timeout: 'Timed out', iperf_failed: 'The iperf3 test failed', internet_unavailable: 'Internet target unavailable',
  transfer_failed: 'Transfer failed', transfer_limit: 'Transfer limit reached',
  transfer_empty: 'No test data received', transfer_incomplete: 'Transfer failed', transfer_encoded: 'Unexpected HTTP compression',
  speedtest_busy: 'Another test is running', speedtest_cooldown: 'Gateway cooling down',
  speedtest_unavailable: 'Test unavailable', speedtest_limit: 'Transfer limit reached',
}

type Unit = 'Mbps' | 'MB/s'
type ChartRow = { seconds?: number; at?: number; download?: number | null; upload?: number | null }

function speed(value: number | null | undefined, unit: Unit, language: Language) {
  return value == null ? null : (unit === 'Mbps' ? value : value / 8).toLocaleString(language, { maximumFractionDigits: 2 })
}

function chartRows(download: Sample[], upload: Sample[]): ChartRow[] {
  const rows = new Map<number, ChartRow>()
  for (const direction of ['download', 'upload'] as const) {
    for (const point of direction === 'download' ? download : upload) {
      const second = Math.round(point.seconds * 2) / 2
      const row = rows.get(second) ?? { seconds: second }
      row[direction] = point.mbps
      rows.set(second, row)
    }
  }
  return [...rows.values()].sort((a, b) => a.seconds! - b.seconds!)
}

function BenchmarkChart({ rows, unit, t, language, historical = false }: {
  rows: ChartRow[]; unit: Unit; t: Translate; language: Language; historical?: boolean
}) {
  if (!rows.length) return <Empty text={t(historical ? 'No completed tests in this view' : 'Waiting for transfer samples')} />
  const formatX = (n: number) => historical ? new Intl.DateTimeFormat(language, {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  }).format(n * 1000) : `${n} s`
  return <div className="benchmark-chart" aria-label={t(historical ? 'Speed history' : 'Measured throughput')}>
    <div className="chart-legend"><span><ArrowDownLeft size={14} className="download-color" />{t('Download')}</span>
      <span><ArrowUpRight size={14} className="upload-color" />{t('Upload')}</span></div>
    <ResponsiveContainer width="100%" height={190}>
      <LineChart data={rows} margin={{ left: 0, right: 16, top: 6, bottom: 4 }}>
        <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="4 4" />
        <XAxis dataKey={historical ? 'at' : 'seconds'} type="number" domain={['dataMin', 'dataMax']} tickFormatter={formatX}
          tick={{ fill: 'var(--muted)', fontSize: 10 }} tickLine={false} axisLine={false} minTickGap={28} />
        <YAxis width={50} tickFormatter={value => speed(value, unit, language) ?? ''} tick={{ fill: 'var(--muted)', fontSize: 10 }}
          tickLine={false} axisLine={false} />
        <Tooltip labelFormatter={value => formatX(Number(value))}
          formatter={value => `${speed(Number(value), unit, language)} ${unit}`} />
        <Line name={t('Download')} dataKey="download" stroke="var(--accent)" connectNulls dot={rows.length < 3} type="linear" isAnimationActive={false} strokeWidth={2} />
        <Line name={t('Upload')} dataKey="upload" stroke="var(--blue)" connectNulls dot={rows.length < 3} type="linear" isAnimationActive={false} strokeWidth={2} />
      </LineChart>
    </ResponsiveContainer>
  </div>
}

function Gauge({ value, cap, unit, t, language }: { value?: number | null; cap: number; unit: Unit; t: Translate; language: Language }) {
  const coverage = Math.max(0, Math.min(100, ((value ?? 0) / cap) * 100))
  return <div className="benchmark-gauge">
    <svg viewBox="0 0 240 128" aria-hidden="true">
      <path className="gauge-track" d="M 18 112 A 102 102 0 0 1 222 112" pathLength={100} />
      <path className="gauge-fill" d="M 18 112 A 102 102 0 0 1 222 112" pathLength={100} strokeDasharray={`${coverage} 100`} />
    </svg>
    <div className="gauge-value"><strong><Value t={t}>{speed(value, unit, language)}</Value></strong><span>{unit}</span></div>
  </div>
}

function SpeedSettings({ mode, cap, busy, t, start, cancel, phase }: {
  mode: Mode; cap: Capabilities; busy: boolean; t: Translate; start: (body: object) => void; cancel: () => void; phase?: Phase
}) {
  const [preset, setPreset] = useState<Preset>('quick')
  const [target, setTarget] = useState('')
  const [limit, setLimit] = useState(cap.max_mib)
  const [protocol, setProtocol] = useState<'tcp' | 'udp'>('tcp')
  const [streams, setStreams] = useState(1)
  const [duration, setDuration] = useState(5)
  const lanReady = cap.lan.length > 0 && cap.iperf_available
  const choices = mode === 'internet' ? cap.internet : cap.lan
  const available = mode === 'tailscale' || (mode === 'internet' ? cap.internet.length > 0 : lanReady)
  const canStart = cap.can_start && available && !cap.busy && !busy && cap.cooldown_seconds === 0 && (mode !== 'lan' || !!target)
  function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!canStart) return
    start({ mode, preset, max_mib: limit, ...(target ? { target } : {}),
      ...(mode === 'lan' ? { protocol, streams, duration } : {}) })
  }
  return <form onSubmit={submit}>
    <div className="benchmark-form">
      <fieldset disabled={busy || !cap.can_start || !available}>
        <label>{t('Test length')}<select value={preset} onChange={e => {
          const selected = e.target.value as Preset
          setPreset(selected); setDuration(cap.presets[selected])
        }}>
          {(['quick', 'standard', 'extended'] as const).map(key =>
            <option key={key} value={key}>{t({ quick: 'Quick', standard: 'Standard', extended: 'Extended' }[key])} · {cap.presets[key]} s</option>)}
        </select></label>
        <label>{t('Data limit (MiB per direction)')}<input type="number" min={4} max={cap.max_mib} required
          value={Number.isNaN(limit) ? '' : limit} onChange={e => setLimit(e.target.valueAsNumber)} /></label>
        {mode !== 'tailscale' && <label>{t('Test server')}<select value={target} onChange={e => setTarget(e.target.value)}>
          <option value="">{t(mode === 'internet' ? 'Automatic selection' : 'Select a target')}</option>
          {choices.map(item => <option key={item.id} value={item.id}>{item.label}{'location' in item && ` · ${item.location}`}</option>)}
        </select></label>}
        {mode === 'lan' && <>
          <label>{t('Protocol')}<select value={protocol} onChange={e => setProtocol(e.target.value as 'tcp' | 'udp')}>
            <option value="tcp">TCP</option><option value="udp">UDP · {cap.udp_mbps} Mbps</option>
          </select></label>
          <label>{t('Parallel streams')}<input type="number" min={1} max={4} required value={streams} onChange={e => setStreams(Number(e.target.value))} /></label>
          <label>{t('Duration per direction (s)')}<input type="number" min={3} max={20} required value={duration} onChange={e => setDuration(Number(e.target.value))} /></label>
        </>}
      </fieldset>
      <div className="benchmark-actions">
        {busy || (cap.active_id && cap.can_start) ?
          <Button type="button" variant="outline" onClick={cancel}><Square size={15} />{t('Cancel test')}</Button> :
          <Button type="submit" disabled={!canStart}><Play size={15} />{t('Start test')}</Button>}
        {phase && <span className={`benchmark-state benchmark-${phase}`} aria-live="polite">{t(phases[phase])}</span>}
        {!busy && cap.cooldown_seconds > 0 && <span className="muted">{t('Cooldown')} · {Math.ceil(cap.cooldown_seconds)} s</span>}
        {!busy && cap.busy && <span className="muted">{t('Another test is running')}</span>}
      </div>
    </div>
    {available && <p className="panel-note">{t('Rate limit')} · {mode === 'lan' && protocol === 'udp' ? cap.udp_mbps : cap.rate_mbps} Mbps</p>}
    {!cap.can_start && <p className="panel-note">{t('Administrator access is required.')}</p>}
    {mode === 'internet' && !available && <p className="panel-note">{t('No Internet test server configured')}</p>}
    {mode === 'lan' && !available &&
      <p className="panel-note">{t(cap.lan.length === 0 ? 'No LAN test server configured' : 'iperf3 is unavailable')}</p>}
  </form>
}

function Topology({ mode, t, result, target, status }: { mode: Mode; t: Translate; result?: Results; target?: string | null; status?: string }) {
  const ModeIcon = modeIcons[mode]
  const nodes = mode === 'tailscale' ? [
    { icon: Laptop, label: t('Your browser') }, { icon: ModeIcon, label: t('Tailscale HTTPS') }, { icon: Server, label: 'littleGateway' },
  ] : [{ icon: Server, label: 'littleGateway' }, { icon: ModeIcon, label: t(modeNames[mode]) },
    { icon: Server, label: result?.target ?? target ?? t('Test server') }]
  return <Panel title={t('Test connection')} icon={<Cable size={17} />}>
    <div className="benchmark-topology">
      {nodes.map(({ icon: Icon, label }, i) => <div key={i} className="benchmark-node">
        <span className="icon-tile"><Icon size={17}/></span><span>{label}</span>
      </div>)}
    </div>
    <Details t={t} items={mode === 'tailscale'
      ? [['Connection', result?.connection ? t(result.connection === 'direct' ? 'Direct' : 'DERP') : null]]
      : [[ 'Test server', result?.target ?? status ], ['Server location', result?.location]]} />
  </Panel>
}

const method: Record<Mode, string> = {
  tailscale: 'Includes browser, HTTPS, Tailscale Serve, VPN and gateway processing. Measure raw WireGuard or iperf3 separately.',
  internet: 'Measures this gateway against the selected Internet server over HTTPS.',
  lan: 'Measures this gateway against an authorized iperf3 server.',
}

export function SpeedTestPage({ t, language }: { t: Translate; language: Language }) {
  const [mode, setMode] = useState<Mode>('tailscale')
  const [filter, setFilter] = useState<Mode | ''>('')
  const [cursor, setCursor] = useState<Cursor>()
  const [unit, setUnit] = useState<Unit>(() => localStorage.getItem('lg-speed-unit') === 'MB/s' ? 'MB/s' : 'Mbps')
  const [job, setJob] = useState<LiveTest>()
  const [result, setResult] = useState<Results>()
  const [pending, setPending] = useState(false)
  const [points, setPoints] = useState<Sample[]>([])
  const [error, setError] = useState('')
  const controller = useRef<BrowserTest>(undefined)
  const alive = useRef(true)
  const capabilities = useQuery<Capabilities>('/speedtest/capabilities', 2500)
  const parameters = new URLSearchParams({ limit: '25' })
  if (filter) parameters.set('mode', filter)
  if (cursor) { parameters.set('before_at', String(cursor.at)); parameters.set('before_id', cursor.id) }
  const history = useQuery<History>(`/speedtest/history?${parameters}`, 10000)
  const busy = pending || Boolean(job && !terminal.has(job.status))

  useEffect(() => {
    alive.current = true
    return () => { alive.current = false; controller.current?.close() }
  }, [])

  async function start(body: object) {
    setPending(true); setPoints([]); setJob(undefined); setResult(undefined); setError('')
    try {
      const start = await api<{ test: LiveTest; token: string }>('/speedtest/start', undefined, body)
      if (!alive.current) {
        void api(`/speedtest/${start.test.id}/cancel`, undefined, {}).catch(() => {})
        return
      }
      setJob(start.test)
      const runner = controller.current = new BrowserTest(start.test, start.token)
      try {
        const final = await runner.run(value => { if (alive.current) setJob(value) }, value => { if (alive.current) setPoints(value) })
        if (alive.current) setResult(final)
      } catch (issue) {
        const final = await api<Results>(`/speedtest/${start.test.id}`).catch(() => undefined)
        if (alive.current && final && terminal.has(final.status)) setResult(final)
        else if (alive.current) setError((issue as Error).message)
      } finally { controller.current = undefined }
    } catch (issue) {
      if (alive.current) setError((issue as Error).message)
    } finally {
      if (alive.current) { setPending(false); setJob(value => value && terminal.has(value.status) ? value : undefined); capabilities.reload(); history.reload() }
    }
  }

  async function cancel() {
    if (controller.current) await controller.current.cancel()
    else if (capabilities.data?.active_id) {
      await api(`/speedtest/${capabilities.data.active_id}/cancel`, undefined, {}).catch(() => {})
      capabilities.reload()
      history.reload()
    }
  }

  function setDisplay(next: Unit) { setUnit(next); localStorage.setItem('lg-speed-unit', next) }

  const downloadSeries = points.length ? points : job?.download_series ?? []
  const uploadSeries = job?.upload_series ?? []
  const currentRate = job?.status === 'upload' ? uploadSeries.at(-1)?.mbps : job?.status === 'download' ? downloadSeries.at(-1)?.mbps : null
  const shown = result ?? job
  const phase = shown?.status
  const liveDirection = phase === 'download' ? job?.download_count : phase === 'upload' ? job?.upload_count : null
  const percent = phase && job && !terminal.has(phase)
    ? Math.min(98, stages.indexOf(phase) * 18 + (liveDirection ?? 0) / job.max_bytes * 15) : null
  const trend = (history.data?.tests ?? []).filter(entry => entry.status === 'completed' && entry.mode === (filter || mode)).reverse()
    .map(entry => ({ at: entry.at, download: entry.download_mbps, upload: entry.upload_mbps }))
  const values: [string, React.ReactNode][] = [
    ['Idle latency', shown?.latency_ms == null ? null : `${shown.latency_ms} ms`],
    ['Download loaded latency', shown?.download_latency_ms == null ? null : `${shown.download_latency_ms} ms`],
    ['Upload loaded latency', shown?.upload_latency_ms == null ? null : `${shown.upload_latency_ms} ms`],
    ['Jitter', shown?.jitter_ms == null ? null : `${shown.jitter_ms} ms`],
    ['Packet loss', shown?.packet_loss_percent == null ? null : `${shown.packet_loss_percent}%`],
    ['Transferred data', bytes(shown?.transfer_bytes ?? (busy && job ? job.download_count + job.upload_count : null))],
    ['Test duration', shown ? `${(busy && job ? job.elapsed : shown.duration_seconds).toFixed(1)} s` : null],
    ['Pi CPU usage', shown?.cpu_average != null ? `${shown.cpu_average}% / ${shown.cpu_peak}%` : job?.cpu_current != null ? `${job.cpu_current}%` : null],
  ]

  const cap = capabilities.data
  return <div className="page-flow">
    <div className="benchmark-modebar">
      <div className="segments benchmark-modes" aria-label={t('Test mode')}>
        {(Object.keys(modeNames) as Mode[]).map(key => {
          const Icon = modeIcons[key]
          return <button key={key} aria-pressed={mode === key} disabled={busy} onClick={() => {
            setMode(key); setJob(undefined); setResult(undefined); setPoints([]); setError('')
          }}><Icon size={15} />{t(modeNames[key])}</button>
        })}
      </div>
      <div className="segments" aria-label={t('Speed units')}>
        {(['Mbps', 'MB/s'] as Unit[]).map(key => <button key={key} aria-pressed={key === unit} onClick={() => setDisplay(key)}>{key}</button>)}
      </div>
    </div>
    <p className="muted page-note">{t('Measurements reflect the gateway’s current deployment network.')}</p>
    <Panel title={t('Test settings')} icon={<CircleGauge size={17} />}>
      <QueryState query={capabilities} t={t}>{value =>
        <SpeedSettings key={mode} t={t} mode={mode} cap={value} busy={busy} phase={phase} start={body => void start(body)} cancel={() => void cancel()} />}
      </QueryState>
      <p className="panel-note">{t(method[mode])}</p>
      {error && <ErrorState t={t} error={t(errors[error] ?? error)} retry={() => { setError(''); capabilities.reload() }} />}
      {shown?.error && <p className="panel-note" role="status">{t(errors[shown.error] ?? shown.error)}</p>}
    </Panel>
    <div className="main-grid">
      <Panel title={t('Measured throughput')} icon={<Activity size={17} />} action={<span className="tag">{unit}</span>}>
        <div className="benchmark-live">
          <Gauge value={currentRate ?? shown?.download_mbps} cap={cap?.rate_mbps ?? 140} unit={unit} t={t} language={language} />
          <div className="benchmark-progress">
            <ol aria-label={t('Test progress')}>{stages.map((step, i) => <li key={step}
              aria-current={phase === step ? 'step' : undefined}
              className={`${phase === step ? 'stage-active' : ''} ${phase && stages.indexOf(phase) > i ? 'stage-done' : ''}`}>
                <span aria-hidden="true"/>{t(phases[step])}</li>)}</ol>
            {percent != null && <progress max={100} value={percent} aria-label={t('Test progress')} />}
          </div>
        </div>
        <BenchmarkChart rows={chartRows(downloadSeries, uploadSeries)} t={t} unit={unit} language={language} />
      </Panel>
      <div className="page-flow">
        <div className="benchmark-results">
          {(['download', 'upload'] as const).map(direction => {
            const Icon = direction === 'download' ? ArrowDownLeft : ArrowUpRight
            return <section className={`panel benchmark-result benchmark-${direction}`} key={direction}>
              <h2><Icon size={19} />{t(direction === 'download' ? 'Download' : 'Upload')}</h2>
              <strong><Value t={t}>{speed(shown?.[`${direction}_mbps`], unit, language)}</Value><small>{unit}</small></strong>
              <span>{t('Peak')} · <Value t={t}>{speed(shown?.[`peak_${direction}_mbps`], unit, language)}</Value></span>
            </section>
          })}
        </div>
        <Topology mode={shown?.mode ?? mode} t={t} result={shown} />
      </div>
    </div>
    <Panel title={t('Latency and transfer details')} icon={<Timer size={17} />}>
      <Details t={t} items={values} />
      {mode !== 'lan' && <p className="panel-note">{t('Latency uses the median application RTT. Jitter is the mean absolute difference between consecutive idle RTT samples.')}</p>}
      {mode === 'lan' && <p className="panel-note">{t('UDP jitter and packet loss show the higher of the two directional iperf3 summaries.')}</p>}
    </Panel>
    <Panel title={t('Test history')} icon={<HistoryIcon size={17} />}
      action={<div className="benchmark-history-actions">
        <select aria-label={t('History mode')} value={filter} onChange={e => { setFilter(e.target.value as Mode | ''); setCursor(undefined) }}>
          <option value="">{t('All modes')}</option>{(Object.keys(modeNames) as Mode[]).map(key => <option key={key} value={key}>{t(modeNames[key])}</option>)}
        </select>
        <Button variant="outline" asChild><a href={`/api/speedtest/history.csv${filter ? '?mode=' + filter : ''}`} download>
          <Download size={14} />CSV</a></Button>
      </div>}>
      <QueryState query={history} t={t}>{value => <>
        <DataTable columns={['Time', 'Test mode', 'Test server', 'Download', 'Upload', 'Status'].map(t)}
          empty={t('No speed tests recorded')} rows={value.tests.map(entry => ({ key: entry.id, cells: [
            <button className="benchmark-history-link" disabled={busy} onClick={() => { setMode(entry.mode); setJob(undefined); setPoints([]); setResult(entry); window.scrollTo(0, 0) }}>
              {dateTime(entry.at, language)}</button>, t(modeNames[entry.mode]), <Value t={t}>{entry.target}</Value>,
            <Value t={t}>{entry.download_mbps == null ? null : `${speed(entry.download_mbps, unit, language)} ${unit}`}</Value>,
            <Value t={t}>{entry.upload_mbps == null ? null : `${speed(entry.upload_mbps, unit, language)} ${unit}`}</Value>,
            t(phases[entry.status]),
          ] }))} />
        {(value.next || cursor) && <div className="quick-actions benchmark-history-pagination">
          {cursor && <Button variant="outline" onClick={() => setCursor(undefined)}>{t('Latest tests')}</Button>}
          {value.next && <Button variant="outline" onClick={() => setCursor(value.next ?? undefined)}>{t('Older tests')}</Button>}
        </div>}
      </>}</QueryState>
    </Panel>
    <Panel title={t('Speed history')} icon={<Activity size={17} />} action={<span className="tag">{t(modeNames[filter || mode])} · {unit}</span>}>
      <BenchmarkChart rows={trend} unit={unit} t={t} language={language} historical />
    </Panel>
  </div>
}
