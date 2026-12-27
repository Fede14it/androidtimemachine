import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Camera, Download, FileUp, MonitorSmartphone, Play, Plus, Power, RefreshCw, RotateCcw, Trash2, Undo2 } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import { PhoneScreen } from '@/components/PhoneScreen'
import { Badge, Button, Card, Checkbox, Empty, ErrorText, Field, Input, Loaded, Modal, Page, Select } from '@/components/ui'
import { api, apiUpload, downloadBlob, type Backup, type User } from '@/lib/api'
import { formatBytes, formatDate } from '@/lib/format'
import { VIRTUAL_PARTS, VIRTUAL_STATUS, VIRTUAL_STEP } from '@/lib/labels'
import { BackupPicker, useSelection, WithBackup } from '@/lib/selection'

type Part = { expected: number; recovered: number; error?: string; apps?: { package: string; label: string | null; outcome: string }[] }
type Phone = {
  id: string; name: string; network: boolean; folders: string[] | null; created_at: string; expires_at: string | null; backup_at: string
  device_name: string; status: string; step: string | null; error: string | null; snapshots: string[]
  report: Record<string, Part> | null
}
type Listing = { available: boolean; reason: string | null; service: { max_running: number; idle_minutes: number; max_files_bytes: number } | null; phones: Phone[] }

const OUTCOMES: Record<string, string> = {
  apk_not_in_backup: 'APK non presente nel backup', incompatible_architecture: 'non compatibile con il telefono virtuale',
  installation_refused: 'installazione rifiutata da Android',
}

type Folder = { name: string; size: number; file_count: number }

/** The smallest folders that fit together: a phone full of videos would not. */
function fitting(folders: Folder[], room: number): string[] {
  const chosen: string[] = []
  for (const folder of [...folders].sort((a, b) => a.size - b.size)) {
    room -= folder.size
    if (room < 0) break
    chosen.push(folder.name)
  }
  return chosen
}

function FolderChoice({ folders, chosen, room, onChange }: { folders: Folder[]; chosen: string[]; room: number; onChange: (names: string[]) => void }) {
  const { t } = useTranslation()
  const total = folders.filter((f) => chosen.includes(f.name)).reduce((sum, f) => sum + f.size, 0)
  return (
    <fieldset className="space-y-2 text-sm">
      <legend className="mb-2 font-medium">{t('Cartelle da copiare')}</legend>
      <div className="max-h-48 space-y-1 overflow-y-auto">{folders.map((folder) => <div key={folder.name} className="flex items-center justify-between gap-4"><Checkbox label={folder.name} checked={chosen.includes(folder.name)} onChange={(e) => onChange(e.target.checked ? [...chosen, folder.name] : chosen.filter((name) => name !== folder.name))} /><span className="text-xs text-muted">{formatBytes(folder.size)}</span></div>)}</div>
      <p className={total > room ? 'text-bad' : 'text-muted'}>{formatBytes(total)} {t('scelti, spazio per')} {formatBytes(room)}. {t('Le altre cartelle restano consultabili nel backup.')}</p>
    </fieldset>
  )
}

