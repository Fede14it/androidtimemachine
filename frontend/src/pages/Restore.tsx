import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation } from 'react-router'
import { Badge, Button, Card, CardTitle, Checkbox, ErrorText, Field, Loaded, Page, Select, Table } from '@/components/ui'
import { api, type Backup, type ChatCopies, type User } from '@/lib/api'
import { formatBytes, formatDate } from '@/lib/format'
import { RESTORE_STATUS, type Tone } from '@/lib/labels'
import { ChatSteps } from '@/components/ChatSteps'
import { WirelessPairing } from '@/components/WirelessPairing'
import { BackupPicker, useDevices, useSelection, WithBackup } from '@/lib/selection'

type RestoreItem = { id: string; target_device_id: string; paths: string[]; status: string; created_at: string; report: Report | null }
type Report = {
  restored: number; skipped: number; failed: { path: string; error: string }[]
  apps?: { package: string; state: string; detail: string; source?: string }[]
  messages?: { state: string; imported: number; already_present: number; left_out: number; detail: string } | null
}
type Choice = { path: string; paths?: string[]; label: string; file_count: number; size: number }
type Listing = { folders: { name: string; path: string; file_count: number; size: number }[]; files: { path: string; size: number }[] }
const MESSAGES = 'data/messages/messages.json'
const CHATS = /^storage\/Android\/media\/com\.whatsapp[^/]*\/([^/]+)\/(Databases|Backups)$/
const LABELS: Record<string, string> = { 'data/contacts': 'Contatti', 'data/calendar': 'Calendari', [MESSAGES]: 'SMS', apks: 'Applicazioni' }
const pathLabel = (path: string) => LABELS[path] ?? (CHATS.test(path) ? path.replace(CHATS, (_, app: string, part: string) => part === 'Databases' ? `Chat di ${app}` : `Impostazioni di ${app}`) : path.startsWith('apks/') ? path.slice(5) : path.startsWith('play/') ? `${path.slice(5)} (Play Store)` : path)
const APP_STATE: Record<string, [string, Tone]> = {
  waiting: ['Da confermare sul telefono', 'warn'], installed: ['Installata', 'good'], already_installed: ['Già presente', 'muted'],
  failed: ['Non installata', 'bad'], discarded: ['Scartata', 'muted'],
}
const MESSAGES_STATE: Record<string, [string, Tone]> = {
  waiting: ['Da confermare sul telefono', 'warn'], imported: ['Importati', 'good'], failed: ['Non importati', 'bad'], discarded: ['Scartati', 'muted'],
}

