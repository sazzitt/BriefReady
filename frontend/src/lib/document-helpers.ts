import { BriefReadyApiError } from '../services/apiClient.ts'
import type {
  DocumentExtractionStatus,
  DocumentFormat,
  DocumentSummary,
  RequirementItem,
} from '../types/briefready.ts'

export const MAX_DOCUMENT_FILE_SIZE_BYTES = 10_485_760
export const MAX_DOCUMENTS_PER_PROJECT = 10
export const ACCEPTED_DOCUMENT_EXTENSIONS = ['.pdf', '.docx'] as const

export type StatusTone = 'olive' | 'terracotta' | 'crimson' | 'neutral'

export interface DocumentStatusMeta {
  label: string
  description: string
  tone: StatusTone
  isReadyForAnalysis: boolean
  canReprocess: boolean
}

export const DOCUMENT_STATUS_META: Record<DocumentExtractionStatus, DocumentStatusMeta> = {
  PENDING: {
    label: 'Pending',
    description: 'Queued for text extraction and not yet included in analysis.',
    tone: 'neutral',
    isReadyForAnalysis: false,
    canReprocess: true,
  },
  PROCESSING: {
    label: 'Processing',
    description: 'Extracting text and document structure…',
    tone: 'terracotta',
    isReadyForAnalysis: false,
    canReprocess: false,
  },
  COMPLETED: {
    label: 'Completed',
    description: 'Text extracted and ready for AI requirement analysis.',
    tone: 'olive',
    isReadyForAnalysis: true,
    canReprocess: false,
  },
  OCR_REQUIRED: {
    label: 'OCR Required',
    description: 'Scanned PDF with no selectable text. Not included in AI analysis.',
    tone: 'terracotta',
    isReadyForAnalysis: false,
    canReprocess: true,
  },
  FAILED: {
    label: 'Failed',
    description: 'Text extraction failed. Review error details or retry processing.',
    tone: 'crimson',
    isReadyForAnalysis: false,
    canReprocess: true,
  },
  UNSUPPORTED: {
    label: 'Unsupported',
    description: 'Document format or internal structure is unsupported.',
    tone: 'crimson',
    isReadyForAnalysis: false,
    canReprocess: false,
  },
}

const OBVIOUSLY_UNSUPPORTED_MIME_PREFIXES = ['image/', 'video/', 'audio/'] as const
const OBVIOUSLY_UNSUPPORTED_MIMES = new Set([
  'text/html',
  'text/javascript',
  'application/javascript',
  'application/x-msdownload',
  'text/plain',
  'text/csv',
])

export type FileValidationResult =
  | { valid: true; format: DocumentFormat; filename: string }
  | { valid: false; error: string }

/** Validates candidate file extension, non-empty size, max size limit, and non-bogus MIME. */
export function validateDocumentFileCandidate(
  file: { name: string; size: number; type?: string },
  maxBytes: number = MAX_DOCUMENT_FILE_SIZE_BYTES,
): FileValidationResult {
  const cleanName = file.name.trim()
  if (!cleanName) {
    return { valid: false, error: 'Selected file is missing a valid filename.' }
  }
  const lowered = cleanName.toLowerCase()
  let format: DocumentFormat | null = null
  if (lowered.endsWith('.pdf')) {
    format = 'PDF'
  } else if (lowered.endsWith('.docx')) {
    format = 'DOCX'
  }

  if (!format) {
    return {
      valid: false,
      error: `"${cleanName}" is unsupported. Please upload a PDF (.pdf) or Word (.docx) document.`,
    }
  }

  if (file.size <= 0) {
    return {
      valid: false,
      error: `"${cleanName}" is empty (0 bytes) and cannot be analyzed.`,
    }
  }

  if (file.size > maxBytes) {
    return {
      valid: false,
      error: `"${cleanName}" (${formatFileSizeBytes(file.size)}) exceeds the ${formatFileSizeBytes(maxBytes)} upload limit.`,
    }
  }

  const normalizedMime = (file.type ?? '').split(';', 1)[0].trim().toLowerCase()
  if (
    normalizedMime &&
    (OBVIOUSLY_UNSUPPORTED_MIMES.has(normalizedMime) ||
      OBVIOUSLY_UNSUPPORTED_MIME_PREFIXES.some((prefix) => normalizedMime.startsWith(prefix)))
  ) {
    return {
      valid: false,
      error: `"${cleanName}" has an invalid MIME type (${normalizedMime}) for a ${format} document.`,
    }
  }

  return { valid: true, format, filename: cleanName }
}

