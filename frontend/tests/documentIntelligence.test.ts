import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  DOCUMENT_STATUS_META,
  formatDocumentApiError,
  formatDocumentTimestamp,
  formatFileSizeBytes,
  getDocumentAnalysisSummary,
  getRequirementOriginMeta,
  MAX_DOCUMENT_FILE_SIZE_BYTES,
  validateDocumentFileCandidate,
} from '../src/lib/document-helpers.ts'
import { applyUpdatedDocuments } from '../src/lib/workspace-helpers.ts'
import { BriefReadyApiError, createApiClient } from '../src/services/apiClient.ts'
import { createBriefReadyApi } from '../src/services/projectsApi.ts'
import type {
  DocumentContentResponse,
  DocumentExtractionStatus,
  DocumentSummary,
  ProjectWorkspace,
  RequirementItem,
} from '../src/types/briefready.ts'

function jsonResponse(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeSampleDoc(overrides: Partial<DocumentSummary> = {}): DocumentSummary {
  return {
    id: 'doc-1',
    project_id: 'proj-1',
    analysis_run_id: 'run-1',
    filename: 'requirements.pdf',
    mime_type: 'application/pdf',
    file_format: 'PDF',
    file_size_bytes: 20480,
    page_count: 3,
    extracted_char_count: 4200,
    extraction_status: 'COMPLETED',
    error_code: null,
    error_message: null,
    processed_at: '2026-12-12T10:10:00Z',
    created_at: '2026-12-12T10:09:50Z',
    updated_at: '2026-12-12T10:10:00Z',
    deduplicated: false,
    ...overrides,
  }
}

describe('Document Intelligence API client integration', () => {
  it('uploads FormData multipart without JSON Content-Type and calls all document endpoints with auth/claim headers', async () => {
    const captured: Array<{
      url: string
      method: string
      headers: Record<string, string>
      isFormData: boolean
      filenameInFormData: string | null
    }> = []

    const sampleDoc = makeSampleDoc()
    const sampleContent: DocumentContentResponse = {
      document: sampleDoc,
      extracted_text: '[Page 1]\nClient onboarding portal.',
      page_segments: [{ page: 1, label: 'Page 1', text: 'Client onboarding portal.', char_count: 25 }],
      attributed_requirements: [],
    }

    const client = createApiClient({
      baseUrl: 'http://127.0.0.1:8000',
      getAccessToken: async () => 'jwt-doc-token',
      getClaimToken: () => 'anon-claim-doc',
      fetchImpl: async (input, init) => {
        const body = init?.body
        const isFormData = typeof FormData !== 'undefined' && body instanceof FormData
        let uploadedName: string | null = null
        if (isFormData) {
          const entry = body.get('file')
          if (entry instanceof File) {
            uploadedName = entry.name
          }
        }
        captured.push({
          url: String(input),
          method: init?.method ?? 'GET',
          headers: (init?.headers ?? {}) as Record<string, string>,
          isFormData,
          filenameInFormData: uploadedName,
        })
        if (init?.method === 'DELETE') {
          return new Response(null, { status: 204 })
        }
        if (String(input).endsWith('/documents')) {
          return jsonResponse(init?.method === 'POST' ? 201 : 200, {
            ...(init?.method === 'POST' ? sampleDoc : { project_id: 'proj-1', documents: [sampleDoc], total: 1 }),
          })
        }
        if (String(input).endsWith('/content')) {
          return jsonResponse(200, sampleContent)
        }
        return jsonResponse(200, sampleDoc)
      },
    })

    const api = createBriefReadyApi(client)

    const pdfBlob = new Blob([new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d])], {
      type: 'application/pdf',
    })
    const docxBlob = new Blob([new Uint8Array([0x50, 0x4b, 0x03, 0x04])], {
      type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    })

    await api.uploadProjectDocument('proj-1', pdfBlob, { filename: 'spec.pdf' })
    await api.uploadProjectDocument('proj-1', docxBlob, { filename: 'scope.docx' })
    const listRes = await api.listProjectDocuments('proj-1')
    const statusRes = await api.getProjectDocumentStatus('proj-1', 'doc-1')
    const contentRes = await api.getProjectDocumentContent('proj-1', 'doc-1')
    await api.reprocessProjectDocument('proj-1', 'doc-1')
    await api.deleteProjectDocument('proj-1', 'doc-1')

    assert.equal(listRes.total, 1)
    assert.equal(statusRes.id, 'doc-1')
    assert.equal(contentRes.page_segments[0]?.page, 1)

    assert.deepEqual(
      captured.map((c) => `${c.method} ${c.url.replace('http://127.0.0.1:8000', '')}`),
      [
        'POST /api/v1/projects/proj-1/documents',
        'POST /api/v1/projects/proj-1/documents',
        'GET /api/v1/projects/proj-1/documents',
        'GET /api/v1/projects/proj-1/documents/doc-1',
        'GET /api/v1/projects/proj-1/documents/doc-1/content',
        'POST /api/v1/projects/proj-1/documents/doc-1/reprocess',
        'DELETE /api/v1/projects/proj-1/documents/doc-1',
      ],
    )

    assert.equal(captured[0]?.isFormData, true)
    assert.equal(captured[0]?.headers['Content-Type'], undefined)
    assert.equal(captured[0]?.filenameInFormData, 'spec.pdf')
    assert.equal(captured[1]?.filenameInFormData, 'scope.docx')

    for (const call of captured) {
      assert.equal(call.headers.Authorization, 'Bearer jwt-doc-token')
      assert.equal(call.headers['X-Claim-Token'], 'anon-claim-doc')
    }
  })

  it('maps 401, 403, 404, 413, 422, 429, and network errors accurately', async () => {
    const cases: Array<[number, string, RegExp]> = [
      [401, 'UNAUTHORIZED', /session expired|permission/i],
      [403, 'FORBIDDEN', /session expired|permission/i],
      [404, 'NOT_FOUND', /not found/i],
      [413, 'PAYLOAD_TOO_LARGE', /exceeds/i],
      [422, 'INVALID_DOCUMENT', /unsupported|invalid/i],
      [429, 'RATE_LIMIT_EXCEEDED', /rate limit/i],
      [0, 'NETWORK_ERROR', /network error/i],
    ]

    for (const [status, code, pattern] of cases) {
      const err = new BriefReadyApiError({
        status,
        code,
        message: status === 404 ? 'Document not found.' : status === 413 ? 'File exceeds limit.' : status === 422 ? 'Unsupported file signature.' : '',
      })
      const formatted = formatDocumentApiError(err, 'Fallback error')
      assert.match(formatted, pattern)
    }

    const client = createApiClient({
      baseUrl: 'http://127.0.0.1:8000',
      fetchImpl: async () =>
        jsonResponse(413, {
          error: { code: 'PAYLOAD_TOO_LARGE', message: 'Uploaded document exceeds 10 MB.', details: null },
        }),
    })
    const api = createBriefReadyApi(client)
    await assert.rejects(
      () => api.uploadProjectDocument('proj-1', new Blob(['x']), { filename: 'big.pdf' }),
      (err: unknown) => {
        assert.ok(err instanceof BriefReadyApiError)
        assert.equal(err.status, 413)
        assert.equal(err.code, 'PAYLOAD_TOO_LARGE')
        return true
      },
    )
  })
})

