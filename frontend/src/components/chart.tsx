import { useId } from 'react'
import { ArrowDownLeft, ArrowUpRight } from 'lucide-react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Language, Point } from '@/types'
import type { Translate } from '@/i18n'
import { bytes } from '@/utils'
import { Empty } from './common'

export function TrafficChart({ points, t, language, duration = 60 }: {
  points: Point[]; t: Translate; language: Language; duration?: number
}) {
  const id = useId()
  if (!points.length) return <Empty text={t(duration <= 60 ? 'Waiting for traffic samples' : 'No traffic recorded in this range')} />
  const axisTime = (value: number) => new Intl.DateTimeFormat(language, duration > 86400
    ? { month: 'short', day: 'numeric' }
    : { hour: '2-digit', minute: '2-digit', ...(duration <= 60 ? { second: '2-digit' } : {}) }).format(new Date(value * 1000))
  const end = points[points.length - 1].at
  const start = end - duration
  const visible = points.filter(point => point.at >= start)
  return <div className="chart-block">
    <div className="chart-legend"><span><ArrowDownLeft size={14} className="download-color" />{t('Download')}</span><span><ArrowUpRight size={14} className="upload-color" />{t('Upload')}</span></div>
    <div className="chart-frame" aria-label={t('Network throughput')}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={visible} margin={{ top: 8, left: 0, right: 16, bottom: 0 }}>
          <defs>
            <linearGradient id={`${id}-rx`} x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="var(--accent)" stopOpacity={0.29} /><stop offset="95%" stopColor="var(--accent)" stopOpacity={0.015} /></linearGradient>
            <linearGradient id={`${id}-tx`} x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="var(--blue)" stopOpacity={0.23} /><stop offset="95%" stopColor="var(--blue)" stopOpacity={0.015} /></linearGradient>
          </defs>
          <CartesianGrid stroke="var(--line)" strokeDasharray="4 4" vertical={false} />
          <XAxis dataKey="at" type="number" domain={[start, end]} tickCount={5} tick={{ fill: "var(--muted)", fontSize: 10 }} tickFormatter={axisTime} tickLine={false} axisLine={false} minTickGap={24} />
          <YAxis tickFormatter={value => bytes(value, true) ?? ''} width={78} tick={{ fill: "var(--muted)", fontSize: 10 }} tickLine={false} axisLine={false} tickCount={5} domain={[0, 'auto']} />
          <Tooltip labelFormatter={value => axisTime(Number(value))} formatter={value => bytes(Number(value), true) ?? '—'} />
          <Area dataKey="rx_bps" name={t('Download')} type="monotone" stroke="var(--accent)" fill={`url(#${id}-rx)`} strokeWidth={2} isAnimationActive={false} dot={visible.length === 1} />
          <Area dataKey="tx_bps" name={t('Upload')} type="monotone" stroke="var(--blue)" fill={`url(#${id}-tx)`} strokeWidth={2} isAnimationActive={false} dot={visible.length === 1} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  </div>
}
