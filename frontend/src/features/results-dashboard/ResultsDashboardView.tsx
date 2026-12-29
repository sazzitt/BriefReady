import { useState } from 'react'
import {
  CheckCircle2,
  ExternalLink,
  FileText,
  HelpCircle,
  ListChecks,
  Quote,
  RefreshCw,
  Sparkles,
} from 'lucide-react'
import { DocumentLibrarySection } from '@/features/documents/DocumentLibrarySection'
import type { DocumentUploadItemState } from '@/hooks/useProjectDocuments'
import { formatBriefSourceLabel } from '@/lib/brief-version-helpers'
import { getRequirementOriginMeta } from '@/lib/document-helpers'
import { cn } from '@/lib/utils'
import type { WorkspaceMetrics } from '@/lib/workspace-helpers'
import type { ProjectSummary, ProjectWorkspace, RequirementStatus } from '@/types'

interface ResultsDashboardViewProps {
  workspace: ProjectWorkspace
  metrics: WorkspaceMetrics
  projects: ProjectSummary[]
  searchQuery?: string
  isGenerating?: boolean
  uploadItems?: DocumentUploadItemState[]
  uploadBannerError?: string | null
  uploadBannerNotice?: string | null
  isRefreshingDocuments?: boolean
  documentListError?: string | null
  mutatingDocIds?: Set<string>
  onUploadDocuments?: (files: File[]) => Promise<void>
  onClearDocumentFeedback?: () => void
  onRefreshDocuments?: () => Promise<void>
  onRefreshDocumentStatus?: (documentId: string) => Promise<void>
  onInspectDocument?: (documentId: string, targetPage?: number | null) => void
  onReprocessDocument?: (documentId: string) => Promise<void>
  onDeleteDocument?: (documentId: string) => Promise<void>
  onAnalyzeWithDocuments?: () => Promise<void>
  onSelectProject: (projectId: string) => void
  onNewProject: () => void
  onNavigateToClarifications: () => void
  onNavigateToBrief: () => void
  onNavigateToRequest: () => void
}

type StatusFilter = 'ALL' | RequirementStatus

const STATUS_BADGE_MAP: Record<
  RequirementStatus,
  { label: string; dotClass: string; badgeClass: string }
> = {
  CONFIRMED: {
    label: 'Confirmed',
    dotClass: 'bg-olive',
    badgeClass: 'border-olive/30 bg-olive-bg text-olive-fg',
  },
  UNCLEAR: {
    label: 'Unclear',
    dotClass: 'bg-terracotta',
    badgeClass: 'border-terracotta/30 bg-terracotta-bg text-terracotta-fg',
  },
  MISSING: {
    label: 'Missing',
    dotClass: 'bg-crimson',
    badgeClass: 'border-crimson/30 bg-crimson-bg text-crimson-fg',
  },
}

function getProjectDotClass(status: ProjectSummary['status']): string {
  switch (status) {
    case 'BRIEF_READY':
      return 'bg-olive'
    case 'IN_CLARIFICATION':
      return 'bg-terracotta'
    default:
      return 'bg-champagne'
  }
}