describe('Document validation, statuses, attribution, and workspace state helpers', () => {
  it('validates PDF/DOCX extensions, size bounds, empty files, and bogus MIME types', () => {
    const okPdf = validateDocumentFileCandidate({ name: 'rfp.PDF', size: 1024, type: 'application/pdf' })
    assert.deepEqual(okPdf, { valid: true, format: 'PDF', filename: 'rfp.PDF' })

    const okDocx = validateDocumentFileCandidate({
      name: 'scope.docx',
      size: 2048,
      type: 'application/octet-stream',
    })
    assert.deepEqual(okDocx, { valid: true, format: 'DOCX', filename: 'scope.docx' })

    assert.equal(
      validateDocumentFileCandidate({ name: 'notes.txt', size: 120, type: 'text/plain' }).valid,
      false,
    )
    assert.equal(
      validateDocumentFileCandidate({ name: 'empty.pdf', size: 0, type: 'application/pdf' }).valid,
      false,
    )
    assert.equal(
      validateDocumentFileCandidate({
        name: 'huge.pdf',
        size: MAX_DOCUMENT_FILE_SIZE_BYTES + 1,
        type: 'application/pdf',
      }).valid,
      false,
    )
    assert.equal(
      validateDocumentFileCandidate({ name: 'fake.pdf', size: 512, type: 'text/html' }).valid,
      false,
    )
  })

  it('defines metadata for all 6 extraction statuses and computes accurate readiness summary', () => {
    const allStatuses: DocumentExtractionStatus[] = [
      'PENDING',
      'PROCESSING',
      'COMPLETED',
      'FAILED',
      'OCR_REQUIRED',
      'UNSUPPORTED',
    ]
    for (const status of allStatuses) {
      assert.ok(DOCUMENT_STATUS_META[status].label.length > 0)
      assert.equal(DOCUMENT_STATUS_META[status].isReadyForAnalysis, status === 'COMPLETED')
    }
    assert.equal(DOCUMENT_STATUS_META.OCR_REQUIRED.canReprocess, true)
    assert.equal(DOCUMENT_STATUS_META.FAILED.canReprocess, true)
    assert.equal(DOCUMENT_STATUS_META.COMPLETED.canReprocess, false)

    const docs: DocumentSummary[] = [
      makeSampleDoc({ id: 'd1', extraction_status: 'COMPLETED', analysis_run_id: 'run-1' }),
      makeSampleDoc({ id: 'd2', extraction_status: 'COMPLETED', analysis_run_id: null }),
      makeSampleDoc({ id: 'd3', extraction_status: 'PROCESSING', analysis_run_id: null }),
      makeSampleDoc({ id: 'd4', extraction_status: 'OCR_REQUIRED', analysis_run_id: null }),
      makeSampleDoc({ id: 'd5', extraction_status: 'FAILED', analysis_run_id: null }),
    ]
    const summary = getDocumentAnalysisSummary(docs, 'run-1')
    assert.equal(summary.totalCount, 5)
    assert.equal(summary.readyDocuments.length, 2)
    assert.equal(summary.inFlightDocuments.length, 1)
    assert.equal(summary.excludedDocuments.length, 2)
    assert.equal(summary.includedInCurrentRunCount, 1)
    assert.equal(summary.pendingForNextAnalysisCount, 1)
  })

  it('distinguishes explicit document requirements, explicit request requirements, and AI-inferred items', () => {
    const doc = makeSampleDoc({ id: 'doc-pdf', filename: 'rfp.pdf' })

    const docReq: RequirementItem = {
      id: 'REQ-001',
      title: 'Okta SSO',
      description: 'Support Okta SAML sign-in.',
      status: 'CONFIRMED',
      source_text: 'Support Okta SAML sign-in.',
      clarification_needed: false,
      source_document_id: 'doc-pdf',
      source_page: 2,
      source_label: 'rfp.pdf (p. 2)',
      is_inferred: false,
    }
    const docMeta = getRequirementOriginMeta(docReq, [doc])
    assert.equal(docMeta.kind, 'DOCUMENT_EXPLICIT')
    assert.equal(docMeta.canOpenSource, true)
    assert.equal(docMeta.sourcePage, 2)
    assert.equal(docMeta.displaySourceLabel, 'rfp.pdf (p. 2)')

    // Deleted source document must not advertise clickable link
    const deletedDocMeta = getRequirementOriginMeta(docReq, [])
    assert.equal(deletedDocMeta.canOpenSource, false)

    const inferredReq: RequirementItem = {
      id: 'REQ-002',
      title: 'Budget Ceiling',
      description: 'Missing budget specification.',
      status: 'MISSING',
      source_text: null,
      clarification_needed: true,
      source_document_id: null,
      source_page: null,
      source_label: null,
      is_inferred: true,
    }
    const inferredMeta = getRequirementOriginMeta(inferredReq, [doc])
    assert.equal(inferredMeta.kind, 'AI_INFERRED')
    assert.equal(inferredMeta.badgeLabel, 'AI-Inferred Gap')
    assert.equal(inferredMeta.canOpenSource, false)
    assert.equal(inferredMeta.sourcePage, null)

    const requestReq: RequirementItem = {
      id: 'REQ-003',
      title: 'Web Portal',
      description: 'Need client web portal.',
      status: 'CONFIRMED',
      source_text: 'Need client web portal.',
      clarification_needed: false,
      is_inferred: false,
    }
    const reqMeta = getRequirementOriginMeta(requestReq, [doc])
    assert.equal(reqMeta.kind, 'REQUEST_EXPLICIT')
    assert.equal(reqMeta.canOpenSource, false)
    assert.equal(reqMeta.displaySourceLabel, 'Client Request')
  })

  it('formats sizes/timestamps and updates workspace documents immutably', () => {
    assert.equal(formatFileSizeBytes(512), '512 B')
    assert.equal(formatFileSizeBytes(2048), '2.0 KB')
    assert.equal(formatFileSizeBytes(2_621_440), '2.5 MB')
    assert.ok(formatDocumentTimestamp('2026-12-12T10:10:00Z').includes('2026'))
    assert.equal(formatDocumentTimestamp('bad-date'), 'bad-date')

    const baseWs: ProjectWorkspace = {
      project: {
        id: 'proj-1',
        title: 'Test',
        original_text: 'Text',
        project_context: null,
        status: 'DRAFT',
        is_anonymous: false,
        claim_expires_at: null,
        created_at: '2026-12-12T00:00:00Z',
        updated_at: '2026-12-12T00:00:00Z',
      },
      current_analysis_run: null,
      clarifications: [],
      current_brief: null,
      deliverables: [],
      documents: [],
    }
    const nextWs = applyUpdatedDocuments(baseWs, [makeSampleDoc()])
    assert.equal(baseWs.documents?.length, 0)
    assert.equal(nextWs.documents?.length, 1)
  })
})
