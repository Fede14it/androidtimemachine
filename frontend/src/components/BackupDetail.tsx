import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, FolderOpen, GitCompare, Lock, LockOpen, MonitorSmartphone, RotateCcw, ShieldCheck, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { api, downloadZip, type Backup, type User } from '@/lib/api'
import { formatBytes, formatCount, formatDate, formatDuration } from '@/lib/format'
import { BACKUP_STATUS, categoryLabel, INTEGRITY } from '@/lib/labels'
import { Badge, Button, ErrorText, Field, Loaded, Modal, Select } from './ui'

type Diff = {
  added: number; modified: number; deleted: number; renamed: number; truncated: boolean
  items: { path: string; change: string; renamed_from: string | null; size: number; previous_size: number | null }[]
  apps_added: string[]; apps_removed: string[]; apps_updated: { package: string; from: string; to: string }[]
}
const CHANGES: Record<string, [string, 'good' | 'info' | 'bad' | 'muted']> = {
  added: ['Aggiunto', 'good'], modified: ['Modificato', 'info'], deleted: ['Eliminato', 'bad'], renamed: ['Spostato', 'muted'],
}

function CompareDialog({ backup, onClose }: { backup: Backup; onClose: () => void }) {
  const { t } = useTranslation()
  const others = useQuery({
    queryKey: ['backups', 'published', backup.device_id],
    queryFn: () => api<Backup[]>(`/backups?device_id=${backup.device_id}&published_only=true&limit=2000`),
  })
  const [chosen, setChosen] = useState('')
  const list = others.data?.filter((item) => item.id !== backup.id) ?? []
  const other = chosen || (list.find((item) => item.seq! < backup.seq!) ?? list[0])?.id
  const diff = useQuery({
    queryKey: ['diff', backup.id, other], queryFn: () => api<Diff>(`/backups/${backup.id}/diff/${other}`), enabled: !!other,
  })
  return (
    <Modal open wide onClose={onClose} title={`${t('Cosa è cambiato nel backup del')} ${formatDate(backup.started_at)}`}>
      {others.data && !list.length ? <p className="text-sm text-muted">{t('Serve almeno un altro backup da confrontare.')}</p> : (
        <div className="space-y-4">
          <Field label={t('Rispetto a')}>
            <Select value={other} onChange={(e) => setChosen(e.target.value)}>{list.map((item) => <option key={item.id} value={item.id}>{formatDate(item.started_at)}</option>)}</Select>
          </Field>
          <Loaded query={diff}>
            {(data) => (
              <div className="space-y-4 text-sm">
                <p>{data.added} {t('aggiunti')}, {data.modified} {t('modificati')}, {data.deleted} {t('eliminati')}, {data.renamed} {t('spostati')}</p>
                {[['Applicazioni aggiunte', data.apps_added], ['Applicazioni rimosse', data.apps_removed],
                  ['Applicazioni aggiornate', data.apps_updated.map((a) => `${a.package} (${a.from} → ${a.to})`)]].map(([label, values]) =>
                  (values as string[]).length > 0 && <p key={label as string}><span className="text-muted">{t(label as string)}: </span>{(values as string[]).join(', ')}</p>)}
                <ul className="max-h-96 divide-y divide-line overflow-y-auto">
                  {data.items.map((item) => (
                    <li key={item.change + item.path} className="flex items-center gap-3 py-2"><Badge value={CHANGES[item.change]} />
                      <span className="min-w-0 flex-1 break-all">{item.renamed_from ? `${item.renamed_from} → ${item.path}` : item.path}</span>
                      <span className="whitespace-nowrap text-muted">{formatBytes(item.size)}</span></li>
                  ))}
                </ul>
                {data.truncated && <p className="text-muted">{t('Elenco limitato ai primi 1000 file.')}</p>}
              </div>
            )}
          </Loaded>
        </div>
      )}
    </Modal>
  )
}

