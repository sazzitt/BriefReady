import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'
import {
  buildShareInviteUrl,
  consumeAndScrubShareTokenFromBrowserUrl,
  extractShareTokenFromHash,
  formatApprovalStatusMeta,
  formatClientReviewError,
  formatShareLinkStatusMeta,
  isPublicReviewPathname,
  resetInMemoryShareTokenForTests,
  validateReviewerSubmission,
  validateShareClarificationAnswer,
} from '../src/lib/client-review-helpers.ts'
import { BriefReadyApiError, createApiClient } from '../src/services/apiClient.ts'
import { createPublicClientReviewApi } from '../src/services/clientReviewApi.ts'
import { createBriefReadyApi } from '../src/services/projectsApi.ts'

function jsonResponse(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => {
  resetInMemoryShareTokenForTests()
  delete (globalThis as Record<string, unknown>).window
})

describe('Owner share-link & review API methods', () => {
  it('calls all five owner endpoints with Bearer/X-Claim-Token headers', async () => {
    const calls: Array<{ url: string; method: string; headers: Headers; body: string | null }> = []
    const fetchImpl: typeof fetch = async (input, init) => {
      const headers = new Headers(init?.headers)
      calls.push({
        url: String(input),
        method: init?.method ?? 'GET',
        headers,
        body: typeof init?.body === 'string' ? init.body : null,
      })

      const url = String(input)
      if (url.endsWith('/share-links') && init?.method === 'POST') {
        return jsonResponse(201, {
          share_link: {
            id: 'link-1',
            project_id: 'proj-1',
            label: 'Client Lead',
            allow_clarifications: true,
            is_active: true,
            status: 'ACTIVE',
            expires_at: '2026-12-26T00:00:00Z',
            revoked_at: null,
            created_at: '2026-12-12T00:00:00Z',
            updated_at: '2026-12-12T00:00:00Z',
          },
          share_token: 'raw-once-token-value',
          approval_status: 'PENDING_REVIEW',
        })
      }
      if (url.endsWith('/share-links') && init?.method === 'GET') {
        return jsonResponse(200, { items: [], total: 0 })
      }
      if (url.endsWith('/share-links/link-1') && init?.method === 'GET') {
        return jsonResponse(200, {
          id: 'link-1',
          project_id: 'proj-1',
          label: 'Client Lead',
          allow_clarifications: true,
          is_active: true,
          status: 'ACTIVE',
          expires_at: '2026-12-26T00:00:00Z',
          revoked_at: null,
          created_at: '2026-12-12T00:00:00Z',
          updated_at: '2026-12-12T00:00:00Z',
        })
      }
      if (url.endsWith('/share-links/link-1/revoke')) {
        return jsonResponse(200, {
          id: 'link-1',
          project_id: 'proj-1',
          label: 'Client Lead',
          allow_clarifications: true,
          is_active: false,
          status: 'REVOKED',
          expires_at: '2026-12-26T00:00:00Z',
          revoked_at: '2026-12-12T10:00:00Z',
          created_at: '2026-12-12T00:00:00Z',
          updated_at: '2026-12-12T10:00:00Z',
        })
      }
      return jsonResponse(200, {
        approval_status: 'PENDING_REVIEW',
        items: [],
        total: 0,
        limit: 20,
        offset: 0,
        has_more: false,
      })
    }

    const ownerClient = createApiClient({
      baseUrl: 'https://api.example.test',
      fetchImpl,
      getAccessToken: async () => 'owner-jwt',
      getClaimToken: () => 'anon-claim-token',
    })
    const api = createBriefReadyApi(ownerClient)

    const created = await api.createShareLink('proj-1', {
      label: 'Client Lead',
      allow_clarifications: true,
      expires_in_days: 14,
    })
    assert.equal(created.share_token, 'raw-once-token-value')
    assert.equal(created.approval_status, 'PENDING_REVIEW')

    await api.listShareLinks('proj-1')
    const single = await api.getShareLink('proj-1', 'link-1')
    assert.equal(single.status, 'ACTIVE')

    const revoked = await api.revokeShareLink('proj-1', 'link-1')
    assert.equal(revoked.status, 'REVOKED')

    const reviews = await api.listProjectReviews('proj-1', { limit: 10, offset: 5 })
    assert.equal(reviews.total, 0)

    assert.equal(calls.length, 5)
    for (const call of calls) {
      assert.equal(call.headers.get('Authorization'), 'Bearer owner-jwt')
      assert.equal(call.headers.get('X-Claim-Token'), 'anon-claim-token')
    }
    assert.equal(
      calls[4].url,
      'https://api.example.test/api/v1/projects/proj-1/reviews?limit=10&offset=5',
    )
  })
})

