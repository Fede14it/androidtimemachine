import { ArrowLeft, Circle, Power, RotateCw, Square, Volume1, Volume2 } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/components/ui'
import { getAccessToken, refreshSession } from '@/lib/api'
import { codecOf, readPacket } from '@/lib/video'

// Android key codes.
const BUTTONS = [
  ['Indietro', 4, ArrowLeft], ['Home', 3, Circle], ['App recenti', 187, Square],
  ['Abbassa il volume', 25, Volume1], ['Alza il volume', 24, Volume2], ['Accensione', 26, Power],
] as const
const KEYS: Record<string, number> = {
  Enter: 66, Backspace: 67, Delete: 112, Tab: 61, Escape: 4, ArrowUp: 19, ArrowDown: 20, ArrowLeft: 21,
  ArrowRight: 22, Home: 122, End: 123, PageUp: 92, PageDown: 93,
}
type State = 'connecting' | 'live' | 'lost' | 'unsupported'

/** The phone's own H.264 video, decoded by the browser; touches and keys go back on the same connection. */
export function PhoneScreen({ id }: { id: string }) {
  const { t } = useTranslation()
  const canvas = useRef<HTMLCanvasElement>(null)
  const socket = useRef<WebSocket>(null)
  const [state, setState] = useState<State>('VideoDecoder' in window ? 'connecting' : 'unsupported')

  useEffect(() => {
    if (!('VideoDecoder' in window)) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    let decoder: VideoDecoder | null = null

    const connect = async () => {
      if (!getAccessToken() && !(await refreshSession())) return
      if (stopped) return
      let config: Uint8Array | null = null
      const current = new WebSocket(`${location.origin.replace(/^http/, 'ws')}/api/v1/virtual/${id}/screen`)
      socket.current = current
      current.binaryType = 'arraybuffer'
      current.onopen = () => current.send(getAccessToken() ?? '')
      const paint = (frame: VideoFrame) => {
        const target = canvas.current
        if (target) {
          if (target.width !== frame.displayWidth || target.height !== frame.displayHeight) {
            target.width = frame.displayWidth
            target.height = frame.displayHeight
          }
          target.getContext('2d')?.drawImage(frame, 0, 0)
          setState('live')
        }
        frame.close()
      }
      current.onmessage = (message: MessageEvent<ArrayBuffer>) => {
        const packet = readPacket(message.data)
        if (packet.kind === 'size') return
        if (packet.kind === 'config') {
          config = packet.data
          if (decoder?.state !== 'closed') decoder?.close()
          decoder = new VideoDecoder({ output: paint, error: () => current.close() })
          decoder.configure({ codec: codecOf(config), optimizeForLatency: true })
          return
        }
        if (decoder?.state !== 'configured') return
        // The parameters travel in front of the first key frame, as the decoder expects without a container.
        const data = packet.kind === 'key' && config ? new Uint8Array([...config, ...packet.data]) : packet.data
        if (packet.kind === 'key') config = null
        decoder.decode(new EncodedVideoChunk({ type: packet.kind, timestamp: packet.time, data }))
      }
      current.onclose = () => {
        if (stopped) return
        setState('lost')
        timer = setTimeout(() => void refreshSession().then(connect), 2000)
      }
    }
    void connect()
    return () => {
      stopped = true
      clearTimeout(timer)
      socket.current?.close()
      if (decoder && decoder.state !== 'closed') decoder.close()
    }
  }, [id])

  const send = useCallback((message: object) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(message))
  }, [])
  const press = (code: number, meta = 0) => {
    for (const action of [0, 1]) send({ type: 'key', action, code, meta })
  }
  const position = (x: number, y: number) => {
    const { left, top, width, height } = canvas.current!.getBoundingClientRect()
    const size = { width: canvas.current!.width, height: canvas.current!.height }
    const inside = (value: number, limit: number) => Math.max(0, Math.min(limit, Math.round(value)))
    return { ...size, x: inside((x - left) / width * size.width, size.width), y: inside((y - top) / height * size.height, size.height) }
  }
  const pointers = useRef(new Map<number, number>())
  const touch = (action: 0 | 1 | 2, event: PointerEvent<HTMLCanvasElement>) => {
    const known = pointers.current
    if (action === 0) {
      event.currentTarget.setPointerCapture(event.pointerId)
      known.set(event.pointerId, [0, 1, 2, 3, 4, 5, 6, 7, 8, 9].find((n) => ![...known.values()].includes(n)) ?? 9)
    }
    const pointer = known.get(event.pointerId)
    if (pointer === undefined) return
    if (action === 1) known.delete(event.pointerId)
    send({ type: 'touch', action, pointer, ...position(event.clientX, event.clientY) })
  }
  const type = (event: KeyboardEvent) => {
    if (event.ctrlKey || event.metaKey || event.nativeEvent.isComposing) return
    if (event.key in KEYS) press(KEYS[event.key]!, event.shiftKey ? 1 : 0)
    else if ([...event.key].length === 1) send({ type: 'text', text: event.key })
    else return
    event.preventDefault()
  }

  if (state === 'unsupported') {
    return <p className="rounded-lg bg-warn/10 px-3 py-2 text-sm text-warn">{t('Lo schermo richiede una connessione HTTPS e un browser recente, come Chrome, Edge, Safari o Firefox.')}</p>
  }
  return (
    <div className="flex flex-col items-center gap-3">
      <div className="relative">
        <canvas
          ref={canvas} width={576} height={1280} tabIndex={0} aria-label={t('Schermo del telefono virtuale')} data-state={state}
          className="max-h-[70vh] w-auto max-w-full touch-none rounded-xl border border-line bg-black outline-offset-2"
          onPointerDown={(event) => touch(0, event)} onPointerMove={(event) => touch(2, event)}
          onPointerUp={(event) => touch(1, event)} onPointerCancel={(event) => touch(1, event)}
          onWheel={(event) => send({ type: 'scroll', lines: -Math.sign(event.deltaY), ...position(event.clientX, event.clientY) })}
          onKeyDown={type}
        />
        {state !== 'live' && <p role="status" className="absolute inset-x-0 top-1/2 text-center text-sm text-white">{t(state === 'lost' ? 'Collegamento interrotto: nuovo tentativo…' : 'Collegamento allo schermo…')}</p>}
      </div>
      <div className="flex flex-wrap justify-center gap-1">
        {BUTTONS.map(([label, code, Icon]) => <Button key={code} variant="ghost" size="icon" aria-label={t(label)} title={t(label)} onClick={() => press(code)}><Icon /></Button>)}
        <Button variant="ghost" size="icon" aria-label={t('Ruota lo schermo')} title={t('Ruota lo schermo')} onClick={() => send({ type: 'rotate' })}><RotateCw /></Button>
      </div>
      <p className="text-xs text-muted">{t('Tocca lo schermo per scrivere con la tastiera del computer.')}</p>
    </div>
  )
}
