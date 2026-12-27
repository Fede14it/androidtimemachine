import { useQuery } from '@tanstack/react-query'
import { Ban, Phone, PhoneIncoming, PhoneMissed, PhoneOutgoing } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Missing } from '@/components/Missing'
import { Card, Input, Loaded, Page, Table } from '@/components/ui'
import { api, type Backup } from '@/lib/api'
import { formatDate, formatDuration } from '@/lib/format'
import { BackupPicker, useSelection, WithBackup } from '@/lib/selection'

type Call = { number: string | null; name: string | null; date_ms: number; duration_s: number; type: string }
type Result = { included: boolean; reason: string | null; file_id: number | null; total: number; items: Call[] }
const TYPES = {
  incoming: ['Ricevuta', PhoneIncoming], outgoing: ['Effettuata', PhoneOutgoing], missed: ['Persa', PhoneMissed],
  rejected: ['Rifiutata', Ban], blocked: ['Bloccata', Ban],
} as const

function List({ backup }: { backup: Backup }) {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const query = useQuery({ queryKey: ['calls', backup.id], queryFn: () => api<Result>(`/backups/${backup.id}/calls`) })
  return (
    <Card><Loaded query={query}>
      {(data) => data.file_id === null ? <Missing icon={Phone} what="Chiamate" {...data} /> : (
        <><Input className="mb-4 max-w-72" type="search" placeholder={t('Cerca nome o numero')} value={search} onChange={(e) => setSearch(e.target.value)} />
          <Table head={['Tipo', 'Contatto', 'Data', 'Durata'].map((h) => t(h))}>
            {data.items.filter((c) => `${c.name ?? ''} ${c.number ?? ''}`.toLowerCase().includes(search.toLowerCase())).slice(0, 1000).map((c, i) => {
              const [label, Icon] = TYPES[c.type as keyof typeof TYPES] ?? ['Altro', Phone]
              return <tr key={i}><td><span className="flex items-center gap-2"><Icon className="size-4 text-accent" />{t(label)}</span></td><td>{c.name ?? c.number ?? t('Numero privato')}{c.name && <span className="block text-xs text-muted">{c.number}</span>}</td><td className="whitespace-nowrap">{formatDate(c.date_ms)}</td><td>{c.duration_s ? formatDuration(c.duration_s) : '—'}</td></tr>
            })}
          </Table></>
      )}
    </Loaded></Card>
  )
}

export default function Calls() {
  const { t } = useTranslation()
  const selection = useSelection()
  return <Page title={t('Registro chiamate')} action={<BackupPicker selection={selection} />}><WithBackup selection={selection}>{(b) => <List key={b.id} backup={b} />}</WithBackup></Page>
}
