import { FileText } from 'lucide-react'
import { Button } from '@/components/ui/button'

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
    <section className="rounded-xl border border-dashed border-border bg-card p-8 text-center shadow-2xs">
      <div className="mx-auto flex size-10 items-center justify-center rounded-full bg-muted text-muted-foreground">
        <FileText className="size-5" aria-hidden="true" />
      </div>
      <h2 className="mt-4 text-lg font-semibold text-foreground">{title}</h2>
      <p className="mx-auto mt-1.5 max-w-md text-sm text-muted-foreground">
        {description}
      </p>
      <Button type="button" className="mt-5" onClick={onGoToRequest}>
        Go to Project Request
      </Button>
    </section>
  )
}
