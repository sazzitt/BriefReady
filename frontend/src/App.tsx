import { CheckCircle2 } from 'lucide-react'
import { AppLayout } from '@/layouts/AppLayout'

export function App() {
  return (
    <AppLayout>
      <section
        aria-labelledby="workspace-heading"
        className="rounded-xl border border-border bg-card p-6 text-card-foreground shadow-xs sm:p-8"
      >
        <div className="inline-flex items-center gap-2 rounded-full border border-border bg-muted/60 px-3 py-1 text-xs font-medium text-foreground">
          <CheckCircle2
            className="size-3.5 text-emerald-600"
            aria-hidden="true"
          />
          <span>Workspace ready</span>
        </div>

        <h1
          id="workspace-heading"
          className="mt-4 text-2xl font-semibold tracking-tight text-foreground sm:text-3xl"
        >
          Your project workspace
        </h1>

        <p className="mt-2.5 max-w-2xl text-sm leading-relaxed text-muted-foreground sm:text-base">
          BriefReady helps turn unstructured client requests into clear,
          structured project briefs with classified requirements, deliverables
          checklists, and prioritized clarification questions.
        </p>
      </section>
    </AppLayout>
  )
}

export default App
