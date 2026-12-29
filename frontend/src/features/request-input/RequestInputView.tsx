import { useRef, useState, type FormEvent } from 'react'
import { FileText, Loader2, Sparkles, Zap } from 'lucide-react'
import { DocumentUploadDropzone } from '@/features/documents/DocumentUploadDropzone'
import { AnalysisProgressCard } from '@/features/request-input/AnalysisProgressCard'
import type { DocumentUploadItemState } from '@/hooks/useProjectDocuments'
import {
  createIdleAnalysisProgress,
  getAnalysisStageLabel,
  type AnalysisProgressState,
} from '@/lib/analysis-progress'
import {
  DOCUMENT_STATUS_META,
  MAX_DOCUMENT_FILE_SIZE_BYTES,
  MAX_DOCUMENTS_PER_PROJECT,
  validateDocumentFileCandidate,
} from '@/lib/document-helpers'
import type { DocumentSummary } from '@/types'

interface RequestInputViewProps {
  initialText?: string
  initialContext?: string | null
  activeProjectId?: string | null
  primaryUpdateLabel?: string
  isGenerating: boolean
  analysisProgress?: AnalysisProgressState
  documents?: DocumentSummary[]
  uploadItems?: DocumentUploadItemState[]
  uploadBannerError?: string | null
  uploadBannerNotice?: string | null
  onClearUploadFeedback?: () => void
  onDismissAnalysisFailure?: () => void
  onUploadExistingFiles?: (files: File[]) => Promise<void>
  onInspectDocument?: (documentId: string) => void
  onSubmitNew: (
    payload: { original_text: string; project_context: string | null },
    stagedFiles?: File[],
  ) => Promise<boolean>
  onRegenerateExisting?: (payload: {
    original_text: string
    project_context: string | null
  }) => Promise<boolean>
}

const SAMPLE_REQUEST =
  'We need a client portal for our B2B design agency where customers can log in with email and password, upload project assets, review deliverables, and track launch milestones. It should feel fast and mobile-friendly. Our budget is around $12,000, and we want to launch next month.'
const SAMPLE_CONTEXT = 'B2B agency client onboarding web application'

