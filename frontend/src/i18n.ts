import type { Language } from './types'

const zh: Record<string, string> = {
  Overview: '總覽', Network: '網路', Tailscale: 'Tailscale', Traffic: '流量', System: '系統',
  Diagnostics: '診斷', Logs: '日誌', Settings: '設定', Monitoring: '監控', Administration: '管理',
  Gateway: '閘道', 'Gateway health': '閘道健康狀態', 'Gateway topology': '閘道網路拓撲',
  'Gateway unavailable': '閘道無法存取', 'Gateway display name': '閘道顯示名稱', 'Health checks': '健康檢查',
  'Network throughput': '網路傳輸速率', 'Recent events': '最近事件', 'Quick actions': '快速操作', 'View logs': '查看日誌',
  'Run diagnostics': '執行診斷', 'Open traffic': '查看流量', 'View all': '查看全部',
  'Live': '即時更新', 'Connecting': '連線中', 'Reconnecting': '重新連線中', 'Last sample': '最後取樣',
  Unavailable: '無法取得', Healthy: '正常', Degraded: '異常', Offline: '離線', Unknown: '未知',
  Online: '在線', Enabled: '啟用', Disabled: '停用', Active: '活躍', Idle: '閒置',
  'No reported issues': '無回報異常', 'Development mode': '開發模式',
  'CPU usage': 'CPU 使用率', 'Memory usage': '記憶體使用率', 'Storage usage': '儲存空間使用率',
  'CPU temperature': 'CPU 溫度', 'Load average': '平均負載', 'Uptime': '運作時間', 'Power supply': '供電狀態',
  'Ethernet link': '乙太網路連線', 'IPv4 forwarding': 'IPv4 轉送', 'DNS resolution': 'DNS 解析',
  'Internet connectivity': '網際網路連線', 'Campus connectivity': '校內連線', 'Campus targets': '校內目標',
  'Not verified': '尚未驗證', 'No targets configured': '尚未設定目標', 'No active throttling flags': '目前無降頻旗標',
  'Undervoltage': '低電壓', 'Frequency cap': '頻率受限', 'Throttling': '降頻', 'Soft temperature limit': '軟性溫度限制',
  'Router address': '閘道位址', 'Interface': '介面', 'Default routes': '預設路由', 'Routing table': '路由表',
  'IPv4 addresses': 'IPv4 位址', 'IPv6 addresses': 'IPv6 位址', 'MAC address': 'MAC 位址', MTU: 'MTU',
  'Link speed': '連線速率', Duplex: '雙工模式', 'DHCP lease': 'DHCP 租約', 'DHCP server': 'DHCP 伺服器',
  'Address': '位址', 'Lease duration': '租約時間', Netmask: '子網路遮罩', 'DNS servers': 'DNS 伺服器',
  'RX bytes': '接收位元組', 'TX bytes': '傳送位元組', 'RX packets': '接收封包', 'TX packets': '傳送封包',
  'RX errors': '接收錯誤', 'TX errors': '傳送錯誤', 'RX drops': '接收丟棄', 'TX drops': '傳送丟棄',
  Destination: '目的地', Family: '位址族', Protocol: '協定', Metric: '計量值', Table: '路由表',
  'Node identity': '節點身分', 'Backend state': '後端狀態', Hostname: '主機名稱', 'DNS name': 'DNS 名稱',
  'Tailscale IPs': 'Tailscale IP', Version: '版本', 'DNS & forwarding': 'DNS 與轉送', 'MagicDNS': 'MagicDNS',
  'Accept DNS': '接受 DNS 設定', 'Exit node in use': '使用出口節點', 'Advertises exit node': '宣告為出口節點',
  'Peer devices': '對等裝置', 'No peers reported': '沒有對等裝置', 'Connection': '連線方式',
  'Direct': '直連', 'DERP': 'DERP', 'Peer relay': '對等節點中繼', Status: '狀態', 'Health warnings': '健康警告',
  'Local advertised routes': '本機宣告路由', 'Control-plane approvals': '控制平面路由核准',
  'No routes advertised': '沒有宣告路由', 'Approval requires an authoritative control-plane source.': '核准狀態需由控制平面的權威來源提供。',
  'Preferred DERP region': '首選 DERP 區域', 'DERP latency': 'DERP 延遲', 'Region': '區域', 'Latency': '延遲',
  'Download': '下載', 'Upload': '上傳', 'Last minute': '最近一分鐘', 'Last hour': '最近一小時',
  'Last 24 hours': '最近 24 小時', 'Last 7 days': '最近七天', 'Last 30 days': '最近三十天',
  'Daily totals': '每日統計', 'Monthly totals': '每月統計', 'Period (UTC)': '期間（UTC）',
  'Traffic is measured per interface. Physical and VPN traffic can overlap.': '流量依介面計算，實體介面和 VPN 流量可能重複。',
  'Waiting for traffic samples': '等待流量樣本', 'No traffic recorded in this range': '此區間沒有流量紀錄',
  'Hardware & operating system': '硬體與作業系統', 'Hardware model': '硬體型號', 'Architecture': '架構',
  'CPU cores': 'CPU 核心數', 'CPU frequency': 'CPU 頻率', 'Operating system': '作業系統', 'Kernel': '核心',
  'Boot time': '開機時間', 'Memory': '記憶體', Swap: '交換空間', 'Storage': '儲存空間',
  'Power & throttling': '供電與降頻', 'Current flags': '目前旗標', 'Historical flags': '歷史旗標',
  'Firmware mask': '韌體旗標遮罩', 'Systemd services': 'Systemd 服務', Service: '服務', 'Unit state': '單元狀態',
  'Test type': '測試類型', 'Authorized target': '授權目標', 'Select a target': '選擇目標', 'Run test': '執行測試',
  'Running test': '診斷執行中', 'Diagnostic output': '診斷輸出', 'Choose a test and run it to see the result.': '選擇並執行測試以查看結果。',
  'No target is authorized for this test.': '此測試沒有已授權目標。', 'Output truncated': '輸出已截斷',
  'DNS lookup': 'DNS 查詢', 'Ping': 'Ping', 'Traceroute': '路由追蹤', 'Tailscale ping': 'Tailscale Ping',
  'Tailscale netcheck': 'Tailscale Netcheck', 'Passed': '通過', 'Failed': '失敗', 'Timed out': '逾時',
  'Search events': '搜尋事件', 'Source': '來源', 'Level': '等級', 'Time': '時間', 'Message': '訊息', Actor: '操作者',
  'All sources': '所有來源', 'All levels': '所有等級', 'Gateway service': '閘道服務', 'Tailscale service': 'Tailscale 服務',
  'System events': '系統事件', 'Health events': '健康事件', 'Administrative actions': '管理操作',
  'Info': '資訊', 'Warning': '警告', 'Error': '錯誤', 'Newest first': '最新優先', 'Oldest first': '最早優先',
  'No matching events': '沒有符合的事件', 'From date': '起始日期', 'Through date': '結束日期',
  'Display preferences': '顯示偏好', Language: '語言', Theme: '主題', Dark: '深色', Light: '淺色',
  'System theme': '跟隨系統', 'Monitoring and retention': '監控與保留', 'Sample interval (s)': '取樣間隔（秒）',
  'Retention (days)': '保留天數', 'Alert thresholds': '警示門檻', 'Notifications': '通知',
  'Show health warnings in the dashboard': '在儀表板顯示健康警告', 'Authorized diagnostic targets': '授權診斷目標',
  'Targets are managed in the gateway configuration file.': '在閘道設定檔中管理診斷目標。',
  'Allowed tests': '允許的測試', 'Version information': '版本資訊', 'API schema': 'API 規格',
  'Save settings': '儲存設定', 'Settings saved': '設定已儲存', 'Saving': '儲存中', 'Viewer access': '檢視者權限',
  'Administrator access is required.': '需要管理員權限。', 'Privileged controls': '特權操作',
  'Reboot device': '重新開機', 'Restart VPN': '重新啟動 VPN', 'Controls are disabled on this gateway.': '此閘道已停用特權操作。',
  'This operation briefly interrupts remote access.': '這項操作會暫時中斷遠端連線。', 'Confirmation phrase': '確認字串',
  'Confirm operation': '確認操作', 'Control request accepted': '已接受操作請求', Cancel: '取消', Close: '關閉',
  'Open sidebar': '展開側邊欄', 'Collapse sidebar': '收合側邊欄', 'Toggle appearance': '切換外觀',
  'Try again': '重試', 'Loading': '載入中', 'Request failed': '請求失敗',
  'No routing entries': '沒有路由紀錄', 'No interfaces were reported': '沒有提供網路介面資料',
  'No recorded throttling flags': '沒有降頻旗標紀錄', 'Default gateway': '預設閘道',
  'Live rate': '即時速率', 'Control-plane approvals unavailable': '無法取得控制平面核准狀態',
  'No interfaces selected': '未選擇介面', 'Gateway notifications': '閘道通知', 'Other checks unavailable': '其他檢查無法取得',
  'Direct LAN access': '區域網路直連', 'VPN overlay': 'VPN 疊加網路', 'Route information': '路由資訊',
}

