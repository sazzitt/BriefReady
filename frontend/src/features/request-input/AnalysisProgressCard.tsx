import { AlertCircle, CheckCircle2, Circle, Loader2, RotateCcw } from 'lucide-react'
import {
  getAnalysisStagesForWorkflow,
  type AnalysisProgressState,
} from '@/lib/analysis-progress'
import { cn } from '@/lib/utils'

interface AnalysisProgressCardProps {
  progress: AnalysisProgressState
  isRetrying: boolean
  onRetry?: () => void
  onDismissFailure?: () => void
}

export function AnalysisProgressCard({
  progress,
  isRetrying,
  onRetry,
  onDismissFailure,
}: AnalysisProgressCardProps) {
  if (progress.status === 'idle' || progress.status === 'completed') {
    return null
  }

  const stages = getAnalysisStagesForWorkflow(progress.hasDocuments)
  const completedSet = new Set(progress.completedStages)
  const activeStage = stages.find((s) => s.id === progress.activeStageId) ?? null
  const isUploadingWithBytes =
    progress.status === 'running' &&
    progress.activeStageId === 'uploading_documents' &&
    progress.uploadDetail !== null &&
    progress.uploadDetail.bytePercent !== null

  const isFailed = progress.status === 'failed'

  return (
    <section
      aria-live={isFailed ? 'assertive' : 'polite'}
      aria-label="Project analysis progress"
      className={cn(
        'min-w-0 w-full overflow-hidden rounded-[18px] border p-4 sm:p-5 transition-colors shadow-[0_6px_22px_rgba(23,23,23,0.04)]',
        isFailed
          ? 'border-terracotta/45 bg-terracotta-bg/50'
          : 'border-champagne/45 bg-ivory-high',
      )}
    >
      <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
        <div className="flex items-center gap-2.5 min-w-0">
          {isFailed ? (
            <AlertCircle className="size-4 shrink-0 text-terracotta-fg" aria-hidden="true" />
          ) : (
            <Loader2
              className="size-4 shrink-0 animate-spin motion-reduce:animate-none text-champagne"
              aria-hidden="true"
            />
          )}
          <div className="min-w-0">
            <p className="truncate text-[13px] font-semibold text-ink">
              {isFailed
                ? `Stopped at: ${activeStage?.label ?? 'Analysis pipeline'}`
                : activeStage?.label ?? 'Running BriefReady pipeline'}
            </p>
            <p className="text-[12px] text-ink-muted">
              {isFailed
                ? progress.errorMessage || 'Analysis did not finish cleanly.'
                : progress.activeStageId === 'uploading_documents' && progress.uploadDetail
                  ? `Uploading ${progress.uploadDetail.filename} (${progress.uploadDetail.currentIndex} of ${progress.uploadDetail.totalFiles}) · ${progress.uploadDetail.bytePercent ?? 0}%`
                  : progress.activeStageId === 'extracting_documents' && progress.uploadDetail
                    ? `Extracting text from ${progress.uploadDetail.filename} (${progress.uploadDetail.currentIndex} of ${progress.uploadDetail.totalFiles})...`
                    : activeStage?.detail ?? 'Processing request...'}
            </p>
          </div>
        </div>

        <span className="shrink-0 font-mono text-[11px] font-medium text-ink-muted tabular-nums">
          {isFailed
            ? `After ${progress.elapsedSeconds}s`
            : `Elapsed ${progress.elapsedSeconds}s`}
        </span>
      </div>

      {/* Progress bar: real byte percentage ONLY during XHR file upload; honest indeterminate activity during AI pipeline */}
      {!isFailed ? (
        <div
          className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-cream-low"
          role="progressbar"
          aria-label={activeStage?.label ?? 'Analysis progress'}
          aria-valuemin={isUploadingWithBytes ? 0 : undefined}
          aria-valuemax={isUploadingWithBytes ? 100 : undefined}
          aria-valuenow={isUploadingWithBytes ? (progress.uploadDetail?.bytePercent ?? 0) : undefined}
        >
          {isUploadingWithBytes ? (
            <div
              className="h-full rounded-full bg-primary transition-[width] duration-200 motion-reduce:transition-none"
              style={{ width: `${progress.uploadDetail?.bytePercent ?? 0}%` }}
            />
          ) : (
            <div className="h-full w-2/5 rounded-full bg-champagne animate-pulse motion-reduce:animate-none" />
          )}
        </div>
      ) : null}

      <ol className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2">
        {stages.map((stage, idx) => {
          const isDone = completedSet.has(stage.id)
          const isActive = stage.id === progress.activeStageId && progress.status === 'running'
          const isFailedHere = stage.id === progress.activeStageId && isFailed
          return (
            <li
              key={stage.id}
              className={cn(
                'flex min-w-0 w-full items-center justify-between gap-2 rounded-[12px] border px-3 py-2 text-[12px]',
                isDone
                  ? 'border-olive/35 bg-olive-bg text-olive-fg'
                  : isActive
                    ? 'border-champagne bg-ivory text-ink font-medium shadow-[0_1px_6px_rgba(197,174,131,0.18)]'
                    : isFailedHere
                      ? 'border-terracotta/50 bg-ivory text-terracotta-fg font-medium'
                      : 'border-outline-soft bg-ivory/60 text-ink-muted',
              )}
            >
              <span className="flex min-w-0 flex-1 items-start gap-2">
                {isDone ? (
                  <CheckCircle2 className="mt-0.5 size-3.5 shrink-0 text-olive-fg" aria-hidden="true" />
                ) : isActive ? (
                  <Loader2
                    className="mt-0.5 size-3.5 shrink-0 animate-spin motion-reduce:animate-none text-champagne"
                    aria-hidden="true"
                  />
                ) : isFailedHere ? (
                  <AlertCircle
                    className="mt-0.5 size-3.5 shrink-0 text-terracotta-fg"
                    aria-hidden="true"
                  />
                ) : (
                  <Circle className="mt-0.5 size-3 shrink-0 text-outline" aria-hidden="true" />
                )}
                <span className="min-w-0 flex-1 break-words leading-snug">
                  {idx + 1}. {stage.label}
                </span>
              </span>
              <span className="shrink-0 text-[10px] uppercase tracking-wide opacity-80">
                {isDone
                  ? 'Done'
                  : isActive
                    ? 'Running'
                    : isFailedHere
                      ? 'Failed'
                      : 'Pending'}
              </span>
            </li>
          )
        })}
      </ol>

      {isFailed && onRetry ? (
        <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
          {onDismissFailure ? (
            <button
              type="button"
              disabled={isRetrying}
              onClick={onDismissFailure}
              className="rounded-full border border-outline bg-ivory px-3.5 py-1.5 text-[12px] font-medium text-ink-muted transition-colors hover:border-champagne/70 hover:text-ink disabled:opacity-60"
            >
              Dismiss
            </button>
          ) : null}
          <button
            type="button"
            disabled={isRetrying}
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 rounded-full bg-primary px-4 py-1.5 text-[12px] font-medium text-ivory shadow-[0_4px_14px_rgba(23,23,23,0.14)] transition-all hover:-translate-y-0.5 hover:bg-sidebar-surface disabled:opacity-60"
          >
            <RotateCcw className="size-3.5 text-champagne" aria-hidden="true" />
            <span>Retry Analysis</span>
          </button>
        </div>
      ) : null}
    </section>
  )
}
