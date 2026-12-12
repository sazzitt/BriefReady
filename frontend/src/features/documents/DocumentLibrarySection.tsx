import { useEffect, useState } from 'react'
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Eye,
  FileText,
  Loader2,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react'
import type { DocumentUploadItemState } from '@/hooks/useProjectDocuments'
import {
  DOCUMENT_STATUS_META,
  formatDocumentTimestamp,
  formatFileSizeBytes,
  getDocumentAnalysisSummary,
  type StatusTone,
} from '@/lib/document-helpers'
import { cn } from '@/lib/utils'
import type { DocumentExtractionStatus, DocumentSummary } from '@/types'
import { DocumentUploadDropzone } from './DocumentUploadDropzone'

interface DocumentLibrarySectionProps {
  documents: DocumentSummary[]
  currentAnalysisRunId?: string | null
  uploadItems: DocumentUploadItemState[]
  uploadBannerError: string | null
  uploadBannerNotice: string | null
  isRefreshingList: boolean
  listError: string | null
  mutatingDocIds: Set<string>
  isGenerating: boolean
  onUploadFiles: (files: File[]) => Promise<void>
  onClearUploadFeedback: () => void
  onRefreshList: () => Promise<void>
  onRefreshDocumentStatus: (documentId: string) => Promise<void>
  onInspectDocument: (documentId: string) => void
  onReprocessDocument: (documentId: string) => Promise<void>
  onDeleteDocument: (documentId: string) => Promise<void>
  onRunAnalysisWithDocuments: () => Promise<void>
}

function toneBadgeClass(tone: StatusTone): string {
  switch (tone) {
    case 'olive':
      return 'border-olive/30 bg-olive-bg text-olive-fg'
    case 'terracotta':
      return 'border-terracotta/30 bg-terracotta-bg text-terracotta-fg'
    case 'crimson':
      return 'border-crimson/30 bg-crimson-bg text-crimson-fg'
    default:
      return 'border-outline bg-cream text-ink-muted'
  }
}

function StatusIcon({ status }: { status: DocumentExtractionStatus }) {
  switch (status) {
    case 'COMPLETED':
      return <CheckCircle2 className="size-3.5 shrink-0" aria-hidden="true" />
    case 'PROCESSING':
      return <Loader2 className="size-3.5 shrink-0 animate-spin" aria-hidden="true" />
    case 'OCR_REQUIRED':
      return <AlertTriangle className="size-3.5 shrink-0" aria-hidden="true" />
    case 'FAILED':
    case 'UNSUPPORTED':
      return <AlertCircle className="size-3.5 shrink-0" aria-hidden="true" />
    default:
      return <Clock className="size-3.5 shrink-0" aria-hidden="true" />
  }
}

/**
 * Project document library showing upload dropzone, extraction state cards,
 * analysis readiness summary, reprocessing controls, and delete confirmation.
 */
