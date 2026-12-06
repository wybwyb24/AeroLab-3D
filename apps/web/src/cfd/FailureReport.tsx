import { TriangleAlert } from 'lucide-react'
import type { Fault } from '../../../../packages/contracts/src/cfd'
import { usableDiagnostic } from './jobRecords'
import { CfdError } from '../../../../packages/contracts/src/cfdClient'

type FailureContext = 'job' | 'export' | 'submission' | 'rejected' | 'status' | 'field' | 'monitor'
interface Report {
  context: FailureContext
  fault?: Fault | undefined
  message?: string | undefined
}

const labels: Record<FailureContext, string> = {
  job: '作业失败诊断',
  export: '赛车表面导出失败',
  submission: '未能确认提交结果',
  rejected: '提交被拒绝',
  status: '作业状态读取失败',
  field: '求解场读取失败',
  monitor: '监控数据读取失败',
}
const advice: Record<FailureContext, string> = {
  job: '按作业 ID 查阅求解节点记录，找到最先报错的阶段及其日志。保留该工况用于对照复查。',
  export: '核对当前车型及装配件后重试导出；仍失败时记录车型、装配和下方错误。',
  submission: '检查本机 Docker 求解服务是否在线（pnpm cfd:up）。恢复连接后先刷新工作台，核对最近作业再决定是否重新提交。',
  rejected: '对照网关返回的信息检查输入，再提交修正后的工况。',
  status: '检查 Docker 服务和作业 ID，恢复连接后重新查看该作业。',
  field: '核对作业 ID 和后端连接，再点击「查看求解场」。持续失败时检查对应作业的后处理记录。',
  monitor: '确认 CFD 网关地址可访问、作业 ID 来自同一服务，然后点击「连接作业」重读记录。',
}
const stages: Record<string, string> = {
  submission: '提交校验', writeCase: '生成算例', blockMesh: '背景网格 · blockMesh',
  snappyHexMesh: '贴体网格 · snappyHexMesh', checkMesh: '网格质量检查 · checkMesh',
  potentialFoam: '速度场初始化 · potentialFoam', simpleFoam: '稳态求解 · simpleFoam',
  postprocessing: '场后处理', service: '求解服务', unknown: '阶段待确认',
}

export function requestFailure(context: Exclude<FailureContext, 'job' | 'rejected'>, error: unknown): Report {
  if (error instanceof CfdError) {
    const rejected = context === 'submission' && error.status >= 400 && error.status < 500
    return { context: rejected ? 'rejected' : context, fault: error.fault, message: error.message }
  }
  return { context, message: error instanceof Error ? error.message : String(error) }
}

export function FailureReport({ context, fault, message, jobId, settings }: Report & {
  jobId?: string | undefined
  settings?: string
}) {
  const diagnostic = usableDiagnostic(fault?.diagnostic) ? fault.diagnostic : undefined
  const code = typeof fault?.code === 'string' ? fault.code : undefined
  const raw = typeof fault?.message === 'string' && fault.message.trim() ? fault.message : typeof message === 'string' && message.trim() ? message : undefined
  const suggestions = diagnostic?.suggestions.length ? diagnostic.suggestions : [advice[context]]
  const evidence = diagnostic?.evidence.length ? diagnostic.evidence.join('\n') : raw
  return (
    <section className="failure-report" aria-label={labels[context]} role="alert">
      <div className="failure-meta">
        <TriangleAlert size={15} aria-hidden="true" />
        <strong>{labels[context]}</strong>
        {diagnostic && <span>{Object.hasOwn(stages, diagnostic.stage) ? stages[diagnostic.stage] : diagnostic.stage}</span>}
        {settings && <span>{settings}</span>}
      </div>
      {diagnostic && <h3>{diagnostic.title}</h3>}
      <p>{diagnostic?.explanation ?? raw ?? '服务将作业标记为失败，返回的记录中没有具体原因。'}</p>
      <h4>处理建议</h4>
      <ol>{suggestions.map((item, index) => <li key={index}>{item}</li>)}</ol>
      {(jobId || (diagnostic && evidence) || code) && (
        <details className="failure-evidence">
          <summary>查看诊断依据</summary>
          {jobId && <div>作业 ID <code>{jobId}</code></div>}
          {code && <div>错误代码 <code>{code}</code></div>}
          {typeof diagnostic?.logFile === 'string' && <div>日志文件 <code>{diagnostic.logFile}</code></div>}
          {evidence && <pre>{evidence}</pre>}
        </details>
      )}
    </section>
  )
}
