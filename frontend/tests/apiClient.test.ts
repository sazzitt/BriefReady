import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { BriefReadyApiError, createApiClient } from '../src/services/apiClient.ts'
import { createBriefReadyApi } from '../src/services/projectsApi.ts'

function jsonResponse(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('createApiClient and createBriefReadyApi', () => {
  it('attaches Bearer JWT and X-Claim-Token headers without credentials include', async () => {
    const captured: Array<{ url: string; init: RequestInit | undefined }> = []
    const client = createApiClient({
      baseUrl: 'http://127.0.0.1:8000/',
      getAccessToken: async () => 'jwt-token-123',
      getClaimToken: () => 'anon-claim-xyz',
      fetchImpl: async (input, init) => {
        captured.push({ url: String(input), init })
        return jsonResponse(200, { projects: [], total: 0 })
      },
    })

    const api = createBriefReadyApi(client)
    const res = await api.listProjects({ status: 'IN_CLARIFICATION', limit: 20, offset: 5 })

    assert.deepEqual(res, { projects: [], total: 0 })
    assert.equal(
      captured[0]?.url,
      'http://127.0.0.1:8000/api/v1/projects?status=IN_CLARIFICATION&limit=20&offset=5',
    )
    const headers = captured[0]?.init?.headers as Record<string, string>
    assert.equal(headers.Authorization, 'Bearer jwt-token-123')
    assert.equal(headers['X-Claim-Token'], 'anon-claim-xyz')
    assert.equal(captured[0]?.init?.credentials, undefined)
  })

  it('calls every Phase 3 persistence endpoint with expected HTTP methods and payloads', async () => {
    const calls: Array<{ url: string; method: string; body: unknown; headers: Record<string, string> }> = []
    const client = createApiClient({
      baseUrl: 'http://127.0.0.1:8000',
      getAccessToken: async () => 'jwt-abc',
      getClaimToken: () => 'stored-claim',
      fetchImpl: async (input, init) => {
        calls.push({
          url: String(input),
          method: init?.method ?? 'GET',
          body: init?.body ? JSON.parse(String(init.body)) : undefined,
          headers: (init?.headers ?? {}) as Record<string, string>,
        })
        if (init?.method === 'DELETE') {
          return new Response(null, { status: 204 })
        }
        return jsonResponse(200, { ok: true })
      },
    })
    const api = createBriefReadyApi(client)

    await api.createProject({ original_text: 'Build CRM', title: 'CRM' })
    await api.createAndGenerateProject({ original_text: 'Build CRM' })
    await api.getProjectWorkspace('p-1')
    await api.updateProject('p-1', { status: 'BRIEF_READY' })
    await api.deleteProject('p-1')
    await api.claimProject('p-1', 'override-claim')
    await api.generateForProject('p-1', { original_text: 'Updated CRM' })
    await api.answerClarification('p-1', 'c-1', { answered: true, answer: 'Q3' })
    await api.saveEditedBrief('p-1', {
      brief: {
        title: 'CRM',
        summary: 'Summary',
        objectives: ['O1'],
        scope_in: ['S1'],
        scope_out: [],
        target_users: ['Sales'],
        constraints: [],
        assumptions: [],
      },
    })
    await api.regenerateBrief('p-1')
    await api.toggleDeliverable('p-1', 'd-1', { completed: true })

    assert.deepEqual(
      calls.map((c) => `${c.method} ${c.url.replace('http://127.0.0.1:8000', '')}`),
      [
        'POST /api/v1/projects',
        'POST /api/v1/projects/generate',
        'GET /api/v1/projects/p-1',
        'PATCH /api/v1/projects/p-1',
        'DELETE /api/v1/projects/p-1',
        'POST /api/v1/projects/p-1/claim',
        'POST /api/v1/projects/p-1/generate',
        'PATCH /api/v1/projects/p-1/clarifications/c-1',
        'PUT /api/v1/projects/p-1/brief',
        'POST /api/v1/projects/p-1/brief/regenerate',
        'PATCH /api/v1/projects/p-1/deliverables/d-1',
      ],
    )
    assert.equal(calls[5]?.headers['X-Claim-Token'], 'override-claim')
  })

  it('retries once after 401 when refreshAccessToken provides a fresh token', async () => {
    let attempt = 0
    let unauthorizedTriggered = 0
    const client = createApiClient({
      baseUrl: 'http://127.0.0.1:8000',
      getAccessToken: async () => 'expired-jwt',
      refreshAccessToken: async () => 'fresh-jwt',
      onUnauthorized: () => {
        unauthorizedTriggered += 1
      },
      fetchImpl: async (_input, init) => {
        attempt += 1
        const auth = ((init?.headers ?? {}) as Record<string, string>).Authorization
        if (attempt === 1) {
          assert.equal(auth, 'Bearer expired-jwt')
          return jsonResponse(401, {
            error: { code: 'UNAUTHORIZED', message: 'Expired', details: null },
          })
        }
        assert.equal(auth, 'Bearer fresh-jwt')
        return jsonResponse(200, { projects: [], total: 0 })
      },
    })

    const api = createBriefReadyApi(client)
    const result = await api.listProjects()
    assert.equal(attempt, 2)
    assert.equal(unauthorizedTriggered, 0)
    assert.deepEqual(result, { projects: [], total: 0 })
  })

  it('parses structured ErrorResponse envelopes and triggers onUnauthorized when refresh fails', async () => {
    let unauthorizedCount = 0
    const client = createApiClient({
      baseUrl: 'http://127.0.0.1:8000',
      getAccessToken: async () => 'bad-jwt',
      refreshAccessToken: async () => null,
      onUnauthorized: () => {
        unauthorizedCount += 1
      },
      fetchImpl: async () =>
        jsonResponse(401, {
          error: {
            code: 'UNAUTHORIZED',
            message: 'Invalid or expired authentication token.',
            details: [{ reason: 'expired' }],
          },
        }),
    })

    const api = createBriefReadyApi(client)
    await assert.rejects(
      () => api.listProjects(),
      (err: unknown) => {
        assert.ok(err instanceof BriefReadyApiError)
        assert.equal(err.status, 401)
        assert.equal(err.code, 'UNAUTHORIZED')
        assert.equal(err.isUnauthorized, true)
        assert.deepEqual(err.details, [{ reason: 'expired' }])
        return true
      },
    )
    assert.equal(unauthorizedCount, 1)
  })

  it('does not trigger onUnauthorized when 401 occurs without an access token', async () => {
    let unauthorizedCount = 0
    const client = createApiClient({
      baseUrl: 'http://127.0.0.1:8000',
      getAccessToken: async () => null,
      onUnauthorized: () => {
        unauthorizedCount += 1
      },
      fetchImpl: async () =>
        jsonResponse(401, {
          error: {
            code: 'UNAUTHORIZED',
            message: 'Authorization or claim token required.',
            details: null,
          },
        }),
    })

    const api = createBriefReadyApi(client)
    await assert.rejects(() => api.listProjects(), BriefReadyApiError)
    assert.equal(unauthorizedCount, 0)
  })

  it('throws NETWORK_ERROR when fetch rejects', async () => {
    const client = createApiClient({
      baseUrl: 'http://127.0.0.1:8000',
      fetchImpl: async () => {
        throw new TypeError('Failed to fetch')
      },
    })

    const api = createBriefReadyApi(client)
    await assert.rejects(
      () => api.getHealth(),
      (err: unknown) => {
        assert.ok(err instanceof BriefReadyApiError)
        assert.equal(err.code, 'NETWORK_ERROR')
        assert.equal(err.status, 0)
        return true
      },
    )
  })
})
