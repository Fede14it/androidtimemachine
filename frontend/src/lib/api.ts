export type Backup = {
  id: string; device_id: string; seq: number | null; status: string; trigger: string; protected: boolean; partial: boolean
  integrity: string; verified_at: string | null; started_at: string; committed_at: string | null
  finished_at: string | null; categories: { category: string; included: boolean; reason: string | null }[]
  client_errors: { path: string; error: string }[]; error: string | null; logical_bytes: number
  file_count: number; uploaded_bytes: number; stored_bytes: number; files_added: number
  files_modified: number; files_deleted: number; files_renamed: number; apps_added: string[]; apps_removed: string[]
}
export type Policy = {
  enabled: boolean; interval_hours: number; preferred_hour: number | null; wifi_only: boolean
  allowed_ssids: string[]; charging_only: boolean; min_battery_percent: number; max_upload_kbps: number | null
  max_file_mb: number | null; max_retries: number; categories: string[]; excluded_folders: string[]
  excluded_extensions: string[]
}
export type Retention = {
  keep_all_hours: number; hourly: number; daily: number; weekly: number; monthly: number; yearly: number
}
export type Device = {
  id: string; name: string; status: 'pending' | 'approved' | 'revoked'; owned: boolean; online: boolean
  info: Record<string, unknown> & { permissions?: Record<string, boolean> }
  created_at: string; last_seen_at: string | null; next_backup_at: string | null; policy: Policy
  retention: Retention; retention_is_default: boolean; backup_count: number; last_backup: Backup | null
  repository: Repository | null
}
export type Repository = {
  physical_bytes: number; uncompressed_bytes: number; integrity: string; integrity_detail: string | null
  last_check_at: string | null; last_prune_at: string | null
}
export type FileItem = {
  id: number; path: string; name: string; category: string; sha256: string; size: number; mtime_ms: number
}
/** An encrypted copy of the chats, made by WhatsApp or WhatsApp Business. `paths` are the folders to restore together. */
export type ChatCopy = { package: string; label: string; paths: string[]; file_count: number; size: number; latest_ms: number }
export type ChatCopies = { included: boolean; reason: string | null; copies: ChatCopy[] }
export type User = { id: string; username: string; email: string | null; role: string; local: boolean }

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message)
  }
}

let accessToken: string | null = null
let refreshing: Promise<boolean> | null = null
let onSignedOut = () => {}

export const getAccessToken = () => accessToken
export const setSignedOutHandler = (handler: () => void) => { onSignedOut = handler }

/** The refresh token is an httpOnly cookie; the access token lives only in memory. */
export function refreshSession(): Promise<boolean> {
  refreshing ??= fetch('/api/v1/auth/refresh', { method: 'POST', headers: { 'X-Requested-With': 'atm' } })
    .then(async (answer) => {
      accessToken = answer.ok ? (await answer.json()).access_token : null
      return answer.ok
    })
    .catch(() => false)
    .finally(() => { refreshing = null })
  return refreshing
}

async function send(path: string, init: RequestInit, retry = true): Promise<Response> {
  const headers = new Headers(init.headers)
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
  const answer = await fetch(`/api/v1${path}`, { ...init, headers })
  if (answer.status === 401 && retry && !path.startsWith('/auth/login')) {
    if (await refreshSession()) return send(path, init, false)
    onSignedOut()
  }
  if (!answer.ok) {
    const body = await answer.json().catch(() => null)
    const detail = body?.detail
    throw new ApiError(answer.status, typeof detail === 'string' ? detail : (detail?.message ?? answer.statusText))
  }
  return answer
}

export async function api<T = void>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const answer = await send(path, {
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
  })
  return answer.status === 204 ? (undefined as T) : answer.json()
}

export const apiUpload = (path: string, file: Blob) => send(path, { method: 'PUT', body: file })
export const apiBlob = async (path: string) => (await send(path, {})).blob()

export async function login(username: string, password: string) {
  const answer = await api<{ access_token: string }>('/auth/login', 'POST', { username, password })
  accessToken = answer.access_token
}

export async function logout() {
  await fetch('/api/v1/auth/logout', { method: 'POST', headers: { 'X-Requested-With': 'atm' } })
  accessToken = null
}

function follow(url: string) {
  const link = document.createElement('a')
  link.href = url
  link.download = ''
  link.click()
}

export async function downloadFile(id: number) {
  const { url } = await api<{ url: string }>(`/files/${id}/ticket`, 'POST')
  follow(`${url}?download=true`)
}

export async function downloadZip(backupId: string, paths: string[]) {
  const { url } = await api<{ url: string }>(`/backups/${backupId}/zip-ticket`, 'POST', { paths })
  follow(url)
}

export async function downloadBlob(path: string, name: string) {
  const url = URL.createObjectURL(await apiBlob(path))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}