export function DocumentLibrarySection({
  documents,
  currentAnalysisRunId = null,
  uploadItems,
  uploadBannerError,
  uploadBannerNotice,
  isRefreshingList,
  listError,
  mutatingDocIds,
  isGenerating,
  onUploadFiles,
  onClearUploadFeedback,
  onRefreshList,
  onRefreshDocumentStatus,
  onInspectDocument,
  onReprocessDocument,
  onDeleteDocument,
  onRunAnalysisWithDocuments,
}: DocumentLibrarySectionProps) {
  const [confirmDeleteDoc, setConfirmDeleteDoc] = useState<DocumentSummary | null>(null)
  const analysisSummary = getDocumentAnalysisSummary(documents, currentAnalysisRunId)

  useEffect(() => {
    if (!confirmDeleteDoc) {
      return
    }
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !mutatingDocIds.has(confirmDeleteDoc.id)) {
        setConfirmDeleteDoc(null)
      }
    }
    window.addEventListener('keydown', handleEscape)
    return () => window.removeEventListener('keydown', handleEscape)
  }, [confirmDeleteDoc, mutatingDocIds])

  const handleConfirmDelete = async () => {
    if (!confirmDeleteDoc) {
      return
    }
    const targetId = confirmDeleteDoc.id
    await onDeleteDocument(targetId)
    setConfirmDeleteDoc(null)
  }

  return (
    <section
      aria-labelledby="project-documents-heading"
      className="flex flex-col gap-5 rounded-[14px] border border-outline bg-ivory p-6 shadow-[0_2px_12px_rgba(23,23,23,0.04)]"
    >
      {/* Header */}
      <div className="flex flex-col justify-between gap-3 border-b border-outline-soft pb-4 sm:flex-row sm:items-center">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2
              id="project-documents-heading"
              className="text-[18px] font-semibold tracking-[-0.2px] text-ink"
            >
              Client Documents
            </h2>
            <span className="rounded-[4px] border border-outline bg-cream px-2 py-0.5 font-mono text-[11px] font-medium text-ink-muted tabular-nums">
              {documents.length}
            </span>
          </div>
          <p className="text-[13px] text-ink-muted">
            Upload PDF or DOCX specifications to extract grounded requirements with source page attribution.
          </p>
        </div>

        <button
          type="button"
          disabled={isRefreshingList}
          onClick={() => void onRefreshList()}
          className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-[8px] border border-outline bg-ivory-high px-3 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream-low disabled:opacity-50"
        >
          <RefreshCw
            className={cn('size-3.5', isRefreshingList && 'animate-spin')}
            aria-hidden="true"
          />
          <span>Refresh Documents</span>
        </button>
      </div>

      {/* Upload Dropzone */}
      <DocumentUploadDropzone
        disabled={isGenerating}
        existingCount={documents.length}
        uploadItems={uploadItems}
        bannerError={uploadBannerError}
        bannerNotice={uploadBannerNotice}
        onClearFeedback={onClearUploadFeedback}
        onFilesSelected={onUploadFiles}
        compact
      />

      {listError ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-[8px] border border-crimson/30 bg-crimson-bg px-3.5 py-2.5 text-[12px] text-crimson-fg"
        >
          <AlertCircle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
          <span>{listError}</span>
        </div>
      ) : null}

      {/* AI Analysis Readiness Banner */}
      {documents.length > 0 ? (
        <div className="flex flex-col justify-between gap-3 rounded-[10px] border border-champagne/50 bg-champagne-soft/45 p-4 sm:flex-row sm:items-center">
          <div className="min-w-0 space-y-1 text-[12px]">
            <p className="font-medium text-ink">
              {analysisSummary.readyDocuments.length > 0
                ? `${analysisSummary.readyDocuments.length} completed document(s) ready for AI requirement analysis.`
                : 'No completed documents are ready for AI analysis yet.'}
            </p>
            <p className="text-ink-muted">
              {analysisSummary.inFlightDocuments.length > 0
                ? `${analysisSummary.inFlightDocuments.length} document(s) still processing or pending. `
                : ''}
              {analysisSummary.excludedDocuments.length > 0
                ? `${analysisSummary.excludedDocuments.length} failed or OCR-required document(s) are excluded from AI context. `
                : ''}
              {analysisSummary.pendingForNextAnalysisCount > 0
                ? `${analysisSummary.pendingForNextAnalysisCount} newly extracted document(s) will be included on your next analysis run.`
                : analysisSummary.includedInCurrentRunCount > 0
                  ? `${analysisSummary.includedInCurrentRunCount} document(s) included in active analysis run.`
                  : 'Only COMPLETED documents enter the AI analysis prompt.'}
            </p>
          </div>

          <button
            type="button"
            disabled={isGenerating || analysisSummary.readyDocuments.length === 0}
            onClick={() => void onRunAnalysisWithDocuments()}
            className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-[8px] bg-sidebar px-3.5 py-2 text-[12px] font-medium text-ivory transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {isGenerating ? (
              <Loader2 className="size-3.5 animate-spin text-champagne" aria-hidden="true" />
            ) : (
              <Sparkles className="size-3.5 text-champagne" aria-hidden="true" />
            )}
            <span>
              {isGenerating
                ? 'Analyzing with Documents…'
                : 'Analyze with Documents'}
            </span>
          </button>
        </div>
      ) : null}

      {/* Document List / Empty State */}
      {isRefreshingList && documents.length === 0 ? (
        <div className="space-y-2.5" aria-busy="true">
          <div className="h-20 animate-pulse rounded-[10px] bg-cream-low" />
          <div className="h-20 animate-pulse rounded-[10px] bg-cream-low" />
        </div>
      ) : documents.length === 0 ? (
        <div className="rounded-[10px] border border-dashed border-outline bg-ivory-high/60 p-6 text-center">
          <FileText className="mx-auto mb-2 size-6 text-ink-muted" aria-hidden="true" />
          <p className="text-[13px] font-medium text-ink">No client documents uploaded yet</p>
          <p className="mt-1 text-[12px] text-ink-muted">
            Attach RFP PDFs or Word specifications above so BriefReady can cite pages and distinguish document facts from AI-inferred gaps.
          </p>
        </div>
      ) : (
        <ul className="space-y-2.5">
          {documents.map((doc) => {
            const meta = DOCUMENT_STATUS_META[doc.extraction_status]
            const isBusy = mutatingDocIds.has(doc.id)
            const includedInCurrentRun =
              Boolean(currentAnalysisRunId) &&
              doc.extraction_status === 'COMPLETED' &&
              doc.analysis_run_id === currentAnalysisRunId

            return (
              <li
                key={doc.id}
                className="flex flex-col gap-3 rounded-[10px] border border-outline bg-ivory-high p-4 transition-colors hover:border-champagne"
              >
                <div className="flex flex-col justify-between gap-3 md:flex-row md:items-start">
                  <div className="min-w-0 space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-[4px] border border-outline bg-cream px-1.5 py-0.5 font-mono text-[10px] font-semibold text-ink">
                        {doc.file_format}
                      </span>
                      <h3 className="min-w-0 break-words text-[14px] font-medium text-ink">
                        {doc.filename}
                      </h3>
                      <span
                        className={cn(
                          'inline-flex items-center gap-1 rounded-[6px] border px-2 py-0.5 text-[11px] font-medium',
                          toneBadgeClass(meta.tone),
                        )}
                      >
                        <StatusIcon status={doc.extraction_status} />
                        <span>{meta.label}</span>
                      </span>
                      {includedInCurrentRun ? (
                        <span className="rounded-[4px] bg-sidebar px-2 py-0.5 text-[10px] font-medium text-champagne">
                          In Current Analysis
                        </span>
                      ) : null}
                      {doc.deduplicated ? (
                        <span className="rounded-[4px] border border-outline bg-ivory px-1.5 py-0.5 text-[10px] font-medium text-ink-muted">
                          Deduplicated
                        </span>
                      ) : null}
                    </div>

                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-ink-muted tabular-nums">
                      <span>{formatFileSizeBytes(doc.file_size_bytes)}</span>
                      <span>Uploaded {formatDocumentTimestamp(doc.created_at)}</span>
                      {doc.page_count !== null ? <span>{doc.page_count} page(s)</span> : null}
                      <span>{doc.extracted_char_count.toLocaleString()} chars extracted</span>
                    </div>

                    {doc.error_message ? (
                      <p
                        className={cn(
                          'break-words rounded-[6px] border px-2.5 py-1.5 text-[12px]',
                          doc.extraction_status === 'OCR_REQUIRED'
                            ? 'border-terracotta/30 bg-terracotta-bg/70 text-terracotta-fg'
                            : 'border-crimson/25 bg-crimson-bg/70 text-crimson-fg',
                        )}
                      >
                        {doc.error_message}
                      </p>
                    ) : null}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                    {(doc.extraction_status === 'COMPLETED' ||
                      doc.extraction_status === 'OCR_REQUIRED' ||
                      doc.extraction_status === 'FAILED') && (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => onInspectDocument(doc.id)}
                        className="inline-flex items-center gap-1 rounded-[7px] border border-outline bg-ivory px-2.5 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream disabled:opacity-50"
                      >
                        <Eye className="size-3.5" aria-hidden="true" />
                        <span>Inspect Content</span>
                      </button>
                    )}

                    {(doc.extraction_status === 'PENDING' ||
                      doc.extraction_status === 'PROCESSING') && (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void onRefreshDocumentStatus(doc.id)}
                        aria-label={`Refresh status for ${doc.filename}`}
                        className="inline-flex items-center gap-1 rounded-[7px] border border-outline bg-ivory px-2.5 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream disabled:opacity-50"
                      >
                        <RefreshCw
                          className={cn('size-3.5', isBusy && 'animate-spin')}
                          aria-hidden="true"
                        />
                        <span>Check Status</span>
                      </button>
                    )}

                    {meta.canReprocess ? (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void onReprocessDocument(doc.id)}
                        className="inline-flex items-center gap-1 rounded-[7px] border border-outline bg-ivory px-2.5 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream disabled:opacity-50"
                      >
                        <RotateCcw className="size-3.5" aria-hidden="true" />
                        <span>Reprocess</span>
                      </button>
                    ) : null}

                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => setConfirmDeleteDoc(doc)}
                      aria-label={`Delete ${doc.filename}`}
                      className="inline-flex items-center gap-1 rounded-[7px] border border-crimson/25 bg-ivory px-2.5 py-1.5 text-[12px] font-medium text-crimson-fg transition-colors hover:bg-crimson-bg disabled:opacity-50"
                    >
                      <Trash2 className="size-3.5" aria-hidden="true" />
                      <span>Delete</span>
                    </button>
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
      )}

      {/* Delete Confirmation Dialog */}
      {confirmDeleteDoc ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-document-dialog-title"
          onClick={() => {
            if (!mutatingDocIds.has(confirmDeleteDoc.id)) {
              setConfirmDeleteDoc(null)
            }
          }}
        >
          <div
            className="w-full max-w-[440px] rounded-[16px] border border-outline bg-ivory p-6 shadow-xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="mb-3 flex items-start justify-between gap-3">
              <div className="min-w-0">
                <h3
                  id="delete-document-dialog-title"
                  className="text-[17px] font-semibold tracking-tight text-ink"
                >
                  Delete document?
                </h3>
                <p className="mt-1 break-words text-[13px] leading-[1.5] text-ink-muted">
                  Removing <strong className="text-ink">{confirmDeleteDoc.filename}</strong> deletes its private stored file and extracted text permanently. Existing brief snapshots remain preserved.
                </p>
              </div>
              <button
                type="button"
                disabled={mutatingDocIds.has(confirmDeleteDoc.id)}
                onClick={() => setConfirmDeleteDoc(null)}
                aria-label="Close delete confirmation"
                className="rounded-[8px] p-1 text-ink-muted transition-colors hover:bg-cream hover:text-ink disabled:opacity-50"
              >
                <X className="size-4" aria-hidden="true" />
              </button>
            </div>

            <div className="flex flex-wrap justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={mutatingDocIds.has(confirmDeleteDoc.id)}
                onClick={() => setConfirmDeleteDoc(null)}
                className="rounded-[8px] border border-outline bg-ivory px-3.5 py-2 text-[13px] font-medium text-ink transition-colors hover:bg-cream disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={mutatingDocIds.has(confirmDeleteDoc.id)}
                onClick={() => void handleConfirmDelete()}
                className="inline-flex items-center gap-1.5 rounded-[8px] bg-crimson px-4 py-2 text-[13px] font-medium text-ivory transition-opacity hover:opacity-90 disabled:opacity-60"
              >
                <Trash2 className="size-3.5" aria-hidden="true" />
                <span>
                  {mutatingDocIds.has(confirmDeleteDoc.id) ? 'Deleting…' : 'Delete Document'}
                </span>
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </section>
  )
}
