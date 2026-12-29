import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Download, MessagesSquare, RotateCcw } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { Missing } from '@/components/Missing'
import { Button, Card, Empty, Input, Loaded, Page } from '@/components/ui'
import { api, downloadFile, type Backup, type ChatCopies, type FileItem } from '@/lib/api'
import { cn, formatBytes, formatDate } from '@/lib/format'
import { BackupPicker, useSelection, WithBackup } from '@/lib/selection'

type Thread = { id: string; name: string | null; addresses: string[]; count: number; snippet: string; last_date_ms: number }
type Threads = { included: boolean; reason: string | null; file_id: number | null; total: number; items: Thread[] }
type Message = { date_ms: number; type: string; body: string | null; kind?: string }
const PAGE = 200

function Bubble({ mine, author, body, when }: { mine: boolean; author?: string; body: string; when: string }) {
  return (
    <li className={cn('max-w-[80%] rounded-2xl px-4 py-2 text-sm', mine ? 'ml-auto bg-primary/20' : 'bg-raised')}>
      {author && <p className="text-xs font-medium text-accent">{author}</p>}<p className="break-words whitespace-pre-wrap">{body}</p><p className="mt-1 text-right text-xs text-muted">{when}</p>
    </li>
  )
}

function Conversation({ backup, thread }: { backup: Backup; thread: Thread }) {
  const { t } = useTranslation()
  const query = useInfiniteQuery({
    queryKey: ['thread', backup.id, thread.id], initialPageParam: 0,
    queryFn: ({ pageParam }) => api<{ total: number; items: Message[] }>(`/backups/${backup.id}/messages/threads/${encodeURIComponent(thread.id)}?offset=${pageParam}&limit=${PAGE}`),
    getNextPageParam: (last, pages) => (pages.length * PAGE < last.total ? pages.length * PAGE : undefined),
  })
  return (
    <Loaded query={query}>
      {(data) => <>
        {query.hasNextPage && <div className="mb-3 text-center"><Button size="sm" onClick={() => void query.fetchNextPage()}>{t('Messaggi precedenti')}</Button></div>}
        <ul className="space-y-2">{[...data.pages].reverse().flatMap((p) => p.items).map((m, i) => (
          <Bubble key={i} mine={m.type !== 'inbox'} body={m.body || (m.kind === 'mms' ? t('[MMS senza testo]') : '')} when={formatDate(m.date_ms)} />
        ))}</ul>
      </>}
    </Loaded>
  )
}

function Sms({ backup }: { backup: Backup }) {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const [open, setOpen] = useState<Thread | null>(null)
  const query = useQuery({
    queryKey: ['threads', backup.id, search], queryFn: () => api<Threads>(`/backups/${backup.id}/messages/threads?q=${encodeURIComponent(search)}`), placeholderData: keepPreviousData,
  })
  return (
    <Loaded query={query}>
      {(data) => data.file_id === null ? <Missing icon={MessagesSquare} what="Messaggi" {...data} /> : (
        <>
          <div className="mb-4 flex flex-wrap gap-2"><Input className="max-w-72" type="search" placeholder={t('Cerca nei messaggi')} value={search} onChange={(e) => setSearch(e.target.value)} /><Button onClick={() => void downloadFile(data.file_id!)}><Download />{t('Esporta')}</Button></div>
          <div className="grid gap-5 md:grid-cols-[260px_1fr]">
            <ul className="max-h-[65vh] space-y-1 overflow-y-auto">{data.items.map((thread) => (
              <li key={thread.id}><button className={cn('w-full rounded-lg p-2.5 text-left hover:bg-raised', open?.id === thread.id && 'bg-primary/15')} onClick={() => setOpen(thread)}><span className="flex justify-between gap-2 font-medium"><span className="truncate">{thread.name ?? thread.addresses.join(', ')}</span><span className="text-xs text-muted">{thread.count}</span></span><span className="block truncate text-sm text-muted">{thread.snippet}</span></button></li>
            ))}</ul>
            <div className="max-h-[65vh] overflow-y-auto">{open ? <Conversation key={open.id} backup={backup} thread={open} /> : <Empty icon={MessagesSquare} title={t('Scegli una conversazione')} />}</div>
          </div>
        </>
      )}
    </Loaded>
  )
}