/** Formats a byte count into a readable KB / MB label. */
export function formatFileSizeBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`
  }
  const kb = bytes / 1024
  if (kb < 1024) {
    return `${kb < 10 ? kb.toFixed(1) : Math.round(kb)} KB`
  }
  const mb = kb / 1024
  return `${mb.toFixed(1)} MB`
}

/** Formats document upload or processed timestamp consistently. */
export function formatDocumentTimestamp(isoTimestamp: string): string {
  const date = new Date(isoTimestamp)
  if (Number.isNaN(date.getTime())) {
    return isoTimestamp
  }
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  }).format(date)
}

export interface DocumentAnalysisSummary {
  totalCount: number
  readyDocuments: DocumentSummary[]
  inFlightDocuments: DocumentSummary[]
  excludedDocuments: DocumentSummary[]
  includedInCurrentRunCount: number
  pendingForNextAnalysisCount: number
}

/** Summarizes how uploaded documents map to active and upcoming AI analysis runs. */
export function getDocumentAnalysisSummary(
  documents: readonly DocumentSummary[],
  currentAnalysisRunId?: string | null,
): DocumentAnalysisSummary {
  const readyDocuments = documents.filter((d) => d.extraction_status === 'COMPLETED')
  const inFlightDocuments = documents.filter(
    (d) => d.extraction_status === 'PENDING' || d.extraction_status === 'PROCESSING',
  )
  const excludedDocuments = documents.filter(
    (d) =>
      d.extraction_status === 'FAILED' ||
      d.extraction_status === 'OCR_REQUIRED' ||
      d.extraction_status === 'UNSUPPORTED',
  )
  const includedInCurrentRunCount = currentAnalysisRunId
    ? readyDocuments.filter((d) => d.analysis_run_id === currentAnalysisRunId).length
    : 0
  const pendingForNextAnalysisCount = readyDocuments.filter(
    (d) => !currentAnalysisRunId || d.analysis_run_id !== currentAnalysisRunId,
  ).length

  return {
    totalCount: documents.length,
    readyDocuments,
    inFlightDocuments,
    excludedDocuments,
    includedInCurrentRunCount,
    pendingForNextAnalysisCount,
  }
}

export type RequirementOriginKind = 'DOCUMENT_EXPLICIT' | 'REQUEST_EXPLICIT' | 'AI_INFERRED'

export interface RequirementOriginMeta {
  kind: RequirementOriginKind
  badgeLabel: string
  linkedDocument: DocumentSummary | null
  canOpenSource: boolean
  displaySourceLabel: string | null
  sourcePage: number | null
}

/** Resolves explicit vs inferred badge semantics and optional clickable source attribution. */
export function getRequirementOriginMeta(
  req: RequirementItem,
  documents: readonly DocumentSummary[],
): RequirementOriginMeta {
  const isInferred =
    Boolean(req.is_inferred) || req.source_type === 'AI_INFERRED' || req.status === 'MISSING'
  if (isInferred) {
    return {
      kind: 'AI_INFERRED',
      badgeLabel: req.status === 'MISSING' ? 'AI-Inferred Gap' : 'AI-Inferred',
      linkedDocument: null,
      canOpenSource: false,
      displaySourceLabel: null,
      sourcePage: null,
    }
  }

  const docId = req.source_document_id ?? null
  const linkedDocument = docId
    ? documents.find((doc) => doc.id === docId) ?? null
    : null
  const sourcePage = typeof req.source_page === 'number' && req.source_page >= 1 ? req.source_page : null

  if (docId || req.source_type === 'DOCUMENT') {
    const fallbackLabel = linkedDocument
      ? sourcePage
        ? `${linkedDocument.filename} (p. ${sourcePage})`
        : linkedDocument.filename
      : null
    return {
      kind: 'DOCUMENT_EXPLICIT',
      badgeLabel: 'Explicit · Document',
      linkedDocument,
      canOpenSource: Boolean(linkedDocument),
      displaySourceLabel: req.source_label ?? fallbackLabel,
      sourcePage,
    }
  }

  return {
    kind: 'REQUEST_EXPLICIT',
    badgeLabel: 'Explicit · Request',
    linkedDocument: null,
    canOpenSource: false,
    displaySourceLabel: req.source_label ?? (req.source_text ? 'Client Request' : null),
    sourcePage: null,
  }
}

/** Maps Document Intelligence API status codes (401, 403, 404, 413, 422, 429, network) cleanly. */
export function formatDocumentApiError(err: unknown, fallback: string): string {
  if (err instanceof BriefReadyApiError) {
    switch (err.status) {
      case 401:
      case 403:
        return 'Your session expired or lacks permission to manage documents on this project.'
      case 404:
        return err.message || 'The requested project or document was not found.'
      case 413:
        return (
          err.message ||
          `Document exceeds the ${formatFileSizeBytes(MAX_DOCUMENT_FILE_SIZE_BYTES)} upload limit.`
        )
      case 422:
        return err.message || 'Unsupported, corrupted, or invalid PDF/DOCX document.'
      case 429:
        return (
          err.message ||
          'Upload or reprocessing rate limit reached. Please wait briefly before retrying.'
        )
      case 0:
        return 'Network error while transferring document. Please check your connection and try again.'
      default:
        return err.message || fallback
    }
  }
  if (err instanceof Error && err.message) {
    return err.message
  }
  return fallback
}
