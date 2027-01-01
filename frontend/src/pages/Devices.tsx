import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Smartphone } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Badge, Button, Card, Empty, ErrorText, Field, Input, Loaded, Modal, Page } from '@/components/ui'
import { api, type Device, type User } from '@/lib/api'
import { formatBytes, formatDate, formatRelative } from '@/lib/format'
import { DEVICE_STATUS, INTEGRITY, permissionBadge, PERMISSIONS } from '@/lib/labels'
import { useDevices } from '@/lib/selection'

type AppRelease = { version_code: number; version_name: string; size: number; sha256: string }
const useAppRelease = () => useQuery({ queryKey: ['app-release'], queryFn: () => api<AppRelease | null>('/app') })

type Enrollment = { id: string; expires_at: string; server_url: string; token: string; qr_payload: string }

function EnrollDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const release = useAppRelease().data
  const enrollment = useQuery({
    queryKey: ['new-enrollment'], queryFn: () => api<Enrollment>('/devices/enrollments', 'POST'),
    staleTime: Infinity, gcTime: 0, refetchOnMount: false,
  })
  const state = useQuery({
    queryKey: ['enrollment', enrollment.data?.id], queryFn: () => api<{ used: boolean }>(`/devices/enrollments/${enrollment.data!.id}`),
    enabled: !!enrollment.data, refetchInterval: 3000,
  })
  return (
    <Modal open onClose={onClose} title={t('Associa un telefono')}>
      <Loaded query={enrollment}>
        {(data) => state.data?.used ? (
          <Empty icon={Smartphone} title={t('Telefono collegato')}>
            <p className="mb-4">{t('Chiudi questa finestra e approvalo dall’elenco.')}</p>
            <Button variant="primary" onClick={onClose}>{t('Vai all’elenco')}</Button>
          </Empty>
        ) : (
          <div className="space-y-4 text-sm">
            <ol className="list-decimal space-y-1 pl-5 text-muted">
              <li>{t('Installa l’app Android Time Machine sul telefono.')}
                {release && <> <a className="text-primary underline" href="/api/v1/app/android-time-machine.apk">{t('Scarica l’app')} {release.version_name}</a> ({formatBytes(release.size)}). {t('Sul telefono apri')} <span className="break-all">{data.server_url}/api/v1/app/android-time-machine.apk</span></>}</li>
              <li>{t('Tocca “Associa” e inquadra il codice.')}</li>
              <li>{t('Torna qui e approva il dispositivo.')}</li>
            </ol>
            <div className="mx-auto w-fit rounded-xl bg-white p-4"><QRCodeSVG value={data.qr_payload} size={220} /></div>
            <p className="text-center text-muted">{t('Valido una sola volta, fino alle')} {new Date(data.expires_at).toLocaleTimeString('it-IT', { timeStyle: 'short' })}</p>
            <details><summary className="text-muted">{t('Inserimento manuale')}</summary>
              <dl className="mt-2 space-y-2 break-all"><dt className="text-muted">{t('Server')}</dt><dd>{data.server_url}</dd><dt className="text-muted">{t('Codice')}</dt><dd className="font-mono">{data.token}</dd></dl>
            </details>
          </div>
        )}
      </Loaded>
    </Modal>
  )
}

