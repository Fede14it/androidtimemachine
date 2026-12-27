import { useQuery } from '@tanstack/react-query'
import {
  Activity, AppWindow, Bell, CalendarClock, Contact, DatabaseBackup, FolderOpen, HardDrive, History, Images,
  LayoutDashboard, LogOut, Menu, MessagesSquare, MonitorSmartphone, Moon, Phone, RotateCcw, Settings,
  Smartphone, Sun, X,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { NavLink, useLocation, useSearchParams } from 'react-router'
import { api, logout, type User } from '@/lib/api'
import { cn } from '@/lib/format'
import { Button } from './ui'

const MENU = [
  ['/', 'Dashboard', LayoutDashboard], ['/devices', 'Dispositivi', Smartphone], ['/backups', 'Backup', DatabaseBackup],
  ['/timeline', 'Timeline', History], ['/files', 'Esplora file', FolderOpen], ['/gallery', 'Galleria', Images],
  ['/contacts', 'Contatti', Contact], ['/messages', 'Messaggi', MessagesSquare], ['/calls', 'Registro chiamate', Phone],
  ['/apps', 'Applicazioni', AppWindow], ['/virtual', 'Ambienti virtuali', MonitorSmartphone],
  ['/restore', 'Ripristino', RotateCcw], ['/storage', 'Storage', HardDrive],
  ['/schedules', 'Pianificazioni', CalendarClock], ['/jobs', 'Attività', Activity],
  ['/notifications', 'Notifiche', Bell], ['/settings', 'Impostazioni', Settings],
] as const
// These pages show one backup: moving between them keeps the chosen one.
const KEEP = new Set(['/timeline', '/files', '/gallery', '/contacts', '/messages', '/calls', '/apps', '/restore'])

export function Layout({ user, onSignedOut, children }: { user: User; onSignedOut: () => void; children: ReactNode }) {
  const { t } = useTranslation()
  const { pathname } = useLocation()
  const [params] = useSearchParams()
  const [open, setOpen] = useState(false)
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'))
  const unread = useQuery({
    queryKey: ['notifications', 'unread'], queryFn: () => api<{ unread: number }>('/notifications?limit=1'),
  }).data?.unread
  const toggleTheme = () => {
    document.documentElement.classList.toggle('dark', !dark)
    localStorage.setItem('atm-theme', dark ? 'light' : 'dark')
    setDark(!dark)
  }
  const query = new URLSearchParams()
  for (const key of ['device', 'backup']) if (params.get(key)) query.set(key, params.get(key)!)

  return (
    <div className="min-h-screen lg:pl-60">
      {open && <button aria-label={t('Chiudi menu')} className="fixed inset-0 z-20 bg-black/50 lg:hidden" onClick={() => setOpen(false)} />}
      <aside className={cn('fixed inset-y-0 left-0 z-30 flex w-60 flex-col border-r border-line bg-surface transition-transform lg:visible lg:translate-x-0', !open && 'invisible -translate-x-full')}>
        <div className="flex items-center gap-3 px-4 py-4">
          <img src="/icon.svg" alt="" className="size-9" />
          <span className="flex-1 text-sm leading-tight font-semibold">Android<br />Time Machine</span>
          <button className="lg:hidden" aria-label={t('Chiudi menu')} onClick={() => setOpen(false)}><X className="size-5" /></button>
        </div>
        <nav className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
          {MENU.map(([path, label, Icon]) => (
            <NavLink
              key={path} to={KEEP.has(path) && KEEP.has(pathname) ? `${path}?${query}` : path} end={path === '/'} onClick={() => setOpen(false)}
              className={({ isActive }) => cn('flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-muted transition hover:bg-raised hover:text-text', isActive && 'bg-linear-to-r from-primary/20 to-accent/15 font-medium text-text')}
            >
              <Icon className="size-4" />
              <span className="flex-1">{t(label)}</span>
              {path === '/notifications' && !!unread && <span className="rounded-full bg-bad/15 px-2 text-xs text-bad">{unread}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="flex items-center gap-1 border-t border-line p-3">
          <span className="min-w-0 flex-1 truncate px-1 text-sm">{user.username}</span>
          <Button variant="ghost" size="icon" aria-label={dark ? t('Tema chiaro') : t('Tema scuro')} onClick={toggleTheme}>{dark ? <Sun /> : <Moon />}</Button>
          <Button variant="ghost" size="icon" aria-label={t('Esci')} onClick={() => void logout().finally(onSignedOut)}><LogOut /></Button>
        </div>
      </aside>
      <header className="sticky top-0 z-10 flex items-center gap-3 border-b border-line bg-surface px-4 py-3 lg:hidden">
        <button aria-label={t('Apri menu')} onClick={() => setOpen(true)}><Menu className="size-5" /></button>
        <span className="font-semibold">Android Time Machine</span>
      </header>
      <main className="mx-auto max-w-7xl p-4 sm:p-6 lg:p-8">{children}</main>
    </div>
  )
}
