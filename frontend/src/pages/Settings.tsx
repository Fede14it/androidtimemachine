import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge, Button, Card, CardTitle, ErrorText, Field, Input, Loaded, Page, Select, Table } from '@/components/ui'
import { api, type User } from '@/lib/api'
import { formatDate } from '@/lib/format'

type Channel = { id: string; kind: string; name: string; min_severity: string; last_error: string | null }
type Account = User & { active: boolean; sso: boolean }
type Event = { id: number; at: string; actor: string; action: string; target: string | null; ip: string | null }
const ROLES: Record<string, string> = { admin: 'Amministratore', user: 'Utente', readonly: 'Sola lettura' }
const CHANNELS: Record<string, { label: string; fields: [string, string, string?][] }> = {
  webhook: { label: 'Webhook (n8n, Home Assistant)', fields: [['url', 'URL'], ['token', 'Token Bearer (facoltativo)', 'password']] },
  telegram: { label: 'Telegram', fields: [['bot_token', 'Token del bot', 'password'], ['chat_id', 'ID della chat']] },
  smtp: { label: 'Email (SMTP con STARTTLS)', fields: [['host', 'Server'], ['port', 'Porta (587)', 'number'], ['username', 'Utente'], ['password', 'Password', 'password'], ['sender', 'Mittente', 'email'], ['recipient', 'Destinatario', 'email']] },
}
const REQUIRED = new Set(['url', 'bot_token', 'chat_id', 'host', 'sender', 'recipient'])

/** Values of the filled fields of a form. */
const read = (event: FormEvent<HTMLFormElement>) => {
  event.preventDefault()
  return Object.fromEntries([...new FormData(event.currentTarget)].filter(([, v]) => v !== '')) as Record<string, string>
}

function Password() {
  const { t } = useTranslation()
  const save = useMutation({ mutationFn: (body: Record<string, string>) => api('/auth/password', 'POST', body) })
  return (
    <Card><CardTitle>{t('Password')}</CardTitle><form className="max-w-sm space-y-4" onSubmit={(e) => save.mutate(read(e))}>
      <Field label={t('Password attuale')}><Input name="current_password" type="password" required autoComplete="current-password" /></Field>
      <Field label={t('Nuova password')} hint={t('Almeno 12 caratteri. Gli altri accessi verranno chiusi.')}><Input name="new_password" type="password" required minLength={12} autoComplete="new-password" /></Field>
      <ErrorText error={save.error} />{save.isSuccess && <p className="text-sm text-good">{t('Password cambiata.')}</p>}<Button type="submit">{t('Cambia password')}</Button></form></Card>
  )
}

function Channels() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [kind, setKind] = useState('webhook')
  const query = useQuery({ queryKey: ['channels'], queryFn: () => api<Channel[]>('/notification-channels') })
  const refresh = () => client.invalidateQueries({ queryKey: ['channels'] })
  const add = useMutation({
    mutationFn: ({ name, min_severity, port, ...config }: Record<string, string>) => api('/notification-channels', 'POST', { kind, name, min_severity, config: port ? { ...config, port: Number(port) } : config }), onSuccess: refresh,
  })
  const remove = useMutation({ mutationFn: (id: string) => api(`/notification-channels/${id}`, 'DELETE'), onSuccess: refresh })
  const test = useMutation({ mutationFn: () => api('/notifications/test', 'POST'), onSuccess: () => setTimeout(refresh, 5000) })
  return (
    <Card><CardTitle action={!!query.data?.length && <Button size="sm" onClick={() => test.mutate()}>{t('Invia una prova')}</Button>}>{t('Canali di notifica')}</CardTitle>
      <ul className="mb-4 space-y-2 text-sm">{query.data?.map((c) => <li key={c.id} className="flex items-center gap-3"><span className="flex-1">{c.name}<span className="block text-xs text-muted">{t(CHANNELS[c.kind]!.label)}</span>{c.last_error && <span className="block text-xs break-all text-bad">{c.last_error}</span>}</span><Button size="sm" variant="ghost" onClick={() => remove.mutate(c.id)}>{t('Rimuovi')}</Button></li>)}</ul>
      <form key={`${kind}-${add.isSuccess}`} className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => add.mutate(read(e))}>
        <Field label={t('Tipo')}><Select value={kind} onChange={(e) => setKind(e.target.value)}>{Object.entries(CHANNELS).map(([k, c]) => <option key={k} value={k}>{t(c.label)}</option>)}</Select></Field>
        <Field label={t('Nome')}><Input name="name" required /></Field>
        {CHANNELS[kind]!.fields.map(([name, label, type]) => <Field key={name} label={t(label)}><Input name={name} type={type ?? 'text'} required={REQUIRED.has(name)} autoComplete="off" /></Field>)}
        <Field label={t('Invia')}><Select name="min_severity"><option value="info">{t('Tutte le notifiche')}</option><option value="warning">{t('Avvisi ed errori')}</option><option value="error">{t('Solo errori')}</option></Select></Field>
        <div className="space-y-3 sm:col-span-2"><ErrorText error={add.error ?? remove.error ?? test.error} /><Button type="submit">{t('Aggiungi canale')}</Button></div></form></Card>
  )
}

