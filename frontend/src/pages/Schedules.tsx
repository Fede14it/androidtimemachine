import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CalendarClock } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, Card, CardTitle, Checkbox, Empty, ErrorText, Field, Input, Loaded, Page, Select } from '@/components/ui'
import { api, type Device, type Policy, type Retention, type User } from '@/lib/api'
import { CATEGORIES } from '@/lib/labels'
import { DevicePicker, useSelection } from '@/lib/selection'

const RETENTION: [keyof Retention, string][] = [
  ['keep_all_hours', 'Tutti, nelle ultime ore'], ['hourly', 'Orari'], ['daily', 'Giornalieri'], ['weekly', 'Settimanali'], ['monthly', 'Mensili'], ['yearly', 'Annuali'],
]
const lines = (value: string) => value.split('\n').map((v) => v.trim()).filter(Boolean)
const words = (value: string) => value.split(/[\s,]+/).map((v) => v.replace(/^\./, '')).filter(Boolean)
const area = 'min-h-20 w-full rounded-lg border border-line bg-raised px-3 py-2 text-sm'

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
        <Card className="self-start"><CardTitle>{t('Quanti backup conservare')}</CardTitle><div className="grid grid-cols-2 gap-4">{RETENTION.map(([key, label]) => <Field key={key} label={t(label)}><Input type="number" min={0} required value={retention[key]} onChange={(e) => setRetention({ ...retention, [key]: Number(e.target.value) })} /></Field>)}</div>
          <p className="mt-4 text-xs text-muted">{t('Il backup più recente e quelli protetti non vengono mai eliminati. Con tutti i valori a zero si conserva tutto.')}</p></Card>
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
