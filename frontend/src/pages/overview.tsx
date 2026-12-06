import type { ElementType, ReactNode } from 'react'
import {
  Activity, ArrowDownLeft, ArrowRight, ArrowUpRight, CircleAlert, Cpu, EthernetPort, Globe2, HardDrive,
  HeartPulse, MemoryStick, Network, Radio, ScrollText, Server, ShieldCheck, Thermometer, Wrench, Zap,
} from 'lucide-react'
import { useQuery } from '@/api'
import { Details, Empty, Panel, Pill, QueryState, Value, dateTime } from '@/components/common'
import { TrafficChart } from '@/components/chart'
import { Button } from '@/components/ui/button'
import { checkNames, flagNames, healthNames, type Translate } from '@/i18n'
import type { Language, Logs, Metrics, Status, Traffic } from '@/types'
import { bytes, uptime } from '@/utils'

function Resource({ label, value, unit, detail, progress, icon: Icon, tone, t }: {
  label: string; value?: number | null; unit: string; detail: ReactNode; progress?: number | null; icon: ElementType; tone: string; t: Translate
}) {
  return <article className="panel resource" data-tone={tone}>
    <div className="resource-top"><span className="icon-tile"><Icon size={18} /></span><h2>{t(label)}</h2></div>
    <div className="resource-value"><Value t={t}>{value == null ? null : <>{Number(value.toFixed(1))}<small>{unit}</small></>}</Value></div>
    <div className="resource-track" aria-hidden="true"><span style={{ width: `${Math.min(progress ?? 0, 100)}%` }} /></div>
    <div className="resource-description">{detail}</div>
  </article>
}

function Topology({ data, status, t }: { data: Metrics; status: Status; t: Translate }) {
  const health = data.health.checks
  const nodes = [
    { name: 'Tailscale', detail: data.vpn.ips?.find(ip => !ip.includes(':')) ?? data.vpn.ips?.[0], Icon: ShieldCheck, state: health.tailscale },
    { name: 'Gateway', detail: status.display_name, Icon: Server, state: data.health.status },
    { name: 'Ethernet link', detail: status.ethernet_interface, Icon: EthernetPort, state: health.ethernet },
  ]
  return <div className="topology">
    {nodes.map(({ name, detail, Icon, state }, i) => <div className="topology-row" key={name}>
      <span className={`topology-icon topology-${state ?? 'unknown'}`}><Icon size={20} /></span>
      {i < nodes.length - 1 && <span className="topology-line" aria-hidden="true" />}
      <div className="topology-details"><strong>{t(name)}</strong><small><Value t={t}>{detail}</Value></small></div>
      <Pill state={state ?? 'unknown'} t={t} />
    </div>)}
  </div>
}

