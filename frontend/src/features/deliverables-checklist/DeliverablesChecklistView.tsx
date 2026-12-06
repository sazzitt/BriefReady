import { CheckSquare, Loader2, Square } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { PersistedDeliverableItem } from '@/types'

interface DeliverablesChecklistViewProps {
  deliverables: PersistedDeliverableItem[]
  mutatingIds: Set<string>
  onToggleCompleted: (deliverableDbId: string, nextCompleted: boolean) => Promise<void>
}

export function DeliverablesChecklistView({
  deliverables,
  mutatingIds,
  onToggleCompleted,
}: DeliverablesChecklistViewProps) {
  const completedCount = deliverables.filter((item) => item.completed).length
  const totalCount = deliverables.length
  const progressPercent = totalCount > 0 ? Math.round((completedCount / totalCount) * 100) : 0

  return (
    <section className="rounded-xl border border-border bg-card p-6 text-card-foreground shadow-xs sm:p-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground sm:text-2xl">
            Deliverables Checklist
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Actionable deliverables derived from confirmed scope and linked requirements.
          </p>
        </div>

        <div className="text-right">
          <p className="text-sm font-semibold text-foreground">
            {completedCount} of {totalCount} completed
          </p>
          <p className="text-xs text-muted-foreground">{progressPercent}% done</p>
        </div>
      </div>

      <div
        className="mt-4 h-2 w-full overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-valuenow={progressPercent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Deliverables completion progress"
      >
        <div
          className="h-full bg-primary transition-all duration-200"
          style={{ width: `${progressPercent}%` }}
        />
      </div>

      <ul className="mt-6 space-y-3">
        {deliverables.map((item) => {
          const isBusy = mutatingIds.has(item.db_id)
          return (
            <li
              key={item.db_id}
              className={cn(
                'rounded-lg border p-4 transition-colors',
                item.completed
                  ? 'border-emerald-500/30 bg-emerald-500/5'
                  : 'border-border bg-background',
              )}
            >
              <div className="flex items-start gap-3">
                <button
                  type="button"
                  role="checkbox"
                  aria-checked={item.completed}
                  aria-label={`Mark ${item.title} as ${item.completed ? 'incomplete' : 'complete'}`}
                  disabled={isBusy}
                  onClick={() => {
                    void onToggleCompleted(item.db_id, !item.completed)
                  }}
                  className="mt-0.5 shrink-0 text-primary transition-opacity hover:opacity-80 disabled:opacity-50"
                >
                  {isBusy ? (
                    <Loader2 className="size-5 animate-spin" aria-hidden="true" />
                  ) : item.completed ? (
                    <CheckSquare className="size-5 text-emerald-600" aria-hidden="true" />
                  ) : (
                    <Square className="size-5 text-muted-foreground" aria-hidden="true" />
                  )}
                </button>

                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-muted px-2 py-0.5 font-mono text-xs font-medium text-muted-foreground">
                        {item.id}
                      </span>
                      <h2
                        className={cn(
                          'text-sm font-semibold text-foreground',
                          item.completed && 'line-through text-muted-foreground',
                        )}
                      >
                        {item.title}
                      </h2>
                    </div>

                    {item.category ? (
                      <span className="rounded-full border border-border bg-muted/60 px-2.5 py-0.5 text-xs font-medium text-muted-foreground">
                        {item.category}
                      </span>
                    ) : null}
                  </div>

                  <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">
                    {item.description}
                  </p>

                  {item.related_requirement_ids.length > 0 ? (
                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                      <span className="text-xs text-muted-foreground">Linked:</span>
                      {item.related_requirement_ids.map((reqId) => (
                        <span
                          key={reqId}
                          className="rounded border border-border bg-muted/40 px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground"
                        >
                          {reqId}
                        </span>
                      ))}
                    </div>
                  ) : null}
                </div>
              </div>
            </li>
          )
        })}

        {deliverables.length === 0 ? (
          <li className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
            No deliverables were generated for this project yet.
          </li>
        ) : null}
      </ul>
    </section>
  )
}