export function RequestInputView({
  initialText = '',
  initialContext = null,
  activeProjectId = null,
  primaryUpdateLabel,
  isGenerating,
  analysisProgress = createIdleAnalysisProgress(),
  documents = [],
  uploadItems = [],
  uploadBannerError = null,
  uploadBannerNotice = null,
  onClearUploadFeedback,
  onDismissAnalysisFailure,
  onUploadExistingFiles,
  onInspectDocument,
  onSubmitNew,
  onRegenerateExisting,
}: RequestInputViewProps) {
  const [originalText, setOriginalText] = useState(initialText)
  const [projectContext, setProjectContext] = useState(initialContext ?? '')
  const [validationError, setValidationError] = useState<string | null>(null)
  const [stagedFiles, setStagedFiles] = useState<File[]>([])
  const [stagedUploadError, setStagedUploadError] = useState<string | null>(null)
  const lastSubmitModeRef = useRef<'new' | 'update'>('new')

  function handleSelectStagedFiles(picked: File[]) {
    setStagedUploadError(null)
    const next = [...stagedFiles]
    for (const file of picked) {
      if (next.length >= MAX_DOCUMENTS_PER_PROJECT) {
        setStagedUploadError(
          `Maximum of ${MAX_DOCUMENTS_PER_PROJECT} documents can be staged per project.`,
        )
        break
      }
      const check = validateDocumentFileCandidate(file, MAX_DOCUMENT_FILE_SIZE_BYTES)
      if (!check.valid) {
        setStagedUploadError(check.error)
        continue
      }
      const isDup = next.some((item) => item.name === file.name && item.size === file.size)
      if (isDup) {
        setStagedUploadError(`"${file.name}" is already staged for upload.`)
        continue
      }
      next.push(file)
    }
    setStagedFiles(next)
  }

  async function submitRequest(updateCurrent: boolean) {
    if (isGenerating) {
      return
    }
    const trimmedText = originalText.trim()
    if (!trimmedText) {
      setValidationError('Please enter a client request before analyzing.')
      return
    }
    if (trimmedText.length > 20000) {
      setValidationError('Client request must be 20,000 characters or fewer.')
      return
    }
    const trimmedContext = projectContext.trim()
    if (trimmedContext.length > 5000) {
      setValidationError('Project context must be 5,000 characters or fewer.')
      return
    }
    setValidationError(null)
    const payload = {
      original_text: trimmedText,
      project_context: trimmedContext ? trimmedContext : null,
    }
    if (updateCurrent && activeProjectId && onRegenerateExisting) {
      lastSubmitModeRef.current = 'update'
      await onRegenerateExisting(payload)
      return
    }
    lastSubmitModeRef.current = 'new'
    setStagedUploadError(null)
    const completedCleanly = await onSubmitNew(payload, stagedFiles)
    if (completedCleanly) {
      setStagedFiles([])
    }
  }

  function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const shouldUpdateActiveWithDocs = Boolean(
      activeProjectId && onRegenerateExisting && documents.length > 0,
    )
    void submitRequest(shouldUpdateActiveWithDocs)
  }

  function handleLoadSample() {
    setOriginalText(SAMPLE_REQUEST)
    setProjectContext(SAMPLE_CONTEXT)
    setValidationError(null)
  }

  return (
    <section
      aria-labelledby="request-input-heading"
      className="br-fade-in flex min-w-0 flex-col gap-6 rounded-[26px] border border-outline/80 bg-ivory/95 p-5 shadow-[0_12px_36px_rgba(23,23,23,0.06)] backdrop-blur-md sm:p-7 lg:p-9"
    >
      <div className="flex min-w-0 flex-col justify-between gap-4 sm:flex-row sm:items-start">
        <div className="flex min-w-0 max-w-prose flex-col gap-1">
          <h1
            id="request-input-heading"
            className="font-editorial break-words text-[28px] font-medium leading-[1.12] tracking-[-0.02em] text-ink text-balance sm:text-[34px]"
          >
            Client Request Input
          </h1>
          <p className="text-[14px] leading-[1.6] text-ink-muted text-pretty">
            Paste an unstructured email, meeting note, or client message to extract requirements,
            surface gaps, and build an actionable project brief.
          </p>
        </div>

        <button
          type="button"
          disabled={isGenerating}
          onClick={handleLoadSample}
          className="inline-flex shrink-0 items-center justify-center gap-2 rounded-full border border-outline bg-ivory-high/90 px-4 py-2 text-[13px] font-medium text-ink shadow-[0_2px_10px_rgba(23,23,23,0.04)] transition-all hover:-translate-y-0.5 hover:border-champagne/70 hover:bg-ivory focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-60"
        >
          <Zap className="size-4 text-terracotta" aria-hidden="true" />
          <span>Load sample request</span>
        </button>
      </div>

      <form onSubmit={handleFormSubmit} className="flex flex-col gap-6">
        <label className="flex flex-col gap-2">
          <span className="flex items-center justify-between gap-2">
            <span className="text-[13px] font-medium text-ink">
              Original Client Request <span className="text-crimson">*</span>
            </span>
            <span className="font-mono text-[12px] font-medium text-ink-muted tabular-nums">
              {originalText.length.toLocaleString()} / 20,000
            </span>
          </span>
          <textarea
            id="client-request-text"
            rows={9}
            maxLength={20000}
            value={originalText}
            onChange={(e) => setOriginalText(e.target.value)}
            disabled={isGenerating}
            placeholder="Paste raw client emails, chat threads, or discovery call notes..."
            className="w-full resize-y rounded-[16px] border border-outline/85 bg-ivory-high/65 p-4 text-[14px] leading-[20px] text-ink placeholder:text-ink-muted/70 transition-all focus:border-champagne focus:bg-ivory focus:outline-none focus:ring-2 focus:ring-champagne/25 disabled:opacity-60 sm:p-5"
          />
        </label>

        <label className="flex flex-col gap-2">
          <span className="flex items-center justify-between gap-2">
            <span className="text-[13px] font-medium text-ink">
              Project Context (optional)
            </span>
            <span className="font-mono text-[12px] font-medium text-ink-muted tabular-nums">
              {projectContext.length.toLocaleString()} / 5,000
            </span>
          </span>
          <input
            id="project-context-input"
            type="text"
            maxLength={5000}
            value={projectContext}
            onChange={(e) => setProjectContext(e.target.value)}
            disabled={isGenerating}
            placeholder="e.g. B2B SaaS web app, regulated healthcare portal, existing Shopify store"
            className="w-full rounded-[16px] border border-outline/85 bg-ivory-high/65 px-4 py-3 text-[14px] leading-[20px] text-ink placeholder:text-ink-muted/70 transition-all focus:border-champagne focus:bg-ivory focus:outline-none focus:ring-2 focus:ring-champagne/25 disabled:opacity-60"
          />
        </label>

        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[13px] font-medium text-ink">
              Client Supporting Documents (optional · PDF / DOCX)
            </span>
            {activeProjectId && documents.length > 0 ? (
              <span className="text-[12px] text-ink-muted">
                {documents.filter((d) => d.extraction_status === 'COMPLETED').length} ready for analysis
              </span>
            ) : null}
          </div>

          {activeProjectId && onUploadExistingFiles ? (
            <div className="space-y-2.5">
              <DocumentUploadDropzone
                disabled={isGenerating}
                existingCount={documents.length}
                uploadItems={uploadItems}
                bannerError={uploadBannerError}
                bannerNotice={uploadBannerNotice}
                onClearFeedback={onClearUploadFeedback}
                onFilesSelected={onUploadExistingFiles}
                compact
              />
              {documents.length > 0 ? (
                <div className="flex flex-wrap gap-1.5">
                  {documents.map((doc) => {
                    const meta = DOCUMENT_STATUS_META[doc.extraction_status]
                    return (
                      <button
                        key={doc.id}
                        type="button"
                        onClick={() => onInspectDocument?.(doc.id)}
                        className="inline-flex items-center gap-1.5 rounded-full border border-outline bg-ivory-high px-3 py-1 text-[11px] font-medium text-ink transition-colors hover:border-champagne"
                      >
                        <FileText className="size-3 text-terracotta" aria-hidden="true" />
                        <span className="max-w-[180px] truncate">{doc.filename}</span>
                        <span className="text-ink-muted">· {meta.label}</span>
                      </button>
                    )
                  })}
                </div>
              ) : null}
            </div>
          ) : (
            <DocumentUploadDropzone
              disabled={isGenerating}
              existingCount={stagedFiles.length}
              bannerError={stagedUploadError}
              onClearFeedback={() => setStagedUploadError(null)}
              onFilesSelected={handleSelectStagedFiles}
              stagedFiles={stagedFiles}
              onRemoveStagedFile={(idx) =>
                setStagedFiles((prev) => prev.filter((_, i) => i !== idx))
              }
              compact
            />
          )}
        </div>

        {validationError ? (
          <p role="alert" className="text-[13px] font-medium text-crimson">
            {validationError}
          </p>
        ) : null}

        <div className="flex flex-col justify-between gap-4 border-t border-outline-soft/80 pt-5 sm:flex-row sm:items-center">
          <span className="text-[13px] text-ink-muted">
            Extracts requirements, deliverables, and open questions automatically.
          </span>

          <div className="flex flex-wrap items-center gap-2.5">
            {activeProjectId && onRegenerateExisting ? (
              documents.length > 0 ? (
                <>
                  <button
                    type="button"
                    disabled={isGenerating}
                    onClick={() => {
                      void submitRequest(false)
                    }}
                    className="inline-flex items-center justify-center rounded-full border border-outline bg-ivory px-4 py-2.5 text-[13px] font-medium text-ink transition-colors hover:border-champagne/70 hover:bg-ivory-high disabled:opacity-60"
                  >
                    Analyze as New Project
                  </button>
                  <button
                    type="submit"
                    disabled={isGenerating}
                    className="inline-flex max-w-full items-center justify-center gap-2 rounded-full bg-primary px-5 py-2.5 text-[13px] font-medium text-ivory shadow-[0_6px_20px_rgba(23,23,23,0.16)] transition-all hover:-translate-y-0.5 hover:bg-sidebar-surface active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-cream disabled:opacity-60 sm:px-6"
                  >
                    {isGenerating ? (
                      <Loader2
                        className="size-4 animate-spin motion-reduce:animate-none text-champagne"
                        aria-hidden="true"
                      />
                    ) : (
                      <Sparkles className="size-4 text-champagne" aria-hidden="true" />
                    )}
                    <span>
                      {isGenerating
                        ? `${getAnalysisStageLabel(analysisProgress.activeStageId)}...`
                        : (primaryUpdateLabel ?? 'Update & Analyze with Documents')}
                    </span>
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    disabled={isGenerating}
                    onClick={() => {
                      void submitRequest(true)
                    }}
                    className="inline-flex items-center justify-center rounded-full border border-outline bg-ivory px-4 py-2.5 text-[13px] font-medium text-ink transition-colors hover:border-champagne/70 hover:bg-ivory-high disabled:opacity-60"
                  >
                    Update Current Project
                  </button>
                  <button
                    type="submit"
                    disabled={isGenerating}
                    className="inline-flex max-w-full items-center justify-center gap-2 rounded-full bg-primary px-5 py-2.5 text-[13px] font-medium text-ivory shadow-[0_6px_20px_rgba(23,23,23,0.16)] transition-all hover:-translate-y-0.5 hover:bg-sidebar-surface active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-cream disabled:opacity-60 sm:px-6"
                  >
                    {isGenerating ? (
                      <Loader2
                        className="size-4 animate-spin motion-reduce:animate-none text-champagne"
                        aria-hidden="true"
                      />
                    ) : (
                      <Sparkles className="size-4 text-champagne" aria-hidden="true" />
                    )}
                    <span>
                      {isGenerating
                        ? `${getAnalysisStageLabel(analysisProgress.activeStageId)}...`
                        : 'Analyze as New Project'}
                    </span>
                  </button>
                </>
              )
            ) : (
              <button
                type="submit"
                disabled={isGenerating}
                className="inline-flex max-w-full items-center justify-center gap-2 rounded-full bg-primary px-5 py-2.5 text-[13px] font-medium text-ivory shadow-[0_6px_20px_rgba(23,23,23,0.16)] transition-all hover:-translate-y-0.5 hover:bg-sidebar-surface active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-cream disabled:opacity-60 sm:px-6"
              >
                {isGenerating ? (
                  <Loader2
                    className="size-4 animate-spin motion-reduce:animate-none text-champagne"
                    aria-hidden="true"
                  />
                ) : (
                  <Sparkles className="size-4 text-champagne" aria-hidden="true" />
                )}
                <span>
                  {isGenerating
                    ? `${getAnalysisStageLabel(analysisProgress.activeStageId)}...`
                    : 'Analyze & Generate Plan'}
                </span>
              </button>
            )}
          </div>
        </div>

        <AnalysisProgressCard
          progress={analysisProgress}
          isRetrying={isGenerating}
          onRetry={() => {
            const shouldUpdate =
              Boolean(activeProjectId && onRegenerateExisting) &&
              (lastSubmitModeRef.current === 'update' || documents.length > 0)
            void submitRequest(shouldUpdate)
          }}
          onDismissFailure={onDismissAnalysisFailure}
        />
      </form>
    </section>
  )
}
