import type { FailureDiagnostic, Fault, IterationSample, Job, JobPhase } from '../../../../packages/contracts/src/cfd.ts'

export const jobPhases: Record<JobPhase, string> = {
  queued: '等待计算', meshing: '网格划分', solving: '方程求解', postprocessing: '场后处理',
  succeeded: '结果就绪', failed: '作业失败', cancelling: '取消中', cancelled: '已取消', inferring: '推理中',
}

export function isCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}

// Gate the state envelope before assigning network data to either monitor.
export function checkJob(job: Job | null, expectedId?: string, minSeq = 0): asserts job is Job {
  if (!job || typeof job.id !== 'string' || !job.id.trim() || (expectedId !== undefined && job.id !== expectedId) ||
      typeof job.phase !== 'string' || !Object.hasOwn(jobPhases, job.phase) || typeof job.solver !== 'string' ||
      !isCount(job.latestSeq) || job.latestSeq < minSeq ||
      !(job.progress === null || (Number.isFinite(job.progress) && job.progress >= 0 && job.progress <= 1))) {
    throw new Error('网关返回了无效或不匹配的作业状态。')
  }
}

export function checkIteration(sample: IterationSample): void {
  if (!sample || !isCount(sample.iteration) || !sample.residuals || typeof sample.normalization !== 'string' ||
      ![sample.clDown, sample.cd].every(v => v === null || Number.isFinite(v)) ||
      !['momentumX', 'momentumY', 'momentumZ', 'continuity'].every(key => Object.hasOwn(sample.residuals, key)) ||
      !Object.values(sample.residuals).every(v => v === null || (Number.isFinite(v) && v >= 0))) {
    throw new Error('网关返回了无效的迭代数据。')
  }
}

export function usableDiagnostic(value: FailureDiagnostic | undefined): value is FailureDiagnostic {
  return !!value && typeof value.title === 'string' && !!value.title.trim() &&
    typeof value.explanation === 'string' && !!value.explanation.trim() && typeof value.stage === 'string' && !!value.stage.trim() &&
    Array.isArray(value.suggestions) && value.suggestions.every(item => typeof item === 'string') &&
    Array.isArray(value.evidence) && value.evidence.every(item => typeof item === 'string')
}

// Older adapters may supply an error summary in the state and its full diagnostic in the event.
export function withFailureEvent<T extends Job>(job: T, fault: Fault | undefined): T {
  if (job.phase !== 'failed' || !fault) return job
  if (!job.fault || (usableDiagnostic(fault.diagnostic) && !usableDiagnostic(job.fault.diagnostic))) {
    return { ...job, fault }
  }
  return job
}
