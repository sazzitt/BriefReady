import { useState, type FormEvent, type ReactNode } from 'react'
import { Check, Copy, Download, Edit3, ExternalLink, FileText, History, Info, Loader2, RefreshCw, Save, Share2, Sparkles, X } from 'lucide-react'
import { buildStructuredProjectBriefReport } from '@/lib/brief-report-helpers'
import { formatBriefSourceLabel } from '@/lib/brief-version-helpers'
import { formatApprovalStatusMeta } from '@/lib/client-review-helpers'
import { cn } from '@/lib/utils'
import { formatBriefAsMarkdown, splitLinesToList } from '@/lib/workspace-helpers'
import type { ApprovalStatus, PersistedBrief, ProjectBrief, ProjectWorkspace } from '@/types'

interface ProjectBriefViewProps {
  persistedBrief: PersistedBrief
  projectTitle: string
  workspace?: ProjectWorkspace | null
  approvalStatus?: ApprovalStatus
  isSaving: boolean
  isRegenerating: boolean
  onSaveEdits: (brief: ProjectBrief, revisionNote?: string | null) => Promise<void>
  onRegenerate: () => Promise<void>
  onOpenVersionHistory?: () => void
  onInspectDocument?: (documentId: string, page?: number | null) => void
  reviewSection?: ReactNode
}

interface BriefSectionSpec {
  key: keyof Pick<
    ProjectBrief,
    'objectives' | 'scope_in' | 'scope_out' | 'target_users' | 'constraints' | 'assumptions'
  >
  label: string
  emptyLabel: string
}

const BRIEF_SECTIONS: BriefSectionSpec[] = [
  { key: 'objectives', label: 'Objectives', emptyLabel: 'No objectives listed.' },
  { key: 'scope_in', label: 'In Scope', emptyLabel: 'No confirmed in-scope items yet.' },
  { key: 'scope_out', label: 'Out of Scope', emptyLabel: 'No explicit exclusions listed.' },
  { key: 'target_users', label: 'Target Users', emptyLabel: 'No user personas specified.' },
  { key: 'constraints', label: 'Constraints', emptyLabel: 'No constraints specified.' },
  { key: 'assumptions', label: 'Working Assumptions', emptyLabel: 'No open assumptions.' },
]

const OUTLINE_ITEMS = [
  { id: 'exec-summary', label: '1. Project Overview' },
  { id: 'platform-context', label: '2. Type & Platform' },
  { id: 'user-reqs', label: '3. User Requirements' },
  { id: 'doc-reqs', label: '4. Document Requirements' },
  { id: 'scope', label: '5. Functional & Scope' },
  { id: 'nfr', label: '6. Non-Functional' },
  { id: 'ai-recs', label: '7. AI-Recommended' },
  { id: 'personas', label: '8. Roles & Workflows' },
  { id: 'tech-considerations', label: '9. Technical Notes' },
  { id: 'assumptions', label: '10. Missing & Clarifications' },
  { id: 'constraints', label: '11. Risks & Constraints' },
  { id: 'deliverables-brief', label: '12. Deliverables & Criteria' },
  { id: 'evidence-refs', label: '13. Source Evidence' },
]

