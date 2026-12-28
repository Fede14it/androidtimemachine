import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CalendarClock } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, Card, CardTitle, Checkbox, Empty, ErrorText, Field, Input, Loaded, Page, Select } from '@/components/ui'
import { api, type Device, type Policy, type Retention, type User } from '@/lib/api'
import { CATEGORIES } from '@/lib/labels'
import { DevicePicker, useSelection } from '@/lib/selection'

// Rule, unit for one, unit for many.
const PERIODS: [Exclude<keyof Retention, 'keep_all_hours'>, string, string, string][] = [
  ['hourly', 'Uno all’ora, per', 'ora', 'ore'],
  ['daily', 'Uno al giorno, per', 'giorno', 'giorni'],
  ['weekly', 'Uno alla settimana, per', 'settimana', 'settimane'],
  ['monthly', 'Uno al mese, per', 'mese', 'mesi'],
  ['yearly', 'Uno all’anno, per', 'anno', 'anni'],
]
const lines = (value: string) => value.split('\n').map((v) => v.trim()).filter(Boolean)
const words = (value: string) => value.split(/[\s,]+/).map((v) => v.replace(/^\./, '')).filter(Boolean)
const area = 'min-h-20 w-full rounded-lg border border-line bg-raised px-3 py-2 text-sm'

function KeepRow({ label, unit, value, max, onChange }: { label: string; unit: string; value: number; max: number; onChange: (value: number) => void }) {
  return (
    <label className="grid grid-cols-[1fr_5rem_5rem] items-center gap-3 text-sm">
      <span className="font-medium">{label}</span>
      <Input type="number" min={0} max={max} required value={value} onChange={(e) => onChange(Number(e.target.value))} />
      <span className="text-muted">{unit}</span>
    </label>
  )
}

function RetentionCard({ value, onChange }: { value: Retention; onChange: (value: Retention) => void }) {
  const { t } = useTranslation()
  return (
    <Card className="space-y-4 self-start"><CardTitle>{t('Quanti backup conservare')}</CardTitle>
      <p className="text-sm text-muted">{t('Dopo ogni backup il server elimina quelli che non servono più. Un backup resta se almeno una di queste regole lo conserva.')}</p>
      <KeepRow label={t('Tutti i backup delle ultime')} unit={t(value.keep_all_hours === 1 ? 'ora' : 'ore')} max={8760} value={value.keep_all_hours} onChange={(hours) => onChange({ ...value, keep_all_hours: hours })} />
      <div className="space-y-2.5 border-t border-line pt-4">
        <p className="text-sm text-muted">{t('Andando più indietro nel tempo, ne basta uno per periodo, il più recente:')}</p>
        {PERIODS.map(([key, label, one, many]) => <KeepRow key={key} label={t(label)} unit={t(value[key] === 1 ? one : many)} max={key === 'yearly' ? 100 : 1000} value={value[key]} onChange={(count) => onChange({ ...value, [key]: count })} />)}
      </div>
      <ul className="list-disc space-y-1 border-t border-line pt-4 pl-4 text-xs text-muted">
        <li>{t('I periodi senza backup non contano: se il telefono fa un backup al giorno, «uno all’ora, per 24 ore» conserva gli ultimi 24 backup, cioè 24 giorni.')}</li>
        <li>{t('Con 0 una regola è spenta. Se le cinque regole da «uno all’ora» a «uno all’anno» sono tutte a 0, non viene eliminato nulla.')}</li>
        <li>{t('Il backup più recente e quelli protetti non vengono mai eliminati.')}</li>
      </ul>
    </Card>
  )
}

