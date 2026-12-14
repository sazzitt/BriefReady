import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'
import {
  buildShareInviteUrl,
  consumeAndScrubShareTokenFromBrowserUrl,
  extractShareTokenFromHash,
  formatApprovalStatusMeta,
  formatClientClarificationStatusMeta,
  formatClientReviewError,
  formatShareLinkStatusMeta,
  isPublicReviewPathname,
  resetInMemoryShareTokenForTests,
  resolveOwnerReviewLoadResults,
  validateClarificationRequestSubmission,
  validateCommentSubmission,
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

  it('calls owner comment thread and clarification request endpoints with auth/claim headers', async () => {
    const calls: Array<{ url: string; method: string; headers: Headers; body: string | null }> = []
    const fetchImpl: typeof fetch = async (input, init) => {
      calls.push({
        url: String(input),
        method: init?.method ?? 'GET',
        headers: new Headers(init?.headers),
        body: typeof init?.body === 'string' ? init.body : null,
      })
      const url = String(input)
      if (url.includes('/comments/mark-read')) {
        return jsonResponse(200, { marked_count: 2, unread_client_count: 0 })
      }
      if (url.includes('/comments') && init?.method === 'POST') {
        return jsonResponse(201, {
          id: 'cmt-2',
          project_id: 'proj-1',
          share_link_id: 'link-1',
          share_link_label: 'Client Lead',
          parent_comment_id: 'cmt-1',
          author_role: 'OWNER',
          author_name: 'Alice',
          body: 'Updated milestone dates in v2.',
          owner_read_at: '2026-12-13T12:00:00Z',
          created_at: '2026-12-13T12:00:00Z',
        })
      }
      if (url.includes('/comments')) {
        return jsonResponse(200, {
          items: [
            {
              id: 'cmt-1',
              project_id: 'proj-1',
              share_link_id: 'link-1',
              share_link_label: 'Client Lead',
              parent_comment_id: null,
              author_role: 'CLIENT',
              author_name: 'Claire',
              body: 'Can we move SSO to Phase 1?',
              owner_read_at: null,
              created_at: '2026-12-13T11:55:00Z',
            },
          ],
          total: 1,
          unread_client_count: 1,
        })
      }
      if (url.includes('/clarification-requests/') && init?.method === 'PATCH') {
        return jsonResponse(200, {
          id: 'creq-1',
          project_id: 'proj-1',
          share_link_id: 'link-1',
          share_link_label: 'Client Lead',
          requester_name: 'Claire',
          question: 'Does mobile include offline caching?',
          context_note: 'Scope & Objectives',
          status: 'ANSWERED',
          owner_response: 'Yes, read-only offline caching is in v1.',
          responded_at: '2026-12-13T12:05:00Z',
          resolved_at: null,
          created_at: '2026-12-13T11:50:00Z',
          updated_at: '2026-12-13T12:05:00Z',
        })
      }
      return jsonResponse(200, {
        items: [],
        total: 0,
        open_count: 0,
        answered_count: 0,
        resolved_count: 0,
      })
    }

    const ownerClient = createApiClient({
      baseUrl: 'https://api.example.test',
      fetchImpl,
      getAccessToken: async () => 'owner-jwt',
      getClaimToken: () => 'anon-claim-token',
    })
    const api = createBriefReadyApi(ownerClient)

    const comments = await api.listProjectComments('proj-1', 'link-1')
    assert.equal(comments.unread_client_count, 1)

    const reply = await api.createProjectComment('proj-1', {
      share_link_id: 'link-1',
      parent_comment_id: 'cmt-1',
      body: 'Updated milestone dates in v2.',
    })
    assert.equal(reply.author_role, 'OWNER')

    const readResp = await api.markProjectCommentsRead('proj-1', { share_link_id: 'link-1' })
    assert.equal(readResp.marked_count, 2)

    const reqList = await api.listProjectClarificationRequests('proj-1', 'OPEN')
    assert.equal(reqList.total, 0)

    const updatedReq = await api.updateProjectClarificationRequest('proj-1', 'creq-1', {
      status: 'ANSWERED',
      owner_response: 'Yes, read-only offline caching is in v1.',
    })
    assert.equal(updatedReq.status, 'ANSWERED')

    assert.equal(calls.length, 5)
    for (const call of calls) {
      assert.equal(call.headers.get('Authorization'), 'Bearer owner-jwt')
      assert.equal(call.headers.get('X-Claim-Token'), 'anon-claim-token')
    }
    assert.equal(
      calls[0].url,
      'https://api.example.test/api/v1/projects/proj-1/comments?share_link_id=link-1',
    )
    assert.equal(
      calls[3].url,
      'https://api.example.test/api/v1/projects/proj-1/clarification-requests?status=OPEN',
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

  it('calls public comment and clarification request endpoints with strict X-Share-Token isolation', async () => {
    const calls: Array<{ url: string; method: string; headers: Headers }> = []
    const secretShareToken = 'share-secret-token-collab-12345'

    const fetchImpl: typeof fetch = async (input, init) => {
      calls.push({
        url: String(input),
        method: init?.method ?? 'GET',
        headers: new Headers(init?.headers),
      })
      const url = String(input)
      if (url.endsWith('/api/v1/shared-review/comments') && init?.method === 'POST') {
        return jsonResponse(201, {
          id: 'cmt-1',
          parent_comment_id: null,
          author_role: 'CLIENT',
          author_name: 'Claire',
          body: 'Please confirm launch window.',
          created_at: '2026-12-13T12:00:00Z',
        })
      }
      if (url.endsWith('/api/v1/shared-review/comments')) {
        return jsonResponse(200, { items: [], total: 0 })
      }
      if (
        url.endsWith('/api/v1/shared-review/clarification-requests') &&
        init?.method === 'POST'
      ) {
        return jsonResponse(201, {
          id: 'creq-1',
          requester_name: 'Claire',
          question: 'Which SSO provider is supported?',
          context_note: 'Scope In',
          status: 'OPEN',
          owner_response: null,
          responded_at: null,
          resolved_at: null,
          created_at: '2026-12-13T12:00:00Z',
          updated_at: '2026-12-13T12:00:00Z',
        })
      }
      return jsonResponse(200, { allow_clarifications: true, items: [] })
    }

    const publicApi = createPublicClientReviewApi({
      baseUrl: 'https://api.example.test',
      fetchImpl,
    })

    const commentList = await publicApi.listSharedComments(secretShareToken)
    assert.equal(commentList.total, 0)

    const createdComment = await publicApi.createSharedComment(secretShareToken, {
      author_name: 'Claire',
      body: 'Please confirm launch window.',
      parent_comment_id: null,
    })
    assert.equal(createdComment.author_role, 'CLIENT')

    const reqList = await publicApi.listSharedClarificationRequests(secretShareToken)
    assert.equal(reqList.allow_clarifications, true)

    const createdReq = await publicApi.createSharedClarificationRequest(secretShareToken, {
      requester_name: 'Claire',
      question: 'Which SSO provider is supported?',
      context_note: 'Scope In',
    })
    assert.equal(createdReq.status, 'OPEN')

    assert.equal(calls.length, 4)
    for (const call of calls) {
      assert.equal(call.headers.get('X-Share-Token'), secretShareToken)
      assert.equal(call.headers.get('Authorization'), null)
      assert.equal(call.headers.get('X-Claim-Token'), null)
      assert.equal(call.url.includes(secretShareToken), false)
    }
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
    assert.equal(formatClientClarificationStatusMeta('OPEN').label, 'Open')
    assert.equal(formatClientClarificationStatusMeta('ANSWERED').label, 'Answered')
    assert.equal(formatClientClarificationStatusMeta('RESOLVED').label, 'Resolved')

    const invalidComment = validateCommentSubmission({
      authorName: 'Claire',
      body: '   ',
      requireAuthorName: true,
    })
    assert.equal(invalidComment.valid, false)

    const oversizedComment = validateCommentSubmission({
      authorName: 'Claire',
      body: 'a'.repeat(4001),
      requireAuthorName: true,
    })
    assert.equal(oversizedComment.valid, false)

    const validComment = validateCommentSubmission({
      authorName: '  Claire Morgan ',
      body: ' Looks good! ',
      requireAuthorName: true,
    })
    assert.equal(validComment.valid, true)

    const invalidReq = validateClarificationRequestSubmission({
      requesterName: 'Claire',
      question: '   ',
      contextNote: '',
    })
    assert.equal(invalidReq.valid, false)

    const validReq = validateClarificationRequestSubmission({
      requesterName: ' Claire ',
      question: ' Need API SLA limits? ',
      contextNote: ' Performance ',
    })
    assert.equal(validReq.valid, true)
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

  it('preserves share links and reviews when comments/clarification-requests fail with 503', () => {
    const resolved = resolveOwnerReviewLoadResults(
      {
        status: 'fulfilled',
        value: {
          items: [
            {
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
          ],
          total: 1,
        },
      },
      {
        status: 'fulfilled',
        value: {
          approval_status: 'PENDING_REVIEW',
          items: [],
          total: 0,
          limit: 20,
          offset: 0,
          has_more: false,
        },
      },
      {
        status: 'rejected',
        reason: new BriefReadyApiError({
          status: 503,
          code: 'SERVICE_UNAVAILABLE',
          message: 'Client comment threads require database migration.',
        }),
      },
      {
        status: 'fulfilled',
        value: { items: [], total: 0, open_count: 0, answered_count: 0, resolved_count: 0 },
      },
    )

    assert.equal(resolved.shareLinks.length, 1)
    assert.equal(resolved.approvalStatus, 'PENDING_REVIEW')
    assert.deepEqual(resolved.comments, [])
    assert.equal(
      resolved.partialErrorMessage,
      'Client comment threads require database migration.',
    )
  })
})
