import { useQuery } from '@tanstack/react-query'
import { DatabaseBackup, Lock } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { BackupDetail } from '@/components/BackupDetail'
import { Badge, Card, Empty, Input, Loaded, Modal, Page, Select, Table } from '@/components/ui'
import { api, type Backup, type User } from '@/lib/api'
import { formatBytes, formatCount, formatDate } from '@/lib/format'
import { BACKUP_STATUS, INTEGRITY } from '@/lib/labels'
import { useDevices } from '@/lib/selection'

export default function Backups({ user }: { user: User }) {
  const { t } = useTranslation()
  const [status, setStatus] = useState('')
  const [text, setText] = useState('')
  const [openId, setOpenId] = useState<string | null>(null)
  const devices = useDevices()
  const query = useQuery({ queryKey: ['backups', 'all'], queryFn: () => api<Backup[]>('/backups') })
  const nameOf = (id: string) => devices.data?.find((device) => device.id === id)?.name ?? ''
  const open = query.data?.find((backup) => backup.id === openId)
  return (
    <Page title={t('Backup')} description={t('Tutti i tentativi, compresi quelli interrotti, non riusciti o eliminati dalla retention.')}>
      <Card>
        <div className="mb-4 flex flex-wrap gap-2">
          <Input className="max-w-60" placeholder={t('Filtra per dispositivo')} value={text} onChange={(e) => setText(e.target.value)} />
          <Select aria-label={t('Stato')} className="w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">{t('Tutti gli stati')}</option>
            {Object.entries(BACKUP_STATUS).map(([key, [label]]) => <option key={key} value={key}>{t(label)}</option>)}
          </Select>
        </div>
        <Loaded query={query}>
          {(all) => {
            const rows = all.filter((b) => (!status || b.status === status) && nameOf(b.device_id).toLowerCase().includes(text.toLowerCase()))
            if (!rows.length) return <Empty icon={DatabaseBackup} title={t('Nessun backup da mostrare')} />
            return (
              <Table head={['Inizio', 'Dispositivo', 'Stato', 'File', 'Dimensione logica', 'Nuovi dati', 'Integrità'].map((h) => t(h))}>
                {rows.map((b) => (
                  <tr key={b.id} className="hover:bg-raised">
                    <td className="whitespace-nowrap"><button className="text-primary" onClick={() => setOpenId(b.id)}>{formatDate(b.started_at)}</button>{b.protected && <Lock aria-label={t('Protetto')} className="ml-2 inline size-3.5 text-accent" />}</td>
                    <td>{nameOf(b.device_id)}</td><td><Badge value={BACKUP_STATUS[b.status]} />{b.partial && <span className="ml-2 text-xs text-muted">{t('Tappa intermedia')}</span>}</td>
                    <td>{formatCount(b.file_count)}</td><td>{formatBytes(b.logical_bytes)}</td><td>{formatBytes(b.stored_bytes)}</td>
                    <td>{b.status === 'published' ? <Badge value={INTEGRITY[b.integrity]} /> : '—'}</td>
                  </tr>
                ))}
              </Table>
            )
          }}
        </Loaded>
      </Card>
      <Modal wide open={!!open} onClose={() => setOpenId(null)} title={open ? `${nameOf(open.device_id)}, ${formatDate(open.started_at)}` : ''}>
        {open && <BackupDetail backup={open} user={user} owned={!!devices.data?.find((d) => d.id === open.device_id)?.owned} />}
      </Modal>
    </Page>
  )
}