function Create({ backup, room, onDone }: { backup: Backup; room: number; onDone: () => void }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [kind, setKind] = useState('historical')
  const [name, setName] = useState(t('Recupero storico'))
  const [hours, setHours] = useState(24)
  const [network, setNetwork] = useState(false)
  const storage = useQuery({ queryKey: ['files', backup.id, 'storage-folders'], queryFn: () => api<{ folders: Folder[] }>(`/backups/${backup.id}/files?path=storage&limit=1`) })
  const folders = storage.data?.folders ?? []
  const [picked, setPicked] = useState<{ backup: string; names: string[] } | null>(null)
  const chosen = picked?.backup === backup.id ? picked.names : fitting(folders, room)
  const tooLarge = folders.filter((f) => chosen.includes(f.name)).reduce((sum, f) => sum + f.size, 0) > room
  const choose = (value: string) => {
    setKind(value)
    setName(t(value === 'historical' ? 'Recupero storico' : 'Telefono di emergenza'))
    setNetwork(value === 'emergency')
  }
  const create = useMutation({
    mutationFn: () => api('/virtual', 'POST', { backup_id: backup.id, name, network, folders: chosen.length === folders.length ? null : chosen, expires_hours: kind === 'historical' ? hours : null }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['virtual'] }).then(onDone),
  })
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); create.mutate() }}>
      <Field label={t('Tipo')} hint={t(kind === 'historical' ? 'Per guardare com’era il telefono: si elimina da solo alla scadenza.' : 'Resta finché non lo elimini e conserva ciò che fai al suo interno.')}>
        <Select value={kind} onChange={(e) => choose(e.target.value)}><option value="historical">{t('Recupero storico')}</option><option value="emergency">{t('Telefono di emergenza')}</option></Select>
      </Field>
      <Field label={t('Nome')}><Input required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} /></Field>
      {kind === 'historical' && <Field label={t('Durata')}><Select value={hours} onChange={(e) => setHours(Number(e.target.value))}>{[[4, '4 ore'], [24, '1 giorno'], [72, '3 giorni'], [168, '7 giorni']].map(([v, l]) => <option key={v} value={v}>{t(l as string)}</option>)}</Select></Field>}
      {!!folders.length && <FolderChoice folders={folders} chosen={chosen} room={room} onChange={(names) => setPicked({ backup: backup.id, names })} />}
      <Checkbox label={t('Collega a Internet')} checked={network} onChange={(e) => setNetwork(e.target.checked)} />
      <p className="text-xs text-muted">{t(network ? 'Le applicazioni reinstallate potranno contattare i loro server e la tua rete.' : 'Il telefono virtuale non potrà raggiungere nessuna rete.')}</p>
      <p className="rounded-lg bg-raised px-3 py-2 text-sm">{t('Non è una copia del telefono: è un Android pulito con file, contatti, chiamate, SMS e applicazioni del backup. Account, password e dati privati delle applicazioni non ci sono. La preparazione richiede alcuni minuti.')}</p>
      <ErrorText error={storage.error ?? create.error} />
      <Button type="submit" variant="primary" disabled={create.isPending || !storage.data || tooLarge}><Play />{t('Crea e avvia')}</Button>
    </form>
  )
}

function Report({ report }: { report: Record<string, Part> }) {
  const { t } = useTranslation()
  const apps = report.apps?.apps?.filter((app) => OUTCOMES[app.outcome]) ?? []
  return (
    <div className="space-y-2 text-sm">
      <ul className="space-y-1">{Object.entries(VIRTUAL_PARTS).map(([key, label]) => {
        const part = report[key]
        if (!part) return null
        const complete = !part.error && part.recovered === part.expected
        return <li key={key} className="flex justify-between gap-4"><span>{t(label)}</span><span className={complete ? 'text-good' : 'text-warn'}>{part.error ? t('non riuscito') : `${part.recovered} / ${part.expected}`}</span></li>
      })}</ul>
      {!!apps.length && <details className="text-xs text-muted"><summary>{t('Applicazioni non installate')}</summary>{apps.map((app) => <p key={app.package}>{app.label ?? app.package}: {t(OUTCOMES[app.outcome]!)}</p>)}</details>}
    </div>
  )
}

function SharedFiles({ id }: { id: string }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const path = `/virtual/${id}/files`
  const files = useQuery({ queryKey: ['virtual', id, 'files'], queryFn: () => api<{ name: string; size: number }[]>(path) })
  const upload = useMutation({
    mutationFn: async (chosen: File[]) => { for (const file of chosen) await apiUpload(`${path}/${encodeURIComponent(file.name)}`, file) },
    onSettled: () => client.invalidateQueries({ queryKey: ['virtual', id, 'files'] }),
  })
  const save = useMutation({ mutationFn: (name: string) => downloadBlob(`${path}/${encodeURIComponent(name)}`, name) })
  return (
    <div className="space-y-2 rounded-lg bg-raised p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p>{t('Cartella Download del telefono virtuale')}</p>
        <div className="flex gap-2">
          <Button size="sm" variant="ghost" aria-label={t('Aggiorna l’elenco')} title={t('Aggiorna l’elenco')} onClick={() => void files.refetch()}><RefreshCw /></Button>
          <label className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg border border-line bg-surface px-3 font-medium focus-within:outline-2 [&_svg]:size-4">
            <FileUp />{t(upload.isPending ? 'Invio in corso…' : 'Invia file')}
            <input type="file" multiple className="sr-only" disabled={upload.isPending} onChange={(e) => { upload.mutate([...(e.target.files ?? [])]); e.target.value = '' }} />
          </label>
        </div>
      </div>
      <ErrorText error={files.error ?? upload.error ?? save.error} />
      {files.data?.length === 0 && <p className="text-muted">{t('Nessun file.')}</p>}
      <ul className="max-h-60 overflow-y-auto">{files.data?.map((file) => <li key={file.name} className="flex items-center gap-2"><span className="min-w-0 flex-1 truncate" title={file.name}>{file.name}</span><span className="text-xs text-muted">{formatBytes(file.size)}</span><Button size="sm" variant="ghost" disabled={save.isPending} aria-label={`${t('Scarica')} ${file.name}`} onClick={() => save.mutate(file.name)}><Download /></Button></li>)}</ul>
    </div>
  )
}

