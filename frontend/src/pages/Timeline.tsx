import { Lock } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { BackupDetail } from '@/components/BackupDetail'
import { Card, Page } from '@/components/ui'
import type { Backup, User } from '@/lib/api'
import { cn, formatBytes, formatDay } from '@/lib/format'
import { DevicePicker, useSelection, WithBackup } from '@/lib/selection'

const time = (value: string) => new Date(value).toLocaleTimeString('it-IT', { timeStyle: 'short' })
const localDay = (value: string) => new Date(value).toLocaleDateString('sv-SE')

/** One bar per backup, oldest on the left; its height grows with the data it added. */
function Track({ backups, selected, onSelect }: { backups: Backup[]; selected: Backup; onSelect: (id: string) => void }) {
  const { t } = useTranslation()
  const current = useRef<HTMLButtonElement>(null)
  useEffect(() => { current.current?.scrollIntoView({ block: 'nearest', inline: 'center' }) }, [selected.id])
  const ordered = [...backups].reverse()
  const largest = Math.max(...ordered.map((b) => b.stored_bytes), 1)
  const move = (step: number) => {
    const next = ordered[ordered.findIndex((b) => b.id === selected.id) + step]
    if (next) onSelect(next.id)
  }
  return (
    <div
      role="group" aria-label={t('Versioni nel tempo')} className="flex h-32 items-end gap-1 overflow-x-auto pb-2"
      onKeyDown={(e) => { if (e.key === 'ArrowLeft') move(-1); if (e.key === 'ArrowRight') move(1) }}
    >
      {ordered.map((b) => {
        const active = b.id === selected.id
        return (
          <button
            key={b.id} ref={active ? current : undefined} aria-pressed={active} onClick={() => onSelect(b.id)}
            title={`${formatDay(b.started_at)} ${time(b.started_at)}: ${formatBytes(b.stored_bytes)}`} aria-label={`${formatDay(b.started_at)} ${time(b.started_at)}`}
            className="group flex h-full w-5 shrink-0 items-end justify-center"
          >
            <span className={cn('w-2.5 rounded-t transition-all group-hover:w-4', b.integrity === 'corrupt' ? 'bg-bad' : active ? 'w-4 bg-linear-to-t from-primary to-accent' : 'bg-primary/40')} style={{ height: `${12 + 88 * Math.sqrt(b.stored_bytes / largest)}%` }} />
          </button>
        )
      })}
    </div>
  )
}

export default function Timeline({ user }: { user: User }) {
  const { t } = useTranslation()
  const selection = useSelection()
  const { device, backups, select } = selection
  const pick = (id: string) => select({ device: device!.id, backup: id })
  return (
    <Page title={t('Timeline')} description={t('Scegli un momento per vedere il telefono com’era allora.')} action={<DevicePicker selection={selection} />}>
      <WithBackup selection={selection}>
        {(backup, owner) => {
          const list = backups.data!
          const days = Map.groupBy(list, (b) => localDay(b.started_at))
          const jump = (value: string) => {
            // The last backup of that day, or the closest earlier one: what the phone contained then.
            const found = list.find((b) => localDay(b.started_at) <= value) ?? list.at(-1)
            if (value && found) pick(found.id)
          }
          return (
            <>
              <Card>
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-sm text-muted">
                  <span>{list.length} {t('versioni')}</span>
                  <label className="flex items-center gap-2">{t('Vai alla data')}<input type="date" className="rounded-lg border border-line bg-raised px-2 py-1 text-text dark:scheme-dark" value={localDay(backup.started_at)} min={localDay(list.at(-1)!.started_at)} max={localDay(list[0]!.started_at)} onChange={(e) => jump(e.target.value)} /></label>
                </div>
                <Track backups={list} selected={backup} onSelect={pick} />
              </Card>
              <div className="grid items-start gap-4 lg:grid-cols-[240px_1fr]">
                <Card className="max-h-[36rem] overflow-y-auto p-3">
                  {[...days].map(([day, items]) => (
                    <div key={day} className="mb-3"><p className="px-2 pb-1 text-xs text-muted first-letter:uppercase">{formatDay(items[0]!.started_at)}</p>
                      {items.map((b) => (
                        <button key={b.id} onClick={() => pick(b.id)} className={cn('flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-raised', b.id === backup.id && 'bg-primary/15 font-medium')}>
                          <span className={cn('size-2 rounded-full', b.integrity === 'corrupt' ? 'bg-bad' : 'bg-primary')} />{time(b.started_at)}
                          {b.protected && <Lock className="size-3 text-accent" />}<span className="ml-auto text-xs text-muted">{formatBytes(b.stored_bytes)}</span>
                        </button>
                      ))}</div>
                  ))}
                </Card>
                <Card key={backup.id}><BackupDetail backup={backup} user={user} owned={owner.owned} /></Card>
              </div>
            </>
          )
        }}
      </WithBackup>
    </Page>
  )
}