describe('Public client review API isolation', () => {
  it('sends X-Share-Token strictly in headers without Authorization, X-Claim-Token, or URL tokens', async () => {
    const calls: Array<{ url: string; method: string; headers: Headers }> = []
    const secretShareToken = 'share-secret-token-xyz-123456789'

    const fetchImpl: typeof fetch = async (input, init) => {
      const headers = new Headers(init?.headers)
      calls.push({
        url: String(input),
        method: init?.method ?? 'GET',
        headers,
      })

      const url = String(input)
      if (url.endsWith('/api/v1/shared-review')) {
        return jsonResponse(200, {
          project_title: 'Acme Redesign',
          approval_status: 'PENDING_REVIEW',
          allow_clarifications: true,
          expires_at: '2026-12-26T00:00:00Z',
          brief: null,
          clarifications: [],
          reviews: [],
        })
      }
      if (url.endsWith('/api/v1/shared-review/brief')) {
        return jsonResponse(200, {
          id: 'b-1',
          version: 1,
          source_type: 'AI_GENERATED',
          title: 'Acme Brief',
          summary: 'Summary',
          objectives: [],
          scope_in: [],
          scope_out: [],
          target_users: [],
          constraints: [],
          assumptions: [],
          revision_note: null,
          restored_from_version: null,
          created_at: '2026-12-12T00:00:00Z',
          updated_at: '2026-12-12T00:00:00Z',
        })
      }
      if (url.endsWith('/api/v1/shared-review/clarifications')) {
        return jsonResponse(200, { allow_clarifications: true, items: [] })
      }
      if (url.endsWith('/api/v1/shared-review/clarifications/clr-1')) {
        return jsonResponse(200, {
          id: 'clr-1',
          question_code: 'Q-01',
          question: 'Target release month?',
          priority: 'HIGH',
          reason: 'Timeline planning',
          answered: true,
          answer: 'March 2027',
          answered_at: '2026-12-12T01:00:00Z',
          display_order: 0,
        })
      }
      if (url.endsWith('/api/v1/shared-review/approve')) {
        return jsonResponse(200, {
          approval_status: 'APPROVED',
          review: {
            id: 'rev-1',
            project_brief_id: 'b-1',
            brief_version: 2,
            decision: 'APPROVED',
            reviewer_name: 'Claire',
            feedback: 'Looks great',
            created_at: '2026-12-12T02:00:00Z',
          },
        })
      }
      return jsonResponse(200, {
        approval_status: 'CHANGES_REQUESTED',
        review: {
          id: 'rev-2',
          project_brief_id: 'b-1',
          brief_version: 2,
          decision: 'CHANGES_REQUESTED',
          reviewer_name: 'Claire',
          feedback: 'Need SSO milestone',
          created_at: '2026-12-12T02:05:00Z',
        },
      })
    }

    const publicApi = createPublicClientReviewApi({
      baseUrl: 'https://api.example.test',
      fetchImpl,
    })

    const ws = await publicApi.getSharedWorkspace(secretShareToken)
    assert.equal(ws.project_title, 'Acme Redesign')

    const brief = await publicApi.getSharedBrief(secretShareToken)
    assert.equal(brief.title, 'Acme Brief')

    const clarifications = await publicApi.listSharedClarifications(secretShareToken)
    assert.equal(clarifications.allow_clarifications, true)

    const updatedClr = await publicApi.answerSharedClarification(secretShareToken, 'clr-1', {
      answered: true,
      answer: 'March 2027',
    })
    assert.equal(updatedClr.answer, 'March 2027')

    const approved = await publicApi.approveSharedBrief(secretShareToken, {
      reviewer_name: 'Claire',
      reviewer_email: 'claire@acme.test',
      feedback: 'Looks great',
    })
    assert.equal(approved.approval_status, 'APPROVED')

    const changes = await publicApi.requestChangesOnSharedBrief(secretShareToken, {
      reviewer_name: 'Claire',
      reviewer_email: 'claire@acme.test',
      feedback: 'Need SSO milestone',
    })
    assert.equal(changes.approval_status, 'CHANGES_REQUESTED')

    assert.equal(calls.length, 6)
    for (const call of calls) {
      assert.equal(call.headers.get('X-Share-Token'), secretShareToken)
      assert.equal(call.headers.get('Authorization'), null)
      assert.equal(call.headers.get('X-Claim-Token'), null)
      assert.equal(call.url.includes(secretShareToken), false)
    }

    await assert.rejects(
      () => publicApi.getSharedWorkspace('   '),
      (err: unknown) => err instanceof BriefReadyApiError && err.status === 401,
    )

    // Aborted signal rethrows AbortError cleanly instead of triggering false NETWORK_ERROR UI
    const controller = new AbortController()
    const abortingPublicApi = createPublicClientReviewApi({
      baseUrl: 'https://api.example.test',
      fetchImpl: async () => {
        controller.abort()
        throw new DOMException('Aborted', 'AbortError')
      },
    })
    await assert.rejects(
      () => abortingPublicApi.getSharedWorkspace(secretShareToken, controller.signal),
      (err: unknown) => err instanceof Error && err.name === 'AbortError',
    )
  })
})