function Users({ me }: { me: User }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const query = useQuery({ queryKey: ['users'], queryFn: () => api<Account[]>('/users') })
  const refresh = () => client.invalidateQueries({ queryKey: ['users'] })
  const add = useMutation({ mutationFn: (body: Record<string, string>) => api('/users', 'POST', body), onSuccess: refresh })
  const change = useMutation({ mutationFn: ({ id, ...body }: { id: string; role?: string; active?: boolean }) => api(`/users/${id}`, 'PATCH', body), onSuccess: refresh })
  return (
    <Card><CardTitle>{t('Utenti')}</CardTitle>
      <Loaded query={query}>{(users) => <Table head={['Nome', 'Accesso', 'Ruolo', 'Stato', ''].map((h) => t(h))}>{users.map((u) => (
        <tr key={u.id}><td>{u.username}</td><td>{u.sso ? 'SSO' : t('Locale')}</td>
          <td>{u.id === me.id || u.sso ? t(ROLES[u.role]!) : <Select aria-label={`${t('Ruolo di')} ${u.username}`} className="w-auto" value={u.role} onChange={(e) => change.mutate({ id: u.id, role: e.target.value })}>{Object.entries(ROLES).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}</Select>}</td>
          <td><Badge value={u.active ? ['Attivo', 'good'] : ['Disattivato', 'muted']} /></td><td>{u.id !== me.id && <Button size="sm" variant="ghost" onClick={() => change.mutate({ id: u.id, active: !u.active })}>{u.active ? t('Disattiva') : t('Riattiva')}</Button>}</td></tr>
      ))}</Table>}</Loaded>
      <form className="mt-5 grid gap-4 border-t border-line pt-5 sm:grid-cols-3" onSubmit={(e) => add.mutate(read(e))}>
        <Field label={t('Nuovo utente')}><Input name="username" required pattern="\S+" autoComplete="off" /></Field><Field label={t('Password iniziale')}><Input name="password" type="password" required minLength={12} autoComplete="new-password" /></Field>
        <Field label={t('Ruolo')}><Select name="role" defaultValue="user">{Object.entries(ROLES).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}</Select></Field>
        <div className="space-y-3 sm:col-span-3"><ErrorText error={add.error ?? change.error} /><Button type="submit">{t('Crea utente')}</Button></div></form></Card>
  )
}

function Audit() {
  const { t } = useTranslation()
  const query = useQuery({ queryKey: ['audit'], queryFn: () => api<Event[]>('/audit') })
  return <Card><CardTitle>{t('Registro di sicurezza')}</CardTitle><Loaded query={query}>{(events) => <div className="max-h-96 overflow-y-auto"><Table head={['Data', 'Utente', 'Azione', 'Oggetto', 'Indirizzo'].map((h) => t(h))}>{events.map((e) => <tr key={e.id}><td className="whitespace-nowrap">{formatDate(e.at)}</td><td>{e.actor}</td><td className="font-mono text-xs">{e.action}</td><td className="font-mono text-xs break-all">{e.target ?? '—'}</td><td>{e.ip}</td></tr>)}</Table></div>}</Loaded></Card>
}

export default function Settings({ user }: { user: User }) {
  const { t } = useTranslation()
  return <Page title={t('Impostazioni')}>{user.local && <Password />}{user.role === 'admin' && <><Channels /><Users me={user} /><Audit /></>}{!user.local && user.role !== 'admin' && <Card><p className="text-sm text-muted">{t('Il tuo account è gestito dal Single Sign-On.')}</p></Card>}</Page>
}
