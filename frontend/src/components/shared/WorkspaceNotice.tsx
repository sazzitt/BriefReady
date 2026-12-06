import { AlertCircle, CheckCircle2, X } from 'lucide-react'
import { cn } from '@/lib/utils'

interface WorkspaceNoticeProps {
  variant: 'error' | 'info'
  message: string
  onDismiss?: () => void
}

export function WorkspaceNotice({
  variant,
  message,
  onDismiss,
}: WorkspaceNoticeProps) {
  const isError = variant === 'error'
  const Icon = isError ? AlertCircle : CheckCircle2

  return (
    <div
      role={isError ? 'alert' : 'status'}
      className={cn(
        'flex items-start justify-between gap-3 rounded-[10px] border px-4 py-3 text-[13px]',
        isError
          ? 'border-crimson/30 bg-crimson-bg text-crimson-fg'
          : 'border-olive/30 bg-olive-bg text-olive-fg',
      )}
    >
      <div className="flex items-start gap-2.5">
        <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        <p className="leading-relaxed">{message}</p>
      </div>
      {onDismiss ? (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss notification"
          className="inline-flex size-6 shrink-0 items-center justify-center rounded-[6px] opacity-75 transition-opacity hover:opacity-100"
        >
          <X className="size-3.5" aria-hidden="true" />
        </button>
      ) : null}
    </div>
  )
}
