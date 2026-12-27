import { useQuery } from '@tanstack/react-query'
import { Download, FileQuestion, ImageOff } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api, apiBlob, downloadFile, type FileItem } from '@/lib/api'
import { cn, formatBytes, formatDate } from '@/lib/format'
import { Button, ErrorText, Modal } from './ui'

const IMAGES = ['jpg', 'jpeg', 'png', 'gif', 'webp', 'heic', 'heif', 'bmp']
const VIDEOS = ['mp4', 'mov', 'webm', '3gp']
const AUDIO = ['mp3', 'm4a', 'ogg', 'wav', 'aac', 'flac']
const TEXT = ['txt', 'md', 'csv', 'json', 'vcf', 'ics', 'xml', 'log']
const MAX_TEXT = 512 * 1024
const extension = (name: string) => name.split('.').pop()!.toLowerCase()
export const isImage = (name: string) => IMAGES.includes(extension(name))

/** Images are fetched with the access token, which an <img> address could not carry. */
export function Thumbnail({ file, size, className }: { file: FileItem; size: 320 | 1280; className?: string }) {
  const { data, error } = useQuery({
    queryKey: ['thumbnail', file.id, size], queryFn: () => apiBlob(`/files/${file.id}/thumbnail?size=${size}`),
    staleTime: Infinity, gcTime: 120_000,
  })
  const [url, setUrl] = useState<string>()
  useEffect(() => {
    if (!data) return
    const created = URL.createObjectURL(data)
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the URL must be revoked with this effect
    setUrl(created)
    return () => URL.revokeObjectURL(created)
  }, [data])
  if (error) return <div className={cn('flex items-center justify-center bg-raised text-muted', className)}><ImageOff className="size-6" /></div>
  return url ? <img src={url} alt={file.name} className={className} /> : <div className={cn('animate-pulse bg-raised', className)} />
}

type Version = FileItem & { first_seen_at: string; last_seen_at: string; current: boolean }

export function FileDialog({ file, onClose }: { file: FileItem; onClose: () => void }) {
  const { t } = useTranslation()
  const kind = extension(file.name)
  const streams = VIDEOS.includes(kind) || AUDIO.includes(kind) || kind === 'pdf'
  const ticket = useQuery({
    queryKey: ['ticket', file.id], queryFn: () => api<{ url: string }>(`/files/${file.id}/ticket`, 'POST'),
    enabled: streams, staleTime: 300_000,
  })
  const text = useQuery({
    queryKey: ['text', file.id],
    queryFn: async () => {
      const { url } = await api<{ url: string }>(`/files/${file.id}/ticket`, 'POST')
      const answer = await fetch(url)
      if (!answer.ok) throw new Error('Il file non può essere letto.')
      return answer.text()
    },
    enabled: TEXT.includes(kind) && file.size <= MAX_TEXT,
  })
  const exif = useQuery({ queryKey: ['exif', file.id], queryFn: () => api<Record<string, string | number>>(`/files/${file.id}/exif`), enabled: isImage(file.name) })
  const versions = useQuery({ queryKey: ['versions', file.id], queryFn: () => api<Version[]>(`/files/${file.id}/versions`) })
  const url = ticket.data?.url
  const details: [string, string | number | undefined][] = [
    ['Dimensione', formatBytes(file.size)], ['Modificato', formatDate(file.mtime_ms)], ['Percorso', file.path], ['SHA-256', file.sha256],
    ['Fotocamera', [exif.data?.Make, exif.data?.Model].filter(Boolean).join(' ') || undefined], ['Scattata', exif.data?.DateTimeOriginal],
    ['Risoluzione', exif.data?.width ? `${exif.data.width} × ${exif.data.height}` : undefined],
    ['Posizione', exif.data?.latitude !== undefined ? `${exif.data.latitude}, ${exif.data.longitude}` : undefined],
  ]
  return (
    <Modal open wide onClose={onClose} title={file.name}>
      <div className="grid gap-6 lg:grid-cols-[1.6fr_1fr]">
        <div className="flex min-h-60 items-center justify-center overflow-hidden rounded-xl bg-raised">
          {isImage(file.name) ? <Thumbnail file={file} size={1280} className="max-h-[70vh] min-h-60 w-full object-contain" />
            : VIDEOS.includes(kind) && url ? <video controls src={url} className="max-h-[70vh] w-full" />
            : AUDIO.includes(kind) && url ? <audio controls src={url} />
            : kind === 'pdf' && url ? <iframe title={file.name} src={url} className="h-[70vh] w-full" />
            : text.data !== undefined ? <pre className="max-h-[70vh] w-full self-start overflow-auto p-4 text-xs whitespace-pre-wrap">{text.data}</pre>
            : <div className="p-8 text-center text-sm text-muted"><FileQuestion className="mx-auto mb-2 size-8" />{t('Anteprima non disponibile')}<ErrorText error={ticket.error ?? text.error} /></div>}
        </div>
        <div className="space-y-5 text-sm">
          <Button variant="primary" onClick={() => void downloadFile(file.id)}><Download />{t('Scarica originale')}</Button>
          <dl className="space-y-2">{details.map(([label, value]) => value && <div key={label}><dt className="text-xs text-muted">{t(label)}</dt><dd className="break-all">{value}</dd></div>)}</dl>
          <div><p className="mb-2 font-medium">{t('Cronologia delle versioni')}</p>
            <ErrorText error={versions.error} />
            <ul className="space-y-1">{versions.data?.map((v) => (
              <li key={v.id} className="flex items-center gap-2 rounded-lg bg-raised px-3 py-2"><span className="flex-1">{formatDate(v.first_seen_at)}<span className="block text-xs text-muted">{formatBytes(v.size)}{v.id === file.id && `, ${t('questa')}`}</span></span>
                <Button size="icon" variant="ghost" aria-label={`${t('Scarica la versione del')} ${formatDate(v.first_seen_at)}`} onClick={() => void downloadFile(v.id)}><Download /></Button></li>
            ))}</ul></div>
        </div>
      </div>
    </Modal>
  )
}
