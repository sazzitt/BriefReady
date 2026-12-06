import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  applyUpdatedBrief,
  applyUpdatedClarification,
  applyUpdatedDeliverable,
  computeWorkspaceMetrics,
  formatBriefAsMarkdown,
  splitLinesToList,
  upsertProjectSummary,
} from '../src/lib/workspace-helpers.ts'
import type { ProjectWorkspace } from '../src/types/briefready.ts'

function createSampleWorkspace(): ProjectWorkspace {
  return {
    project: {
      id: 'proj-1',
      title: 'Client Portal',
      original_text: 'Need login and deliverables tracking.',
      project_context: null,
      status: 'IN_CLARIFICATION',
      is_anonymous: true,
      claim_expires_at: '2026-12-12T00:00:00Z',
      created_at: '2026-12-05T00:00:00Z',
      updated_at: '2026-12-05T00:00:00Z',
    },
    current_analysis_run: {
      id: 'run-1',
      version: 1,
      model_name: 'openai/gpt-oss-120b',
      is_current: true,
      created_at: '2026-12-05T00:00:00Z',
      updated_at: '2026-12-05T00:00:00Z',
      analysis: {
        original_request: 'Need login and deliverables tracking.',
        requirements: [
          {
            id: 'REQ-001',
            title: 'Login',
            description: 'Email/password auth',
            status: 'CONFIRMED',
            source_text: 'Need login',
            clarification_needed: false,
          },
        ],
        total_requirements: 1,
        confirmed_count: 1,
        unclear_count: 0,
        missing_count: 0,
      },
    },
    clarifications: [
      {
        db_id: 'clr-db-1',
        id: 'CLR-001',
        question: 'Target launch window?',
        priority: 'HIGH',
        reason: 'Milestone planning',
        related_requirement_ids: ['REQ-002'],
        answered: false,
        answer: null,
        answered_at: null,
      },
    ],
    current_brief: {
      id: 'brief-1',
      version: 1,
      is_current: true,
      source_type: 'AI_GENERATED',
      analysis_run_id: 'run-1',
      created_at: '2026-12-05T00:00:00Z',
      updated_at: '2026-12-05T00:00:00Z',
      brief: {
        title: 'Client Portal',
        summary: 'Portal MVP',
        objectives: ['Track deliverables'],
        scope_in: ['Login'],
        scope_out: [],
        target_users: ['Clients'],
        constraints: [],
        assumptions: [],
      },
    },
    deliverables: [
      {
        db_id: 'del-db-1',
        id: 'DEL-001',
        title: 'Auth Setup',
        description: 'Build login',
        category: 'Backend',
        completed: false,
        completed_at: null,
        related_requirement_ids: ['REQ-001'],
      },
    ],
  }
}

describe('workspace helpers', () => {
  it('computes workspace metrics accurately', () => {
    assert.deepEqual(computeWorkspaceMetrics(null), {
      requirementsCount: 0,
      openClarificationsCount: 0,
      totalClarificationsCount: 0,
      completedDeliverablesCount: 0,
      totalDeliverablesCount: 0,
    })

    const workspace = createSampleWorkspace()
    assert.deepEqual(computeWorkspaceMetrics(workspace), {
      requirementsCount: 1,
      openClarificationsCount: 1,
      totalClarificationsCount: 1,
      completedDeliverablesCount: 0,
      totalDeliverablesCount: 1,
    })
  })

  it('updates clarifications, briefs, deliverables, and project summaries immutably', () => {
    const ws1 = createSampleWorkspace()
    const ws2 = applyUpdatedClarification(ws1, {
      ...ws1.clarifications[0],
      answered: true,
      answer: 'Q1 2027',
      answered_at: '2026-12-05T01:00:00Z',
    })
    assert.equal(computeWorkspaceMetrics(ws2).openClarificationsCount, 0)

    const ws3 = applyUpdatedDeliverable(ws2, {
      ...ws2.deliverables[0],
      completed: true,
      completed_at: '2026-12-05T01:05:00Z',
    })
    assert.equal(computeWorkspaceMetrics(ws3).completedDeliverablesCount, 1)

    const ws4 = applyUpdatedBrief(ws3, {
      ...ws3.current_brief!,
      version: 2,
      source_type: 'USER_EDITED',
      brief: { ...ws3.current_brief!.brief, title: 'Portal v2' },
    })
    assert.equal(ws4.project.title, 'Portal v2')
    assert.equal(ws4.current_brief?.version, 2)

    const list = upsertProjectSummary([ws1.project], ws4.project)
    assert.equal(list.length, 1)
    assert.equal(list[0].title, 'Portal v2')
  })

  it('parses multiline brief sections and exports clean Markdown', () => {
    assert.deepEqual(splitLinesToList('  First \n\n Second\r\n  '), ['First', 'Second'])
    const md = formatBriefAsMarkdown(createSampleWorkspace().current_brief!.brief)
    assert.match(md, /^# Client Portal/m)
    assert.match(md, /## In Scope\n- Login/)
  })
})
