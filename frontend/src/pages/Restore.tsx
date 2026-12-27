import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation } from 'react-router'
import { Badge, Button, Card, CardTitle, Checkbox, ErrorText, Field, Loaded, Page, Select, Table } from '@/components/ui'
import { api, type Backup, type User } from '@/lib/api'
import { formatBytes, formatDate } from '@/lib/format'
import { RESTORE_STATUS } from '@/lib/labels'
import { BackupPicker, useDevices, useSelection, WithBackup } from '@/lib/selection'

type RestoreItem = { id: string; target_device_id: string; paths: string[]; status: string; created_at: string; report: { restored: number; skipped: number; failed: { path: string; error: string }[] } | null }
const DATA_LABELS: Record<string, string> = { 'data/contacts': 'Contatti', 'data/calendar': 'Calendari' }
type Listing = { folders: { name: string; path: string; file_count: number; size: number }[] }

function Wizard({ backup, initial }: { backup: Backup; initial: string[] }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const devices = useDevices()
  const [paths, setPaths] = useState(new Set(initial))
  const [policy, setPolicy] = useState('rename')
  const targets = devices.data?.filter((d) => d.owned && d.status === 'approved') ?? []
  const [chosen, setChosen] = useState('')
  const target = chosen || targets[0]?.id || ''
  const folders = useQuery({
    queryKey: ['restore-folders', backup.id],
    queryFn: async () => (await Promise.all(['storage', 'external', 'data'].map((p) => api<Listing>(`/backups/${backup.id}/files?path=${p}`)))).flatMap((l) => l.folders)
      .filter((f) => !f.path.startsWith('data/') || f.path === 'data/contacts' || f.path === 'data/calendar'),
  })
  const create = useMutation({
    mutationFn: () => api('/restores', 'POST', { backup_id: backup.id, target_device_id: target, paths: [...paths], conflict_policy: policy }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['restores'] }),
  })
  const toggle = (path: string) => setPaths((old) => { const next = new Set(old); if (!next.delete(path)) next.add(path); return next })
  const extra = [...paths].filter((p) => !folders.data?.some((f) => f.path === p))
  if (devices.data && !targets.length) return <Card><p className="text-sm">{t('Nessun telefono approvato a cui inviare i dati.')} <Link className="text-primary underline" to="/devices">{t('Associa il nuovo telefono')}</Link></p></Card>
  return (
    <Card className="space-y-5">
      <Field label={t('1. Telefono di destinazione')}><Select value={target} onChange={(e) => setChosen(e.target.value)}>{targets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</Select></Field>
      <fieldset><legend className="mb-2 text-sm font-medium">{t('2. Cosa ripristinare')}</legend>
        <Loaded query={folders}>{(list) => <div className="grid gap-2 sm:grid-cols-2">{list.map((f) => <Checkbox key={f.path} label={`${DATA_LABELS[f.path] ?? f.name} (${f.file_count} file, ${formatBytes(f.size)})`} checked={paths.has(f.path)} onChange={() => toggle(f.path)} />)}{extra.map((p) => <Checkbox key={p} label={p} checked onChange={() => toggle(p)} />)}</div>}</Loaded>
        <p className="mt-2 text-xs text-muted">{t('Per scegliere singoli file, selezionali in')} <Link className="underline" to={`/files?device=${backup.device_id}&backup=${backup.id}`}>{t('Esplora file')}</Link>.</p>
      </fieldset>
      <Field label={t('3. Se un file esiste già ed è diverso')}><Select value={policy} onChange={(e) => setPolicy(e.target.value)}><option value="rename">{t('Conserva entrambi, rinominando quello ripristinato')}</option><option value="skip">{t('Lascia quello sul telefono')}</option><option value="overwrite">{t('Sostituisci quello sul telefono')}</option></Select></Field>
      {policy === 'overwrite' && <p className="rounded-lg bg-warn/10 px-3 py-2 text-sm text-warn">{t('I file diversi già presenti sul telefono andranno persi.')}</p>}
      <ErrorText error={create.error} />
      {create.isSuccess && <p className="text-sm text-good">{t('Richiesta creata. Apri l’app sul telefono e tocca “Ripristina”.')}</p>}
      <Button variant="primary" disabled={!paths.size || !target || create.isPending} onClick={() => create.mutate()}><RotateCcw />{t('Prepara il ripristino')}</Button>
    </Card>
  )
}

export default function Restore({ user }: { user: User }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const selection = useSelection()
  const devices = useDevices()
  const initial = (useLocation().state as { paths?: string[] } | null)?.paths ?? []
  const restores = useQuery({ queryKey: ['restores'], queryFn: () => api<RestoreItem[]>('/restores'), refetchInterval: 10_000 })
  const cancel = useMutation({ mutationFn: (id: string) => api(`/restores/${id}/cancel`, 'POST'), onSuccess: () => client.invalidateQueries({ queryKey: ['restores'] }) })
  return (
    <Page title={t('Ripristino')} description={t('Invia i file di un backup a un telefono associato. Il telefono verifica ogni file e non sovrascrive nulla senza il tuo consenso.')} action={<BackupPicker selection={selection} />}>
      {user.role !== 'readonly' && <WithBackup selection={selection}>{(b) => <Wizard key={b.id} backup={b} initial={initial} />}</WithBackup>}
      <Card><CardTitle>{t('Richieste')}</CardTitle><ErrorText error={cancel.error} />
        <Loaded query={restores}>{(list) => !list.length ? <p className="text-sm text-muted">{t('Nessun ripristino richiesto.')}</p> : (
          <Table head={['Data', 'Telefono', 'Selezione', 'Stato', 'Esito', ''].map((h) => t(h))}>{list.map((r) => (
            <tr key={r.id}><td className="whitespace-nowrap">{formatDate(r.created_at)}</td><td>{devices.data?.find((d) => d.id === r.target_device_id)?.name}</td><td className="max-w-72 break-all">{r.paths.slice(0, 3).join(', ')}{r.paths.length > 3 && ` +${r.paths.length - 3}`}</td><td><Badge value={RESTORE_STATUS[r.status]} /></td>
              <td>{r.report ? <>{r.report.restored} {t('ripristinati')}, {r.report.skipped} {t('saltati')}{r.report.failed.length > 0 && <details><summary className="text-bad">{r.report.failed.length} {t('non riusciti')}</summary>{r.report.failed.map((f) => <p key={f.path} className="break-all">{f.path}: {f.error}</p>)}</details>}</> : '—'}</td>
              <td>{['pending', 'running'].includes(r.status) && user.role !== 'readonly' && <Button size="sm" variant="ghost" onClick={() => cancel.mutate(r.id)}>{t('Annulla')}</Button>}</td></tr>
          ))}</Table>
        )}</Loaded></Card>
    </Page>
  )
}
