import { useQuery } from '@tanstack/react-query'
import { AppWindow } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Missing } from '@/components/Missing'
import { Badge, Card, Checkbox, Input, Loaded, Page, Table } from '@/components/ui'
import { api, type Backup } from '@/lib/api'
import { formatBytes } from '@/lib/format'
import { BackupPicker, useSelection, WithBackup } from '@/lib/selection'

type Item = { package: string; label: string; version_name: string | null; system: boolean; size_bytes?: number; icon_png_base64?: string; apk_available: boolean; runs_on_x86_64: boolean }
type Result = { included: boolean; reason: string | null; file_id: number | null; total: number; items: Item[] }

function List({ backup }: { backup: Backup }) {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const [system, setSystem] = useState(false)
  const query = useQuery({ queryKey: ['apps', backup.id], queryFn: () => api<Result>(`/backups/${backup.id}/apps`) })
  return (
    <Card><Loaded query={query}>
      {(data) => data.file_id === null ? <Missing icon={AppWindow} what="Applicazioni" {...data} /> : (
        <><div className="mb-4 flex flex-wrap items-center gap-4"><Input className="max-w-72" type="search" placeholder={t('Cerca applicazione')} value={search} onChange={(e) => setSearch(e.target.value)} /><Checkbox label={t('Mostra app di sistema')} checked={system} onChange={(e) => setSystem(e.target.checked)} /></div>
          <Table head={['Applicazione', 'Versione', 'Dimensione', 'APK', 'Dati privati', 'Emulatore x86_64'].map((h) => t(h))}>
            {data.items.filter((a) => (system || !a.system) && `${a.label} ${a.package}`.toLowerCase().includes(search.toLowerCase())).map((a) => (
              <tr key={a.package}><td><span className="flex items-center gap-3">{a.icon_png_base64 ? <img alt="" className="size-8" src={`data:image/png;base64,${a.icon_png_base64}`} /> : <AppWindow className="size-8 p-1 text-muted" />}<span>{a.label}<span className="block text-xs text-muted">{a.package}</span></span></span></td>
                <td>{a.version_name ?? '—'}</td><td className="whitespace-nowrap">{a.size_bytes ? formatBytes(a.size_bytes) : '—'}</td>
                <td><Badge value={a.apk_available ? ['Nel backup', 'good'] : ['Non salvato', 'muted']} /></td><td><Badge value={['Non accessibili', 'muted']} /></td>
                <td><Badge value={a.runs_on_x86_64 ? ['Compatibile', 'good'] : ['Serve traduzione ARM', 'warn']} /></td></tr>
            ))}
          </Table></>
      )}
    </Loaded></Card>
  )
}

export default function Apps() {
  const { t } = useTranslation()
  const selection = useSelection()
  return <Page title={t('Applicazioni')} description={t('Android non permette a un’app di leggere i dati privati delle altre: chat, accessi e impostazioni si recuperano solo con gli strumenti di ciascuna applicazione.')} action={<BackupPicker selection={selection} />}><WithBackup selection={selection}>{(b) => <List key={b.id} backup={b} />}</WithBackup></Page>
}
