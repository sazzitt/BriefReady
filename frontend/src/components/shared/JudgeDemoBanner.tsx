import { FileText, FolderOpen, Loader2, Sparkles } from 'lucide-react'

interface JudgeDemoBannerProps {
  isSampleLoaded: boolean
  hasSamplePdf: boolean
  hasGeneratedReport: boolean
  isLoadingSample: boolean
  isGenerating: boolean
  onLoadSampleProject: () => void
  onAnalyseSampleProject: () => void
}

export function JudgeDemoBanner({
  isSampleLoaded,
  hasSamplePdf,
  hasGeneratedReport,
  isLoadingSample,
  isGenerating,
  onLoadSampleProject,
  onAnalyseSampleProject,
}: JudgeDemoBannerProps) {
  return (
    <section
      aria-label="Judge Demo Evaluation Panel"
      className="flex min-w-0 flex-col justify-between gap-3 rounded-[14px] border border-champagne bg-ivory p-4 shadow-[0_2px_12px_rgba(23,23,23,0.04)] sm:flex-row sm:items-center sm:px-5 sm:py-4"
    >
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-[6px] border border-champagne bg-champagne-soft px-2 py-0.5 text-[11px] font-semibold text-ink">
            <Sparkles className="size-3 text-terracotta" aria-hidden="true" />
            Judge Demo Mode
          </span>
          {isSampleLoaded && hasSamplePdf ? (
            <span className="inline-flex items-center gap-1 text-[12px] font-medium text-olive-fg">
              <FileText className="size-3.5" aria-hidden="true" />
              ShopEase prompt + ShopEase_Project_Requirements.pdf ready
            </span>
          ) : null}
        </div>
        <p className="text-[13px] leading-snug text-ink-muted">
          {isSampleLoaded
            ? hasGeneratedReport
              ? 'ShopEase sample analysis is complete. Review Requirements, Clarifications, Project Brief, and Deliverables below or re-run analysis.'
              : 'ShopEase sample prompt and PDF specification are loaded. Click Analyse Sample Project to run the live AI pipeline.'
            : 'Load the preconfigured ShopEase e-commerce prompt and Requirements PDF into this isolated demo workspace.'}
        </p>
      </div>

      <div className="flex shrink-0 flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={isLoadingSample || isGenerating}
          onClick={onLoadSampleProject}
          className="inline-flex items-center justify-center gap-2 rounded-[8px] border border-outline bg-ivory-high px-4 py-2 text-[13px] font-medium text-ink transition-colors hover:bg-cream-low disabled:opacity-60"
        >
          {isLoadingSample ? (
            <Loader2 className="size-4 animate-spin text-terracotta" aria-hidden="true" />
          ) : (
            <FolderOpen className="size-4 text-terracotta" aria-hidden="true" />
          )}
          <span>{isLoadingSample ? 'Loading Sample...' : 'Load Sample Project'}</span>
        </button>

        {isSampleLoaded ? (
          <button
            type="button"
            disabled={isGenerating || isLoadingSample}
            onClick={onAnalyseSampleProject}
            className="inline-flex items-center justify-center gap-2 rounded-[8px] bg-primary px-4 py-2 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface disabled:opacity-60"
          >
            {isGenerating ? (
              <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
            ) : (
              <Sparkles className="size-4 text-champagne" aria-hidden="true" />
            )}
            <span>
              {isGenerating
                ? 'Analysing Sample...'
                : hasGeneratedReport
                  ? 'Re-analyse Sample Project'
                  : 'Analyse Sample Project'}
            </span>
          </button>
        ) : null}
      </div>
    </section>
  )
}
