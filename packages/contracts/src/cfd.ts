import { resolveAir } from '../../physics/src/aeroPhysicsEngine.ts'
import type { AirState, PartId, TunnelSetup, AeroResult } from '../../physics/src/aeroPhysicsEngine.ts'

export const API_VERSION = 'v1' as const
export type Vec3 = readonly [number, number, number]
export type MeshQuality = 'coarse' | 'standard' | 'fine'
export type SolverId = 'openfoam' | 'su2' | 'physicsnemo'
export type Sha256 = string // lowercase hexadecimal, 64 characters
export type InputFormat = 'parametric' | 'stl' | 'step' | 'obj' | 'gltf' | 'glb'
export type IsoDate = string // RFC 3339 UTC
export interface Artifact {
  /** Stable identity. Use the artifact endpoint for a fresh signed URL after expiry. */
  id: string
  bytes: number
  sha256: Sha256
  mediaType: string
}
export interface SignedLocation { url: string; expiresAt: IsoDate }
export interface GeometryPatch {
  /** Unique named primitive in the normalized GLB. Each triangle belongs to exactly one patch. */
  name: string
  part: PartId
  wheel?: { centerM: Vec3; axisUnit: Vec3; radiusM: number }
}
export interface GeometryConfiguration {
  installed: TunnelSetup['installed']
  drsOpen: boolean
  shape: Pick<TunnelSetup['vehicle'], 'model' | 'wheelbaseM' | 'rideHeightMm' | 'frontWing' | 'rearWing' |
    'floorAreaM2' | 'diffuserAngleDeg' | 'wheelRadiusM'>
}
export function geometryConfiguration(s: TunnelSetup): GeometryConfiguration {
  const { wheelbaseM, rideHeightMm, frontWing, rearWing, floorAreaM2, diffuserAngleDeg, wheelRadiusM } = s.vehicle
  return structuredClone({ installed: s.installed, drsOpen: s.drsOpen && s.installed.rearWing,
    shape: { model: s.vehicle.model ?? 'al01', wheelbaseM, rideHeightMm, frontWing, rearWing, floorAreaM2, diffuserAngleDeg, wheelRadiusM } })
}
export interface CreateGeometry {
  fileName: string
  originalFormat: InputFormat
  encoding: 'glb-triangles-m'
  frame: 'front-axle-road/x-downstream/y-up/z-left'
  bytes: number
  sha256: Sha256
  patches: GeometryPatch[]
  configuration: GeometryConfiguration
}
export interface GeometryUpload {
  geometryId: string
  put: SignedLocation & { headers: Record<string, string> }
}
export interface GeometryInspection {
  triangleCount: number
  boundsM: { min: Vec3; max: Vec3 }
  openEdges: number
  nonManifoldEdges: number
  inconsistentWindingEdges: number
  inwardShells: number
  degenerateTriangles: number
  selfIntersections: number
  watertight: boolean
  issues: string[]
}
export interface VerifiedGeometry {
  geometryId: string
  artifact: Artifact
  report: GeometryInspection
  configuration: GeometryConfiguration
  patches: GeometryPatch[]
}
export type GeometryState =
  | { geometryId: string; state: 'awaiting-upload' | 'inspecting' }
  | { geometryId: string; state: 'rejected'; issues: string[]; report?: GeometryInspection }
  | ({ state: 'ready' } & VerifiedGeometry)

