import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Contact as ContactIcon, Download } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Missing } from '@/components/Missing'
import { Button, Card, Input, Loaded, Modal, Page } from '@/components/ui'
import { api, downloadBlob, downloadFile, type Backup } from '@/lib/api'
import { BackupPicker, useSelection, WithBackup } from '@/lib/selection'

type Entry = { type: string; value: string }
type Contact = { index: number; name: string; organization: string; title: string; note: string; birthday: string; phones: Entry[]; emails: Entry[]; addresses: Entry[]; urls: string[]; photo: string | null }
type Result = { included: boolean; reason: string | null; file_id: number | null; total: number; items: Contact[] }
const KINDS: Record<string, string> = { cell: 'Cellulare', home: 'Casa', work: 'Lavoro', other: 'Altro' }

const Avatar = ({ contact }: { contact: Contact }) => contact.photo
  ? <img src={contact.photo} alt="" className="size-10 rounded-full object-cover" />
  : <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-accent/15 font-medium text-accent">{(contact.name || '?')[0]!.toUpperCase()}</span>

function List({ backup }: { backup: Backup }) {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const [open, setOpen] = useState<Contact | null>(null)
  const query = useQuery({
    queryKey: ['contacts', backup.id, search], queryFn: () => api<Result>(`/backups/${backup.id}/contacts?q=${encodeURIComponent(search)}`), placeholderData: keepPreviousData,
  })
  return (
    <Card>
      <Loaded query={query}>
        {(data) => data.file_id === null ? <Missing icon={ContactIcon} what="Contatti" {...data} /> : (
          <>
            <div className="mb-4 flex flex-wrap items-center gap-2"><Input className="max-w-72" type="search" placeholder={t('Cerca nome, numero o email')} value={search} onChange={(e) => setSearch(e.target.value)} />
              <Button onClick={() => void downloadFile(data.file_id!)}><Download />{t('Esporta tutti in VCF')}</Button><span className="text-sm text-muted">{data.items.length} / {data.total}</span></div>
            <ul className="grid gap-1 md:grid-cols-2">{data.items.map((c) => (
              <li key={c.index}><button className="flex w-full items-center gap-3 rounded-lg p-2 text-left hover:bg-raised" onClick={() => setOpen(c)}><Avatar contact={c} /><span className="min-w-0"><span className="block truncate font-medium">{c.name || t('Senza nome')}</span><span className="block truncate text-sm text-muted">{c.phones[0]?.value ?? c.emails[0]?.value ?? c.organization}</span></span></button></li>
            ))}</ul>
          </>
        )}
      </Loaded>
      {open && (
        <Modal open onClose={() => setOpen(null)} title={open.name || t('Senza nome')}>
          <dl className="space-y-3 text-sm">
            {[...open.phones, ...open.emails, ...open.addresses].map((entry, i) => <div key={i}><dt className="text-xs text-muted">{t(KINDS[entry.type] ?? entry.type)}</dt><dd>{entry.value}</dd></div>)}
            {([['Organizzazione', open.organization], ['Ruolo', open.title], ['Compleanno', open.birthday], ['Note', open.note]] as const).map(([label, value]) => value && <div key={label}><dt className="text-xs text-muted">{t(label)}</dt><dd className="whitespace-pre-wrap">{value}</dd></div>)}
          </dl>
          <Button className="mt-5" onClick={() => void downloadBlob(`/backups/${backup.id}/contacts/${open.index}/vcf`, `${open.name || 'contatto'}.vcf`)}><Download />{t('Esporta VCF')}</Button>
        </Modal>
      )}
    </Card>
  )
}

export default function Contacts() {
  const { t } = useTranslation()
  const selection = useSelection()
  return <Page title={t('Contatti')} action={<BackupPicker selection={selection} />}><WithBackup selection={selection}>{(b) => <List key={b.id} backup={b} />}</WithBackup></Page>
}
