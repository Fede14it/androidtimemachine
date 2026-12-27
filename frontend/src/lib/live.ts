import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { getAccessToken, refreshSession } from './api'

const AFFECTED: Record<string, string[]> = {
  backup: ['backups', 'overview', 'devices', 'storage'],
  device: ['devices', 'overview', 'enrollment'],
  job: ['jobs', 'overview', 'storage', 'devices', 'backups'],
  notification: ['notifications', 'restores'],
}

/** Refreshes what an event touches. On reconnection everything is refreshed, as events may be lost. */
export function useLiveEvents() {
  const client = useQueryClient()
  useEffect(() => {
    let socket: WebSocket | null = null
    let timer: ReturnType<typeof setTimeout>
    let stopped = false
    let delay = 1000

    const connect = async () => {
      if (!getAccessToken() && !(await refreshSession())) return
      if (stopped) return
      socket = new WebSocket(`${location.origin.replace(/^http/, 'ws')}/api/v1/ws`)
      socket.onopen = () => socket?.send(getAccessToken() ?? '')
      socket.onmessage = (message) => {
        const { kind } = JSON.parse(message.data) as { kind: string }
        if (kind === 'ready') {
          delay = 1000
          void client.invalidateQueries()
        }
        for (const key of AFFECTED[kind] ?? []) void client.invalidateQueries({ queryKey: [key] })
      }
      socket.onclose = () => {
        if (stopped) return
        timer = setTimeout(() => void refreshSession().then(connect), delay)
        delay = Math.min(delay * 2, 60_000)
      }
    }
    void connect()
    return () => {
      stopped = true
      clearTimeout(timer)
      socket?.close()
    }
  }, [client])
}
