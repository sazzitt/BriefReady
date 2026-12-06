import { FileText } from 'lucide-react'

interface EmptyWorkspaceStateProps {
  title: string
  description: string
  onGoToRequest: () => void
}

export function EmptyWorkspaceState({
  title,
  description,
  onGoToRequest,
}: EmptyWorkspaceStateProps) {
  return (
    <section className="mx-auto max-w-2xl rounded-[14px] border border-outline bg-ivory/90 p-10 text-center shadow-[0_2px_12px_rgba(23,23,23,0.04)]">
      <div className="mx-auto flex size-11 items-center justify-center rounded-[8px] border border-outline bg-ivory-high text-ink">
        <FileText className="size-5" aria-hidden="true" />
      </div>
      <h2 className="mt-4 text-[18px] font-semibold tracking-[-0.2px] text-ink">{title}</h2>
      <p className="mx-auto mt-1.5 max-w-md text-[14px] leading-relaxed text-ink-muted">
        {description}
      </p>
      <button
        type="button"
        onClick={onGoToRequest}
        className="mt-6 inline-flex items-center justify-center rounded-[8px] bg-primary px-5 py-2.5 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface"
      >
        Go to Project Request
      </button>
    </section>
  )
}
