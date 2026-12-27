import type { LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Empty } from './ui'

/** Says why an export is absent, using the reason given by the phone. */
export function Missing({ icon, what, included, reason }: { icon: LucideIcon; what: string; included: boolean; reason: string | null }) {
  const { t } = useTranslation()
  return (
    <Empty icon={icon} title={`${t(what)}: ${t('assenti in questo backup')}`}>
      {reason ? reason : included ? t('Il telefono non ne ha trovati.') : t('La categoria non era inclusa. Attivala nelle pianificazioni e concedi il permesso nell’app.')}
    </Empty>
  )
}
