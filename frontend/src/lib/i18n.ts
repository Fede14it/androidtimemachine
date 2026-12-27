import i18next from 'i18next'
import { initReactI18next } from 'react-i18next'

// Italian sentences are the keys. A translation is one more dictionary, such as { 'Dispositivi': 'Devices' }.
void i18next.use(initReactI18next).init({
  lng: 'it',
  fallbackLng: false,
  resources: { it: { translation: {} } },
  keySeparator: false,
  nsSeparator: false,
  interpolation: { escapeValue: false },
})

export default i18next
