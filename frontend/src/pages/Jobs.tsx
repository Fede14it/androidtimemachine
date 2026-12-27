import { useQuery } from '@tanstack/react-query'
import { Activity } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge, Card, Empty, Loaded, Page, Select, Table } from '@/components/ui'
import { api } from '@/lib/api'
import { formatDate, formatDuration } from '@/lib/format'
import { JOB_KIND, JOB_STATUS } from '@/lib/labels'
import { useDevices } from '@/lib/selection'

type Job = { id: string; kind: string; device_id: string | null; status: string; attempts: number; max_attempts: number; created_at: string; started_at: string | null; finished_at: string | null; error: string | null }

export default function Jobs() {
  const { t } = useTranslation()
  const [status, setStatus] = useState('')
  const devices = useDevices()
  const query = useQuery({ queryKey: ['jobs'], queryFn: () => api<Job[]>('/jobs') })
  return (
    <Page title={t('Attività')} description={t('Operazioni eseguite dal server sui backup.')}>
      <Card>
        <Select aria-label={t('Stato')} className="mb-4 w-auto" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">{t('Tutti gli stati')}</option>{Object.entries(JOB_STATUS).map(([k, [l]]) => <option key={k} value={k}>{t(l)}</option>)}</Select>
        <Loaded query={query}>{(all) => {
          const rows = all.filter((j) => !status || j.status === status)
          if (!rows.length) return <Empty icon={Activity} title={t('Nessuna attività')} />
          return <Table head={['Creata', 'Operazione', 'Dispositivo', 'Stato', 'Durata'].map((h) => t(h))}>{rows.map((j) => (
            <tr key={j.id}><td className="whitespace-nowrap">{formatDate(j.created_at)}</td><td>{t(JOB_KIND[j.kind] ?? j.kind)}{j.error && <details className="text-xs text-bad"><summary>{t('Errore')} ({t('tentativo')} {j.attempts} / {j.max_attempts})</summary><pre className="max-w-xl whitespace-pre-wrap">{j.error}</pre></details>}</td><td>{devices.data?.find((d) => d.id === j.device_id)?.name ?? '—'}</td><td><Badge value={JOB_STATUS[j.status]} /></td><td className="whitespace-nowrap">{j.started_at && j.finished_at ? formatDuration((new Date(j.finished_at).getTime() - new Date(j.started_at).getTime()) / 1000) : '—'}</td></tr>
          ))}</Table>
        }}</Loaded>
      </Card>
    </Page>
  )
}
