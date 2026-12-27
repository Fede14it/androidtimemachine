import { cva, type VariantProps } from 'class-variance-authority'
import { LoaderCircle, X, type LucideIcon } from 'lucide-react'
import { Dialog as Radix } from 'radix-ui'
import type { ComponentProps, ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/format'
import type { Tone } from '@/lib/labels'

const button = cva(
  'inline-flex items-center justify-center gap-2 rounded-lg text-sm font-medium transition disabled:opacity-50 disabled:cursor-not-allowed [&_svg]:size-4 [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        primary: 'bg-linear-to-r from-[#3b63f3] to-[#7c3aed] text-white hover:brightness-110',
        outline: 'border border-line bg-surface hover:bg-raised',
        ghost: 'text-muted hover:bg-raised hover:text-text',
        danger: 'border border-bad/40 text-bad hover:bg-bad/10',
      },
      size: { md: 'h-9 px-4', sm: 'h-8 px-3', icon: 'size-9' },
    },
    defaultVariants: { variant: 'outline', size: 'md' },
  },
)
export function Button({ className, variant, size, ...props }: ComponentProps<'button'> & VariantProps<typeof button>) {
  return <button type="button" className={cn(button({ variant, size }), className)} {...props} />
}

export const Card = ({ className, ...props }: ComponentProps<'section'>) => (
  <section className={cn('animate-in rounded-xl border border-line bg-surface p-5', className)} {...props} />
)
export const CardTitle = ({ children, action }: { children: ReactNode; action?: ReactNode }) => (
  <div className="mb-4 flex items-center justify-between gap-3">
    <h2 className="font-semibold">{children}</h2>
    {action}
  </div>
)

const field = 'h-9 w-full rounded-lg border border-line bg-raised px-3 text-sm placeholder:text-muted'
export const Input = ({ className, ...props }: ComponentProps<'input'>) => <input className={cn(field, className)} {...props} />
export const Select = ({ className, ...props }: ComponentProps<'select'>) => <select className={cn(field, className)} {...props} />
export const Field = ({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) => (
  <label className="block space-y-1.5 text-sm">
    <span className="font-medium">{label}</span>
    {children}
    {hint && <span className="block text-xs text-muted">{hint}</span>}
  </label>
)
export const Checkbox = ({ label, ...props }: ComponentProps<'input'> & { label: string }) => (
  <label className="flex items-center gap-2 text-sm">
    <input type="checkbox" className="size-4 accent-primary" {...props} />
    {label}
  </label>
)

const TONES: Record<Tone, string> = {
  good: 'text-good bg-good/10', warn: 'text-warn bg-warn/10', bad: 'text-bad bg-bad/10',
  info: 'text-primary bg-primary/10', muted: 'text-muted bg-raised',
}
export function Badge({ value }: { value: [string, Tone] | undefined }) {
  const { t } = useTranslation()
  const [label, tone] = value ?? ['—', 'muted']
  return <span className={cn('inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap', TONES[tone])}>{t(label)}</span>
}

export const Page = ({ title, description, action, children }: {
  title: string; description?: string; action?: ReactNode; children: ReactNode
}) => (
  <div className="space-y-5">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-muted">{description}</p>}
      </div>
      {action}
    </header>
    {children}
  </div>
)

export function Empty({ icon: Icon, title, children }: { icon: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 px-4 py-14 text-center">
      <span className="rounded-2xl bg-raised p-4 text-accent"><Icon className="size-7" /></span>
      <p className="font-medium">{title}</p>
      {children && <div className="max-w-lg text-sm text-muted">{children}</div>}
    </div>
  )
}

const ERRORS: Record<number, string> = {
  403: 'Non hai i permessi per questa operazione.', 404: 'Elemento non trovato.',
  410: 'Nessun backup conserva più questa versione.', 429: 'Troppi tentativi: riprova tra un minuto.',
  502: 'Il server non è raggiungibile.', 503: 'Il server non è pronto.', 507: 'Lo spazio sul server è quasi esaurito.',
}
export function ErrorText({ error }: { error: unknown }) {
  const { t } = useTranslation()
  if (!error) return null
  const known = error instanceof ApiError ? ERRORS[error.status] : 'Il server non è raggiungibile.'
  const detail = error instanceof Error ? error.message : String(error)
  return <p role="alert" className="rounded-lg bg-bad/10 px-3 py-2 text-sm text-bad">{t(known ?? detail)}</p>
}

/** Loading and error states of a query, so that no page can forget them. */
export function Loaded<T>({ query, children }: {
  query: { data: T | undefined; error: unknown }; children: (data: T) => ReactNode
}) {
  if (query.data !== undefined) return children(query.data)
  if (query.error) return <ErrorText error={query.error} />
  return <div className="flex justify-center py-14 text-muted"><LoaderCircle className="size-6 animate-spin" /></div>
}

export function Modal({ open, onClose, title, wide, children }: {
  open: boolean; onClose: () => void; title: string; wide?: boolean; children: ReactNode
}) {
  const { t } = useTranslation()
  return (
    <Radix.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <Radix.Portal>
        <Radix.Overlay className="fixed inset-0 z-40 bg-black/60" />
        <Radix.Content
          aria-describedby={undefined}
          className={cn('fixed top-1/2 left-1/2 z-50 max-h-[92vh] w-[calc(100vw-2rem)] -translate-1/2 overflow-y-auto rounded-2xl border border-line bg-surface p-6', wide ? 'max-w-5xl' : 'max-w-lg')}
        >
          <div className="mb-4 flex items-start justify-between gap-4">
            <Radix.Title className="text-lg font-semibold break-all">{title}</Radix.Title>
            <Radix.Close className="rounded-lg p-1 text-muted hover:bg-raised" aria-label={t('Chiudi')}><X className="size-5" /></Radix.Close>
          </div>
          {children}
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  )
}

export const Table = ({ head, children }: { head: string[]; children: ReactNode }) => (
  <div className="overflow-x-auto">
    <table className="w-full text-left text-sm">
      <thead className="text-xs text-muted"><tr>{head.map((label, i) => <th key={i} className="px-3 py-2 font-medium whitespace-nowrap">{label}</th>)}</tr></thead>
      <tbody className="divide-y divide-line [&_td]:px-3 [&_td]:py-2.5">{children}</tbody>
    </table>
  </div>
)

export const Stat = ({ icon: Icon, label, value, detail }: {
  icon: LucideIcon; label: string; value: ReactNode; detail?: ReactNode
}) => (
  <Card className="p-4">
    <div className="flex items-center gap-2 text-sm text-muted"><Icon className="size-4 text-accent" />{label}</div>
    <p className="mt-2 text-2xl font-semibold">{value}</p>
    {detail && <p className="mt-1 text-xs text-muted">{detail}</p>}
  </Card>
)
