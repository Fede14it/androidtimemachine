import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, ErrorText, Field, Input } from '@/components/ui'
import { api, ApiError, login } from '@/lib/api'

export function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const { t } = useTranslation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const methods = useQuery({ queryKey: ['methods'], queryFn: () => api<{ local: boolean; oidc: boolean }>('/auth/methods') })
  const submit = useMutation({ mutationFn: () => login(username, password), onSuccess: onSignedIn })
  const wrong = submit.error instanceof ApiError && submit.error.status === 401
  return (
    <main className="flex min-h-screen items-center justify-center bg-radial-[at_50%_0%] from-accent/25 to-transparent to-60% p-4">
      <div className="animate-in w-full max-w-sm space-y-6 rounded-2xl border border-line bg-surface p-8">
        <div className="text-center">
          <img src="/icon.svg" alt="" className="mx-auto mb-4 size-14" />
          <h1 className="text-xl font-semibold">Android Time Machine</h1>
        </div>
        <ErrorText error={methods.error} />
        {methods.data?.oidc && (
          <a href="/api/v1/auth/oidc/login" className="flex h-9 items-center justify-center rounded-lg bg-linear-to-r from-[#3b63f3] to-[#7c3aed] text-sm font-medium text-white">{t('Accedi con Single Sign-On')}</a>
        )}
        {methods.data?.local && (
          <form className="space-y-4" onSubmit={(event) => { event.preventDefault(); submit.mutate() }}>
            <Field label={t('Nome utente')}><Input required autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} /></Field>
            <Field label={t('Password')}><Input required type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
            <ErrorText error={wrong ? new Error('Nome utente o password non corretti.') : submit.error} />
            <Button type="submit" className="w-full" variant={methods.data.oidc ? 'outline' : 'primary'} disabled={submit.isPending}>{t('Accedi')}</Button>
          </form>
        )}
      </div>
    </main>
  )
}