export interface TunnelDomain {
  /** Bounds in metres in canonical vehicle coordinates; road = min.y = 0. */
  minM: Vec3
  maxM: Vec3
  outletGaugePressurePa: number
  topAndSides: 'slip' | 'far-field'
  inletTurbulenceIntensity: number // fraction
  inletTurbulenceLengthM: number
}
export interface ReferenceConditions {
  areaM2: number
  lengthM: number
  momentOriginM: Vec3
  dragUnit: Vec3
  downforceUnit: readonly [0, -1, 0]
}
export interface CaseDefinition {
  geometryId: string
  geometrySha256: Sha256
  setup: TunnelSetup
  air: AirState
  reference: ReferenceConditions
  domain: TunnelDomain
}
export function defineCase(geometryId: string, geometrySha256: Sha256, setup: TunnelSetup, domain: TunnelDomain): CaseDefinition {
  if (!geometryId.trim() || !/^[0-9a-f]{64}$/.test(geometrySha256)) throw new RangeError('Invalid geometry reference')
  if (domain.minM.length !== 3 || domain.maxM.length !== 3) throw new RangeError('Bounds must have three axes')
  for (const [i, low] of domain.minM.entries()) {
    if (!Number.isFinite(low) || !Number.isFinite(domain.maxM[i]) || domain.maxM[i]! <= low) throw new RangeError('Invalid tunnel bounds')
  }
  if (domain.minM[1] !== 0 || !Number.isFinite(domain.outletGaugePressurePa) ||
      !Number.isFinite(domain.inletTurbulenceIntensity) || domain.inletTurbulenceIntensity < 0 ||
      domain.inletTurbulenceIntensity > 1 || !Number.isFinite(domain.inletTurbulenceLengthM) ||
      domain.inletTurbulenceLengthM <= 0) throw new RangeError('Invalid tunnel boundary')
  const air = resolveAir(setup)
  const yaw = setup.boundary.yawDeg * Math.PI / 180
  return {
    geometryId, geometrySha256, setup: structuredClone(setup), domain: structuredClone(domain), air,
    reference: { areaM2: setup.vehicle.frontalAreaM2, lengthM: setup.vehicle.wheelbaseM,
      momentOriginM: [0, 0, 0], dragUnit: [Math.cos(yaw), 0, Math.sin(yaw)], downforceUnit: [0, -1, 0] },
  }
}

export type SolverSpec =
  | { engine: 'openfoam' | 'su2'; release: string; flow: 'incompressible-rans' | 'compressible-rans';
      turbulence: 'k-omega-sst'; maxIterations: number; residualTolerance: number;
      forceWindowIterations: number; forceAbsoluteTolerance: number }
  | { engine: 'physicsnemo'; modelId: string; weightsSha256: Sha256; rejectOutsideTrainingDomain: boolean }
export interface CreateJob {
  case: CaseDefinition
  quality: MeshQuality
  solver: SolverSpec
  requestedFields: Array<'Cp' | 'U' | 'pGauge'>
}
/** Engine-specific stage identifier, user-facing guidance and excerpts from this request or job. */
export interface FailureDiagnostic {
  stage: string
  title: string
  explanation: string
  suggestions: string[]
  evidence: string[]
  logFile?: string
}
export interface Fault {
  code: 'INVALID_INPUT' | 'GEOMETRY_INVALID' | 'GEOMETRY_MISMATCH' | 'UNSUPPORTED_CASE' |
    'SOLVER_UNAVAILABLE' | 'DIVERGED' | 'OUT_OF_DOMAIN' | 'INVALID_STATE' | 'NOT_FOUND' |
    'IDEMPOTENCY_CONFLICT' | 'CURSOR_EXPIRED' | 'AUTH_REQUIRED' | 'INTERNAL'
  message: string
  retryable: boolean
  field?: string
  diagnostic?: FailureDiagnostic
}
export type JobPhase = 'queued' | 'meshing' | 'solving' | 'inferring' | 'postprocessing' |
  'succeeded' | 'failed' | 'cancelling' | 'cancelled'
