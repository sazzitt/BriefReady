import { useState, type FormEvent } from 'react'
import { Loader2, Sparkles } from 'lucide-react'
import { Button } from '@/components/ui/button'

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
      className="rounded-xl border border-border bg-card p-6 text-card-foreground shadow-xs sm:p-8"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1
            id="request-input-heading"
            className="text-xl font-semibold tracking-tight text-foreground sm:text-2xl"
          >
            Client Request Input
          </h1>
          <p className="mt-1.5 text-sm text-muted-foreground">
            Paste an unstructured email, meeting note, or client message to extract requirements,
            surface gaps, and build an actionable project brief.
          </p>
        </div>

        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={isGenerating}
          onClick={handleLoadSample}
        >
          Load sample request
        </Button>
      </div>

      <form
        onSubmit={handleFormSubmit}
        className="mt-6 space-y-5"
      >
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="client-request-text" className="text-sm font-medium text-foreground">
              Original Client Request <span className="text-destructive">*</span>
            </label>
            <span className="text-xs text-muted-foreground">
              {originalText.length.toLocaleString()} / 20,000
            </span>
          </div>
          <textarea
            id="client-request-text"
            rows={7}
            value={originalText}
            onChange={(e) => setOriginalText(e.target.value)}
            disabled={isGenerating}
            placeholder="Paste raw client emails, chat threads, or discovery call notes..."
            className="w-full rounded-lg border border-input bg-background px-3.5 py-2.5 text-sm leading-relaxed text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-ring focus:ring-2 focus:ring-ring/20 disabled:opacity-60"
          />
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="project-context-input" className="text-sm font-medium text-foreground">
              Project Context (optional)
            </label>
            <span className="text-xs text-muted-foreground">
              {projectContext.length.toLocaleString()} / 5,000
            </span>
          </div>
          <input
            id="project-context-input"
            type="text"
            value={projectContext}
            onChange={(e) => setProjectContext(e.target.value)}
            disabled={isGenerating}
            placeholder="e.g. B2B SaaS web app, regulated healthcare portal, existing Shopify store"
            className="w-full rounded-lg border border-input bg-background px-3.5 py-2 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-ring focus:ring-2 focus:ring-ring/20 disabled:opacity-60"
          />
        </div>

        {validationError ? (
          <p role="alert" className="text-sm font-medium text-destructive">
            {validationError}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <Button type="submit" disabled={isGenerating}>
            {isGenerating ? (
              <Loader2 className="size-4 animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles className="size-4" aria-hidden="true" />
            )}
            <span>
              {isGenerating
                ? 'Analyzing & generating...'
                : activeProjectId
                  ? 'Analyze as New Project'
                  : 'Analyze & Generate Plan'}
            </span>
          </Button>

          {activeProjectId && onRegenerateExisting ? (
            <Button
              type="button"
              variant="outline"
              disabled={isGenerating}
              onClick={() => {
                void submitRequest(true)
              }}
            >
              Update Current Project
            </Button>
          ) : null}
        </div>
      </form>
    </section>
  )
}
