import { useState, type FormEvent } from 'react'
import { Loader2, Sparkles, Zap } from 'lucide-react'

interface RequestInputViewProps {
  initialText?: string
  initialContext?: string | null
  activeProjectId?: string | null
  isGenerating: boolean
  onSubmitNew: (payload: { original_text: string; project_context: string | null }) => Promise<void>
  onRegenerateExisting?: (payload: {
    original_text: string
    project_context: string | null
  }) => Promise<void>
}

const SAMPLE_REQUEST =
  'We need a client portal for our B2B design agency where customers can log in with email and password, upload project assets, review deliverables, and track launch milestones. It should feel fast and mobile-friendly. Our budget is around $12,000, and we want to launch next month.'
const SAMPLE_CONTEXT = 'B2B agency client onboarding web application'

export function RequestInputView({
  initialText = '',
  initialContext = null,
  activeProjectId = null,
  isGenerating,
  onSubmitNew,
  onRegenerateExisting,
}: RequestInputViewProps) {
  const [originalText, setOriginalText] = useState(initialText)
  const [projectContext, setProjectContext] = useState(initialContext ?? '')
  const [validationError, setValidationError] = useState<string | null>(null)

  async function submitRequest(updateCurrent: boolean) {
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
      await onRegenerateExisting(payload)
      return
    }
    await onSubmitNew(payload)
  }

  function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void submitRequest(false)
  }

  function handleLoadSample() {
    setOriginalText(SAMPLE_REQUEST)
    setProjectContext(SAMPLE_CONTEXT)
    setValidationError(null)
  }

  return (
    <section
      aria-labelledby="request-input-heading"
      className="flex flex-col gap-6 rounded-[14px] border border-outline bg-ivory/90 p-6 shadow-[0_4px_24px_rgba(23,23,23,0.05)] backdrop-blur-md lg:p-8"
    >
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
        <div className="flex max-w-prose flex-col gap-1">
          <h1
            id="request-input-heading"
            className="text-[24px] font-semibold leading-[32px] tracking-[-0.4px] text-ink text-balance"
          >
            Client Request Input
          </h1>
          <p className="text-[14px] leading-[20px] text-ink-muted text-pretty">
            Paste an unstructured email, meeting note, or client message to extract requirements,
            surface gaps, and build an actionable project brief.
          </p>
        </div>

        <button
          type="button"
          disabled={isGenerating}
          onClick={handleLoadSample}
          className="inline-flex shrink-0 items-center justify-center gap-2 rounded-[8px] border border-outline bg-ivory-high px-4 py-2 text-[13px] font-medium text-ink transition-colors hover:bg-cream-low focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-60"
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
            className="w-full resize-y rounded-[8px] border border-outline bg-ivory p-4 text-[14px] leading-[20px] text-ink placeholder:text-ink-muted/70 transition-colors focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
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
            className="w-full rounded-[8px] border border-outline bg-ivory px-4 py-2.5 text-[14px] leading-[20px] text-ink placeholder:text-ink-muted/70 transition-colors focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
          />
        </label>

        {validationError ? (
          <p role="alert" className="text-[13px] font-medium text-crimson">
            {validationError}
          </p>
        ) : null}

        <div className="flex flex-col justify-between gap-4 border-t border-outline-soft pt-4 sm:flex-row sm:items-center">
          <span className="text-[13px] text-ink-muted">
            Extracts requirements, deliverables, and open questions automatically.
          </span>

          <div className="flex flex-wrap items-center gap-2.5">
            {activeProjectId && onRegenerateExisting ? (
              <button
                type="button"
                disabled={isGenerating}
                onClick={() => {
                  void submitRequest(true)
                }}
                className="inline-flex items-center justify-center rounded-[8px] border border-outline bg-ivory px-4 py-2.5 text-[13px] font-medium text-ink transition-colors hover:bg-cream-low disabled:opacity-60"
              >
                Update Current Project
              </button>
            ) : null}

            <button
              type="submit"
              disabled={isGenerating}
              className="inline-flex shrink-0 items-center justify-center gap-2 rounded-[8px] bg-primary px-6 py-2.5 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-cream disabled:opacity-60"
            >
              {isGenerating ? (
                <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
              ) : (
                <Sparkles className="size-4 text-champagne" aria-hidden="true" />
              )}
              <span>
                {isGenerating
                  ? 'Analyzing & generating...'
                  : activeProjectId
                    ? 'Analyze as New Project'
                    : 'Analyze & Generate Plan'}
              </span>
            </button>
          </div>
        </div>
      </form>
    </section>
  )
}
