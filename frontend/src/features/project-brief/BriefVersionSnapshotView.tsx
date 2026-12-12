import { useEffect, useState } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  GitCompare,
  History,
  Lock,
  RotateCcw,
  X,
} from 'lucide-react'
import {
  BRIEF_SECTION_LABELS,
  BRIEF_SECTION_ORDER,
  formatBriefSourceLabel,
  formatVersionTimestamp,
  getSnapshotRecordBadges,
  getSnapshotRecordLabel,
} from '@/lib/brief-version-helpers'
import type { BriefVersionDetail, SnapshotRecord } from '@/types'

interface BriefVersionSnapshotViewProps {
  detail: BriefVersionDetail | null
  isLoading: boolean
  error: string | null
  matchesCurrentContent: boolean
  currentVersionNumber: number | null
  isRestoring: boolean
  onCompareWithCurrent: (versionNumber: number) => void
  onRestoreVersion: (versionNumber: number, revisionNote?: string) => Promise<void>
  onRetry: () => void
}

function SnapshotEntitySection({
  title,
  items,
  emptyLabel,
  fallbackPrefix,
}: {
  title: string
  items: SnapshotRecord[]
  emptyLabel: string
  fallbackPrefix: string
}) {
  return (
    <div className="rounded-[12px] border border-outline bg-ivory p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h4 className="text-[13px] font-semibold tracking-tight text-ink">{title}</h4>
        <span className="rounded-[4px] border border-outline bg-cream px-2 py-0.5 font-mono text-[11px] font-medium text-ink-muted tabular-nums">
          {items.length}
        </span>
      </div>
      {items.length === 0 ? (
        <p className="text-[13px] text-ink-muted">{emptyLabel}</p>
      ) : (
        <ul className="space-y-2">
          {items.map((item, idx) => {
            const label = getSnapshotRecordLabel(item, `${fallbackPrefix} #${idx + 1}`)
            const badges = getSnapshotRecordBadges(item)
            const answer = typeof item.answer === 'string' && item.answer.trim() ? item.answer.trim() : null
            return (
              <li
                key={String(item.id ?? item.deliverable_id ?? idx)}
                className="rounded-[8px] border border-outline/80 bg-ivory-high p-3"
              >
                <p className="break-words text-[13px] leading-[1.45] text-ink">{label}</p>
                {answer && (
                  <p className="mt-1.5 break-words border-l-2 border-champagne pl-2.5 text-[12px] text-ink-muted">
                    Answer: {answer}
                  </p>
                )}
                {badges.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {badges.map((badge, bIdx) => (
                      <span
                        key={`${badge}-${bIdx}`}
                        className="rounded-[4px] border border-outline bg-ivory px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-ink-muted"
                      >
                        {badge}
                      </span>
                    ))}
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

/** Read-only viewer for a single historical or current brief version snapshot. */
export function BriefVersionSnapshotView({
  detail,
  isLoading,
  error,
  matchesCurrentContent,
  currentVersionNumber,
  isRestoring,
  onCompareWithCurrent,
  onRestoreVersion,
  onRetry,
}: BriefVersionSnapshotViewProps) {
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [revisionNote, setRevisionNote] = useState('')

  useEffect(() => {
    if (!confirmOpen) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !isRestoring) {
        event.stopPropagation()
        setConfirmOpen(false)
      }
    }
    window.addEventListener('keydown', handleKeyDown, true)
    return () => window.removeEventListener('keydown', handleKeyDown, true)
  }, [confirmOpen, isRestoring])

  if (isLoading) {
    return (
      <div className="space-y-4 p-5" aria-busy="true">
        <div className="h-8 w-56 animate-pulse rounded-[8px] bg-cream-low" />
        <div className="h-28 animate-pulse rounded-[12px] bg-cream-low" />
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="h-36 animate-pulse rounded-[12px] bg-cream-low" />
          <div className="h-36 animate-pulse rounded-[12px] bg-cream-low" />
        </div>
      </div>
    )
  }

  if (error) {
    return (
      <div className="m-5 flex flex-col gap-3 rounded-[12px] border border-crimson/30 bg-crimson-bg p-5">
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
            Retry
          </button>
        </div>
      </div>
    )
  }

  if (!detail) {
    return (
      <div className="flex flex-col items-center justify-center p-10 text-center">
        <History className="mb-3 h-7 w-7 text-ink-muted" />
        <p className="text-[14px] font-medium text-ink">Select a version to inspect</p>
        <p className="mt-1 text-[13px] text-ink-muted">
          Choose any snapshot from the timeline to review its brief, requirements, and deliverables.
        </p>
      </div>
    )
  }

  const canRestore = !detail.is_current && !matchesCurrentContent
  const showCompareButton =
    !detail.is_current &&
    currentVersionNumber !== null &&
    currentVersionNumber !== detail.version

  const handleConfirmRestore = async () => {
    await onRestoreVersion(detail.version, revisionNote)
    setConfirmOpen(false)
    setRevisionNote('')
  }

  return (
    <div className="space-y-5 p-4 sm:p-6">
      {/* Status Banner */}
      <div
        className={
          detail.is_current
            ? 'flex flex-col gap-3 rounded-[12px] border border-olive/30 bg-olive-bg/70 p-4 sm:flex-row sm:items-center sm:justify-between'
            : 'flex flex-col gap-3 rounded-[12px] border border-champagne/60 bg-ivory p-4 sm:flex-row sm:items-center sm:justify-between'
        }
      >
        <div className="flex min-w-0 items-start gap-3">
          {detail.is_current ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-olive-fg" />
          ) : (
            <Lock className="mt-0.5 h-4 w-4 shrink-0 text-terracotta-fg" />
          )}
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[13px] font-semibold text-ink tabular-nums">
                v{detail.version}
              </span>
              <span className="rounded-[4px] border border-outline bg-cream px-2 py-0.5 text-[11px] font-medium text-ink">
                {formatBriefSourceLabel(detail.change_source)}
              </span>
              {detail.is_current ? (
                <span className="rounded-[4px] bg-sidebar px-2 py-0.5 text-[11px] font-medium text-ivory">
                  Current Version
                </span>
              ) : (
                <span className="rounded-[4px] border border-terracotta/30 bg-terracotta-bg px-2 py-0.5 text-[11px] font-medium text-terracotta-fg">
                  Historical Snapshot · Read-Only
                </span>
              )}
              {detail.restored_from_version != null && (
                <span className="rounded-[4px] border border-outline bg-ivory-high px-2 py-0.5 font-mono text-[11px] text-ink-muted">
                  From v{detail.restored_from_version}
                </span>
              )}
            </div>
            <p className="text-[12px] text-ink-muted">
              Saved {formatVersionTimestamp(detail.created_at)}
              {detail.change_reason ? ` — ${detail.change_reason}` : ''}
            </p>
            {!detail.is_current && matchesCurrentContent && (
              <p className="text-[12px] font-medium text-ink-muted">
                Matches active brief content — no duplicate restore needed.
              </p>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {showCompareButton && (
            <button
              type="button"
              onClick={() => onCompareWithCurrent(detail.version)}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory px-3 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream"
            >
              <GitCompare className="h-3.5 w-3.5" />
              Compare with Current
            </button>
          )}
          {!detail.is_current && (
            <button
              type="button"
              disabled={!canRestore || isRestoring}
              onClick={() => setConfirmOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-[8px] bg-sidebar px-3.5 py-1.5 text-[12px] font-medium text-ivory transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Restore this version
            </button>
          )}
        </div>
      </div>

      {/* Brief Content */}
      <article className="space-y-4">
        <div className="rounded-[12px] border border-outline bg-ivory p-5">
          <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
            Brief Title
          </div>
          <h3 className="break-words text-[18px] font-semibold text-ink">{detail.brief.title}</h3>
          <div className="mt-4 mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
            Executive Summary
          </div>
          <p className="whitespace-pre-line break-words text-[14px] leading-[1.6] text-ink">
            {detail.brief.summary}
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {BRIEF_SECTION_ORDER.map((sectionKey) => {
            const items = detail.brief[sectionKey]
            return (
              <div
                key={sectionKey}
                className="rounded-[12px] border border-outline bg-ivory p-4"
              >
                <div className="mb-2.5 flex items-center justify-between gap-2">
                  <h4 className="text-[13px] font-semibold text-ink">
                    {BRIEF_SECTION_LABELS[sectionKey]}
                  </h4>
                  <span className="font-mono text-[11px] text-ink-muted tabular-nums">
                    {items.length}
                  </span>
                </div>
                {items.length === 0 ? (
                  <p className="text-[12px] text-ink-muted">None listed in this snapshot.</p>
                ) : (
                  <ul className="space-y-1.5">
                    {items.map((item, idx) => (
                      <li
                        key={`${sectionKey}-${idx}`}
                        className="flex items-start gap-2 text-[13px] leading-[1.45] text-ink"
                      >
                        <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-champagne" />
                        <span className="min-w-0 break-words">{item}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )
          })}
        </div>

        <div className="grid grid-cols-1 gap-4">
          <SnapshotEntitySection
            title="Requirements Snapshot"
            items={detail.requirements_snapshot}
            emptyLabel="No requirements captured in this snapshot."
            fallbackPrefix="Requirement"
          />
          <SnapshotEntitySection
            title="Clarifications Snapshot"
            items={detail.clarifications_snapshot}
            emptyLabel="No clarifications captured in this snapshot."
            fallbackPrefix="Clarification"
          />
          <SnapshotEntitySection
            title="Deliverables Snapshot"
            items={detail.deliverables_snapshot}
            emptyLabel="No deliverables captured in this snapshot."
            fallbackPrefix="Deliverable"
          />
        </div>
      </article>

      {/* Restore Confirmation Dialog */}
      {confirmOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="restore-version-dialog-title"
          onClick={() => {
            if (!isRestoring) {
              setConfirmOpen(false)
            }
          }}
        >
          <div
            className="w-full max-w-[440px] rounded-[16px] border border-outline bg-ivory p-6 shadow-xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="mb-3 flex items-start justify-between gap-3">
              <div>
                <h3
                  id="restore-version-dialog-title"
                  className="text-[17px] font-semibold tracking-tight text-ink"
                >
                  Restore brief to v{detail.version}?
                </h3>
                <p className="mt-1 text-[13px] leading-[1.5] text-ink-muted">
                  Restoring creates a brand-new current version with the content from v
                  {detail.version}. All historical versions remain preserved and untouched.
                </p>
              </div>
              <button
                type="button"
                disabled={isRestoring}
                onClick={() => setConfirmOpen(false)}
                className="rounded-[8px] p-1 text-ink-muted transition-colors hover:bg-cream hover:text-ink disabled:opacity-50"
                aria-label="Close restore confirmation"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mb-4">
              <label
                htmlFor="restore-revision-note"
                className="mb-1.5 block text-[12px] font-medium text-ink"
              >
                Optional revision note
              </label>
              <input
                id="restore-revision-note"
                type="text"
                maxLength={300}
                value={revisionNote}
                onChange={(event) => setRevisionNote(event.target.value)}
                placeholder={`Restored from brief version ${detail.version}`}
                className="w-full rounded-[8px] border border-outline bg-ivory-high px-3 py-2 text-[13px] text-ink outline-none focus:border-ink"
              />
            </div>

            <div className="flex flex-wrap justify-end gap-2">
              <button
                type="button"
                disabled={isRestoring}
                onClick={() => setConfirmOpen(false)}
                className="rounded-[8px] border border-outline bg-ivory px-3.5 py-2 text-[13px] font-medium text-ink transition-colors hover:bg-cream disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={isRestoring}
                onClick={() => void handleConfirmRestore()}
                className="inline-flex items-center gap-1.5 rounded-[8px] bg-sidebar px-4 py-2 text-[13px] font-medium text-ivory transition-opacity hover:opacity-90 disabled:opacity-60"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                {isRestoring ? 'Restoring…' : `Confirm Restore to v${detail.version}`}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
