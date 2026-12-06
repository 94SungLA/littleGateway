import { useState } from 'react'
import { Cable, GitBranch, HardDrive, Radio, Server, ShieldCheck, Zap } from 'lucide-react'
import { useQuery } from '@/api'
import { BooleanPill, DataTable, Details, Empty, Panel, QueryState, Value, dateTime } from '@/components/common'
import { TrafficChart } from '@/components/chart'
import { flagNames, type Translate } from '@/i18n'
import type { Language, Metrics, Network, Peer, Period, Route, Routes, Status, System, Traffic, VPN } from '@/types'
import { bytes, uptime } from '@/utils'

type Props = { t: Translate; language: Language; status: Status; data: Metrics }

function RouteTable({ routes, t }: { routes: Route[] | null; t: Translate }) {
  return <DataTable columns={['Destination', 'Router address', 'Interface', 'Family', 'Protocol', 'Table', 'Metric'].map(t)}
    empty={t(routes ? 'No routing entries' : 'Unavailable')} unavailable={!routes}
    rows={(routes ?? []).map((route, index) => ({ key: String(index),
      cells: [route.dst, route.gateway, route.dev, route.family, route.protocol, route.table, route.metric]
        .map((item, i) => <Value key={i} t={t}>{item}</Value>) }))} />
}

export function NetworkPage({ t, status, data }: Props) {
  const query = useQuery<Network>('/network', 5000)
  const [name, setName] = useState(status.primary_interface)
  return <QueryState query={query} t={t}>{network => {
    const nic = network.interfaces.find(item => item.name === name) ?? network.interfaces[0]
    const rates = nic && data.rates[nic.name]
    const counters = nic?.counters
    return <div className="page-flow">
      <div className="main-grid equal-grid">
        <Panel title={t('Interface')} icon={<Cable size={17} />}
          action={<select aria-label={t('Interface')} value={nic?.name ?? ''} onChange={e => setName(e.target.value)}>
            {!nic && <option value="">{t('Unavailable')}</option>}{network.interfaces.map(item => <option key={item.name}>{item.name}</option>)}
          </select>}>
          {nic ? <Details t={t} items={[
            ['Status', <BooleanPill value={nic.up} labels={['Online', 'Offline']} t={t} />],
            ['IPv4 addresses', nic.ipv4.map(ip => ip.address).join(', ')],
            ['IPv6 addresses', nic.ipv6.map(ip => ip.address).join(', ')], ['MAC address', nic.mac],
            ['MTU', nic.mtu], ['Link speed', nic.speed_mbps && `${nic.speed_mbps} Mbps`], ['Duplex', nic.duplex],
            ['Default gateway', network.default_routes?.filter(route => route.dev === nic.name).map(route => route.gateway).filter(Boolean).join(', ')],
          ]} /> : <Empty text={t('No interfaces were reported')} />}
        </Panel>
        <Panel title={t('Live rate')} icon={<Radio size={17} />}><Details t={t} items={[
          ['Download', bytes(rates?.rx_bps, true)], ['Upload', bytes(rates?.tx_bps, true)],
          ['RX bytes', bytes(counters?.bytes_recv)], ['TX bytes', bytes(counters?.bytes_sent)],
          ['RX packets', counters?.packets_recv?.toLocaleString()], ['TX packets', counters?.packets_sent?.toLocaleString()],
          ['RX errors', counters?.errin?.toLocaleString()], ['TX errors', counters?.errout?.toLocaleString()],
          ['RX drops', counters?.dropin?.toLocaleString()], ['TX drops', counters?.dropout?.toLocaleString()],
        ]} /></Panel>
      </div>
      <div className="main-grid equal-grid">
        <Panel title={t('DHCP lease')} action={<span className="tag">{network.ethernet_interface}</span>}><Details t={t} items={[
          ['Address', network.dhcp?.address], ['DHCP server', network.dhcp?.server], ['Router address', network.dhcp?.router],
          ['DNS servers', network.dhcp?.dns], ['Netmask', network.dhcp?.netmask], ['Lease duration', network.dhcp?.lease_seconds && `${network.dhcp.lease_seconds} s`],
        ]} /></Panel>
        <Panel title={t('Gateway')}><Details t={t} items={[
          ['Ethernet link', <BooleanPill t={t} value={data.ethernet.link} labels={['Online', 'Offline']} />],
          ['IPv4 forwarding', <BooleanPill t={t} value={network.forwarding} />],
        ]} /></Panel>
      </div>
      <Panel title={t('Default routes')} icon={<GitBranch size={17} />}><RouteTable routes={network.default_routes} t={t} /></Panel>
      <Panel title={t('Routing table')} icon={<GitBranch size={17} />}><RouteTable routes={network.routes} t={t} /></Panel>
    </div>
  }}</QueryState>
}

