import { useQuery } from '@tanstack/react-query'
import { Smartphone } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router'
import { Empty, Field, Loaded, Select } from '@/components/ui'
import { api, type Backup, type Device } from './api'
import { formatDate } from './format'

export const useDevices = () => useQuery({ queryKey: ['devices'], queryFn: () => api<Device[]>('/devices') })

/** The chosen device and backup live in the URL, so that a view can be reloaded and linked. */
export function useSelection() {
  const [params, setParams] = useSearchParams()
  const devices = useDevices()
  const device = devices.data?.find((item) => item.id === params.get('device')) ?? devices.data?.[0]
  const backups = useQuery({
    queryKey: ['backups', 'published', device?.id],
    queryFn: () => api<Backup[]>(`/backups?device_id=${device!.id}&published_only=true&limit=2000`),
    enabled: !!device,
  })
  const backup = backups.data?.find((item) => item.id === params.get('backup')) ?? backups.data?.[0]
  const select = (values: Record<string, string>) => setParams(values, { replace: true })
  return { devices, device, backups, backup, select }
}

export function DevicePicker({ selection }: { selection: ReturnType<typeof useSelection> }) {
  const { t } = useTranslation()
  const { devices, device, select } = selection
  if (!devices.data?.length) return null
  return (
    <Select aria-label={t('Dispositivo')} className="w-auto max-w-56" value={device?.id} onChange={(e) => select({ device: e.target.value })}>
      {devices.data.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
    </Select>
  )
}

export function BackupPicker({ selection }: { selection: ReturnType<typeof useSelection> }) {
  const { t } = useTranslation()
  const { device, backups, backup, select } = selection
  return (
    <div className="flex flex-wrap gap-2">
      <DevicePicker selection={selection} />
      {device && !!backups.data?.length && (
        <Select aria-label={t('Backup')} className="w-auto" value={backup?.id} onChange={(e) => select({ device: device.id, backup: e.target.value })}>
          {backups.data.map((item) => <option key={item.id} value={item.id}>{formatDate(item.started_at)}</option>)}
        </Select>
      )}
    </div>
  )
}

/** Chooses the version to compare a backup with, at first the one before it, and shows the comparison. */
export function CompareWith({ backup, children }: { backup: Backup; children: (other: Backup) => ReactNode }) {
  const { t } = useTranslation()
  const [chosen, setChosen] = useState('')
  const query = useQuery({
    queryKey: ['backups', 'published', backup.device_id],
    queryFn: () => api<Backup[]>(`/backups?device_id=${backup.device_id}&published_only=true&limit=2000`),
  })
  return (
    <Loaded query={query}>
      {(all) => {
        const list = all.filter((item) => item.id !== backup.id)
        const other = list.find((item) => item.id === chosen) ?? list.find((item) => item.seq! < backup.seq!) ?? list[0]
        if (!other) return <p className="text-sm text-muted">{t('Serve almeno un altro backup da confrontare.')}</p>
        return (
          <div className="space-y-4">
            <Field label={t('Rispetto a')}>
              <Select value={other.id} onChange={(e) => setChosen(e.target.value)}>{list.map((item) => <option key={item.id} value={item.id}>{formatDate(item.started_at)}</option>)}</Select>
            </Field>
            {children(other)}
          </div>
        )
      }}
    </Loaded>
  )
}

/** Renders its content once there is a backup to show, and otherwise says what is missing. */
export function WithBackup({ selection, children }: {
  selection: ReturnType<typeof useSelection>; children: (backup: Backup, device: Device) => ReactNode
}) {
  const { t } = useTranslation()
  return (
    <Loaded query={selection.devices}>
      {() => !selection.device ? (
        <Empty icon={Smartphone} title={t('Nessun dispositivo registrato')}>
          <Link className="text-primary underline" to="/devices">{t('Associa il primo telefono')}</Link>
        </Empty>
      ) : (
        <Loaded query={selection.backups}>
          {() => selection.backup ? children(selection.backup, selection.device!) : (
            <Empty icon={Smartphone} title={t('Nessun backup disponibile')}>{t('Avvia il primo backup dall’app sul telefono.')}</Empty>
          )}
        </Loaded>
      )}
    </Loaded>
  )
}