function PhoneCard({ phone, idleMinutes }: { phone: Phone; idleMinutes: number }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [watching, setWatching] = useState(false)
  const [confirming, setConfirming] = useState<'delete' | 'refresh' | null>(null)
  const [sharing, setSharing] = useState(false)
  const [snapshot, setSnapshot] = useState('')
  const change = useMutation({
    mutationFn: ({ path, method = 'POST' }: { path: string; method?: string }) => api(`/virtual/${phone.id}${path}`, method),
    onSettled: () => client.invalidateQueries({ queryKey: ['virtual'] }),
  })
  const running = phone.status === 'running'
  const visible = running || phone.status === 'recovering'
  const busy = change.isPending || !!phone.step
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="font-semibold">{phone.name}</h2><p className="text-sm text-muted">{phone.device_name}, {t('backup del')} {formatDate(phone.backup_at)}</p></div>
        <div className="flex flex-wrap gap-2"><Badge value={VIRTUAL_STATUS[phone.status]} /><Badge value={phone.network ? ['Con Internet', 'warn'] : ['Senza rete', 'good']} /></div>
      </div>
      {phone.step && <p role="status" className="mt-3 text-sm">{t(VIRTUAL_STEP[phone.step] ?? 'Preparazione')}…</p>}
      {phone.error && <p className="mt-3 rounded-lg bg-bad/10 px-3 py-2 text-sm text-bad">{phone.error}</p>}
      <div className="mt-4 grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,1fr)_auto]">
        <div className="space-y-4">
          <p className="text-sm text-muted">{phone.expires_at ? `${t('Si elimina il')} ${formatDate(phone.expires_at)}` : t('Resta finché non lo elimini.')}{idleMinutes > 0 && <> {t('Si spegne se nessuno guarda lo schermo per')} {idleMinutes} {t('minuti')}.</>}</p>
          {phone.folders && <p className="text-sm text-muted">{t('Cartelle copiate')}: {phone.folders.join(', ') || t('nessuna')}.</p>}
          {phone.report && <Report report={phone.report} />}
          <div className="flex flex-wrap gap-2">
            {visible && <Button variant="primary" onClick={() => setWatching(!watching)}><MonitorSmartphone />{t(watching ? 'Nascondi lo schermo' : 'Mostra lo schermo')}</Button>}
            {phone.status === 'stopped' && <Button variant="primary" disabled={busy} onClick={() => change.mutate({ path: '/start' })}><Play />{t('Accendi')}</Button>}
            {running && <Button disabled={busy} onClick={() => change.mutate({ path: '/stop' })}><Power />{t('Spegni')}</Button>}
            {running && <Button disabled={busy} onClick={() => change.mutate({ path: '/restart' })}><RotateCcw />{t('Riavvia')}</Button>}
            {running && <Button disabled={busy} aria-expanded={sharing} onClick={() => setSharing(!sharing)}><FileUp />{t('Scambia file')}</Button>}
            {running && !phone.expires_at && <Button disabled={busy} onClick={() => setConfirming('refresh')}><RefreshCw />{t('Aggiorna i file')}</Button>}
            <Button variant="danger" disabled={busy && running} onClick={() => setConfirming('delete')}><Trash2 />{t('Elimina')}</Button>
          </div>
          {sharing && running && <SharedFiles id={phone.id} />}
          {confirming === 'refresh' && <div className="space-y-2 rounded-lg bg-raised p-3 text-sm"><p>{t('Copia nel telefono virtuale i file dell’ultimo backup. Quelli con lo stesso percorso vengono sostituiti; applicazioni, account e contatti restano come sono.')}</p><div className="flex gap-2"><Button variant="primary" disabled={busy} onClick={() => { change.mutate({ path: '/refresh' }); setConfirming(null) }}>{t('Aggiorna i file')}</Button><Button onClick={() => setConfirming(null)}>{t('Annulla')}</Button></div></div>}
          {confirming === 'delete' && <div className="space-y-2 rounded-lg bg-bad/10 p-3 text-sm"><p>{t('Il telefono virtuale e ciò che contiene andranno persi. Il backup non cambia.')}</p><div className="flex gap-2"><Button variant="danger" disabled={change.isPending} onClick={() => change.mutate({ path: '', method: 'DELETE' })}>{t('Elimina definitivamente')}</Button><Button onClick={() => setConfirming(null)}>{t('Annulla')}</Button></div></div>}
          {running && (
            <div className="space-y-2">
              <p className="text-sm font-medium">{t('Snapshot')}</p>
              {phone.snapshots.map((name) => <div key={name} className="flex items-center gap-2 text-sm"><span className="flex-1">{name}</span><Button size="sm" disabled={busy} onClick={() => change.mutate({ path: `/snapshots/${name}/load` })}><Undo2 />{t('Torna qui')}</Button><Button size="sm" variant="ghost" disabled={busy} aria-label={`${t('Elimina')} ${name}`} onClick={() => change.mutate({ path: `/snapshots/${name}/delete` })}><Trash2 /></Button></div>)}
              <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); change.mutate({ path: `/snapshots/${snapshot}/save` }); setSnapshot('') }}>
                <Input required aria-label={t('Nome dello snapshot')} placeholder="prima-delle-prove" pattern="[a-z0-9][a-z0-9\-]{0,39}" title={t('Lettere minuscole, cifre e trattini')} value={snapshot} onChange={(e) => setSnapshot(e.target.value)} />
                <Button type="submit" disabled={busy}><Camera />{t('Salva')}</Button>
              </form>
            </div>
          )}
          <ErrorText error={change.error} />
        </div>
        {watching && visible && <PhoneScreen id={phone.id} />}
      </div>
    </Card>
  )
}

