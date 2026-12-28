export const CATEGORIES: Record<string, { label: string; recovery: string }> = {
  dcim: { label: 'Foto e video (DCIM)', recovery: 'Completo' },
  pictures: { label: 'Immagini', recovery: 'Completo' },
  screenshots: { label: 'Screenshot', recovery: 'Completo' },
  movies: { label: 'Video', recovery: 'Completo' },
  music: { label: 'Musica', recovery: 'Completo' },
  documents: { label: 'Documenti', recovery: 'Completo' },
  download: { label: 'Download', recovery: 'Completo' },
  recordings: { label: 'Registrazioni audio', recovery: 'Completo' },
  whatsapp: { label: 'Contenuti WhatsApp', recovery: 'File multimediali e copia cifrata delle chat, da riaprire con WhatsApp' },
  telegram: { label: 'Contenuti Telegram', recovery: 'Solo file salvati nella memoria condivisa' },
  custom: { label: 'Cartelle personalizzate', recovery: 'Completo' },
  contacts: { label: 'Contatti', recovery: 'Completo in formato VCF' },
  calendar: { label: 'Calendari', recovery: 'Eventi in formato ICS' },
  messages: { label: 'SMS e MMS', recovery: 'SMS reimportabili sul telefono; MMS solo da consultare' },
  call_log: { label: 'Registro chiamate', recovery: 'Consultazione' },
  app_inventory: { label: 'Elenco applicazioni', recovery: 'Elenco e versioni, senza dati privati' },
  apks: { label: 'Pacchetti APK', recovery: 'Reinstallazione con conferma, senza dati privati' },
}
export const categoryLabel = (key: string) => CATEGORIES[key]?.label ?? key

export type Tone = 'good' | 'warn' | 'bad' | 'info' | 'muted'
export const BACKUP_STATUS: Record<string, [string, Tone]> = {
  uploading: ['In caricamento', 'info'], queued: ['In coda', 'info'], processing: ['In elaborazione', 'info'],
  published: ['Completato', 'good'], failed: ['Non riuscito', 'bad'], aborted: ['Interrotto', 'warn'],
  expired: ['Eliminato', 'muted'],
}
export const INTEGRITY: Record<string, [string, Tone]> = {
  unverified: ['Non verificato', 'muted'], sampled: ['Verificato a campione', 'good'],
  verified: ['Verificato', 'good'], corrupt: ['Danneggiato', 'bad'],
}
export const DEVICE_STATUS: Record<string, [string, Tone]> = {
  pending: ['Da approvare', 'warn'], approved: ['Approvato', 'good'], revoked: ['Revocato', 'bad'],
}
export const JOB_STATUS: Record<string, [string, Tone]> = {
  queued: ['In coda', 'info'], running: ['In corso', 'info'], succeeded: ['Riuscito', 'good'],
  failed: ['Non riuscito', 'bad'],
}
export const RESTORE_STATUS: Record<string, [string, Tone]> = {
  pending: ['In attesa del telefono', 'info'], running: ['In corso', 'info'], completed: ['Completato', 'good'],
  partial: ['Completato con errori', 'warn'], cancelled: ['Annullato', 'muted'],
}
export const JOB_KIND: Record<string, string> = {
  finalize_backup: 'Creazione del backup', apply_retention: 'Applicazione della retention',
  delete_backup: 'Eliminazione di un backup', prune_repository: 'Recupero dello spazio',
  check_repository: 'Controllo del repository', verify_backup: 'Verifica completa di un backup',
  deliver_notification: 'Invio di una notifica',
}
export const PERMISSIONS: Record<string, string> = {
  all_files: 'Accesso a tutti i file', contacts: 'Contatti', calendar: 'Calendario', sms: 'SMS',
  call_log: 'Registro chiamate', notifications: 'Notifiche', battery_unrestricted: 'Batteria senza restrizioni',
}
/** The content that needs each permission. The app asks for these only when that content is chosen. */
const NEEDED_BY: Record<string, string> = { contacts: 'contacts', calendar: 'calendar', sms: 'messages', call_log: 'call_log' }
export const permissionBadge = (key: string, granted: boolean, chosen: string[]): [string, Tone] => {
  const content = NEEDED_BY[key]
  if (granted) return ['Concesso', 'good']
  return content && !chosen.includes(content) ? ['Non serve', 'muted'] : ['Non concesso', 'warn']
}
export const VIRTUAL_STATUS: Record<string, [string, Tone]> = {
  creating: ['Creazione', 'info'], starting: ['Avvio di Android', 'info'], recovering: ['Recupero dei dati', 'info'],
  running: ['Acceso', 'good'], stopping: ['Spegnimento', 'info'], stopped: ['Spento', 'muted'],
  failed: ['Non riuscito', 'bad'], missing: ['Non più presente', 'muted'], unreachable: ['Stato sconosciuto', 'warn'],
}
export const VIRTUAL_PARTS: Record<string, string> = {
  files: 'File', contacts: 'Contatti', calls: 'Chiamate', messages: 'SMS', apps: 'Applicazioni, senza i loro dati',
}
export const VIRTUAL_STEP: Record<string, string> = {
  files: 'Copia dei file', contacts: 'Scrittura dei contatti', calls: 'Scrittura delle chiamate',
  messages: 'Scrittura degli SMS', apps: 'Installazione delle applicazioni', snapshot_save: 'Salvataggio dello snapshot',
  snapshot_load: 'Ritorno allo snapshot', snapshot_delete: 'Eliminazione dello snapshot',
}