function RouteDetails({ data, t }: { data: Routes; t: Translate }) {
  return <Details t={t} items={[
    ['Local advertised routes', data.advertised_routes === null ? null : data.advertised_routes.join(', ') || t('No routes advertised')],
    ['Control-plane approvals', data.approved_routes?.join(', ')],
  ]} />
}

export function TailscalePage({ t }: Props) {
  const vpn = useQuery<VPN>('/tailscale', 10000)
  const peers = useQuery<{ peers: Peer[] | null }>('/peers', 10000)
  const routes = useQuery<Routes>('/routes', 10000)
  const transport: Record<string, string> = { direct: 'Direct', derp: 'DERP', 'peer-relay': 'Peer relay' }
  return <div className="page-flow">
    <QueryState query={vpn} t={t}>{data => <div className="page-flow">
      <div className="main-grid equal-grid">
        <Panel title={t('Node identity')} icon={<ShieldCheck size={17} />}><Details t={t} items={[
          ['Hostname', data.hostname], ['DNS name', data.dns_name],
          ['Tailscale IPs', (data.cli_ips ?? data.ips)?.join(', ')], ['Version', data.version],
          ['Backend state', data.backend_state], ['Status', <BooleanPill value={data.online} t={t} labels={['Online', 'Offline']} />],
          ['RX bytes', bytes(data.rx)], ['TX bytes', bytes(data.tx)],
        ]} /></Panel>
        <Panel title={t('DNS & forwarding')}><Details t={t} items={[
          ['Accept DNS', <BooleanPill value={data.accept_dns} t={t} />], ['MagicDNS', <BooleanPill value={data.magic_dns} t={t} />],
          ['DNS servers', data.dns_resolvers?.join(', ')],
          ['IPv4 forwarding', <BooleanPill value={data.ip_forwarding} t={t} />],
          ['Exit node in use', data.exit_node?.TailscaleIPs?.join(', ') || <BooleanPill value={data.using_exit_node} t={t} />],
          ['Advertises exit node', <BooleanPill value={data.advertises_exit_node} t={t} />],
        ]} /></Panel>
        <Panel title={t('Route information')} icon={<GitBranch size={17} />}>
          <QueryState query={routes} t={t}>{value => <RouteDetails data={value} t={t} />}</QueryState>
          <p className="panel-note">{t('Approval requires an authoritative control-plane source.')}</p>
        </Panel>
        <Panel title={t('Health warnings')}>
          {data.warnings?.length ? <ul className="simple-list">{data.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>
            : <Empty text={t(data.warnings ? 'No reported issues' : 'Unavailable')} unavailable={!data.warnings} />}
        </Panel>
      </div>
      <Panel title={t('DERP latency')} icon={<Radio size={17} />}
        action={<span className="tag">{t('Preferred DERP region')} · <Value t={t}>{data.netcheck?.preferred_derp || null}</Value></span>}>
        <DataTable columns={[t('Region'), t('Latency')]} empty={t('Unavailable')} unavailable
          rows={Object.entries(data.netcheck?.derp_latency_ms ?? {}).sort((a, b) => a[1] - b[1])
            .map(([id, ms]) => ({ key: id, cells: [id, `${ms} ms`] }))} />
      </Panel>
    </div>}</QueryState>
    <Panel title={t('Peer devices')}><QueryState query={peers} t={t}>{value =>
      <DataTable columns={['Hostname', 'Tailscale IPs', 'Status', 'Connection', 'DERP', 'RX bytes', 'TX bytes'].map(t)}
        empty={t(value.peers ? 'No peers reported' : 'Unavailable')} unavailable={!value.peers}
        rows={(value.peers ?? []).map((peer, index) => ({ key: peer.id ?? String(index), cells: [
          <Value t={t}>{peer.hostname}</Value>, <Value t={t}>{peer.ips?.join(', ')}</Value>,
          <BooleanPill value={peer.online} t={t} labels={['Online', 'Offline']} />,
          <Value t={t}>{peer.connection ? t(transport[peer.connection] ?? peer.connection) : peer.active === false ? t('Idle') : null}</Value>,
          <Value t={t}>{peer.derp}</Value>, <Value t={t}>{bytes(peer.rx)}</Value>, <Value t={t}>{bytes(peer.tx)}</Value>,
        ] }))} />
    }</QueryState></Panel>
  </div>
}

const windows = [
  ['1m', 'Last minute', 60], ['1h', 'Last hour', 3600], ['24h', 'Last 24 hours', 86400],
  ['7d', 'Last 7 days', 604800], ['30d', 'Last 30 days', 2592000],
] as const

function Totals({ values, t }: { values: Period[]; t: Translate }) {
  return <DataTable columns={['Period (UTC)', 'Download', 'Upload'].map(t)} empty={t('No traffic recorded in this range')}
    rows={values.map(row => ({ key: row.period, cells: [row.period, bytes(row.rx), bytes(row.tx)] }))} />
}

export function TrafficPage({ status, t, language, data }: Props) {
  const network = useQuery<Network>('/network', 20000)
  const [name, setName] = useState(status.primary_interface)
  const [range, setRange] = useState<(typeof windows)[number]>(windows[0])
  const query = useQuery<Traffic>(`/traffic?interface=${encodeURIComponent(name)}&window=${range[0]}`, range[0] === '1m' ? 5000 : 30000)
  const rate = data.rates[name]
  const interfaces = [...new Set([status.primary_interface, ...(network.data?.interfaces.map(nic => nic.name) ?? [])])]
  return <div className="page-flow">
    <div className="toolbar">
      <label>{t('Interface')} <select value={name} onChange={e => setName(e.target.value)}>
        {interfaces.map(item => <option key={item}>{item}</option>)}
      </select></label>
      <div className="segments" aria-label={t('Traffic')}>
        {windows.map(window => <button key={window[0]} type="button" aria-label={t(window[1])} aria-pressed={window === range}
          onClick={() => setRange(window)}>{window[0]}</button>)}
      </div>
    </div>
    <p className="muted page-note">{t('Traffic is measured per interface. Physical and VPN traffic can overlap.')}</p>
    <Panel title={t('Live rate')}><Details t={t} items={[[ 'Download', bytes(rate?.rx_bps, true)], ['Upload', bytes(rate?.tx_bps, true)]]} /></Panel>
    <QueryState query={query} t={t}>{report => <>
      <Panel title={t('Network throughput')} action={<span className="tag">{t(range[1])}</span>}>
        <TrafficChart points={report.points} t={t} language={language} duration={range[2]} />
      </Panel>
      <div className="main-grid equal-grid">
        <Panel title={t('Daily totals')}><Totals values={report.daily} t={t} /></Panel>
        <Panel title={t('Monthly totals')}><Totals values={report.monthly} t={t} /></Panel>
      </div>
    </>}</QueryState>
  </div>
}

export function SystemPage({ data, t, language }: Props) {
  const system = useQuery<System>('/system', 15000)
  function used(usage: typeof data.memory) { return usage && `${bytes(usage.used)} / ${bytes(usage.total)} · ${usage.percent}%` }
  function flags(values?: string[]) { return values?.length ? values.map(flag => t(flagNames[flag] ?? flag)).join(', ') : values && t('No recorded throttling flags') }
  return <QueryState query={system} t={t}>{value => <div className="page-flow">
    <div className="main-grid equal-grid">
      <Panel title={t('Hardware & operating system')} icon={<Server size={17} />}><Details t={t} items={[
        ['Hardware model', value.model], ['Hostname', value.hostname], ['Architecture', value.architecture],
        ['CPU cores', value.cores], ['CPU frequency', value.frequency_mhz && `${Math.round(value.frequency_mhz)} MHz`],
        ['Operating system', value.os], ['Kernel', value.kernel], ['Boot time', dateTime(data.boot_time, language)],
        ['Uptime', uptime(data.uptime_seconds, language)],
      ]} /></Panel>
      <div className="page-flow">
        <Panel title={t('Storage')} icon={<HardDrive size={17} />}><Details t={t} items={[
          ['Memory', used(data.memory)], ['Swap', used(data.swap)], ['Storage', used(data.storage)],
        ]} /></Panel>
        <Panel title={t('Power & throttling')} icon={<Zap size={17} />}><Details t={t} items={[
          ['CPU temperature', data.temperature_c == null ? null : `${data.temperature_c.toFixed(1)} °C`], ['Firmware mask', data.power?.mask],
          ['Current flags', flags(data.power?.current)], ['Historical flags', flags(data.power?.historical)],
        ]} /></Panel>
      </div>
    </div>
    <Panel title={t('Systemd services')}><DataTable columns={['Service', 'Status', 'Unit state'].map(t)}
      empty={t('Unavailable')} unavailable rows={Object.entries(value.services).map(([name, service]) => ({
        key: name, cells: [name, <Value t={t}>{service?.ActiveState}</Value>, <Value t={t}>{service?.UnitFileState}</Value>],
      }))} /></Panel>
  </div>}</QueryState>
}