function ChatCopy({ backup }: { backup: Backup }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const query = useQuery({ queryKey: ['whatsapp', backup.id], queryFn: () => api<ChatCopies>(`/backups/${backup.id}/whatsapp`) })
  return (
    <Loaded query={query}>
      {(data) => (
        <div className="space-y-3">
          {data.copies.map((copy) => (
            <div key={copy.package} className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-raised px-4 py-3">
              <div><p className="font-medium">{t('Copia completa delle chat di')} {copy.label}</p><p className="text-sm text-muted">{t('Creata da')} {copy.label} {t('il')} {formatDate(copy.latest_ms)}, {formatBytes(copy.size)}</p></div>
              <Button onClick={() => navigate(`/restore?device=${backup.device_id}&backup=${backup.id}`, { state: { paths: copy.paths } })}><RotateCcw />{t('Ripristina sul telefono')}</Button>
            </div>
          ))}
          <p className="text-sm text-muted">{data.copies.length
            ? t('I messaggi arrivati dopo quell’ora non sono nella copia. È cifrata: qui non si può leggere, la riapre solo WhatsApp con lo stesso numero.')
            : data.included ? t('In questo backup non c’è la copia delle chat che WhatsApp crea di notte sul telefono.') : t('Per salvare la copia delle chat attiva “Contenuti WhatsApp” in Pianificazioni.')}</p>
        </div>
      )}
    </Loaded>
  )
}

function WhatsApp({ backup }: { backup: Backup }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState<FileItem | null>(null)
  const files = useQuery({ queryKey: ['chats', backup.id], queryFn: () => api<FileItem[]>(`/backups/${backup.id}/chats`) })
  const chat = useQuery({
    queryKey: ['chat', open?.id], enabled: !!open,
    queryFn: () => api<{ messages: { date: string; time: string; sender: string; body: string }[] }>(`/files/${open!.id}/chat`),
  })
  return (
    <Loaded query={files}>
      {(list) => !list.length ? (
        <Empty icon={MessagesSquare} title={t('Nessuna chat esportata')}>{t('In WhatsApp apri la chat, scegli “Esporta chat” e salva il file in Download o Documenti: comparirà nel backup successivo.')}</Empty>
      ) : (
        <div className="grid gap-5 md:grid-cols-[260px_1fr]">
          <ul className="space-y-1">{list.map((file) => <li key={file.id}><button className={cn('w-full rounded-lg p-2.5 text-left text-sm break-words hover:bg-raised', open?.id === file.id && 'bg-primary/15')} onClick={() => setOpen(file)}>{file.name}</button></li>)}</ul>
          <div className="max-h-[65vh] overflow-y-auto">{open && <Loaded query={chat}>{(data) => <ul className="space-y-2">{data.messages.slice(-2000).map((m, i) => <Bubble key={i} mine={false} author={m.sender} body={m.body} when={`${m.date} ${m.time}`} />)}</ul>}</Loaded>}</div>
        </div>
      )}
    </Loaded>
  )
}

export default function Messages() {
  const { t } = useTranslation()
  const selection = useSelection()
  const [tab, setTab] = useState<'sms' | 'whatsapp'>('sms')
  return (
    <Page title={t('Messaggi')} action={<BackupPicker selection={selection} />}>
      <div className="flex gap-2">{([['sms', 'SMS e MMS'], ['whatsapp', 'Chat WhatsApp']] as const).map(([key, label]) => <Button key={key} aria-pressed={tab === key} variant={tab === key ? 'primary' : 'outline'} onClick={() => setTab(key)}>{t(label)}</Button>)}</div>
      <WithBackup selection={selection}>{(b) => <Card>{tab === 'sms' ? <Sms key={b.id} backup={b} /> : <div className="space-y-6"><ChatCopy key={`copy-${b.id}`} backup={b} /><div><h2 className="mb-3 font-semibold">{t('Chat esportate, leggibili qui')}</h2><WhatsApp key={b.id} backup={b} /></div></div>}</Card>}</WithBackup>
    </Page>
  )
}
