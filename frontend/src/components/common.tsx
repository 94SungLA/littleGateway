import type { ReactNode } from 'react'
import { AlertCircle, CircleMinus, Inbox, RefreshCw } from 'lucide-react'
import { Button } from './ui/button'
import { healthNames, type Translate } from '@/i18n'
import type { HealthState } from '@/types'

export function Value({ children, t }: { children: ReactNode; t: Translate }) {
  return children == null || children === '' ? <span className="muted unavailable">{t('Unavailable')}</span> : <>{children}</>
}

export function Pill({ state, label, t }: { state: HealthState; label?: string; t: Translate }) {
  return <span className={`pill pill-${state}`}><span className="status-dot" />{label ?? t(healthNames[state])}</span>
}

export function BooleanPill({ value, t, labels = ['Enabled', 'Disabled'] }: { value?: boolean | null; t: Translate; labels?: [string, string] }) {
  return <Pill t={t} state={value == null ? 'unknown' : value ? 'healthy' : 'offline'} label={t(value == null ? 'Unavailable' : labels[value ? 0 : 1])} />
}

export function Panel({ title, icon, action, children, className = '' }: {
  title: string; icon?: ReactNode; action?: ReactNode; children: ReactNode; className?: string
}) {
  return <section className={`panel ${className}`}>
    <div className="panel-header"><h2>{icon}{title}</h2>{action}</div>
    {children}
  </section>
}

export function Empty({ text, unavailable = false }: { text: string; unavailable?: boolean }) {
  const Icon = unavailable ? CircleMinus : Inbox
  return <div className="empty"><Icon size={21} /><p>{text}</p></div>
}

export function Skeleton({ t }: { t: Translate }) {
  return <div className="skeleton-grid" aria-busy="true" aria-label={t('Loading')}><div /><div /><div /></div>
}

export function ErrorState({ t, error, retry }: { t: Translate; error: string; retry: () => void }) {
  return <div className="error-state" role="alert"><AlertCircle size={20} />
    <div><strong>{t('Request failed')}</strong><p>{error}</p></div>
    <Button variant="outline" onClick={retry}><RefreshCw size={14} />{t('Try again')}</Button>
  </div>
}

export function QueryState<T>({ query, t, children }: {
  query: { data?: T; error?: string; reload: () => void }; t: Translate; children: (data: T) => ReactNode
}) {
  return <>
    {query.error && <ErrorState t={t} error={query.error} retry={query.reload} />}
    {query.data ? children(query.data) : !query.error && <Skeleton t={t} />}
  </>
}

export function Details({ items, t }: { items: [string, ReactNode][]; t: Translate }) {
  return <dl className="details">{items.map(([name, value]) =>
    <div key={name}><dt>{t(name)}</dt><dd><Value t={t}>{value}</Value></dd></div>)}</dl>
}

export function DataTable({ columns, rows, empty, unavailable = false }: {
  columns: string[]; rows: { key: string; cells: ReactNode[] }[]; empty: string; unavailable?: boolean
}) {
  if (rows.length === 0) return <Empty text={empty} unavailable={unavailable} />
  return <div className="table-scroll" tabIndex={0} aria-label={columns.join(', ')}><table>
    <thead><tr>{columns.map(column => <th key={column} scope="col">{column}</th>)}</tr></thead>
    <tbody>{rows.map(row => <tr key={row.key}>{row.cells.map((cell, index) => <td key={columns[index]}>{cell}</td>)}</tr>)}</tbody>
  </table></div>
}

export function dateTime(value: number | undefined | null, language: string, brief = false) {
  if (value == null) return null
  return new Intl.DateTimeFormat(language, brief ? { timeStyle: 'medium' } : { dateStyle: 'medium', timeStyle: 'medium' }).format(new Date(value * 1000))
}
