import { useEffect, useState } from 'react'
import {
  AlertCircle,
  AlertTriangle,
  BookOpen,
  FileText,
  ListChecks,
  RotateCcw,
  ScanSearch,
  X,
} from 'lucide-react'
import {
  DOCUMENT_STATUS_META,
  formatDocumentTimestamp,
  formatFileSizeBytes,
} from '@/lib/document-helpers'
import { cn } from '@/lib/utils'
import type { DocumentContentResponse } from '@/types'

type ViewerTab = 'segments' | 'full-text' | 'requirements'

interface DocumentContentModalProps {
  isOpen: boolean
  content: DocumentContentResponse | null
  targetPage: number | null
  isLoading: boolean
  error: string | null
  isMutating: boolean
  onClose: () => void
  onRetryLoad: () => void
  onReprocess: (documentId: string) => Promise<void>
}

/**
 * Accessible slide-over viewer presenting extracted text, page/section segments,
 * OCR/failure explanations, and source-attributed requirements without private storage info.
 */
export function DocumentContentModal({
  isOpen,
  content,
  targetPage,
  isLoading,
  error,
  isMutating,
  onClose,
  onRetryLoad,
  onReprocess,
}: DocumentContentModalProps) {
  const [activeTab, setActiveTab] = useState<ViewerTab>('segments')
  const [selectedSegmentIdx, setSelectedSegmentIdx] = useState(0)

  useEffect(() => {
    if (!isOpen) {
      return
    }
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
      }
    }
    window.addEventListener('keydown', handleEscape)
    return () => window.removeEventListener('keydown', handleEscape)
  }, [isOpen, onClose])

  if (!isOpen) {
    return null
  }

  const doc = content?.document ?? null
  const segments = content?.page_segments ?? []
  const attributed = content?.attributed_requirements ?? []
  const statusMeta = doc ? DOCUMENT_STATUS_META[doc.extraction_status] : null

  const matchedTargetIdx =
    targetPage !== null && segments.length > 0
      ? segments.findIndex((seg) => seg.page === targetPage)
      : -1
  const effectiveIdx =
    matchedTargetIdx >= 0 && selectedSegmentIdx === 0
      ? matchedTargetIdx
      : Math.min(selectedSegmentIdx, Math.max(0, segments.length - 1))
  const currentSegment = segments[effectiveIdx] ?? null

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-ink/35 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="document-content-viewer-title"
      onClick={onClose}
    >
      <div
        className="flex h-full w-full max-w-[920px] flex-col overflow-hidden border-l border-outline bg-cream shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        {/* Header */}
        <header className="flex flex-col gap-3 border-b border-outline bg-ivory px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex size-7 items-center justify-center rounded-[8px] bg-sidebar text-champagne">
                <FileText className="size-4" aria-hidden="true" />
              </span>
              <h2
                id="document-content-viewer-title"
                className="min-w-0 break-words text-[16px] font-semibold tracking-tight text-ink"
              >
                {doc ? doc.filename : 'Extracted Document Content'}
              </h2>
              {doc && statusMeta ? (
                <span className="rounded-[4px] border border-outline bg-cream px-2 py-0.5 text-[11px] font-medium text-ink">
                  {doc.file_format} · {statusMeta.label}
                </span>
              ) : null}
            </div>
            {doc ? (
              <p className="font-mono text-[11px] text-ink-muted tabular-nums">
                {formatFileSizeBytes(doc.file_size_bytes)}
                {doc.page_count !== null ? ` · ${doc.page_count} page(s)` : ''}
                {` · ${doc.extracted_char_count.toLocaleString()} chars · Uploaded ${formatDocumentTimestamp(doc.created_at)}`}
              </p>
            ) : null}
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close document viewer"
            className="inline-flex size-8 shrink-0 items-center justify-center self-end rounded-[8px] border border-outline bg-ivory text-ink-muted transition-colors hover:bg-cream hover:text-ink sm:self-auto"
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </header>

        {/* Tabs */}
        {doc && !isLoading && !error ? (
          <div className="border-b border-outline bg-ivory/80 px-4 py-2.5 sm:px-6">
            <div
              role="tablist"
              aria-label="Document inspection views"
              className="inline-flex flex-wrap gap-1 rounded-[8px] border border-outline bg-cream p-0.5"
            >
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'segments'}
                onClick={() => setActiveTab('segments')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-[6px] px-3 py-1.5 text-[12px] font-medium transition-colors',
                  activeTab === 'segments'
                    ? 'bg-sidebar text-ivory'
                    : 'text-ink-muted hover:text-ink',
                )}
              >
                <BookOpen className="size-3.5" aria-hidden="true" />
                <span>Segments ({segments.length})</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'full-text'}
                onClick={() => setActiveTab('full-text')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-[6px] px-3 py-1.5 text-[12px] font-medium transition-colors',
                  activeTab === 'full-text'
                    ? 'bg-sidebar text-ivory'
                    : 'text-ink-muted hover:text-ink',
                )}
              >
                <FileText className="size-3.5" aria-hidden="true" />
                <span>Full Text</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'requirements'}
                onClick={() => setActiveTab('requirements')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-[6px] px-3 py-1.5 text-[12px] font-medium transition-colors',
                  activeTab === 'requirements'
                    ? 'bg-sidebar text-ivory'
                    : 'text-ink-muted hover:text-ink',
                )}
              >
                <ListChecks className="size-3.5" aria-hidden="true" />
                <span>Attributed Requirements ({attributed.length})</span>
              </button>
            </div>
          </div>
        ) : null}

        {/* Body */}
        <div className="flex-1 overflow-y-auto overflow-x-hidden p-4 sm:p-6">
          {isLoading ? (
            <div className="space-y-3" aria-busy="true">
              <div className="h-12 animate-pulse rounded-[10px] bg-cream-low" />
              <div className="h-56 animate-pulse rounded-[12px] bg-cream-low" />
            </div>
          ) : error ? (
            <div className="space-y-3 rounded-[12px] border border-crimson/30 bg-crimson-bg p-5">
              <div className="flex items-start gap-2.5 text-crimson-fg">
                <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <p className="text-[13px] font-medium">{error}</p>
              </div>
              <button
                type="button"
                onClick={onRetryLoad}
                className="rounded-[8px] border border-crimson/30 bg-ivory px-3 py-1.5 text-[12px] font-medium text-crimson-fg hover:bg-cream"
              >
                Retry
              </button>
            </div>
          ) : doc && doc.extraction_status === 'OCR_REQUIRED' ? (
            <div className="space-y-4 rounded-[12px] border border-terracotta/30 bg-terracotta-bg/70 p-5">
              <div className="flex items-start gap-3 text-terracotta-fg">
                <ScanSearch className="mt-0.5 size-5 shrink-0" aria-hidden="true" />
                <div className="space-y-1.5">
                  <h3 className="text-[15px] font-semibold">OCR Required — Scanned PDF</h3>
                  <p className="text-[13px] leading-[1.5]">
                    {doc.error_message ||
                      'No selectable text was found in this PDF. BriefReady did not extract or fabricate text from scanned page images.'}
                  </p>
                  <p className="text-[12px]">
                    Run OCR externally to embed selectable text and re-upload, or retry processing if the file was updated.
                  </p>
                </div>
              </div>
              <div>
                <button
                  type="button"
                  disabled={isMutating}
                  onClick={() => void onReprocess(doc.id)}
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-terracotta/30 bg-ivory px-3.5 py-2 text-[12px] font-medium text-terracotta-fg hover:bg-cream disabled:opacity-50"
                >
                  <RotateCcw className="size-3.5" aria-hidden="true" />
                  <span>{isMutating ? 'Reprocessing…' : 'Reprocess Document'}</span>
                </button>
              </div>
            </div>
          ) : doc &&
            (doc.extraction_status === 'FAILED' || doc.extraction_status === 'UNSUPPORTED') ? (
            <div className="space-y-4 rounded-[12px] border border-crimson/30 bg-crimson-bg/70 p-5">
              <div className="flex items-start gap-3 text-crimson-fg">
                <AlertTriangle className="mt-0.5 size-5 shrink-0" aria-hidden="true" />
                <div className="space-y-1.5">
                  <h3 className="text-[15px] font-semibold">
                    Extraction {statusMeta?.label ?? 'Failed'}
                  </h3>
                  <p className="text-[13px] leading-[1.5]">
                    {doc.error_message || 'Text could not be extracted from this document.'}
                  </p>
                  {doc.error_code ? (
                    <p className="font-mono text-[11px]">Code: {doc.error_code}</p>
                  ) : null}
                </div>
              </div>
              {statusMeta?.canReprocess ? (
                <button
                  type="button"
                  disabled={isMutating}
                  onClick={() => void onReprocess(doc.id)}
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-crimson/30 bg-ivory px-3.5 py-2 text-[12px] font-medium text-crimson-fg hover:bg-cream disabled:opacity-50"
                >
                  <RotateCcw className="size-3.5" aria-hidden="true" />
                  <span>{isMutating ? 'Reprocessing…' : 'Retry Extraction'}</span>
                </button>
              ) : null}
            </div>
          ) : content && activeTab === 'segments' ? (
            segments.length === 0 ? (
              <p className="rounded-[10px] border border-outline bg-ivory p-5 text-[13px] text-ink-muted">
                No structured segments recorded for this document.
              </p>
            ) : (
              <div className="flex flex-col gap-4 lg:flex-row">
                <nav
                  aria-label="Document pages and sections"
                  className="flex w-full shrink-0 gap-1.5 overflow-x-auto pb-1 lg:w-[220px] lg:flex-col lg:overflow-x-visible"
                >
                  {segments.map((seg, idx) => {
                    const isSelected = idx === effectiveIdx
                    const isRequestedTarget = targetPage !== null && seg.page === targetPage
                    return (
                      <button
                        key={`${seg.page}-${seg.label}-${idx}`}
                        type="button"
                        onClick={() => setSelectedSegmentIdx(idx)}
                        className={cn(
                          'shrink-0 rounded-[8px] border px-3 py-2 text-left text-[12px] transition-colors lg:w-full',
                          isSelected
                            ? 'border-champagne bg-ivory font-semibold text-ink shadow-sm'
                            : 'border-outline bg-ivory-high text-ink-muted hover:border-champagne/60 hover:text-ink',
                        )}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate">{seg.label}</span>
                          {isRequestedTarget ? (
                            <span className="rounded bg-champagne-soft px-1.5 py-0.5 text-[10px] font-semibold text-ink">
                              Cited
                            </span>
                          ) : null}
                        </div>
                        <span className="mt-0.5 block font-mono text-[10px] text-ink-muted tabular-nums">
                          {seg.char_count.toLocaleString()} chars
                        </span>
                      </button>
                    )
                  })}
                </nav>

                {currentSegment ? (
                  <article className="min-w-0 flex-1 rounded-[12px] border border-outline bg-ivory p-5">
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-outline-soft pb-2.5">
                      <h3 className="text-[14px] font-semibold text-ink">
                        {currentSegment.label}
                      </h3>
                      <span className="font-mono text-[11px] text-ink-muted tabular-nums">
                        {doc?.file_format === 'PDF' ? `Page ${currentSegment.page} · ` : ''}
                        {currentSegment.char_count.toLocaleString()} chars
                      </span>
                    </div>
                    <div className="whitespace-pre-line break-words text-[14px] leading-[1.65] text-ink">
                      {currentSegment.text}
                    </div>
                  </article>
                ) : null}
              </div>
            )
          ) : content && activeTab === 'full-text' ? (
            <article className="rounded-[12px] border border-outline bg-ivory p-5">
              <h3 className="mb-3 border-b border-outline-soft pb-2.5 text-[14px] font-semibold text-ink">
                Full Extracted Text
              </h3>
              {content.extracted_text ? (
                <div className="whitespace-pre-line break-words text-[14px] leading-[1.65] text-ink">
                  {content.extracted_text}
                </div>
              ) : (
                <p className="text-[13px] text-ink-muted">No extracted text available.</p>
              )}
            </article>
          ) : (
            <div className="space-y-3">
              {attributed.length === 0 ? (
                <div className="rounded-[12px] border border-outline bg-ivory p-6 text-center">
                  <p className="text-[13px] font-medium text-ink">
                    No requirements attributed to this document in the current analysis run
                  </p>
                  <p className="mt-1 text-[12px] text-ink-muted">
                    Run Analyze with Documents after extraction completes to generate source-attributed requirements.
                  </p>
                </div>
              ) : (
                attributed.map((req) => (
                  <article
                    key={req.id}
                    className="space-y-2 rounded-[10px] border border-outline bg-ivory p-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[12px] font-medium text-ink-muted">
                          {req.id}
                        </span>
                        <h4 className="text-[14px] font-semibold text-ink">{req.title}</h4>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {req.source_page ? (
                          <span className="rounded-[4px] border border-champagne/60 bg-champagne-soft px-2 py-0.5 font-mono text-[11px] font-medium text-ink">
                            Page {req.source_page}
                          </span>
                        ) : null}
                        <span className="rounded-[4px] border border-outline bg-cream px-2 py-0.5 text-[11px] font-medium text-ink-muted">
                          {req.status}
                        </span>
                      </div>
                    </div>
                    <p className="text-[13px] leading-[1.5] text-ink-muted">{req.description}</p>
                    {req.source_text ? (
                      <blockquote className="rounded-[6px] border-l-2 border-champagne bg-ivory-high px-3 py-2 text-[12px] italic text-ink-muted">
                        &ldquo;{req.source_text}&rdquo;
                      </blockquote>
                    ) : null}
                  </article>
                ))
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
