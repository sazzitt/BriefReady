import { BriefReadyApiError } from '../services/apiClient.ts'
import type { GenerationJobStage } from '../types/briefready.ts'

export type AnalysisStageId =
  | 'uploading_documents'
  | 'extracting_documents'
  | 'analyzing_requirements'
  | 'identifying_artifacts'
  | 'generating_brief'
  | 'preparing_results'

export type AnalysisProgressStatus = 'idle' | 'running' | 'completed' | 'failed'

export interface AnalysisStageDefinition {
  id: AnalysisStageId
  label: string
  detail: string
}

export interface AnalysisUploadDetail {
  currentIndex: number
  totalFiles: number
  filename: string
  /** Real measured XHR upload progress (0..100) only during active file upload. */
  bytePercent: number | null
}

export interface AnalysisProgressState {
  status: AnalysisProgressStatus
  hasDocuments: boolean
  activeStageId: AnalysisStageId | null
  completedStages: AnalysisStageId[]
  uploadDetail: AnalysisUploadDetail | null
  elapsedSeconds: number
  errorMessage: string | null
  backendSynced?: boolean
}

const ALL_ANALYSIS_STAGES: readonly AnalysisStageDefinition[] = [
  {
    id: 'uploading_documents',
    label: 'Uploading supporting documents',
    detail: 'Transferring PDF and DOCX files securely to private server storage.',
  },
  {
    id: 'extracting_documents',
    label: 'Extracting document content',
    detail: 'Validating file signatures and reading structured page segments.',
  },
  {
    id: 'analyzing_requirements',
    label: 'Analyzing client requirements',
    detail: 'Reviewing request text and supporting context for scope signals.',
  },
  {
    id: 'identifying_artifacts',
    label: 'Identifying requirements and deliverables',
    detail: 'Classifying confirmed, unclear, and missing items plus clarification needs.',
  },
  {
    id: 'generating_brief',
    label: 'Generating the project brief',
    detail: 'Synthesizing executive summary, objectives, scope boundaries, and deliverables.',
  },
  {
    id: 'preparing_results',
    label: 'Preparing final results',
    detail: 'Verifying cross-artifact consistency and saving your workspace snapshot.',
  },
] as const

const AI_STAGE_TIMELINE_DEFAULT: ReadonlyArray<{
  minElapsedSeconds: number
  stageId: AnalysisStageId
}> = [
  { minElapsedSeconds: 0, stageId: 'analyzing_requirements' },
  { minElapsedSeconds: 3, stageId: 'identifying_artifacts' },
  { minElapsedSeconds: 7, stageId: 'generating_brief' },
  { minElapsedSeconds: 13, stageId: 'preparing_results' },
]

export function getAnalysisStagesForWorkflow(
  includeDocumentStages: boolean,
): AnalysisStageDefinition[] {
  if (includeDocumentStages) {
    return [...ALL_ANALYSIS_STAGES]
  }
  return ALL_ANALYSIS_STAGES.filter(
    (stage) =>
      stage.id !== 'uploading_documents' && stage.id !== 'extracting_documents',
  )
}

export function getAnalysisStageLabel(stageId: AnalysisStageId | null): string {
  if (!stageId) {
    return 'Analyzing...'
  }
  const found = ALL_ANALYSIS_STAGES.find((stage) => stage.id === stageId)
  return found ? found.label : 'Analyzing...'
}

export function createIdleAnalysisProgress(): AnalysisProgressState {
  return {
    status: 'idle',
    hasDocuments: false,
    activeStageId: null,
    completedStages: [],
    uploadDetail: null,
    elapsedSeconds: 0,
    errorMessage: null,
    backendSynced: false,
  }
}

export function createRunningAnalysisProgress(options: {
  includeDocumentUploadStages: boolean
  firstFilename?: string
  totalFiles?: number
}): AnalysisProgressState {
  if (options.includeDocumentUploadStages) {
    return {
      status: 'running',
      hasDocuments: true,
      activeStageId: 'uploading_documents',
      completedStages: [],
      uploadDetail: {
        currentIndex: 1,
        totalFiles: Math.max(1, options.totalFiles ?? 1),
        filename: options.firstFilename ?? 'document',
        bytePercent: 0,
      },
      elapsedSeconds: 0,
      errorMessage: null,
      backendSynced: false,
    }
  }
  return {
    status: 'running',
    hasDocuments: false,
    activeStageId: 'analyzing_requirements',
    completedStages: [],
    uploadDetail: null,
    elapsedSeconds: 0,
    errorMessage: null,
    backendSynced: false,
  }
}

export function applyDocumentUploadProgress(
  state: AnalysisProgressState,
  detail: {
    currentIndex: number
    totalFiles: number
    filename: string
    bytePercent: number
  },
): AnalysisProgressState {
  if (state.status !== 'running') {
    return state
  }
  const clamped = Math.max(0, Math.min(100, Math.round(detail.bytePercent)))
  if (clamped >= 100) {
    const completed = state.completedStages.includes('uploading_documents')
      ? state.completedStages
      : [...state.completedStages, 'uploading_documents' as AnalysisStageId]
    return {
      ...state,
      activeStageId: 'extracting_documents',
      completedStages: completed,
      uploadDetail: {
        currentIndex: detail.currentIndex,
        totalFiles: detail.totalFiles,
        filename: detail.filename,
        bytePercent: null,
      },
    }
  }

  return {
    ...state,
    activeStageId: 'uploading_documents',
    completedStages: state.completedStages.filter(
      (id) => id !== 'uploading_documents' && id !== 'extracting_documents',
    ),
    uploadDetail: {
      currentIndex: detail.currentIndex,
      totalFiles: detail.totalFiles,
      filename: detail.filename,
      bytePercent: clamped,
    },
  }
}

