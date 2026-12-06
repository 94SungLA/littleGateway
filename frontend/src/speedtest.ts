import { api } from './api'

export type Mode = 'tailscale' | 'internet' | 'lan'
export type Preset = 'quick' | 'standard' | 'extended'
export type Phase = 'preparing' | 'latency' | 'download' | 'upload' | 'finalizing' | 'completed' | 'cancelled' | 'failed'
export type Sample = { seconds: number; mbps: number }
export type Results = {
  id: string; at: number; mode: Mode; client: string; target: string | null; location: string | null;
  download_mbps: number | null; upload_mbps: number | null; peak_download_mbps: number | null; peak_upload_mbps: number | null;
  latency_ms: number | null; download_latency_ms: number | null; upload_latency_ms: number | null;
  jitter_ms: number | null; packet_loss_percent: number | null; connection: string | null; cpu_average: number | null; cpu_peak: number | null;
  duration_seconds: number; download_bytes: number | null; upload_bytes: number | null; transfer_bytes: number | null;
  status: Phase; error: string | null
}
export type LiveTest = Results & {
  seconds_per_direction: number; max_bytes: number; elapsed: number; download_count: number; upload_count: number;
  cpu_current: number | null; download_series: Sample[]; upload_series: Sample[]
}
export type Capabilities = {
  can_start: boolean; busy: boolean; active_id: string | null; cooldown_seconds: number; max_mib: number;
  rate_mbps: number; udp_mbps: number; iperf_available: boolean;
  internet: { id: string; label: string; location: string }[]; lan: { id: string; label: string }[];
  presets: Record<Preset, number>
}
export type Cursor = { at: number; id: string }
export type History = { tests: Results[]; next: Cursor | null }
export const terminal = new Set<Phase>(['completed', 'cancelled', 'failed'])
export const stages: Phase[] = ['preparing', 'latency', 'download', 'upload', 'finalizing', 'completed']
const blockSize = 512 * 1024

function wait(ms: number, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) { reject(signal.reason); return }
    const timer = window.setTimeout(() => {
      signal?.removeEventListener('abort', abort)
      resolve()
    }, ms)
    function abort() { window.clearTimeout(timer); reject(signal?.reason) }
    signal?.addEventListener('abort', abort, { once: true })
  })
}

function binary(size: number) {
  const value = new Uint8Array(size)
  for (let offset = 0; offset < size; offset += 65536) crypto.getRandomValues(value.subarray(offset, offset + 65536))
  return value
}

export class BrowserTest {
  private readonly path: string
  private readonly headers: Record<string, string>
  private readonly controller = new AbortController()
  private socket?: WebSocket

  constructor(public readonly test: LiveTest, private readonly token: string) {
    this.path = `/speedtest/${test.id}`
    this.headers = { 'X-Speed-Test-Token': this.token }
  }

  close() {
    this.controller.abort()
    this.socket?.close()
  }

  async cancel() {
    this.close()
    try { await api(`${this.path}/cancel`, undefined, {}) } catch { /* Closing the control connection also cancels it. */ }
  }

  async run(update: (value: LiveTest) => void, graph: (points: Sample[]) => void) {
    const signal = this.controller.signal
    const url = `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws/speedtest/${this.test.id}`
    const socket = this.socket = new WebSocket(url)
    let resolveReady: () => void
    let resolveDone: (test: LiveTest) => void
    let rejectReady: (reason?: unknown) => void
    let rejectDone: (reason?: unknown) => void
    const ready = new Promise<void>((resolve, reject) => { resolveReady = resolve; rejectReady = reject })
    const done = new Promise<LiveTest>((resolve, reject) => { resolveDone = resolve; rejectDone = reject })
    // Both promises are observed even when the server disconnects during the other phase.
    void ready.catch(() => {})
    void done.catch(() => {})
    let ended = false
    socket.onmessage = event => {
      const next = JSON.parse(event.data) as LiveTest
      update(next)
      if (next.status === 'latency' || (this.test.mode !== 'tailscale' && next.status !== 'preparing')) resolveReady()
      if (terminal.has(next.status)) {
        ended = true
        resolveDone(next)
        if (next.status !== 'completed') this.controller.abort()
      }
    }
    socket.onclose = () => {
      if (ended) return
      const reason = new Error('speedtest_disconnected')
      rejectReady(reason)
      rejectDone(reason)
      this.controller.abort()
    }
    try {
      if (this.test.mode === 'tailscale') {
        await ready
        const idle = []
        for (let index = 0; index < 6; index++) {
          const sample = await this.rtt(signal)
          if (sample != null) idle.push(sample)
          await wait(100, signal)
        }
        const [download, loadedDownload] = await this.loaded(() => this.download(graph))
        const [, loadedUpload] = await this.loaded(() => this.upload())
        await apiWithToken(`${this.path}/finish`, {
          download, idle, loaded_download: loadedDownload, loaded_upload: loadedUpload,
        }, this.headers, signal)
      }
      return await done
    } finally {
      this.close()
    }
  }

