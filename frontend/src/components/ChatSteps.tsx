import { useTranslation } from 'react-i18next'

const STEPS = [
  'Sul telefono di destinazione WhatsApp non deve essere già in uso: cerca la copia solo alla prima configurazione. Se c’è già, disinstallarlo cancella sia le sue chat sia la copia: fallo solo se non ti servono, e prima del ripristino.',
  'Prepara il ripristino, apri l’app sul telefono e tocca “Ripristina”. Una copia diversa già presente viene messa da parte. Aggiungi anche la cartella Android per riavere foto e video delle chat.',
  'Installa WhatsApp, verifica lo stesso numero e segui i passi mostrati dall’app. Il telefono precedente viene scollegato.',
]

/** The order matters: WhatsApp decides whether to accept the copy, and only while it is being set up. */
export function ChatSteps() {
  const { t } = useTranslation()
  return (
    <div className="mt-2 space-y-2 rounded-lg bg-raised px-3 py-2 text-sm">
      <p className="font-medium">{t('Per riavere le chat')}</p>
      <ol className="list-decimal space-y-1 pl-5">{STEPS.map((step) => <li key={step}>{t(step)}</li>)}</ol>
      <p className="text-muted">{t('WhatsApp garantisce solo il proprio backup su cloud e “Trasferisci chat” tra due telefoni: la copia locale è una possibilità in più, non una certezza.')}</p>
    </div>
  )
}
