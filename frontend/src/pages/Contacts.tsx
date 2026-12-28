import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Contact as ContactIcon, Download, GitCompare } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Missing } from '@/components/Missing'
import { Badge, Button, Card, Input, Loaded, Modal, Page } from '@/components/ui'
import { api, downloadBlob, downloadFile, type Backup } from '@/lib/api'
import { formatDate } from '@/lib/format'
import type { Tone } from '@/lib/labels'
import { BackupPicker, CompareWith, useSelection, WithBackup } from '@/lib/selection'

type Entry = { type: string; value: string }
type Contact = { index: number; name: string; organization: string; title: string; note: string; birthday: string; phones: Entry[]; emails: Entry[]; addresses: Entry[]; urls: string[]; photo: string | null }
type Result = { included: boolean; reason: string | null; file_id: number | null; total: number; items: Contact[] }
const KINDS: Record<string, string> = { cell: 'Cellulare', home: 'Casa', work: 'Lavoro', other: 'Altro' }


type State = { included: boolean; reason: string | null; file_id: number | null }
type Change = { change: string; name: string; index: number | null; previous_index: number | null; fields: { field: string; before: Entry[]; after: Entry[] }[] }
type Comparison = { current: State; previous: State; comparison: { added: number; removed: number; modified: number; unchanged: number; items: Change[] } | null }
const CHANGES: Record<string, [string, Tone]> = { added: ['Aggiunto', 'good'], modified: ['Modificato', 'info'], removed: ['Eliminato', 'bad'] }
const FIELDS: Record<string, string> = {
  name: 'Nome', phones: 'Telefono', emails: 'E-mail', addresses: 'Indirizzo', urls: 'Sito', organization: 'Organizzazione',
  title: 'Ruolo', birthday: 'Compleanno', note: 'Note', photo: 'Foto',
}

const Avatar = ({ contact }: { contact: Contact }) => contact.photo
  ? <img src={contact.photo} alt="" className="size-10 rounded-full object-cover" />
  : <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-accent/15 font-medium text-accent">{(contact.name || '?')[0]!.toUpperCase()}</span>

function Changes({ backup, other }: { backup: Backup; other: Backup }) {
  const { t } = useTranslation()
  const query = useQuery({ queryKey: ['contacts-diff', backup.id, other.id], queryFn: () => api<Comparison>(`/backups/${backup.id}/contacts/diff/${other.id}`) })
  const save = (item: Change) => {
    // A deleted contact exists only in the other version.
    const [source, index] = item.index === null ? [other, item.previous_index] : [backup, item.index]
    void downloadBlob(`/backups/${source.id}/contacts/${index}/vcf`, `${item.name || 'contatto'}.vcf`)
  }
  const values = (field: string, entries: Entry[], style: string): ReactNode => entries.map((entry, i) => (
    <span key={i} className={`block break-words whitespace-pre-wrap ${style}`}>{field === 'photo' ? t('foto') : entry.value}{entry.type && ` (${t(KINDS[entry.type] ?? entry.type).toLowerCase()})`}</span>
  ))
  return (
    <Loaded query={query}>
      {({ comparison, current, previous }) => {
        if (!comparison) return <Missing icon={ContactIcon} what="Contatti" {...(current.file_id === null ? current : previous)} />
        return (
          <div className="space-y-4 text-sm">
            <p>{comparison.added} {t('aggiunti')}, {comparison.modified} {t('modificati')}, {comparison.removed} {t('eliminati')}, {comparison.unchanged} {t('invariati')}</p>
            <ul className="max-h-[55vh] divide-y divide-line overflow-y-auto">{comparison.items.map((item) => (
              <li key={`${item.index}-${item.previous_index}`} className="flex flex-wrap items-start gap-3 py-2.5"><Badge value={CHANGES[item.change]} />
                <div className="min-w-0 flex-1"><p className="font-medium">{item.name || t('Senza nome')}</p>
                  {item.fields.map((field) => <div key={field.field} className="mt-1"><span className="text-xs text-muted">{t(FIELDS[field.field] ?? field.field)}</span>{values(field.field, field.before, 'text-bad line-through')}{values(field.field, field.after, 'text-good')}</div>)}</div>
                <Button size="sm" variant="ghost" onClick={() => save(item)}><Download />VCF</Button></li>
            ))}</ul>
          </div>
        )
      }}
    </Loaded>
  )
}

function List({ backup }: { backup: Backup }) {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const [open, setOpen] = useState<Contact | null>(null)
  const [comparing, setComparing] = useState(false)
  const query = useQuery({
    queryKey: ['contacts', backup.id, search], queryFn: () => api<Result>(`/backups/${backup.id}/contacts?q=${encodeURIComponent(search)}`), placeholderData: keepPreviousData,
  })
  return (
    <Card>
      <Loaded query={query}>
        {(data) => data.file_id === null ? <Missing icon={ContactIcon} what="Contatti" {...data} /> : (
          <>
            <div className="mb-4 flex flex-wrap items-center gap-2"><Input className="max-w-72" type="search" placeholder={t('Cerca nome, numero o email')} value={search} onChange={(e) => setSearch(e.target.value)} />
              <Button onClick={() => void downloadFile(data.file_id!)}><Download />{t('Esporta tutti in VCF')}</Button><Button onClick={() => setComparing(true)}><GitCompare />{t('Confronta')}</Button><span className="text-sm text-muted">{data.items.length} / {data.total}</span></div>
            <ul className="grid gap-1 md:grid-cols-2">{data.items.map((c) => (
              <li key={c.index}><button className="flex w-full items-center gap-3 rounded-lg p-2 text-left hover:bg-raised" onClick={() => setOpen(c)}><Avatar contact={c} /><span className="min-w-0"><span className="block truncate font-medium">{c.name || t('Senza nome')}</span><span className="block truncate text-sm text-muted">{c.phones[0]?.value ?? c.emails[0]?.value ?? c.organization}</span></span></button></li>
            ))}</ul>
          </>
        )}
      </Loaded>
      {comparing && (
        <Modal open wide onClose={() => setComparing(false)} title={`${t('Contatti cambiati nel backup del')} ${formatDate(backup.started_at)}`}>
          <CompareWith backup={backup}>{(other) => <Changes backup={backup} other={other} />}</CompareWith>
        </Modal>
      )}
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
