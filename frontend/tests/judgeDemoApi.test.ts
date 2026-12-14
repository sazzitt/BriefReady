import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { createApiClient } from '../src/services/apiClient.ts'
import { createBriefReadyApi } from '../src/services/projectsApi.ts'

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
  })
})
