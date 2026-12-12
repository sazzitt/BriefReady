import {
  AlertCircle,
  ArrowLeftRight,
  CheckCircle2,
  GitCompare,
  Minus,
  Pencil,
  Plus,
} from 'lucide-react'
import {
  BRIEF_SECTION_LABELS,
  BRIEF_SECTION_ORDER,
  formatBriefSourceLabel,
  formatVersionTimestamp,
  getSnapshotRecordBadges,
  getSnapshotRecordLabel,
} from '@/lib/brief-version-helpers'
import type {
  BriefVersionComparison,
  BriefVersionSummary,
  ListSectionDiff,
  ScalarFieldDiff,
  StructuredEntityDiff,
} from '@/types'

interface BriefVersionCompareViewProps {
  versions: BriefVersionSummary[]
  fromVersion: number | null
  toVersion: number | null
  comparison: BriefVersionComparison | null
  isLoading: boolean
  error: string | null
  onChangeFromVersion: (version: number) => void
  onChangeToVersion: (version: number) => void
  onRetry: () => void
}

function ScalarDiffBlock({ label, diff }: { label: string; diff: ScalarFieldDiff }) {
  if (!diff.changed) {
    return null
  }
  return (
    <div className="rounded-[12px] border border-terracotta/30 bg-ivory p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-[13px] font-semibold text-ink">{label}</h4>
        <span className="inline-flex items-center gap-1 rounded-[4px] border border-terracotta/30 bg-terracotta-bg px-2 py-0.5 text-[11px] font-medium text-terracotta-fg">
          <Pencil className="h-3 w-3" />
          Modified
        </span>
      </div>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <div className="rounded-[8px] border border-crimson/25 bg-crimson-bg/65 p-3">
          <div className="mb-1 inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-crimson-fg">
            <Minus className="h-3 w-3" />
            Before
          </div>
          <p className="whitespace-pre-line break-words text-[13px] leading-[1.5] text-ink">
            {diff.before || '—'}
          </p>
        </div>
        <div className="rounded-[8px] border border-olive/30 bg-olive-bg/70 p-3">
          <div className="mb-1 inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-olive-fg">
            <Plus className="h-3 w-3" />
            After
          </div>
          <p className="whitespace-pre-line break-words text-[13px] leading-[1.5] text-ink">
            {diff.after || '—'}
          </p>
        </div>
      </div>
    </div>
  )
}