export function ResultsDashboardView({
  workspace,
  metrics,
  projects,
  searchQuery = '',
  isGenerating = false,
  uploadItems = [],
  uploadBannerError = null,
  uploadBannerNotice = null,
  isRefreshingDocuments = false,
  documentListError = null,
  mutatingDocIds = new Set<string>(),
  onUploadDocuments,
  onClearDocumentFeedback,
  onRefreshDocuments,
  onRefreshDocumentStatus,
  onInspectDocument,
  onReprocessDocument,
  onDeleteDocument,
  onAnalyzeWithDocuments,
  onSelectProject,
  onNewProject,
  onNavigateToClarifications,
  onNavigateToBrief,
  onNavigateToRequest,
}: ResultsDashboardViewProps) {
  const [filter, setFilter] = useState<StatusFilter>('ALL')
  const projectDocuments = workspace.documents ?? []

  const run = workspace.current_analysis_run
  if (!run) {
    return null
  }
  const analysis = run.analysis

  const trimmedQuery = searchQuery.trim().toLowerCase()
  const filteredRequirements = analysis.requirements.filter((req) => {
    const matchesStatus = filter === 'ALL' || req.status === filter
    if (!matchesStatus) {
      return false
    }
    if (!trimmedQuery) {
      return true
    }
    return (
      req.id.toLowerCase().includes(trimmedQuery) ||
      req.title.toLowerCase().includes(trimmedQuery) ||
      req.description.toLowerCase().includes(trimmedQuery)
    )
  })

  const clarityPct =
    analysis.total_requirements > 0
      ? Math.round((analysis.confirmed_count / analysis.total_requirements) * 100)
      : 0
  const deliverablesPct =
    metrics.totalDeliverablesCount > 0
      ? Math.round(
          (metrics.completedDeliverablesCount / metrics.totalDeliverablesCount) * 100,
        )
      : 0
  const highImpactOpen = workspace.clarifications.filter(
    (c) => !c.answered && c.priority === 'HIGH',
  ).length

  return (
    <div className="flex min-w-0 flex-col gap-6">
      {/* Project Overview Header */}
      <section className="flex min-w-0 flex-col justify-between gap-4 md:flex-row md:items-center">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex min-w-0 flex-wrap items-center gap-2.5">
            <h1 className="font-editorial min-w-0 break-words text-[28px] font-medium leading-[1.15] tracking-[-0.02em] text-ink text-balance sm:text-[32px]">
              {workspace.project.title}
            </h1>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-champagne/60 bg-champagne-soft px-3 py-1 text-[12px] font-medium text-ink shadow-[0_2px_8px_rgba(23,23,23,0.03)]">
              Analysis Active
            </span>
          </div>
          <p className="text-[14px] text-ink-muted text-pretty">
            Analysis run v{run.version} · {run.model_name}
            {workspace.project.project_context
              ? ` · ${workspace.project.project_context}`
              : ''}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {metrics.openClarificationsCount > 0 ? (
            <button
              type="button"
              onClick={onNavigateToClarifications}
              className="inline-flex items-center gap-2 rounded-full border border-terracotta/40 bg-terracotta-bg px-4 py-2 text-[13px] font-medium text-terracotta-fg shadow-[0_4px_14px_rgba(23,23,23,0.05)] transition-all hover:-translate-y-0.5 hover:bg-terracotta/20"
            >
              <span>Resolve Clarifications ({metrics.openClarificationsCount})</span>
            </button>
          ) : null}

          <button
            type="button"
            onClick={onNavigateToBrief}
            className="inline-flex items-center gap-2 rounded-full border border-outline/80 bg-ivory px-4 py-2 text-[13px] font-medium text-ink shadow-[0_4px_14px_rgba(23,23,23,0.04)] transition-all hover:-translate-y-0.5 hover:bg-cream-low"
          >
            <FileText className="size-4" aria-hidden="true" />
            <span>Open Brief</span>
          </button>

          <button
            type="button"
            onClick={onNavigateToRequest}
            className="inline-flex items-center gap-2 rounded-full bg-primary px-5 py-2 text-[13px] font-medium text-ivory shadow-[0_6px_18px_rgba(23,23,23,0.14)] transition-all hover:-translate-y-0.5 hover:bg-sidebar-surface"
          >
            <RefreshCw className="size-4 text-champagne" aria-hidden="true" />
            <span>Re-analyze Request</span>
          </button>
        </div>
      </section>

      {/* Statistics Cards */}
      <section
        aria-label="Project metrics"
        className="grid grid-cols-1 items-stretch gap-4 sm:grid-cols-2 xl:grid-cols-4"
      >
        <article className="flex h-full flex-col justify-between gap-2 rounded-[22px] border border-outline/80 bg-ivory p-6 shadow-[0_8px_28px_rgba(23,23,23,0.05)]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[13px] font-medium text-ink-muted">
              Extracted Requirements
            </span>
            <ListChecks className="size-[18px] text-ink" aria-hidden="true" />
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-[24px] font-semibold leading-[32px] text-ink tabular-nums">
              {analysis.total_requirements}
            </span>
            <span className="text-[12px] font-medium text-olive-fg tabular-nums">
              {analysis.confirmed_count} confirmed
            </span>
          </div>
        </article>

        <article className="flex h-full flex-col justify-between gap-2 rounded-[22px] border border-outline/80 bg-ivory p-6 shadow-[0_8px_28px_rgba(23,23,23,0.05)]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[13px] font-medium text-ink-muted">
              Brief Clarity Score
            </span>
            <CheckCircle2 className="size-[18px] text-olive-fg" aria-hidden="true" />
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-[24px] font-semibold leading-[32px] text-ink tabular-nums">
              {clarityPct}%
            </span>
            <span className="text-[12px] font-medium text-ink-muted tabular-nums">
              {analysis.unclear_count} unclear · {analysis.missing_count} missing
            </span>
          </div>
        </article>

        <article className="flex h-full flex-col justify-between gap-2 rounded-[22px] border border-outline/80 bg-ivory p-6 shadow-[0_8px_28px_rgba(23,23,23,0.05)]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[13px] font-medium text-ink-muted">
              Deliverables Mapped
            </span>
            <CheckCircle2 className="size-[18px] text-ink" aria-hidden="true" />
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-[24px] font-semibold leading-[32px] text-ink tabular-nums">
              {metrics.totalDeliverablesCount}
            </span>
            <span className="text-[12px] font-medium text-ink-muted tabular-nums">
              {deliverablesPct}% complete
            </span>
          </div>
        </article>

        <article className="flex h-full flex-col justify-between gap-2 rounded-[22px] border border-outline/80 bg-ivory p-6 shadow-[0_8px_28px_rgba(23,23,23,0.05)]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[13px] font-medium text-ink-muted">
              Open Clarifications
            </span>
            <HelpCircle className="size-[18px] text-terracotta-fg" aria-hidden="true" />
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-[24px] font-semibold leading-[32px] text-ink tabular-nums">
              {metrics.openClarificationsCount}
            </span>
            <span className="text-[12px] font-medium text-terracotta-fg tabular-nums">
              {highImpactOpen} high impact
            </span>
          </div>
        </article>
      </section>

      {/* Main Grid: Extracted Requirements (8 cols) + Recent Projects & Status (4 cols) */}
      <div className="grid min-w-0 grid-cols-1 items-start gap-6 lg:grid-cols-12">
        <section className="flex min-w-0 flex-col gap-4 rounded-[22px] border border-outline/80 bg-ivory p-4 shadow-[0_8px_28px_rgba(23,23,23,0.05)] sm:p-6 lg:col-span-8">
          <div className="flex flex-col justify-between gap-3 border-b border-outline-soft pb-4 xl:flex-row xl:items-center">
            <div className="min-w-0">
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                Extracted Requirements
              </h2>
              <p className="text-[14px] text-ink-muted">
                Classified specifications with source evidence and clarification status.
              </p>
            </div>

            <div
              className="flex shrink-0 flex-wrap items-center gap-1.5"
              role="tablist"
              aria-label="Filter requirements by status"
            >
              {(['ALL', 'CONFIRMED', 'UNCLEAR', 'MISSING'] as const).map((key) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  aria-selected={filter === key}
                  onClick={() => setFilter(key)}
                  className={cn(
                    'rounded-full px-3.5 py-1.5 text-[12px] font-medium transition-all',
                    filter === key
                      ? 'bg-primary text-ivory shadow-[0_4px_12px_rgba(23,23,23,0.12)]'
                      : 'border border-outline/80 bg-ivory-high text-ink-muted hover:border-champagne/60 hover:text-ink',
                  )}
                >
                  {key === 'ALL' ? 'All' : STATUS_BADGE_MAP[key].label}
                </button>
              ))}
            </div>
          </div>

          <ul className="flex flex-col gap-2.5">
            {filteredRequirements.map((req) => {
              const meta = STATUS_BADGE_MAP[req.status]
              const origin = getRequirementOriginMeta(req, projectDocuments)
              return (
                <li
                  key={req.id}
                  className="flex flex-col gap-3 rounded-[8px] border border-outline bg-ivory-high p-4 transition-colors hover:border-champagne"
                >
                  <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
                    <div className="flex min-w-0 flex-col gap-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[12px] font-medium text-ink-muted tabular-nums">
                          {req.id}
                        </span>
                        <h3 className="text-[15px] font-medium tracking-[-0.1px] text-ink">
                          {req.title}
                        </h3>
                      </div>
                      <p className="text-[14px] leading-[20px] text-ink-muted">
                        {req.description}
                      </p>
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                      {req.category ? (
                        <span className="inline-flex items-center rounded-full border border-outline/80 bg-ivory px-2.5 py-1 text-[11px] font-medium text-ink-muted">
                          {req.category}
                        </span>
                      ) : null}
                      {req.priority ? (
                        <span className="inline-flex items-center rounded-full border border-outline/80 bg-ivory px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
                          {req.priority}
                        </span>
                      ) : null}
                      <span
                        className={cn(
                          'inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium',
                          origin.kind === 'AI_INFERRED'
                            ? 'border-terracotta/30 bg-terracotta-bg/70 text-terracotta-fg'
                            : origin.kind === 'DOCUMENT_EXPLICIT'
                              ? 'border-olive/30 bg-olive-bg/70 text-olive-fg'
                              : 'border-outline/80 bg-cream text-ink-muted',
                        )}
                      >
                        {origin.kind === 'AI_INFERRED' ? (
                          <Sparkles className="size-3" aria-hidden="true" />
                        ) : (
                          <FileText className="size-3" aria-hidden="true" />
                        )}
                        <span>{origin.badgeLabel}</span>
                      </span>

                      <span
                        className={cn(
                          'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] font-medium',
                          meta.badgeClass,
                        )}
                      >
                        <span
                          className={cn('size-1.5 rounded-full', meta.dotClass)}
                          aria-hidden="true"
                        />
                        <span>{meta.label}</span>
                      </span>
                    </div>
                  </div>

                  {origin.displaySourceLabel ? (
                    <div className="flex flex-wrap items-center gap-2 text-[12px]">
                      {origin.canOpenSource && origin.linkedDocument && onInspectDocument ? (
                        <button
                          type="button"
                          onClick={() =>
                            onInspectDocument(origin.linkedDocument!.id, origin.sourcePage)
                          }
                          className="inline-flex items-center gap-1.5 rounded-full border border-champagne/60 bg-champagne-soft/60 px-2.5 py-1 font-medium text-ink transition-colors hover:bg-champagne-soft"
                        >
                          <FileText className="size-3.5 text-terracotta" aria-hidden="true" />
                          <span>{origin.displaySourceLabel}</span>
                          {origin.sourcePage &&
                          !origin.displaySourceLabel.includes(`p. ${origin.sourcePage}`) ? (
                            <span className="font-mono text-[11px] text-ink-muted">
                              · p. {origin.sourcePage}
                            </span>
                          ) : null}
                          <ExternalLink className="size-3 text-ink-muted" aria-hidden="true" />
                        </button>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 rounded-full border border-outline/80 bg-ivory px-2.5 py-1 text-[11px] font-medium text-ink-muted">
                          <FileText className="size-3" aria-hidden="true" />
                          <span>Source: {origin.displaySourceLabel}</span>
                        </span>
                      )}
                    </div>
                  ) : null}

                  {req.source_text ? (
                    <div className="flex items-start gap-2 rounded-[6px] border border-outline-soft bg-ivory px-3 py-2 text-[12px] text-ink-muted">
                      <Quote className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      <span className="italic">"{req.source_text}"</span>
                    </div>
                  ) : null}
                </li>
              )
            })}

            {filteredRequirements.length === 0 ? (
              <li className="rounded-[8px] border border-dashed border-outline p-6 text-center text-[14px] text-ink-muted">
                No requirements match the active filter.
              </li>
            ) : null}
          </ul>
        </section>

        {/* Right Column: Recent Projects & Activity Summary */}
        <div className="flex min-w-0 flex-col gap-6 lg:col-span-4">
          <section className="flex flex-col gap-4 rounded-[22px] border border-outline/80 bg-ivory p-6 shadow-[0_8px_28px_rgba(23,23,23,0.05)]">
            <div className="flex items-center justify-between">
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                Recent Projects
              </h2>
              <button
                type="button"
                onClick={onNewProject}
                className="text-[12px] font-medium text-ink hover:underline"
              >
                New +
              </button>
            </div>

            <div className="flex flex-col gap-2">
              {projects.slice(0, 5).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelectProject(item.id)}
                  className={cn(
                    'flex items-center justify-between gap-2 rounded-[8px] border bg-ivory-high p-3.5 text-left transition-colors',
                    item.id === workspace.project.id
                      ? 'border-champagne'
                      : 'border-outline hover:border-champagne',
                  )}
                >
                  <div className="flex min-w-0 flex-col">
                    <span className="truncate text-[14px] font-medium text-ink">
                      {item.title}
                    </span>
                    <span className="text-[12px] text-ink-muted tabular-nums">
                      {item.status}
                    </span>
                  </div>
                  <span
                    className={cn(
                      'size-2 shrink-0 rounded-full',
                      getProjectDotClass(item.status),
                    )}
                    aria-hidden="true"
                  />
                </button>
              ))}
            </div>
          </section>

          <section className="flex flex-col gap-4 rounded-[22px] border border-outline/80 bg-ivory p-6 shadow-[0_8px_28px_rgba(23,23,23,0.05)]">
            <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
              Workspace Status
            </h2>
            <div className="flex flex-col gap-3">
              {workspace.current_brief ? (
                <div className="flex items-center gap-2.5">
                  <span className="size-2 shrink-0 rounded-full bg-olive" aria-hidden="true" />
                  <div className="flex flex-col">
                    <span className="text-[14px] text-ink">
                      Brief v{workspace.current_brief.version} active
                    </span>
                    <span className="text-[12px] text-ink-muted">
                      {formatBriefSourceLabel(workspace.current_brief.source_type)}
                    </span>
                  </div>
                </div>
              ) : null}

              <div className="flex items-center gap-2.5">
                <span className="size-2 shrink-0 rounded-full bg-champagne" aria-hidden="true" />
                <div className="flex flex-col">
                  <span className="text-[14px] text-ink tabular-nums">
                    {analysis.total_requirements} requirements classified
                  </span>
                  <span className="text-[12px] text-ink-muted tabular-nums">
                    Run v{run.version}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-2.5">
                <span className="size-2 shrink-0 rounded-full bg-terracotta" aria-hidden="true" />
                <div className="flex flex-col">
                  <span className="text-[14px] text-ink tabular-nums">
                    {metrics.openClarificationsCount} open clarification(s)
                  </span>
                  <span className="text-[12px] text-ink-muted tabular-nums">
                    {metrics.completedDeliverablesCount}/{metrics.totalDeliverablesCount} deliverables complete
                  </span>
                </div>
              </div>
            </div>
          </section>
        </div>
      </div>

      {onUploadDocuments &&
      onClearDocumentFeedback &&
      onRefreshDocuments &&
      onRefreshDocumentStatus &&
      onInspectDocument &&
      onReprocessDocument &&
      onDeleteDocument &&
      onAnalyzeWithDocuments ? (
        <DocumentLibrarySection
          documents={projectDocuments}
          currentAnalysisRunId={run.id}
          uploadItems={uploadItems}
          uploadBannerError={uploadBannerError}
          uploadBannerNotice={uploadBannerNotice}
          isRefreshingList={isRefreshingDocuments}
          listError={documentListError}
          mutatingDocIds={mutatingDocIds}
          isGenerating={isGenerating}
          onUploadFiles={onUploadDocuments}
          onClearUploadFeedback={onClearDocumentFeedback}
          onRefreshList={onRefreshDocuments}
          onRefreshDocumentStatus={onRefreshDocumentStatus}
          onInspectDocument={(docId) => onInspectDocument(docId, null)}
          onReprocessDocument={onReprocessDocument}
          onDeleteDocument={onDeleteDocument}
          onRunAnalysisWithDocuments={onAnalyzeWithDocuments}
        />
      ) : null}
    </div>
  )
}
