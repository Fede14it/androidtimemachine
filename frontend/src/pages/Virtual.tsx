import { MonitorSmartphone } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Card, Empty, Page } from '@/components/ui'

export default function Virtual() {
  const { t } = useTranslation()
  return (
    <Page title={t('Ambienti virtuali')}>
      <Card><Empty icon={MonitorSmartphone} title={t('Il telefono virtuale non è ancora disponibile')}>
        <p>{t('L’avvio di Android dal browser arriverà con la Fase 3. Fino ad allora puoi consultare e scaricare tutti i dati, oppure ripristinarli su un altro telefono.')}</p>
        <p className="mt-4 flex justify-center gap-4"><Link className="text-primary underline" to="/files">{t('Esplora file')}</Link><Link className="text-primary underline" to="/restore">{t('Ripristino')}</Link></p>
      </Empty></Card>
    </Page>
  )
}