describe('URL fragment extraction, scrubbing, and zero-storage contract', () => {
  it('extracts hash token cleanly, scrubs browser history, and avoids Web Storage/cookies', () => {
    assert.equal(extractShareTokenFromHash('#abc123token'), 'abc123token')
    assert.equal(extractShareTokenFromHash('#token=abc123token'), 'abc123token')
    assert.equal(extractShareTokenFromHash('#   '), null)
    assert.equal(extractShareTokenFromHash(`#${'x'.repeat(513)}`), null)

    assert.equal(isPublicReviewPathname('/review'), true)
    assert.equal(isPublicReviewPathname('/review/'), true)
    assert.equal(isPublicReviewPathname('/projects'), false)

    assert.equal(
      buildShareInviteUrl('https://briefready.app/', 'tok-999'),
      'https://briefready.app/review#tok-999',
    )

    const replacedUrls: string[] = []
    let storageTouched = false
    const throwingStorage = {
      getItem() {
        storageTouched = true
        throw new Error('localStorage must not be read')
      },
      setItem() {
        storageTouched = true
        throw new Error('localStorage must not be written')
      },
      removeItem() {
        storageTouched = true
      },
    }

    ;(globalThis as Record<string, unknown>).window = {
      location: {
        pathname: '/review',
        search: '',
        hash: '#secret-frag-token-42',
      },
      history: {
        replaceState: (_data: unknown, _title: string, url: string) => {
          replacedUrls.push(url)
        },
      },
      localStorage: throwingStorage,
      sessionStorage: throwingStorage,
    }

    const firstConsume = consumeAndScrubShareTokenFromBrowserUrl()
    assert.equal(firstConsume, 'secret-frag-token-42')
    assert.deepEqual(replacedUrls, ['/review'])
    assert.equal(storageTouched, false)

    // StrictMode second pass sees cached heap value even after hash was scrubbed
    ;(globalThis as { window: { location: { hash: string } } }).window.location.hash = ''
    assert.equal(consumeAndScrubShareTokenFromBrowserUrl(), 'secret-frag-token-42')

    // Simulated full reload resets volatile heap memory
    resetInMemoryShareTokenForTests()
    assert.equal(consumeAndScrubShareTokenFromBrowserUrl(), null)
  })
})

describe('Reviewer validation & API error formatting', () => {
  it('validates reviewer names, optional emails, and required change-request feedback', () => {
    const missingName = validateReviewerSubmission({
      decision: 'APPROVED',
      reviewerName: '   ',
      reviewerEmail: '',
      feedback: '',
    })
    assert.equal(missingName.valid, false)

    const badEmail = validateReviewerSubmission({
      decision: 'APPROVED',
      reviewerName: 'Claire',
      reviewerEmail: 'invalid-email',
      feedback: '',
    })
    assert.equal(badEmail.valid, false)

    const changesWithoutFeedback = validateReviewerSubmission({
      decision: 'CHANGES_REQUESTED',
      reviewerName: 'Claire',
      reviewerEmail: 'claire@acme.test',
      feedback: '   ',
    })
    assert.equal(changesWithoutFeedback.valid, false)

    const validApprove = validateReviewerSubmission({
      decision: 'APPROVED',
      reviewerName: '  Claire Morgan ',
      reviewerEmail: '  ',
      feedback: '  ',
    })
    assert.equal(validApprove.valid, true)
    if (validApprove.valid) {
      assert.deepEqual(validApprove.normalized, {
        reviewer_name: 'Claire Morgan',
        reviewer_email: null,
        feedback: null,
      })
    }

    assert.ok(validateShareClarificationAnswer('   ') !== null)
    assert.equal(validateShareClarificationAnswer('Q2 launch confirmed'), null)

    assert.equal(formatApprovalStatusMeta('APPROVED').label, 'Approved')
    assert.equal(formatShareLinkStatusMeta('REVOKED').label, 'Revoked')
  })

  it('formats 401, 403, 404, 422, 429, and network errors cleanly without raw tokens', () => {
    const rawToken = 'never-leak-token-abc'
    for (const [status, code, msg] of [
      [401, 'UNAUTHORIZED', 'Missing token'],
      [403, 'FORBIDDEN', 'Clarification replies disabled'],
      [404, 'NOT_FOUND', 'Link expired'],
      [422, 'VALIDATION_ERROR', 'Email invalid'],
      [429, 'RATE_LIMIT_EXCEEDED', 'Rate limited'],
      [0, 'NETWORK_ERROR', 'Network request failed'],
    ] as const) {
      const formatted = formatClientReviewError(
        new BriefReadyApiError({ status, code, message: msg }),
        'public',
      )
      assert.ok(formatted.length > 10)
      assert.equal(formatted.includes(rawToken), false)
    }
  })
})
