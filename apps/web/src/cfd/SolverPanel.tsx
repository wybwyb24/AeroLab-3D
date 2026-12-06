import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Cpu, ChevronDown, ScanEye, Play } from 'lucide-react'
import type { IterationSample, MeshQuality, EventPage, Fault } from '../../../../packages/contracts/src/cfd'
import { checkJob, checkIteration, isCount, jobPhases as phases, withFailureEvent } from './jobRecords'
import { CfdError } from '../../../../packages/contracts/src/cfdClient'
import type { TunnelSetup } from '../engine'
import type { LocalJob, SolvedField } from './types'
import { FailureReport, requestFailure } from './FailureReport'
const Iterations = lazy(() => import('../analysis/Charts').then((m) => ({ default: m.IterationChart })))
const api = '/api/v1'
async function read<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(api + path, init)
  if (!response.headers.get('content-type')?.includes('application/json')) {
    if (response.status === 413 && init?.method === 'POST') throw new CfdError(413, {
      code: 'INVALID_INPUT', retryable: false, message: 'HTTP 413 · 请求体过大',
      diagnostic: {
        stage: 'submission', title: '提交数据超过本机网关的 25 MiB 上限',
        explanation: '赛车表面与工况的上传请求超过接收上限，网关在建立作业前拒绝了请求。',
        suggestions: ['检查导出的 STL 大小。在几何导出端减少三角面数或精简装配后再提交；网格档位只影响上传后的体网格划分。'],
        evidence: ['HTTP 413 · 请求体上限 25 MiB'],
      },
    })
    throw new Error('求解网关没有返回 JSON 数据（HTTP ' + response.status + '）。')
  }
  const body = await response.json()
  if (!response.ok) throw new CfdError(response.status, body?.error ?? {
    code: 'INTERNAL', message: '求解网关返回 HTTP ' + response.status, retryable: response.status >= 500,
  })
  return body as T
}
export function SolverPanel({
  setup,
  onView,
}: {
  setup: TunnelSetup
  onView: (field: SolvedField) => void
}) {
  const [quality, setQuality] = useState<MeshQuality>('coarse')
  const [limit, setLimit] = useState(200)
  const [job, setJob] = useState<LocalJob | null>(null)
  const [id, setId] = useState('')
  const [samples, setSamples] = useState<IterationSample[]>([])
  const [actionError, setActionError] = useState<ReturnType<typeof requestFailure> | null>(null)
  const [statusError, setStatusError] = useState<ReturnType<typeof requestFailure> | null>(null)
  const [restoreAttempt, setRestoreAttempt] = useState(0)
  const [emptyHistory, setEmptyHistory] = useState(false)
  const [busy, setBusy] = useState('')
  const [expanded, setExpanded] = useState(false)
  const [kind, setKind] = useState<'residual' | 'forces'>('residual')
  const generation = useRef(0)
  const gate = useRef(false)
  const requested = new URLSearchParams(window.location.search).get('foamJob')
  const linkedId = requested?.toLowerCase() ?? null
  const invalidLink = linkedId !== null && !/^[0-9a-f]{32}$/.test(linkedId)
  const autoInspect = useRef(
    linkedId && new URLSearchParams(window.location.search).get('field') === '1' ? linkedId : null,
  )
  useEffect(() => {
    if (invalidLink) {
      setStatusError(requestFailure('status', new Error('链接中的作业 ID 需要是完整的 32 位十六进制编号。')))
      return
    }
    const controller = new AbortController()
    const initial = generation.current
    read<LocalJob | null>(linkedId ? '/jobs/' + linkedId : '/local-jobs/latest', {
      signal: controller.signal,
    })
      .then((latest) => {
        if (controller.signal.aborted || generation.current !== initial) return
        if (latest === null && linkedId === null) {
          setEmptyHistory(true)
        } else {
          checkJob(latest, linkedId ?? undefined)
          setJob(latest)
          setId(latest.id)
        }
        setStatusError(null)
      })
      .catch((e) => {
        if (!controller.signal.aborted && generation.current === initial)
          setStatusError(requestFailure('status', e))
      })
    return () => controller.abort()
  }, [linkedId, invalidLink, restoreAttempt])
  useEffect(() => {
    if (!id) return
    let cursor = 0,
      timer = 0
    const history: IterationSample[] = []
    let eventFault: Fault | undefined
    const controller = new AbortController(),
      init = { signal: controller.signal }
    async function poll() {
      try {
        const state = await read<LocalJob>('/jobs/' + encodeURIComponent(id), init)
        checkJob(state, id, cursor)
        if (controller.signal.aborted) return
        if (state.phase === 'failed') setJob(state)
        while (cursor < state.latestSeq) {
          const page = await read<EventPage>('/jobs/' + encodeURIComponent(id) + '/events?afterSeq=' + cursor, init)
          if (!page.items.length) throw new Error('求解日志缺少事件')
          for (const e of page.items) {
            if (e.jobId !== id || e.seq !== cursor + 1) throw new Error('求解日志的作业或序号不匹配')
            if (e.type === 'iteration') {
              checkIteration(e.sample)
              history.push(e.sample)
            }
            if (e.type === 'error') eventFault = e.fault
            cursor = e.seq
          }
        }
        if (controller.signal.aborted) return
        setJob(withFailureEvent(state, eventFault))
        setSamples([...history])
        setStatusError(null)
        if (!['succeeded', 'failed', 'cancelled'].includes(state.phase))
          timer = window.setTimeout(poll, 1000)
      } catch (e) {
        if (!controller.signal.aborted) {
          setStatusError(requestFailure('status', e))
          timer = window.setTimeout(poll, 3000)
        }
      }
    }
    void poll()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [id])
  async function submit() {
    if (gate.current) return
    gate.current = true
    generation.current++
    autoInspect.current = null
    const frozen = structuredClone(setup)
    let step: 'export' | 'submission' = 'export'
    setActionError(null)
    setBusy('准备赛车表面…')
    try {
      const { exportCar } = await import('./exportCar')
      const { surface, sha256, patches } = await exportCar(frozen)
      const form = new FormData()
      form.set('surface', surface, frozen.vehicle.model === 'bmw-m4-gt3' ? 'BMW-M4-GT3.stl' : 'AL-01.stl')
      form.set('case', JSON.stringify({ setup: frozen, patches, sha256, quality, maxIterations: limit }))
      step = 'submission'
      setBusy('提交工况…')
      const next = await read<LocalJob>('/local-jobs', {
        method: 'POST',
        body: form,
        headers: { 'Idempotency-Key': crypto.randomUUID() },
      })
      checkJob(next)
      setJob(next)
      setStatusError(null)
      setSamples([])
      setId(next.id)
      setExpanded(true)
    } catch (e) {
      setActionError(requestFailure(step, e))
    } finally {
      setBusy('')
      gate.current = false
    }
  }
  async function view() {
    if (!job || gate.current) return
    gate.current = true
    setBusy('读取场数据…')
    setActionError(null)
    try {
      const field = await read<SolvedField>('/jobs/' + encodeURIComponent(job.id) + '/fields')
      if (
        field.jobId !== job.id ||
        field.geometrySha256 !== job.geometrySha256 ||
        field.cp.length * 3 !== field.triangles.length ||
        !field.lines.length
      )
        throw new Error('场数据与当前作业不匹配')
      onView(field)
    } catch (e) {
      setActionError(requestFailure('field', e))
    } finally {
      setBusy('')
      gate.current = false
    }
  }
  useEffect(() => {
    if (job?.phase === 'succeeded' && autoInspect.current === job.id) {
      autoInspect.current = null
      void view()
    }
  }, [job?.id, job?.phase])
  const running = job && !['succeeded', 'failed', 'cancelled'].includes(job.phase)
  const qualityName = job?.quality === 'coarse' ? '粗略' : job?.quality === 'standard' ? '标准' : job?.quality === 'fine' ? '精细' : ''
  const settings = [
    qualityName && qualityName + '网格',
    isCount(job?.maxIterations) && '迭代上限 ' + job.maxIterations,
  ].filter(Boolean).join(' · ')
  return (
    <section className="foam-panel panel" aria-label="本机 OpenFOAM 求解">
      <div className="foam-toolbar">
        <h2>
          <Cpu size={17} /> OpenFOAM <small>本机 Docker</small>
        </h2>
        <div className="foam-actions">
          <label>
            网格{' '}
            <select value={quality} onChange={(e) => setQuality(e.target.value as MeshQuality)}>
              <option value="coarse">粗略</option>
              <option value="standard">标准</option>
              <option value="fine">精细</option>
            </select>
          </label>
          <label>
            迭代上限{' '}
            <select value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
              {[40, 80, 200, 500, 1500].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
          <button
            className="btn primary"
            disabled={!!busy || !!running || setup.boundary.windKmh === 0}
            onClick={submit}
          >
            <Play size={14} />
            {busy || '提交 OpenFOAM'}
          </button>
          {job?.phase === 'succeeded' && (
            <button className="btn secondary" disabled={!!busy} onClick={view}>
              <ScanEye size={15} />
              查看求解场
            </button>
          )}
        </div>
      </div>
      {setup.boundary.windKmh === 0 && <p className="panel-note">设置非零来流后可提交稳态风洞作业。</p>}
      {actionError && <FailureReport {...actionError} jobId={actionError.context === 'field' ? job?.id : undefined} />}
      {statusError && <FailureReport {...statusError} jobId={id || linkedId || undefined} />}
      {statusError && !id && !invalidLink && (
        <button className="small-action" disabled={!!busy} onClick={() => {
          setStatusError(null)
          setRestoreAttempt(attempt => attempt + 1)
        }}>重新读取作业</button>
      )}
      {emptyHistory && !job && !statusError && !actionError && !busy && <p className="panel-note">暂无本机求解作业。</p>}
      {job && (
        <>
          <button className="foam-job" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            <b
              className={
                'job-state ' +
                (job.phase === 'failed' ? 'fault' : job.converged === false ? 'unconverged' : '')
              }
            >
              <i aria-hidden="true" />
              {phases[job.phase]}
            </b>
            <code title={job.id}>{job.id.slice(0, 8)}</code>
            <span>{job.phase === 'failed' ? '作业记录' : typeof job.detail === 'string' && job.detail}</span>
            {isCount(job.cells) && <small>{job.cells.toLocaleString()} 单元</small>}
            {isCount(job.iteration) && (
              <small>
                迭代 {job.iteration}{isCount(job.maxIterations) && ' / ' + job.maxIterations}
              </small>
            )}
            <ChevronDown className="job-expand" size={14} />
          </button>
          {running && <progress aria-label="作业阶段进度" value={job.progress ?? undefined} max={1} />}
          {job.phase === 'failed' && (
            <FailureReport key={job.id} context="job" jobId={job.id} fault={job.fault} message={job.detail}
              settings={settings}
            />
          )}
          {expanded && (
            <div className="foam-monitor">
              <p className="panel-note">
                作业 {job.id}{isCount(job.triangleCount) && ' · 输入表面 ' + job.triangleCount.toLocaleString() + ' 三角形'}
              </p>
              {samples.length > 0 && (
                <>
                  <div className="segmented">
                    <button aria-pressed={kind === 'residual'} onClick={() => setKind('residual')}>
                      方程残差
                    </button>
                    <button aria-pressed={kind === 'forces'} onClick={() => setKind('forces')}>
                      气动系数
                    </button>
                  </div>
                  <Suspense fallback={<p>正在加载曲线…</p>}>
                    <Iterations samples={samples} kind={kind} />
                  </Suspense>
                  <p className="panel-note">{samples[0].normalization}</p>
                </>
              )}
            </div>
          )}
        </>
      )}
    </section>
  )
}