function ListSectionDiffBlock({
  title,
  diff,
}: {
  title: string
  diff: ListSectionDiff
}) {
  const hasAny =
    diff.added.length > 0 || diff.removed.length > 0 || diff.modified.length > 0
  if (!hasAny) {
    return null
  }
  return (
    <div className="rounded-[12px] border border-outline bg-ivory p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-[13px] font-semibold text-ink">{title}</h4>
        <span className="text-[11px] text-ink-muted tabular-nums">
          {diff.unchanged_count} unchanged
        </span>
      </div>
      <div className="space-y-2.5">
        {diff.added.map((item, idx) => (
          <div
            key={`added-${idx}`}
            className="flex items-start gap-2.5 rounded-[8px] border border-olive/30 bg-olive-bg/70 p-3"
          >
            <span className="mt-0.5 inline-flex shrink-0 items-center gap-1 rounded-[4px] bg-olive px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ivory">
              <Plus className="h-3 w-3" />
              Added
            </span>
            <p className="min-w-0 break-words text-[13px] leading-[1.45] text-ink">{item}</p>
          </div>
        ))}
        {diff.removed.map((item, idx) => (
          <div
            key={`removed-${idx}`}
            className="flex items-start gap-2.5 rounded-[8px] border border-crimson/25 bg-crimson-bg/70 p-3"
          >
            <span className="mt-0.5 inline-flex shrink-0 items-center gap-1 rounded-[4px] bg-crimson px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ivory">
              <Minus className="h-3 w-3" />
              Removed
            </span>
            <p className="min-w-0 break-words text-[13px] leading-[1.45] text-ink line-through decoration-crimson/50">
              {item}
            </p>
          </div>
        ))}
        {diff.modified.map((pair, idx) => (
          <div
            key={`modified-${idx}`}
            className="space-y-2 rounded-[8px] border border-terracotta/30 bg-terracotta-bg/60 p-3"
          >
            <span className="inline-flex items-center gap-1 rounded-[4px] bg-terracotta px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ivory">
              <Pencil className="h-3 w-3" />
              Modified
            </span>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <p className="break-words rounded-[6px] border border-crimson/20 bg-ivory p-2 text-[12px] text-crimson-fg">
                <span className="font-semibold">Before: </span>
                {pair.before}
              </p>
              <p className="break-words rounded-[6px] border border-olive/25 bg-ivory p-2 text-[12px] text-olive-fg">
                <span className="font-semibold">After: </span>
                {pair.after}
              </p>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function StructuredEntityDiffBlock({
  title,
  diff,
  fallbackPrefix,
}: {
  title: string
  diff: StructuredEntityDiff
  fallbackPrefix: string
}) {
  const hasAny =
    diff.added.length > 0 || diff.removed.length > 0 || diff.modified.length > 0
  if (!hasAny) {
    return null
  }
  return (
    <div className="rounded-[12px] border border-outline bg-ivory p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-[13px] font-semibold text-ink">{title}</h4>
        <span className="text-[11px] text-ink-muted tabular-nums">
          {diff.unchanged_count} unchanged
        </span>
      </div>
      <div className="space-y-2.5">
        {diff.added.map((item, idx) => (
          <div
            key={`entity-add-${idx}`}
            className="rounded-[8px] border border-olive/30 bg-olive-bg/70 p-3"
          >
            <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 rounded-[4px] bg-olive px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ivory">
                <Plus className="h-3 w-3" />
                Added
              </span>
              {getSnapshotRecordBadges(item).map((badge, bIdx) => (
                <span
                  key={`${badge}-${bIdx}`}
                  className="rounded-[4px] border border-outline bg-ivory px-1.5 py-0.5 text-[10px] font-medium uppercase text-ink-muted"
                >
                  {badge}
                </span>
              ))}
            </div>
            <p className="break-words text-[13px] text-ink">
              {getSnapshotRecordLabel(item, `${fallbackPrefix} #${idx + 1}`)}
            </p>
          </div>
        ))}
        {diff.removed.map((item, idx) => (
          <div
            key={`entity-rem-${idx}`}
            className="rounded-[8px] border border-crimson/25 bg-crimson-bg/70 p-3"
          >
            <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 rounded-[4px] bg-crimson px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ivory">
                <Minus className="h-3 w-3" />
                Removed
              </span>
              {getSnapshotRecordBadges(item).map((badge, bIdx) => (
                <span
                  key={`${badge}-${bIdx}`}
                  className="rounded-[4px] border border-outline bg-ivory px-1.5 py-0.5 text-[10px] font-medium uppercase text-ink-muted"
                >
                  {badge}
                </span>
              ))}
            </div>
            <p className="break-words text-[13px] text-ink">
              {getSnapshotRecordLabel(item, `${fallbackPrefix} #${idx + 1}`)}
            </p>
          </div>
        ))}
        {diff.modified.map((item, idx) => (
          <div
            key={`${item.key}-${idx}`}
            className="space-y-2 rounded-[8px] border border-terracotta/30 bg-terracotta-bg/60 p-3"
          >
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 rounded-[4px] bg-terracotta px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ivory">
                <Pencil className="h-3 w-3" />
                Modified
              </span>
              {item.changed_fields.map((field) => (
                <span
                  key={field}
                  className="rounded-[4px] border border-terracotta/30 bg-ivory px-1.5 py-0.5 font-mono text-[10px] text-terracotta-fg"
                >
                  {field}
                </span>
              ))}
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div className="rounded-[6px] border border-crimson/20 bg-ivory p-2.5 text-[12px]">
                <div className="mb-1 font-semibold text-crimson-fg">Before</div>
                <p className="break-words text-ink">
                  {getSnapshotRecordLabel(item.before, item.key)}
                </p>
                {typeof item.before.answer === 'string' && item.before.answer && (
                  <p className="mt-1 break-words text-ink-muted">
                    Answer: {item.before.answer}
                  </p>
                )}
              </div>
              <div className="rounded-[6px] border border-olive/25 bg-ivory p-2.5 text-[12px]">
                <div className="mb-1 font-semibold text-olive-fg">After</div>
                <p className="break-words text-ink">
                  {getSnapshotRecordLabel(item.after, item.key)}
                </p>
                {typeof item.after.answer === 'string' && item.after.answer && (
                  <p className="mt-1 break-words text-ink-muted">
                    Answer: {item.after.answer}
                  </p>
                )}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

/** Side-by-side / stacked structured comparison view between two brief versions. */
export function BriefVersionCompareView({
  versions,
  fromVersion,
  toVersion,
  comparison,
  isLoading,
  error,
  onChangeFromVersion,
  onChangeToVersion,
  onRetry,
}: BriefVersionCompareViewProps) {
  if (versions.length < 2) {
    return (
      <div className="flex flex-col items-center justify-center p-10 text-center">
        <GitCompare className="mb-3 h-7 w-7 text-ink-muted" />
        <p className="text-[14px] font-medium text-ink">At least two versions needed</p>
        <p className="mt-1 max-w-md text-[13px] text-ink-muted">
          Edit the brief or regenerate from clarification answers to compare revisions side by side.
        </p>
      </div>
    )
  }

  const handleSwapVersions = () => {
    if (fromVersion !== null && toVersion !== null) {
      onChangeFromVersion(toVersion)
      onChangeToVersion(fromVersion)
    }
  }

  return (
    <div className="space-y-5 p-4 sm:p-6">
      {/* Version Selectors */}
      <div className="rounded-[12px] border border-outline bg-ivory p-4">
        <div className="grid grid-cols-1 items-end gap-3 sm:grid-cols-[1fr_auto_1fr]">
          <div className="min-w-0">
            <label
              htmlFor="compare-from-version"
              className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
            >
              Earlier / Baseline Version
            </label>
            <select
              id="compare-from-version"
              value={fromVersion ?? ''}
              onChange={(event) => onChangeFromVersion(Number(event.target.value))}
              className="w-full rounded-[8px] border border-outline bg-ivory-high px-3 py-2 text-[13px] text-ink outline-none focus:border-ink"
            >
              {versions.map((ver) => (
                <option key={`from-${ver.version}`} value={ver.version}>
                  v{ver.version} · {formatBriefSourceLabel(ver.change_source)}
                  {ver.is_current ? ' (Current)' : ''}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            onClick={handleSwapVersions}
            className="inline-flex h-[38px] items-center justify-center gap-1.5 rounded-[8px] border border-outline bg-cream px-3 text-[12px] font-medium text-ink transition-colors hover:bg-cream-low"
            aria-label="Swap comparison versions"
            title="Swap baseline and target versions"
          >
            <ArrowLeftRight className="h-3.5 w-3.5" />
            <span className="sm:hidden">Swap versions</span>
          </button>

          <div className="min-w-0">
            <label
              htmlFor="compare-to-version"
              className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-ink-muted"
            >
              Target / Revised Version
            </label>
            <select
              id="compare-to-version"
              value={toVersion ?? ''}
              onChange={(event) => onChangeToVersion(Number(event.target.value))}
              className="w-full rounded-[8px] border border-outline bg-ivory-high px-3 py-2 text-[13px] text-ink outline-none focus:border-ink"
            >
              {versions.map((ver) => (
                <option key={`to-${ver.version}`} value={ver.version}>
                  v{ver.version} · {formatBriefSourceLabel(ver.change_source)}
                  {ver.is_current ? ' (Current)' : ''}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {isLoading && (
        <div className="space-y-3" aria-busy="true">
          <div className="h-16 animate-pulse rounded-[12px] bg-cream-low" />
          <div className="h-40 animate-pulse rounded-[12px] bg-cream-low" />
        </div>
      )}

      {!isLoading && error && (
        <div className="flex flex-col gap-3 rounded-[12px] border border-crimson/30 bg-crimson-bg p-4">
          <div className="flex items-start gap-2.5 text-crimson-fg">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <p className="text-[13px] font-medium">{error}</p>
          </div>
          <div>
            <button
              type="button"
              onClick={onRetry}
              className="rounded-[8px] border border-crimson/30 bg-ivory px-3 py-1.5 text-[12px] font-medium text-crimson-fg transition-colors hover:bg-cream"
            >
              Retry Comparison
            </button>
          </div>
        </div>
      )}

      {!isLoading && !error && comparison && (
        <div className="space-y-4">
          {/* Summary Bar */}
          <div className="flex flex-col gap-3 rounded-[12px] border border-outline bg-ivory p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-1">
              <p className="text-[13px] font-semibold text-ink">
                Comparing v{comparison.from_version.version} → v{comparison.to_version.version}
              </p>
              <p className="text-[12px] text-ink-muted">
                {formatVersionTimestamp(comparison.from_version.created_at)} vs.{' '}
                {formatVersionTimestamp(comparison.to_version.created_at)}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1 rounded-[6px] border border-olive/30 bg-olive-bg px-2.5 py-1 text-[12px] font-medium text-olive-fg tabular-nums">
                <Plus className="h-3.5 w-3.5" />
                {comparison.summary_counts.added_count} Added
              </span>
              <span className="inline-flex items-center gap-1 rounded-[6px] border border-crimson/25 bg-crimson-bg px-2.5 py-1 text-[12px] font-medium text-crimson-fg tabular-nums">
                <Minus className="h-3.5 w-3.5" />
                {comparison.summary_counts.removed_count} Removed
              </span>
              <span className="inline-flex items-center gap-1 rounded-[6px] border border-terracotta/30 bg-terracotta-bg px-2.5 py-1 text-[12px] font-medium text-terracotta-fg tabular-nums">
                <Pencil className="h-3.5 w-3.5" />
                {comparison.summary_counts.modified_count} Modified
              </span>
            </div>
          </div>

          {!comparison.has_changes ? (
            <div className="flex items-center gap-2.5 rounded-[12px] border border-olive/30 bg-olive-bg/60 p-4 text-[13px] text-olive-fg">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              No content differences detected between v{comparison.from_version.version} and v
              {comparison.to_version.version}.
            </div>
          ) : (
            <div className="space-y-4">
              <ScalarDiffBlock label="Brief Title" diff={comparison.scalar_changes.title} />
              <ScalarDiffBlock
                label="Executive Summary"
                diff={comparison.scalar_changes.summary}
              />

              {BRIEF_SECTION_ORDER.map((sectionKey) => (
                <ListSectionDiffBlock
                  key={sectionKey}
                  title={BRIEF_SECTION_LABELS[sectionKey]}
                  diff={comparison.section_changes[sectionKey]}
                />
              ))}

              <StructuredEntityDiffBlock
                title="Requirements Changes"
                diff={comparison.requirements_diff}
                fallbackPrefix="Requirement"
              />
              <StructuredEntityDiffBlock
                title="Clarification Changes"
                diff={comparison.clarifications_diff}
                fallbackPrefix="Clarification"
              />
              <StructuredEntityDiffBlock
                title="Deliverable Changes"
                diff={comparison.deliverables_diff}
                fallbackPrefix="Deliverable"
              />
            </div>
          )}
        </div>
      )}
    </div>
  )
}