export function beginPipelineAnalysisStage(
  state: AnalysisProgressState,
): AnalysisProgressState {
  if (state.status !== 'running') {
    return state
  }
  const completed: AnalysisStageId[] = state.hasDocuments
    ? ['uploading_documents', 'extracting_documents']
    : []
  return {
    ...state,
    activeStageId: 'analyzing_requirements',
    completedStages: completed,
    uploadDetail: null,
  }
}

/**
 * Advances active visual stage based on elapsed request duration across the single backend AI call.
 * Does not invent fake completion percentages or mark `preparing_results` finished before response resolves.
 */
export function advancePipelineStageByElapsed(
  state: AnalysisProgressState,
  elapsedSeconds: number,
): AnalysisProgressState {
  if (state.status !== 'running') {
    return state
  }
  const safeElapsed = Math.max(0, Math.floor(elapsedSeconds))
  if (state.backendSynced) {
    return state.elapsedSeconds === safeElapsed ? state : { ...state, elapsedSeconds: safeElapsed }
  }
  if (
    state.activeStageId === 'uploading_documents' ||
    state.activeStageId === 'extracting_documents'
  ) {
    return { ...state, elapsedSeconds: safeElapsed }
  }

  let resolvedStage: AnalysisStageId = 'analyzing_requirements'
  for (const step of AI_STAGE_TIMELINE_DEFAULT) {
    if (safeElapsed >= step.minElapsedSeconds) {
      resolvedStage = step.stageId
    }
  }

  const orderedStages = getAnalysisStagesForWorkflow(state.hasDocuments).map((s) => s.id)
  const targetIdx = orderedStages.indexOf(resolvedStage)
  const completed =
    targetIdx > 0 ? orderedStages.slice(0, targetIdx) : state.completedStages

  return {
    ...state,
    activeStageId: resolvedStage,
    completedStages: completed,
    elapsedSeconds: safeElapsed,
  }
}

/**
 * Synchronizes progress UI monotonically with authoritative backend job stages.
 */
export function syncAnalysisStageFromBackend(
  state: AnalysisProgressState,
  backendStage: GenerationJobStage,
): AnalysisProgressState {
  if (state.status !== 'running') {
    return state
  }
  let targetStage: AnalysisStageId | null = null
  if (backendStage === 'queued' || backendStage === 'analyzing_requirements') {
    targetStage = 'analyzing_requirements'
  } else if (backendStage === 'identifying_artifacts') {
    targetStage = 'identifying_artifacts'
  } else if (backendStage === 'generating_brief') {
    targetStage = 'generating_brief'
  } else if (backendStage === 'preparing_results') {
    targetStage = 'preparing_results'
  }
  if (!targetStage) {
    return { ...state, backendSynced: true }
  }

  const orderedStages = getAnalysisStagesForWorkflow(state.hasDocuments).map((s) => s.id)
  const currentIdx = state.activeStageId ? orderedStages.indexOf(state.activeStageId) : -1
  const targetIdx = orderedStages.indexOf(targetStage)
  const nextIdx = Math.max(currentIdx, targetIdx)
  const nextStage = nextIdx >= 0 ? orderedStages[nextIdx] : targetStage
  const completed = nextIdx > 0 ? orderedStages.slice(0, nextIdx) : state.completedStages

  return {
    ...state,
    activeStageId: nextStage,
    completedStages: completed,
    uploadDetail: null,
    backendSynced: true,
  }
}

export function completeAnalysisProgress(
  state: AnalysisProgressState,
): AnalysisProgressState {
  const allIds = getAnalysisStagesForWorkflow(state.hasDocuments).map((s) => s.id)
  return {
    ...state,
    status: 'completed',
    activeStageId: null,
    completedStages: allIds,
    uploadDetail: null,
    errorMessage: null,
  }
}

export function failAnalysisProgress(
  state: AnalysisProgressState,
  errorMessage: string,
): AnalysisProgressState {
  return {
    ...state,
    status: 'failed',
    uploadDetail: state.uploadDetail
      ? { ...state.uploadDetail, bytePercent: null }
      : null,
    errorMessage,
  }
}

export function formatAnalysisFailureMessage(
  err: unknown,
  fallback = 'Failed to generate project workspace.',
): string {
  if (err instanceof BriefReadyApiError) {
    if (err.code === 'NETWORK_ERROR' || err.status === 0) {
      return 'Network request failed — unable to reach BriefReady API (server may be waking up or restarting). Check your connection and retry.'
    }
    if (err.status === 408 || err.code === 'REQUEST_TIMEOUT') {
      return 'The analysis request timed out while waiting for BriefReady API. Please retry — your project and uploaded documents are saved.'
    }
    if (err.status === 504 || err.code === 'AI_PROVIDER_TIMEOUT') {
      return 'AI analysis timed out before finishing. Click Retry Analysis to run again.'
    }
    if (err.status === 429 || err.code === 'RATE_LIMIT_EXCEEDED') {
      return 'AI provider or upload rate limit reached. Wait a moment and retry.'
    }
    if (err.status === 502 || err.code === 'AI_PROVIDER_ERROR') {
      return err.message || 'AI provider returned an unexpected output. Please retry analysis.'
    }
    if (err.status === 503 || err.code === 'SERVICE_UNAVAILABLE') {
      return err.message || 'Analysis service is temporarily unavailable.'
    }
    return err.message || fallback
  }
  if (err instanceof Error && err.message) {
    return err.message
  }
  return fallback
}