function Editor({ device, disabled }: { device: Device; disabled: boolean }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [policy, setPolicy] = useState<Policy>(device.policy)
  const [retention, setRetention] = useState<Retention>(device.retention)
  const [folders, setFolders] = useState(device.policy.excluded_folders.join('\n'))
  const [networks, setNetworks] = useState(device.policy.allowed_ssids.join('\n'))
  const [extensions, setExtensions] = useState(device.policy.excluded_extensions.join(', '))
  const set = <K extends keyof Policy>(key: K, value: Policy[K]) => setPolicy((old) => ({ ...old, [key]: value }))
  const save = useMutation({
    mutationFn: () => api(`/devices/${device.id}`, 'PATCH', {
      policy: { ...policy, excluded_folders: lines(folders), allowed_ssids: lines(networks), excluded_extensions: words(extensions) }, retention,
    }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['devices'] }),
  })
  const optional = (value: string) => (value ? Number(value) : null)
  return (
    <form onSubmit={(e) => { e.preventDefault(); save.mutate() }}><fieldset disabled={disabled} className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-2">
        <Card className="space-y-4"><CardTitle>{t('Quando')}</CardTitle>
          <Checkbox label={t('Backup automatici attivi')} checked={policy.enabled} onChange={(e) => set('enabled', e.target.checked)} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('Frequenza')}><Select value={policy.interval_hours} onChange={(e) => set('interval_hours', Number(e.target.value))}>{[[1, 'Ogni ora'], [6, 'Ogni 6 ore'], [12, 'Ogni 12 ore'], [24, 'Ogni giorno'], [168, 'Ogni settimana']].map(([v, l]) => <option key={v} value={v}>{t(l as string)}</option>)}{![1, 6, 12, 24, 168].includes(policy.interval_hours) && <option value={policy.interval_hours}>{policy.interval_hours} h</option>}</Select></Field>
            <Field label={t('Ora preferita')} hint={t('Indicativa: Android decide il momento esatto.')}><Select value={policy.preferred_hour ?? ''} onChange={(e) => set('preferred_hour', optional(e.target.value))}><option value="">{t('Nessuna')}</option>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{`${h}`.padStart(2, '0')}:00</option>)}</Select></Field>
            <Field label={t('Batteria minima (%)')}><Input type="number" min={0} max={100} value={policy.min_battery_percent} onChange={(e) => set('min_battery_percent', Number(e.target.value))} /></Field>
            <Field label={t('Tentativi automatici')}><Input type="number" min={0} max={20} value={policy.max_retries} onChange={(e) => set('max_retries', Number(e.target.value))} /></Field>
          </div>
          <Checkbox label={t('Solo durante la ricarica')} checked={policy.charging_only} onChange={(e) => set('charging_only', e.target.checked)} />
          <Checkbox label={t('Solo con Wi-Fi')} checked={policy.wifi_only} onChange={(e) => set('wifi_only', e.target.checked)} />
          <Field label={t('Solo su queste reti Wi-Fi')} hint={t('Un nome per riga; vuoto significa tutte. Il telefono deve concedere la posizione per leggere il nome della rete.')}><textarea className={area} value={networks} onChange={(e) => setNetworks(e.target.value)} /></Field>
        </Card>
        <Card className="space-y-4"><CardTitle>{t('Limiti ed esclusioni')}</CardTitle>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('Banda massima (kbit/s)')} hint={t('Vuoto: nessun limite')}><Input type="number" min={64} value={policy.max_upload_kbps ?? ''} onChange={(e) => set('max_upload_kbps', optional(e.target.value))} /></Field>
            <Field label={t('Dimensione massima dei file (MB)')} hint={t('Vuoto: nessun limite')}><Input type="number" min={1} value={policy.max_file_mb ?? ''} onChange={(e) => set('max_file_mb', optional(e.target.value))} /></Field>
          </div>
          <Field label={t('Cartelle escluse')} hint={t('Una per riga, per esempio Download/temporanei')}><textarea className={area} value={folders} onChange={(e) => setFolders(e.target.value)} /></Field>
          <Field label={t('Estensioni escluse')} hint={t('Separate da virgola, per esempio tmp, iso')}><Input value={extensions} onChange={(e) => setExtensions(e.target.value)} /></Field>
        </Card>
        <Card><CardTitle>{t('Contenuti')}</CardTitle><div className="space-y-2.5">{Object.entries(CATEGORIES).map(([key, { label, recovery }]) => (
          <div key={key}><Checkbox label={t(label)} checked={policy.categories.includes(key)} onChange={(e) => set('categories', e.target.checked ? [...policy.categories, key] : policy.categories.filter((c) => c !== key))} /><p className="pl-6 text-xs text-muted">{t('Recupero')}: {t(recovery)}</p></div>
        ))}</div></Card>
        <RetentionCard value={retention} onChange={setRetention} />
      </div>
      <ErrorText error={save.error} />
      <div className="flex items-center gap-3"><Button type="submit" variant="primary" disabled={save.isPending || disabled}>{t('Salva')}</Button>{save.isSuccess && <span className="text-sm text-good">{t('Salvato: il telefono applicherà le modifiche al prossimo contatto.')}</span>}</div>
    </fieldset></form>
  )
}

export default function Schedules({ user }: { user: User }) {
  const { t } = useTranslation()
  const selection = useSelection()
  return (
    <Page title={t('Pianificazioni')} action={<DevicePicker selection={selection} />}>
      <Loaded query={selection.devices}>{() => selection.device ? <Editor key={selection.device.id} device={selection.device} disabled={!selection.device.owned || user.role === 'readonly'} /> : <Card><Empty icon={CalendarClock} title={t('Nessun dispositivo registrato')} /></Card>}</Loaded>
    </Page>
  )
}
