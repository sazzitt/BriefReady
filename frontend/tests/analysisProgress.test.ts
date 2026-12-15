import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  advancePipelineStageByElapsed,
  applyDocumentUploadProgress,
  beginPipelineAnalysisStage,
  completeAnalysisProgress,
  createIdleAnalysisProgress,
  createRunningAnalysisProgress,
  failAnalysisProgress,
  formatAnalysisFailureMessage,
  getAnalysisStageLabel,
  getAnalysisStagesForWorkflow,
  syncAnalysisStageFromBackend,
} from '../src/lib/analysis-progress.ts'
import {
  executeExistingProjectRegeneration,
  executeNewProjectGeneration,
  type AnalysisWorkflowCallbacks,
  type GenerationApiAdapter,
} from '../src/lib/analysis-workflow.ts'
import { BriefReadyApiError, createApiClient } from '../src/services/apiClient.ts'
import type {
  GenerationJobStatusResponse,
  ProjectWorkspace,
} from '../src/types/briefready.ts'

describe('Analysis Progress workflow stages and state transitions', () => {
  it('omits document upload and extraction stages when no supporting documents are attached', () => {
    const stages = getAnalysisStagesForWorkflow(false)
    assert.deepEqual(
      stages.map((s) => s.id),
      [
        'analyzing_requirements',
        'identifying_artifacts',
        'generating_brief',
        'preparing_results',
      ],
    )

    let state = createRunningAnalysisProgress({ includeDocumentUploadStages: false })
    assert.equal(state.status, 'running')
    assert.equal(state.activeStageId, 'analyzing_requirements')
    assert.equal(state.uploadDetail, null)
    assert.equal(getAnalysisStageLabel(state.activeStageId), 'Analyzing client requirements')

    state = advancePipelineStageByElapsed(state, 4)
    assert.equal(state.activeStageId, 'identifying_artifacts')
    assert.deepEqual(state.completedStages, ['analyzing_requirements'])

    state = advancePipelineStageByElapsed(state, 9)
    assert.equal(state.activeStageId, 'generating_brief')
    assert.deepEqual(state.completedStages, [
      'analyzing_requirements',
      'identifying_artifacts',
    ])

    // Even at long elapsed durations before HTTP response finishes, preparing_results stays running, never done prematurely
    state = advancePipelineStageByElapsed(state, 25)
    assert.equal(state.activeStageId, 'preparing_results')
    assert.equal(state.completedStages.includes('preparing_results'), false)
    assert.equal(state.status, 'running')
    assert.equal(state.elapsedSeconds, 25)

    // Completion marks all stages done cleanly and clears active stage
    const done = completeAnalysisProgress(state)
    assert.equal(done.status, 'completed')
    assert.equal(done.activeStageId, null)
    assert.deepEqual(
      done.completedStages,
      stages.map((s) => s.id),
    )
  })

  it('tracks real upload progress, extraction transition, and full 6-stage pipeline with documents', () => {
    const stages = getAnalysisStagesForWorkflow(true)
    assert.deepEqual(
      stages.map((s) => s.id),
      [
        'uploading_documents',
        'extracting_documents',
        'analyzing_requirements',
        'identifying_artifacts',
        'generating_brief',
        'preparing_results',
      ],
    )

    let state = createRunningAnalysisProgress({
      includeDocumentUploadStages: true,
      firstFilename: 'requirements.pdf',
      totalFiles: 2,
    })
    assert.equal(state.activeStageId, 'uploading_documents')
    assert.equal(state.uploadDetail?.bytePercent, 0)

    state = applyDocumentUploadProgress(state, {
      currentIndex: 1,
      totalFiles: 2,
      filename: 'requirements.pdf',
      bytePercent: 64,
    })
    assert.equal(state.activeStageId, 'uploading_documents')
    assert.equal(state.uploadDetail?.bytePercent, 64)

    // Reaching 100% uploaded switches honestly to backend extraction without fake byte percentage
    state = applyDocumentUploadProgress(state, {
      currentIndex: 1,
      totalFiles: 2,
      filename: 'requirements.pdf',
      bytePercent: 100,
    })
    assert.equal(state.activeStageId, 'extracting_documents')
    assert.equal(state.uploadDetail?.bytePercent, null)
    assert.deepEqual(state.completedStages, ['uploading_documents'])

    // Transition to second DOCX file upload resets back to uploading_documents with real %
    state = applyDocumentUploadProgress(state, {
      currentIndex: 2,
      totalFiles: 2,
      filename: 'scope.docx',
      bytePercent: 30,
    })
    assert.equal(state.activeStageId, 'uploading_documents')
    assert.equal(state.uploadDetail?.currentIndex, 2)
    assert.equal(state.uploadDetail?.bytePercent, 30)

    // Entering AI generation marks both document stages done
    state = beginPipelineAnalysisStage(state)
    assert.equal(state.activeStageId, 'analyzing_requirements')
    assert.deepEqual(state.completedStages, ['uploading_documents', 'extracting_documents'])
    assert.equal(state.uploadDetail, null)

    const completed = completeAnalysisProgress(state)
    assert.equal(completed.status, 'completed')
    assert.equal(completed.completedStages.length, 6)
  })

  it('handles failures, preserves stage diagnostics, formats timeouts/network errors, and resets cleanly on retry', () => {
    let state = createRunningAnalysisProgress({ includeDocumentUploadStages: false })
    state = advancePipelineStageByElapsed(state, 8)

    const timeoutMsg = formatAnalysisFailureMessage(
      new BriefReadyApiError({
        status: 504,
        code: 'AI_PROVIDER_TIMEOUT',
        message: 'Timed out',
      }),
    )
    assert.match(timeoutMsg, /timed out/i)

    const networkMsg = formatAnalysisFailureMessage(
      new BriefReadyApiError({
        status: 0,
        code: 'NETWORK_ERROR',
        message: 'Network request failed',
      }),
    )
    assert.match(networkMsg, /Network request failed/i)

    const failed = failAnalysisProgress(state, timeoutMsg)
    assert.equal(failed.status, 'failed')
    assert.equal(failed.activeStageId, 'generating_brief')
    assert.equal(failed.errorMessage, timeoutMsg)
    assert.deepEqual(failed.completedStages, [
      'analyzing_requirements',
      'identifying_artifacts',
    ])

    // Subsequent elapsed tick never advances after failure or completion
    assert.deepEqual(advancePipelineStageByElapsed(failed, 99), failed)

    // Retrying or dismissing resets cleanly to fresh state
    const retried = createRunningAnalysisProgress({ includeDocumentUploadStages: false })
    assert.equal(retried.status, 'running')
    assert.equal(retried.errorMessage, null)
    assert.equal(retried.elapsedSeconds, 0)
    assert.deepEqual(retried.completedStages, [])

    const idle = createIdleAnalysisProgress()
    assert.equal(idle.status, 'idle')
    assert.equal(idle.activeStageId, null)
  })
})

