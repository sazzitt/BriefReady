import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { buildStructuredProjectBriefReport } from '../src/lib/brief-report-helpers.ts'
import { formatBriefAsMarkdown } from '../src/lib/workspace-helpers.ts'
import type { ProjectWorkspace } from '../src/types/briefready.ts'

describe('Structured Multi-Source Project Brief Helpers', () => {
  it('separates user, document, and AI-recommended items across all 13 sections and exports full Markdown', () => {
    const workspace: ProjectWorkspace = {
      project: {
        id: 'proj-ms-1',
        title: 'FieldOps Mobile Portal',
        original_text: 'Need login and dashboard.',
        project_context: 'Android and iOS field service mobile application',
        status: 'IN_CLARIFICATION',
        is_anonymous: false,
        claim_expires_at: null,
        created_at: '2026-12-13T00:00:00Z',
        updated_at: '2026-12-13T00:00:00Z',
      },
      documents: [
        {
          id: 'doc-1',
          project_id: 'proj-ms-1',
          analysis_run_id: 'run-1',
          filename: 'mobile_spec.pdf',
          mime_type: 'application/pdf',
          file_format: 'PDF',
          file_size_bytes: 2048,
          page_count: 3,
          extracted_char_count: 1500,
          extraction_status: 'COMPLETED',
          error_code: null,
          error_message: null,
          processed_at: '2026-12-13T00:00:00Z',
          created_at: '2026-12-13T00:00:00Z',
          updated_at: '2026-12-13T00:00:00Z',
          deduplicated: false,
        },
      ],
      current_analysis_run: {
        id: 'run-1',
        version: 1,
        model_name: 'openai/gpt-oss-120b',
        is_current: true,
        created_at: '2026-12-13T00:00:00Z',
        updated_at: '2026-12-13T00:00:00Z',
        analysis: {
          original_request: 'Need login and dashboard.',
          requirements: [
            {
              id: 'REQ-001',
              title: 'Mobile Login',
              description: 'Sign in with SSO.',
              status: 'CONFIRMED',
              source_text: 'Need login',
              clarification_needed: false,
              source_type: 'USER_INPUT',
              category: 'Authentication & Authorization',
              priority: 'HIGH',
            },
            {
              id: 'REQ-002',
              title: 'Offline Work Orders',
              description: 'Sync field work orders offline.',
              status: 'CONFIRMED',
              source_text: 'Sync field work orders offline.',
              clarification_needed: false,
              source_document_id: 'doc-1',
              source_page: 2,
              source_label: 'mobile_spec.pdf (p. 2)',
              is_inferred: false,
              source_type: 'DOCUMENT',
              category: 'Core Workflows',
              priority: 'HIGH',
            },
            {
              id: 'REQ-003',
              title: 'Push Notification Tokens',
              description: 'AI-Recommended mobile notification rotation.',
              status: 'MISSING',
              source_text: null,
              clarification_needed: true,
              is_inferred: true,
              source_type: 'AI_INFERRED',
              category: 'Notifications',
              priority: 'MEDIUM',
            },
          ],
          total_requirements: 3,
          confirmed_count: 2,
          unclear_count: 0,
          missing_count: 1,
        },
      },
      clarifications: [
        {
          db_id: 'clr-1',
          id: 'CLR-001',
          question: 'Which push provider (FCM/APNs) is preferred?',
          priority: 'MEDIUM',
          reason: 'Needed for mobile alerts.',
          related_requirement_ids: ['REQ-003'],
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
        created_at: '2026-12-13T00:00:00Z',
        updated_at: '2026-12-13T00:00:00Z',
        brief: {
          title: 'FieldOps Mobile Portal',
          summary: 'Android and iOS field portal with SSO login and offline work orders from mobile_spec.pdf.',
          objectives: ['Enable offline work order sync'],
          scope_in: ['Mobile Login', 'Offline Work Orders (mobile_spec.pdf, p. 2)'],
          scope_out: [],
          target_users: ['Field Technicians'],
          constraints: ['Must function offline'],
          assumptions: ['[AI-Recommended] Push Notification Tokens pending confirmation.'],
        },
      },
      deliverables: [
        {
          db_id: 'del-1',
          id: 'DEL-001',
          title: 'Offline Sync Engine',
          description: 'Implement local cache and background sync.',
          category: 'Mobile',
          completed: false,
          completed_at: null,
          related_requirement_ids: ['REQ-002'],
        },
      ],
    }

    const report = buildStructuredProjectBriefReport(workspace.current_brief!.brief, workspace)
    assert.equal(report.projectTypeAndPlatform.projectType, 'Cross-Platform Mobile & Web Application')
    assert.equal(report.userProvidedRequirements.length, 1)
    assert.equal(report.documentExtractedRequirements.length, 1)
    assert.equal(report.documentExtractedRequirements[0]?.source_page, 2)
    assert.equal(report.aiRecommendedRequirements.length, 1)
    assert.equal(report.sourceEvidenceReferences.length, 2)

    const markdown = formatBriefAsMarkdown(workspace.current_brief!.brief, workspace)
    assert.match(markdown, /## 2\. Project Type and Platform/)
    assert.match(markdown, /## 4\. Document-Extracted Requirements/)
    assert.match(markdown, /## 7\. AI-Recommended Requirements/)
    assert.match(markdown, /## 13\. Source Evidence and Page References/)
    assert.match(markdown, /mobile_spec\.pdf \(p\. 2\)/)
  })
})
