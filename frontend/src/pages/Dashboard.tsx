import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, CalendarClock, CheckCircle2, HardDrive, History, Layers, MonitorSmartphone, ShieldCheck, Smartphone } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Card, CardTitle, Empty, Loaded, Page, Stat } from '@/components/ui'
import { api, type Backup } from '@/lib/api'
import { formatBytes, formatCount, formatDate, formatRelative } from '@/lib/format'

type Overview = {
  devices: { total: number; pending: number; online: number }
  last_backup: Backup | null; next_backup_at: string | null; versions: number; failed_last_30_days: number
  storage: { logical_bytes: number; physical_bytes: number; uncompressed_bytes: number; deduplicated_bytes: number; compression_ratio: number | null }
  integrity: Record<string, number>
  history: { backup_id: string; at: string; uploaded_bytes: number; stored_bytes: number; upload_seconds: number | null }[]
}

const shortDate = (value: string) => new Date(value).toLocaleDateString('it-IT', { day: 'numeric', month: 'short' })

function HistoryChart({ data, field, color, format, name }: {
  data: { at: string; value: number }[]; field: 'value'; color: string; format: (value: number) => string; name: string
}) {
  return (
    <ResponsiveContainer width="100%" height={220}>
      <BarChart data={data} margin={{ left: 8, right: 8, top: 4 }}>
        <CartesianGrid vertical={false} stroke="var(--line)" />
        <XAxis dataKey="at" tickFormatter={shortDate} tick={{ fill: 'var(--muted)', fontSize: 12 }} axisLine={{ stroke: 'var(--line)' }} tickLine={false} minTickGap={24} />
        <YAxis tickFormatter={format} tick={{ fill: 'var(--muted)', fontSize: 12 }} axisLine={false} tickLine={false} width={92} tickCount={4} />
        <Tooltip
          cursor={{ fill: 'var(--raised)' }} labelFormatter={(label) => formatDate(String(label))} formatter={(value) => [format(Number(value)), name]}
          contentStyle={{ background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 10 }} itemStyle={{ color: 'var(--text)' }}
        />
        <Bar dataKey={field} fill={color} radius={[4, 4, 0, 0]} maxBarSize={22} />
      </BarChart>
    </ResponsiveContainer>
  )
}

export default function Dashboard() {
  const { t } = useTranslation()
  const query = useQuery({ queryKey: ['overview'], queryFn: () => api<Overview>('/overview'), refetchInterval: 60_000 })
  const virtual = useQuery({ queryKey: ['virtual'], queryFn: () => api<{ available: boolean; reason: string | null; phones: { status: string }[] }>('/virtual'), refetchInterval: 60_000 })
  const phones = virtual.data?.phones ?? []
  return (
    <Page title={t('Dashboard')}>
      <Loaded query={query}>
        {(data) => {
          const corrupt = data.integrity.corrupt ?? 0
          const verified = (data.integrity.verified ?? 0) + (data.integrity.sampled ?? 0)
          const speeds = data.history.filter((h) => h.upload_seconds && h.uploaded_bytes > 1024 * 1024)
            .map((h) => ({ at: h.at, value: h.uploaded_bytes / h.upload_seconds! }))
          return (
            <>
              {data.devices.pending > 0 && (
                <Link to="/devices" className="flex items-center gap-2 rounded-xl border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
                  <AlertTriangle className="size-4 text-warn" />{t('Un dispositivo attende la tua approvazione.')}
                </Link>
              )}
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <Stat icon={Smartphone} label={t('Dispositivi')} value={data.devices.total} detail={`${data.devices.online} ${t('collegati nelle ultime due ore')}`} />
                <Stat icon={CheckCircle2} label={t('Ultimo backup')} value={formatRelative(data.last_backup?.finished_at ?? null)} detail={formatDate(data.last_backup?.finished_at)} />
                <Stat icon={CalendarClock} label={t('Prossimo backup previsto')} value={data.next_backup_at ? formatRelative(data.next_backup_at) : '—'} detail={t('Stima del telefono: Android può rinviarlo')} />
                <Stat icon={History} label={t('Versioni disponibili')} value={formatCount(data.versions)} detail={`${data.failed_last_30_days} ${t('backup non riusciti in 30 giorni')}`} />
                <Stat icon={HardDrive} label={t('Spazio occupato')} value={formatBytes(data.storage.physical_bytes)} detail={`${t('su')} ${formatBytes(data.storage.logical_bytes)} ${t('di dati logici')}`} />
                <Stat icon={Layers} label={t('Risparmio da deduplicazione')} value={formatBytes(data.storage.deduplicated_bytes)} detail={t('Dati ripetuti tra le versioni')} />
                <Stat icon={Layers} label={t('Rapporto di compressione')} value={data.storage.compression_ratio ? `${data.storage.compression_ratio.toLocaleString('it-IT', { maximumFractionDigits: 2 })}×` : '—'} detail={t('Foto e video sono già compressi')} />
                <Stat icon={ShieldCheck} label={t('Integrità')} value={corrupt ? `${corrupt} ${t('danneggiati')}` : data.versions ? t('Nessun problema') : '—'} detail={`${verified} ${t('versioni verificate')}, ${data.integrity.verified ?? 0} ${t('per intero')}`} />
                {virtual.data && virtual.data.reason !== 'not_configured' && (
                  <Stat icon={MonitorSmartphone} label={t('Telefoni virtuali accesi')} value={virtual.data.available ? phones.filter((p) => !['stopped', 'failed', 'missing'].includes(p.status)).length : '—'} detail={virtual.data.available ? `${t('su')} ${phones.length} ${t('creati')}` : t('Il servizio non risponde')} />
                )}
              </div>
              {data.history.length === 0 ? (
                <Card><Empty icon={History} title={t('Ancora nessun backup')}>{t('Associa un telefono e avvia il primo backup: qui compariranno trasferimenti e velocità.')}</Empty></Card>
              ) : (
                <div className="grid gap-4 xl:grid-cols-2">
                  <Card>
                    <CardTitle action={<Link className="text-sm text-primary" to="/backups">{t('Tabella')}</Link>}>{t('Nuovi dati archiviati per backup, 30 giorni')}</CardTitle>
                    <HistoryChart data={data.history.map((h) => ({ at: h.at, value: h.stored_bytes }))} field="value" color="var(--primary)" format={formatBytes} name={t('Archiviati')} />
                  </Card>
                  <Card>
                    <CardTitle>{t('Velocità di trasferimento')}</CardTitle>
                    {speeds.length ? (
                      <HistoryChart data={speeds} field="value" color="var(--accent)" format={(v) => `${formatBytes(v)}/s`} name={t('Media')} />
                    ) : <p className="py-16 text-center text-sm text-muted">{t('Servono trasferimenti di almeno 1 MiB per calcolarla.')}</p>}
                  </Card>
                </div>
              )}
            </>
          )
        }}
      </Loaded>
    </Page>
  )
}
