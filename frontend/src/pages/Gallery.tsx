import { useInfiniteQuery } from '@tanstack/react-query'
import { Images, Play } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FileDialog, Thumbnail } from '@/components/Preview'
import { Button, Card, Empty, Input, Loaded, Page, Select } from '@/components/ui'
import { api, type Backup, type FileItem } from '@/lib/api'
import { formatCount, formatDay } from '@/lib/format'
import { BackupPicker, useSelection, WithBackup } from '@/lib/selection'

type Item = FileItem & { kind: 'image' | 'video' }
type Result = { items: Item[]; total: number; albums: { path: string; name: string; count: number }[] }
const PAGE = 60

function Grid({ backup }: { backup: Backup }) {
  const { t } = useTranslation()
  const [album, setAlbum] = useState('')
  const [search, setSearch] = useState('')
  const [open, setOpen] = useState<Item | null>(null)
  const query = useInfiniteQuery({
    queryKey: ['gallery', backup.id, album, search], initialPageParam: 0,
    queryFn: ({ pageParam }) => api<Result>(`/backups/${backup.id}/gallery?offset=${pageParam}&limit=${PAGE}&q=${encodeURIComponent(search)}${album && `&album=${encodeURIComponent(album)}`}`),
    getNextPageParam: (last, pages) => (pages.length * PAGE < last.total ? pages.length * PAGE : undefined),
  })
  return (
    <Card>
      <div className="mb-4 flex flex-wrap gap-2">
        <Input className="max-w-60" type="search" placeholder={t('Cerca foto e video')} value={search} onChange={(e) => setSearch(e.target.value)} />
        <Select aria-label={t('Album')} className="w-auto" value={album} onChange={(e) => setAlbum(e.target.value)}>
          <option value="">{t('Tutti gli album')}</option>
          {query.data?.pages[0]?.albums.map((a) => <option key={a.path} value={a.path}>{a.name} ({formatCount(a.count)})</option>)}
        </Select>
      </div>
      <Loaded query={query}>
        {(data) => {
          const items = data.pages.flatMap((page) => page.items)
          if (!items.length) return <Empty icon={Images} title={t('Nessuna foto o video')} />
          return (
            <div className="space-y-6">
              {[...Map.groupBy(items, (item) => new Date(item.mtime_ms).toDateString())].map(([day, group]) => (
                <div key={day}><h2 className="mb-2 text-sm font-medium first-letter:uppercase">{formatDay(group[0]!.mtime_ms)}</h2>
                  <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-4 md:grid-cols-6">
                    {group.map((item) => (
                      <button key={item.id} aria-label={item.name} onClick={() => setOpen(item)} className="relative aspect-square overflow-hidden rounded-lg transition hover:brightness-110">
                        {item.kind === 'image' ? <Thumbnail file={item} size={320} className="size-full object-cover" />
                          : <span className="flex size-full flex-col items-center justify-center gap-2 bg-raised p-2 text-xs text-muted"><Play className="size-7 text-accent" /><span className="line-clamp-2 break-all">{item.name}</span></span>}
                      </button>
                    ))}
                  </div></div>
              ))}
              {query.hasNextPage && <div className="text-center"><Button disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>{t('Mostra altri')}</Button></div>}
            </div>
          )
        }}
      </Loaded>
      {open && <FileDialog file={open} onClose={() => setOpen(null)} />}
    </Card>
  )
}

export default function Gallery() {
  const { t } = useTranslation()
  const selection = useSelection()
  return <Page title={t('Galleria')} action={<BackupPicker selection={selection} />}><WithBackup selection={selection}>{(b) => <Grid key={b.id} backup={b} />}</WithBackup></Page>
}