function buildSampleWorkspace(projectId = 'proj-201'): ProjectWorkspace {
  const now = '2026-12-13T03:50:40Z'
  return {
    project: {
      id: projectId,
      title: 'B2B Design Agency Client Portal',
      original_text: 'Sample request',
      project_context: null,
      status: 'IN_CLARIFICATION',
      approval_status: 'NONE',
      is_anonymous: true,
      claim_expires_at: '2026-12-20T03:50:40Z',
      created_at: now,
      updated_at: now,
    },
    current_analysis_run: {
      id: 'run-1',
      version: 1,
      model_name: 'openai/gpt-oss-120b',
      is_current: true,
      created_at: now,
      updated_at: now,
      analysis: {
        original_request: 'Sample request',
        requirements: [],
        total_requirements: 1,
        confirmed_count: 1,
        unclear_count: 0,
        missing_count: 0,
      },
    },
    clarifications: [],
    current_brief: null,
    deliverables: [],
    documents: [],
  }
}

describe('Analysis generation completion & race-condition regressions', () => {
  it('transitions synchronously out of running stage 4 to results-dashboard when HTTP 201 resolves after long elapsed ticks', async () => {
    let progress = createIdleAnalysisProgress()
    let isGenerating = false
    let activeWorkspace: ProjectWorkspace | null = null
    let activeSection = 'request-input'
    let savedClaimToken: string | null = null
    let timerStopped = false
    let infoMsg: string | null = null
    let errMsg: string | null = null
    let delayedTimerTick: (() => void) | null = null

    const sampleWorkspace = buildSampleWorkspace('proj-race-201')

    const api: GenerationApiAdapter = {
      async createAndGenerateProject() {
        // Simulate elapsed time advancing all the way to stage 4 (preparing_results)
        progress = advancePipelineStageByElapsed(progress, 25)
        assert.equal(progress.activeStageId, 'preparing_results')
        assert.equal(progress.status, 'running')
        // Capture a delayed timer callback to verify firing after 201 cannot revert progress to stage 4
        delayedTimerTick = () => {
          progress = advancePipelineStageByElapsed(progress, 171)
        }
        return { workspace: sampleWorkspace, claim_token: 'anon-claim-201' }
      },
      async createProject() {
        throw new Error('unused')
      },
      async uploadProjectDocument() {
        throw new Error('unused')
      },
      async generateForProject() {
        throw new Error('unused')
      },
    }

    const callbacks: AnalysisWorkflowCallbacks = {
      isCurrentAttempt: () => true,
      startPipelineTimer: () => {},
      stopPipelineTimer: () => {
        timerStopped = true
      },
      onStartGeneration: (initial) => {
        isGenerating = true
        progress = initial
      },
      onUpdateProgress: (updater) => {
        progress = updater(progress)
      },
      onPersistClaimToken: (tok) => {
        savedClaimToken = tok
      },
      onApplyCompletedWorkspace: ({ workspace, infoMessage, nextSection }) => {
        activeWorkspace = workspace
        infoMsg = infoMessage
        activeSection = nextSection
      },
      onApplyPartialDraft: () => {},
      onFailGeneration: (msg) => {
        errMsg = msg
      },
      onFinishGeneration: () => {
        isGenerating = false
      },
      formatUploadError: (_e, fallback) => fallback,
    }

    const ok = await executeNewProjectGeneration({
      api,
      payload: { original_text: 'Build portal', project_context: null },
      callbacks,
    })

    assert.equal(ok, true)
    assert.equal(timerStopped, true)
    assert.equal(isGenerating, false)
    assert.equal(progress.status, 'completed')
    assert.equal(progress.activeStageId, null)
    assert.equal(activeSection, 'results-dashboard')
    assert.equal(activeWorkspace?.project.id, 'proj-race-201')
    assert.equal(savedClaimToken, 'anon-claim-201')
    assert.match(infoMsg ?? '', /generated/i)
    assert.equal(errMsg, null)

    // Even if a queued browser interval callback fires after completion, stage 4 must stay completed
    delayedTimerTick?.()
    assert.equal(progress.status, 'completed')
    assert.equal(progress.activeStageId, null)
  })

  it('ignores stale HTTP 201 callbacks when user navigates/cancels mid-flight and handles empty 201 JSON cleanly', async () => {
    let activeAttempt = 1
    let progress = createIdleAnalysisProgress()
    let isGenerating = false
    let activeWorkspace: ProjectWorkspace | null = buildSampleWorkspace('proj-other')
    let activeSection = 'project-brief'
    let failCount = 0

    let resolveLateResponse!: (val: { workspace: ProjectWorkspace; claim_token: string | null }) => void
    const latePromise = new Promise<{ workspace: ProjectWorkspace; claim_token: string | null }>(
      (resolve) => {
        resolveLateResponse = resolve
      },
    )

    const api: GenerationApiAdapter = {
      async createAndGenerateProject() {
        return latePromise
      },
      async createProject() {
        throw new Error('unused')
      },
      async uploadProjectDocument() {
        throw new Error('unused')
      },
      async generateForProject() {
        throw new Error('unused')
      },
    }

    const controller = new AbortController()
    const runPromise = executeNewProjectGeneration({
      api,
      payload: { original_text: 'Stale request', project_context: null },
      signal: controller.signal,
      callbacks: {
        isCurrentAttempt: () => activeAttempt === 1,
        startPipelineTimer: () => {},
        stopPipelineTimer: () => {},
        onStartGeneration: (initial) => {
          isGenerating = true
          progress = initial
        },
        onUpdateProgress: (updater) => {
          if (activeAttempt === 1) progress = updater(progress)
        },
        onPersistClaimToken: () => {},
        onApplyCompletedWorkspace: ({ workspace, nextSection }) => {
          activeWorkspace = workspace
          activeSection = nextSection
        },
        onApplyPartialDraft: () => {},
        onFailGeneration: () => {
          failCount += 1
        },
        onFinishGeneration: () => {
          isGenerating = false
        },
        formatUploadError: (_e, fallback) => fallback,
      },
    })

    // User switches away (attempt incremented + aborted + reset)
    activeAttempt = 2
    controller.abort()
    progress = createIdleAnalysisProgress()
    isGenerating = false

    // Late HTTP 201 arrives for cancelled attempt #1
    resolveLateResponse({ workspace: buildSampleWorkspace('proj-stale'), claim_token: 'stale' })
    const result = await runPromise
    assert.equal(result, false)
    assert.equal(activeWorkspace.project.id, 'proj-other')
    assert.equal(activeSection, 'project-brief')
    assert.equal(progress.status, 'idle')
    assert.equal(isGenerating, false)
    assert.equal(failCount, 0)

    // apiClient rejects empty HTTP 201 payload with structured INVALID_RESPONSE rather than hanging
    const badClient = createApiClient({
      baseUrl: 'https://example.test',
      fetchImpl: async () => new Response('', { status: 201 }),
    })
    await assert.rejects(
      () => badClient.request('/api/v1/projects/generate', { method: 'POST', body: {} }),
      (err: unknown) => err instanceof BriefReadyApiError && err.code === 'INVALID_RESPONSE',
    )
  })
})