const REASONS: Record<string, [string, string]> = {
  not_configured: ['I telefoni virtuali non sono configurati', 'Serve una macchina separata con KVM: la guida è in docs/VIRTUAL_RECOVERY.md. Senza, puoi comunque consultare, scaricare e ripristinare tutti i dati.'],
  unreachable: ['Il servizio dei telefoni virtuali non risponde', 'Controlla che la macchina dedicata sia accesa e raggiungibile dal server.'],
}

export default function Virtual({ user }: { user: User }) {
  const { t } = useTranslation()
  const selection = useSelection()
  const [params] = useSearchParams()
  const [creating, setCreating] = useState(params.has('backup'))
  const listing = useQuery({ queryKey: ['virtual'], queryFn: () => api<Listing>('/virtual'), refetchInterval: 3000 })
  const canCreate = !!listing.data?.available && user.role !== 'readonly'
  return (
    <Page
      title={t('Ambienti virtuali')} description={t('Un Android pulito con i dati di un backup, da usare nel browser.')}
      action={canCreate && <Button variant="primary" onClick={() => setCreating(true)}><Plus />{t('Nuovo telefono virtuale')}</Button>}
    >
      <Loaded query={listing}>{(data) => <>
        {data.reason && <Card><Empty icon={MonitorSmartphone} title={t(REASONS[data.reason]![0])}><p>{t(REASONS[data.reason]![1])}</p></Empty></Card>}
        {data.available && !data.phones.length && <Card><Empty icon={MonitorSmartphone} title={t('Nessun telefono virtuale')}>{t('Creane uno per rivedere un backup come su un telefono.')}</Empty></Card>}
        {data.phones.map((phone) => <PhoneCard key={phone.id} phone={phone} idleMinutes={data.service?.idle_minutes ?? 0} />)}
      </>}</Loaded>
      <Modal open={creating && canCreate} onClose={() => setCreating(false)} title={t('Nuovo telefono virtuale')}>
        <div className="space-y-4"><BackupPicker selection={selection} /><WithBackup selection={selection}>{(backup) => <Create backup={backup} room={listing.data?.service?.max_files_bytes ?? 0} onDone={() => setCreating(false)} />}</WithBackup></div>
      </Modal>
    </Page>
  )
}