export function ProjectBriefView({
  persistedBrief,
  projectTitle,
  workspace = null,
  approvalStatus,
  isSaving,
  isRegenerating,
  onSaveEdits,
  onRegenerate,
  onOpenVersionHistory,
  onInspectDocument,
  reviewSection,
}: ProjectBriefViewProps) {
  const [isEditing, setIsEditing] = useState(false)
  const [copied, setCopied] = useState(false)
  const [activeOutline, setActiveOutline] = useState('exec-summary')
  const [title, setTitle] = useState(persistedBrief.brief.title)
  const [summary, setSummary] = useState(persistedBrief.brief.summary)
  const [revisionNote, setRevisionNote] = useState('')
  const [listText, setListText] = useState<Record<BriefSectionSpec['key'], string>>({
    objectives: persistedBrief.brief.objectives.join('\n'),
    scope_in: persistedBrief.brief.scope_in.join('\n'),
    scope_out: persistedBrief.brief.scope_out.join('\n'),
    target_users: persistedBrief.brief.target_users.join('\n'),
    constraints: persistedBrief.brief.constraints.join('\n'),
    assumptions: persistedBrief.brief.assumptions.join('\n'),
  })
  const [validationError, setValidationError] = useState<string | null>(null)

  function handleOpenEditor() {
    const b = persistedBrief.brief
    setTitle(b.title)
    setSummary(b.summary)
    setListText({
      objectives: b.objectives.join('\n'),
      scope_in: b.scope_in.join('\n'),
      scope_out: b.scope_out.join('\n'),
      target_users: b.target_users.join('\n'),
      constraints: b.constraints.join('\n'),
      assumptions: b.assumptions.join('\n'),
    })
    setValidationError(null)
    setRevisionNote('')
    setIsEditing(true)
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const trimmedTitle = title.trim()
    const trimmedSummary = summary.trim()
    if (!trimmedTitle || !trimmedSummary) {
      setValidationError('Title and executive summary cannot be empty.')
      return
    }
    setValidationError(null)
    await onSaveEdits(
      {
        title: trimmedTitle,
        summary: trimmedSummary,
        objectives: splitLinesToList(listText.objectives),
        scope_in: splitLinesToList(listText.scope_in),
        scope_out: splitLinesToList(listText.scope_out),
        target_users: splitLinesToList(listText.target_users),
        constraints: splitLinesToList(listText.constraints),
        assumptions: splitLinesToList(listText.assumptions),
      },
      revisionNote,
    )
    setIsEditing(false)
    if (typeof window !== 'undefined') {
      window.scrollTo({ top: 0, behavior: 'smooth' })
    }
  }

  async function handleCopyMarkdown() {
    try {
      await navigator.clipboard.writeText(formatBriefAsMarkdown(persistedBrief.brief, workspace))
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // Clipboard may be unavailable in restricted browser contexts.
    }
  }

  function handleExportMarkdown() {
    const markdown = formatBriefAsMarkdown(persistedBrief.brief, workspace)
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const slug = (persistedBrief.brief.title || 'project-brief')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '')
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `${slug || 'project-brief'}-v${persistedBrief.version}.md`
    anchor.click()
    URL.revokeObjectURL(url)
  }

  const b = persistedBrief.brief
  const structuredReport = buildStructuredProjectBriefReport(b, workspace)

  return (
    <div className="flex min-w-0 flex-col gap-6">
      {/* Document Toolbar */}
      <section className="flex min-w-0 flex-col justify-between gap-4 xl:flex-row xl:items-start">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h1 className="min-w-0 max-w-full break-words text-[20px] font-semibold leading-[28px] tracking-[-0.4px] text-ink sm:text-[24px] sm:leading-[32px]">
              {b.title}
            </h1>
            {onOpenVersionHistory ? (
              <button
                type="button"
                onClick={onOpenVersionHistory}
                title="Inspect and compare brief versions"
                className="inline-flex max-w-full items-center gap-1.5 rounded-[6px] border border-outline bg-ivory px-2.5 py-1 text-left font-mono text-[12px] font-medium text-ink-muted tabular-nums transition-colors hover:border-champagne hover:text-ink"
              >
                <span className="break-words">
                  v{persistedBrief.version} · {formatBriefSourceLabel(persistedBrief.source_type)}
                  {persistedBrief.restored_from_version != null
                    ? ` (from v${persistedBrief.restored_from_version})`
                    : ''}
                </span>
              </button>
            ) : (
              <span className="max-w-full break-words rounded-[6px] border border-outline bg-ivory px-2.5 py-1 font-mono text-[12px] font-medium text-ink-muted tabular-nums">
                v{persistedBrief.version} · {formatBriefSourceLabel(persistedBrief.source_type)}
              </span>
            )}
            {approvalStatus ? (
              <span
                className={cn(
                  'max-w-full rounded-full border px-2.5 py-0.5 text-[11px] font-medium uppercase tracking-wide',
                  formatApprovalStatusMeta(approvalStatus).badgeClass,
                )}
              >
                {formatApprovalStatusMeta(approvalStatus).label}
              </span>
            ) : null}
          </div>
          <p className="min-w-0 break-words text-[14px] text-ink-muted">{projectTitle}</p>
        </div>

        <div className="flex w-full min-w-0 flex-wrap items-center gap-2 xl:w-auto xl:max-w-[54%] xl:justify-end">
          {reviewSection ? (
            <button
              type="button"
              onClick={() => {
                document.getElementById('client-review-panel')?.scrollIntoView({ behavior: 'smooth' })
              }}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory px-3 py-1.5 text-[12px] font-medium text-ink transition-colors hover:border-champagne hover:bg-cream-low sm:px-3.5 sm:py-2 sm:text-[13px]"
            >
              <Share2 className="size-4 shrink-0 text-champagne" aria-hidden="true" />
              <span>Share for Review</span>
            </button>
          ) : null}

          {onOpenVersionHistory ? (
            <button
              type="button"
              onClick={onOpenVersionHistory}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory px-3 py-1.5 text-[12px] font-medium text-ink transition-colors hover:border-champagne hover:bg-cream-low sm:px-3.5 sm:py-2 sm:text-[13px]"
            >
              <History className="size-4 shrink-0 text-terracotta" aria-hidden="true" />
              <span>Version History</span>
            </button>
          ) : null}

          {!isEditing ? (
            <button
              type="button"
              disabled={isRegenerating}
              onClick={handleOpenEditor}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory px-3 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream-low disabled:opacity-60 sm:px-3.5 sm:py-2 sm:text-[13px]"
            >
              <Edit3 className="size-4 shrink-0" aria-hidden="true" />
              <span>Edit Brief</span>
            </button>
          ) : null}

          <button
            type="button"
            disabled={isRegenerating || isSaving}
            onClick={() => {
              void onRegenerate()
            }}
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory px-3 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream-low disabled:opacity-60 sm:px-3.5 sm:py-2 sm:text-[13px]"
          >
            {isRegenerating ? (
              <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />
            ) : (
              <RefreshCw className="size-4 shrink-0" aria-hidden="true" />
            )}
            <span>Regenerate from Answers</span>
          </button>

          <button
            type="button"
            onClick={() => {
              void handleCopyMarkdown()
            }}
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory px-3 py-1.5 text-[12px] font-medium text-ink transition-colors hover:bg-cream-low sm:px-3.5 sm:py-2 sm:text-[13px]"
          >
            {copied ? (
              <Check className="size-4 shrink-0 text-olive" aria-hidden="true" />
            ) : (
              <Copy className="size-4 shrink-0" aria-hidden="true" />
            )}
            <span>{copied ? 'Copied' : 'Copy Markdown'}</span>
          </button>

          <button
            type="button"
            onClick={handleExportMarkdown}
            className="inline-flex items-center gap-1.5 rounded-[8px] bg-primary px-3 py-1.5 text-[12px] font-medium text-ivory transition-colors hover:bg-sidebar-surface sm:px-4 sm:py-2 sm:text-[13px]"
          >
            <Download className="size-4 shrink-0 text-champagne" aria-hidden="true" />
            <span>Export Brief</span>
          </button>
        </div>
      </section>

      {isEditing ? (
        <section className="rounded-[14px] border border-outline bg-ivory p-6 shadow-[0_4px_24px_rgba(23,23,23,0.05)] lg:p-8">
          <form onSubmit={handleSave} className="flex flex-col gap-5">
            <div className="flex flex-col gap-1.5">
              <label htmlFor="brief-title-input" className="text-[13px] font-medium text-ink">
                Brief Title
              </label>
              <input
                id="brief-title-input"
                type="text"
                maxLength={200}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="w-full rounded-[8px] border border-outline bg-ivory px-3.5 py-2 text-[14px] text-ink outline-none focus:border-primary focus:ring-1 focus:ring-primary"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <label htmlFor="brief-summary-input" className="text-[13px] font-medium text-ink">
                Executive Summary
              </label>
              <textarea
                id="brief-summary-input"
                rows={4}
                maxLength={2000}
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
                className="w-full rounded-[8px] border border-outline bg-ivory p-3.5 text-[14px] leading-[22px] text-ink outline-none focus:border-primary focus:ring-1 focus:ring-primary"
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              {BRIEF_SECTIONS.map((section) => (
                <div key={section.key} className="flex flex-col gap-1.5">
                  <label
                    htmlFor={`brief-${section.key}`}
                    className="text-[13px] font-medium text-ink"
                  >
                    {section.label} (one item per line)
                  </label>
                  <textarea
                    id={`brief-${section.key}`}
                    rows={4}
                    value={listText[section.key]}
                    onChange={(e) =>
                      setListText((prev) => ({
                        ...prev,
                        [section.key]: e.target.value,
                      }))
                    }
                    className="w-full rounded-[8px] border border-outline bg-ivory p-3 text-[14px] leading-[20px] text-ink outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                  />
                </div>
              ))}
            </div>

            <div className="flex flex-col gap-1.5">
              <label htmlFor="brief-revision-note-input" className="text-[13px] font-medium text-ink">
                Revision Note (optional)
              </label>
              <input
                id="brief-revision-note-input"
                type="text"
                maxLength={300}
                value={revisionNote}
                onChange={(e) => setRevisionNote(e.target.value)}
                placeholder="Summarize what changed in this revision"
                className="w-full rounded-[8px] border border-outline bg-ivory px-3.5 py-2 text-[14px] text-ink outline-none focus:border-primary focus:ring-1 focus:ring-primary"
              />
            </div>

            {validationError ? (
              <p role="alert" className="text-[13px] font-medium text-crimson">
                {validationError}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center gap-2.5 border-t border-outline-soft pt-4">
              <button
                type="submit"
                disabled={isSaving}
                className="inline-flex items-center gap-2 rounded-[8px] bg-primary px-5 py-2.5 text-[13px] font-medium text-ivory transition-colors hover:bg-sidebar-surface disabled:opacity-60"
              >
                {isSaving ? (
                  <Loader2 className="size-4 animate-spin text-champagne" aria-hidden="true" />
                ) : (
                  <Save className="size-4 text-champagne" aria-hidden="true" />
                )}
                <span>Save New Version</span>
              </button>
              <button
                type="button"
                disabled={isSaving}
                onClick={() => setIsEditing(false)}
                className="inline-flex items-center gap-1.5 rounded-[8px] border border-outline bg-ivory px-4 py-2.5 text-[13px] font-medium text-ink transition-colors hover:bg-cream-low disabled:opacity-60"
              >
                <X className="size-4" aria-hidden="true" />
                <span>Cancel</span>
              </button>
            </div>
          </form>
        </section>
      ) : (
        <div className="grid min-w-0 grid-cols-1 items-start gap-6 lg:grid-cols-12">
          {/* Frosted Ivory Outline Navigation */}
          <aside className="flex min-w-0 flex-col gap-1 rounded-[14px] border border-outline bg-ivory/85 p-4 shadow-[0_2px_12px_rgba(23,23,23,0.03)] backdrop-blur-md lg:sticky lg:top-24 lg:col-span-3">
            <span className="px-2 pb-1 text-[11px] font-medium tracking-[0.06em] text-ink-muted uppercase">
              Contents
            </span>
            {OUTLINE_ITEMS.map((item) => (
              <a
                key={item.id}
                href={`#${item.id}`}
                onClick={() => setActiveOutline(item.id)}
                className={cn(
                  'rounded-[6px] px-2.5 py-1.5 text-[13px] font-medium transition-colors',
                  activeOutline === item.id
                    ? 'border border-champagne/50 bg-champagne-soft text-ink'
                    : 'text-ink-muted hover:bg-cream-low hover:text-ink',
                )}
              >
                {item.label}
              </a>
            ))}
          </aside>

          {/* Document Body */}
          <article className="flex min-w-0 flex-col gap-8 rounded-[14px] border border-outline bg-ivory p-4 shadow-[0_4px_24px_rgba(23,23,23,0.05)] sm:p-6 lg:col-span-9 lg:p-8">
            <section id="exec-summary" className="flex min-w-0 max-w-prose flex-col gap-3">
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                1. Project Overview
              </h2>
              <p className="break-words text-[15px] leading-[24px] text-ink-muted text-pretty">
                {structuredReport.projectOverview.summary}
              </p>
              {structuredReport.projectOverview.objectives.length > 0 ? (
                <div className="flex flex-col gap-1.5 pt-1">
                  <h3 className="text-[12px] font-medium tracking-wide text-ink-muted uppercase">
                    Objectives
                  </h3>
                  <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-[20px] text-ink-muted">
                    {structuredReport.projectOverview.objectives.map((item, idx) => (
                      <li key={`obj-${idx}`}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </section>

            <section
              id="platform-context"
              className="flex flex-col gap-3 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                2. Project Type and Platform
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-[6px] border border-champagne/60 bg-champagne-soft px-3 py-1 text-[13px] font-medium text-ink">
                  {structuredReport.projectTypeAndPlatform.projectType}
                </span>
                {structuredReport.projectTypeAndPlatform.platforms.map((platform) => (
                  <span
                    key={platform}
                    className="rounded-[6px] border border-outline bg-ivory-high px-2.5 py-1 text-[12px] font-medium text-ink-muted"
                  >
                    {platform}
                  </span>
                ))}
              </div>
              {structuredReport.projectTypeAndPlatform.evaluatedCategories.length > 0 ? (
                <p className="text-[13px] text-ink-muted">
                  Evaluated areas: {structuredReport.projectTypeAndPlatform.evaluatedCategories.join(' · ')}
                </p>
              ) : null}
            </section>

            <section
              id="user-reqs"
              className="flex flex-col gap-3 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                3. User-Provided Requirements
              </h2>
              {structuredReport.userProvidedRequirements.length > 0 ? (
                <ul className="flex flex-col gap-2">
                  {structuredReport.userProvidedRequirements.map((req) => (
                    <li
                      key={`user-req-${req.id}`}
                      className="rounded-[8px] border border-outline bg-ivory-high p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[14px] font-medium text-ink">
                          <span className="mr-2 font-mono text-[12px] text-ink-muted">{req.id}</span>
                          {req.title}
                        </span>
                        <span className="rounded-[6px] border border-outline bg-ivory px-2 py-0.5 text-[11px] font-medium text-ink-muted">
                          {req.status}
                        </span>
                      </div>
                      <p className="mt-1 text-[13px] leading-[19px] text-ink-muted">{req.description}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-[13px] text-ink-muted">
                  All user-stated requirements were merged with uploaded document specifications or remain pending clarification.
                </p>
              )}
            </section>

            <section
              id="doc-reqs"
              className="flex flex-col gap-3 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                4. Document-Extracted Requirements
              </h2>
              {structuredReport.documentExtractedRequirements.length > 0 ? (
                <ul className="flex flex-col gap-2">
                  {structuredReport.documentExtractedRequirements.map((req) => (
                    <li
                      key={`doc-req-${req.id}`}
                      className="rounded-[8px] border border-olive/30 bg-olive-bg/25 p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[14px] font-medium text-ink">
                          <span className="mr-2 font-mono text-[12px] text-ink-muted">{req.id}</span>
                          {req.title}
                        </span>
                        <div className="flex flex-wrap items-center gap-1.5">
                          {req.source_label ? (
                            <span className="rounded-[6px] border border-champagne/60 bg-champagne-soft/70 px-2 py-0.5 text-[11px] font-medium text-ink">
                              {req.source_label}
                            </span>
                          ) : null}
                          <span className="rounded-[6px] border border-olive/30 bg-ivory px-2 py-0.5 text-[11px] font-medium text-olive-fg">
                            {req.status}
                          </span>
                        </div>
                      </div>
                      <p className="mt-1 text-[13px] leading-[19px] text-ink-muted">{req.description}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-[13px] text-ink-muted">No uploaded document requirements extracted for this brief.</p>
              )}
            </section>

            <section
              id="scope"
              className="flex flex-col gap-4 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                5. Consolidated Functional Requirements &amp; Scope
              </h2>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="rounded-[8px] border border-outline bg-ivory-high p-4">
                  <h3 className="text-[13px] font-semibold text-ink">In Scope (Confirmed)</h3>
                  {b.scope_in.length > 0 ? (
                    <ul className="mt-2 list-disc space-y-1.5 pl-4 text-[14px] text-ink-muted">
                      {b.scope_in.map((item, idx) => (
                        <li key={`in-${idx}`}>{item}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-2 text-[13px] text-ink-muted">
                      No confirmed in-scope items yet.
                    </p>
                  )}
                </div>

                <div className="rounded-[8px] border border-outline bg-ivory-high p-4">
                  <h3 className="text-[13px] font-semibold text-ink">Out of Scope</h3>
                  {b.scope_out.length > 0 ? (
                    <ul className="mt-2 list-disc space-y-1.5 pl-4 text-[14px] text-ink-muted">
                      {b.scope_out.map((item, idx) => (
                        <li key={`out-${idx}`}>{item}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-2 text-[13px] text-ink-muted">
                      No explicit exclusions listed.
                    </p>
                  )}
                </div>
              </div>

              {structuredReport.consolidatedFunctionalRequirements.length > 0 ? (
                <div className="flex flex-col gap-1.5">
                  <h3 className="text-[12px] font-medium tracking-wide text-ink-muted uppercase">
                    Consolidated Functional Items
                  </h3>
                  <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-[20px] text-ink-muted">
                    {structuredReport.consolidatedFunctionalRequirements.map((item, idx) => (
                      <li key={`func-${idx}`}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </section>

            <section
              id="nfr"
              className="flex flex-col gap-2 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                6. Non-Functional Requirements
              </h2>
              {structuredReport.nonFunctionalRequirements.length > 0 ? (
                <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-[22px] text-ink-muted">
                  {structuredReport.nonFunctionalRequirements.map((item, idx) => (
                    <li key={`nfr-${idx}`}>{item}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-[13px] text-ink-muted">No explicit non-functional requirements recorded yet.</p>
              )}
            </section>

            <section
              id="ai-recs"
              className="flex flex-col gap-3 border-t border-outline-soft pt-6"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                  7. AI-Recommended Requirements
                </h2>
                <span className="inline-flex items-center gap-1 rounded-[6px] border border-terracotta/30 bg-terracotta-bg px-2.5 py-1 text-[11px] font-medium text-terracotta-fg">
                  <Sparkles className="size-3" aria-hidden="true" />
                  <span>Optional Engineering Recommendations · Not Client-Confirmed</span>
                </span>
              </div>
              {structuredReport.aiRecommendedRequirements.length > 0 ||
              structuredReport.aiRecommendedNotes.length > 0 ? (
                <div className="flex flex-col gap-2">
                  {structuredReport.aiRecommendedRequirements.map((rec) => (
                    <div
                      key={`ai-rec-${rec.id}`}
                      className="rounded-[8px] border border-terracotta/30 bg-terracotta-bg/45 p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[14px] font-medium text-ink">
                          <span className="mr-2 font-mono text-[12px] text-terracotta-fg">{rec.id}</span>
                          {rec.title}
                        </span>
                        {rec.category ? (
                          <span className="rounded-[6px] border border-terracotta/30 bg-ivory px-2 py-0.5 text-[11px] font-medium text-terracotta-fg">
                            {rec.category}
                          </span>
                        ) : null}
                      </div>
                      <p className="mt-1 text-[13px] leading-[19px] text-terracotta-fg">{rec.description}</p>
                    </div>
                  ))}
                  {structuredReport.aiRecommendedNotes.map((note, idx) => (
                    <div
                      key={`ai-note-${idx}`}
                      className="rounded-[8px] border border-terracotta/30 bg-terracotta-bg/45 p-3 text-[13px] text-terracotta-fg"
                    >
                      {note}
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-[13px] text-ink-muted">No additional AI-inferred engineering recommendations pending.</p>
              )}
            </section>

            <section
              id="personas"
              className="flex flex-col gap-3 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                8. User Roles and Workflows
              </h2>
              {structuredReport.userRolesAndWorkflows.length > 0 ? (
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {structuredReport.userRolesAndWorkflows.map((persona, idx) => (
                    <div
                      key={`user-${idx}`}
                      className="rounded-[8px] border border-outline bg-ivory-high p-3.5"
                    >
                      <span className="text-[14px] font-medium text-ink">{persona}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-[13px] text-ink-muted">No user personas or workflows specified.</p>
              )}
            </section>

            <section
              id="tech-considerations"
              className="flex flex-col gap-2 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                9. Technical Considerations
              </h2>
              {structuredReport.technicalConsiderations.length > 0 ? (
                <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-[22px] text-ink-muted">
                  {structuredReport.technicalConsiderations.map((item, idx) => (
                    <li key={`tech-${idx}`}>{item}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-[13px] text-ink-muted">No separate API, auth, or data storage specifications identified yet.</p>
              )}
            </section>

            <section
              id="assumptions"
              className="flex flex-col gap-3 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                10. Missing Decisions and Clarifications
              </h2>
              {structuredReport.missingDecisions.clarifications.length > 0 ||
              structuredReport.missingDecisions.assumptions.length > 0 ? (
                <div className="flex flex-col gap-2.5">
                  {structuredReport.missingDecisions.clarifications.map((clr) => (
                    <div
                      key={`clr-brief-${clr.db_id}`}
                      className="flex items-start justify-between gap-2.5 rounded-[8px] border border-outline bg-ivory-high p-3.5"
                    >
                      <div className="flex min-w-0 flex-col gap-1">
                        <span className="text-[13px] font-medium text-ink">
                          <span className="mr-2 font-mono text-[11px] text-ink-muted">{clr.id}</span>
                          {clr.question}
                        </span>
                        <span className="text-[12px] text-ink-muted">
                          {clr.answered && clr.answer ? `Answered: ${clr.answer}` : clr.reason}
                        </span>
                      </div>
                      <span className="shrink-0 rounded-[6px] border border-outline bg-ivory px-2 py-0.5 text-[11px] font-medium text-ink-muted">
                        {clr.answered ? 'Answered' : clr.priority}
                      </span>
                    </div>
                  ))}
                  {structuredReport.missingDecisions.assumptions.map((item, idx) => (
                    <div
                      key={`asm-${idx}`}
                      className="flex items-start gap-2.5 rounded-[8px] border border-terracotta/30 bg-terracotta-bg p-3.5"
                    >
                      <Info
                        className="mt-0.5 size-[18px] shrink-0 text-terracotta-fg"
                        aria-hidden="true"
                      />
                      <p className="text-[14px] leading-[20px] text-terracotta-fg">{item}</p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-[13px] text-ink-muted">No open clarifications or assumptions remaining.</p>
              )}
            </section>

            <section
              id="constraints"
              className="flex flex-col gap-2 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                11. Risks, Dependencies and Constraints
              </h2>
              {structuredReport.risksDependenciesAndConstraints.conflicts.length > 0 ||
              structuredReport.risksDependenciesAndConstraints.constraints.length > 0 ||
              structuredReport.risksDependenciesAndConstraints.excludedDocumentWarnings.length > 0 ? (
                <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-[22px] text-ink-muted">
                  {structuredReport.risksDependenciesAndConstraints.conflicts.map((conflict) => (
                    <li key={`conflict-${conflict.id}`} className="text-terracotta-fg">
                      [Conflict · {conflict.id}] {conflict.title}: {conflict.description}
                    </li>
                  ))}
                  {structuredReport.risksDependenciesAndConstraints.constraints.map((item, idx) => (
                    <li key={`con-${idx}`}>{item}</li>
                  ))}
                  {structuredReport.risksDependenciesAndConstraints.excludedDocumentWarnings.map((doc) => (
                    <li key={`doc-warn-${doc.id}`} className="text-terracotta-fg">
                      Document warning ({doc.filename}): {doc.error_message || doc.extraction_status}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-[13px] text-ink-muted">No conflicts, warnings, or explicit constraints recorded.</p>
              )}
            </section>

            <section
              id="deliverables-brief"
              className="flex flex-col gap-3 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                12. Deliverables and Acceptance Criteria
              </h2>
              {structuredReport.deliverablesAndAcceptanceCriteria.length > 0 ? (
                <ul className="flex flex-col gap-2">
                  {structuredReport.deliverablesAndAcceptanceCriteria.map((del) => (
                    <li
                      key={`brief-del-${del.db_id}`}
                      className="rounded-[8px] border border-outline bg-ivory-high p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[14px] font-medium text-ink">
                          <span className="mr-2 font-mono text-[12px] text-ink-muted">{del.id}</span>
                          {del.title}
                        </span>
                        <span className="rounded-[6px] border border-outline bg-ivory px-2 py-0.5 text-[11px] font-medium text-ink-muted">
                          {del.category || 'General'}
                        </span>
                      </div>
                      <p className="mt-1 text-[13px] leading-[19px] text-ink-muted">{del.description}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-[13px] text-ink-muted">No confirmed deliverables generated yet.</p>
              )}
            </section>

            <section
              id="evidence-refs"
              className="flex flex-col gap-3 border-t border-outline-soft pt-6"
            >
              <h2 className="text-[18px] font-semibold tracking-[-0.2px] text-ink">
                13. Source Evidence and Page References
              </h2>
              {structuredReport.sourceEvidenceReferences.length > 0 ? (
                <ul className="flex flex-col gap-2">
                  {structuredReport.sourceEvidenceReferences.map((ev) => (
                    <li
                      key={`ev-${ev.reqId}`}
                      className="flex flex-col gap-1.5 rounded-[8px] border border-outline bg-ivory-high p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[13px] font-medium text-ink">
                          <span className="mr-2 font-mono text-[12px] text-ink-muted">{ev.reqId}</span>
                          {ev.title}
                        </span>
                        {ev.documentId && onInspectDocument ? (
                          <button
                            type="button"
                            onClick={() => onInspectDocument(ev.documentId!, ev.sourcePage)}
                            className="inline-flex items-center gap-1 rounded-[6px] border border-champagne/60 bg-champagne-soft/60 px-2 py-0.5 text-[11px] font-medium text-ink transition-colors hover:bg-champagne-soft"
                          >
                            <FileText className="size-3 text-terracotta" aria-hidden="true" />
                            <span>{ev.originLabel}</span>
                            <ExternalLink className="size-3 text-ink-muted" aria-hidden="true" />
                          </button>
                        ) : (
                          <span className="rounded-[6px] border border-outline bg-ivory px-2 py-0.5 text-[11px] font-medium text-ink-muted">
                            {ev.originLabel}
                          </span>
                        )}
                      </div>
                      <p className="text-[12px] italic text-ink-muted">"{ev.quote}"</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-[13px] text-ink-muted">No verbatim source quotations recorded.</p>
              )}
            </section>
          </article>
        </div>
      )}

      {reviewSection}
    </div>
  )
}
