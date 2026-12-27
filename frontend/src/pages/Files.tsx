import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { ChevronRight, Download, File, Folder, FolderOpen, RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { FileDialog } from '@/components/Preview'
import { Button, Card, Empty, ErrorText, Input, Loaded, Page } from '@/components/ui'
import { api, downloadZip, type Backup, type FileItem } from '@/lib/api'
import { formatBytes, formatCount, formatDate } from '@/lib/format'
import { BackupPicker, useSelection, WithBackup } from '@/lib/selection'

type Listing = { path: string; folders: { name: string; path: string; file_count: number; size: number }[]; files: FileItem[]; total_files: number }
type Sort = 'name' | 'size' | 'mtime'
const PAGE = 500
const ROOTS: Record<string, string> = { storage: 'Memoria del telefono', data: 'Dati esportati', apks: 'Pacchetti APK', external: 'Cartelle aggiunte' }

function Browser({ backup }: { backup: Backup }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [path, setPath] = useState('')
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState<[Sort, boolean]>(['name', false])
  const [page, setPage] = useState(0)
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [open, setOpen] = useState<FileItem | null>(null)
  const order = `sort=${sort[0]}&descending=${sort[1]}`
  const listing = useQuery({
    queryKey: ['files', backup.id, path, order, page], placeholderData: keepPreviousData,
    queryFn: () => api<Listing>(`/backups/${backup.id}/files?path=${encodeURIComponent(path)}&${order}&offset=${page * PAGE}&limit=${PAGE}`),
  })
  const found = useQuery({
    queryKey: ['search', backup.id, search, order], enabled: !!search, placeholderData: keepPreviousData,
    queryFn: () => api<FileItem[]>(`/backups/${backup.id}/search?q=${encodeURIComponent(search)}&${order}`),
  })
  const zip = useMutation({ mutationFn: () => downloadZip(backup.id, [...chosen]) })
  const go = (next: string) => { setPath(next); setPage(0); setSearch('') }
  const toggle = (key: string) => setChosen((old) => { const next = new Set(old); if (!next.delete(key)) next.add(key); return next })
  const pick = (key: string, name: string) => <input type="checkbox" aria-label={`${t('Seleziona')} ${name}`} className="size-4 accent-primary" checked={chosen.has(key)} onChange={() => toggle(key)} />
  const parts = path ? path.split('/') : []
  const header = (key: Sort, label: string) => <button onClick={() => setSort([key, sort[0] === key && !sort[1]])}>{t(label)} {sort[0] === key && (sort[1] ? '↓' : '↑')}</button>

  const rows = (files: FileItem[], showPath: boolean) => files.map((file) => (
    <tr key={file.id} className="hover:bg-raised"><td className="w-8">{pick(file.path, file.name)}</td>
      <td><button className="flex items-center gap-2 text-left break-all" onClick={() => setOpen(file)}><File className="size-4 shrink-0 text-muted" /><span>{file.name}{showPath && <span className="block text-xs text-muted">{file.path}</span>}</span></button></td>
      <td className="whitespace-nowrap">{formatBytes(file.size)}</td><td className="whitespace-nowrap text-muted">{formatDate(file.mtime_ms)}</td></tr>
  ))
  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Input className="max-w-72" type="search" placeholder={t('Cerca per nome in tutto il backup')} value={search} onChange={(e) => setSearch(e.target.value)} />
        {chosen.size > 0 && <>
          <Button disabled={zip.isPending} onClick={() => zip.mutate()}><Download />{t('Scarica ZIP')} ({chosen.size})</Button>
          <Button onClick={() => navigate(`/restore?device=${backup.device_id}&backup=${backup.id}`, { state: { paths: [...chosen] } })}><RotateCcw />{t('Ripristina sul telefono')}</Button>
          <Button variant="ghost" onClick={() => setChosen(new Set())}>{t('Deseleziona')}</Button>
        </>}
      </div>
      <ErrorText error={zip.error} />
      {!search && (
        <nav aria-label={t('Percorso')} className="mb-2 flex flex-wrap items-center gap-1 text-sm">
          <button className="rounded px-1.5 py-0.5 hover:bg-raised" onClick={() => go('')}>{t('Backup')}</button>
          {parts.map((part, i) => <span key={i} className="flex items-center gap-1"><ChevronRight className="size-3.5 text-muted" /><button className="rounded px-1.5 py-0.5 hover:bg-raised" onClick={() => go(parts.slice(0, i + 1).join('/'))}>{i === 0 ? t(ROOTS[part] ?? part) : part}</button></span>)}
        </nav>
      )}
      <Loaded<Listing | FileItem[]> query={search ? found : listing}>
        {(data) => {
          const files = Array.isArray(data) ? data : data.files
          const folders = Array.isArray(data) ? [] : data.folders
          if (!files.length && !folders.length) return <Empty icon={FolderOpen} title={search ? t('Nessun file trovato') : t('Cartella vuota')} />
          return (
            <>
              <div className="overflow-x-auto"><table className="w-full text-left text-sm">
                <thead className="text-xs text-muted"><tr><th /><th className="px-3 py-2 font-medium">{header('name', 'Nome')}</th><th className="px-3 py-2 font-medium">{header('size', 'Dimensione')}</th><th className="px-3 py-2 font-medium">{header('mtime', 'Modificato')}</th></tr></thead>
                <tbody className="divide-y divide-line [&_td]:px-3 [&_td]:py-2.5">
                  {folders.map((folder) => (
                    <tr key={folder.path} className="hover:bg-raised"><td className="w-8">{pick(folder.path, folder.name)}</td>
                      <td><button className="flex items-center gap-2 text-left font-medium" onClick={() => go(folder.path)}><Folder className="size-4 shrink-0 text-primary" />{path ? folder.name : t(ROOTS[folder.name] ?? folder.name)}</button></td>
                      <td className="whitespace-nowrap">{formatBytes(folder.size)}</td><td className="text-muted">{formatCount(folder.file_count)} {t('file')}</td></tr>
                  ))}
                  {rows(files, Array.isArray(data))}
                </tbody></table></div>
              {!Array.isArray(data) && data.total_files > PAGE && (
                <div className="mt-4 flex items-center justify-center gap-3 text-sm"><Button size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>{t('Precedenti')}</Button>{page + 1} / {Math.ceil(data.total_files / PAGE)}<Button size="sm" disabled={(page + 1) * PAGE >= data.total_files} onClick={() => setPage(page + 1)}>{t('Successivi')}</Button></div>
              )}
            </>
          )
        }}
      </Loaded>
      {open && <FileDialog file={open} onClose={() => setOpen(null)} />}
    </Card>
  )
}

export default function Files() {
  const { t } = useTranslation()
  const selection = useSelection()
  return (
    <Page title={t('Esplora file')} action={<BackupPicker selection={selection} />}>
      <WithBackup selection={selection}>{(backup) => <Browser key={backup.id} backup={backup} />}</WithBackup>
    </Page>
  )
}
