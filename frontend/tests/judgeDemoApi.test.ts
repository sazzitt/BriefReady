import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  createIdleAnalysisProgress,
  type AnalysisProgressState,
} from '../src/lib/analysis-progress.ts'
import {
  executeExistingProjectRegeneration,
  type AnalysisWorkflowCallbacks,
  type GenerationApiAdapter,
} from '../src/lib/analysis-workflow.ts'
import { createApiClient } from '../src/services/apiClient.ts'
import { createBriefReadyApi } from '../src/services/projectsApi.ts'
import type { ProjectWorkspace } from '../src/types/briefready.ts'

describe('Judge Demo API client methods', () => {
  it('calls loginAsJudgeDemo without auth headers and loadJudgeSampleProject with Bearer JWT only', async () => {
    const captured: Array<{ url: string; method: string; headers: Record<string, string> }> = []
    const client = createApiClient({
      baseUrl: 'https://briefready.example.com',
      getAccessToken: async () => 'judge-jwt-token',
      getClaimToken: () => 'anon-claim-token',
      fetchImpl: async (input, init) => {
        const url = String(input)
        captured.push({
          url,
          method: init?.method ?? 'GET',
          headers: (init?.headers ?? {}) as Record<string, string>,
        })
        if (url.endsWith('/auth/judge-demo')) {
          return new Response(
            JSON.stringify({
              access_token: 'judge-jwt-token',
              refresh_token: 'judge-refresh-token',
              token_type: 'bearer',
              expires_in: 3600,
              user_id: '00000000-0000-0000-0000-000000000001',
              email: 'judge@demo.test',
              full_name: 'Hackathon Judge',
              is_demo: true,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        return new Response(
          JSON.stringify({
            workspace: {
              project: {
                id: '00000000-0000-0000-0000-000000000002',
                title: 'ShopEase E-Commerce Platform',
                original_text: 'Build an e-commerce website called ShopEase.',
                project_context: 'ShopEase responsive e-commerce web application',
                status: 'DRAFT',
                approval_status: 'NONE',
                is_anonymous: false,
                claim_expires_at: null,
                created_at: '2026-12-13T00:00:00Z',
                updated_at: '2026-12-13T00:00:00Z',
              },
              current_analysis_run: null,
              clarifications: [],
              current_brief: null,
              deliverables: [],
              documents: [],
            },
            reused_project: false,
            reused_document: false,
            sample_pdf_filename: 'ShopEase_Project_Requirements.pdf',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      },
    })

    const api = createBriefReadyApi(client)

    const loginRes = await api.loginAsJudgeDemo()
    assert.equal(loginRes.is_demo, true)
    assert.equal(captured[0]?.url, 'https://briefready.example.com/api/v1/auth/judge-demo')
    assert.equal(captured[0]?.method, 'POST')
    assert.equal(captured[0]?.headers.Authorization, undefined)
    assert.equal(captured[0]?.headers['X-Claim-Token'], undefined)

    const sampleRes = await api.loadJudgeSampleProject()
    assert.equal(sampleRes.sample_pdf_filename, 'ShopEase_Project_Requirements.pdf')
    assert.equal(captured[1]?.url, 'https://briefready.example.com/api/v1/projects/judge-sample')
    assert.equal(captured[1]?.method, 'POST')
    assert.equal(captured[1]?.headers.Authorization, 'Bearer judge-jwt-token')
    assert.equal(captured[1]?.headers['X-Claim-Token'], undefined)

    const prefetchedRes = await api.loadJudgeSampleProject(undefined, 'direct-prefetched-jwt')
    assert.equal(prefetchedRes.sample_pdf_filename, 'ShopEase_Project_Requirements.pdf')
    assert.equal(captured[2]?.headers.Authorization, 'Bearer direct-prefetched-jwt')
    assert.equal(captured[2]?.headers['X-Claim-Token'], undefined)

    // Neither judge login nor sample loading may call /analyze or /generate
    assert.equal(
      captured.some((c) => c.url.includes('/analyze') || c.url.includes('/generate')),
      false,
    )
  })

  it('enforces manual judge step separation: sample load stays non-analyzed and Analyse triggers one generate call', async () => {
    const calledUrls: string[] = []
    let generateCallCount = 0
    let activeSection: 'request-input' | 'results-dashboard' = 'request-input'
    let activeWorkspace: ProjectWorkspace | null = null
    let isGenerating = false
    let progress: AnalysisProgressState = createIdleAnalysisProgress()

    const generatedWorkspace: ProjectWorkspace = {
      project: {
        id: 'judge-proj-1',
        title: 'ShopEase E-Commerce Platform',
        original_text: 'Build an e-commerce website called ShopEase.',
        project_context: 'ShopEase responsive e-commerce web application',
        status: 'IN_CLARIFICATION',
        approval_status: 'NONE',
        is_anonymous: false,
        claim_expires_at: null,
        created_at: '2026-12-14T00:00:00Z',
        updated_at: '2026-12-14T00:01:00Z',
      },
      current_analysis_run: {
        id: 'run-1',
        version: 1,
        model_name: 'gemini-2.5-flash',
        is_current: true,
        analysis: {
          original_request: 'Build an e-commerce website called ShopEase.',
          requirements: [
            {
              id: 'REQ-001',
              title: 'Cart checkout',
              description: 'Users can add items to cart.',
              status: 'CONFIRMED',
              source_text: '1 Users can add products to a shopping cart.',
              clarification_needed: false,
              source_type: 'DOCUMENT',
              source_page: 1,
              source_label: 'ShopEase_Project_Requirements.pdf (p. 1)',
            },
          ],
          total_requirements: 1,
          confirmed_count: 1,
          unclear_count: 0,
          missing_count: 0,
        },
        created_at: '2026-12-14T00:01:00Z',
        updated_at: '2026-12-14T00:01:00Z',
      },
      clarifications: [],
      current_brief: {
        id: 'brief-1',
        version: 1,
        is_current: true,
        source_type: 'AI_GENERATED',
        revision_note: 'Initial project brief generated.',
        restored_from_version: null,
        analysis_run_id: 'run-1',
        brief: {
          title: 'ShopEase E-Commerce Platform',
          summary: 'Generated summary.',
          objectives: ['Launch ShopEase'],
          scope_in: ['Storefront'],
          scope_out: [],
          target_users: ['Customers'],
          constraints: [],
          assumptions: [],
        },
        created_at: '2026-12-14T00:01:00Z',
        updated_at: '2026-12-14T00:01:00Z',
      },
      deliverables: [],
      documents: [],
    }

    const client = createApiClient({
      baseUrl: 'https://briefready.example.com',
      getAccessToken: async () => 'judge-jwt-token',
      fetchImpl: async (input) => {
        const url = String(input)
        calledUrls.push(url)
        if (url.endsWith('/auth/judge-demo')) {
          return new Response(
            JSON.stringify({
              access_token: 'judge-jwt-token',
              refresh_token: 'judge-refresh-token',
              token_type: 'bearer',
              expires_in: 3600,
              user_id: 'judge-user-1',
              email: 'judge@demo.test',
              full_name: 'Judge',
              is_demo: true,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        if (url.endsWith('/projects/judge-sample')) {
          return new Response(
            JSON.stringify({
              workspace: {
                project: {
                  ...generatedWorkspace.project,
                  status: 'DRAFT',
                },
                current_analysis_run: null,
                clarifications: [],
                current_brief: null,
                deliverables: [],
                documents: [],
              },
              reused_project: false,
              reused_document: false,
              sample_pdf_filename: 'ShopEase_Project_Requirements.pdf',
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        if (url.endsWith('/projects/judge-proj-1/generate')) {
          generateCallCount += 1
          return new Response(JSON.stringify(generatedWorkspace), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          })
        }
        throw new Error(`Unexpected URL: ${url}`)
      },
    })

    const api = createBriefReadyApi(client)

    // Step 1: Judge login only authenticates
    await api.loginAsJudgeDemo()
    assert.deepEqual(calledUrls, ['https://briefready.example.com/api/v1/auth/judge-demo'])

    // Step 2: Explicit sample load fetches sample DRAFT without starting analysis
    const sample = await api.loadJudgeSampleProject()
    activeWorkspace = sample.workspace
    assert.equal(activeWorkspace.current_brief, null)
    assert.equal(activeSection, 'request-input')
    assert.equal(generateCallCount, 0)

    // Step 3: Explicit Analyse executes once and navigates to Results Dashboard only on completion
    const genAdapter: GenerationApiAdapter = {
      createAndGenerateProject: api.createAndGenerateProject,
      createProject: api.createProject,
      uploadProjectDocument: api.uploadProjectDocument,
      generateForProject: api.generateForProject,
    }
    const callbacks: AnalysisWorkflowCallbacks = {
      isCurrentAttempt: () => true,
      startPipelineTimer: () => {},
      stopPipelineTimer: () => {},
      onStartGeneration: (init) => {
        isGenerating = true
        progress = init
      },
      onUpdateProgress: (updater) => {
        progress = updater(progress)
      },
      onPersistClaimToken: () => {},
      onApplyCompletedWorkspace: ({ workspace, nextSection }) => {
        activeWorkspace = workspace
        activeSection = nextSection as 'request-input' | 'results-dashboard'
      },
      onApplyPartialDraft: () => {},
      onFailGeneration: () => {},
      onFinishGeneration: () => {
        isGenerating = false
      },
      formatUploadError: (_e, fallback) => fallback,
    }

    const ok = await executeExistingProjectRegeneration({
      api: genAdapter,
      projectId: activeWorkspace.project.id,
      payload: {
        original_text: activeWorkspace.project.original_text,
        project_context: activeWorkspace.project.project_context,
      },
      callbacks,
    })

    assert.equal(ok, true)
    assert.equal(generateCallCount, 1)
    assert.equal(isGenerating, false)
    assert.equal(progress.status, 'completed')
    assert.equal(activeSection, 'results-dashboard')
    assert.equal(activeWorkspace?.current_brief?.brief.title, 'ShopEase E-Commerce Platform')
    assert.equal(activeWorkspace?.current_analysis_run?.analysis.total_requirements, 1)
  })

  it('retries transient cold-start 503/network failures once on judge login and sample load while failing fast on 401/429', async () => {
    let loginCalls = 0
    let sampleCalls = 0
    let unauthCalls = 0

    const client = createApiClient({
      baseUrl: 'https://briefready.example.com',
      getAccessToken: async () => 'judge-jwt',
      fetchImpl: async (input) => {
        const url = String(input)
        if (url.endsWith('/auth/judge-demo')) {
          loginCalls += 1
          if (loginCalls === 1) {
            return new Response(
              JSON.stringify({
                error: { code: 'SERVICE_UNAVAILABLE', message: 'Waking up', details: null },
              }),
              { status: 503, headers: { 'Content-Type': 'application/json' } },
            )
          }
          return new Response(
            JSON.stringify({
              access_token: 'judge-jwt',
              refresh_token: 'judge-refresh',
              token_type: 'bearer',
              expires_in: 3600,
              user_id: 'judge-uid',
              email: 'judge@demo.test',
              full_name: 'Judge',
              is_demo: true,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        if (url.endsWith('/projects/judge-sample')) {
          sampleCalls += 1
          if (sampleCalls === 1) {
            throw new TypeError('Failed to fetch')
          }
          return new Response(
            JSON.stringify({
              workspace: {
                project: {
                  id: 'judge-proj-retry',
                  title: 'ShopEase E-Commerce Platform',
                  original_text: 'Build an e-commerce website called ShopEase.',
                  project_context: 'ShopEase responsive e-commerce web application',
                  status: 'DRAFT',
                  approval_status: 'NONE',
                  is_anonymous: false,
                  claim_expires_at: null,
                  created_at: '2026-12-14T00:00:00Z',
                  updated_at: '2026-12-14T00:00:00Z',
                },
                current_analysis_run: null,
                clarifications: [],
                current_brief: null,
                deliverables: [],
                documents: [],
              },
              reused_project: false,
              reused_document: false,
              sample_pdf_filename: 'ShopEase_Project_Requirements.pdf',
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          )
        }
        if (url.endsWith('/projects')) {
          unauthCalls += 1
          return new Response(
            JSON.stringify({
              error: { code: 'RATE_LIMIT_EXCEEDED', message: 'Rate limited', details: null },
            }),
            { status: 429, headers: { 'Content-Type': 'application/json' } },
          )
        }
        throw new Error(`Unexpected URL: ${url}`)
      },
    })

    const api = createBriefReadyApi(client)
    const loginRes = await api.loginAsJudgeDemo()
    assert.equal(loginCalls, 2)
    assert.equal(loginRes.user_id, 'judge-uid')

    const sampleRes = await api.loadJudgeSampleProject()
    assert.equal(sampleCalls, 2)
    assert.equal(sampleRes.workspace.project.id, 'judge-proj-retry')

    await assert.rejects(() => api.listProjects())
    assert.equal(unauthCalls, 1)
  })
})
