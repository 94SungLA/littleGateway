import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function bytes(n?: number | null, rate = false) {
  if (n == null || !Number.isFinite(n)) return null
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB']
  const value = Math.max(0, n)
  const index = value < 1024 ? 0 : Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length - 1)
  const amount = value / 1024 ** index
  return `${amount.toLocaleString(undefined, { maximumFractionDigits: index === 0 ? 0 : 1 })} ${units[index]}${rate ? '/s' : ''}`
}

export function uptime(seconds: number | undefined, language: string) {
  if (seconds == null) return null
  const format = (value: number, unit: Intl.NumberFormatOptions['unit']) =>
    new Intl.NumberFormat(language, { style: 'unit', unit, unitDisplay: 'short' }).format(value)
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  return days ? `${format(days, 'day')} ${format(hours, 'hour')}`
    : hours ? `${format(hours, 'hour')} ${format(Math.floor((seconds % 3600) / 60), 'minute')}`
      : format(Math.floor(seconds / 60), 'minute')
}
