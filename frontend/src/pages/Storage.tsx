import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { HardDrive } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, Button, Card, CardTitle, Empty, ErrorText, Loaded, Page, Table } from '@/components/ui'
import { api, type User } from '@/lib/api'
import { cn, formatBytes, formatDate } from '@/lib/format'
import { INTEGRITY } from '@/lib/labels'

type Result = {
  disk: { total_bytes: number; free_bytes: number; low: boolean }
  repositories: { device_id: string; device_name: string; logical_bytes: number; physical_bytes: number; uncompressed_bytes: number; integrity: string; integrity_detail: string | null; last_check_at: string | null; last_prune_at: string | null }[]
}

export default function Storage({ user }: { user: User }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const query = useQuery({ queryKey: ['storage'], queryFn: () => api<Result>('/storage') })
  const run = useMutation({ mutationFn: (path: string) => api(path, 'POST'), onSuccess: () => client.invalidateQueries({ queryKey: ['jobs'] }) })
  return (
    <Page title={t('Storage')} description={t('Lo spazio logico è la somma delle versioni come se fossero copie complete. Quello fisico è ciò che occupano davvero, dopo deduplicazione e compressione.')}>
      <Loaded query={query}>{({ disk, repositories }) => {
        const used = (100 * (disk.total_bytes - disk.free_bytes)) / disk.total_bytes
        return (
          <>
            <Card><CardTitle>{t('Volume dei backup')}</CardTitle>
              <div role="meter" aria-label={t('Spazio usato')} aria-valuenow={Math.round(used)} aria-valuemin={0} aria-valuemax={100} className="h-3 overflow-hidden rounded-full bg-raised"><div className={cn('h-full rounded-full', disk.low ? 'bg-bad' : 'bg-primary')} style={{ width: `${used}%` }} /></div>
              <p className="mt-2 text-sm text-muted">{formatBytes(disk.free_bytes)} {t('liberi su')} {formatBytes(disk.total_bytes)}{disk.low && <span className="text-bad">. {t('Spazio insufficiente: i nuovi backup sono sospesi.')}</span>}</p>
            </Card>
            <Card><CardTitle>{t('Repository')}</CardTitle><ErrorText error={run.error} />{run.isSuccess && <p className="mb-3 text-sm text-good">{t('Operazione in coda: seguila nelle attività.')}</p>}
              {!repositories.length ? <Empty icon={HardDrive} title={t('Nessun repository')} /> : (
                <Table head={['Dispositivo', 'Logico', 'Fisico', 'Integrità', 'Ultimo controllo', 'Ultimo recupero spazio', ''].map((h) => t(h))}>{repositories.map((r) => (
                  <tr key={r.device_id}><td className="font-medium">{r.device_name}</td><td>{formatBytes(r.logical_bytes)}</td><td>{formatBytes(r.physical_bytes)}</td><td><Badge value={INTEGRITY[r.integrity]} />{r.integrity_detail && <details className="text-xs text-bad"><summary>{t('Dettagli')}</summary><pre className="max-w-80 whitespace-pre-wrap">{r.integrity_detail}</pre></details>}</td><td className="whitespace-nowrap">{formatDate(r.last_check_at)}</td><td className="whitespace-nowrap">{formatDate(r.last_prune_at)}</td>
                    <td>{user.role !== 'readonly' && <span className="flex gap-2"><Button size="sm" onClick={() => run.mutate(`/devices/${r.device_id}/check?full=true`)}>{t('Controlla')}</Button><Button size="sm" onClick={() => run.mutate(`/devices/${r.device_id}/prune`)}>{t('Libera spazio')}</Button></span>}</td></tr>
                ))}</Table>
              )}</Card>
          </>
        )
      }}</Loaded>
    </Page>
  )
}