function Outcome({ report }: { report: Report }) {
  const { t } = useTranslation()
  const { apps = [], messages } = report
  const files = report.restored + report.skipped + report.failed.length > 0 || (!apps.length && !messages)
  return (
    <div className="space-y-1">
      {files && <p>{report.restored} {t('ripristinati')}, {report.skipped} {t('saltati')}</p>}
      {report.failed.length > 0 && <details><summary className="text-bad">{report.failed.length} {t('non riusciti')}</summary>{report.failed.map((f) => <p key={f.path} className="break-all">{f.path}: {f.error}</p>)}</details>}
      {apps.length > 0 && <details open={apps.length < 6}><summary>{t('App')}: {apps.filter((a) => a.state === 'installed').length} {t('installate su')} {apps.length}</summary>
        {apps.map((a) => <p key={a.package} className="mt-1 break-all"><Badge value={a.source === 'play' && a.state === 'waiting' ? ['Da installare dal Play Store', 'warn'] : APP_STATE[a.state]} /> {a.package}{a.detail && `: ${a.detail}`}</p>)}</details>}
      {messages && <p>SMS: <Badge value={MESSAGES_STATE[messages.state]} /> {messages.state === 'imported' && `${messages.imported} ${t('importati')}, ${messages.already_present} ${t('già presenti')}, ${messages.left_out} ${t('non importabili')}`}{messages.detail && ` ${messages.detail}`}</p>}
    </div>
  )
}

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
    queryFn: async (): Promise<Choice[]> => {
      const list = (path: string) => api<Listing>(`/backups/${backup.id}/files?path=${path}`)
      const chats = api<ChatCopies>(`/backups/${backup.id}/whatsapp`)
      const [root, messages, ...parents] = await Promise.all(['', 'data/messages', 'storage', 'external', 'data'].map(list))
      const folders = parents.flatMap((parent) => parent.folders).filter((f) => !f.path.startsWith('data/') || f.path in LABELS)
      return [
        ...folders.map((f) => ({ ...f, label: LABELS[f.path] ?? f.name })),
        ...messages!.files.filter((f) => f.path === MESSAGES).map((f) => ({ ...f, label: 'SMS', file_count: 1 })),
        ...root!.folders.filter((f) => f.path === 'apks').map((f) => ({ ...f, label: 'Applicazioni' })),
        ...(await chats).copies.map((c) => ({ path: c.paths[0]!, paths: c.paths, label: `Chat di ${c.label}`, file_count: c.file_count, size: c.size })),
      ]
    },
  })
  const create = useMutation({
    mutationFn: () => api('/restores', 'POST', { backup_id: backup.id, target_device_id: target, paths: [...paths], conflict_policy: policy }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['restores'] }),
  })
  const parts = (choice: Choice) => choice.paths ?? [choice.path]
  const isChosen = (choice: Choice) => parts(choice).every((p) => paths.has(p))
  const toggle = (choice: Choice) => setPaths((old) => {
    const next = new Set(old)
    for (const path of parts(choice)) if (isChosen(choice)) next.delete(path); else next.add(path)
    return next
  })
  const extra = [...paths].filter((p) => !folders.data?.some((f) => parts(f).includes(p)))
  const chats = folders.data?.some((f) => f.paths && parts(f).some((p) => paths.has(p)))
  if (devices.data && !targets.length) return <Card><p className="text-sm">{t('Nessun telefono approvato a cui inviare i dati.')} <Link className="text-primary underline" to="/devices">{t('Associa il nuovo telefono')}</Link></p></Card>
  return (
    <Card className="space-y-5">
      <Field label={t('1. Telefono di destinazione')}><Select value={target} onChange={(e) => setChosen(e.target.value)}>{targets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</Select></Field>
      <fieldset><legend className="mb-2 text-sm font-medium">{t('2. Cosa ripristinare')}</legend>
        <Loaded query={folders}>{(list) => <div className="grid gap-2 sm:grid-cols-2">{list.map((f) => <Checkbox key={f.path} label={`${t(f.label)} (${f.file_count} file, ${formatBytes(f.size)})`} checked={isChosen(f)} onChange={() => toggle(f)} />)}{extra.map((p) => <Checkbox key={p} label={pathLabel(p)} checked onChange={() => setPaths((old) => new Set([...old].filter((other) => other !== p)))} />)}</div>}</Loaded>
        <p className="mt-2 text-xs text-muted">{t('Per scegliere singoli file, selezionali in')} <Link className="underline" to={`/files?device=${backup.device_id}&backup=${backup.id}`}>{t('Esplora file')}</Link>{t(', e le singole app in')} <Link className="underline" to={`/apps?device=${backup.device_id}&backup=${backup.id}`}>{t('Applicazioni')}</Link>.</p>
        {[...paths].some((p) => p === 'apks' || p.startsWith('apks/')) && <p className="mt-2 rounded-lg bg-raised px-3 py-2 text-sm">{t('Android chiederà conferma sul telefono per ogni app, a meno di usare il debug wireless dall’app. Le app tornano senza accessi, chat e impostazioni.')}</p>}
        {[...paths].some((p) => p.startsWith('play/')) && <p className="mt-2 rounded-lg bg-raised px-3 py-2 text-sm">{t('Per le app del Play Store il telefono apre una scheda alla volta e tu tocchi Installa. Arriva la versione più recente, con l’account Google del telefono.')}</p>}
        {paths.has(MESSAGES) && <p className="mt-2 rounded-lg bg-raised px-3 py-2 text-sm">{t('Per importare gli SMS, l’app deve diventare per pochi minuti quella predefinita per i messaggi. Gli MMS restano consultabili nel backup.')}</p>}
        {chats && <ChatSteps />}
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
    <Page title={t('Ripristino')} description={t('Invia file, app e SMS di un backup a un telefono associato. Il telefono verifica ogni file e non sovrascrive nulla senza il tuo consenso.')} action={<BackupPicker selection={selection} />}>
      {user.role !== 'readonly' && <WirelessPairing />}
      {user.role !== 'readonly' && <WithBackup selection={selection}>{(b) => <Wizard key={b.id} backup={b} initial={initial} />}</WithBackup>}
      <Card><CardTitle>{t('Richieste')}</CardTitle><ErrorText error={cancel.error} />
        <Loaded query={restores}>{(list) => !list.length ? <p className="text-sm text-muted">{t('Nessun ripristino richiesto.')}</p> : (
          <Table head={['Data', 'Telefono', 'Selezione', 'Stato', 'Esito', ''].map((h) => t(h))}>{list.map((r) => (
            <tr key={r.id}><td className="whitespace-nowrap">{formatDate(r.created_at)}</td><td>{devices.data?.find((d) => d.id === r.target_device_id)?.name}</td><td className="max-w-72 break-all">{r.paths.slice(0, 3).map((p) => t(pathLabel(p))).join(', ')}{r.paths.length > 3 && ` +${r.paths.length - 3}`}</td><td><Badge value={RESTORE_STATUS[r.status]} /></td>
              <td>{r.report ? <Outcome report={r.report} /> : '—'}</td>
              <td>{['pending', 'running'].includes(r.status) && user.role !== 'readonly' && <Button size="sm" variant="ghost" onClick={() => cancel.mutate(r.id)}>{t('Annulla')}</Button>}</td></tr>
          ))}</Table>
        )}</Loaded></Card>
    </Page>
  )
}