export function Overview({ data, status, t, language }: { data: Metrics; status: Status; t: Translate; language: Language }) {
  const report = useQuery<Traffic>(`/traffic?interface=${encodeURIComponent(status.primary_interface)}`, 5000)
  const logs = useQuery<Logs>('/logs?limit=4', 15000)
  const rate = data.rates[status.primary_interface]
  const state = data.health.status
  const check = data.health.checks
  const sampleTime = dateTime(data.at, language, true)
  return <div className="page-flow">
    <section className="health-banner panel">
      <span className={`health-emblem health-${state}`}><HeartPulse size={28} /></span>
      <div className="health-headline"><h2>{t('Gateway health')}</h2><strong>{t(healthNames[state])}</strong></div>
      <div className="banner-divider" />
      <div className="banner-fact"><span>{t('Uptime')}</span><strong><Value t={t}>{uptime(data.uptime_seconds, language)}</Value></strong></div>
      <div className="banner-fact"><span>{t('Load average')}</span><strong><Value t={t}>{data.load?.map(n => n.toFixed(2)).join(' / ')}</Value></strong></div>
      <div className="banner-fact"><span>{t('Last sample')}</span><strong><Value t={t}>{sampleTime}</Value></strong></div>
    </section>
    {status.dashboard_notifications && (state === 'degraded' || state === 'offline') &&
      <div className="health-notice" role="status"><CircleAlert size={17} /><span>{t('Gateway notifications')}</span>
        <span>{Object.entries(check).filter(([, value]) => value === 'offline' || value === 'degraded').map(([name]) => t(checkNames[name] ?? name)).join(' · ')}</span>
      </div>}
    <div className="resources">
      <Resource icon={Cpu} label="CPU usage" value={data.cpu_percent} progress={data.cpu_percent} unit="%" detail={t('Load average') + ' · ' + (data.load?.[0]?.toFixed(2) ?? t('Unavailable'))} tone="mint" t={t} />
      <Resource icon={MemoryStick} label="Memory usage" value={data.memory?.percent} progress={data.memory?.percent} unit="%" detail={<Value t={t}>{data.memory && `${bytes(data.memory.used)} / ${bytes(data.memory.total)}`}</Value>} tone="blue" t={t} />
      <Resource icon={HardDrive} label="Storage usage" value={data.storage?.percent} progress={data.storage?.percent} unit="%" detail={<Value t={t}>{data.storage && `${bytes(data.storage.used)} / ${bytes(data.storage.total)}`}</Value>} tone="violet" t={t} />
      <Resource icon={Thermometer} label="CPU temperature" value={data.temperature_c} progress={data.temperature_c} unit="°C" detail={<Value t={t}>{data.power && (data.power.current.length ? data.power.current.map(flag => t(flagNames[flag])).join(' · ') : t('No active throttling flags'))}</Value>} tone="amber" t={t} />
    </div>
    <div className="main-grid">
      <Panel title={t('Network throughput')} icon={<Activity size={18} />} action={<span className="tag">{status.primary_interface}</span>}>
        <div className="throughput-values">
          <div><span><ArrowDownLeft className="download-color" size={18} />{t('Download')}</span><strong><Value t={t}>{bytes(rate?.rx_bps, true)}</Value></strong></div>
          <div><span><ArrowUpRight className="upload-color" size={18} />{t('Upload')}</span><strong><Value t={t}>{bytes(rate?.tx_bps, true)}</Value></strong></div>
        </div>
        <QueryState query={report} t={t}>{value => <TrafficChart points={value.points} t={t} language={language} />}</QueryState>
      </Panel>
      <div className="page-flow">
        <Panel title={t('Gateway topology')} icon={<Network size={17} />}><Topology data={data} status={status} t={t} /></Panel>
        <Panel title={t('Quick actions')} icon={<Zap size={17} />}>
          <div className="quick-actions">
            <Button variant="outline" asChild><a href="/diagnostics"><Wrench size={15} />{t('Run diagnostics')}</a></Button>
            <Button variant="outline" asChild><a href="/traffic"><Activity size={15} />{t('Open traffic')}</a></Button>
          </div>
        </Panel>
      </div>
    </div>
    <div className="main-grid equal-grid">
      <Panel title={t('Health checks')} icon={<Globe2 size={17} />}>
        <Details t={t} items={['tailscale', 'ethernet', 'forwarding', 'dns', 'internet', 'power', 'campus'].map(name => [
          checkNames[name], <Pill key={name} t={t} state={check[name] ?? 'unknown'}
            label={name === 'campus' && !data.health.campus_configured ? t('Not verified') : undefined} />,
        ])} />
      </Panel>
      <Panel title={t('Recent events')} icon={<ScrollText size={17} />}
        action={<Button variant="ghost" asChild><a href="/logs">{t('View all')}<ArrowRight size={14} /></a></Button>}>
        <QueryState query={logs} t={t}>{value => value.entries.length ?
          <ul className="event-list">{value.entries.map((entry, index) =>
            <li key={`${entry.source}-${entry.id ?? entry.at}-${index}`}><Radio size={15} /><div><strong>{entry.message}</strong><time>{dateTime(entry.at, language)}</time></div></li>)}</ul>
          : <Empty text={t('No matching events')} />}</QueryState>
      </Panel>
    </div>
  </div>
}
