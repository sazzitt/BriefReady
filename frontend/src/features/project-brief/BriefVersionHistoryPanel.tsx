import { useEffect } from 'react'
import {
  AlertCircle,
  CheckCircle2,
  GitCompare,
  History,
  Layers,
  RefreshCw,
  X,
} from 'lucide-react'
import type { VersionHistoryMode } from '@/hooks/useBriefVersionHistory'
import {
  formatBriefSourceLabel,
  formatVersionTimestamp,
  matchesCurrentBriefContent,
} from '@/lib/brief-version-helpers'
import type {
  BriefVersionComparison,
  BriefVersionDetail,
  BriefVersionSummary,
} from '@/types'
import { BriefVersionCompareView } from './BriefVersionCompareView'
import { BriefVersionSnapshotView } from './BriefVersionSnapshotView'

interface BriefVersionHistoryPanelProps {
  isOpen: boolean
  projectTitle: string
  mode: VersionHistoryMode
  onModeChange: (mode: VersionHistoryMode) => void
  onClose: () => void
  versions: BriefVersionSummary[]
  totalVersions: number
  hasMoreVersions: boolean
  currentVersionNumber: number | null
  isLoadingList: boolean
  isLoadingMore: boolean
  listError: string | null
  selectedVersionNumber: number | null
  selectedDetail: BriefVersionDetail | null
  isLoadingDetail: boolean
  detailError: string | null
  compareFromVersion: number | null
  compareToVersion: number | null
  comparison: BriefVersionComparison | null
  isLoadingComparison: boolean
  compareError: string | null
  isRestoring: boolean
  restoreError: string | null
  restoreNotice: string | null
  onSelectVersion: (versionNumber: number) => void
  onLoadMore: () => Promise<void>
  onRetryList: () => Promise<void>
  onRetryDetail: () => void
  onCompareWithCurrent: (versionNumber: number) => void
  onChangeCompareFrom: (versionNumber: number) => void
  onChangeCompareTo: (versionNumber: number) => void
  onRetryComparison: () => void
  onRestoreVersion: (versionNumber: number, revisionNote?: string) => Promise<void>
  onClearRestoreFeedback: () => void
}

/**
 * Slide-over Version History drawer containing timeline pagination,
 * read-only snapshot inspection, structured comparison, and version restore.
 */
