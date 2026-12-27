import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Bell, CheckCheck, Info, OctagonAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button, Card, Empty, Loaded, Page } from '@/components/ui'
import { api } from '@/lib/api'
import { cn, formatDate } from '@/lib/format'

type Item = { id: string; severity: 'info' | 'warning' | 'error'; title: string; body: string; created_at: string; read_at: string | null }
const ICONS = { info: [Info, 'text-primary', 'Informazione'], warning: [AlertTriangle, 'text-warn', 'Avviso'], error: [OctagonAlert, 'text-bad', 'Errore'] } as const

export default function Notifications() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const query = useQuery({ queryKey: ['notifications', 'list'], queryFn: () => api<{ unread: number; items: Item[] }>('/notifications') })
  const read = useMutation({ mutationFn: () => api('/notifications/read', 'POST'), onSuccess: () => client.invalidateQueries({ queryKey: ['notifications'] }) })
  return (
    <Page title={t('Notifiche')} action={!!query.data?.unread && <Button onClick={() => read.mutate()}><CheckCheck />{t('Segna tutte come lette')}</Button>}>
      <Card><Loaded query={query}>{({ items }) => !items.length ? <Empty icon={Bell} title={t('Nessuna notifica')} /> : (
        <ul className="divide-y divide-line">{items.map((n) => {
          const [Icon, color, label] = ICONS[n.severity]
          return <li key={n.id} className="flex gap-3 py-3"><Icon aria-label={t(label)} className={cn('mt-0.5 size-5 shrink-0', color)} /><div className="min-w-0 flex-1"><p className={cn('text-sm', !n.read_at && 'font-semibold')}>{n.title}</p>{n.body && <p className="text-sm break-words text-muted">{n.body}</p>}</div><time className="text-xs whitespace-nowrap text-muted">{formatDate(n.created_at)}</time></li>
        })}</ul>
      )}</Loaded></Card>
    </Page>
  )
}
