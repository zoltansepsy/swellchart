import type { LiveKline } from '@/features/prices/sources'

export type StreamStatus = 'connecting' | 'live' | 'reconnecting' | 'paused'

export interface WebSocketLike {
  onopen: ((event: unknown) => void) | null
  onmessage: ((event: { data: unknown }) => void) | null
  onclose: ((event: unknown) => void) | null
  onerror: ((event: unknown) => void) | null
  send(data: string): void
  close(): void
}

export interface KlineStreamOptions {
  url: string
  parse: (data: unknown) => LiveKline | null
  onKline: (kline: LiveKline) => void
  onStatus: (status: StreamStatus) => void
  /** Runs at the first message of every connection after the first: refetch what was missed. */
  onResume?: () => void
  /** Sent right after the socket opens (Bybit subscribes by message). */
  subscribe?: string
  /** Sent every `everyMs` while the socket is open (Bybit drops idle connections). */
  heartbeat?: { message: string; everyMs: number }
  deps?: {
    WebSocket?: new (url: string) => WebSocketLike
    setTimeout?: (fn: () => void, ms: number) => unknown
    clearTimeout?: (id: unknown) => void
    random?: () => number
    target?: Pick<Window, 'addEventListener' | 'removeEventListener'>
    doc?: Pick<Document, 'addEventListener' | 'removeEventListener' | 'visibilityState'>
  }
}

export const WATCHDOG_MS = 30_000
export const HIDDEN_CLOSE_MS = 60_000
const BACKOFF_BASE_MS = 1_000
const BACKOFF_MAX_MS = 30_000

/**
 * A candle stream that survives bad networks. "Live" means a message arrived, not that the socket
 * opened. A closed or silent (30 s) socket is reopened after a jittered backoff of 1 s doubling
 * to 30 s; a tab hidden for 60 s drops it and showing the tab reopens it; coming back online
 * reopens it at once. Returns the function that closes the stream; it is safe to call twice.
 */
export function openKlineStream(opts: KlineStreamOptions): () => void {
  const { url, parse, onKline, onStatus, onResume, subscribe, heartbeat } = opts
  const deps = opts.deps ?? {}
  const Socket = deps.WebSocket ?? (WebSocket as unknown as new (url: string) => WebSocketLike)
  const setTimer = deps.setTimeout ?? ((fn, ms) => globalThis.setTimeout(fn, ms))
  const clearTimer =
    deps.clearTimeout ?? ((id) => globalThis.clearTimeout(id as ReturnType<typeof setTimeout>))
  const random = deps.random ?? Math.random
  const target = deps.target ?? window
  const doc = deps.doc ?? document

  let socket: WebSocketLike | null = null
  let stopped = false
  let status: StreamStatus | null = null
  let attempt = 0
  let connections = 0 // connections that delivered a message
  let gotMessage = false
  let reconnectTimer: unknown = null
  let watchdogTimer: unknown = null
  let heartbeatTimer: unknown = null
  let hiddenTimer: unknown = null

  const setStatus = (next: StreamStatus) => {
    if (next === status) return
    status = next
    onStatus(next)
  }
  const clear = (id: unknown) => {
    if (id !== null) clearTimer(id)
  }

  const armWatchdog = () => {
    clear(watchdogTimer)
    watchdogTimer = setTimer(() => dropped(socket), WATCHDOG_MS)
  }

  const beat = () => {
    if (!heartbeat) return
    heartbeatTimer = setTimer(() => {
      socket?.send(heartbeat.message)
      beat()
    }, heartbeat.everyMs)
  }

  /** Closes the socket without its handlers firing, and stops its timers. */
  const release = () => {
    clear(watchdogTimer)
    clear(heartbeatTimer)
    watchdogTimer = heartbeatTimer = null
    const ws = socket
    socket = null
    if (ws) {
      ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null
      try {
        ws.close()
      } catch {
        // Already closed.
      }
    }
  }

  const connect = () => {
    reconnectTimer = null
    gotMessage = false
    const ws = new Socket(url)
    socket = ws
    ws.onopen = () => {
      if (ws !== socket) return
      if (subscribe) ws.send(subscribe)
      beat()
      armWatchdog()
    }
    ws.onmessage = (event) => {
      if (ws !== socket) return
      let value: unknown
      try {
        value = typeof event.data === 'string' ? JSON.parse(event.data) : null
      } catch {
        return
      }
      const kline = parse(value)
      if (!kline) return
      armWatchdog()
      if (!gotMessage) {
        gotMessage = true
        attempt = 0
        connections++
        setStatus('live')
        if (connections > 1) onResume?.()
      }
      onKline(kline)
    }
    ws.onclose = ws.onerror = () => dropped(ws)
  }

  const dropped = (ws: WebSocketLike | null) => {
    if (stopped || ws !== socket) return
    release()
    const ceiling = Math.min(BACKOFF_MAX_MS, BACKOFF_BASE_MS * 2 ** attempt)
    attempt++
    setStatus('reconnecting')
    reconnectTimer = setTimer(connect, ceiling / 2 + (random() * ceiling) / 2)
  }

  const reconnectNow = () => {
    clear(reconnectTimer)
    reconnectTimer = null
    release()
    attempt = 0
    connect()
  }

  const onVisibility = () => {
    if (stopped) return
    if (doc.visibilityState === 'hidden') {
      if (hiddenTimer === null) {
        hiddenTimer = setTimer(() => {
          hiddenTimer = null
          clear(reconnectTimer)
          reconnectTimer = null
          release()
          setStatus('paused')
        }, HIDDEN_CLOSE_MS)
      }
      return
    }
    clear(hiddenTimer)
    hiddenTimer = null
    if (status === 'paused') {
      setStatus('connecting')
      reconnectNow()
    }
  }

  const onOnline = () => {
    if (stopped || status === 'live' || status === 'paused') return
    reconnectNow()
  }

  setStatus('connecting')
  connect()
  target.addEventListener('online', onOnline)
  doc.addEventListener('visibilitychange', onVisibility)
  // A chart opened in a hidden tab (a background tab, a restored PWA) pauses after 60 s too.
  onVisibility()

  return () => {
    if (stopped) return
    stopped = true
    clear(reconnectTimer)
    clear(hiddenTimer)
    reconnectTimer = hiddenTimer = null
    release()
    target.removeEventListener('online', onOnline)
    doc.removeEventListener('visibilitychange', onVisibility)
  }
}