function DeviceDialog({ device, onClose }: { device: Device; onClose: () => void }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [name, setName] = useState(device.name)
  const [username, setUsername] = useState('')
  const [confirming, setConfirming] = useState(false)
  const shares = useQuery({
    queryKey: ['shares', device.id], queryFn: () => api<{ user_id: string; username: string }[]>(`/devices/${device.id}/shares`), enabled: device.owned,
  })
  const run = useMutation({
    mutationFn: ({ path, method, body }: { path: string; method: string; body?: unknown }) => api(`/devices/${device.id}${path}`, method, body),
    onSuccess: () => { setConfirming(false); setUsername(''); void client.invalidateQueries() },
  })
  const release = useAppRelease().data
  const info = device.info as Record<string, string | number | boolean | undefined>
  const rows: [string, string | undefined][] = [
    ['Modello', [info.manufacturer, info.model].filter(Boolean).join(' ')], ['Android', info.android_version?.toString()],
    ['One UI', info.one_ui_version?.toString()], ['Patch di sicurezza', info.security_patch?.toString()],
    ['Memoria', info.storage_total_bytes ? `${formatBytes(Number(info.storage_used_bytes))} / ${formatBytes(Number(info.storage_total_bytes))}` : undefined],
    ['Batteria', info.battery_percent === undefined ? undefined : `${info.battery_percent}%${info.charging ? ` (${t('in carica')})` : ''}`],
    ['Versione app', info.app_version && release && release.version_name !== info.app_version ? `${info.app_version} (${t('sul server')} ${release.version_name})` : info.app_version?.toString()], ['Ultimo contatto', formatDate(device.last_seen_at)],
    ['Ultimo controllo del repository', formatDate(device.repository?.last_check_at)],
  ]
  return (
    <Modal open onClose={onClose} title={device.name}>
      <div className="space-y-5 text-sm">
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5">
          {rows.map(([label, value]) => <div key={label} className="contents"><dt className="text-muted">{t(label)}</dt><dd>{value || '—'}</dd></div>)}
        </dl>
        {device.info.permissions && Object.keys(device.info.permissions).length > 0 && (
          <div><p className="mb-2 font-medium">{t('Permessi sul telefono')}</p>
            <ul className="space-y-1">{Object.entries(device.info.permissions).map(([key, granted]) => (
              <li key={key} className="flex justify-between"><span>{t(PERMISSIONS[key] ?? key)}</span><Badge value={permissionBadge(key, granted, device.policy.categories)} /></li>
            ))}</ul></div>
        )}
        {device.owned && (
          <>
            <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); run.mutate({ path: '', method: 'PATCH', body: { name } }) }}>
              <Field label={t('Nome')}><Input required value={name} onChange={(e) => setName(e.target.value)} /></Field><Button type="submit">{t('Salva')}</Button>
            </form>
            <div>
              <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); run.mutate({ path: '/shares', method: 'POST', body: { username } }) }}>
                <Field label={t('Condividi in sola lettura con')}><Input required placeholder={t('nome utente')} value={username} onChange={(e) => setUsername(e.target.value)} /></Field><Button type="submit">{t('Condividi')}</Button>
              </form>
              {shares.data?.map((share) => (
                <p key={share.user_id} className="mt-2 flex items-center justify-between">{share.username}
                  <Button size="sm" variant="ghost" onClick={() => run.mutate({ path: `/shares/${share.user_id}`, method: 'DELETE' })}>{t('Rimuovi')}</Button></p>
              ))}
            </div>
            <ErrorText error={run.error} />
            <div className="flex flex-wrap gap-2 border-t border-line pt-4">
              <Button onClick={() => run.mutate({ path: '/check', method: 'POST' })}>{t('Controlla il repository')}</Button>
              {device.status !== 'revoked' && !confirming && <Button variant="danger" onClick={() => setConfirming(true)}>{t('Revoca accesso')}</Button>}
              {confirming && (
                <div className="w-full space-y-2 rounded-lg bg-bad/10 p-3"><p>{t('Il telefono non potrà più collegarsi. I suoi backup restano disponibili.')}</p>
                  <div className="flex gap-2"><Button variant="danger" onClick={() => run.mutate({ path: '/revoke', method: 'POST' })}>{t('Revoca')}</Button><Button onClick={() => setConfirming(false)}>{t('Annulla')}</Button></div></div>
              )}
            </div>
          </>
        )}
      </div>
    </Modal>
  )
}

export default function Devices({ user }: { user: User }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const devices = useDevices()
  const [adding, setAdding] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const approve = useMutation({
    mutationFn: (id: string) => api(`/devices/${id}/approve`, 'POST'), onSuccess: () => client.invalidateQueries({ queryKey: ['devices'] }),
  })
  const open = devices.data?.find((device) => device.id === openId)
  const add = user.role !== 'readonly' && <Button variant="primary" onClick={() => setAdding(true)}><Plus />{t('Associa telefono')}</Button>
  return (
    <Page title={t('Dispositivi')} action={add}>
      <ErrorText error={approve.error} />
      <Loaded query={devices}>
        {(list) => list.length === 0 ? (
          <Card><Empty icon={Smartphone} title={t('Nessun dispositivo registrato')}>{t('Associa il telefono con un codice QR per iniziare.')}</Empty></Card>
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {list.map((device) => (
              <Card key={device.id} className="space-y-4">
                <div className="flex items-start gap-3">
                  <span className="rounded-xl bg-raised p-2.5 text-accent"><Smartphone className="size-6" /></span>
                  <div className="min-w-0 flex-1"><h2 className="truncate font-semibold">{device.name}</h2>
                    <p className="text-xs text-muted">{device.online ? t('Collegato') : `${t('Visto')} ${formatRelative(device.last_seen_at)}`}</p></div>
                  <Badge value={DEVICE_STATUS[device.status]} />
                </div>
                <dl className="grid grid-cols-2 gap-3 text-sm">
                  <div><dt className="text-xs text-muted">{t('Ultimo backup')}</dt><dd>{formatRelative(device.last_backup?.finished_at ?? null)}</dd></div>
                  <div><dt className="text-xs text-muted">{t('Versioni')}</dt><dd>{device.backup_count}</dd></div>
                  <div><dt className="text-xs text-muted">{t('Spazio occupato')}</dt><dd>{formatBytes(device.repository?.physical_bytes ?? 0)}</dd></div>
                  <div><dt className="text-xs text-muted">{t('Integrità')}</dt><dd><Badge value={INTEGRITY[device.repository?.integrity ?? '']} /></dd></div>
                </dl>
                <div className="flex gap-2">
                  {device.status === 'pending' && device.owned && <Button size="sm" variant="primary" disabled={approve.isPending} onClick={() => approve.mutate(device.id)}>{t('Approva')}</Button>}
                  <Button size="sm" onClick={() => setOpenId(device.id)}>{t('Dettagli')}</Button>
                  {device.backup_count > 0 && <Link className="inline-flex h-8 items-center px-3 text-sm text-primary" to={`/timeline?device=${device.id}`}>{t('Timeline')}</Link>}
                </div>
              </Card>
            ))}
          </div>
        )}
      </Loaded>
      {adding && <EnrollDialog onClose={() => { setAdding(false); void client.invalidateQueries({ queryKey: ['devices'] }) }} />}
      {open && <DeviceDialog key={open.id} device={open} onClose={() => setOpenId(null)} />}
    </Page>
  )
}