export function BackupDetail({ backup, user, owned }: { backup: Backup; user: User; owned: boolean }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const [comparing, setComparing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [notice, setNotice] = useState('')
  const run = useMutation({
    mutationFn: async ({ action, done }: { action: () => Promise<unknown>; done?: string }) => { await action(); return done },
    onSuccess: (done) => { setNotice(done ?? ''); setDeleting(false); void client.invalidateQueries() },
  })
  const published = backup.status === 'published'
  const canWrite = owned && user.role !== 'readonly'
  const link = `?device=${backup.device_id}&backup=${backup.id}`
  const duration = backup.finished_at ? (new Date(backup.finished_at).getTime() - new Date(backup.started_at).getTime()) / 1000 : null
  const facts: [string, string][] = [
    ['Inizio', formatDate(backup.started_at)], ['Durata', duration === null ? '—' : formatDuration(duration)],
    ['Dimensione logica', formatBytes(backup.logical_bytes)], ['Nuovi dati archiviati', formatBytes(backup.stored_bytes)],
    ['Dati trasferiti', formatBytes(backup.uploaded_bytes)], ['File', formatCount(backup.file_count)],
    ['File aggiunti', formatCount(backup.files_added)], ['File modificati', formatCount(backup.files_modified)],
    ['File eliminati', formatCount(backup.files_deleted)], ['File spostati', formatCount(backup.files_renamed)],
  ]
  const included = backup.categories.filter((c) => c.included)
  const excluded = backup.categories.filter((c) => !c.included)
  return (
    <div className="space-y-5 text-sm">
      <div className="flex flex-wrap gap-2"><Badge value={BACKUP_STATUS[backup.status]} />{published && <Badge value={INTEGRITY[backup.integrity]} />}{backup.partial && <Badge value={['Tappa intermedia', 'info']} />}{backup.protected && <Badge value={['Protetto', 'info']} />}</div>
      {backup.partial && <p className="text-sm text-muted">{t('Il telefono stava ancora inviando: i file non ancora arrivati sono nei backup successivi.')}</p>}
      {backup.error && <p className="rounded-lg bg-bad/10 px-3 py-2 text-bad">{backup.error}</p>}
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
        {facts.map(([label, value]) => <div key={label}><dt className="text-xs text-muted">{t(label)}</dt><dd className="mt-0.5 font-medium">{value}</dd></div>)}
      </dl>
      {published && (
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" onClick={() => navigate(`/files${link}`)}><FolderOpen />{t('Esplora backup')}</Button>
          <Button onClick={() => setComparing(true)}><GitCompare />{t('Confronta')}</Button>
          <Button onClick={() => run.mutate({ action: () => downloadZip(backup.id, ['storage', 'external', 'data', 'apks']) })}><Download />{t('Scarica tutto')}</Button>
          {user.role !== 'readonly' && <Button onClick={() => navigate(`/restore${link}`)}><RotateCcw />{t('Ripristina')}</Button>}
          <Button onClick={() => navigate(`/virtual${link}`)}><MonitorSmartphone />{t('Avvia telefono virtuale')}</Button>
          {canWrite && <>
            <Button onClick={() => run.mutate({ action: () => api(`/backups/${backup.id}/protection`, 'PUT', { protected: !backup.protected }) })}>{backup.protected ? <LockOpen /> : <Lock />}{backup.protected ? t('Togli protezione') : t('Proteggi')}</Button>
            <Button onClick={() => run.mutate({ action: () => api(`/backups/${backup.id}/verify`, 'POST'), done: 'Verifica avviata: il risultato comparirà qui e nelle attività.' })}><ShieldCheck />{t('Verifica tutto')}</Button>
            {!backup.protected && !deleting && <Button variant="danger" onClick={() => setDeleting(true)}><Trash2 />{t('Elimina')}</Button>}
          </>}
        </div>
      )}
      {deleting && (
        <div className="space-y-2 rounded-lg bg-bad/10 p-3"><p>{t('Questa versione non sarà più recuperabile. I file presenti in altri backup restano.')}</p>
          <div className="flex gap-2"><Button variant="danger" disabled={run.isPending} onClick={() => run.mutate({ action: () => api(`/backups/${backup.id}`, 'DELETE'), done: 'Eliminazione avviata.' })}>{t('Elimina definitivamente')}</Button><Button onClick={() => setDeleting(false)}>{t('Annulla')}</Button></div></div>
      )}
      {notice && <p className="text-good">{t(notice)}</p>}
      <ErrorText error={run.error} />
      <div className="grid gap-5 md:grid-cols-2">
        <div><p className="mb-2 font-medium">{t('Categorie incluse')}</p>{included.length ? <p className="text-muted">{included.map((c) => t(categoryLabel(c.category))).join(', ')}</p> : '—'}</div>
        {excluded.length > 0 && <div><p className="mb-2 font-medium">{t('Categorie escluse')}</p><ul className="space-y-1 text-muted">{excluded.map((c) => <li key={c.category}>{t(categoryLabel(c.category))}{c.reason && `: ${c.reason}`}</li>)}</ul></div>}
        {backup.apps_added.length > 0 && <div><p className="mb-2 font-medium">{t('Applicazioni aggiunte')}</p><p className="break-words text-muted">{backup.apps_added.join(', ')}</p></div>}
        {backup.apps_removed.length > 0 && <div><p className="mb-2 font-medium">{t('Applicazioni rimosse')}</p><p className="break-words text-muted">{backup.apps_removed.join(', ')}</p></div>}
      </div>
      {backup.client_errors.length > 0 && (
        <details><summary className="font-medium text-warn">{backup.client_errors.length} {t('file che il telefono non ha potuto leggere')}</summary>
          <ul className="mt-2 max-h-60 space-y-1 overflow-y-auto text-muted">{backup.client_errors.map((e) => <li key={e.path} className="break-all">{e.path}: {e.error}</li>)}</ul></details>
      )}
      {comparing && <CompareDialog backup={backup} onClose={() => setComparing(false)} />}
    </div>
  )
}
