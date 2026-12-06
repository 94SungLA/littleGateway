import { useEffect, useState } from 'react'
import type { Metrics } from './types'

export class ApiError extends Error {
  constructor(public code: string, message: string) { super(message) }
}

export async function api<T>(path: string, signal?: AbortSignal, body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    signal,
    ...(body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-littleGateway-CSRF': '1' }, body: JSON.stringify(body) }),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new ApiError(data?.error?.code ?? 'request_failed', data?.error?.message ?? `HTTP ${response.status}`)
  }
  return response.json()
}

export function useQuery<T>(path: string, interval = 0) {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>({ path })
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      try {
        const data = await api<T>(path, controller.signal)
        if (!controller.signal.aborted) setState({ path, data })
      } catch (error) {
        if (!controller.signal.aborted) setState(old => ({ path, data: old.path === path ? old.data : undefined, error: String((error as Error).message) }))
      } finally {
        if (!controller.signal.aborted && interval) timer = window.setTimeout(load, interval)
      }
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [path, interval, revision])
  const current = state.path === path ? state : { path }
  return { ...current, reload: () => setRevision(value => value + 1) }
}

export function useLive(enabled: boolean) {
  const [metrics, setMetrics] = useState<Metrics>()
  const [connected, setConnected] = useState(false)
  useEffect(() => {
    if (!enabled) return
    let socket: WebSocket
    let timer: number
    let watchdog: number
    let closed = false
    let delay = 1000
    function open() {
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws/metrics`)
      socket.onmessage = event => {
        const value = JSON.parse(event.data) as Metrics
        setMetrics(value)
        setConnected(true)
        clearTimeout(watchdog)
        watchdog = window.setTimeout(() => socket.close(), 30_000)
        delay = 1000
      }
      socket.onclose = () => {
        clearTimeout(watchdog)
        setConnected(false)
        if (!closed) timer = window.setTimeout(open, delay)
        delay = Math.min(delay * 2, 30000)
      }
      socket.onerror = () => socket.close()
    }
    open()
    return () => { closed = true; clearTimeout(timer); clearTimeout(watchdog); socket.close() }
  }, [enabled])
  return { metrics, connected }
}