export function BriefVersionHistoryPanel({
  isOpen,
  projectTitle,
  mode,
  onModeChange,
  onClose,
  versions,
  totalVersions,
  hasMoreVersions,
  currentVersionNumber,
  isLoadingList,
  isLoadingMore,
  listError,
  selectedVersionNumber,
  selectedDetail,
  isLoadingDetail,
  detailError,
  compareFromVersion,
  compareToVersion,
  comparison,
  isLoadingComparison,
  compareError,
  isRestoring,
  restoreError,
  restoreNotice,
  onSelectVersion,
  onLoadMore,
  onRetryList,
  onRetryDetail,
  onCompareWithCurrent,
  onChangeCompareFrom,
  onChangeCompareTo,
  onRetryComparison,
  onRestoreVersion,
  onClearRestoreFeedback,
}: BriefVersionHistoryPanelProps) {
  useEffect(() => {
    if (!isOpen) {
      return
    }
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !isRestoring) {
        onClose()
      }
    }
    window.addEventListener('keydown', handleEscape)
    return () => window.removeEventListener('keydown', handleEscape)
  }, [isOpen, isRestoring, onClose])

  if (!isOpen) {
    return null
  }

  const targetMatchesCurrent = selectedDetail
    ? matchesCurrentBriefContent(selectedDetail, versions, currentVersionNumber)
    : false

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-ink/35 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="brief-version-history-title"
      onClick={() => {
        if (!isRestoring) {
          onClose()
        }
      }}
    >
      <div
        className="flex h-full w-full max-w-[1040px] flex-col overflow-hidden border-l border-outline bg-cream shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        {/* Header */}
        <header className="flex flex-col gap-3 border-b border-outline bg-ivory px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex h-7 w-7 items-center justify-center rounded-[8px] bg-sidebar text-champagne">
                <History className="h-4 w-4" />
              </span>
              <h2
                id="brief-version-history-title"
                className="text-[17px] font-semibold tracking-tight text-ink"
              >
                Brief Version History
              </h2>
              {totalVersions > 0 && (
                <span className="rounded-[6px] border border-outline bg-cream px-2 py-0.5 font-mono text-[11px] font-medium text-ink-muted tabular-nums">
                  {totalVersions} {totalVersions === 1 ? 'version' : 'versions'}
                </span>
              )}
            </div>
            <p className="mt-0.5 truncate text-[12px] text-ink-muted">{projectTitle}</p>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 sm:justify-end">
            <div
              role="tablist"
              aria-label="Version history view mode"
              className="inline-flex rounded-[8px] border border-outline bg-cream p-0.5"
            >
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'timeline'}
                onClick={() => onModeChange('timeline')}
                className={
                  mode === 'timeline'
                    ? 'inline-flex items-center gap-1.5 rounded-[6px] bg-sidebar px-3 py-1.5 text-[12px] font-medium text-ivory'
                    : 'inline-flex items-center gap-1.5 rounded-[6px] px-3 py-1.5 text-[12px] font-medium text-ink-muted transition-colors hover:text-ink'
                }
              >
                <Layers className="h-3.5 w-3.5" />
                Timeline
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'compare'}
                onClick={() => onModeChange('compare')}
                className={
                  mode === 'compare'
                    ? 'inline-flex items-center gap-1.5 rounded-[6px] bg-sidebar px-3 py-1.5 text-[12px] font-medium text-ivory'
                    : 'inline-flex items-center gap-1.5 rounded-[6px] px-3 py-1.5 text-[12px] font-medium text-ink-muted transition-colors hover:text-ink'
                }
              >
                <GitCompare className="h-3.5 w-3.5" />
                Compare
              </button>
            </div>

            <button
              type="button"
              onClick={() => void onRetryList()}
              disabled={isLoadingList}
              aria-label="Refresh version history"
              className="inline-flex h-8 w-8 items-center justify-center rounded-[8px] border border-outline bg-ivory text-ink-muted transition-colors hover:bg-cream hover:text-ink disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isLoadingList ? 'animate-spin' : ''}`} />
            </button>

            <button
              type="button"
              disabled={isRestoring}
              onClick={onClose}
              aria-label="Close version history"
              className="inline-flex h-8 w-8 items-center justify-center rounded-[8px] border border-outline bg-ivory text-ink-muted transition-colors hover:bg-cream hover:text-ink disabled:opacity-50"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </header>

        {/* Restore Feedback Banner */}
        {(restoreNotice || restoreError) && (
          <div className="border-b border-outline bg-ivory px-4 py-2.5 sm:px-6">
            {restoreError ? (
              <div className="flex items-center justify-between gap-3 rounded-[8px] border border-crimson/30 bg-crimson-bg px-3 py-2 text-[12px] text-crimson-fg">
                <span className="flex items-center gap-2">
                  <AlertCircle className="h-3.5 w-3.5 shrink-0" />
                  {restoreError}
                </span>
                <button
                  type="button"
                  onClick={onClearRestoreFeedback}
                  className="rounded p-0.5 hover:bg-ivory/60"
                  aria-label="Dismiss error"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ) : (
              <div className="flex items-center justify-between gap-3 rounded-[8px] border border-olive/30 bg-olive-bg px-3 py-2 text-[12px] text-olive-fg">
                <span className="flex items-center gap-2">
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                  {restoreNotice}
                </span>
                <button
                  type="button"
                  onClick={onClearRestoreFeedback}
                  className="rounded p-0.5 hover:bg-ivory/60"
                  aria-label="Dismiss notice"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
          </div>
        )}

        {/* Body */}
        <div className="flex-1 overflow-y-auto overflow-x-hidden">
          {mode === 'compare' ? (
            <BriefVersionCompareView
              versions={versions}
              fromVersion={compareFromVersion}
              toVersion={compareToVersion}
              comparison={comparison}
              isLoading={isLoadingComparison}
              error={compareError}
              onChangeFromVersion={onChangeCompareFrom}
              onChangeToVersion={onChangeCompareTo}
              onRetry={onRetryComparison}
            />
          ) : (
            <div className="flex min-h-full flex-col lg:flex-row">
              {/* Timeline Sidebar */}
              <aside className="w-full shrink-0 border-b border-outline bg-ivory/75 p-4 lg:w-[330px] lg:border-r lg:border-b-0">
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="text-[12px] font-semibold uppercase tracking-wider text-ink-muted">
                    Saved Revisions (Newest First)
                  </h3>
                </div>

                {isLoadingList && versions.length === 0 ? (
                  <div className="space-y-2.5" aria-busy="true">
                    {[1, 2, 3].map((idx) => (
                      <div
                        key={idx}
                        className="h-20 animate-pulse rounded-[10px] bg-cream-low"
                      />
                    ))}
                  </div>
                ) : listError && versions.length === 0 ? (
                  <div className="space-y-3 rounded-[10px] border border-crimson/30 bg-crimson-bg p-3.5">
                    <div className="flex items-start gap-2 text-[12px] text-crimson-fg">
                      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                      <span>{listError}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => void onRetryList()}
                      className="rounded-[6px] border border-crimson/30 bg-ivory px-2.5 py-1 text-[12px] font-medium text-crimson-fg hover:bg-cream"
                    >
                      Retry
                    </button>
                  </div>
                ) : versions.length === 0 ? (
                  <div className="rounded-[10px] border border-outline bg-ivory p-5 text-center">
                    <p className="text-[13px] font-medium text-ink">No saved versions yet</p>
                    <p className="mt-1 text-[12px] text-ink-muted">
                      Brief snapshots are created automatically when briefs are generated, edited, synced, or restored.
                    </p>
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {versions.map((ver) => {
                      const isSelected = selectedVersionNumber === ver.version
                      return (
                        <button
                          key={ver.id}
                          type="button"
                          onClick={() => onSelectVersion(ver.version)}
                          className={`w-full rounded-[10px] border p-3.5 text-left transition-all ${
                            isSelected
                              ? 'border-champagne bg-ivory shadow-sm ring-1 ring-champagne/60'
                              : 'border-outline bg-ivory-high hover:border-champagne/60 hover:bg-ivory'
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-mono text-[13px] font-semibold text-ink tabular-nums">
                                v{ver.version}
                              </span>
                              <span className="rounded-[4px] border border-outline bg-cream px-1.5 py-0.5 text-[10px] font-medium text-ink">
                                {formatBriefSourceLabel(ver.change_source)}
                              </span>
                            </div>
                            {ver.is_current && (
                              <span className="rounded-[4px] bg-sidebar px-1.5 py-0.5 text-[10px] font-medium text-champagne">
                                Current
                              </span>
                            )}
                          </div>

                          <p className="mt-1.5 truncate text-[12px] font-medium text-ink">
                            {ver.title}
                          </p>

                          {ver.change_reason && (
                            <p className="mt-1 line-clamp-2 break-words text-[11px] text-ink-muted">
                              {ver.change_reason}
                            </p>
                          )}

                          <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[11px] text-ink-muted">
                            <span>{formatVersionTimestamp(ver.created_at)}</span>
                            {ver.restored_from_version != null && (
                              <span className="font-mono text-[10px]">
                                from v{ver.restored_from_version}
                              </span>
                            )}
                          </div>
                        </button>
                      )
                    })}

                    {listError && (
                      <p className="rounded-[8px] border border-crimson/30 bg-crimson-bg px-3 py-2 text-[11px] text-crimson-fg">
                        {listError}
                      </p>
                    )}

                    {hasMoreVersions && (
                      <button
                        type="button"
                        disabled={isLoadingMore}
                        onClick={() => void onLoadMore()}
                        className="w-full rounded-[8px] border border-outline bg-ivory py-2 text-[12px] font-medium text-ink transition-colors hover:bg-cream disabled:opacity-50"
                      >
                        {isLoadingMore
                          ? 'Loading older versions…'
                          : `Load more versions (${totalVersions - versions.length} left)`}
                      </button>
                    )}
                  </div>
                )}
              </aside>

              {/* Selected Snapshot Pane */}
              <div className="min-w-0 flex-1 bg-cream/60">
                <BriefVersionSnapshotView
                  key={selectedDetail?.version ?? 'none'}
                  detail={selectedDetail}
                  isLoading={isLoadingDetail}
                  error={detailError}
                  matchesCurrentContent={targetMatchesCurrent}
                  currentVersionNumber={currentVersionNumber}
                  isRestoring={isRestoring}
                  onCompareWithCurrent={onCompareWithCurrent}
                  onRestoreVersion={onRestoreVersion}
                  onRetry={onRetryDetail}
                />
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
