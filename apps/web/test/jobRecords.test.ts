import assert from 'node:assert/strict'
import test from 'node:test'
import type { Fault, IterationSample, Job } from '../../../packages/contracts/src/cfd.ts'
import { checkIteration, checkJob, isCount, usableDiagnostic, withFailureEvent } from '../src/cfd/jobRecords.ts'

const status: Job = {
  id: 'case-1', phase: 'failed', solver: 'openfoam', latestSeq: 1, progress: null,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:01Z',
}
const summary: Fault = { code: 'INTERNAL', message: '网格检查失败', retryable: false }
const eventFault: Fault = { ...summary, diagnostic: {
  stage: 'checkMesh', title: '面偏斜', explanation: '检测到 6 个偏斜面',
  suggestions: ['检查 skewFaces'], evidence: ['6 highly skew faces'],
} }

test('accepts a job without optional local statistics; rejects mismatched or malformed envelopes', () => {
  checkJob(status, status.id, 1)
  assert.throws(() => checkJob(null))
  assert.throws(() => checkJob(status, 'case-2'))
  for (const patch of [{ id: 42 }, { phase: 'unknown' }, { latestSeq: -1 }, { progress: 2 }]) {
    assert.throws(() => checkJob({ ...status, ...patch } as Job))
  }
  assert.throws(() => checkJob(status, status.id, 2))
  assert.deepEqual([undefined, null, -1, NaN, Infinity, 1.5, 0, 3].map(isCount),
    [false, false, false, false, false, false, true, true])
})

test('selects the richer diagnostic for a failed job without replacing a valid status report', () => {
  const state = { ...status, fault: summary }
  assert.equal(withFailureEvent(state, eventFault).fault, eventFault)
  const complete = { ...status, fault: eventFault }
  assert.equal(withFailureEvent(complete, summary), complete)
  assert.equal(withFailureEvent({ ...state, phase: 'succeeded' }, eventFault).fault, summary)
  assert.equal(usableDiagnostic({ ...eventFault.diagnostic!, evidence: [null] } as unknown as Fault['diagnostic']), false)
})

test('validates iteration records before drawing charts, including absent values and zero', () => {
  const sample: IterationSample = { iteration: 0, cd: 0, clDown: null, normalization: '初始残差',
    residuals: { momentumX: 0, momentumY: 0, momentumZ: 0, continuity: null, p: null } }
  checkIteration(sample)
  for (const invalid of [
    null, {}, { ...sample, residuals: {} }, { ...sample, iteration: -1 },
    { ...sample, residuals: { ...sample.residuals, omega: NaN } }, { ...sample, clDown: Infinity },
  ]) assert.throws(() => checkIteration(invalid as IterationSample))
})
