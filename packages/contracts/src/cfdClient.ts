import type {
  Artifact, CloudResult, CreateGeometry, CreateJob, EventPage, EventTicket, Fault, GeometryState,
  GeometryUpload, Job, JobEvent, SignedLocation,
} from './cfd.ts'

export class CfdError extends Error {
  readonly status: number
  readonly fault: Fault
  constructor(status: number, fault: Fault) {
    super(typeof fault?.message === 'string' && fault.message.trim() ? fault.message : `Gateway HTTP ${status}`)
    this.name = 'CfdError'
    this.status = status
    this.fault = fault
  }
}
export interface ClientOptions { baseUrl: string; bearerToken?: () => Promise<string>; fetch?: typeof fetch }
export interface EventStream {
  /** Resolves after normal close, rejects on a gap, a bad event or an abnormal close. */
  closed: Promise<void>
  cursor: () => number
  close: () => void
}
const segment = encodeURIComponent
const kinds = new Set<JobEvent['type']>(['phase', 'mesh', 'iteration', 'inference', 'result', 'error'])

/** Return the next contiguous frame; duplicate replay frames are harmless. */
export function decodeEvent(raw: string, jobId: string, afterSeq: number): JobEvent | null {
  const event = JSON.parse(raw) as JobEvent
  if (!event || event.jobId !== jobId || !kinds.has(event.type) || !Number.isSafeInteger(event.seq) || event.seq < 1) {
    throw new Error('Invalid CFD event envelope')
  }
  if (event.seq <= afterSeq) return null
  if (event.seq !== afterSeq + 1) throw new Error(`Event gap after sequence ${afterSeq}`)
  return event
}

export class CfdClient {
  private readonly base: string
  private readonly send: typeof fetch
  private readonly bearer: ClientOptions['bearerToken']
  constructor(options: ClientOptions) {
    this.base = options.baseUrl.replace(/\/+$/, '')
    this.send = (options.fetch ?? globalThis.fetch).bind(globalThis)
    this.bearer = options.bearerToken
  }
  private async request<T>(path: string, method = 'GET', body?: unknown, key?: string, signal?: AbortSignal): Promise<T> {
    const headers = new Headers({ Accept: 'application/json' })
    if (this.bearer) headers.set('Authorization', 'Bearer ' + await this.bearer())
    if (key !== undefined) {
      if (!key.trim()) throw new Error('Empty idempotency key')
      headers.set('Idempotency-Key', key)
    }
    const init: RequestInit = { method, headers, credentials: 'same-origin', signal: signal ?? null }
    if (body !== undefined) {
      headers.set('Content-Type', 'application/json')
      init.body = JSON.stringify(body)
    }
    const response = await this.send(this.base + path, init)
    if (!response.ok) {
      const payload = await response.json().catch(() => null) as { error?: Fault } | null
      throw new CfdError(response.status, payload?.error ?? {
        code: 'INTERNAL', message: `Gateway HTTP ${response.status}`, retryable: response.status >= 500,
      })
    }
    return await response.json() as T
  }
  async uploadGeometry(meta: CreateGeometry, data: Blob, key: string, signal?: AbortSignal): Promise<GeometryState> {
    if (meta.bytes !== data.size || !data.size) throw new RangeError('Geometry byte count mismatch')
    const slot = await this.request<GeometryUpload>('/geometries', 'POST', meta, key, signal)
    const put = await this.send(slot.put.url, {
      method: 'PUT', body: data, headers: slot.put.headers, credentials: 'omit', signal: signal ?? null,
    })
    if (!put.ok) throw new Error(`Geometry upload HTTP ${put.status}`)
    return this.request('/geometries/' + segment(slot.geometryId) + '/complete', 'POST', undefined, undefined, signal)
  }
  geometry(id: string, signal?: AbortSignal): Promise<GeometryState> {
    return this.request('/geometries/' + segment(id), 'GET', undefined, undefined, signal)
  }
  submit(input: CreateJob, key: string, signal?: AbortSignal): Promise<Job> {
    return this.request('/jobs', 'POST', input, key, signal)
  }
  job(id: string, signal?: AbortSignal): Promise<Job> {
    return this.request('/jobs/' + segment(id), 'GET', undefined, undefined, signal)
  }
  cancel(id: string): Promise<Job> {
    return this.request('/jobs/' + segment(id) + '/cancel', 'POST')
  }
  events(id: string, afterSeq = 0, limit = 512, signal?: AbortSignal): Promise<EventPage> {
    if (!Number.isSafeInteger(afterSeq) || afterSeq < 0 || !Number.isInteger(limit) || limit < 1 || limit > 2048) {
      throw new RangeError('Invalid event page')
    }
    return this.request(`/jobs/${segment(id)}/events?afterSeq=${afterSeq}&limit=${limit}`, 'GET', undefined, undefined, signal)
  }
  result(id: string): Promise<CloudResult> {
    return this.request('/results/' + segment(id))
  }
  artifactLocation(artifact: Pick<Artifact, 'id'>): Promise<SignedLocation> {
    return this.request('/artifacts/' + segment(artifact.id) + '/location')
  }
  /** The server atomically replays seq > afterSeq and transitions to live delivery. */
  async openEvents(id: string, afterSeq: number, onEvent: (ev: JobEvent) => void, signal?: AbortSignal): Promise<EventStream> {
    if (!Number.isSafeInteger(afterSeq) || afterSeq < 0) throw new RangeError('Invalid event cursor')
    const ticket = await this.request<EventTicket>('/jobs/' + segment(id) + '/event-ticket', 'POST', { afterSeq }, undefined, signal)
    signal?.throwIfAborted()
    if (ticket.afterSeq !== afterSeq) throw new Error('Event ticket cursor mismatch')
    const socket = new WebSocket(ticket.url)
    let cursor = afterSeq
    const close = () => socket.close(1000)
    signal?.addEventListener('abort', close, { once: true })
    const closed = new Promise<void>((resolve, reject) => {
      socket.onmessage = ({ data }) => {
        try {
          if (typeof data !== 'string') throw new Error('Expected JSON text frame')
          const event = decodeEvent(data, id, cursor)
          if (event) {
            onEvent(event)
            cursor = event.seq
          }
        } catch (error) {
          reject(error)
          socket.close(4002, 'Invalid event')
        }
      }
      socket.onerror = () => reject(new Error('CFD event connection failed'))
      socket.onclose = e => {
        signal?.removeEventListener('abort', close)
        if (e.code === 1000 || signal?.aborted) resolve()
        else reject(new Error(`CFD event connection closed (${e.code})`))
      }
    })
    return { closed, close, cursor: () => cursor }
  }
}
