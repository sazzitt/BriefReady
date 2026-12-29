import { AlertCircle, CheckCircle2, RotateCcw, X } from 'lucide-react'
import { cn } from '@/lib/utils'

interface WorkspaceNoticeProps {
  variant: 'error' | 'info'
  message: string
  onDismiss?: () => void
  onRetry?: () => void
  retryLabel?: string
}

export function WorkspaceNotice({
  variant,
  message,
  onDismiss,
  onRetry,
  retryLabel = 'Retry',
}: WorkspaceNoticeProps) {
  const isError = variant === 'error'
  const Icon = isError ? AlertCircle : CheckCircle2

  return (
    <div
      role={isError ? 'alert' : 'status'}
      className={cn(
        'br-fade-in flex items-start justify-between gap-3 rounded-[18px] border px-4 py-3 text-[13px] shadow-[0_6px_22px_rgba(23,23,23,0.04)]',
        isError
          ? 'border-crimson/30 bg-crimson-bg/95 text-crimson-fg'
          : 'border-olive/30 bg-olive-bg/95 text-olive-fg',
      )}
    >
      <div className="flex min-w-0 flex-1 items-start gap-2.5">
        <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        <p className="leading-relaxed">{message}</p>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {isError && onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 rounded-full border border-crimson/35 bg-ivory px-3 py-1 text-[12px] font-medium text-ink shadow-[0_2px_8px_rgba(23,23,23,0.05)] transition-colors hover:border-champagne hover:bg-ivory-high"
          >
            <RotateCcw className="size-3" aria-hidden="true" />
            <span>{retryLabel}</span>
          </button>
        ) : null}
        {onDismiss ? (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss notification"
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-full opacity-75 transition-opacity hover:bg-ivory/40 hover:opacity-100"
          >
            <X className="size-3.5" aria-hidden="true" />
          </button>
        ) : null}
      </div>
    </div>
  )
}