  private async fetch(path: string, options: RequestInit = {}) {
    const response = await fetch(`/api${this.path}/${path}`, {
      cache: 'no-store', signal: this.controller.signal, ...options,
      headers: { ...this.headers, ...options.headers },
    })
    if (!response.ok) {
      const data = await response.json().catch(() => null)
      throw new Error(data?.error?.code ?? 'transfer_failed')
    }
    return response
  }

  private async rtt(signal: AbortSignal) {
    const started = performance.now()
    try {
      await this.fetch('latency', { signal: AbortSignal.any([signal, AbortSignal.timeout(1800)]) })
      return performance.now() - started
    } catch {
      return null
    }
  }

  private async loaded<T>(operation: () => Promise<T>): Promise<[T, number[]]> {
    const stop = new AbortController()
    const signal = AbortSignal.any([stop.signal, this.controller.signal])
    const samples: number[] = []
    const probes = (async () => {
      try {
        await wait(220, signal)
        while (!signal.aborted && samples.length < 48) {
          const value = await this.rtt(signal)
          if (value != null) samples.push(value)
          await wait(450, signal)
        }
      } catch { /* Stopping a transfer also stops its in-flight latency probe. */ }
    })()
    try { return [await operation(), samples] }
    finally { stop.abort(); await probes }
  }

  private async download(graph: (points: Sample[]) => void) {
    const started = performance.now()
    const body = (await this.fetch('download')).body
    if (!body) throw new Error('transfer_failed')
    const reader = body.getReader()
    let bytes = 0
    let lastBytes = 0
    let last = started
    const points: Sample[] = []
    const record = (now: number) => {
      const interval = (now - last) / 1000
      if (interval < 0.25 || bytes === lastBytes) return
      points.push({ seconds: (now - started) / 1000, mbps: (bytes - lastBytes) * 8 / interval / 1e6 })
      last = now
      lastBytes = bytes
      graph([...points])
    }
    try {
      for (;;) {
        const next = await reader.read()
        if (next.done) break
        bytes += next.value.length
        if (bytes > this.test.max_bytes) throw new Error('transfer_limit')
        if (performance.now() - last >= 450) record(performance.now())
      }
      record(performance.now())
    } finally {
      await reader.cancel().catch(() => {})
      reader.releaseLock()
    }
    const seconds = (performance.now() - started) / 1000
    return { size: bytes, seconds, peak_mbps: points.length ? Math.max(...points.map(point => point.mbps)) : bytes * 8 / seconds / 1e6 }
  }

  private async upload() {
    const navigation = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined
    let streaming = false
    if (location.protocol === 'https:' && /^(h2|h3)/.test(navigation?.nextHopProtocol ?? '')) {
      try {
        const probe = new Request(location.href, {
        method: 'POST', body: new ReadableStream(),
        get duplex() { streaming = true; return 'half' },
      } as RequestInit)
        streaming = streaming && !probe.headers.has('content-type')
      } catch { streaming = false }
    }
    const transferHeaders = { 'Content-Type': 'application/octet-stream', 'X-littleGateway-CSRF': '1',
      'X-Speed-Upload-Mode': streaming ? 'stream' : 'blocks' }
    const deadline = performance.now() + this.test.seconds_per_direction * 1000
    if (streaming) {
      let emitted = 0
      const body = new ReadableStream<Uint8Array<ArrayBuffer>>({
        pull: controller => {
          const length = Math.min(65536, this.test.max_bytes - emitted)
          if (!length || performance.now() >= deadline || this.controller.signal.aborted) {
            controller.close()
            return
          }
          emitted += length
          controller.enqueue(binary(length))
        },
      })
      await this.fetch('upload', { method: 'POST', headers: transferHeaders, body, duplex: 'half' } as RequestInit)
      return
    }
    const payload = binary(blockSize)
    let reserved = 0
    const worker = async () => {
      while (reserved < this.test.max_bytes && performance.now() < deadline && !this.controller.signal.aborted) {
        const size = Math.min(this.test.max_bytes - reserved, blockSize)
        reserved += size
        await this.fetch('upload', { method: 'POST', headers: transferHeaders, body: payload.subarray(0, size) })
      }
    }
    await Promise.all([worker(), worker(), worker(), worker()])
  }
}

async function apiWithToken(path: string, body: unknown, headers: Record<string, string>, signal: AbortSignal) {
  const response = await fetch(`/api${path}`, {
    method: 'POST', signal, body: JSON.stringify(body),
    headers: { ...headers, 'Content-Type': 'application/json', 'X-littleGateway-CSRF': '1' },
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(data?.error?.code ?? 'transfer_failed')
  }
}