describe('Tracked generation job polling & timeout resilience', () => {
  it('syncs backend stages monotonically, tolerates transient poll errors, and completes cleanly on results-dashboard', async () => {
    let progress = createIdleAnalysisProgress()
    let activeWorkspace: ProjectWorkspace | null = null
    let activeSection = 'project-brief'
    let isGenerating = false
    let pollCalls = 0
    const observedStages: string[] = []
    const sampleWorkspace = buildSampleWorkspace('proj-job-202')
    const jobId = 'job-uuid-1'
    const now = '2026-12-14T13:30:00Z'

    const api: Pick<
      GenerationApiAdapter,
      'generateForProject' | 'startGenerationJob' | 'getGenerationJobStatus'
    > = {
      async generateForProject() {
        throw new Error('sync generateForProject should not run when jobs API is available')
      },
      async startGenerationJob(projectId): Promise<GenerationJobStatusResponse> {
        return {
          job_id: jobId,
          project_id: projectId,
          status: 'RUNNING',
          stage: 'analyzing_requirements',
          started_at: now,
          updated_at: now,
          workspace: null,
          error_code: null,
          error_message: null,
        }
      },
      async getGenerationJobStatus(projectId): Promise<GenerationJobStatusResponse> {
        pollCalls += 1
        if (pollCalls === 1) {
          return {
            job_id: jobId,
            project_id: projectId,
            status: 'RUNNING',
            stage: 'identifying_artifacts',
            started_at: now,
            updated_at: now,
            workspace: null,
            error_code: null,
            error_message: null,
          }
        }
        if (pollCalls >= 2 && pollCalls <= 5) {
          // Up to 5 consecutive transient network hiccups must not fail an active backend job
          throw new BriefReadyApiError({
            status: 0,
            code: 'NETWORK_ERROR',
            message: 'Temporary network blip',
          })
        }
        if (pollCalls === 6) {
          // Elapsed ticks while backendSynced must advance seconds without overwriting backend stage
          progress = advancePipelineStageByElapsed(progress, 99)
          return {
            job_id: jobId,
            project_id: projectId,
            status: 'RUNNING',
            stage: 'generating_brief',
            started_at: now,
            updated_at: now,
            workspace: null,
            error_code: null,
            error_message: null,
          }
        }
        return {
          job_id: jobId,
          project_id: projectId,
          status: 'COMPLETED',
          stage: 'completed',
          started_at: now,
          updated_at: now,
          workspace: sampleWorkspace,
          error_code: null,
          error_message: null,
        }
      },
    }

    const ok = await executeExistingProjectRegeneration({
      api,
      projectId: 'proj-job-202',
      pollIntervalMs: 1,
      callbacks: {
        isCurrentAttempt: () => true,
        startPipelineTimer: () => {},
        stopPipelineTimer: () => {},
        onStartGeneration: (initial) => {
          isGenerating = true
          progress = initial
        },
        onUpdateProgress: (updater) => {
          progress = updater(progress)
          if (progress.activeStageId) {
            observedStages.push(progress.activeStageId)
          }
        },
        onApplyCompletedWorkspace: ({ workspace, nextSection }) => {
          activeWorkspace = workspace
          activeSection = nextSection
        },
        onFailGeneration: (msg) => {
          throw new Error(`Unexpected failure callback: ${msg}`)
        },
        onFinishGeneration: () => {
          isGenerating = false
        },
      },
    })

    assert.equal(ok, true)
    assert.equal(pollCalls, 7)
    assert.equal(progress.status, 'completed')
    assert.equal(isGenerating, false)
    assert.equal(activeWorkspace?.project.id, 'proj-job-202')
    assert.equal(activeSection, 'results-dashboard')
    assert.deepEqual(observedStages, [
      'analyzing_requirements',
      'identifying_artifacts',
      'generating_brief',
    ])

    // Monotonic sync helper ignores backwards jumps while keeping timer elapsedSeconds
    const synced = syncAnalysisStageFromBackend(
      { ...createRunningAnalysisProgress({ includeDocumentUploadStages: false }), activeStageId: 'generating_brief' },
      'analyzing_requirements',
    )
    assert.equal(synced.activeStageId, 'generating_brief')
    assert.equal(synced.backendSynced, true)
    const elapsedUpdated = advancePipelineStageByElapsed(synced, 42)
    assert.equal(elapsedUpdated.activeStageId, 'generating_brief')
    assert.equal(elapsedUpdated.elapsedSeconds, 42)
  })

  it('surfaces backend job failure cleanly without fake workspace and stops polling on abort', async () => {
    let progress = createIdleAnalysisProgress()
    let failMessage: string | null = null
    let appliedWorkspace = false
    const now = '2026-12-14T13:30:00Z'

    const failingApi: Pick<
      GenerationApiAdapter,
      'generateForProject' | 'startGenerationJob' | 'getGenerationJobStatus'
    > = {
      async generateForProject() {
        throw new Error('unused')
      },
      async startGenerationJob(projectId) {
        return {
          job_id: 'job-fail-1',
          project_id: projectId,
          status: 'RUNNING',
          stage: 'analyzing_requirements',
          started_at: now,
          updated_at: now,
          workspace: null,
          error_code: null,
          error_message: null,
        }
      },
      async getGenerationJobStatus(projectId) {
        return {
          job_id: 'job-fail-1',
          project_id: projectId,
          status: 'FAILED',
          stage: 'failed',
          started_at: now,
          updated_at: now,
          workspace: null,
          error_code: 'SERVICE_UNAVAILABLE',
          error_message: 'AI analysis provider is temporarily busy. Please retry.',
        }
      },
    }

    const ok = await executeExistingProjectRegeneration({
      api: failingApi,
      projectId: 'proj-fail-1',
      pollIntervalMs: 1,
      callbacks: {
        isCurrentAttempt: () => true,
        startPipelineTimer: () => {},
        stopPipelineTimer: () => {},
        onStartGeneration: (initial) => {
          progress = initial
        },
        onUpdateProgress: (updater) => {
          progress = updater(progress)
        },
        onApplyCompletedWorkspace: () => {
          appliedWorkspace = true
        },
        onFailGeneration: (msg) => {
          failMessage = msg
        },
        onFinishGeneration: () => {},
      },
    })

    assert.equal(ok, false)
    assert.equal(appliedWorkspace, false)
    assert.equal(progress.status, 'failed')
    assert.match(failMessage ?? '', /temporarily busy/i)

    // Pre-aborted run does not leave error state or complete
    const controller = new AbortController()
    controller.abort()
    let abortedFailCalls = 0
    const abortedOk = await executeExistingProjectRegeneration({
      api: failingApi,
      projectId: 'proj-abort-1',
      signal: controller.signal,
      pollIntervalMs: 50,
      callbacks: {
        isCurrentAttempt: () => !controller.signal.aborted,
        startPipelineTimer: () => {},
        stopPipelineTimer: () => {},
        onStartGeneration: () => {},
        onUpdateProgress: () => {},
        onApplyCompletedWorkspace: () => {
          appliedWorkspace = true
        },
        onFailGeneration: () => {
          abortedFailCalls += 1
        },
        onFinishGeneration: () => {},
      },
    })
    assert.equal(abortedOk, false)
    assert.equal(abortedFailCalls, 0)
    assert.equal(appliedWorkspace, false)
  })
})
