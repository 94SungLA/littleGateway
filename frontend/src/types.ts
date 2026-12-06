export type Language = 'en' | 'zh-Hant'
export type Theme = 'dark' | 'light' | 'system'
export type HealthState = 'healthy' | 'degraded' | 'offline' | 'unknown'
export type Health = { status: HealthState; checks: Record<string, HealthState>; campus_targets: Record<string, HealthState>; campus_configured: boolean }
export type Usage = { used: number; total: number; percent: number }
export type Rate = { rx_bps: number; tx_bps: number }
export type Point = { at: number; rx_bps: number | null; tx_bps: number | null }
export type Power = { mask: string; current: string[]; historical: string[] }
export type Metrics = {
  at: number | null; cpu_percent?: number; memory?: Usage; storage?: Usage; swap?: Usage; load?: number[];
  boot_time?: number; uptime_seconds?: number; temperature_c?: number | null; power?: Power | null;
  ethernet: { link?: boolean | null; speed_mbps?: number | null; duplex?: string | null };
  rates: Record<string, Rate>; health: Health; vpn: { backend_state?: string | null; online?: boolean | null; ips?: string[] | null }
}
export type Status = Metrics & {
  role: 'admin' | 'viewer'; login: string; development: boolean; display_name: string; dashboard_notifications: boolean;
  primary_interface: string; ethernet_interface: string; vpn_interface: string; controls_enabled: boolean
}
export type System = {
  model?: string | null; architecture?: string; cores?: number | null; frequency_mhz?: number | null; os?: string;
  kernel?: string; hostname?: string; services: Record<string, { ActiveState?: string; UnitFileState?: string } | null>
}
export type NIC = {
  name: string; ipv4: { address: string; netmask: string | null }[]; ipv6: { address: string; netmask: string | null }[];
  mac: string | null; mtu: number | null; up: boolean | null; speed_mbps: number | null; duplex: string | null;
  counters: Record<string, number> | null; rates: Rate | null
}
export type Route = { family: string; dst?: string; gateway?: string; dev?: string; table?: string | number; protocol?: string; metric?: number }
export type Network = {
  interfaces: NIC[]; routes: Route[] | null; dhcp: Record<string, string> | null;
  default_routes: Route[] | null; ethernet_interface: string; forwarding: boolean | null
}
export type Peer = {
  id?: string; hostname?: string; dns_name?: string; ips?: string[] | null; online?: boolean | null;
  active?: boolean; os?: string; connection?: string | null; derp?: string | null; rx?: number | null; tx?: number | null
}
export type VPN = {
  backend_state?: string; hostname?: string; dns_name?: string; cli_ips?: string[]; ips?: string[] | null; online?: boolean | null;
  version?: string; warnings?: string[] | null; rx?: number | null; tx?: number | null; accept_dns?: boolean | null;
  magic_dns?: boolean | null; dns_resolvers?: string[] | null; using_exit_node?: boolean | null; advertises_exit_node?: boolean | null;
  ip_forwarding?: boolean | null; exit_node?: { TailscaleIPs?: string[]; Online?: boolean } | null;
  netcheck?: { preferred_derp?: number; udp?: boolean; derp_latency_ms: Record<string, number> } | null
}
export type Routes = { advertised_routes: string[] | null; approved_routes: string[] | null; route_approval_source: string | null }
export type Period = { period: string; rx: number; tx: number }
export type Traffic = { interface: string; range: string; points: Point[]; daily: Period[]; monthly: Period[] }
export type Event = { id?: number | string; at: number; source: string; level: string; message: string; actor?: string | null }
export type Logs = { entries: Event[]; available_sources: string[] }
export type Target = { id: string; label: string; host: string; tests: string[]; campus: boolean }
export type Preferences = {
  display_name: string; language: Language; theme: Theme; interval_seconds: number; retention_days: number;
  thresholds: Record<'cpu_percent' | 'memory_percent' | 'storage_percent' | 'temperature_c', number>;
  dashboard_notifications: boolean
}
export type Settings = { preferences: Preferences; targets: Target[]; internet_probe: string | null; dns_probe: string | null; controls_enabled: boolean; role: 'admin' | 'viewer' }
export type Diagnostic = { status: 'passed' | 'failed' | 'timeout' | 'unavailable'; output: string; duration_ms: number; truncated: boolean }
