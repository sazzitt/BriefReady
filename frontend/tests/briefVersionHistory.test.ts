import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  BRIEF_SECTION_LABELS,
  BRIEF_SECTION_ORDER,
  BRIEF_SOURCE_LABELS,
  formatBriefSourceLabel,
  formatBriefVersionError,
  formatVersionTimestamp,
  getRestoreOutcomeMessage,
  getSnapshotRecordBadges,
  getSnapshotRecordLabel,
  mapVersionDetailToPersistedBrief,
  matchesCurrentBriefContent,
  pickDefaultCompareVersions,
} from '../src/lib/brief-version-helpers.ts'
import { BriefReadyApiError, createApiClient } from '../src/services/apiClient.ts'
import { createBriefReadyApi } from '../src/services/projectsApi.ts'
import type {
  BriefVersionComparison,
  BriefVersionDetail,
  BriefVersionSummary,
} from '../src/types/briefready.ts'

function jsonResponse(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const SAMPLE_BRIEF = {
  title: 'BriefReady Portal Redesign',
  summary: 'Client intake portal with automated requirement synthesis.',
  objectives: ['Automate client intake', 'Reduce scoping cycles'],
  scope_in: ['Client brief workspace', 'Version history'],
  scope_out: ['Billing engine'],
  target_users: ['Delivery Lead', 'Product Strategist'],
  constraints: ['WCAG AA contrast'],
  assumptions: ['REST API available'],
}

const SAMPLE_SUMMARY: BriefVersionSummary = {
  id: 'snap-2',
  project_id: 'proj-1',
  project_brief_id: 'brief-row-2',
  version: 2,
  is_current: true,
  change_source: 'USER_EDITED',
  change_reason: 'Clarified security scope',
  restored_from_version: null,
  content_hash: 'hash-v2',
  title: SAMPLE_BRIEF.title,
  analysis_run_id: 'run-1',
  created_at: '2026-12-12T10:15:00Z',
}

const SAMPLE_DETAIL: BriefVersionDetail = {
  ...SAMPLE_SUMMARY,
  brief: SAMPLE_BRIEF,
  requirements_snapshot: [
    { id: 'req-1', text: 'Support audit log retention', classification: 'CONFIRMED', priority: 'HIGH' },
  ],
  clarifications_snapshot: [
    { id: 'clar-1', question: 'Confirm launch date?', answered: true, answer: 'Q2 2027' },
  ],
  deliverables_snapshot: [
    { id: 'del-1', title: 'Technical Architecture Spec', completed: true },
  ],
}

describe('Brief Version History API client methods', () => {
  it('calls list, current, detail, compare, restore, and edit endpoints with auth/claim headers', async () => {
    const calls: Array<{ url: string; method: string; body: unknown; headers: Record<string, string> }> = []
    const client = createApiClient({
      baseUrl: 'http://127.0.0.1:8000',
      getAccessToken: async () => 'jwt-token',
      getClaimToken: () => 'anon-claim-token',
      fetchImpl: async (input, init) => {
        calls.push({
          url: String(input),
          method: init?.method ?? 'GET',
          body: init?.body ? JSON.parse(String(init.body)) : undefined,
          headers: (init?.headers ?? {}) as Record<string, string>,
        })
        return jsonResponse(200, SAMPLE_DETAIL)
      },
    })

    const api = createBriefReadyApi(client)

    await api.listBriefVersions('proj-1', { limit: 20, offset: 40 })
    await api.getCurrentBriefVersion('proj-1')
    await api.getBriefVersion('proj-1', 1)
    await api.compareBriefVersions('proj-1', 1, 2)
    await api.restoreBriefVersion('proj-1', 1, { revision_note: 'Rollback before sprint scope cut' })
    await api.saveEditedBrief('proj-1', { brief: SAMPLE_BRIEF, revision_note: 'Tightened summary' })

    assert.deepEqual(
      calls.map((c) => `${c.method} ${c.url.replace('http://127.0.0.1:8000', '')}`),
      [
        'GET /api/v1/projects/proj-1/brief/versions?limit=20&offset=40',
        'GET /api/v1/projects/proj-1/brief/current',
        'GET /api/v1/projects/proj-1/brief/versions/1',
        'GET /api/v1/projects/proj-1/brief/compare?from_version=1&to_version=2',
        'POST /api/v1/projects/proj-1/brief/versions/1/restore',
        'PUT /api/v1/projects/proj-1/brief',
      ],
    )
    assert.deepEqual(calls[4]?.body, { revision_note: 'Rollback before sprint scope cut' })
    assert.deepEqual(calls[5]?.body, { brief: SAMPLE_BRIEF, revision_note: 'Tightened summary' })
    for (const call of calls) {
      assert.equal(call.headers.Authorization, 'Bearer jwt-token')
      assert.equal(call.headers['X-Claim-Token'], 'anon-claim-token')
    }
  })

  it('surfaces 401, 404, 422, and network failures via formatBriefVersionError', async () => {
    const err401 = new BriefReadyApiError({
      status: 401,
      code: 'UNAUTHORIZED',
      message: 'Expired',
    })
    assert.match(formatBriefVersionError(err401, 'Fallback'), /session expired|permission/i)

    const err404 = new BriefReadyApiError({
      status: 404,
      code: 'NOT_FOUND',
      message: 'Brief version 99 was not found.',
    })
    assert.equal(formatBriefVersionError(err404, 'Fallback'), 'Brief version 99 was not found.')

    const err422 = new BriefReadyApiError({
      status: 422,
      code: 'VALIDATION_ERROR',
      message: 'from_version must be >= 1',
    })
    assert.equal(formatBriefVersionError(err422, 'Fallback'), 'from_version must be >= 1')

    const errNetwork = new BriefReadyApiError({
      status: 0,
      code: 'NETWORK_ERROR',
      message: 'Network failed',
    })
    assert.match(formatBriefVersionError(errNetwork, 'Fallback'), /network error/i)
  })
})

describe('Brief version history domain helpers', () => {
  it('formats all four change sources cleanly', () => {
    assert.deepEqual(BRIEF_SOURCE_LABELS, {
      AI_GENERATED: 'AI Generated',
      USER_EDITED: 'User Edited',
      CLARIFICATION_SYNC: 'Clarification Sync',
      RESTORED: 'Restored',
    })
    assert.equal(formatBriefSourceLabel('AI_GENERATED'), 'AI Generated')
    assert.equal(formatBriefSourceLabel('USER_EDITED'), 'User Edited')
    assert.equal(formatBriefSourceLabel('CLARIFICATION_SYNC'), 'Clarification Sync')
    assert.equal(formatBriefSourceLabel('RESTORED'), 'Restored')
    assert.equal(BRIEF_SECTION_ORDER.length, 6)
    assert.equal(BRIEF_SECTION_LABELS.scope_in, 'In Scope')
  })

  it('maps BriefVersionDetail accurately to PersistedBrief workspace model', () => {
    const restoredDetail: BriefVersionDetail = {
      ...SAMPLE_DETAIL,
      id: 'snap-3',
      project_brief_id: 'brief-row-3',
      version: 3,
      change_source: 'RESTORED',
      change_reason: 'Restored from brief version 1.',
      restored_from_version: 1,
    }
    const mapped = mapVersionDetailToPersistedBrief(restoredDetail)
    assert.equal(mapped.id, 'brief-row-3')
    assert.equal(mapped.version, 3)
    assert.equal(mapped.source_type, 'RESTORED')
    assert.equal(mapped.revision_note, 'Restored from brief version 1.')
    assert.equal(mapped.restored_from_version, 1)
    assert.deepEqual(mapped.brief, SAMPLE_BRIEF)
  })

  it('picks comparison defaults, detects duplicate target hashes, and formats restore outcomes', () => {
    const versionsNewestFirst: BriefVersionSummary[] = [
      { ...SAMPLE_SUMMARY, id: 's3', version: 3, is_current: true, content_hash: 'hash-a' },
      { ...SAMPLE_SUMMARY, id: 's2', version: 2, is_current: false, content_hash: 'hash-b' },
      { ...SAMPLE_SUMMARY, id: 's1', version: 1, is_current: false, content_hash: 'hash-a' },
    ]

    assert.deepEqual(pickDefaultCompareVersions(versionsNewestFirst), {
      fromVersion: 2,
      toVersion: 3,
    })
    assert.equal(pickDefaultCompareVersions([versionsNewestFirst[0]]), null)

    assert.equal(matchesCurrentBriefContent(versionsNewestFirst[0], versionsNewestFirst, 3), true)
    assert.equal(matchesCurrentBriefContent(versionsNewestFirst[1], versionsNewestFirst, 3), false)
    assert.equal(matchesCurrentBriefContent(versionsNewestFirst[2], versionsNewestFirst, 3), true)

    assert.deepEqual(
      getRestoreOutcomeMessage({ version: 3, restored_from_version: null }, 3),
      {
        createdNewVersion: false,
        message: 'Target already matches current brief v3. No duplicate version was created.',
      },
    )
    assert.deepEqual(
      getRestoreOutcomeMessage({ version: 4, restored_from_version: 2 }, 3),
      {
        createdNewVersion: true,
        message: 'Restored brief from v2 as new version v4.',
      },
    )
  })

  it('formats timestamps and extracts snapshot labels and badges safely', () => {
    assert.ok(formatVersionTimestamp('2026-12-12T10:15:00Z').includes('2026'))
    assert.equal(formatVersionTimestamp('not-a-date'), 'not-a-date')

    assert.equal(
      getSnapshotRecordLabel({ title: 'API Contract', completed: false }, 'Fallback'),
      'API Contract',
    )
    assert.equal(
      getSnapshotRecordLabel({ question: 'Need SSO?' }, 'Fallback'),
      'Need SSO?',
    )
    assert.equal(getSnapshotRecordLabel({}, 'Requirement #1'), 'Requirement #1')

    assert.deepEqual(
      getSnapshotRecordBadges({
        classification: 'CONFIRMED',
        priority: 'HIGH',
        completed: true,
        answered: false,
      }),
      ['CONFIRMED', 'HIGH', 'Completed', 'Open'],
    )
  })

  it('accepts full BriefVersionComparison payload contracts cleanly', () => {
    const comparison: BriefVersionComparison = {
      project_id: 'proj-1',
      from_version: { ...SAMPLE_SUMMARY, version: 1, is_current: false, change_source: 'AI_GENERATED' },
      to_version: SAMPLE_SUMMARY,
      has_changes: true,
      changed_sections: ['title', 'objectives', 'requirements_diff'],
      summary_counts: { added_count: 2, removed_count: 1, modified_count: 2 },
      scalar_changes: {
        title: { changed: true, before: 'Old Title', after: 'BriefReady Portal Redesign' },
        summary: { changed: false, before: SAMPLE_BRIEF.summary, after: SAMPLE_BRIEF.summary },
      },
      section_changes: {
        objectives: {
          added: ['Reduce onboarding drop-off'],
          removed: ['Legacy export'],
          modified: [{ before: 'Automate intake', after: 'Automate client intake' }],
          unchanged_count: 1,
        },
        scope_in: { added: [], removed: [], modified: [], unchanged_count: 2 },
        scope_out: { added: [], removed: [], modified: [], unchanged_count: 1 },
        target_users: { added: [], removed: [], modified: [], unchanged_count: 2 },
        constraints: { added: [], removed: [], modified: [], unchanged_count: 1 },
        assumptions: { added: [], removed: [], modified: [], unchanged_count: 1 },
      },
      requirements_diff: {
        added: [{ id: 'req-2', text: 'SSO authentication', classification: 'CONFIRMED' }],
        removed: [],
        modified: [
          {
            key: 'req-1',
            changed_fields: ['priority'],
            before: { id: 'req-1', text: 'Audit logs', priority: 'MEDIUM' },
            after: { id: 'req-1', text: 'Audit logs', priority: 'HIGH' },
          },
        ],
        unchanged_count: 0,
      },
      clarifications_diff: { added: [], removed: [], modified: [], unchanged_count: 1 },
      deliverables_diff: { added: [], removed: [], modified: [], unchanged_count: 1 },
    }

    assert.equal(comparison.has_changes, true)
    assert.equal(comparison.summary_counts.added_count, 2)
    assert.equal(comparison.scalar_changes.title.changed, true)
    assert.equal(comparison.requirements_diff.modified[0]?.changed_fields[0], 'priority')
  })
})
