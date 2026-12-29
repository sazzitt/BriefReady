import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import type { AnalysisProgressState } from '../src/lib/analysis-progress.ts'
import {
  executeNewProjectGeneration,
  type AnalysisWorkflowCallbacks,
  type GenerationApiAdapter,
} from '../src/lib/analysis-workflow.ts'
import { BriefReadyApiError, createApiClient } from '../src/services/apiClient.ts'
import { createBriefReadyApi } from '../src/services/projectsApi.ts'
import type { GenerationJobStatusResponse, ProjectWorkspace } from '../src/types/briefready.ts'

describe('Root-cause reliability hardening', () => {
  it('routes text-only new project generation through background generate-jobs when supported', async () => {
    const events: string[] = []
    let progress: AnalysisProgressState | null = null
    let appliedWorkspace: ProjectWorkspace | null = null
    let persistedClaimToken: string | null = null

    const projectSummary = {
      id: 'proj-text-only-1',
      title: 'Text-only draft',
      original_text: 'Build a client intake portal.',
      project_context: 'Web App',
      status: 'DRAFT' as const,
      approval_status: 'NONE' as const,
      is_anonymous: true,
      claim_expires_at: null,
      created_at: '2026-12-29T00:00:00Z',
      updated_at: '2026-12-29T00:00:00Z',
    }
    const completedWorkspace: ProjectWorkspace = {
      project: { ...projectSummary, status: 'BRIEF_READY' },
      current_analysis_run: null,
      clarifications: [],
      current_brief: null,
      deliverables: [],
      documents: [],
    }

    const adapter: GenerationApiAdapter = {
      async createAndGenerateProject() {
        events.push('sync_create_and_generate_should_not_run')
        throw new Error('Should not call synchronous /projects/generate')
      },
      async createProject() {
        events.push('create_project')
        return { project: projectSummary, claim_token: 'anon-claim-xyz' }
      },
      async uploadProjectDocument() {
        throw new Error('No uploads expected for text-only project')
      },
      async generateForProject() {
        throw new Error('Should use tracked generate-jobs endpoint')
      },
      async startGenerationJob(): Promise<GenerationJobStatusResponse> {
        events.push('start_job')
        return {
          job_id: 'job-1',
          project_id: projectSummary.id,
          status: 'RUNNING',
          stage: 'analyzing_requirements',
          started_at: '2026-12-29T00:00:00Z',
          updated_at: '2026-12-29T00:00:00Z',
          workspace: null,
          error_code: null,
          error_message: null,
        }
      },
      async getGenerationJobStatus(): Promise<GenerationJobStatusResponse> {
        events.push('poll_job')
        return {
          job_id: 'job-1',
          project_id: projectSummary.id,
          status: 'COMPLETED',
          stage: 'completed',
          started_at: '2026-12-29T00:00:00Z',
          updated_at: '2026-12-29T00:00:01Z',
          workspace: completedWorkspace,
          error_code: null,
          error_message: null,
        }
      },
    }

    const callbacks: AnalysisWorkflowCallbacks = {
      isCurrentAttempt: () => true,
      startPipelineTimer: () => events.push('timer_start'),
      stopPipelineTimer: () => events.push('timer_stop'),
      onStartGeneration: (init) => {
        progress = init
      },
      onUpdateProgress: (updater) => {
        if (progress) progress = updater(progress)
      },
      onPersistClaimToken: (token) => {
        persistedClaimToken = token
      },
      onApplyCompletedWorkspace: ({ workspace }) => {
        appliedWorkspace = workspace
      },
      onApplyPartialDraft: () => {
        events.push('partial_draft')
      },
      onFailGeneration: (msg) => {
        events.push(`fail:${msg}`)
      },
      onFinishGeneration: () => events.push('finish'),
      formatUploadError: (_err, fallback) => fallback,
    }

    const ok = await executeNewProjectGeneration({
      api: adapter,
      payload: { original_text: 'Build a client intake portal.', project_context: 'Web App' },
      stagedFiles: [],
      pollIntervalMs: 1,
      callbacks,
    })

    assert.equal(ok, true)
    assert.equal(persistedClaimToken, 'anon-claim-xyz')
    assert.equal(appliedWorkspace?.project.id, projectSummary.id)
    assert.deepEqual(events.slice(0, 4), ['create_project', 'timer_start', 'start_job', 'poll_job'])
    assert.equal(events.includes('sync_create_and_generate_should_not_run'), false)
  })

  it('maps browser fetch TypeError to honest wake-up/unreachable message', async () => {
    const client = createApiClient({
      baseUrl: 'https://briefready.example.com',
      fetchImpl: async () => {
        throw new TypeError('Failed to fetch')
      },
    })
    await assert.rejects(
      () => client.request('/health'),
      (err: unknown) => {
        assert.ok(err instanceof BriefReadyApiError)
        assert.equal(err.status, 0)
        assert.equal(err.code, 'NETWORK_ERROR')
        assert.match(err.message, /waking up|unreachable/i)
        return true
      },
    )
  })

  it('does not retry unconfigured 503 SERVICE_UNAVAILABLE on loginAsJudgeDemo', async () => {
    let calls = 0
    const client = createApiClient({
      baseUrl: 'https://briefready.example.com',
      fetchImpl: async () => {
        calls += 1
        return new Response(
          JSON.stringify({
            error: {
              code: 'SERVICE_UNAVAILABLE',
              message: 'Judge demo login is not configured on this server.',
            },
          }),
          { status: 503, headers: { 'Content-Type': 'application/json' } },
        )
      },
    })
    const api = createBriefReadyApi(client)
    await assert.rejects(() => api.loginAsJudgeDemo())
    assert.equal(calls, 1)
  })
})
