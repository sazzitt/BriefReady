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
    <section className="br-fade-in mx-auto max-w-2xl rounded-[26px] border border-outline/80 bg-ivory/95 p-10 text-center shadow-[0_12px_36px_rgba(23,23,23,0.06)] sm:p-12">
      <div className="mx-auto flex size-12 items-center justify-center rounded-full border border-champagne/50 bg-champagne-soft text-ink">
        <FileText className="size-5" aria-hidden="true" />
      </div>
      <h2 className="font-editorial mt-5 text-[28px] font-medium leading-tight tracking-[-0.02em] text-ink">{title}</h2>
      <p className="mx-auto mt-1.5 max-w-md text-[14px] leading-relaxed text-ink-muted">
        {description}
      </p>
      <button
        type="button"
        onClick={onGoToRequest}
        className="mt-6 inline-flex items-center justify-center rounded-full bg-primary px-6 py-2.5 text-[13px] font-medium text-ivory shadow-[0_6px_18px_rgba(23,23,23,0.15)] transition-all hover:-translate-y-0.5 hover:bg-sidebar-surface"
      >
        Go to Project Request
      </button>
    </section>
  )
}
