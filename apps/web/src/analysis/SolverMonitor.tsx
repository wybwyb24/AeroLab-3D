import { useEffect, useState } from 'react'
import { ChevronDown, Radio } from 'lucide-react'
import { CfdClient, decodeEvent } from '../../../../packages/contracts/src/cfdClient.ts'
import type { Fault, IterationSample, Job, JobPhase } from '../../../../packages/contracts/src/cfd.ts'
import { FailureReport, requestFailure } from '../cfd/FailureReport'
import { checkJob, checkIteration, withFailureEvent } from '../cfd/jobRecords'
import { IterationChart } from './Charts'

const phases: Record<JobPhase, string> = {
  queued: '排队中',
  meshing: '划分网格',
  solving: '求解中',
  inferring: '代理推理',
  postprocessing: '后处理',
  succeeded: '结果已生成',
  failed: '作业失败',
  cancelling: '正在取消',
  cancelled: '已取消',
}
export default function SolverMonitor() {
  const [endpoint, setEndpoint] = useState(String(import.meta.env.VITE_CFD_API_URL ?? '/api/v1')),
    [id, setId] = useState('')
  const [connection, setConnection] = useState<{ endpoint: string; id: string } | null>(null)
  const [state, setState] = useState<{
    job: Job | null
    samples: IterationSample[]
    error: ReturnType<typeof requestFailure> | null
  }>({
    job: null,
    samples: [],
    error: null,
  })
  const [kind, setKind] = useState<'residual' | 'forces'>('residual')
  useEffect(() => {
    if (!connection) return
    const { endpoint, id } = connection
    const controller = new AbortController(),
      signal = controller.signal
    const client = new CfdClient({ baseUrl: endpoint })
    let timer = 0,
      cursor = 0,
      history: IterationSample[] = []
    let eventFault: Fault | undefined
    async function poll() {
      try {
        const job = await client.job(id, signal)
        checkJob(job, id, cursor)
        if (signal.aborted) return
        if (job.phase === 'failed') setState((old) => ({ ...old, job }))
        while (cursor < job.latestSeq) {
          const page = await client.events(job.id, cursor, 512, signal)
          const before = cursor
          for (const raw of page.items) {
            const e = decodeEvent(JSON.stringify(raw), job.id, cursor)
            if (!e) continue
            if (e.type === 'error') eventFault = e.fault
            if (e.type === 'iteration') {
              const sample = e.sample
              checkIteration(sample)
              history.push(sample)
            }
            cursor = e.seq
          }
          history = history.slice(-1000)
          if (cursor === before) throw new Error('作业事件记录存在缺口。')
        }
        if (signal.aborted) return
        setState({
          job: withFailureEvent(job, eventFault),
          samples: [...history], error: null,
        })
        if (!['failed', 'succeeded', 'cancelled'].includes(job.phase))
          timer = window.setTimeout(poll, 1500)
      } catch (err) {
        if (!signal.aborted)
          setState((old) => ({
            ...old,
            error: requestFailure('monitor', err instanceof SyntaxError ? new Error('地址未返回 CFD API 数据。') : err),
          }))
      }
    }
    void poll()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [connection])
  const last = state.samples.at(-1)
  return (
    <details className="analysis-card monitor">
      <summary>
        <span>
          <Radio size={16} />
          云端求解监控
        </span>
        <small>
          {state.job ? phases[state.job.phase] : connection ? '连接作业' : '未连接'}{' '}
          <ChevronDown size={14} />
        </small>
      </summary>
      <form
        className="monitor-form"
        onSubmit={(e) => {
          e.preventDefault()
          setState({ job: null, samples: [], error: null })
          setConnection({ endpoint: endpoint.trim(), id: id.trim() })
        }}
      >
        <label>
          CFD 网关
          <input
            aria-label="CFD 网关"
            required
            value={endpoint}
            onChange={(e) => setEndpoint(e.target.value)}
          />
        </label>
        <label>
          作业 ID
          <input required aria-label="作业 ID" value={id} onChange={(e) => setId(e.target.value)} />
        </label>
        <button className="btn secondary" disabled={!id.trim() || !endpoint.trim()}>
          连接作业
        </button>
        {connection && (
          <button
            type="button"
            className="small-action"
            onClick={() => {
              setConnection(null)
              setState({ job: null, samples: [], error: null })
            }}
          >
            断开监控
          </button>
        )}
      </form>
      {state.error && <FailureReport {...state.error} jobId={connection?.id} />}
      {state.job ? (
        <>
          <div className="chart-caption">
            <span>
              {state.job.solver.toUpperCase()} · {phases[state.job.phase]}
              {state.job.progress === null ? '' : ' · ' + Math.round(state.job.progress * 100) + '%'}
              {last ? ' · 迭代 ' + last.iteration : ''}
            </span>
            {last && (
              <div className="segmented">
                <button aria-pressed={kind === 'residual'} onClick={() => setKind('residual')}>
                  方程残差
                </button>
                <button aria-pressed={kind === 'forces'} onClick={() => setKind('forces')}>
                  气动系数
                </button>
              </div>
            )}
          </div>
          {state.job.phase === 'failed' && (
            <FailureReport key={state.job.id} context="job" jobId={state.job.id} fault={state.job.fault} />
          )}
          {last ? (
            <>
              <IterationChart samples={state.samples} kind={kind} />
              <p className="panel-note">
                横轴为迭代步。保留最近 1,000 个样本。
                {kind === 'residual' ? '正残差采用对数轴。归一化定义 ' + last.normalization : ''}
              </p>
            </>
          ) : (
            <p className="panel-note">此作业尚无方程迭代数据。</p>
          )}
        </>
      ) : (
        <p className="panel-note">
          连接已有作业可读取求解进度、残差和 CL / CD 迭代历程。本地估算直接给出稳态载荷。
        </p>
      )}
    </details>
  )
}
