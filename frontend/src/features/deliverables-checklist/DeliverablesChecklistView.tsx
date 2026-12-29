import { CheckSquare, Download, Loader2, Square } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { PersistedDeliverableItem } from '@/types'

interface DeliverablesChecklistViewProps {
  deliverables: PersistedDeliverableItem[]
  projectTitle: string
  mutatingIds: Set<string>
  onToggleCompleted: (deliverableDbId: string, nextCompleted: boolean) => Promise<void>
}

export function DeliverablesChecklistView({
  deliverables,
  projectTitle,
  mutatingIds,
  onToggleCompleted,
}: DeliverablesChecklistViewProps) {
  const completedCount = deliverables.filter((item) => item.completed).length
  const totalCount = deliverables.length
  const progressPercent =
    totalCount > 0 ? Math.round((completedCount / totalCount) * 100) : 0

  function handleExportChecklist() {
    const lines = [
      `# ${projectTitle} — Deliverables Checklist`,
      '',
      `Progress: ${completedCount} / ${totalCount} completed (${progressPercent}%)`,
      '',
      ...deliverables.map(
        (d) =>
          `- [${d.completed ? 'x' : ' '}] **${d.id}: ${d.title}**${
            d.category ? ` (${d.category})` : ''
          } — ${d.description}`,
      ),
    ]
    const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = 'deliverables-checklist.md'
    anchor.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="flex min-w-0 flex-col gap-6">
      {/* Header & Overall Progress */}
      <section className="flex min-w-0 flex-col gap-4 rounded-[24px] border border-outline/80 bg-ivory/95 p-5 shadow-[0_10px_32px_rgba(23,23,23,0.055)] sm:p-7">
        <div className="flex min-w-0 flex-col justify-between gap-4 sm:flex-row sm:items-center">
          <div className="flex min-w-0 flex-col gap-1">
            <h1 className="font-editorial break-words text-[28px] font-medium leading-[1.15] tracking-[-0.02em] text-ink sm:text-[32px]">
              Deliverables Checklist
            </h1>
            <p className="break-words text-[14px] text-ink-muted tabular-nums">
              {projectTitle} · {totalCount} mapped artifacts ({completedCount} completed)
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-4">
            <div className="text-left sm:text-right">
              <span className="block text-[24px] font-semibold leading-[28px] text-ink tabular-nums">
                {progressPercent}%
              </span>
              <span className="text-[12px] font-medium text-ink-muted tabular-nums">
                {completedCount} of {totalCount} completed
              </span>
            </div>

            {totalCount > 0 ? (
              <button
                type="button"
                onClick={handleExportChecklist}
                className="inline-flex items-center gap-1.5 rounded-full bg-primary px-5 py-2.5 text-[13px] font-medium text-ivory shadow-[0_6px_18px_rgba(23,23,23,0.14)] transition-all hover:-translate-y-0.5 hover:bg-sidebar-surface"
              >
                <Download className="size-4 text-champagne" aria-hidden="true" />
                <span>Export All</span>
              </button>
            ) : null}
          </div>
        </div>

        <div
          className="h-2 w-full overflow-hidden rounded-full bg-cream-low"
          role="progressbar"
          aria-valuenow={progressPercent}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label="Deliverables completion progress"
        >
          <div
            className="h-full rounded-full bg-olive transition-all duration-300"
            style={{ width: `${progressPercent}%` }}
          />
        </div>
      </section>

      {/* Deliverable Cards Grid */}
      {deliverables.length > 0 ? (
        <section className="grid grid-cols-1 items-stretch gap-4 md:grid-cols-2 xl:grid-cols-3">
          {deliverables.map((item) => {
            const isBusy = mutatingIds.has(item.db_id)
            return (
              <article
                key={item.db_id}
                className={cn(
                  'flex h-full min-w-0 flex-col justify-between gap-4 rounded-[20px] border bg-ivory p-4 shadow-[0_6px_22px_rgba(23,23,23,0.045)] transition-all hover:-translate-y-0.5 hover:border-champagne/60 sm:p-6',
                  item.completed ? 'border-olive/40' : 'border-outline',
                )}
              >
                <div className="flex flex-col gap-3">
                  <header className="flex items-start justify-between gap-2">
                    <div className="flex flex-col gap-1">
                      <span className="text-[11px] font-medium tracking-[0.06em] text-ink-muted uppercase">
                        {item.category || 'Deliverable'}
                      </span>
                      <h2
                        className={cn(
                          'text-[15px] font-medium leading-[22px] text-ink',
                          item.completed && 'text-ink-muted line-through',
                        )}
                      >
                        {item.title}
                      </h2>
                    </div>
                    <span className="shrink-0 font-mono text-[12px] font-medium text-ink-muted tabular-nums">
                      {item.id}
                    </span>
                  </header>

                  <p className="text-[14px] leading-[20px] text-ink-muted text-pretty">
                    {item.description}
                  </p>

                  {item.related_requirement_ids.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-1.5">
                      {item.related_requirement_ids.map((reqId) => (
                        <span
                          key={reqId}
                          className="rounded-[6px] border border-outline bg-ivory-high px-2 py-0.5 font-mono text-[11px] text-ink-muted"
                        >
                          {reqId}
                        </span>
                      ))}
                    </div>
                  ) : null}

                  <div className="h-1.5 w-full overflow-hidden rounded-[6px] bg-cream-low">
                    <div
                      className={cn(
                        'h-full transition-all duration-200',
                        item.completed ? 'w-full bg-olive' : 'w-0 bg-champagne',
                      )}
                    />
                  </div>
                </div>

                <footer className="flex items-center justify-between gap-2 border-t border-outline-soft pt-3">
                  <span
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-[6px] border px-2.5 py-1 text-[12px] font-medium',
                      item.completed
                        ? 'border-olive/30 bg-olive-bg text-olive-fg'
                        : 'border-champagne/60 bg-champagne-soft text-ink',
                    )}
                  >
                    <span
                      className={cn(
                        'size-1.5 rounded-full',
                        item.completed ? 'bg-olive' : 'bg-champagne',
                      )}
                      aria-hidden="true"
                    />
                    <span>{item.completed ? 'Completed' : 'Pending'}</span>
                  </span>

                  <button
                    type="button"
                    role="checkbox"
                    aria-checked={item.completed}
                    aria-label={`Mark ${item.title} as ${
                      item.completed ? 'incomplete' : 'complete'
                    }`}
                    disabled={isBusy}
                    onClick={() => {
                      void onToggleCompleted(item.db_id, !item.completed)
                    }}
                    className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory-high px-3 py-1.5 text-[13px] font-medium text-ink transition-colors hover:bg-cream-low disabled:opacity-60"
                  >
                    {isBusy ? (
                      <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                    ) : item.completed ? (
                      <CheckSquare className="size-4 text-olive" aria-hidden="true" />
                    ) : (
                      <Square className="size-4 text-ink-muted" aria-hidden="true" />
                    )}
                    <span>{item.completed ? 'Done' : 'Complete'}</span>
                  </button>
                </footer>
              </article>
            )
          })}
        </section>
      ) : (
        <section className="rounded-[14px] border border-dashed border-outline bg-ivory p-8 text-center text-[14px] text-ink-muted">
          No deliverables were generated for this project yet.
        </section>
      )}
    </div>
  )
}
