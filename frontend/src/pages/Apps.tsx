import { useQuery } from '@tanstack/react-query'
import { AppWindow, RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { Missing } from '@/components/Missing'
import { Badge, Button, Card, Checkbox, Input, Loaded, Page, Select, Table } from '@/components/ui'
import { api, type Backup, type User } from '@/lib/api'
import { formatBytes } from '@/lib/format'
import { BackupPicker, useSelection, WithBackup } from '@/lib/selection'

type Item = { package: string; label: string; version_name: string | null; system: boolean; size_bytes?: number; icon_png_base64?: string; apk_available: boolean; from_play_store: boolean; runs_on_x86_64: boolean }
type Source = 'apks' | 'play'
const SOURCE: Record<Source, string> = { apks: 'APK del backup', play: 'Play Store' }
type Result = { included: boolean; reason: string | null; file_id: number | null; total: number; items: Item[] }

function List({ backup, user }: { backup: Backup; user: User }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const canRestore = user.role !== 'readonly'
  const [chosen, setChosen] = useState(new Set<string>())
  const toggle = (name: string) => setChosen((old) => { const next = new Set(old); if (!next.delete(name)) next.add(name); return next })
  // Where the applications come from: one preference for all, that each can change. With a single source there is no choice.
  const [preferred, setPreferred] = useState<Source>('apks')
  const [own, setOwn] = useState<Record<string, Source>>({})
  const sourceOf = (a: Item): Source | null => {
    if (a.apk_available && a.from_play_store) return own[a.package] ?? preferred
    return a.apk_available ? 'apks' : a.from_play_store ? 'play' : null
  }
  const pathOf = (a: Item) => { const source = sourceOf(a); return source && `${source}/${a.package}` }
  const [search, setSearch] = useState('')
  const [system, setSystem] = useState(false)
  const query = useQuery({ queryKey: ['apps', backup.id], queryFn: () => api<Result>(`/backups/${backup.id}/apps`) })
  return (
    <Card><Loaded query={query}>
      {(data) => {
        if (data.file_id === null) return <Missing icon={AppWindow} what="Applicazioni" {...data} />
        const shown = data.items.filter((a) => (system || !a.system) && `${a.label} ${a.package}`.toLowerCase().includes(search.toLowerCase()))
        const paths = data.items.filter((a) => chosen.has(a.package)).map(pathOf).filter((path) => path !== null)
        const selectable = shown.filter(pathOf)
        const all = selectable.length > 0 && selectable.every((a) => chosen.has(a.package))
        return <><div className="mb-4 flex flex-wrap items-center gap-4"><Input className="max-w-72" type="search" placeholder={t('Cerca applicazione')} value={search} onChange={(e) => setSearch(e.target.value)} /><Checkbox label={t('Mostra app di sistema')} checked={system} onChange={(e) => setSystem(e.target.checked)} />
          {canRestore && data.items.some((a) => a.apk_available || a.from_play_store) && <>
            <Checkbox label={t('Seleziona tutte')} checked={all} onChange={() => setChosen((old) => { const next = new Set(old); for (const a of selectable) if (all) next.delete(a.package); else next.add(a.package); return next })} />
            {data.items.some((a) => a.apk_available && a.from_play_store) && <Select aria-label={t('Da dove reinstallare')} className="w-auto" value={preferred} onChange={(e) => { setPreferred(e.target.value as Source); setOwn({}) }}><option value="apks">{t('Preferisci gli APK del backup')}</option><option value="play">{t('Preferisci il Play Store')}</option></Select>}
            <Button disabled={!paths.length} onClick={() => navigate(`/restore?device=${backup.device_id}&backup=${backup.id}`, { state: { paths } })}><RotateCcw />{t('Reinstalla sul telefono')}{paths.length > 0 && ` (${paths.length})`}</Button></>}</div>
          <Table head={[...(canRestore ? [''] : []), 'Applicazione', 'Versione', 'Dimensione', 'Reinstalla da', 'APK', 'Dati privati', 'Emulatore x86_64'].map((h) => t(h))}>
            {shown.map((a) => (
              <tr key={a.package}>{canRestore && <td className="w-8">{pathOf(a) && <input type="checkbox" className="size-4 accent-primary" aria-label={`${t('Seleziona')} ${a.label}`} checked={chosen.has(a.package)} onChange={() => toggle(a.package)} />}</td>}
                <td><span className="flex items-center gap-3">{a.icon_png_base64 ? <img alt="" className="size-8" src={`data:image/png;base64,${a.icon_png_base64}`} /> : <AppWindow className="size-8 p-1 text-muted" />}<span>{a.label}<span className="block text-xs text-muted">{a.package}</span></span></span></td>
                <td>{a.version_name ?? '—'}</td><td className="whitespace-nowrap">{a.size_bytes ? formatBytes(a.size_bytes) : '—'}</td>
                <td>{a.apk_available && a.from_play_store && canRestore
                  ? <Select aria-label={`${t('Reinstalla da')}: ${a.label}`} className="w-auto" value={sourceOf(a)!} onChange={(e) => setOwn({ ...own, [a.package]: e.target.value as Source })}>{(['apks', 'play'] as const).map((s) => <option key={s} value={s}>{t(SOURCE[s])}</option>)}</Select>
                  : sourceOf(a) ? t(SOURCE[sourceOf(a)!]) : '—'}</td>
                <td><Badge value={a.apk_available ? ['Nel backup', 'good'] : ['Non salvato', 'muted']} /></td><td><Badge value={['Non accessibili', 'muted']} /></td>
                <td><Badge value={a.runs_on_x86_64 ? ['Compatibile', 'good'] : ['Serve traduzione ARM', 'warn']} /></td></tr>
            ))}
          </Table></>
      }}
    </Loaded></Card>
  )
}

export default function Apps({ user }: { user: User }) {
  const { t } = useTranslation()
  const selection = useSelection()
  return <Page title={t('Applicazioni')} description={t('Android non permette a un’app di leggere i dati privati delle altre: chat, accessi e impostazioni si recuperano solo con gli strumenti di ciascuna applicazione.')} action={<BackupPicker selection={selection} />}><WithBackup selection={selection}>{(b) => <List key={b.id} backup={b} user={user} />}</WithBackup></Page>
}
