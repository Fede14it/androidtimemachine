import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs))

const number = new Intl.NumberFormat('it-IT', { maximumFractionDigits: 1 })
const count = new Intl.NumberFormat('it-IT')
const dateTime = new Intl.DateTimeFormat('it-IT', { dateStyle: 'medium', timeStyle: 'short' })
const day = new Intl.DateTimeFormat('it-IT', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
const relative = new Intl.RelativeTimeFormat('it-IT', { numeric: 'auto' })

export const formatCount = (value: number) => count.format(value)
export const formatDate = (value: string | number | null | undefined) =>
  value === null || value === undefined ? '—' : dateTime.format(new Date(value))
export const formatDay = (value: string | number) => day.format(new Date(value))

export function formatBytes(value: number): string {
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB']
  let index = 0
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024
    index++
  }
  return `${number.format(value)} ${units[index]}`
}

export function formatRelative(value: string | null): string {
  if (!value) return 'mai'
  const seconds = (new Date(value).getTime() - Date.now()) / 1000
  for (const [unit, size] of [['day', 86400], ['hour', 3600], ['minute', 60]] as const) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit)
  }
  return 'adesso'
}

export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${Math.max(1, Math.round(seconds))} s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`
  return `${Math.floor(seconds / 3600)} h ${Math.round((seconds % 3600) / 60)} min`
}