export interface Job {
  id: string
  phase: JobPhase
  solver: SolverId
  progress: number | null // [0,1] or indeterminate
  latestSeq: number // snapshot and cursor are read atomically
  createdAt: IsoDate
  updatedAt: IsoDate
  resultId?: string
  fault?: Fault
}
export interface MeshReport {
  preset: MeshQuality
  cells: number
  surfaceFaces: number
  minVolumeM3: number
  yPlusRange: readonly [number, number] | null
  preview?: Artifact
}
export interface IterationSample {
  iteration: number
  /** Adapter converts logarithmic reports to LINEAR nonnegative values; missing equations are null. */
  residuals: { momentumX: number | null; momentumY: number | null; momentumZ: number | null; continuity: number | null; p?: number | null; k?: number | null; omega?: number | null }
  normalization: string // native equation, normalization, and stage (e.g. first linear solve residual)
  clDown: number | null
  cd: number | null
}
export interface EventEnvelope { jobId: string; seq: number; at: IsoDate }
export type JobEvent = EventEnvelope & (
  | { type: 'phase'; phase: JobPhase; progress: number | null }
  | { type: 'mesh'; mesh: MeshReport }
  | { type: 'iteration'; sample: IterationSample }
  | { type: 'inference'; modelId: string; outsideTrainingDomain: boolean; progress: number | null }
  | { type: 'result'; resultId: string }
  | { type: 'error'; fault: Fault }
)
export interface EventTicket extends SignedLocation { afterSeq: number }
export interface EventPage { items: JobEvent[]; nextAfterSeq: number; hasMore: boolean }
export interface CloudLoads {
  forceN: Vec3
  momentNm: Vec3
  downforceN: number
  dragN: number
  clDown: number | null
  cd: number | null
}
interface FieldArtifact {
  domain: 'surface' | 'volume'
  association: 'point' | 'cell'
  meshId: string // field tuple order matches the identified mesh's points or cells
  representation: 'vtk-xml-polydata' | 'vtk-xml-unstructured-grid' | 'vtk-xml-image-data'
  arrayName: string
  range: readonly [number, number] // vector fields report speed magnitude
  artifact: Artifact // self-contained VTP/VTU/VTI with coordinates in canonical frame, metres
}
export type ResultField = FieldArtifact & (
  | { name: 'Cp'; unit: '1'; components: 1 }
  | { name: 'U'; unit: 'm/s'; components: 3 }
  | { name: 'pGauge'; unit: 'Pa'; components: 1 }
)
export interface CloudResult {
  id: string
  jobId: string
  provenance:
    | { source: 'cloud-cfd'; engine: 'openfoam' | 'su2'; release: string; converged: boolean;
        termination: 'converged' | 'iteration-limit'; finalIteration: number; mesh: MeshReport }
    | { source: 'cloud-surrogate'; engine: 'physicsnemo'; modelId: string; weightsSha256: Sha256; outsideTrainingDomain: boolean }
  input: CreateJob
  reference: ReferenceConditions
  totals: CloudLoads
  parts: Array<CloudLoads & { part: PartId }>
  frontAxleN: number
  rearAxleN: number
  fields: ResultField[]
  warnings: string[]
}
export type SnapshotPayload =
  | ({ source: 'local-estimate'; setup: TunnelSetup; result: AeroResult } & (
      | { geometrySha256: Sha256 }
      | { geometry: { kind: 'parametric'; modelId: string; generatorVersion: string } }
    ))
  | { source: 'cloud'; resultId: string; result: CloudResult }
export interface TunnelSnapshot { id: string; name: string; createdAt: IsoDate; schema: 1; payload: SnapshotPayload }

/** HTTP operations under /api/v1. The upload PUT and WebSocket use their separately issued URLs. */
export interface CfdApi {
  'POST /geometries': { body: CreateGeometry; response: GeometryUpload }
  'POST /geometries/{id}/complete': { body: null; response: GeometryState }
  'GET /geometries/{id}': { response: GeometryState }
  'POST /jobs': { body: CreateJob; response: Job }
  'GET /jobs/{id}': { response: Job }
  'POST /jobs/{id}/cancel': { body: null; response: Job }
  'GET /jobs/{id}/events': { query: { afterSeq: number; limit?: number }; response: EventPage }
  'POST /jobs/{id}/event-ticket': { body: { afterSeq: number }; response: EventTicket }
  'GET /results/{id}': { response: CloudResult }
  'GET /artifacts/{id}/location': { response: SignedLocation }
}

/** Server-side integration point. The gateway persists and sequences events before broadcasting. */
export type WorkerEvent =
  | { type: 'phase'; phase: 'meshing' | 'solving' | 'inferring' | 'postprocessing'; progress: number | null }
  | { type: 'mesh'; mesh: MeshReport }
  | { type: 'iteration'; sample: IterationSample }
  | { type: 'inference'; modelId: string; outsideTrainingDomain: boolean; progress: number | null }
export interface SolverAdapter {
  engine: SolverId
  run(job: CreateJob, geometry: VerifiedGeometry, signal: AbortSignal, publish: (event: WorkerEvent) => Promise<void>):
    Promise<Omit<CloudResult, 'id' | 'jobId'>>
}
