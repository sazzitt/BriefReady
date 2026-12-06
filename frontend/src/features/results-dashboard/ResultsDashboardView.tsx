import { useState } from 'react'
import { AlertTriangle, CheckCircle2, HelpCircle, Quote } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { AnalysisResponse, RequirementStatus } from '@/types'

interface ResultsDashboardViewProps {
  analysis: AnalysisResponse
  modelName?: string
  version?: number
  onNavigateToClarifications?: () => void
  onNavigateToBrief?: () => void
}

type StatusFilter = 'ALL' | RequirementStatus

const STATUS_BADGE_MAP: Record<
  RequirementStatus,
  { label: string; badgeClass: string; icon: typeof CheckCircle2 }
> = {
  CONFIRMED: {
    label: 'Confirmed',
    badgeClass: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
    icon: CheckCircle2,
  },
  UNCLEAR: {
    label: 'Unclear',
    badgeClass: 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300',
    icon: AlertTriangle,
  },
  MISSING: {
    label: 'Missing',
    badgeClass: 'border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300',
    icon: HelpCircle,
  },
}

export function ResultsDashboardView({
  analysis,
  modelName,
  version,
  onNavigateToClarifications,
  onNavigateToBrief,
}: ResultsDashboardViewProps) {
  const [filter, setFilter] = useState<StatusFilter>('ALL')

  const filteredRequirements =
    filter === 'ALL'
      ? analysis.requirements
      : analysis.requirements.filter((req) => req.status === filter)

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-border bg-card p-6 text-card-foreground shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-foreground sm:text-2xl">
              Requirements Classification
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {version ? `Analysis run v${version}` : 'Extracted requirement breakdown'}
              {modelName ? ` · ${modelName}` : ''}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {onNavigateToClarifications &&
            analysis.unclear_count + analysis.missing_count > 0 ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={onNavigateToClarifications}
              >
                Resolve Clarifications ({analysis.unclear_count + analysis.missing_count})
              </Button>
            ) : null}
            {onNavigateToBrief ? (
              <Button type="button" size="sm" onClick={onNavigateToBrief}>
                View Project Brief
              </Button>
            ) : null}
          </div>
        </div>

        <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-lg border border-border bg-muted/40 p-3.5">
            <p className="text-xs font-medium text-muted-foreground">Total</p>
            <p className="mt-1 text-2xl font-semibold text-foreground">
              {analysis.total_requirements}
            </p>
          </div>
          <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-3.5">
            <p className="text-xs font-medium text-emerald-700 dark:text-emerald-300">
              Confirmed
            </p>
            <p className="mt-1 text-2xl font-semibold text-foreground">
              {analysis.confirmed_count}
            </p>
          </div>
          <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 p-3.5">
            <p className="text-xs font-medium text-amber-700 dark:text-amber-300">
              Unclear
            </p>
            <p className="mt-1 text-2xl font-semibold text-foreground">
              {analysis.unclear_count}
            </p>
          </div>
          <div className="rounded-lg border border-rose-500/20 bg-rose-500/5 p-3.5">
            <p className="text-xs font-medium text-rose-700 dark:text-rose-300">
              Missing
            </p>
            <p className="mt-1 text-2xl font-semibold text-foreground">
              {analysis.missing_count}
            </p>
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-border bg-card p-6 text-card-foreground shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-base font-semibold text-foreground">Extracted Requirements</h2>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter requirements by status">
            {(['ALL', 'CONFIRMED', 'UNCLEAR', 'MISSING'] as const).map((key) => (
              <Button
                key={key}
                type="button"
                size="xs"
                variant={filter === key ? 'default' : 'outline'}
                onClick={() => setFilter(key)}
              >
                {key === 'ALL' ? 'All' : STATUS_BADGE_MAP[key].label}
              </Button>
            ))}
          </div>
        </div>

        <ul className="mt-4 space-y-3">
          {filteredRequirements.map((req) => {
            const meta = STATUS_BADGE_MAP[req.status]
            const Icon = meta.icon
            return (
              <li
                key={req.id}
                className="rounded-lg border border-border bg-background p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-muted px-2 py-0.5 font-mono text-xs font-medium text-muted-foreground">
                      {req.id}
                    </span>
                    <h3 className="text-sm font-semibold text-foreground">{req.title}</h3>
                  </div>

                  <span
                    className={cn(
                      'inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium',
                      meta.badgeClass,
                    )}
                  >
                    <Icon className="size-3" aria-hidden="true" />
                    {meta.label}
                  </span>
                </div>

                <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  {req.description}
                </p>

                {req.source_text ? (
                  <div className="mt-3 flex items-start gap-2 rounded-md border border-border/70 bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
                    <Quote className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                    <span className="italic">"{req.source_text}"</span>
                  </div>
                ) : null}
              </li>
            )
          })}
          {filteredRequirements.length === 0 ? (
            <li className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
              No requirements match the selected filter.
            </li>
          ) : null}
        </ul>
      </section>
    </div>
  )
}