export function translator(language: Language) {
  return (text: string) => language === 'zh-Hant' ? (zh[text] ?? text) : text
}

export type Translate = ReturnType<typeof translator>
export const healthNames = { healthy: 'Healthy', degraded: 'Degraded', offline: 'Offline', unknown: 'Unknown' }
export const checkNames: Record<string, string> = {
  ethernet: 'Ethernet link', tailscale: 'Tailscale', forwarding: 'IPv4 forwarding', dns: 'DNS resolution',
  internet: 'Internet connectivity', power: 'Power supply', campus: 'Campus connectivity',
  cpu: 'CPU usage', memory: 'Memory usage', storage: 'Storage usage', temperature: 'CPU temperature',
}
export const flagNames: Record<string, string> = {
  undervoltage: 'Undervoltage', frequency_capped: 'Frequency cap', throttled: 'Throttling', soft_temp_limit: 'Soft temperature limit',
}
export const logNames: Record<string, string> = {
  gateway: 'Gateway service', tailscale: 'Tailscale service', system: 'System events', audit: 'Administrative actions', health: 'Health events',
  info: 'Info', warning: 'Warning', error: 'Error',
}
export const diagnosticNames: Record<string, string> = {
  internet: 'Internet connectivity', dns: 'DNS lookup', ping: 'Ping', traceroute: 'Traceroute',
  tailscale_ping: 'Tailscale ping', netcheck: 'Tailscale netcheck', ethernet: 'Ethernet link',
  forwarding: 'IPv4 forwarding', campus: 'Campus connectivity',
}
