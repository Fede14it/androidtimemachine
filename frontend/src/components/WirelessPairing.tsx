import { useQuery } from '@tanstack/react-query'
import { QRCodeSVG } from 'qrcode.react'
import { useTranslation } from 'react-i18next'
import { Card, CardTitle } from '@/components/ui'
import { api } from '@/lib/api'

type Pairing = { device_id: string; device_name: string; qr_payload: string }

/** Appears by itself while a phone waits: its own settings read the code, and the app on the same phone answers. */
export function WirelessPairing() {
  const { t } = useTranslation()
  const pairings = useQuery({ queryKey: ['wireless-pairings'], queryFn: () => api<Pairing[]>('/devices/wireless-pairings'), refetchInterval: 3_000 })
  return pairings.data?.map((p) => (
    <Card key={p.device_id} className="flex flex-wrap items-center gap-6">
      <div className="rounded-xl bg-white p-4"><QRCodeSVG value={p.qr_payload} size={220} /></div>
      <div className="min-w-60 flex-1 text-sm">
        <CardTitle>{t('Debug wireless di')} {p.device_name}</CardTitle>
        <ol className="list-decimal space-y-1 pl-5">
          <li>{t('Sul telefono apri Opzioni sviluppatore, accendi Debug wireless e tocca la scritta per entrarci.')}</li>
          <li>{t('Scegli di associare un dispositivo con codice QR e inquadra questo codice.')}</li>
          <li>{t('Torna nell’app: il telefono è associato e il codice sparisce da qui.')}</li>
        </ol>
        <p className="mt-3 text-muted">{t('Vale pochi minuti. Non mostrarlo ad altri: serve a dare comandi al telefono.')}</p>
      </div>
    </Card>
  ))
}
